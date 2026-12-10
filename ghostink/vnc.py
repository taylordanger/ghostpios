"""A minimal VNC (RFB 3.8) client that keeps a local copy of a screen.

Desktop mode reads the Pi desktop through wayvnc on 127.0.0.1, because
wayvnc already knows how to capture a labwc output and only sends the parts
that changed. Only "None" security and Raw encoding are supported, which is
all a localhost link needs. The interface matches xserver.FrameSource, so
the mirror doesn't care which one it's reading.
"""

import logging
import socket
import struct
import threading
import time

import numpy as np

from .xserver import pixels_to_gray

log = logging.getLogger("ghostink.vnc")

RAW = 0
DESKTOP_SIZE = -223


class VNCError(RuntimeError):
    pass


class VNCSource:
    shifts = [(0xFF0000, 16), (0x00FF00, 8), (0x0000FF, 0)]

    def __init__(self, host="127.0.0.1", port=5910, timeout=20):
        self.sock = self._connect(host, port, timeout)
        self.lock = threading.Lock()
        self.alive = True
        self.updates = 0
        self._handshake()
        self.thread = threading.Thread(target=self._reader, name="vnc", daemon=True)
        self.thread.start()

    # -- connection -------------------------------------------------------
    @staticmethod
    def _connect(host, port, timeout):
        deadline = time.time() + timeout
        while True:
            try:
                return socket.create_connection((host, port), timeout=5)
            except OSError:
                if time.time() > deadline:
                    raise VNCError(f"no VNC server on {host}:{port}")
                time.sleep(0.25)

    def _recv(self, n):
        buf = bytearray()
        while len(buf) < n:
            chunk = self.sock.recv(n - len(buf))
            if not chunk:
                raise VNCError("connection closed")
            buf += chunk
        return bytes(buf)

    def _handshake(self):
        self.sock.settimeout(10)
        version = self._recv(12)
        if not version.startswith(b"RFB "):
            raise VNCError(f"not a VNC server: {version!r}")
        self.sock.sendall(b"RFB 003.008\n")
        (count,) = struct.unpack("B", self._recv(1))
        if count == 0:
            (n,) = struct.unpack(">I", self._recv(4))
            raise VNCError("server refused: " + self._recv(n).decode(errors="replace"))
        types = self._recv(count)
        if 1 not in types:
            raise VNCError(f"server wants a password (security types {list(types)}); "
                           "ghostink's private wayvnc must run with enable_auth=false")
        self.sock.sendall(b"\x01")
        (result,) = struct.unpack(">I", self._recv(4))
        if result != 0:
            raise VNCError("security handshake failed")
        self.sock.sendall(b"\x01")  # ClientInit: shared
        w, h = struct.unpack(">HH", self._recv(4))
        self._recv(16)  # server pixel format; we set our own below
        (name_len,) = struct.unpack(">I", self._recv(4))
        self.name = self._recv(name_len).decode(errors="replace")
        self._resize(w, h)
        # 32 bpp, depth 24, little-endian, true colour, 0x00RRGGBB
        pf = struct.pack(">BBBBHHHBBBxxx", 32, 24, 0, 1, 255, 255, 255, 16, 8, 0)
        self.sock.sendall(struct.pack(">Bxxx", 0) + pf)
        encodings = [RAW, DESKTOP_SIZE]
        self.sock.sendall(struct.pack(">BxH", 2, len(encodings)) + struct.pack(f">{len(encodings)}i", *encodings))
        self._request(incremental=False)
        self.sock.settimeout(None)
        log.info("connected to %s (%dx%d)", self.name, w, h)

    def _resize(self, w, h):
        with self.lock:
            self.size = (w, h)
            self.fb = np.full((h, w), 0xFFFFFF, dtype="<u4")

    def _request(self, incremental=True):
        w, h = self.size
        self.sock.sendall(struct.pack(">BBHHHH", 3, 1 if incremental else 0, 0, 0, w, h))

    # -- updates ----------------------------------------------------------
    def _reader(self):
        try:
            while self.alive:
                (msg,) = struct.unpack("B", self._recv(1))
                if msg == 0:
                    self._framebuffer_update()
                    self._request(incremental=True)
                elif msg == 1:  # colour map: not used in true-colour mode
                    _pad, _first, n = struct.unpack(">BHH", self._recv(5))
                    self._recv(n * 6)
                elif msg == 2:  # bell
                    continue
                elif msg == 3:  # clipboard
                    self._recv(3)
                    (n,) = struct.unpack(">I", self._recv(4))
                    self._recv(n)
                else:
                    raise VNCError(f"unexpected server message {msg}")
        except (OSError, VNCError) as exc:
            if self.alive:
                log.error("VNC link lost: %s", exc)
            self.alive = False

    def _framebuffer_update(self):
        _, nrects = struct.unpack(">BH", self._recv(3))
        for _ in range(nrects):
            x, y, w, h, enc = struct.unpack(">HHHHi", self._recv(12))
            if enc == RAW:
                data = self._recv(w * h * 4)
                block = np.frombuffer(data, dtype="<u4").reshape(h, w)
                with self.lock:
                    self.fb[y:y + h, x:x + w] = block
            elif enc == DESKTOP_SIZE:
                log.info("desktop resized to %dx%d", w, h)
                self._resize(w, h)
            else:
                raise VNCError(f"server sent unrequested encoding {enc}")
        self.updates += 1

    # -- FrameSource interface -----------------------------------------------
    def raw(self):
        if not self.alive:
            raise VNCError("VNC link lost")
        with self.lock:
            return self.fb.copy()

    def gray(self, raw=None):
        return pixels_to_gray(self.raw() if raw is None else raw, self.shifts)

    def close(self):
        self.alive = False
        try:
            self.sock.close()
        except OSError:
            pass
