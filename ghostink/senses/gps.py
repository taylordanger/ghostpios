"""Where the position comes from. One thread, one source at a time:

  wired     a module on the Pi's own serial pins (GT-U7 and friends: TX to GPIO 15)
  usb       a GPS module or a board like Starlight Navigator on USB, talking NMEA
  gpsd      gpsd, if it's running (it keeps the port to itself)
  wifi      NMEA sent over the network to UDP port 10110
  demo      a pretend walk around Port Signal, a town that isn't there

`gps = auto` looks for gpsd, then the serial pins, then USB devices that say
they're a GPS. Any other USB board is left alone until you pick it in
Navigator, because opening its port can restart it.
"""

import json
import logging
import math
import os
import re
import socket
import threading
import time

from . import nmea

log = logging.getLogger("ghostink.senses")

UDP_PORT = 10110
BAUDS = (9600, 38400, 115200, 57600, 4800)
GPS_NAMES = re.compile(r"u-?blox|gps|gnss|starlight|gt-?u7|quectel|globalsat", re.I)
WIRED = ("/dev/ttyAMA0", "/dev/ttyS0")
DEMO_AT = (45.0, -130.0)                 # open ocean; Port Signal is on no real map


def wired_port():
    """The serial port on GPIO 14 and 15, unless the boot console has it."""
    try:
        with open("/proc/cmdline") as fh:
            boot = fh.read()
    except OSError:
        boot = ""
    try:
        with open("/proc/device-tree/model") as fh:
            five = "Raspberry Pi 5" in fh.read()
    except OSError:
        five = False
    for dev in WIRED[:1] if five else ("/dev/serial0",) + WIRED:
        if os.path.exists(dev) and f"console={os.path.basename(os.path.realpath(dev))}" not in boot:
            return dev
    return None


def sources():
    """[(key, label, note)] of everything that could be listened to now."""
    from ..shell.bench import list_ports
    out = [("auto", "Find it for me", "")]
    w = wired_port()
    if w:
        out.append((w, "Serial pins", "GPIO 14/15"))
    for dev, label in list_ports():
        if dev.startswith(("/dev/ttyUSB", "/dev/ttyACM")):
            out.append((dev, label or os.path.basename(dev), "USB"))
    out += [("wifi", "Over Wi-Fi", f"UDP {UDP_PORT}"), ("demo", "Demo walk", "Port Signal"), ("off", "Off", "")]
    return out


class GPS:
    def __init__(self, source="auto", clock=time.monotonic):
        self.clock = clock
        self.reader = nmea.Reader(clock)
        self.want = source or "auto"
        self.using = ""                  # what's being listened to, in words
        self.error = ""
        self.stop_event = threading.Event()
        self.switch = threading.Event()
        self.thread = None

    # -- reading it ------------------------------------------------------------------------------------------
    @property
    def fix(self):
        return self.reader.fix

    def fresh(self, within=12):
        f = self.fix
        return bool(f.ok and self.clock() - f.at <= within)

    def talking(self, within=6):
        return bool(self.fix.heard and self.clock() - self.fix.heard <= within)

    def state(self):
        """off | looking | talking (no fix yet) | fix"""
        if self.want == "off":
            return "off"
        return "fix" if self.fresh() else "talking" if self.talking() else "looking"

    # -- running ----------------------------------------------------------------------------------------------
    def start(self):
        if self.thread is None:
            self.thread = threading.Thread(target=self._run, name="gps", daemon=True)
            self.thread.start()

    def stop(self):
        self.stop_event.set()
        self.switch.set()

    def choose(self, source):
        self.want = source
        self.reader = nmea.Reader(self.clock)
        self.using = self.error = ""
        self.switch.set()

    def _done(self):
        return self.stop_event.is_set() or self.switch.is_set()

    def _run(self):
        while not self.stop_event.is_set():
            self.switch.clear()
            try:
                self._listen(self.want)
            except Exception as exc:  # noqa: BLE001  unplugged, busy, gone: try again
                self.error = str(exc)[:60]
                log.info("gps: %s", exc)
            self.using = ""
            self.switch.wait(4)

    def _listen(self, want):
        if want == "off":
            self.switch.wait()
        elif want == "demo":
            self._demo()
        elif want == "wifi":
            self._udp()
        elif want == "gpsd":
            self._gpsd()
        elif want.startswith("/dev/"):
            self._serial(want)
        else:
            if self._gpsd(quiet=True):
                return
            from ..shell.bench import list_ports
            ports = [wired_port()] + [d for d, name in list_ports()
                                      if d.startswith(("/dev/ttyUSB", "/dev/ttyACM")) and GPS_NAMES.search(name)]
            for port in filter(None, ports):
                if self._done():
                    return
                self._serial(port, tries=1)

    def _serial(self, port, tries=None):
        import select
        import termios
        import tty
        fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        try:
            tty.setraw(fd)
            n = 0
            while not self._done() and (tries is None or n < tries):
                for baud in BAUDS:
                    attrs = termios.tcgetattr(fd)
                    attrs[4] = attrs[5] = getattr(termios, f"B{baud}")
                    attrs[2] |= termios.CLOCAL | termios.CREAD
                    termios.tcsetattr(fd, termios.TCSANOW, attrs)
                    termios.tcflush(fd, termios.TCIFLUSH)
                    heard = time.monotonic()
                    limit = 3.0
                    while not self._done() and time.monotonic() - heard < limit:
                        if select.select([fd], [], [], 0.3)[0]:
                            data = os.read(fd, 1024)
                            if not data:
                                raise OSError("the port went away")
                            if self.reader.bytes(data):
                                heard, limit = time.monotonic(), 15.0
                                self.using, self.error = f"{os.path.basename(port)} at {baud}", ""
                    if self._done():
                        return
                n += 1
        finally:
            os.close(fd)

    def _udp(self):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind(("", UDP_PORT))
            s.settimeout(0.5)
            self.using = f"UDP {UDP_PORT}"
            while not self._done():
                try:
                    data, who = s.recvfrom(2048)
                except TimeoutError:
                    continue
                if self.reader.bytes(data if data.endswith(b"\n") else data + b"\n"):
                    self.using = f"Wi-Fi, {who[0]}"

    def _gpsd(self, quiet=False):
        try:
            s = socket.create_connection(("127.0.0.1", 2947), timeout=1)
        except OSError:
            if quiet:
                return False
            raise
        with s:
            s.sendall(b'?WATCH={"enable":true,"nmea":true};\n')
            s.settimeout(0.5)
            self.using = "gpsd"
            quiet_since = time.monotonic()
            while not self._done():
                try:
                    data = s.recv(4096)
                except TimeoutError:
                    if quiet and time.monotonic() - quiet_since > 20:
                        return False                 # gpsd's running, but has no GPS either
                    continue
                if not data:
                    raise OSError("gpsd hung up")
                if self.reader.bytes(data):
                    quiet_since = time.monotonic()
        return True

    # -- the demo ----------------------------------------------------------------------------------------------
    def _demo(self):
        self.using = "demo walk"
        t0 = time.monotonic()
        while not self._done():
            for line in demo_sentences(time.monotonic() - t0):
                self.reader.line(line)
            self.switch.wait(1.0)


# Port Signal's streets, in metres east and north of the pier (also drawn on the demo map)
DEMO_WALK = [(0, 0), (0, 180), (160, 220), (330, 210), (430, 330), (380, 520), (200, 560), (60, 470), (0, 330), (0, 0)]


def offset(east, north, at=DEMO_AT):
    return at[0] + north / 111320, at[1] + east / (111320 * math.cos(math.radians(at[0])))


def demo_sentences(t, pace=1.6, epoch=None):
    legs = [(a, b, math.dist(a, b)) for a, b in zip(DEMO_WALK, DEMO_WALK[1:])]
    s = (t * pace) % sum(n for *_, n in legs)
    for a, b, n in legs:
        if s <= n:
            break
        s -= n
    east, north = (a[i] + (b[i] - a[i]) * s / n for i in (0, 1))
    course = math.degrees(math.atan2(b[0] - a[0], b[1] - a[1])) % 360
    lat, lon = offset(east, north)

    def dm(v, w):
        v = abs(v)
        return f"{int(v):0{w}d}{(v % 1) * 60:08.5f}"
    now = time.gmtime(epoch if epoch is not None else time.time())
    hms, dmy = time.strftime("%H%M%S.00", now), time.strftime("%d%m%y", now)
    pos = f"{dm(lat, 2)},N,{dm(lon, 3)},W"
    sats = [(3, 62, 48, 44), (7, 18, 131, 29), (8, 41, 262, 38), (14, 74, 310, 46), (17, 25, 201, 31), (21, 9, 25, 18),
            (28, 53, 95, 41), (30, 33, 336, 35)]
    out = [nmea.sentence(f"GPRMC,{hms},A,{pos},{pace / 0.514444:.2f},{course:.1f},{dmy},,"),
           nmea.sentence(f"GPGGA,{hms},{pos},1,07,1.1,{6 + north / 20:.1f},M,,M,,")]
    for k in range(2):
        body = ",".join(f"{i:02d},{el:02d},{az:03d},{snr:02d}" for i, el, az, snr in sats[k * 4:k * 4 + 4])
        out.append(nmea.sentence(f"GPGSV,2,{k + 1},08,{body}"))
    return out


# ============================================================================================================
# Sums on a round enough earth
def metres(a, b):
    """Distance between two (lat, lon)."""
    la1, lo1, la2, lo2 = map(math.radians, (*a, *b))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * 6371000 * math.asin(min(1, math.sqrt(h)))


def bearing(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (*a, *b))
    y = math.sin(lo2 - lo1) * math.cos(la2)
    x = math.cos(la1) * math.sin(la2) - math.sin(la1) * math.cos(la2) * math.cos(lo2 - lo1)
    return math.degrees(math.atan2(y, x)) % 360


POINTS = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")


def point(deg):
    return POINTS[round(deg / 45) % 8]


def save_choice(source):
    path = os.path.expanduser("~/.local/share/ghostink/senses/gps.json")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({"source": source}, fh)


def saved_choice():
    try:
        with open(os.path.expanduser("~/.local/share/ghostink/senses/gps.json"), encoding="utf-8") as fh:
            return str(json.load(fh)["source"])
    except (OSError, ValueError, KeyError, TypeError):
        return ""
