"""Two Waveshare panels in one process, through Waveshare's real epdconfig.

Fake gpiozero (which, like the real one, refuses a pin that's already open)
and fake spidev stand in for the hardware; /proc/cpuinfo is made to say
"Raspberry". Checks that each panel gets its own driver copy, its own pins
and its own chip select, and that both can refresh.
"""

import os
import subprocess
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

IN_USE = {}
SPI_LOG = []


class PinInUse(Exception):
    pass


class _Dev:
    def __init__(self, pin, **kwargs):
        if pin in IN_USE:
            raise PinInUse(f"GPIO{pin} is already in use")
        IN_USE[pin] = self
        self.pin = pin
        self.state = 0

    def on(self):
        self.state = 1

    def off(self):
        self.state = 0

    @property
    def value(self):
        return 0                     # BUSY idle for the 4.2" V2 (waits while 1)

    def close(self):
        IN_USE.pop(self.pin, None)


gz = types.ModuleType("gpiozero")
gz.LED = type("LED", (_Dev,), {})
gz.Button = type("Button", (_Dev,), {})
sys.modules["gpiozero"] = gz


class SpiDev:
    def __init__(self):
        self.where = None

    def open(self, bus, device):
        self.where = (bus, device)
        SPI_LOG.append(("open", bus, device))

    def close(self):
        pass

    def writebytes(self, data):
        SPI_LOG.append(("write", self.where, len(data)))

    def writebytes2(self, data):
        SPI_LOG.append(("write", self.where, len(data)))


spidev = types.ModuleType("spidev")
spidev.SpiDev = SpiDev
sys.modules["spidev"] = spidev

real_popen = subprocess.Popen


class FakeCpuinfo:
    def __init__(self, cmd, *a, **k):
        self.cmd = cmd

    def communicate(self):
        return ("Model\t: Raspberry Pi 5 Model B Rev 1.0\n", None)


subprocess.Popen = lambda cmd, *a, **k: FakeCpuinfo(cmd) if "cpuinfo" in str(cmd) else real_popen(cmd, *a, **k)

from ghostink import config as configmod  # noqa: E402
from ghostink.panels import make_panel  # noqa: E402
from ghostink.panels.base import image_to_buffer, logical_size  # noqa: E402
from PIL import Image  # noqa: E402

ok = True


def check(label, cond):
    global ok
    print(("ok  " if cond else "FAIL"), label)
    ok = ok and cond


cfg = configmod.Config(panel="waveshare-4in2-v2", panel2="waveshare-4in2-v2")
a = make_panel(cfg, slot=0)
b = make_panel(cfg.second(), slot=1)
for p in (a, b):
    size = logical_size(p.native_size, 0)
    p.show_full(image_to_buffer(Image.new("L", size, 255), p, 0))

check("panel 1 holds the HAT pins", {17, 25, 18, 24} <= set(IN_USE))
check("panel 2 holds its own pins", {27, 22, 26, 23} <= set(IN_USE))
check("nothing else is held", set(IN_USE) == {17, 25, 18, 24, 27, 22, 26, 23})
check("gpiozero is left as it was", gz.LED.__name__ == "LED" and gz.Button.__name__ == "Button")
opens = {(bus, dev) for kind, bus, dev in [x for x in SPI_LOG if x[0] == "open"]}
check("panel 1 on CE0, panel 2 on CE1", opens == {(0, 0), (0, 1)})
frames = [x for x in SPI_LOG if x[0] == "write" and x[2] >= 15000]
check("each panel got a full frame on its own chip select",
      {x[1] for x in frames} == {(0, 0), (0, 1)})
mods = {m for m in sys.modules if m.endswith(".epdconfig")}
check("two separate driver copies", {"waveshare_epd.epdconfig", "waveshare_epd_2.epdconfig"} <= mods)
check("...with their own pin numbers", sys.modules["waveshare_epd.epdconfig"].DC_PIN == 25 and
      sys.modules["waveshare_epd_2.epdconfig"].DC_PIN == 22)

SPI_LOG.clear()
b.show_partial(image_to_buffer(Image.new("L", (400, 300), 0), b, 0))
check("partial refresh on panel 2 only touches CE1", {x[1] for x in SPI_LOG if x[0] == "write"} == {(0, 1)})
a.sleep()
check("sleeping panel 1 leaves panel 2 alone", b.awake and not a.awake)

single = configmod.Config(panel="waveshare-4in2-v2")
check("one panel: no second config", single.second() is None)

print("\nALL PASSED" if ok else "\nFAILURES")
sys.exit(0 if ok else 1)
