"""Desktop mode: the real Raspberry Pi desktop, on an invisible screen exactly
the size of the panel.

  * The Pi's own labwc session starts with the wlroots *headless* backend
    (a screen that exists only in memory) plus the *libinput* backend, so
    keyboards, mice and touchscreens plugged into the Pi work normally.
  * wlr-randr sizes that screen to the panel.
  * A private wayvnc, bound to 127.0.0.1 with no password and remote input
    disabled, exposes the pixels. ghostink reads them over VNC and mirrors
    them to the panel.

Nothing about the desktop itself is modified, so it is the same desktop you
would get on HDMI, at a very small size.
"""

import glob
import logging
import os
import shlex
import signal
import subprocess
import tempfile
import time

from . import alive
from .vnc import VNCSource

log = logging.getLogger("ghostink.desktop")

PI_SESSION_FILE = "/etc/ghostink/pi-session"   # written by `install.sh --desktop`
SESSION_DIR = "/usr/share/wayland-sessions"
KNOWN_PI_SESSIONS = ["LXDE-pi-labwc", "rpd-labwc"]


def _session_exec(name):
    path = os.path.join(SESSION_DIR, f"{name}.desktop")
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            if line.startswith("Exec="):
                return [a for a in shlex.split(line[5:].strip()) if not a.startswith("%")]
    return None


def desktop_command(cfg):
    if cfg.desktop_session:
        return shlex.split(cfg.desktop_session)
    names = []
    if os.path.exists(PI_SESSION_FILE):
        with open(PI_SESSION_FILE, encoding="utf-8") as fh:
            names.append(fh.read().strip())
    for name in names + KNOWN_PI_SESSIONS:
        cmd = name and _session_exec(name)
        if cmd and name != "ghostink":
            return cmd
    return ["labwc", "-m"]  # -m: merge /etc/xdg/labwc, where the Pi keeps its desktop config


def apply_tweaks():
    """No blinking cursors or animations: on e-paper every blink is a refresh."""
    path = os.path.expanduser("~/.config/gtk-3.0/settings.ini")
    wanted = {"gtk-cursor-blink": "false", "gtk-enable-animations": "false"}
    lines = []
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            lines = fh.read().splitlines()
    present = {ln.split("=", 1)[0].strip() for ln in lines if "=" in ln}
    missing = [f"{k}={v}" for k, v in wanted.items() if k not in present]
    if not missing:
        return
    if "[Settings]" not in (ln.strip() for ln in lines):
        lines = ["[Settings]"] + lines
    idx = next(i for i, ln in enumerate(lines) if ln.strip() == "[Settings]")
    lines[idx + 1:idx + 1] = missing
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    log.info("desktop tweaks: %s", ", ".join(missing))


class Desktop:
    def __init__(self, cfg, size):
        self.cfg = cfg
        self.size = size
        self.comp = None
        self.vnc = None
        self.source = None
        self.tmp = tempfile.mkdtemp(prefix="ghostink-desktop-")

    def _runtime_dir(self):
        rd = os.environ.get("XDG_RUNTIME_DIR")
        if rd and os.path.isdir(rd):
            return rd
        rd = os.path.join(self.tmp, "run")
        os.makedirs(rd, mode=0o700, exist_ok=True)
        return rd

    @staticmethod
    def _sockets(rd):
        return {p for p in glob.glob(os.path.join(rd, "wayland-*")) if not p.endswith(".lock")}

    def _wl(self, *args, check=True):
        return subprocess.run(["wlr-randr", *args], env=self.env, capture_output=True, text=True, check=check, timeout=10)

    def start(self):
        cfg = self.cfg
        if cfg.desktop_tweaks:
            apply_tweaks()
        rd = self._runtime_dir()
        before = self._sockets(rd)
        env = alive.outside(XDG_RUNTIME_DIR=rd, XDG_SESSION_TYPE="wayland",
                   WLR_BACKENDS=cfg.desktop_backends, WLR_HEADLESS_OUTPUTS="1",
                   WLR_LIBINPUT_NO_DEVICES="1")
        env.pop("WAYLAND_DISPLAY", None)
        env.pop("DISPLAY", None)
        if cfg.desktop_renderer:
            env["WLR_RENDERER"] = cfg.desktop_renderer
        cmd = desktop_command(cfg)
        log.info("starting desktop: %s (backends %s)", " ".join(cmd), cfg.desktop_backends)
        self.comp = subprocess.Popen(cmd, env=env, start_new_session=True)

        deadline = time.time() + 30
        new = set()
        while time.time() < deadline and not new:
            if self.comp.poll() is not None:
                raise RuntimeError(f"desktop exited during startup (status {self.comp.returncode})")
            new = self._sockets(rd) - before
            time.sleep(0.1)
        if not new:
            raise RuntimeError("desktop started but never opened a Wayland socket")
        self.env = dict(env, WAYLAND_DISPLAY=os.path.basename(sorted(new)[0]))
        log.info("desktop is up on %s", self.env["WAYLAND_DISPLAY"])

        output = self._size_output()
        conf = os.path.join(self.tmp, "wayvnc.conf")
        with open(conf, "w") as fh:
            fh.write(f"address=127.0.0.1\nport={cfg.vnc_port}\nenable_auth=false\n")
        vnc_cmd = ["wayvnc", "-C", conf, "--render-cursor", "--disable-input", "-o", output,
                   "127.0.0.1", str(cfg.vnc_port)]
        self.vnc = subprocess.Popen(vnc_cmd, env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        self.source = VNCSource("127.0.0.1", cfg.vnc_port)
        if self.source.size != tuple(self.size):
            log.warning("desktop is %dx%d, panel wants %dx%d", *self.source.size, *self.size)
        return self.source

    def _size_output(self):
        w, h = self.size
        deadline = time.time() + 15
        while True:
            res = self._wl(check=False)
            names = [ln.split()[0] for ln in res.stdout.splitlines() if ln and not ln[0].isspace()]
            if names:
                break
            if time.time() > deadline:
                raise RuntimeError("desktop has no screen to draw on (wlr-randr found no outputs)")
            time.sleep(0.2)
        name = names[0]
        self._wl("--output", name, "--custom-mode", f"{w}x{h}", "--scale", "1")
        log.info("screen %s set to %dx%d", name, w, h)
        return name

    def alive(self):
        return (self.comp is not None and self.comp.poll() is None
                and self.vnc is not None and self.vnc.poll() is None
                and self.source is not None and self.source.alive)

    def stop(self):
        if self.source:
            self.source.close()
        for proc, group in ((self.vnc, False), (self.comp, True)):
            if proc is None or proc.poll() is not None:
                continue
            try:
                if group:
                    os.killpg(proc.pid, signal.SIGTERM)
                else:
                    proc.terminate()
                proc.wait(5)
            except (ProcessLookupError, subprocess.TimeoutExpired):
                try:
                    os.killpg(proc.pid, signal.SIGKILL) if group else proc.kill()
                except ProcessLookupError:
                    pass
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)
