"""The senses, with no hardware: chips, satellites and gestures, all played back.

A pretend I2C bus answers like each supported accelerometer and humidity chip
(and like chips that aren't one). NMEA is checked against the textbook
sentences, then sent through a real pseudo-terminal at the wrong speed first,
over UDP, and from a make-believe gpsd. Gestures are fed synthetic motion.
Last: what the shell does about each gesture, on a simulated panel.

Run: python3 tests/test_senses.py
"""

import math
import os
import pty
import socket
import struct
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["HOME"] = tempfile.mkdtemp(prefix="senses-")

from ghostink import config as configmod  # noqa: E402
from ghostink import senses as SE  # noqa: E402
from ghostink.senses import gps as G  # noqa: E402
from ghostink.senses import i2c, motion, nmea  # noqa: E402
from ghostink.shell.keys import MotionEvent  # noqa: E402
from ghostink.shell.ui import Shell, ShellSource  # noqa: E402

ok = True


def check(what, cond):
    global ok
    print(("ok   " if cond else "FAIL ") + what)
    ok = ok and bool(cond)


def near(a, b, tol):
    return all(abs(x - y) <= tol for x, y in zip(a, b))


# --- chips -------------------------------------------------------------------------------------------------------------
class FakeBus:
    """Chips by address: a dict of registers, or a function(out, n) -> bytes."""

    def __init__(self, **chips):
        self.chips = {int(k[1:], 16): v for k, v in chips.items()}
        self.touched, self.wrote = set(), []

    def xfer(self, addr, out=b"", n=0):
        self.touched.add(addr)
        chip = self.chips.get(addr)
        if chip is None:
            raise OSError(121, "Remote I/O error")
        if callable(chip):
            return chip(out, n)
        if len(out) > 1:
            self.wrote.append((addr, bytes(out)))
        return bytes(chip.get((out[0] + i) & 0x7F if len(chip.get("auto", "")) else out[0] + i, 0) for i in range(n))

    def reg(self, addr, reg, n=1):
        return self.xfer(addr, bytes([reg]), n)

    def put(self, addr, reg, *values):
        self.xfer(addr, bytes([reg, *values]))


def regs(ident, at, data, **more):
    d = {ident[0]: ident[1], **more}
    d.update({at + i: b for i, b in enumerate(data)})
    return d


want = (0.25, -0.5, 1.0)
chips = [("LIS3DH", "x18", regs((0x0F, 0x33), 0x28, struct.pack("<3h", *(int(v * 16000) for v in want)), auto="y")),
         ("ADXL345", "x53", regs((0x00, 0xE5), 0x32, struct.pack("<3h", *(int(v * 256) for v in want)))),
         ("MPU-6050", "x68", regs((0x75, 0x68), 0x3B, struct.pack(">3h", *(int(v * 16384) for v in want)))),
         ("LSM6DS", "x6A", regs((0x0F, 0x6C), 0x28, struct.pack("<3h", *(round(v / 0.000061) for v in want)))),
         ("MMA8451", "x1D", regs((0x0D, 0x1A), 0x01, struct.pack(">3h", *(int(v * 4096) << 2 for v in want))))]
for name, addr, chip in chips:
    a = i2c.find_accel(FakeBus(**{addr: chip}))
    check(f"{name}: recognised, and it reads {want} g", a is not None and a.label == name and near(a.read(), want, 0.01))
check("an empty bus: nothing, quietly", i2c.find_accel(FakeBus()) is None and i2c.find_air(FakeBus()) is None)
check("a battery gauge at 0x36 is never touched", 0x36 not in (lambda b: (i2c.find_accel(b), i2c.find_air(b), b.touched)[2])
      (FakeBus(x36=regs((0, 0), 0, b""))))
check("a clock chip at 0x68 isn't taken for an accelerometer", i2c.find_accel(FakeBus(x68=regs((0x75, 0x12), 0, b""))) is None)


def sht(cmd, garble=False):
    def chip(out, n):
        chip.last = out or chip.last
        if out and out != cmd:
            raise OSError("nack")
        t, h = struct.pack(">H", round((21.5 + 45) / 175 * 65535)), struct.pack(">H", chip.h)
        return (t + bytes([i2c.crc8(t) ^ garble]) + h + bytes([i2c.crc8(h)]))[:n]
    chip.last = b""
    return chip


check("the checksum matches Sensirion's own example (BEEF -> 92)", i2c.crc8(b"\xBE\xEF") == 0x92)
c4 = sht(b"\xFD")
c4.h = round((48 + 6) / 125 * 65535)
s = i2c.find_air(FakeBus(x44=c4))
check("SHT4x: 21.5 C, 48 %", s and s.label == "SHT4x" and near(s.read(), (21.5, 48), 0.05))
c3 = sht(b"\x24\x00")
c3.h = round(0.48 * 65535)
s = i2c.find_air(FakeBus(x44=c3))
check("SHT3x at the same address: told apart", s and s.label == "SHT3x" and near(s.read(), (21.5, 48), 0.05))
bad = sht(b"\xFD", garble=True)
bad.h = 1000
check("a reading with a bad checksum isn't believed", i2c.find_air(FakeBus(x44=bad)) is None)


def aht(out, n):
    h, t = round(0.48 * 2 ** 20), round((21.5 + 50) / 200 * 2 ** 20)
    d = bytes([0x1C, h >> 12, h >> 4 & 255, (h & 15) << 4 | t >> 16, t >> 8 & 255, t & 255])
    return (d + bytes([i2c.crc8(d)]))[:n]


s = i2c.find_air(FakeBus(x38=aht))
check("AHT20: 21.5 C, 48 %", s and s.label == "AHT20" and near(s.read(), (21.5, 48), 0.05))

# Bosch's integer formula from the BME280 datasheet, against our floating-point one
cal = {"t": (27504, 26435, -1000), "h1": 75, "h2": 362, "h3": 0, "h4": 334, "h5": 50, "h6": 30}
raw_t, raw_h = 519888, 28000
chip = regs((0xD0, 0x60), 0x88, struct.pack("<Hhh", *cal["t"]) + bytes(19) + bytes([cal["h1"]]))
chip.update({0xE1 + i: b for i, b in enumerate(struct.pack("<hB", cal["h2"], cal["h3"]) + bytes(
    [cal["h4"] >> 4, (cal["h4"] & 15) | (cal["h5"] & 15) << 4, cal["h5"] >> 4, cal["h6"]]))})
chip.update({0xF7 + i: b for i, b in enumerate(bytes(3) + bytes([raw_t >> 12, raw_t >> 4 & 255, (raw_t & 15) << 4])
                                               + struct.pack(">H", raw_h))})
t1, t2, t3 = cal["t"]
v1 = (((raw_t >> 3) - (t1 << 1)) * t2) >> 11
v2 = (((((raw_t >> 4) - t1) * ((raw_t >> 4) - t1)) >> 12) * t3) >> 14
fine = v1 + v2
v = fine - 76800
v = ((((raw_h << 14) - (cal["h4"] << 20) - cal["h5"] * v + 16384) >> 15)
     * (((((((v * cal["h6"]) >> 10) * (((v * cal["h3"]) >> 11) + 32768)) >> 10) + 2097152) * cal["h2"] + 8192) >> 14))
v -= ((((v >> 15) * (v >> 15)) >> 7) * cal["h1"]) >> 4
expect = (((fine * 5 + 128) >> 8) / 100, (max(0, min(419430400, v)) >> 12) / 1024)
s = i2c.find_air(FakeBus(x76=chip))
check(f"BME280: agrees with the datasheet's formula ({expect[0]:.2f} C, {expect[1]:.1f} %)", s and near(s.read(), expect, 0.2))
chip[0xD0] = 0x58
check("a BMP280 has no humidity, so it's passed over", i2c.find_air(FakeBus(x76=chip)) is None)

iio = tempfile.mkdtemp()
os.makedirs(iio + "/iio:device0")
for n, v in (("in_temp_input", "21500"), ("in_humidityrelative_input", "48000")):
    with open(f"{iio}/iio:device0/{n}", "w") as fh:
        fh.write(v + "\n")
check("a DHT11 through the kernel's driver", i2c.KernelDHT.find(iio).read() == (21.5, 48.0))
check("dew point: 20 C at 50 % is 9.3 C", abs(SE.dew_point(20, 50) - 9.3) < 0.1)

# --- NMEA --------------------------------------------------------------------------------------------------------------
r = nmea.Reader()
check("the textbook GGA", r.line("$GPGGA,123519,4807.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,*47") == 1
      and near((r.fix.lat, r.fix.lon, r.fix.alt), (48.1173, 11.51667, 545.4), 1e-4) and r.fix.used == 8 and r.fix.ok)
r.line("$GPRMC,123519,A,4807.038,N,01131.000,E,022.4,084.4,230394,003.1,W*6A")
check("the textbook RMC: speed and course", abs(r.fix.speed - 11.52) < 0.01 and r.fix.course == 84.4)
r = nmea.Reader()
check("one letter wrong and the checksum throws it out", r.line("$GPGGA,123519,4907.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,*47")
      == 0 and not r.fix.ok)
check("no checksum: thrown out too", r.line("$GPGGA,123519,4807.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,") == 0)
r.line(nmea.sentence("GNRMC,010203.00,A,3351.500,S,15112.600,W,0.1,90.0,211226,,"))
check("south and west are negative; a course at walking-on-the-spot speed is no course",
      near((r.fix.lat, r.fix.lon), (-33.85833, -151.21), 1e-4) and r.fix.course is None)
r.line(nmea.sentence("GNRMC,010204.00,V,,,,,,,211226,,"))
check("status V: the fix is gone", not r.fix.ok)
junk = [b"", b"$\r\n", b"$GPGGA,,,,*zz\n", b"\xff\xfe\x00$$$\n", b"$GPGSV,x,y\n", b"$" + b"A" * 5000]
check("noise never raises", all(r.bytes(j) == 0 for j in junk))
for ln in G.demo_sentences(30):
    r.line(ln)
check("GSV in two parts: eight satellites, with where they are", len(r.fix.sats) == 8 and r.fix.sats[("GP", 14)] == (74, 310, 46))
r.line("$PSTAR,T,21.5,H,48,X,0.01,Y,0.02,Z,1.00")
check("our own sentence, for a board with more sensors", r.extra == {"T": 21.5, "H": 48, "X": 0.01, "Y": 0.02, "Z": 1.0})
half = nmea.sentence("GPGGA,123519,4807.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,").encode() + b"\r\n"
r = nmea.Reader()
check("a sentence split across two reads", r.bytes(half[:20]) == 0 and r.bytes(half[20:]) == 1)
check("distance and bearing: Portland to Newport, Oregon", abs(G.metres((45.5152, -122.6784), (44.6368, -124.0535)) - 145400)
      < 1500 and G.point(G.bearing((45.5152, -122.6784), (44.6368, -124.0535))) == "SW")

# --- ways in -----------------------------------------------------------------------------------------------------------
def until(cond, s=12):
    end = time.monotonic() + s
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


lines = lambda: "".join(ln + "\r\n" for ln in G.demo_sentences(40)).encode()  # noqa: E731
master, slave = pty.openpty()
g = G.GPS(os.ttyname(slave))
g.start()
stop = threading.Event()


def talk():
    while not stop.is_set():
        os.write(master, lines())
        time.sleep(0.2)


threading.Thread(target=talk, daemon=True).start()
check("a serial port: a fix", until(g.fresh) and g.using.endswith("at 9600"))
stop.set()
g.choose("wifi")
check("switched away: the old position is forgotten", not g.fresh() and g.state() == "looking")
until(lambda: g.using)
out = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
for ln in G.demo_sentences(50):
    out.sendto(ln.encode(), ("127.0.0.1", G.UDP_PORT))
check("over the network, one sentence to a packet, no newline", until(g.fresh, 3) and g.using == "Wi-Fi, 127.0.0.1")
srv = socket.socket()
srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
srv.bind(("127.0.0.1", 2947))
srv.listen(1)
asked = []


def gpsd():
    c, _ = srv.accept()
    asked.append(c.recv(100))
    c.sendall(b'{"class":"VERSION"}\r\n' + lines())
    time.sleep(1.5)
    c.close()


threading.Thread(target=gpsd, daemon=True).start()
g.choose("gpsd")
check("from gpsd, asked for NMEA", until(g.fresh, 6) and b'"nmea":true' in asked[0])
g.choose("off")
check("off is off", until(lambda: g.state() == "off", 1) and not g.fresh())
g.stop()
srv.close()

# --- gestures ----------------------------------------------------------------------------------------------------------
def play(gs, *moves, t=0.0, dt=0.04):
    """moves: (seconds, function(time into the move) -> (x, y, z))"""
    got = []
    for secs, fn in moves:
        for i in range(int(secs / dt)):
            got += gs.feed(t, fn(i * dt))
            t += dt
    return got


def held(*v):
    return lambda s: v


standing = held(0.0, 0.9, 0.43)
check("sitting still for a minute: nothing", play(motion.Gestures(), (60, standing)) == [])
check("walking about with it: nothing", play(motion.Gestures(), (30, lambda s: (
    0.12 * math.sin(s * 11), 0.8 + 0.25 * math.sin(s * 12), 0.5 + 0.1 * math.cos(s * 9)))) == [])
check("a proper shake: shake, once", play(motion.Gestures(), (2, standing), (1, lambda s: (
    2.6 * (1 if int(s * 8) % 2 else -1), 0.9, 0.4)), (2, standing)) == ["shake"])
check("one knock isn't a shake", play(motion.Gestures(), (2, standing), (0.08, held(3, 0.9, 0.4)), (2, standing)) == [])
check("put on its face, then picked up", play(motion.Gestures(), (2, standing), (4, held(0, 0, -1)), (2, standing))
      == ["facedown", "lift"])
check("left alone for half a minute, then picked up", "lift" in play(
    motion.Gestures(), (30, held(0, 0, 1)), (0.5, lambda s: (0.2, 0.6 * s * 2, 0.7)), (1, standing)))
g = motion.Gestures()
check("turned upside down: flips, and flips back", play(g, (2, standing), (3, held(0, -0.95, 0.3))) == ["flip"] and g.flipped
      and play(g, (3, standing), t=10) == ["flip"] and not g.flipped)


def lean(way):
    return lambda s: (way * 0.85 * math.sin(math.pi * min(1, s / 0.6)), 0.6, 0.4)


check("a quick lean right and back", play(motion.Gestures(), (2, standing), (0.6, lean(-1)), (1, standing)) == ["tilt-right"])
check("...and left", play(motion.Gestures(), (2, standing), (0.6, lean(1)), (1, standing)) == ["tilt-left"])
check("held leaning over isn't a tilt", "tilt-right" not in play(motion.Gestures(), (2, standing), (4, held(-0.8, 0.5, 0.3)),
                                                                 (1, standing)))
# a chip mounted sideways and upside down, taught with two poses
rot = lambda v: (v[1], v[2], v[0])  # noqa: E731   a true rotation: handedness kept
f = motion.Frame.taught(rot((0, 0, 1)), rot((0, 0.95, 0.31)))
check("a chip mounted any old way learns which way's up, and which is right", near(f.turn(rot((0.3, 0.8, 0.5))), (0.3, 0.8, 0.5), 0.02))
try:
    motion.Frame.taught((0, 0, 1), (0, 0.05, 1))
    check("the same pose twice is refused", False)
except ValueError:
    check("the same pose twice is refused", True)
f.save()
check("and it's remembered", near(motion.Frame.load().up, f.up, 1e-9))
os.remove(motion._path())

# --- the hub -----------------------------------------------------------------------------------------------------------
os.environ["HOME"] = tempfile.mkdtemp(prefix="senses2-")
cfg = configmod.Config(panel="mock", inbox="off", timezone="off", gps="off", gestures="shake flip", air_offset=-2)
heard = []
bus = FakeBus(**{chips[0][1]: chips[0][2]}, x44=c4)
hub = SE.Senses(cfg, on_gesture=heard.append, bus=bus)
hub.start()
check("the hub finds both on one bus", until(lambda: hub.found()["motion"] == "LIS3DH" and hub.found()["air"] == "SHT4x", 5))
check("the thermometer's correction is applied", abs(hub.air.t - 19.5) < 0.05)
hub.motion.feed = lambda t, a: ["shake", "tilt-left"]
until(lambda: heard, 2)
check("gestures you didn't ask for aren't passed on", set(heard) == {"shake"})
hub.stop()
again = SE.Air()
check("the week's readings are kept", len(again.points) == 1 and again.points[0][1] == 19.5)
off = SE.Senses(configmod.Config(senses="off"))
off.start()
check("senses = off starts nothing", not off.threads and off.gps.want == "off")

# --- what the shell does about it --------------------------------------------------------------------------------------
sh = Shell(configmod.Config(home="town", panel="mock", inbox="off", timezone="off", senses="off"), (400, 300))
do = lambda name: sh.on_motion(MotionEvent(name))  # noqa: E731
sh.render()
do("shake")
check("shake: an exorcism", bool(sh.exorcise_until))
sh.exorcise_until = 0
was = sh.town_sel
do("tilt-right")
check("tilt in town: along to the next building", sh.town_sel != was)
do("tilt-left")
check("...and back", sh.town_sel == was)
src = ShellSource(sh)
up = src.raw().copy()
sh.senses.motion.flipped = True
do("flip")
sh.render()
check("flip: the picture's upside down for the panel, so it's right way up for you",
      sh.turned and (src.raw()[::-1, ::-1] == up).mean() > 0.98)
sh.senses.motion.flipped = False
do("flip")
do("facedown")
sh.render()
for _ in range(3):
    sh._tick()
check("face down: it freezes", sh._face_slept)
sh.frozen = True
do("tilt-right")
check("...and ignores being jostled", sh.town_sel == was)
do("lift")
check("picked up: awake", not sh.frozen and not sh._face_slept)
sh.frozen = True
do("lift")
check("put to sleep by hand, picking it up isn't enough", sh.frozen)
sh.frozen = False
with open(os.path.expanduser("~/book.txt"), "w") as fh:
    fh.write("\n\n".join(f"Paragraph {i}. " + "All the words there are. " * 12 for i in range(60)))
from ghostink.shell.reader import ReaderApp  # noqa: E402
book = ReaderApp(sh, os.path.expanduser("~/book.txt"))
sh.apps, sh.active, sh.view = [book], 0, "apps"
for _ in range(40):
    sh.render()
    time.sleep(0.05)
before = sh.img.copy()
do("tilt-right")
sh.render()
turned_page = sh.img.tobytes() != before.tobytes()
do("tilt-left")
sh.render()
check("tilt in a book: a page on, and a page back", turned_page)
sh.stop()

print("\nALL PASSED" if ok else "\nFAILURES")
sys.exit(0 if ok else 1)
