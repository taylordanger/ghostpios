"""Pocket mode: how much battery is left, and buttons on GPIO pins.

Battery boards, found automatically (battery = auto) in this order:
  sysfs      any Linux battery driver (/sys/class/power_supply/*)
  pisugar    PiSugar 2/3 through pisugar-server (127.0.0.1:8423), or a PiSugar 3
             read directly over I2C (0x57)
  max1704x   Geekworm/SupTronics X120x for the Pi 5 and other MAX17040/48 fuel
             gauges (I2C 0x36); X120x boards report a power cut on GPIO 6
  upshat-e   Waveshare UPS HAT (E) (I2C 0x2D)
  ina219     Waveshare UPS HAT, (B), (C), (D) (INA219 at 0x42 or 0x43): charge
             estimated from the voltage, the way Waveshare's own demo does it

Buttons (buttons = ...) are named actions on BCM pins, e.g.
  buttons = menu:5 prev:6 next:13 select:19
or a preset (waveshare-2in7: the four keys on Waveshare's 2.7" HAT). Each
press becomes a key, so everything that works from a keyboard works from
them. Holding a button does a second thing (menu: exorcise, select: back,
back: home, next: next app), or give your own: menu:5/sleep.
"""

import logging
import os
import re
import socket
import threading
import time
from dataclasses import dataclass

from .keys import DOWN, END, ENTER, ESC, HOME, LEFT, LEFTALT, LEFTCTRL, PAGEDOWN, PAGEUP, RIGHT, TAB, UP

log = logging.getLogger("ghostink.pocket")


@dataclass
class Reading:
    percent: float
    charging: object = None     # True charging, False running on battery, None unknown
    source: str = ""


# --- I2C ----------------------------------------------------------------------------
def open_bus(n=1):
    if not os.path.exists(f"/dev/i2c-{n}"):
        return None
    try:
        from smbus2 import SMBus
    except ImportError:
        try:
            from smbus import SMBus
        except ImportError:
            log.info("no smbus module (apt install python3-smbus2); I2C battery boards are off")
            return None
    try:
        return SMBus(n)
    except OSError:
        return None


def _word_be(bus, addr, reg):
    """A big-endian 16-bit register (SMBus reads little-endian)."""
    w = bus.read_word_data(addr, reg)
    return ((w & 0xFF) << 8) | (w >> 8)


def _clamp(p):
    return max(0.0, min(100.0, float(p)))


class Battery:
    name = "battery"

    def read(self):
        raise NotImplementedError


class SysfsBattery(Battery):
    name = "sysfs"
    ROOT = "/sys/class/power_supply"

    def __init__(self, path):
        self.path = path

    @classmethod
    def find(cls, root=None):
        root = root or cls.ROOT
        try:
            names = sorted(os.listdir(root))
        except OSError:
            return None
        for n in names:
            p = os.path.join(root, n)
            try:
                if open(os.path.join(p, "type")).read().strip() == "Battery" and \
                        os.path.exists(os.path.join(p, "capacity")):
                    return cls(p)
            except OSError:
                continue
        return None

    def read(self):
        pct = float(open(os.path.join(self.path, "capacity")).read().strip())
        try:
            status = open(os.path.join(self.path, "status")).read().strip().lower()
        except OSError:
            status = ""
        charging = True if status in ("charging", "full") else False if status == "discharging" else None
        return Reading(_clamp(pct), charging, "sysfs")


class PiSugarServer(Battery):
    name = "pisugar"

    def __init__(self, host="127.0.0.1", port=8423):
        self.host, self.port = host, port

    def _ask(self, *commands):
        out = {}
        with socket.create_connection((self.host, self.port), timeout=1.5) as s:
            f = s.makefile("rw", encoding="utf-8", newline="\n")
            for cmd in commands:
                f.write(cmd + "\n")
                f.flush()
                line = f.readline().strip()
                if ":" in line:
                    k, v = line.split(":", 1)
                    out[k.strip()] = v.strip()
        return out

    def read(self):
        r = self._ask("get battery", "get battery_power_plugged", "get battery_charging")
        pct = float(r["battery"])
        plugged = r.get("battery_power_plugged")
        if plugged in ("true", "false"):
            charging = plugged == "true"
        else:
            charging = {"true": True, "false": False}.get(r.get("battery_charging"))
        return Reading(_clamp(pct), charging, "PiSugar")


class PiSugar3I2C(Battery):
    name = "pisugar"
    ADDR, REG_PERCENT = 0x57, 0x2A

    def __init__(self, bus):
        self.bus = bus

    def read(self):
        pct = self.bus.read_byte_data(self.ADDR, self.REG_PERCENT)
        if pct > 100:
            raise ValueError(f"odd PiSugar reading {pct}")
        return Reading(_clamp(pct), None, "PiSugar 3")


class Max1704x(Battery):
    """MAX17040/17048 fuel gauge: state of charge register 0x04 (whole % + 1/256)."""
    name = "max1704x"
    ADDR, REG_SOC, REG_VERSION = 0x36, 0x04, 0x08

    def __init__(self, bus, ac_pin=None):
        self.bus = bus
        self.ac_pin = ac_pin
        self.ac = None
        self.ac_tried = False

    def _watch_ac(self):
        """X120x boards pull GPIO 6 low when the power adapter goes away."""
        self.ac_tried = True
        if self.ac_pin is None or self.ac_pin < 0:
            return
        try:
            from gpiozero import DigitalInputDevice
            self.ac = DigitalInputDevice(self.ac_pin, pull_up=None, active_state=True)
        except Exception as exc:  # noqa: BLE001  pin busy or no GPIO: just no charge state
            log.info("battery: can't watch GPIO %s for power: %s", self.ac_pin, exc)

    def read(self):
        soc = _word_be(self.bus, self.ADDR, self.REG_SOC)
        pct = (soc >> 8) + (soc & 0xFF) / 256
        if pct > 110:
            raise ValueError(f"odd fuel gauge reading {pct:.0f}%")
        if not self.ac_tried:
            self._watch_ac()
        charging = bool(self.ac.value) if self.ac is not None else None
        return Reading(_clamp(pct), charging, "MAX1704x")


class UpsHatE(Battery):
    """Waveshare UPS HAT (E): percent at 0x24 (low byte first), battery current 0x22 (mA, signed)."""
    name = "upshat-e"
    ADDR = 0x2D

    def __init__(self, bus):
        self.bus = bus

    def read(self):
        lo, hi = self.bus.read_byte_data(self.ADDR, 0x24), self.bus.read_byte_data(self.ADDR, 0x25)
        pct = (hi << 8) | lo
        if pct > 100:
            raise ValueError(f"odd UPS HAT (E) reading {pct}")
        clo, chi = self.bus.read_byte_data(self.ADDR, 0x22), self.bus.read_byte_data(self.ADDR, 0x23)
        cur = (chi << 8) | clo
        cur = cur - 0x10000 if cur & 0x8000 else cur
        charging = True if cur > 20 else False if cur < -20 else None
        return Reading(_clamp(pct), charging, "UPS HAT (E)")


class INA219(Battery):
    """Waveshare UPS HATs with an INA219: charge estimated from the bus voltage,
    as in Waveshare's demo: 1 cell (V - 3) / 1.2, 2 cells (V - 6) / 2.4. The shunt
    voltage's sign tells charging (+) from running on battery (-)."""
    name = "ina219"

    def __init__(self, bus, addr):
        self.bus, self.addr = bus, addr

    def volts(self):
        return (_word_be(self.bus, self.addr, 0x02) >> 3) * 0.004

    def read(self):
        v = self.volts()
        if not 2.5 < v < 9.5:
            raise ValueError(f"odd INA219 voltage {v:.2f}")
        pct = (v - 6) / 2.4 * 100 if v > 5 else (v - 3) / 1.2 * 100
        shunt = _word_be(self.bus, self.addr, 0x01)
        shunt = shunt - 0x10000 if shunt & 0x8000 else shunt
        charging = True if shunt > 20 else False if shunt < -20 else None
        return Reading(_clamp(pct), charging, "UPS HAT")


def detect(cfg, bus_factory=open_bus, pisugar=None):
    """The battery board this Pi has, or None."""
    want = str(getattr(cfg, "battery", "auto") or "auto").lower()
    if want in ("none", "off", "no"):
        return None
    if want in ("auto", "sysfs"):
        b = SysfsBattery.find()
        if b:
            return b
    if want in ("auto", "pisugar"):
        ps = pisugar or PiSugarServer()
        try:
            ps.read()
            return ps
        except (OSError, ValueError, KeyError):
            pass
    bus = bus_factory(int(getattr(cfg, "battery_i2c_bus", 1)))
    if bus is None:
        return None
    ac_pin = int(getattr(cfg, "battery_ac_pin", 6))
    candidates = []
    if want in ("auto", "pisugar"):
        candidates.append(lambda: PiSugar3I2C(bus))
    if want in ("auto", "max1704x", "x1200"):
        candidates.append(lambda: Max1704x(bus, ac_pin))
    if want in ("auto", "upshat-e"):
        candidates.append(lambda: UpsHatE(bus))
    if want in ("auto", "ina219"):
        addr = int(getattr(cfg, "battery_address", 0))
        for a in ([addr] if addr else [0x42, 0x43]):
            candidates.append(lambda a=a: INA219(bus, a))
    for make in candidates:
        try:
            b = make()
            b.read()
            log.info("battery: %s", b.name)
            return b
        except (OSError, ValueError):
            continue
    return None


# --- buttons -----------------------------------------------------------------------
PRESETS = {
    "waveshare-2in7": "menu:5 prev:6 next:13 select:19",
}
# action -> (key code, modifiers)
ACTIONS = {
    "up": (UP, ()), "down": (DOWN, ()), "left": (LEFT, ()), "right": (RIGHT, ()),
    "next": (DOWN, ()), "prev": (UP, ()), "pagedown": (PAGEDOWN, ()), "pageup": (PAGEUP, ()),
    "select": (ENTER, ()), "enter": (ENTER, ()), "back": (ESC, ()), "esc": (ESC, ()),
    "menu": (59, ()),                               # F1
    "home": (11, (LEFTALT,)),                       # alt+0
    "exorcise": (19, (LEFTCTRL, LEFTALT)),          # ctrl+alt+R
    "sleep": (31, (LEFTCTRL, LEFTALT)),             # ctrl+alt+S
    "book": (50, (LEFTALT,)),                       # alt+M
    "tab": (TAB, (LEFTALT,)),                       # alt+tab: next app
    "top": (HOME, ()), "bottom": (END, ()),
}
HOLD = {"menu": "exorcise", "select": "back", "back": "home", "next": "tab"}


def parse_buttons(spec, taken=()):
    """'menu:5 prev:6' -> [(action, pin, hold action)]; problems are logged and skipped."""
    spec = PRESETS.get(spec.strip().lower(), spec) if spec else ""
    out = []
    for item in re.split(r"[\s,]+", spec.strip()):
        if not item:
            continue
        m = re.fullmatch(r"([a-z]+):(\d+)(?:/([a-z]+))?", item.lower())
        if not m or m.group(1) not in ACTIONS:
            log.warning("buttons: don't understand %r", item)
            continue
        action, pin, hold = m.group(1), int(m.group(2)), m.group(3) or HOLD.get(m.group(1))
        if pin in taken:
            log.warning("buttons: GPIO %d is wired to a panel; skipping %s", pin, action)
            continue
        if hold and hold not in ACTIONS:
            log.warning("buttons: unknown hold action %r", hold)
            hold = None
        out.append((action, pin, hold))
    return out


class Buttons:
    """GPIO buttons (to ground, internal pull-ups) that type keys into the shell."""

    def __init__(self, keyboard, spec, taken=(), hold_s=0.8, factory=None):
        self.keyboard = keyboard
        self.map = parse_buttons(spec, taken)
        self.devices = []
        self.hold_s = hold_s
        self.factory = factory

    def emit(self, action):
        code, mods = ACTIONS[action]
        self.keyboard.press(code, mods)

    def start(self):
        if not self.map:
            return
        make = self.factory
        if make is None:
            try:
                from gpiozero import Button
            except ImportError:
                log.warning("buttons: gpiozero isn't installed")
                return
            make = Button
        for action, pin, hold in self.map:
            try:
                b = make(pin, pull_up=True, bounce_time=0.03, hold_time=self.hold_s)
            except Exception as exc:  # noqa: BLE001
                log.warning("buttons: GPIO %d: %s", pin, exc)
                continue
            state = {"held": False}

            def held(state=state, hold=hold):
                state["held"] = True
                if hold:
                    self.emit(hold)

            def released(state=state, action=action):
                if not state["held"]:
                    self.emit(action)
                state["held"] = False

            b.when_held = held
            b.when_released = released
            self.devices.append(b)
        log.info("buttons: %s", ", ".join(f"{a} on GPIO {p}" for a, p, _ in self.map))

    def stop(self):
        for b in self.devices:
            try:
                b.close()
            except Exception:  # noqa: BLE001
                pass


class BatteryWatch:
    """Reads the battery now and then, warns when it's low, and shuts the Pi
    down cleanly before it dies."""

    POLL_S = 30
    RETRY_DETECT_S = 300

    def __init__(self, shell, cfg, detect_fn=detect, clock=time.monotonic):
        self.shell, self.cfg = shell, cfg
        self.detect_fn = detect_fn
        self.clock = clock
        self.battery = None
        self.reading = None
        self.warned = set()
        self.low_count = 0
        self.history = []
        self.next_detect = 0
        self.stop_event = threading.Event()
        self.thread = None

    def start(self):
        if str(getattr(self.cfg, "battery", "auto")).lower() in ("none", "off", "no"):
            return
        self.thread = threading.Thread(target=self._run, name="battery", daemon=True)
        self.thread.start()

    def stop(self):
        self.stop_event.set()

    def _run(self):
        while not self.stop_event.is_set():
            try:
                self.poll()
            except Exception:  # noqa: BLE001
                log.exception("battery")
            self.stop_event.wait(self.POLL_S)

    def poll(self):
        now = self.clock()
        if self.battery is None:
            if now < self.next_detect:
                return
            self.battery = self.detect_fn(self.cfg)
            if self.battery is None:
                self.next_detect = now + self.RETRY_DETECT_S
                return
        try:
            r = self.battery.read()
        except (OSError, ValueError, KeyError) as exc:
            log.info("battery read failed: %s", exc)
            return
        self.history = (self.history + [r.percent])[-4:]
        changed = self.reading is None or round(self.reading.percent) != round(r.percent) or \
            self.reading.charging != r.charging
        self.reading = r
        self._judge(r)
        if changed:
            self.shell.dirty()

    def on_battery(self, r):
        if r.charging is not None:
            return not r.charging
        return len(self.history) >= 2 and self.history[-1] < self.history[0]     # falling: assume so

    def _judge(self, r):
        if not self.on_battery(r):
            self.warned.clear()
            self.low_count = 0
            return
        warn = int(getattr(self.cfg, "battery_warn", 20))
        cut = int(getattr(self.cfg, "battery_shutdown", 5))
        for level, lines in ((warn, [f"Battery at {round(r.percent)}%.", "I'm getting faint.", "Plug me in?"]),
                             (10, [f"{round(r.percent)}%. The lights", "are flickering...", "Charge me soon."])):
            if level and r.percent <= level and level not in self.warned:
                self.warned.add(level)
                alert = getattr(self.shell, "alert", None)
                if alert:
                    alert("warning", "Battery low", lines, 60)
                else:
                    self.shell.say(lines, 30)
        if cut > 0 and r.percent <= cut:
            self.low_count += 1
            if self.low_count >= 2:
                log.warning("battery at %.0f%%: shutting down before it dies", r.percent)
                self.shell.battery_shutdown()
        else:
            self.low_count = 0
