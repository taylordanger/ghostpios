"""Somebody playing Game Boo on a pretend panel, for test_boo.py and test_super.py.

Set HOME before importing this, and hand it what fake_epdconfig.install gave you.
"""

import queue
import threading
import time

import fake_ssd1683
import numpy as np
from ghostink.panels import waveshare as WS
from ghostink.shell import gameboo as G
from ghostink.shell import speedtest as S

# what the speed test would have found out about it
KNOWN = {"dead_ms": 4.0, "was_ms": 95.0, "quick": True, "black": 1, "wire_20mhz": {"clean": True},
         "frame_ms": {"50": 20.0, "75": 13.33, "100": 10.0, "125": 8.0}}
CODE = {"esc": 1, "enter": 28, "left": 105, "right": 106, "up": 103, "down": 108, "x": 45, "z": 44, "a": 30, "s": 31, "q": 16, "w": 17, "tab": 15,
        "c": 46, "v": 47, "p": 25, "r": 19, "f": 33, "-": 12, "=": 13}
wire = None                                                           # fake_epdconfig's


def until(what, s=8):
    end = time.monotonic() + s
    while time.monotonic() < end:
        if what():
            return True
        time.sleep(0.02)
    return False


def make_panel(chip):
    fake_ssd1683.install(wire, chip)
    panel = WS.WavesharePanel("waveshare-4in2-v2", WS.PROFILES["waveshare-4in2-v2"])
    panel._load = lambda: None
    panel._epd = __import__("waveshare_epd.epd4in2_V2", fromlist=["EPD"]).EPD()
    return panel


class Sat:
    """Somebody playing."""

    def __init__(self, order, flip=False, known=KNOWN, **chip):
        S.keep(known)
        self.chip = fake_ssd1683.Chip(**{"dead_ms": 20, "black_ms": 30, **chip})
        self.panel, self.flip = make_panel(self.chip), flip
        self.keys, self.held = queue.Queue(), queue.Queue()
        self.live = G.Live(self.keys, self.held, order, None, self.panel.name, flip)
        self.thread = threading.Thread(target=self.live, args=(self.show, self.panel), daemon=True)
        self.thread.start()

    def show(self, img):
        mono = np.asarray(img.convert("1"), dtype=bool)
        self.panel.show_full(self.panel.encode(mono[::-1, ::-1] if self.flip else mono))

    def playing(self):
        return until(lambda: self.live.flashed and self.live.eng.state.pictures > 5)

    def hold(self, name, down=True):
        self.held.put((CODE[name], down))

    def tap(self, name, s=0.06):
        self.hold(name)
        time.sleep(s)
        self.hold(name, False)

    def ink(self):
        ink = self.chip.ink > 0.5
        return ink[::-1, ::-1] if self.flip else ink

    def right(self, s=5):
        """Does the ink settle on what it's meant to show?"""
        return until(lambda: (self.ink() == np.unpackbits(self.live._page(), axis=1)).all(), s)

    def says(self, text):
        return until(lambda: text in self.live.words)

    def over(self, s=12):
        self.thread.join(s)
        return not self.thread.is_alive()

    def leave(self):
        self.tap("esc")
        time.sleep(0.5)
        for k in ("up", "enter"):
            self.keys.put(k)
        return self.over()
