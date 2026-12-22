"""NMEA: what GPS modules say, turned into where you are.

Reads GGA, RMC, GSV and VTG from any talker (GP, GN, GL, GA, GB...), and
one sentence of our own that a board can add for its other sensors:

    $PSTAR,T,21.5,H,48,X,0.01,Y,0.02,Z,1.00*hh

(temperature C, humidity %, acceleration in g; any of them, any order).
"""

import calendar
import time
from dataclasses import dataclass, field


@dataclass
class Fix:
    ok: bool = False               # a position worth using
    lat: float = 0.0
    lon: float = 0.0
    alt: float | None = None       # metres above sea level
    speed: float = 0.0             # m/s
    course: float | None = None    # degrees true; None when barely moving
    used: int = 0                  # satellites used
    hdop: float | None = None
    utc: float | None = None       # epoch seconds, from the satellites
    at: float = 0.0                # time.monotonic() of the last good position
    sats: dict = field(default_factory=dict)      # (talker, id) -> (elevation, azimuth, snr)
    heard: float = 0.0             # time.monotonic() of the last valid sentence of any kind


def checksum(body):
    c = 0
    for ch in body:
        c ^= ord(ch)
    return c


def sentence(body):
    return f"${body}*{checksum(body):02X}"


def split(line):
    """The fields of a valid sentence, or None. A checksum is required, except on $PSTAR."""
    line = line.strip()
    i = line.find("$")
    if i < 0:
        return None
    line = line[i + 1:]
    body, star, given = line.partition("*")
    if star:
        try:
            if checksum(body) != int(given[:2], 16):
                return None
        except ValueError:
            return None
    elif not body.startswith("PSTAR"):
        return None
    return body.split(",")


def _deg(v, hemi):
    """ddmm.mmmm -> degrees"""
    dot = v.index(".") if "." in v else len(v)
    d = int(v[:dot - 2]) + float(v[dot - 2:]) / 60
    return -d if hemi in ("S", "W") else d


def _num(v, kind=float):
    try:
        return kind(v)
    except ValueError:
        return None


class Reader:
    """Feed it bytes or lines; it keeps `fix` current."""

    SLOW = 0.4                     # m/s: below this a GPS course is noise

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.fix = Fix()
        self.extra = {}            # from $PSTAR: T, H, X, Y, Z
        self.extra_at = 0.0
        self._buf = ""
        self._parts = {}
        

    def bytes(self, data):
        """Returns how many valid sentences were in it."""
        self._buf += data.decode("ascii", "replace")
        good = 0
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            good += self.line(line)
        self._buf = self._buf[-400:]
        return good

    def line(self, line):
        f = split(line)
        if not f or not f[0]:
            return 0
        try:
            if f[0] == "PSTAR":
                self._pstar(f)
            else:
                getattr(self, "_" + f[0][2:].lower(), lambda f: None)(f)
        except (ValueError, IndexError):
            return 0
        self.fix.heard = self.clock()
        return 1

    def _pstar(self, f):
        for k, v in zip(f[1::2], f[2::2]):
            n = _num(v)
            if n is not None and k in ("T", "H", "X", "Y", "Z"):
                self.extra[k] = n
        self.extra_at = self.clock()

    def _gga(self, f):
        q = _num(f[6], int) or 0
        self.fix.used = _num(f[7], int) or 0
        self.fix.hdop = _num(f[8])
        if q > 0 and f[2] and f[4]:
            self.fix.lat, self.fix.lon = _deg(f[2], f[3]), _deg(f[4], f[5])
            self.fix.alt = _num(f[9])
            self.fix.ok, self.fix.at = True, self.clock()
        elif q == 0:
            self.fix.ok = False

    def _rmc(self, f):
        if f[2] != "A":
            self.fix.ok = False
            return
        self.fix.lat, self.fix.lon = _deg(f[3], f[4]), _deg(f[5], f[6])
        self.fix.ok, self.fix.at = True, self.clock()
        self.fix.speed = (_num(f[7]) or 0.0) * 0.514444
        c = _num(f[8])
        self.fix.course = c if c is not None and self.fix.speed >= self.SLOW else None
        if len(f[1]) >= 6 and len(f[9]) == 6:
            self.fix.utc = calendar.timegm((2000 + int(f[9][4:6]), int(f[9][2:4]), int(f[9][:2]),
                                            int(f[1][:2]), int(f[1][2:4]), int(f[1][4:6]), 0, 0, 0))

    def _vtg(self, f):
        k = _num(f[7])
        if k is not None:
            self.fix.speed = k / 3.6

    def _gsv(self, f):
        talker, total, n = f[0][:2], int(f[1]), int(f[2])
        got = self._parts.setdefault(talker, {})
        if n == 1:
            got.clear()
        for i in range(4, len(f) - 3, 4):
            sid = _num(f[i], int)
            if sid is None:
                continue
            el, az, snr = (_num(f[i + k], int) for k in (1, 2, 3))
            if el is not None and az is not None:
                got[sid] = (el, az, snr or 0)
        if n == total:
            sats = {k: v for k, v in self.fix.sats.items() if k[0] != talker}
            sats.update({(talker, s): v for s, v in got.items()})
            self.fix.sats = sats
