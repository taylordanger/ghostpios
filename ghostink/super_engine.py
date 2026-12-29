"""Super Nintendo cartridges, and the machine they go in.

The console is bsnes, in vendor/bsnes, and under the GPL (see the README there).
What's ours is at either end of it: ghost/super.cpp, which has buttons and time
going in and a page of ink coming out, and ghost/art.c, which draws the page.
The Pi builds it the first time it's wanted, which takes half a minute or so,
and it runs as a program of its own.

Cartridges are files: .sfc or .smc, or either in a .zip, in ~/snes or in `roms`
on the card (cartridges.py). The save goes next to it as a .srm, as everybody
else has it. One comes in the box: Lights On, which is ours (extras/lights-on).
"""

import hashlib
import os
import struct

from . import cartridges, engines
from .engines import Trouble, compiler, compiler_plus

SOURCE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "vendor", "bsnes")
HOME = os.path.expanduser("~/.local/share/ghostink/superboo")
MINE = os.path.expanduser("~/snes")
FLAGS = ["-O3", f"-I{SOURCE}", "-DBUILD_PERFORMANCE", "-DNDEBUG", "-DLIBCO_MPROTECT", "-fno-strict-aliasing", "-fwrapv", "-w"]
EACH_KB = 400_000                        # what the compiler wants, for the biggest of them
FILES = ["sfc/coprocessor/coprocessor.cpp", "sfc/ppu/ppu.cpp", "sfc/cartridge/cartridge.cpp", "ghost/super.cpp",      # the slowest first
         "processor/arm7tdmi/arm7tdmi.cpp", "processor/wdc65816/wdc65816.cpp", "sfc/cpu/cpu.cpp", "sfc/ppu-fast/ppu.cpp",
         "sfc/interface/interface.cpp", "sfc/system/system.cpp", "sfc/controller/controller.cpp", "sfc/memory/memory.cpp", "sfc/smp/smp.cpp",
         "sfc/dsp/dsp.cpp", "sfc/expansion/expansion.cpp", "sfc/slot/slot.cpp", "processor/spc700/spc700.cpp", "emulator/emulator.cpp",
         "libco/libco.c", "ghost/art.c"]

W, H = 256, 224                          # what a Super Nintendo shows
UP, DOWN, LEFT, RIGHT, B, A, Y, X, L, R, SELECT, START = (1 << i for i in range(12))
FOLLOWS, STEPS, PAGES = range(3)         # the camera
FOUR, COMIC, WOODCUT = range(3)          # the shades
ROMS = (".sfc", ".smc")
OURS = ("lights-on.sfc", "Lights On", "GhostPiOS", "it's ours", "Somebody's put out every lamp in the village. Ghostie's on his way.", 131072, "")
# dots of ink to dots of the game's, the best first. Less than one and it loses a line here and there, but it's that or nothing
ZOOMS = ((4, 1), (3, 1), (5, 2), (2, 1), (5, 3), (3, 2), (4, 3), (5, 4), (1, 1), (7, 8), (3, 4))
MOST_W, MOST_H = 1304, 984


# ============================================================================================================
# Building it
_stamp = None


def program():
    global _stamp
    if not _stamp:
        everything = sorted(os.path.join(here, n) for here, _, names in os.walk(SOURCE) for n in names if n.endswith((".c", ".h", ".cpp", ".hpp")))
        _stamp = engines.stamp(SOURCE, [f for f in FLAGS if not f.startswith("-I")], everything)
    return os.path.join(HOME, f"ghostsuper-{_stamp}")


def built():
    return engines.whole(program())


def build(say=lambda done, total: None, stop=lambda: False):
    engines.build(SOURCE, ["-std=gnu17", *FLAGS], program(), say, stop, compiler(), FILES, (compiler_plus(), ["-std=c++17", *FLAGS]), EACH_KB)


# ============================================================================================================
# Cartridges
_LIKELY = {0x78: 8, 0x18: 8, 0x38: 8, 0x9C: 8, 0x4C: 8, 0x5C: 8, 0xC2: 4, 0xE2: 4, 0xAD: 4, 0xAE: 4, 0xAC: 4, 0xAF: 4, 0xA9: 4, 0xA2: 4,
           0xA0: 4, 0x20: 4, 0x22: 4, 0x40: -4, 0x60: -4, 0x6B: -4, 0xCD: -4, 0xEC: -4, 0xCC: -4, 0x00: -8, 0x02: -8, 0xDB: -8, 0x42: -8, 0xFF: -8}


def _likely(bank, at):
    """How much this looks like a label, `at` where it'd be in this 32K: what comes first when it's switched on, and does its sum
    add up? The way bsnes does it, so that we agree."""
    label = bank[0x7FB0:0x8000]
    if len(label) < 0x50:
        return 0
    first = label[0x4C] | label[0x4D] << 8
    if first < 0x8000:
        return 0
    score = _LIKELY.get(bank[first & 0x7FFF], 0)
    inverse, total = struct.unpack_from("<HH", label, 0x2C)
    score += 4 * (inverse + total == 0xFFFF) + 2 * (label[0x25] & ~0x10 == {0x7FB0: 0x20, 0xFFB0: 0x21}.get(at))
    return max(0, score)


class Cart(cartridges.Cart):
    ROMS, SAV, HOME, W, H = ROMS, ".srm", HOME, W, H

    def label(self, fh):
        """There's no telling where it is without looking. There are four places, depending how the thing's wired."""
        skip = 512 if self.size & 0x7FFF == 512 else 0                # a floppy disk copier's own label, on the front
        size, best, known = self.size - skip, (0, b""), hashlib.sha256()
        for at in (0x7FB0, 0xFFB0, 0x407FB0, 0x40FFB0):
            if size < at + 0x50:
                continue
            fh.seek(skip + (at & ~0x7FFF))
            bank = fh.read(0x8000)
            known.update(bank)
            score = _likely(bank, at)
            score += 4 * (at > 0x400000 and score > 0)
            best = max(best, (score, bank[0x7FB0:0x8000]), key=lambda b: b[0])
        score, top = best
        if not score:
            raise Trouble(f"{os.path.basename(self.path)} isn't a Super Nintendo cartridge.")
        self.kind, self.sub, self.country = top[0x26], top[0x0F], top[0x29]
        self.a_second = 60.0988 if self.country in (0x00, 0x01, 0x0B, 0x0D, 0x0F, 0x10) else 50.0070
        # Somebody's translation of it has the same label as the one it's of. So a few dips into the rest, or if it's zipped its
        # sum's been done already
        if self.sum is None:
            for i in range(2, 9):
                fh.seek(max(0, skip + size * i // 8 - 0x1000))
                known.update(fh.read(0x1000))
        known.update(struct.pack("<II", size, self.sum or 0))
        return known.hexdigest()[:12]

    @property
    def odd(self):
        """An adapter for some other cartridge, which is no use without one. (Chips are looked into when it's switched on.)"""
        return "Super Game Boy" if self.kind == 0xE3 else ""

    def about(self):
        return f"Super Nintendo, {self.size >> 10}K"


def places():
    return cartridges.places(MINE)


def carts():
    """Every one there is, the ones you played last at the front."""
    out = cartridges.shelf(Cart, [(p, None) for p in cartridges.files(places(), ROMS)] + [(os.path.join(os.path.dirname(__file__), "boo", OURS[0]), OURS)])
    when = {c.key: c.note().get("when", "") for c in out}
    out.sort(key=lambda c: (c.free is not OURS, c.name.lower()))
    out.sort(key=lambda c: when[c.key], reverse=True)
    return out


# ============================================================================================================
class Reply:
    _HOW = struct.Struct("<2sBB6I4B17sB14s")
    SIZE = _HOW.size

    def __init__(self, data):
        (magic, flags, self.quiet, self.pictures, self.prints, self.turns, self.scenes, self.holds, self.ran, self.ok, self.behind,
         self.saves, self.byte, title, self.world, kinds) = self._HOW.unpack_from(data)
        if magic != b"Su":
            raise Trouble("the engine said something odd")
        self.wide, self.dark, self.stuck, self.colour, self.battery, self.missing, self.slow, self.watching = (bool(flags >> i & 1) for i in range(8))
        self.title = title.split(b"\0")[0].decode("latin1")
        self.kinds = [kinds[i:i + 4].decode("ascii", "replace") for i in (0, 4, 8)]


class Engine(cartridges.Machine):
    """`width` by `height` dots of ink, `up` of those to `down` of the game's."""
    W, H, TWO, REPLY = W, H, True, Reply

    def __init__(self, cart, width=400, height=300, up=4, down=3, exe=None):
        self.up, self.down = up, down
        super().__init__(cart, width, height, [exe or program(), cart.rom(), cart.sav(), cart.folder, str(width), str(height), str(up), str(down)])
        if self.state.missing:
            self.close()
            raise Trouble("That one has a chip in it that nobody's allowed to give you a copy of.")

    @classmethod
    def live(cls, cart):
        """For the 4.2", with as much round it as there's room for, which isn't much."""
        return cls(cart)

    @classmethod
    def still(cls, cart, w, h):
        """Just the game's own picture, as big as it'll go in w by h dots."""
        for up, down in ZOOMS:
            wide, tall = -(-W * up // down), -(-H * up // down)
            if wide <= min(w, MOST_W) and tall <= min(h, MOST_H):
                return cls(cart, wide, tall, up, down)
        raise Trouble(f"It needs {W * 3 // 4} by {H * 3 // 4} dots, and there are only {w} by {h} here.")
