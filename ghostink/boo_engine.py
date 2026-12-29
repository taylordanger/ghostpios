"""Game Boy cartridges, and the machine they go in.

The emulator is ours, in C, in ghostink/boo: the Pi builds it the first time
it's wanted, and it runs as a program of its own (engines.py). Buttons and time
go in one end, a page of ink comes out of the other.

Cartridges are files: .gb or .gbc, or either in a .zip, in ~/gameboy or in
`roms` on the card (cartridges.py). The save a cartridge would have kept with
its battery goes next to it as a .sav, which is what every other emulator does,
so they can be swapped about. One comes in the box: Lights Out, which is ours
(extras/lights-out). `FREE` is a shelf of games whose authors give them away,
fetched one at a time and checked against a sum.
"""

import hashlib
import logging
import os
import struct

from . import cartridges, engines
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
    return engines.whole(program())


def build(say=lambda done, total: None, stop=lambda: False):
    engines.build(SOURCE, FLAGS, program(), say, stop, compiler())


# ============================================================================================================
# Cartridges
ROMS = (".gb", ".gbc", ".sgb")


def places():
    return cartridges.places(MINE)


class Cart(cartridges.Cart):
    ROMS, HOME, W, H, a_second = ROMS, HOME, W, H, A_SECOND

    def label(self, fh):
        top = fh.read(0x150)
        # A real one checks a sum over its label before it'll start. Some homemade ones never knew, but they do all start with a jump.
        if len(top) < 0x150 or self.size < 0x4000 or (-sum(top[0x134:0x14D]) - 25) & 0xFF != top[0x14D] and top[0x101] != 0xC3:
            raise Trouble(f"{os.path.basename(self.path)} isn't a Game Boy cartridge.")
        self.chip, self.colour = top[0x147], top[0x143] == 0xC0
        self.battery = self.chip in (0x03, 0x06, 0x09, 0x0F, 0x10, 0x13, 0x1B, 0x1E, 0xFF)
        return hashlib.sha256(top[0x100:] + struct.pack("<I", self.size)).hexdigest()[:12]

    @property
    def odd(self):
        """The name of the chip in it, if it's one the emulator doesn't know."""
        return CHIPS.get(self.chip, "")

    def about(self):
        return "Game Boy Color" if self.colour else f"{self.size // 1024}K"


def free_path(game):
    return os.path.join(HOME, "free", os.path.basename(game[0]))


def carts():
    """Every cartridge there is, the ones you played last at the front."""
    paths = [(p, None) for p in cartridges.files(places(), ROMS)]
    paths += [(free_path(g), g) for g in FREE if os.path.exists(free_path(g))]
    out = cartridges.shelf(Cart, [*paths, (os.path.join(SOURCE, OURS[0]), OURS)])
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
class Reply:
    _HOW = struct.Struct("<2sBB6I4B17s15x")
    SIZE = _HOW.size

    def __init__(self, data):
        (magic, flags, self.quiet, self.pictures, self.prints, self.turns, self.scenes, self.holds, self.ran, self.ok, self.behind,
         self.saves, self.byte, title) = self._HOW.unpack_from(data)
        if magic != b"Bo":
            raise Trouble("the engine said something odd")
        self.wide, self.dark, self.stuck, self.colour, self.battery, self.odd, self.watching = (bool(flags >> i & 1) for i in range(7))
        self.title = title.split(b"\0")[0].decode("latin1")


class Engine(cartridges.Machine):
    """`width` by `height` of the game's dots, `scale` of ink's to one of those."""
    W, H, REPLY = W, H, Reply

    def __init__(self, cart, width=WIDE, height=TALL, scale=2, exe=None):
        self.scale = scale
        super().__init__(cart, width * scale, height * scale, [exe or program(), cart.rom(), cart.sav(), cart.folder, str(width), str(height), str(scale)])

    @classmethod
    def live(cls, cart):
        """For the 4.2", with as much round it as there's room for."""
        return cls(cart)

    @classmethod
    def still(cls, cart, w, h):
        """Just the game's own picture, as big as it'll go in w by h dots."""
        scale = min(w // W, h // H, 8)
        if scale < 1:
            raise Trouble(f"It needs {W} by {H} dots, and there are only {w} by {h} here.")
        return cls(cart, W, H, scale)
