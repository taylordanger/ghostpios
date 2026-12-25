"""Game Boy cartridges, and the machine they go in.

The emulator is ours, in C, in ghostink/boo: the Pi builds it the first time
it's wanted, and it runs as a program of its own (engines.py). Buttons and time
go in one end, a page of ink comes out of the other.

Cartridges are files: .gb or .gbc, or either in a .zip, in ~/gameboy. The save
a cartridge would have kept with its battery goes next to it as a .sav, which
is what every other emulator does, so they can be swapped about. One comes in
the box: Lights Out, which is ours (extras/lights-out). `FREE` is a shelf of
games whose authors give them away, fetched one at a time and checked against a
sum.
"""

import hashlib
import json
import logging
import os
import re
import struct
import time
import zipfile

import numpy as np

from . import engines
from .engines import Trouble, compiler, download

log = logging.getLogger("ghostink.boo")

SOURCE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "boo")
HOME = os.path.expanduser("~/.local/share/ghostink/gameboo")
MINE = os.path.expanduser("~/gameboy")
FLAGS = ["-std=gnu17", "-O2", "-Wall"]

W, H = 160, 144                          # what a Game Boy shows
WIDE, TALL = 200, 150                    # and the most of a page there can be round it
A_SECOND = 4194304 / 70224               # pictures
RIGHT, LEFT, UP, DOWN, A, B, SELECT, START = (1 << i for i in range(8))
FOLLOWS, STEPS, PAGES = range(3)         # the camera
FOUR, COMIC, WOODCUT = range(3)          # the shades
CHIPS = {0x20: "MBC6", 0x22: "MBC7", 0xFC: "Pocket Camera", 0xFD: "TAMA5", 0xFE: "HuC3", 0x0B: "MMM01", 0x0C: "MMM01", 0x0D: "MMM01"}

_COMMIT = "d345ef2a03a97ede6977c7130e7055e065afa87d"
_FROM = f"https://raw.githubusercontent.com/gbdev/database/{_COMMIT}/entries/"
# (file, title, who by, licence, what it is, bytes, sum)
OURS = ("lights-out.gb", "Lights Out", "GhostPiOS", "it's ours", "Ghostie's own cartridge. Put out every lamp in the graveyard.", 32768, "")
FREE = [
    ("big2small/big2small.gb", "Big2Small", "mdsteele", "GPL-3", "An elephant, a goat and a mouse, and a lot of peanuts in awkward places.",
     65536,
     "59c096333f93c12c8eb25a5fcffa2be15001abcd5d20b9a82c2bc2dae7e625b2"),
    ("carazu/carazu.gb", "Carazu", "Martin Holtkamp", "GPL-3", "Run, jump, find the way out. The page holds still while you do.", 262144,
     "eef9dea9ecba15be7b21f3495e8c8bad937a0b2245cac09eec8baf61dfc91fb5"),
    ("tobutobugirl/tobu.gb", "Tobu Tobu Girl", "Tangram Games", "MIT, art CC BY 4.0", "Your cat has floated off. Go and get it.", 262144,
     "5d3871cae77db2287807e8914fd21f76203e73aa3fec20955489d45cb4571d8f"),
    ("ucity/ucity.gbc", "uCity", "AntonioND", "GPL-3", "A whole city, one tile at a time. It'll want roads.", 131072,
     "0d608db175dd8ba22780be5df5fc17bf135876f6964f58ee141e4f8d81c62947"),
    ("libbet/libbet.gb", "Libbet and the Magic Floor", "Damian Yerrick", "zlib", "Roll across every tile. Harder than it sounds.", 32768,
     "079d161bf2bff4f3baec01339b4f6f02ff6f966c69456885a165b97aac11fa12"),
    ("waternet/waternet.gbc", "Waternet", "Willems Davy", "MIT", "Turn the pipes until the water gets everywhere.", 32768,
     "76bfa37e0db237d5d50a3084fca9a876592aaabfd6a9533adadd2d356998423d"),
    ("geometrix/geometrix.gbc", "Geometrix", "AntonioND", "GPL-3", "Swap shapes. Three in a row.", 32768,
     "f13575af6bf87003c3eef8c2cab67a49ca6b02aa23ff6a31a38beb96d6eb1795"),
    ("gb-wordyl/GBWORDYL_0.85_en.gb", "GB-Wordyl", "bbbbbr", "GPL-3", "Five letters, six guesses.", 32768,
     "acc12e3e920e0c432606846da60a5ca9bba21f8012304e8de4a26f88273d14de"),
    ("airaki/airaki.gb", "Airaki", "furrtek", "GPL-3", "Match swords to hit a monster. It's matching too.", 32768,
     "fd8fe6e023d9969935e05e7469c0f687f34a430d1a71fdeb5bb30183ce1ea2dd"),
]


# ============================================================================================================
# Building it
_stamp = None


def program():
    global _stamp
    _stamp = _stamp or engines.stamp(SOURCE, FLAGS)
    return os.path.join(HOME, f"ghostboo-{_stamp}")


def built():
    return os.access(program(), os.X_OK)


def build(say=lambda done, total: None, stop=lambda: False):
    engines.build(SOURCE, FLAGS, program(), say, stop, compiler())


# ============================================================================================================
# Cartridges
ROMS = (".gb", ".gbc", ".sgb")


def places():
    """Where yours might be. The first is where they ought to be."""
    home = os.path.expanduser("~")
    return [MINE, os.path.join(home, "roms"), os.path.join(home, "roms", "gb"), os.path.join(home, "roms", "gbc"),
            os.path.join(home, "Downloads")]


def tidy(name):
    """'Some_Game (USA, Europe) (Rev 1) [!]' is called Some Game."""
    out = re.split(r"\s*[(\[]", name.replace("_", " "), maxsplit=1)[0].strip()
    if out.endswith(", The"):
        out = "The " + out[:-5]
    return out or name


class Cart:
    """A file that's a cartridge. Trouble if it isn't one."""

    def __init__(self, path, free=None):
        self.path, self.free, self.inside = path, free, None
        try:
            if path.lower().endswith(".zip"):
                with zipfile.ZipFile(path) as z:
                    found = [i for i in z.infolist() if i.filename.lower().endswith(ROMS) and i.file_size <= 0x1000000]
                    if not found:
                        raise Trouble("There's no cartridge in that zip.")
                    self.inside, size = found[0].filename, found[0].file_size
                    with z.open(found[0]) as fh:
                        top = fh.read(0x150)
            else:
                size = os.path.getsize(path)
                with open(path, "rb") as fh:
                    top = fh.read(0x150)
        except (OSError, zipfile.BadZipFile, NotImplementedError, RuntimeError) as exc:
            if isinstance(exc, Trouble):
                raise
            raise Trouble(f"Couldn't read {os.path.basename(path)}.") from exc
        # A real one checks a sum over its label before it'll start. Some homemade ones never knew, but they do all start with a jump.
        if len(top) < 0x150 or size < 0x4000 or (-sum(top[0x134:0x14D]) - 25) & 0xFF != top[0x14D] and top[0x101] != 0xC3:
            raise Trouble(f"{os.path.basename(path)} isn't a Game Boy cartridge.")
        self.size, self.chip, self.colour = size, top[0x147], top[0x143] == 0xC0
        self.battery = self.chip in (0x03, 0x06, 0x09, 0x0F, 0x10, 0x13, 0x1B, 0x1E, 0xFF)
        self.key = hashlib.sha256(top[0x100:] + struct.pack("<I", size)).hexdigest()[:12]
        self.name = free[1] if free else tidy(os.path.splitext(os.path.basename(self.inside or path))[0])
        self.folder = os.path.join(HOME, "carts", self.key)

    @property
    def odd(self):
        """The name of the chip in it, if it's one the emulator doesn't know."""
        return CHIPS.get(self.chip, "")

    def rom(self):
        """A plain file to play it from."""
        if not self.inside:
            return self.path
        out = os.path.join(self.folder, "cart.gb")
        if not os.path.exists(out) or os.path.getsize(out) != self.size:
            os.makedirs(self.folder, exist_ok=True)
            with zipfile.ZipFile(self.path) as z, open(out + ".part", "wb") as fh:
                fh.write(z.read(self.inside))
            os.replace(out + ".part", out)
        return out

    def sav(self):
        """Next to it, where another emulator would look, unless that's somewhere we can't write."""
        beside = os.path.splitext(self.path)[0] + ".sav"
        if self.free or not (os.access(beside, os.W_OK) if os.path.exists(beside) else os.access(os.path.dirname(self.path) or ".", os.W_OK)):
            return os.path.join(self.folder, "cart.sav")
        return beside

    # -- where you'd got to -----------------------------------------------------------------------------------------
    def slot(self, n):
        return os.path.join(self.folder, f"slot{n}.state")

    def note(self):
        """{"when", "seconds", ...}, how it was left, or {}."""
        try:
            with open(os.path.join(self.folder, "note.json"), encoding="utf-8") as fh:
                out = json.load(fh)
            return out if isinstance(out, dict) else {}
        except (OSError, ValueError):
            return {}

    def write_note(self, **kw):
        out = dict(self.note(), **kw)
        os.makedirs(self.folder, exist_ok=True)
        path = os.path.join(self.folder, "note.json")
        with open(path + ".part", "w", encoding="utf-8") as fh:
            json.dump(out, fh, indent=1)
        os.replace(path + ".part", path)

    def last_picture(self):
        """The shades it was showing when you left it, or None."""
        try:
            got = np.fromfile(os.path.join(self.folder, "last.shades"), np.uint8)
            return got.reshape(H, W) & 3
        except (OSError, ValueError):
            return None

    def keep_picture(self, shades):
        os.makedirs(self.folder, exist_ok=True)
        path = os.path.join(self.folder, "last.shades")
        with open(path + ".part", "wb") as fh:
            fh.write(shades.tobytes())
        os.replace(path + ".part", path)


def free_path(game):
    return os.path.join(HOME, "free", os.path.basename(game[0]))


def carts():
    """Every cartridge there is, the ones you played last at the front."""
    out, seen = [], set()
    paths = []
    for place in places():
        try:
            names = sorted(os.listdir(place), key=str.lower)
        except OSError:
            continue
        # ~/Downloads is full of zips that are nothing of the sort
        ends = ROMS if place.endswith("Downloads") else (*ROMS, ".zip")
        paths += [(os.path.join(place, n), None) for n in names if n.lower().endswith(ends) and not n.startswith(".")]
    paths += [(free_path(g), g) for g in FREE if os.path.exists(free_path(g))]
    paths.append((os.path.join(SOURCE, OURS[0]), OURS))
    for path, game in paths:
        try:
            c = Cart(path, game)
        except Trouble as exc:
            log.info("%s", exc)
            continue
        if c.key not in seen:
            seen.add(c.key)
            out.append(c)
    when = {c.key: c.note().get("when", "") for c in out}
    out.sort(key=lambda c: (c.free is not OURS, c.name.lower()))
    out.sort(key=lambda c: when[c.key], reverse=True)
    return out


def fetch(game, say=lambda done, total: None, stop=lambda: False, url=None):
    """One of the free ones. The Cart."""
    path = free_path(game)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    try:
        download(url or _FROM + game[0], game[6], path, say, stop, game[5])
    except OSError as exc:
        log.warning("%s: %s", game[1], exc)
        raise Trouble(f"Couldn't fetch it: {getattr(exc, 'reason', exc)}"[:90]) from exc
    return Cart(path, game)


# ============================================================================================================
_REPLY = struct.Struct("<2sBB6I4B17s15x")


class Reply:
    def __init__(self, data):
        (magic, flags, self.quiet, self.pictures, self.prints, self.turns, self.scenes, self.holds, self.ran, self.ok, self.behind,
         self.saves, self.byte, title) = _REPLY.unpack_from(data)
        if magic != b"Bo":
            raise Trouble("the engine said something odd")
        self.wide, self.dark, self.stuck, self.colour, self.battery, self.odd = (bool(flags >> i & 1) for i in range(6))
        self.title = title.split(b"\0")[0].decode("latin1")


class Engine(engines.Piped):
    """A cartridge in the machine, switched on. `state` is how it's getting on, and `page` what it looks like: rows of
    packed bits, 1 for black, `scale` dots to one of the game's."""

    def __init__(self, cart, width=WIDE, height=TALL, scale=2, exe=None):
        self.cart, self.width, self.height, self.scale = cart, width, height, scale
        self.stride = (width * scale + 7) // 8
        self.state = self.page = None
        os.makedirs(cart.folder, exist_ok=True)
        super().__init__([exe or program(), cart.rom(), cart.sav(), cart.folder, str(width), str(height), str(scale)],
                         _REPLY.size + self.stride * height * scale, cart.folder)
        self.start()

    def take(self, data):
        self.state = Reply(data)
        self.page = np.frombuffer(data[_REPLY.size:], np.uint8).reshape(self.height * self.scale, self.stride)
        return self.state

    def run(self, pictures, keys=0):
        return self.send(ord("T"), min(255, pictures), keys)

    def move(self, keys, hold=6, most=9):
        """Press these, let go, and carry on until the page settles: `most` tens of pictures at the outside."""
        return self.send(ord("U"), hold, keys, most)

    def camera(self, how):
        return self.send(ord("O"), 0, how)

    def shades(self, how):
        return self.send(ord("O"), 1, how)

    def save(self, slot):
        return bool(self.send(ord("S"), slot).ok)

    def load(self, slot):
        return bool(self.send(ord("L"), slot).ok)

    def back(self, halves):
        """Go back this many half seconds. False if that's as far as it remembers."""
        return bool(self.send(ord("R"), halves).ok)

    def restart(self):
        return self.send(ord("X"))

    def flush(self):
        return self.send(ord("B"))

    def peek(self, at):
        """A byte of its memory. For the tests."""
        return self.send(ord("M"), at & 255, at >> 8).byte

    def picture(self):
        """The game's own picture: 144 rows of 160 shades, 0 for white to 3 for black."""
        self.say(ord("P"))
        data = self.answer(_REPLY.size + W * H)
        self.state = Reply(data)
        return np.frombuffer(data[_REPLY.size:], np.uint8).reshape(H, W)

    def keep(self, slot=0, seconds=0.0):
        """Your place: the machine, its picture, and when."""
        if not self.save(slot):
            return False
        if slot == 0:
            self.cart.keep_picture(self.picture())
            self.cart.write_note(when=time.strftime("%Y-%m-%d %H:%M:%S"), seconds=round(self.cart.note().get("seconds", 0) + seconds))
        return True
