"""The invisible screen: Xvfb, a reader for its framebuffer, and a tiny window
manager that makes every window fill the panel.

Xvfb's -fbdir option keeps the whole screen in a memory-mapped XWD file.
Reading that file is how ghostink "sees" the session, with no screenshots
or X round-trips.
"""

import logging
import mmap
import os
import select
import shlex
import struct
import subprocess
import threading
import time

import numpy as np

from . import alive

log = logging.getLogger("ghostink.x")


def start_xvfb(display, size, fbdir):
    w, h = size
    os.makedirs(fbdir, exist_ok=True)
    cmd = ["Xvfb", f":{display}", "-screen", "0", f"{w}x{h}x24", "-fbdir", fbdir,
           "-nolisten", "tcp", "-noreset", "-dpi", "96", "-wr"]  # -wr: white root, no black flash
    log.info("starting %s", " ".join(cmd))
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    path = os.path.join(fbdir, "Xvfb_screen0")
    sock = f"/tmp/.X11-unix/X{display}"
    deadline = time.time() + 15
    while time.time() < deadline:
        if proc.poll() is not None:
            err = proc.stderr.read().decode(errors="replace")
            raise RuntimeError(f"Xvfb exited: {err.strip()[-400:]}")
        if os.path.exists(path) and os.path.exists(sock):
            return proc, path
        time.sleep(0.05)
    proc.kill()
    raise RuntimeError("Xvfb did not start within 15 s")


def pixels_to_gray(px, shifts):
    """uint32 pixels + [(mask, shift)] for R, G, B -> uint8 luminance."""
    (rm, rs), (gm, gs), (bm, bs) = shifts
    r = (px & rm) >> rs
    g = (px & gm) >> gs
    b = (px & bm) >> bs
    return ((r * 299 + g * 587 + b * 114) // 1000).astype(np.uint8)


class FrameSource:
    """Live view of Xvfb's screen as a gray numpy array."""

    def __init__(self, path):
        self._fh = open(path, "rb")
        self._mm = mmap.mmap(self._fh.fileno(), 0, access=mmap.ACCESS_READ)
        head = self._mm[:100]
        fmt = ">25I"
        if struct.unpack(fmt, head)[1] != 7:          # file_version is always 7
            fmt = "<25I"
        f = struct.unpack(fmt, head)
        header_size, depth, width, height = f[0], f[3], f[4], f[5]
        byte_order, bpp, bpl = f[7], f[11], f[12]
        red, green, blue, ncolors = f[14], f[15], f[16], f[19]
        if bpp != 32:
            raise RuntimeError(f"expected a 32-bit Xvfb framebuffer, got {bpp}-bit (depth {depth})")
        self.size = (width, height)
        self.offset = header_size + ncolors * 12
        self.bpl = bpl
        self.dtype = np.dtype("<u4" if byte_order == 0 else ">u4")
        if not (red and green and blue):       # header not filled in yet: Xvfb's 24-bit layout
            red, green, blue = 0xFF0000, 0x00FF00, 0x0000FF
        self.shifts = [(m, (m & -m).bit_length() - 1) for m in (red, green, blue)]

    def raw(self):
        """Copy of the current pixels as uint32 (h, w). Cheap enough to poll."""
        w, h = self.size
        buf = np.frombuffer(self._mm, dtype=self.dtype, count=(self.bpl // 4) * h, offset=self.offset)
        return buf.reshape(h, self.bpl // 4)[:, :w].copy()

    def gray(self, raw=None):
        return pixels_to_gray(self.raw() if raw is None else raw, self.shifts)

    def close(self):
        self._mm.close()
        self._fh.close()


class FullscreenWM(threading.Thread):
    """Smallest useful window manager: every top-level window is pinned to
    (0, 0) at full screen size, with no borders. Keyboard focus follows the
    pointer, which is parked in the middle, so the topmost window gets keys."""

    def __init__(self, display, size, stop):
        super().__init__(name="wm", daemon=True)
        self.display_name = f":{display}"
        self.size = size
        self.stop = stop

    def run(self):
        from Xlib import X, display as xdisplay, error

        d = xdisplay.Display(self.display_name)
        root = d.screen().root
        w, h = self.size
        catch = error.CatchError(error.BadAccess)
        root.change_attributes(event_mask=X.SubstructureRedirectMask | X.SubstructureNotifyMask, onerror=catch)
        d.sync()
        if catch.get_error():
            log.warning("another window manager is running; leaving windows alone")
            return
        root.warp_pointer(w // 2, h // 2)
        d.set_input_focus(X.PointerRoot, X.RevertToPointerRoot, X.CurrentTime)
        d.sync()

        def fill(win):
            try:
                win.configure(x=0, y=0, width=w, height=h, border_width=0)
            except Exception:  # window already gone
                pass

        while not self.stop.is_set():
            if not d.pending_events():
                select.select([d], [], [], 0.5)
                continue
            ev = d.next_event()
            if ev.type == X.MapRequest:
                fill(ev.window)
                ev.window.map()
                ev.window.raise_window()
            elif ev.type == X.ConfigureRequest:
                fill(ev.window)
            d.flush()


def session_command(cfg):
    if cfg.session.strip() == "xterm":
        return ["xterm", "-ls", "-fa", cfg.font, "-fs", str(cfg.font_size),
                "-bg", "white", "-fg", "black", "+sb", "-bw", "0",
                "-xrm", "XTerm*cursorBlink: false",
                "-xrm", "XTerm*internalBorder: 3",
                "-xrm", "XTerm*visualBell: false",
                "-xrm", "XTerm*selectToClipboard: true",
                "-title", "ghostink"]
    return shlex.split(cfg.session)


class Session(threading.Thread):
    """Keeps the session command running; restarts it when it exits
    (so typing `exit` gives you a fresh shell, like a console would)."""

    def __init__(self, cfg, stop):
        super().__init__(name="session", daemon=True)
        self.cfg = cfg
        self.stop = stop
        self.proc = None

    def run(self):
        env = alive.outside(DISPLAY=f":{self.cfg.display}")
        env.setdefault("LANG", "C.UTF-8")
        cmd = session_command(self.cfg)
        while not self.stop.is_set():
            log.info("session: %s", " ".join(cmd))
            started = time.time()
            try:
                self.proc = subprocess.Popen(cmd, env=env, cwd=os.path.expanduser("~"))
            except FileNotFoundError:
                log.error("session command not found: %s", cmd[0])
                self.stop.wait(10)
                continue
            while self.proc.poll() is None and not self.stop.is_set():
                time.sleep(0.2)
            if self.stop.is_set():
                break
            # Don't spin if the command dies instantly.
            if time.time() - started < 2:
                self.stop.wait(3)

    def terminate(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(3)
            except subprocess.TimeoutExpired:
                self.proc.kill()
