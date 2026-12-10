"""Pocket mode with fake hardware: every battery board through a fake I2C bus,
a fake pisugar-server on a real local socket and a fake sysfs, the low-battery
warnings and clean shutdown, and GPIO buttons typing keys.
"""

import os
import queue
import socket
import sys
import tempfile
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
os.environ["HOME"] = tempfile.mkdtemp(prefix="ghosthome-")

from ghostink import config as configmod  # noqa: E402
from ghostink.shell import keys as K  # noqa: E402
from ghostink.shell import pocket  # noqa: E402

ok = True


def check(label, cond):
    global ok
    print(("ok  " if cond else "FAIL"), label)
    ok = ok and cond


class FakeBus:
    """SMBus stand-in: {addr: {reg: byte}}; words read little-endian like the real thing."""

    def __init__(self, regs):
        self.regs = regs

    def _get(self, addr, reg):
        if addr not in self.regs:
            raise OSError(121, "Remote I/O error")
        return self.regs[addr].get(reg, 0)

    def read_byte_data(self, addr, reg):
        return self._get(addr, reg)

    def read_word_data(self, addr, reg):
        return self._get(addr, reg) | (self._get(addr, reg + 1) << 8)


def be(value):
    """Registers for a big-endian 16-bit value at reg, reg+1 as the chip sends them."""
    return (value >> 8) & 0xFF, value & 0xFF


def cfg(**kw):
    return configmod.Config(**kw)


no_pisugar = pocket.PiSugarServer(port=1)          # nothing listens on port 1
pocket.SysfsBattery.ROOT = os.path.join(os.environ["HOME"], "no-sysfs")

# --- each board --------------------------------------------------------------------
hi, lo = be(87 << 8 | 128)                          # 87.5 %
b = pocket.detect(cfg(), bus_factory=lambda n: FakeBus({0x36: {0x04: hi, 0x05: lo}}), pisugar=no_pisugar)
r = b.read()
check("MAX1704x (X120x): found and read", b.name == "max1704x" and abs(r.percent - 87.5) < 0.01)

class INAFake(FakeBus):
    def read_word_data(self, addr, reg):
        if addr != 0x43:
            raise OSError(121, "nope")
        value = {0x02: int(self.volts / 0.004) << 3, 0x01: self.shunt & 0xFFFF}[reg]
        return ((value & 0xFF) << 8) | (value >> 8)

    def read_byte_data(self, addr, reg):
        raise OSError(121, "nope")


one = INAFake({})
one.volts, one.shunt = 3.6, -300
b = pocket.detect(cfg(), bus_factory=lambda n: one, pisugar=no_pisugar)
r = b.read()
check("INA219, one cell: 3.6 V is 50% and on battery", b.name == "ina219" and abs(r.percent - 50) < 1
      and r.charging is False)
two = INAFake({})
two.volts, two.shunt = 7.8, 400
r = pocket.INA219(two, 0x43).read()
check("INA219, two cells: 7.8 V is 75% and charging", abs(r.percent - 75) < 1 and r.charging is True)

cur = (0x10000 - 500)
b = pocket.detect(cfg(), bus_factory=lambda n: FakeBus({0x2D: {0x24: 64, 0x25: 0, 0x22: cur & 0xFF,
                                                                0x23: cur >> 8}}), pisugar=no_pisugar)
r = b.read()
check("UPS HAT (E): 64% and on battery", b.name == "upshat-e" and r.percent == 64 and r.charging is False)

b = pocket.detect(cfg(), bus_factory=lambda n: FakeBus({0x57: {0x2A: 42}}), pisugar=no_pisugar)
check("PiSugar 3 over I2C", b.name == "pisugar" and b.read().percent == 42)

check("nothing there: no battery", pocket.detect(cfg(), bus_factory=lambda n: FakeBus({}), pisugar=no_pisugar) is None)
check("battery = none switches it off", pocket.detect(cfg(battery="none")) is None)

# PiSugar server on a real socket.
srv = socket.socket()
srv.bind(("127.0.0.1", 0))
srv.listen(1)
port = srv.getsockname()[1]


def serve():
    while True:
        try:
            c, _ = srv.accept()
        except OSError:
            return
        f = c.makefile("rw", encoding="utf-8", newline="\n")
        for line in f:
            cmd = line.strip()
            answer = {"get battery": "battery: 73.25", "get battery_power_plugged": "battery_power_plugged: true",
                      "get battery_charging": "battery_charging: true"}.get(cmd, "")
            f.write(answer + "\n")
            f.flush()
        c.close()


threading.Thread(target=serve, daemon=True).start()
b = pocket.detect(cfg(), bus_factory=lambda n: None, pisugar=pocket.PiSugarServer(port=port))
r = b.read()
check("PiSugar server: 73% and plugged in", b.name == "pisugar" and abs(r.percent - 73.25) < 0.01 and r.charging)

# sysfs
root = os.path.join(os.environ["HOME"], "sys")
os.makedirs(os.path.join(root, "BAT0"))
open(os.path.join(root, "BAT0", "type"), "w").write("Battery\n")
open(os.path.join(root, "BAT0", "capacity"), "w").write("61\n")
open(os.path.join(root, "BAT0", "status"), "w").write("Discharging\n")
pocket.SysfsBattery.ROOT = root
b = pocket.detect(cfg(), bus_factory=lambda n: None, pisugar=no_pisugar)
r = b.read()
check("sysfs battery driver: 61%, discharging", b.name == "sysfs" and r.percent == 61 and r.charging is False)
pocket.SysfsBattery.ROOT = os.path.join(os.environ["HOME"], "no-sysfs")


# --- warnings and the clean shutdown -------------------------------------------------
class Seq(pocket.Battery):
    name = "seq"

    def __init__(self, values):
        self.values = list(values)

    def read(self):
        pct, charging = self.values.pop(0)
        return pocket.Reading(pct, charging, "test")


class FakeShell:
    def __init__(self):
        self.said, self.dirtied, self.shut = [], 0, 0

    def say(self, lines, seconds=20):
        self.said.append(lines)

    def dirty(self):
        self.dirtied += 1

    def battery_shutdown(self):
        self.shut += 1


fs = FakeShell()
seq = Seq([(30, False), (19, False), (15, False), (9, False), (5, False), (60, True), (4, False), (3, False)])
w = pocket.BatteryWatch(fs, cfg(), detect_fn=lambda c: seq)
for _ in range(5):
    w.poll()
check("warns at 20% and again at 10%, once each", len(fs.said) == 2 and "20%" not in fs.said[0][0]
      and fs.said[0][0].startswith("Battery at 19") and fs.said[1][0].startswith("9%"))
check("one low reading isn't enough to shut down", fs.shut == 0)
w.poll()
check("plugging in clears the warnings", not w.warned and w.low_count == 0)
w.poll()
w.poll()
check("two low readings on battery: clean shutdown", fs.shut == 1)
check("the gauge redraws when the level changes", fs.dirtied >= 5)

fs2 = FakeShell()
w2 = pocket.BatteryWatch(fs2, cfg(battery_shutdown=0), detect_fn=lambda c: Seq([(4, False)] * 3))
w2.poll(), w2.poll(), w2.poll()
check("battery_shutdown = 0 never shuts down", fs2.shut == 0)

fs3 = FakeShell()
w3 = pocket.BatteryWatch(fs3, cfg(), detect_fn=lambda c: Seq([(6, None), (5, None), (4, None)]))
w3.poll(), w3.poll(), w3.poll()
check("charge state unknown: a falling level counts as on battery", fs3.shut == 1)

# --- buttons -----------------------------------------------------------------------
made = {}


class FakeButton:
    def __init__(self, pin, pull_up=True, bounce_time=None, hold_time=None):
        self.pin = pin
        self.when_held = self.when_released = None
        made[pin] = self

    def tap(self):
        self.when_released()

    def hold(self):
        self.when_held()
        self.when_released()

    def close(self):
        pass


kb = K.Keyboard()
btn = pocket.Buttons(kb, "waveshare-2in7", taken={17, 25, 24, 18, 8, 9, 10, 11}, factory=FakeButton)
btn.start()
check("the 2.7-inch HAT preset: four keys on GPIO 5, 6, 13, 19", sorted(made) == [5, 6, 13, 19])
made[13].tap()
made[19].tap()
made[5].tap()
made[5].hold()
got = []
while True:
    try:
        got.append(kb.events.get_nowait())
    except queue.Empty:
        break
check("next, select, menu become keys", [e.name for e in got[:3]] == ["down", "enter", "f1"])
check("holding menu exorcises (ctrl+alt+R), and doesn't also press menu", len(got) == 4 and got[3].combo() == "ctrl+alt+r")
check("a pin wired to a panel is refused", pocket.parse_buttons("menu:25 next:13", taken={25}) == [("next", 13, "tab")])
check("custom hold actions", pocket.parse_buttons("select:19/sleep") == [("select", 19, "sleep")])

# --- the shell: gauge, end card ----------------------------------------------------------
from ghostink.shell.ui import Shell, rest_card  # noqa: E402

s = Shell(cfg(panel="mock"), (400, 300))
s.battery.reading = pocket.Reading(42, False, "test")
s.render()
bar = s.img.crop((0, 0, 400, 15))
s.battery.reading = None
s.render()
without = s.img.crop((0, 0, 400, 15))
s.battery.reading = pocket.Reading(42, False, "test")
lit = sum(1 for x in range(400) for y in range(15) if bar.getpixel((x, y)) != 0)
lit0 = sum(1 for x in range(400) for y in range(15) if without.getpixel((x, y)) != 0)
check("the top bar shows the battery", lit > lit0 + 30)
s.img.convert("L").resize((800, 600), 0).save("/tmp/pocket-bar.png")
calls = []
s._power = lambda what: calls.append(what)
import time  # noqa: E402
s.battery_shutdown()
time.sleep(4.5)
check("battery shutdown says goodbye, then powers off", s.notice and s.notice[0] == "failure"
      and calls == ["poweroff"])
rest_card((400, 300), battery=True).save("/tmp/pocket-lights-out.png")

print("\nALL PASSED" if ok else "\nFAILURES")
sys.exit(0 if ok else 1)
