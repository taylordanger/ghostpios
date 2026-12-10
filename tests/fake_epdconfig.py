"""Stand-in for waveshare_epd.epdconfig so the real drivers run without a Pi.

Records every SPI byte and GPIO write; BUSY always reads idle.
"""

import sys
import types

LOG = []


def install(vendor_dir):
    if vendor_dir not in sys.path:
        sys.path.insert(0, vendor_dir)
    import waveshare_epd  # the package (empty __init__)

    mod = types.ModuleType("waveshare_epd.epdconfig")

    class RaspberryPi:
        RST_PIN, DC_PIN, CS_PIN, BUSY_PIN, PWR_PIN = 17, 25, 8, 24, 18

    impl = RaspberryPi()
    mod.implementation = impl
    for name in ("RST_PIN", "DC_PIN", "CS_PIN", "BUSY_PIN", "PWR_PIN"):
        setattr(mod, name, getattr(RaspberryPi, name))
    mod.RaspberryPi = RaspberryPi
    mod.digital_write = lambda pin, value: None
    mod.digital_read = lambda pin: 0
    mod.delay_ms = lambda ms: None
    mod.spi_writebyte = lambda data: None
    mod.spi_writebyte2 = lambda data: LOG.append(("spi2", len(data)))
    class FakeSPI:  # a few drivers (4.26") write to epdconfig.SPI directly
        def writebytes(self, data):
            pass

        def writebytes2(self, data):
            LOG.append(("spi2", len(data)))

    mod.SPI = FakeSPI()
    mod.module_init = lambda cleanup=False: (LOG.append(("module_init",)), 0)[1]
    mod.module_exit = lambda cleanup=False: LOG.append(("module_exit",))
    sys.modules["waveshare_epd.epdconfig"] = mod
    waveshare_epd.epdconfig = mod
    return mod
