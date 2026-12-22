"""GhostPiOS's senses: where it is, how it's held, what the air is like.

One hub for the whole shell. Everything here is optional: with nothing wired
up it costs a look at the I2C bus now and then. `senses = demo` in
ghostink.txt makes it all up, so every screen can be tried before buying a part.
"""

import json
import logging
import math
import os
import threading
import time

from . import i2c
from .gps import GPS, saved_choice
from .motion import Frame, Gestures

log = logging.getLogger("ghostink.senses")

GESTURES = ("shake", "facedown", "lift", "flip", "tilt")
AIR_EVERY_S = 30
KEEP_EVERY_S = 600                         # one point on the graph per 10 minutes...
KEEP_POINTS = 7 * 24 * 6                   # ...for a week


def dew_point(t, h):
    """Magnus formula; good to a few tenths of a degree indoors."""
    g = math.log(max(1.0, h) / 100) + 17.62 * t / (243.12 + t)
    return 243.12 * g / (17.62 - g)


class Air:
    """Temperature and humidity now, and the last week."""

    def __init__(self, path=None):
        self.path = path or os.path.expanduser("~/.local/share/ghostink/senses/air.json")
        self.t = self.h = None
        self.at = 0.0                      # time.time() of the last reading
        self.label = ""
        try:
            with open(self.path, encoding="utf-8") as fh:
                self.points = [[float(a), float(b), float(c)] for a, b, c in json.load(fh)][-KEEP_POINTS:]
        except (OSError, ValueError, TypeError):
            self.points = []

    def add(self, t, h, now=None, keep=True):
        now = now or time.time()
        self.t, self.h, self.at = t, h, now
        if keep and (not self.points or now - self.points[-1][0] >= KEEP_EVERY_S):
            self.points = (self.points + [[round(now), round(t, 1), round(h, 1)]])[-KEEP_POINTS:]
            try:
                os.makedirs(os.path.dirname(self.path), exist_ok=True)
                with open(self.path + ".tmp", "w", encoding="utf-8") as fh:
                    json.dump(self.points, fh)
                os.replace(self.path + ".tmp", self.path)
            except OSError as exc:
                log.info("couldn't keep the air readings: %s", exc)

    @property
    def fresh(self):
        return self.h is not None and time.time() - self.at < 300

    @property
    def dew(self):
        return dew_point(self.t, self.h) if self.h is not None else None

    def trend(self, hours=3):
        """Change in humidity over the last few hours, or None."""
        then = [p for p in self.points if self.at - p[0] >= hours * 3000]
        return self.h - then[-1][2] if self.h is not None and then else None


class Senses:
    """on_gesture(name) is called from the motion thread."""

    def __init__(self, cfg=None, on_gesture=None, bus=None):
        self.cfg = cfg
        self.demo = str(getattr(cfg, "senses", "auto")).lower() == "demo"
        self.off = str(getattr(cfg, "senses", "auto")).lower() in ("off", "no", "none", "0", "false")
        source = saved_choice() or str(getattr(cfg, "gps", "auto") or "auto")
        self.gps = GPS("demo" if self.demo else "off" if self.off else source)
        self.air = Air()
        self.motion = Gestures(Frame.load())
        self.motion_label = ""
        self.offset = float(getattr(cfg, "air_offset", 0) or 0)
        wanted = str(getattr(cfg, "gestures", "all") or "all").lower()
        self.wanted = set(GESTURES) if wanted in ("all", "on", "yes") else set(wanted.replace(",", " ").split())
        self.on_gesture = on_gesture
        self._bus = bus
        self.accel = self.humid = None
        self.stop_event = threading.Event()
        self.look = threading.Event()              # "look at the bus again now"
        self.looked = 0.0
        self.threads = []

    def start(self):
        if self.off or self.threads:
            return
        self.gps.start()
        for name, fn in (("motion", self._motion), ("air", self._air)):
            t = threading.Thread(target=fn, name=name, daemon=True)
            t.start()
            self.threads.append(t)

    def stop(self):
        self.stop_event.set()
        self.look.set()
        self.gps.stop()

    # -- what's here, in words -----------------------------------------------------------------------------------
    def found(self):
        """{"gps": ..., "motion": ..., "air": ...}: a label for each that's answering, or ''."""
        return {"gps": self.gps.using if self.gps.talking() else "",
                "motion": self.motion_label, "air": self.air.label if self.air.fresh else ""}

    # -- the bus --------------------------------------------------------------------------------------------------
    def bus(self):
        if self._bus is None:
            self._bus = i2c.open_bus(int(getattr(self.cfg, "battery_i2c_bus", 1) or 1))
        return self._bus

    def rescan(self):
        self.look.set()

    def _wait_look(self, s):
        self.look.wait(s)
        self.look.clear()

    # -- motion ----------------------------------------------------------------------------------------------------
    def _motion(self):
        while not self.stop_event.is_set():
            if self.demo:
                self._demo_motion()
                continue
            bus = self.bus()
            self.accel = i2c.find_accel(bus) if bus else None
            self.looked = time.time()
            if self.accel is None:
                self.motion_label = ""
                self._board_motion()
                self._wait_look(60)
                continue
            self.motion_label = self.accel.label
            log.info("accelerometer: %s at 0x%02x", self.accel.label, self.accel.addr)
            misses = 0
            while not self.stop_event.is_set() and misses < 25 and not self.demo:
                try:
                    self.sample(time.monotonic(), self.accel.read())
                    misses = 0
                except OSError:
                    misses += 1
                time.sleep(0.04)

    def _board_motion(self):
        """An accelerometer on the GPS board, sent along as $PSTAR,X,..,Y,..,Z,.."""
        r = self.gps.reader
        while not self.stop_event.is_set() and "Z" in r.extra and time.monotonic() - r.extra_at < 5:
            self.motion_label = "on the GPS board"
            self.sample(time.monotonic(), tuple(r.extra.get(k, 0.0) for k in "XYZ"))
            time.sleep(0.05)
            r = self.gps.reader
        self.motion_label = ""

    def sample(self, t, a):
        for g in self.motion.feed(t, a):
            kind = g.split("-")[0]
            if kind in self.wanted and self.on_gesture:
                self.on_gesture(g)

    def _demo_motion(self):
        self.motion_label = "demo"
        while self.demo and not self.stop_event.is_set():
            t = time.monotonic()
            self.motion.feed(t, (0.05 * math.sin(t / 3), 0.09 * math.sin(t / 5) + 0.05, 0.99))
            time.sleep(0.1)
        self.motion_label = ""

    # -- air ---------------------------------------------------------------------------------------------------------
    def _air(self):
        self._overlay()
        while not self.stop_event.is_set():
            if self.demo:
                self._demo_air()
                continue
            if self.humid is None:
                self.humid = i2c.KernelDHT.find() or (i2c.find_air(self.bus()) if self.bus() else None)
                if self.humid is not None:
                    self.air.label = self.humid.label
                    log.info("humidity: %s", self.humid.label)
            try:
                if self.humid is not None:
                    t, h = self.humid.read()
                    self.air.add(t + self.offset, h)
                else:
                    r = self.gps.reader                          # or a DHT11 on the GPS board
                    if "H" in r.extra and time.monotonic() - r.extra_at < 60:
                        self.air.label = "on the GPS board"
                        self.air.add(r.extra.get("T", 0.0) + self.offset, r.extra["H"])
            except OSError as exc:
                log.info("humidity sensor: %s", exc)
                if not self.air.fresh:
                    self.humid = None
            self._wait_look(AIR_EVERY_S)

    def _demo_air(self):
        now = time.time()
        real, self.air = self.air, Air("/dev/null")
        self.air.label = "demo"
        self.air.points = [[now - (287 - i) * 600, 17 + 3 * math.sin((i - 60) / 23),
                            66 - 13 * math.sin((i - 60) / 23) + 3 * math.sin(i / 5)] for i in range(288)]
        while self.demo and not self.stop_event.is_set():
            self.air.add(18.4 + 0.3 * math.sin(time.time() / 90), 71 + 1.5 * math.sin(time.time() / 60), keep=False)
            self._wait_look(5)
        self.air = real

    def pretend(self, on):
        """Made-up readings, to see how it all looks before buying a part."""
        self.demo = on
        self.look.set()
        self.start()

    def _overlay(self):
        """dht_pin = 4 in ghostink.txt: ask Linux to read a DHT11/DHT22 on that pin."""
        pin = int(getattr(self.cfg, "dht_pin", -1))
        if pin < 0 or i2c.KernelDHT.find() is not None:
            return
        import subprocess
        argv = ["dtoverlay", "dht11", f"gpiopin={pin}"]
        try:
            subprocess.run(argv if os.geteuid() == 0 else ["sudo", "-n"] + argv, capture_output=True, timeout=20)
            time.sleep(1)
        except (OSError, subprocess.TimeoutExpired) as exc:
            log.info("couldn't set up the DHT: %s", exc)
