"""First boot: make the Pi's account on the panel.

Raspberry Pi Imager 2 has no customisation step for custom images, so a
freshly flashed ghostpios has no usable account. ghostink-launch runs this
(as root) when it can't find one: the panel asks for a name and password,
and the account is made the same way Imager's own first-run script does it
(rename the image's first user, set the password).
"""

import logging
import os
import pwd
import queue
import re
import subprocess
import threading
import time

from PIL import Image, ImageDraw

from . import gfx
from .gfx import B, F12, F12B, Wt
from .keys import DeviceEvent, Keyboard, KeyEvent
from .pet import Sprites, draw_ghost

log = logging.getLogger("ghostink.firstboot")
_SPRITES = []


def _sprites():
    """Ghostie's frames, the ones that ship (nobody has a home folder yet)."""
    if not _SPRITES:
        _SPRITES.append(Sprites())
    return _SPRITES[0]

NAME_RE = re.compile(r"^[a-z_][a-z0-9_-]{0,31}$")
RESERVED = {"root", "daemon", "bin", "sys", "sync", "games", "man", "lp", "mail", "news", "uucp",
            "proxy", "www-data", "backup", "list", "irc", "nobody", "systemd-network", "messagebus",
            "sshd", "avahi", "rpi-first-boot-wizard", "admin", "ghostink"}
USERCONF = "/usr/lib/userconf-pi/userconf"
GROUPS = ["sudo", "adm", "dialout", "audio", "video", "plugdev", "input", "render", "netdev",
          "spi", "gpio", "i2c", "ghostink"]
FIELDS = [("name", "NAME"), ("pw", "PASSWORD"), ("pw2", "AGAIN")]
NO_KEYS_S = 3                    # how long a plugged-in keyboard might take to turn up


def check_name(name):
    if not name:
        return "Pick a name first."
    if not NAME_RE.match(name):
        return "Lowercase letters, digits, - and _ only."
    if name in RESERVED:
        return f"'{name}' is taken by the system."
    try:
        if pwd.getpwnam(name).pw_uid < 1000:
            return f"'{name}' is taken by the system."
    except KeyError:
        pass
    return None


def _run(cmd, **kw):
    return subprocess.run(cmd, check=True, capture_output=True, text=True, **kw)


def create_account(name, password, first_uid=1000):
    """Make `name` the Pi's user with `password`. Runs as root."""
    hashed = _run(["openssl", "passwd", "-6", "-stdin"], input=password + "\n").stdout.strip()
    try:
        first = pwd.getpwuid(first_uid).pw_name
    except KeyError:
        first = None

    done = False
    if first and first != name and os.path.exists(USERCONF):
        try:
            _run([USERCONF, name, hashed])                   # Raspberry Pi's own rename tool
            done = True
        except subprocess.CalledProcessError as exc:
            log.warning("userconf failed (%s); renaming by hand", (exc.stderr or "").strip())
            first = pwd.getpwuid(first_uid).pw_name
    if done:
        pass
    elif first:
        if first != name:                                    # what Imager's firstrun.sh does without it
            _run(["usermod", "-l", name, first])
            _run(["usermod", "-m", "-d", f"/home/{name}", name])
            subprocess.run(["groupmod", "-n", name, first], capture_output=True)
            sudoers = "/etc/sudoers.d/010_pi-nopasswd"
            if os.path.exists(sudoers):
                text = open(sudoers).read()
                open(sudoers, "w").write(re.sub(rf"^{re.escape(first)} ", f"{name} ", text, flags=re.M))
        _run(["chpasswd", "-e"], input=f"{name}:{hashed}\n")
    else:
        _run(["useradd", "-m", "-s", "/bin/bash", name])
        _run(["chpasswd", "-e"], input=f"{name}:{hashed}\n")

    # sudo asks for the password, as Raspberry Pi OS has it since April 2026. What the shell itself
    # needs (Shut down, the time zone...) it has leave for: see system/ghostink-helper.
    have = {l.split(":")[0] for l in open("/etc/group")}
    groups = [g for g in GROUPS if g in have]
    if groups:
        _run(["usermod", "-aG", ",".join(groups), name])
    os.makedirs("/etc/ghostink", exist_ok=True)
    with open("/etc/ghostink/user", "w") as fh:
        fh.write(name + "\n")
    # Raspberry Pi OS's own console version of this question (on HDMI) can stop asking.
    try:
        subprocess.run(["systemctl", "disable", "--now", "userconfig.service"], capture_output=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as exc:           # there's an account now. Nothing after that is worth failing for
        log.info("userconfig.service: %s", exc)


class FirstBoot:
    """The account form. Same frame interface as Shell (img, frame_no, lock, W, H),
    so ShellSource and the Mirror work unchanged."""

    def __init__(self, size, create=create_account, keyboard=True):
        self.W, self.H = size
        self.create = create
        self.lock = threading.Lock()
        self.img = Image.new("1", size, Wt)
        self.frame_no = 0
        self.bg = gfx.starfield(size, seed=5)
        self.keyboard = Keyboard()
        self.use_keyboard = keyboard
        self.keyboards = []          # the names of what's plugged in
        self.keyless = False         # it's been a while, and there aren't any
        self.values = {k: "" for k, _ in FIELDS}
        self.field = 0
        self.error = None
        self.state = "form"          # form -> working -> welcome
        self.done = threading.Event()
        self.stop_event = threading.Event()

    def start(self):
        self.render()
        if self.use_keyboard:
            self.keyboard.start()
        threading.Thread(target=self._loop, name="firstboot", daemon=True).start()

    def stop(self):
        self.stop_event.set()
        self.keyboard.stop.set()

    def _loop(self):
        began = time.monotonic()
        while not self.stop_event.is_set() and not self.done.is_set():
            try:
                ev = self.keyboard.events.get(timeout=0.25)
            except queue.Empty:
                ev = None
            try:
                if ev is not None:
                    self.event(ev)
                keyless = self.use_keyboard and not self.keyboards and time.monotonic() - began > NO_KEYS_S
                if keyless != self.keyless and self.state == "form":
                    self.keyless = keyless
                    self.render()
            except Exception:  # noqa: BLE001  whatever it was, there's no getting any further if nobody's listening
                log.exception("that didn't work")

    def event(self, ev):
        """Whatever comes from shell/keys.py. Not everything that does is a key."""
        if isinstance(ev, DeviceEvent):
            if ev.kind == "added" and "keyboard" in ev.what:
                self.keyboards.append(ev.name)
            elif ev.kind == "removed" and ev.name in self.keyboards:
                self.keyboards.remove(ev.name)
        elif isinstance(ev, KeyEvent) and self.state == "form":
            self.key(ev)
            self.render()

    # -- input ------------------------------------------------------------------
    def key(self, ev):
        k = FIELDS[self.field][0]
        if ev.name in ("tab", "down"):
            self.field = (self.field + 1) % len(FIELDS)
        elif ev.name == "up":
            self.field = (self.field - 1) % len(FIELDS)
        elif ev.name == "enter":
            if self.field < len(FIELDS) - 1:
                if k == "name":
                    self.error = check_name(self.values["name"])
                    if self.error:
                        return
                self.field += 1
            else:
                self.submit()
        elif ev.name == "backspace":
            self.values[k] = self.values[k][:-1]
        elif ev.char and not ev.ctrl and not ev.alt and len(self.values[k]) < 32:
            ch = ev.char.lower() if k == "name" else ev.char
            self.values[k] += ch
            self.error = None

    def submit(self):
        v = self.values
        self.error = check_name(v["name"])
        if self.error:
            self.field = 0
        elif not v["pw"]:
            self.error, self.field = "Pick a password.", 1
        elif v["pw"] != v["pw2"]:
            self.error, self.field = "Passwords don't match. Again.", 1
            v["pw"] = v["pw2"] = ""
        if self.error:
            return
        self.state = "working"
        self.render()
        threading.Thread(target=self._make, daemon=True).start()

    def _make(self):
        try:
            self.create(self.values["name"], self.values["pw"])
        except Exception as exc:  # noqa: BLE001
            msg = getattr(exc, "stderr", "") or str(exc)
            log.error("making the account failed: %s", msg.strip())
            self.error = "Couldn't make it: " + (msg.strip().splitlines() or ["?"])[-1][:40]
            self.state = "form"
            self.values["pw"] = self.values["pw2"] = ""
            self.field = 1
            self.render()
            return
        self.values["pw"] = self.values["pw2"] = ""
        self.state = "welcome"
        self.render()
        self.done.set()

    # -- drawing ----------------------------------------------------------------
    def render(self):
        img = self.bg.copy()
        d = ImageDraw.Draw(img)
        W, H = self.W, self.H
        small = H < 200
        x0, y0, x1, y1 = (8, 10, W - 10, H - 8) if not small else (4, 8, W - 6, H - 4)
        gfx.rpg_box(d, (x0, y0, x1, y1))
        gfx.tag(d, (x0 + 10, y0 - 6), " GHOSTPIOS · FIRST BOOT ", F12B, anchor="la", inverse=True)
        cx = x0 + 14
        if self.state == "welcome":
            self._welcome(img, d, (x0, y0, x1, y1))
        else:
            top = y0 + 14
            if not small:
                draw_ghost(img, _sprites(), "happy" if self.state == "form" else "sleepy", cx, top, scale=2)
                tx = cx + 42
                d.text((tx, top + 2), "Boo! I'm Ghostie. Nobody lives", font=F12, fill=B)
                d.text((tx, top + 15), "here yet. Who are you?", font=F12, fill=B)
                d.text((tx, top + 28), "(this makes the Pi's account)", font=F12, fill=B)
                top += 50
            fy = top
            label_w = 74
            box_x0, box_x1 = cx + label_w, x1 - 14
            row = 18 if small else 24
            for i, (k, label) in enumerate(FIELDS):
                active = i == self.field and self.state == "form"
                if active:
                    gfx.tag(d, (cx + 1, fy + 3), f" {label} ", F12B, anchor="la", inverse=True)
                else:
                    d.text((cx + 4, fy + 3), label, font=F12B, fill=B)
                d.rectangle([box_x0, fy, box_x1, fy + 15], fill=Wt, outline=B, width=2 if active else 1)
                shown = self.values[k] if k == "name" else "*" * len(self.values[k])
                maxc = (box_x1 - box_x0 - 10) // 6
                shown = shown[-maxc:]
                d.text((box_x0 + 4, fy + 2), shown, font=F12, fill=B)
                if active:
                    cxp = box_x0 + 4 + 6 * len(shown)
                    d.rectangle([cxp, fy + 3, cxp + 5, fy + 13], fill=B)
                fy += row
            msg_y = y1 - (22 if small else 32)
            if self.state == "working":
                d.text((cx, msg_y), "Making your account...", font=F12B, fill=B)
            elif self.error:
                gfx.tag(d, (cx + 1, msg_y), " " + self.error + " ", F12B, anchor="la", inverse=True)
            elif self.keyless:
                gfx.tag(d, (cx + 1, msg_y), " Plug in a USB keyboard to begin ", F12B, anchor="la", inverse=True)
            else:
                d.text((cx, msg_y), "Tab: next field   Enter: done", font=F12, fill=B)
            if not small:
                d.text((cx, msg_y + 14), "sudo will ask for this password, too", font=F12, fill=B)
        with self.lock:
            self.img = img
            self.frame_no += 1

    def _welcome(self, img, d, box):
        x0, y0, x1, y1 = box
        cx = (x0 + x1) // 2
        small = self.H < 200
        top = y0 + (12 if small else 30)
        if not small:
            draw_ghost(img, _sprites(), "happy", cx - 16, top, scale=2)
            top += 50
        gfx.big_text(img, (cx, top), "WELCOME,", scale=2)
        name = self.values["name"].upper()
        gfx.big_text(img, (cx, top + 36), name[:14], scale=2)
        d.text((cx, top + 76), "summoning your desktop...", font=F12, fill=B, anchor="ma")


def run(cfg):
    """`ghostink firstboot`: show the form, make the account, exit 0."""
    from .. import alive
    from .. import mirror as mirrormod
    from ..mirror import Mirror
    from ..panels import logical_size, make_panel, rotation_for, settle
    from .ui import ShellSource

    if os.geteuid() != 0:
        raise SystemExit("ghostink firstboot makes a user account: run it as root")
    settle(cfg)
    if not cfg.panel:
        from ..wizard import Wizard
        from .. import config as configmod
        alive.up()                                           # nothing on the panel yet, but that's as it should be
        Wizard(cfg, why=str(cfg.problems[-1]) if cfg.problems else "").serve()
        cfg = settle(configmod.load())
    mirrormod.on_stuck = lambda: (alive.why(f"The panel isn't answering ({cfg.panel}). A loose wire, or it's another panel."),
                                  alive.next_time("setup"))
    panel = make_panel(cfg)
    rotate = rotation_for(cfg, panel)
    size = logical_size(panel.native_size, rotate)
    log.info("first boot: asking for an account on %s (%dx%d)", panel.label, *size)

    fb = FirstBoot(size)
    fb.start()
    mirror = Mirror(ShellSource(fb), panel, rotate, cfg)
    stop = threading.Event()

    def finish():
        while not fb.done.wait(1):
            if mirror.done[1] is not None:
                alive.up()   # the form's up. However long you take over it, this start's a good one
        time.sleep(4)        # let the welcome frame reach the glass
        stop.set()
    threading.Thread(target=finish, daemon=True).start()
    try:
        mirror.run(stop)
    finally:
        fb.stop()
    log.info("first boot: account %s made", fb.values["name"])
