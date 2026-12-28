"""GUI programs in shell windows.

Each window gets its own private, invisible X screen (Xvfb) exactly the size
of the window's inside. The program runs there full screen; ghostink reads
the screen's memory, dithers it to 1-bit and pastes it into the shell's
frame. Keys and the mouse go back in with XTest, as if typed and clicked.

Blinking text cursors would cost a refresh every half second forever, so
once you stop typing, changes too small to matter are left for later.
"""

import logging
import os
import shutil
import signal
import subprocess
import tempfile
import threading
import time

import numpy as np
from PIL import Image

from .. import alive
from ..panels.base import gray_to_mono
from ..xserver import FrameSource, FullscreenWM, start_xvfb
from .apps import App
from .gfx import B, F12, F12B
from .keys import LEFTALT, LEFTCTRL, LEFTSHIFT

log = logging.getLogger("ghostink.xapp")

EVDEV_TO_X = 8
BUTTON = {"left": 1, "middle": 2, "right": 3}
BLINK_QUIET_S = 2.5      # after this long without input...
BLINK_MAX_PX = 80        # ...changes up to this many pixels wait for something bigger
SHARP_AT = 160           # sharp mode: darker than this is ink. A little bold, so thin text holds up
# Mostly-text programs start in sharp mode (crisp letters); the rest dither (smoother
# pictures and shading). ctrl+alt+D flips a window between the two.
SHARP_PROGRAMS = {"chromium", "chromium-browser", "firefox", "firefox-esr", "netsurf", "netsurf-gtk",
                  "netsurf-gtk3", "dillo", "mousepad", "thonny", "geany", "galculator"}
CHROMIUM = {"chromium", "chromium-browser"}


def free_display(start=20):
    for n in range(start, start + 80):
        if not os.path.exists(f"/tmp/.X{n}-lock") and not os.path.exists(f"/tmp/.X11-unix/X{n}"):
            return n
    raise RuntimeError("no free X display number")


class XApp(App):
    kind = "x"
    esc_closes = False

    def __init__(self, shell, command, title="program", ident=None, size=None):
        super().__init__(shell)
        if not shutil.which("Xvfb"):
            raise RuntimeError("needs xvfb (sudo apt install xvfb)")
        self.title = title
        self.ident = ident or command[0]
        prog = os.path.basename(command[0])
        if prog in CHROMIUM and "--disable-smooth-scrolling" not in command:
            command = [command[0], "--disable-smooth-scrolling", *command[1:]]    # pages jump, not glide
        self.command = command
        self.sharp = prog in SHARP_PROGRAMS
        self.size = size or shell.content_size()
        self.stop = threading.Event()
        self.display = free_display()
        self.fbdir = tempfile.mkdtemp(prefix="ghostink-x-")
        self.xvfb, path = start_xvfb(self.display, self.size, self.fbdir)
        self.fs = FrameSource(path)
        self.wm = FullscreenWM(self.display, self.size, self.stop)
        self.wm.start()
        try:
            from ..desktop import apply_tweaks
            apply_tweaks()               # GTK: no blinking cursors, no animations
        except Exception:  # noqa: BLE001
            pass
        env = alive.outside(DISPLAY=f":{self.display}", GDK_BACKEND="x11", QT_QPA_PLATFORM="xcb",
                   NO_AT_BRIDGE="1", XCURSOR_SIZE="16")
        env.pop("WAYLAND_DISPLAY", None)
        log.info("starting %s on :%d (%dx%d)", " ".join(command), self.display, *self.size)
        self.proc = subprocess.Popen(command, env=env, cwd=os.path.expanduser("~"),
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        self.started = time.monotonic()
        self.xd = None
        self.shown = None            # bool array last pasted into the shell's frame
        self.pending = None
        self.raw_seen = None
        self.lock = threading.Lock()
        self.pointer = (self.size[0] // 2, self.size[1] // 2)

    # -- X side ------------------------------------------------------------------
    def _x(self):
        if self.xd is None:
            from Xlib import display as xdisplay
            self.xd = xdisplay.Display(f":{self.display}")
        return self.xd

    def _fake(self, kind, detail=0, x=None, y=None):
        try:
            from Xlib import X
            from Xlib.ext import xtest
            d = self._x()
            if kind == "motion":
                xtest.fake_input(d, X.MotionNotify, x=int(x), y=int(y))
            else:
                xtest.fake_input(d, {"kdown": X.KeyPress, "kup": X.KeyRelease,
                                     "bdown": X.ButtonPress, "bup": X.ButtonRelease}[kind], detail)
            d.sync()
        except Exception as exc:  # noqa: BLE001  a gone X server mustn't break the shell
            log.debug("xtest: %s", exc)

    def _frame(self):
        """The program's screen as 1-bit, True = white."""
        raw = self.fs.raw()
        gray = self.fs.gray(raw)
        if self.sharp:
            return raw, gray_to_mono(gray, SHARP_AT, "off")
        return raw, gray_to_mono(gray, 128, "bayer")

    def toggle_sharp(self):
        """Crisp text (sharp) or smoother pictures (dither)."""
        self.sharp = not self.sharp
        self.raw_seen = None                 # look again now, even if nothing moved
        return self.sharp

    # -- app interface -------------------------------------------------------------
    def tick(self, now):
        if self.proc.poll() is not None and now - self.started > 1:
            # Some launchers hand off to another process and exit: keep the window
            # while anything is still drawn on the screen.
            if self.shown is None or self.shown.all():
                self.finished = True
                return True
        raw, mono = self._frame()
        if self.raw_seen is not None and np.array_equal(raw, self.raw_seen):
            return False
        self.raw_seen = raw
        if self.shown is not None and mono.shape == self.shown.shape:
            changed = int((mono != self.shown).sum())
            if changed == 0:
                return False
            quiet = now - self.shell.last_input > BLINK_QUIET_S
            if quiet and changed <= BLINK_MAX_PX:
                self.raw_seen = None          # look again next tick; don't redraw for a blink
                return False
        with self.lock:
            self.shown = mono
        return True

    def draw(self, img, d, box, focused):
        x0, y0, x1, y1 = box
        with self.lock:
            mono = self.shown
        if mono is None:
            d.text(((x0 + x1) // 2, (y0 + y1) // 2 - 6), f"starting {self.title}...", font=F12B, fill=B,
                   anchor="ma")
            return
        h = min(mono.shape[0], y1 - y0)
        w = min(mono.shape[1], x1 - x0)
        tile = Image.fromarray((mono[:h, :w] * 255).astype(np.uint8), "L").convert("1")
        img.paste(tile, (x0, y0))
        if not focused:
            d.text((x1 - 2, y1 - 13), "alt+arrows: focus", font=F12, fill=B, anchor="ra")

    def key(self, ev):
        mods = []
        if ev.ctrl:
            mods.append(LEFTCTRL)
        if ev.alt:
            mods.append(LEFTALT)
        if ev.shift or (ev.char and ev.char.isalpha() and ev.char.isupper()):
            mods.append(LEFTSHIFT)
        for m in mods:
            self._fake("kdown", m + EVDEV_TO_X)
        self._fake("kdown", ev.code + EVDEV_TO_X)
        self._fake("kup", ev.code + EVDEV_TO_X)
        for m in reversed(mods):
            self._fake("kup", m + EVDEV_TO_X)
        return False          # the program redraws; tick() notices

    def mouse(self, kind, x, y, button=""):
        x = max(0, min(self.size[0] - 1, x))
        y = max(0, min(self.size[1] - 1, y))
        if (x, y) != self.pointer:
            self.pointer = (x, y)
            self._fake("motion", x=x, y=y)
        if kind in ("down", "up") and button in BUTTON:
            self._fake("bdown" if kind == "down" else "bup", BUTTON[button])
        return False

    def wheel(self, steps, x, y):
        self.mouse("move", x, y)
        btn = 4 if steps > 0 else 5
        for _ in range(min(10, abs(steps))):
            self._fake("bdown", btn)
            self._fake("bup", btn)
        return False

    def close(self):
        self.stop.set()
        try:
            os.killpg(self.proc.pid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            pass
        try:
            self.proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(self.proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        if self.xd is not None:
            try:
                self.xd.close()
            except Exception:  # noqa: BLE001
                pass
        self.xvfb.terminate()
        try:
            self.xvfb.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.xvfb.kill()
        self.fs.close()
        shutil.rmtree(self.fbdir, ignore_errors=True)
