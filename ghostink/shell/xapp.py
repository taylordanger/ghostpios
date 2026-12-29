"""GUI programs in shell windows.

Each window gets its own private, invisible X screen (Xvfb). The program runs
there full screen; ghostink reads the screen's memory, turns it 1-bit and
pastes it into the shell's frame. Keys and the mouse go back in with XTest, as
if typed and clicked.

At 100% that screen's exactly the size of the window's inside, which on a small
panel is no size at all: a browser's own bars take up half of it. So it can be
zoomed out. Then the program gets a bigger screen, and it's the picture of it
that's made smaller, bars and all.

Blinking text cursors would cost a refresh every half second forever, so
once you stop typing, changes too small to matter are left for later.
"""

import json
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
from ..xserver import FrameSource, FullscreenWM, refill, resize_screen, start_xvfb
from .apps import App
from .gfx import B, F12, F12B
from .keys import LEFTALT, LEFTCTRL, LEFTSHIFT

log = logging.getLogger("ghostink.xapp")

EVDEV_TO_X = 8
BUTTON = {"left": 1, "middle": 2, "right": 3}
CTRLS = {29, 97}
BLINK_QUIET_S = 2.5      # after this long without input...
BLINK_MAX_PX = 80        # ...changes up to this many pixels wait for something bigger
SHARP_AT = 160           # sharp mode: darker than this is ink. A little bold, so thin text holds up
# Browsers get both: crisp letters, and pictures and video in dots. Other mostly-text programs start sharp, and the rest
# in dots all over (smoother shading). ctrl+alt+D goes round them.
DOTS, SHARP, BOTH = LOOKS = ("dots", "sharp", "both")
BROWSERS = {"chromium", "chromium-browser", "firefox", "firefox-esr", "netsurf", "netsurf-gtk", "netsurf-gtk3", "dillo"}
SHARP_PROGRAMS = {"mousepad", "thonny", "geany", "galculator"}
CHROMIUM = {"chromium", "chromium-browser"}
CHROMIUM_WANTS = 500     # it won't draw itself any narrower than this: what doesn't fit is cut off
ZOOMS = (100, 80, 67, 57, 50, 40, 33)
BIGGEST = 2560, 1600     # no screen's ever made bigger than this
KEPT = os.path.expanduser("~/.local/share/ghostink/programs.json")
CELL = 8                 # looking for pictures, this many dots at a time
SETTLE_S = 0.35          # a program that's been given another size takes a moment to draw itself at it
F11 = 87


def kept():
    """What's remembered about each program: {"chromium": {"zoom": 50}}."""
    try:
        with open(KEPT, encoding="utf-8") as fh:
            out = json.load(fh)
        return {k: v for k, v in out.items() if isinstance(v, dict)} if isinstance(out, dict) else {}
    except (OSError, ValueError):
        return {}


def keep(ident, **what):
    out = kept()
    out[ident] = dict(out.get(ident, {}), **what)
    try:
        os.makedirs(os.path.dirname(KEPT), exist_ok=True)
        with open(KEPT + ".tmp", "w", encoding="utf-8") as fh:
            json.dump(out, fh, indent=1)
        os.replace(KEPT + ".tmp", KEPT)
    except OSError as exc:
        log.info("couldn't remember that: %s", exc)


def _round(cells):
    """Each cell and the eight round it, on average. Over the edge there's more of the same."""
    p = np.pad(cells.astype(np.float32), 1, mode="edge")
    p = p[:-2] + p[1:-1] + p[2:]
    return (p[:, :-2] + p[:, 1:-1] + p[:, 2:]) / 9


def both(gray, at):
    """Letters sharp and pictures in dots, on the same page. Wherever most of a patch is neither light nor dark, and most of
    what's round it too, that's a picture. A line of small letters can look like one, but there's paper above and below it."""
    h, w = gray.shape
    middling = ((gray > 45) & (gray < 210)).astype(np.uint16)
    rows, cols = np.arange(0, h, CELL), np.arange(0, w, CELL)
    much = np.add.reduceat(np.add.reduceat(middling, rows, axis=0), cols, axis=1) / (CELL * CELL)
    pic = _round(much) > 0.5
    pic |= (_round(pic) > 0) & (much > 0.2)                            # the edges of one
    where = np.repeat(np.repeat(pic, CELL, axis=0), CELL, axis=1)[:h, :w]
    return np.where(where, gray_to_mono(gray, 128, "bayer"), gray >= at)


def free_display(start=20):
    for n in range(start, start + 80):
        if not os.path.exists(f"/tmp/.X{n}-lock") and not os.path.exists(f"/tmp/.X11-unix/X{n}"):
            return n
    raise RuntimeError("no free X display number")


class XApp(App):
    kind = "x"
    esc_closes = False
    zooms = True                 # the shell has buttons for that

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
        self.look = BOTH if prog in BROWSERS else SHARP if prog in SHARP_PROGRAMS else DOTS
        self.view = self.room = size or shell.content_size()                # the window's inside: how it is, and how it should be
        zoom = kept().get(self.ident, {}).get("zoom")
        self.zoom = zoom if zoom in ZOOMS else 67 if prog in CHROMIUM and self.view[0] < CHROMIUM_WANTS else 100
        self.hides = prog in CHROMIUM                                       # F11 gets rid of its bars
        self.hidden = False
        self.quiet_until = 0.0
        self.stop = threading.Event()
        self.display = free_display()
        self.fbdir = tempfile.mkdtemp(prefix="ghostink-x-")
        # the program's screen: how big it can get, and how big it is
        self.most = tuple(min(big, round(max(whole, side) * 100 / ZOOMS[-1])) for big, whole, side in zip(BIGGEST, (shell.W, shell.H), self.view))
        self.size = self._size()
        self.xvfb, path = start_xvfb(self.display, self.most, self.fbdir)
        self.fs = FrameSource(path)
        self.xd = None
        resize_screen(self._x(), *self.size)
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
        self.shown = None            # bool array last pasted into the shell's frame
        self.pending = None
        self.raw_seen = None
        self.lock = threading.Lock()
        self.pointer = (self.size[0] // 2, self.size[1] // 2)

    # -- how big ------------------------------------------------------------------
    def _size(self):
        return tuple(min(most, round(side * 100 / self.zoom)) for side, most in zip(self.view, self.most))

    def zoom_by(self, steps):
        """Out for more of it, smaller (+1), or in (-1). False if that's as far as it goes."""
        i = ZOOMS.index(self.zoom) + steps
        if not 0 <= i < len(ZOOMS):
            return False
        self.zoom = ZOOMS[i]
        keep(self.ident, zoom=self.zoom)
        self._fit()
        return True

    def _fit(self):
        """The program's screen, the right size for the room there is and the zoom."""
        self.view = self.room
        size = self._size()
        if size == self.size:
            return
        self.size = self.wm.size = size
        try:
            resize_screen(self._x(), *size)
            refill(self._x())
        except Exception as exc:  # noqa: BLE001  a gone X server mustn't break the shell
            log.info("resizing: %s", exc)
        self.pointer = None
        self.raw_seen = None
        self.quiet_until = time.monotonic() + SETTLE_S

    def bars(self, on):
        """Its own bars, if it's something that can do without them."""
        if self.hides and self.hidden == on:
            self._tap(F11)
            self.hidden = not on

    def _tap(self, code):
        self._fake("kdown", code + EVDEV_TO_X)
        self._fake("kup", code + EVDEV_TO_X)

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
        """The program's screen, as big as the window, as 1-bit. True = white."""
        raw = self.fs.raw(self.size)
        gray = self.fs.gray(raw)
        at = SHARP_AT
        if self.size != self.view:
            gray = np.asarray(Image.fromarray(gray).resize(self.view, Image.BOX))
            at += min(40, round(40 * (100 / self.zoom - 1)))         # a thin line that's been shrunk is a pale one
        if self.look == DOTS:
            return raw, gray_to_mono(gray, 128, "bayer")
        return raw, both(gray, at) if self.look == BOTH else gray_to_mono(gray, at, "off")

    @property
    def sharp(self):
        return self.look == SHARP

    def next_look(self):
        """Dots, sharp, or some of each."""
        self.look = LOOKS[(LOOKS.index(self.look) + 1) % len(LOOKS)]
        self.raw_seen = None                 # look again now, even if nothing moved
        return self.look

    # -- app interface -------------------------------------------------------------
    def tick(self, now):
        if self.proc.poll() is not None and now - self.started > 1:
            # Some launchers hand off to another process and exit: keep the window
            # while anything is still drawn on the screen.
            if self.shown is None or self.shown.all():
                self.finished = True
                return True
        if self.room != self.view:           # it's got more room, or less: full panel, split view, the other screen
            self._fit()
        if now < self.quiet_until:
            return False
        if self.raw_seen is not None and np.array_equal(self.fs.raw(self.size), self.raw_seen):
            return False
        raw, mono = self._frame()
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
        if x1 - x0 >= 40 and y1 - y0 >= 40:
            self.room = x1 - x0, y1 - y0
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
        self._tap(ev.code)
        if ev.code == F11 and not mods and self.hides:
            self.hidden = not self.hidden
        for m in reversed(mods):
            self._fake("kup", m + EVDEV_TO_X)
        return False          # the program redraws; tick() notices

    def mouse(self, kind, x, y, button=""):
        x, y = (max(0, min(size - 1, int((at + 0.5) * size / view))) for at, size, view in zip((x, y), self.size, self.view))
        if (x, y) != self.pointer:
            self.pointer = (x, y)
            self._fake("motion", x=x, y=y)
        if kind in ("down", "up") and button in BUTTON:
            self._fake("bdown" if kind == "down" else "bup", BUTTON[button])
        return False

    def wheel(self, steps, x, y):
        self.mouse("move", x, y)
        btn = 4 if steps > 0 else 5
        ctrl = self.shell.keyboard.held & CTRLS                       # held down, it's how you zoom a page
        if ctrl:
            self._fake("kdown", LEFTCTRL + EVDEV_TO_X)
        for _ in range(min(10, abs(steps))):
            self._fake("bdown", btn)
            self._fake("bup", btn)
        if ctrl:
            self._fake("kup", LEFTCTRL + EVDEV_TO_X)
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
