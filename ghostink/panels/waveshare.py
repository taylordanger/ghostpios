"""Waveshare SPI panels, driven through Waveshare's own Python drivers.

Each model's driver has its own method names and its own idea of how to get
into partial-refresh mode, so every supported panel gets a profile that
records the call sequence from Waveshare's example for that model.

Adding a panel = adding one PROFILES entry, after checking the model's
example script in waveshare_epd's examples folder.
"""

import importlib
import os
import sys
from dataclasses import dataclass

from .base import Panel, pack

VENDOR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "vendor")


@dataclass(frozen=True)
class Profile:
    module: str                    # waveshare_epd module name
    size: tuple                    # native (width, height)
    full: str                      # method that writes BOTH RAMs + full refresh (a valid partial base)
    label: str
    init: tuple = ("init",)        # method + args for normal (full) mode
    partial: str = None            # partial-refresh method, None = full refresh only
    partial_init: tuple = None     # call once when switching from full to partial mode
    partial_window: bool = False   # partial method wants (buf, x0, y0, x1, y1)
    default_rotate: int = 0
    invert: bool = False           # controller wants 1 = black


PROFILES = {
    "waveshare-4in2-v2": Profile(
        "epd4in2_V2", (400, 300), full="display", partial="display_Partial",
        label='Waveshare 4.2" V2 (400x300)'),
    "waveshare-4in2": Profile(
        "epd4in2", (400, 300), full="display",
        label='Waveshare 4.2" V1 (400x300, full refresh only)'),
    "waveshare-2in9-v2": Profile(
        "epd2in9_V2", (128, 296), full="display_Base", partial="display_Partial",
        label='Waveshare 2.9" V2 (296x128)', default_rotate=270),
    "waveshare-2in9-v3": Profile(
        "epd2in9_V3", (128, 296), full="display_Base", partial="display_Partial",
        label='Waveshare 2.9" V3 (296x128)', default_rotate=270),
    "waveshare-2in13-v4": Profile(
        "epd2in13_V4", (122, 250), full="displayPartBaseImage", partial="displayPartial",
        label='Waveshare 2.13" V4 (250x122)', default_rotate=270),
    "waveshare-2in13-v3": Profile(
        "epd2in13_V3", (122, 250), full="displayPartBaseImage", partial="displayPartial",
        label='Waveshare 2.13" V3 (250x122)', default_rotate=270),
    "waveshare-1in54-v2": Profile(
        "epd1in54_V2", (200, 200), init=("init", 0), full="displayPartBaseImage",
        partial="displayPart", partial_init=("init", 1),
        label='Waveshare 1.54" V2 (200x200)'),
    "waveshare-2in7-v2": Profile(
        "epd2in7_V2", (176, 264), full="display_Base", partial="display_Partial",
        partial_init=("init",), partial_window=True,
        label='Waveshare 2.7" V2 (264x176)', default_rotate=270),
    "waveshare-4in26": Profile(
        "epd4in26", (800, 480), full="display_Base", partial="display_Partial",
        label='Waveshare 4.26" (800x480)'),
    "waveshare-7in5-v2": Profile(
        "epd7in5_V2", (800, 480), full="display", partial="display_Partial",
        partial_init=("init_part",), partial_window=True, invert=True,
        label='Waveshare 7.5" V2 (800x480)'),
}


def _ensure_rpi_gpio_importable():
    """A few drivers (4.2" V2 among them) `import RPi.GPIO` at the top but never
    use it. RPi.GPIO is missing on fresh Pi OS Lite and fails to import on a
    Pi 5, so give those drivers an empty stand-in. All real GPIO goes through
    epdconfig (gpiozero)."""
    try:
        import RPi.GPIO  # noqa: F401
    except Exception:
        import types
        rpi = types.ModuleType("RPi")
        rpi.GPIO = types.ModuleType("RPi.GPIO")
        sys.modules["RPi"] = rpi
        sys.modules["RPi.GPIO"] = rpi.GPIO


def _repin(epdconfig, pins):
    """Swap Waveshare's hard-coded BCM pins for custom ones.

    epdconfig opens its GPIOs when it is imported, so close those and build a
    fresh RaspberryPi implementation with the new class-level pin numbers.
    CS cannot move: the driver uses hardware SPI0 CE0 (GPIO 8)."""
    impl = epdconfig.implementation
    if type(impl).__name__ != "RaspberryPi":
        raise RuntimeError("pin overrides only work on a Raspberry Pi")
    for attr in ("GPIO_RST_PIN", "GPIO_DC_PIN", "GPIO_PWR_PIN", "GPIO_BUSY_PIN"):
        dev = getattr(impl, attr, None)
        if dev is not None:
            dev.close()
    cls = type(impl)
    for name, value in pins.items():
        setattr(cls, name, value)
    fresh = cls()
    epdconfig.implementation = fresh
    for name in [x for x in dir(fresh) if not x.startswith("_")]:
        setattr(epdconfig, name, getattr(fresh, name))


class WavesharePanel(Panel):
    def __init__(self, name, profile, pins=None):
        self.name = name
        self.label = profile.label
        self.profile = profile
        self.native_size = profile.size
        self.default_rotate = profile.default_rotate
        self.supports_partial = profile.partial is not None
        self.pins = pins or {}
        self._epd = None
        self._mode = "off"   # off | full | partial

    def _load(self):
        if self._epd is not None:
            return
        if VENDOR not in sys.path:
            sys.path.insert(0, VENDOR)
        _ensure_rpi_gpio_importable()
        epdconfig = importlib.import_module("waveshare_epd.epdconfig")
        if self.pins:
            _repin(epdconfig, self.pins)
        module = importlib.import_module("waveshare_epd." + self.profile.module)
        self._epd = module.EPD()

    def _call(self, spec, *extra):
        name, *args = spec
        return getattr(self._epd, name)(*args, *extra)

    @property
    def awake(self):
        return self._mode != "off"

    def encode(self, native_mono):
        buf = pack(native_mono)
        if self.profile.invert:
            for i in range(len(buf)):
                buf[i] ^= 0xFF
        return buf

    def show_full(self, buf):
        self._load()
        # Re-init before every full refresh: partial mode changes controller
        # registers that a plain full refresh doesn't restore.
        if self._call(self.profile.init) == -1:
            raise RuntimeError("panel init failed (SPI not enabled?)")
        getattr(self._epd, self.profile.full)(buf)
        self._mode = "full"

    def show_partial(self, buf, bbox=None):
        if not self.supports_partial or self._mode == "off":
            return self.show_full(buf)
        if self._mode == "full" and self.profile.partial_init:
            self._call(self.profile.partial_init)
        method = getattr(self._epd, self.profile.partial)
        if self.profile.partial_window:
            method(buf, 0, 0, self._epd.width, self._epd.height)
        else:
            method(buf)
        self._mode = "partial"

    def sleep(self):
        if self._epd is not None and self._mode != "off":
            self._epd.sleep()  # deep sleep + SPI closed; PWR pin off on newer HATs
        self._mode = "off"
