"""A pretend panel that writes PNGs, for working on a desktop or in CI.

It sleeps like a real panel would (about 0.35 s partial, 2 s full), so
the refresh policy behaves the way it will on hardware. Every frame lands in
mock_dir as latest.png, plus a numbered copy, and refresh.log records which
kind of refresh each one was.
"""

import os
import time

import numpy as np
from PIL import Image

from .base import Panel


class MockPanel(Panel):
    name = "mock"
    supports_partial = True

    def __init__(self, size=(400, 300), out_dir="/tmp/ghostink-mock", partial_s=0.35, full_s=2.0, hang=False):
        self.native_size = tuple(size)
        self.label = f"Simulated panel ({size[0]}x{size[1]})"
        self.out_dir = out_dir
        self.partial_s = partial_s
        self.full_s = full_s
        self.hang = hang          # behave like a wrong/missing panel whose BUSY never clears
        self._awake = False
        self.count = 0
        self.history = []
        os.makedirs(out_dir, exist_ok=True)

    @property
    def awake(self):
        return self._awake

    def _write(self, buf, kind):
        if self.hang:
            while True:
                time.sleep(1)
        w, h = self.native_size
        row = (w + 7) // 8
        bits = np.unpackbits(np.frombuffer(bytes(buf), dtype=np.uint8).reshape(h, row), axis=1)[:, :w]
        img = Image.fromarray((bits * 255).astype(np.uint8), "L")
        time.sleep(self.full_s if kind == "full" else self.partial_s)
        self.count += 1
        self.history.append(kind)
        img.save(os.path.join(self.out_dir, "latest.png"))
        img.save(os.path.join(self.out_dir, f"frame-{self.count:04d}-{kind}.png"))
        with open(os.path.join(self.out_dir, "refresh.log"), "a") as fh:
            fh.write(f"{time.strftime('%H:%M:%S')} {self.count:04d} {kind}\n")
        self._awake = True

    def show_full(self, buf):
        self._write(buf, "full")

    def show_partial(self, buf, bbox=None):
        self._write(buf, "partial" if self._awake else "full")

    def sleep(self):
        if self._awake:
            with open(os.path.join(self.out_dir, "refresh.log"), "a") as fh:
                fh.write(f"{time.strftime('%H:%M:%S')} sleep\n")
        self._awake = False
