#!/usr/bin/env python3
"""Lights On, from its source to a cartridge.

    sudo apt install cc65
    python3 extras/lights-on/build.py [somewhere.sfc]

Without a name it goes where GhostPiOS looks for it, ghostink/boo/lights-on.sfc.
The pictures come out of art.py, the game's in lights-on.s, and ca65 and ld65
(the cc65 package) put it together. It should run on a real console off a flash
cartridge too.
"""

import os
import subprocess
import sys
import tempfile

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import art  # noqa: E402

FONT = {" ": "00000000000000", "!": "04040404040004", "'": "04040800000000", "+": "0004041F040400", ",": "0000000000040408"[:14], "-": "0000001F000000",
        ".": "00000000000C0C", "/": "01020204080810", ":": "000C0C000C0C00", "?": "0E110102040004",
        **dict(zip("0123456789", """0E11131519110E 040C040404040E 0E11010204081F 1F02040201110E 02060A121F0202 1F101E0101110E 0608101E11110E 1F010204080808
0E11110E11110E 0E11110F01020C""".split())),
        **dict(zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ", """0E1111111F1111 1E11111E11111E 0E11101010110E 1C12111111121C 1F10101E10101F 1F10101E101010
0E11101711110F 1111111F111111 0E04040404040E 0702020202120C 11121418141211 1010101010101F 111B1515111111 11111915131111 0E11111111110E
1E11111E101010 0E11111115120D 1E11111E141211 0F10100E01011E 1F040404040404 1111111111110E 11111111110A04 1111111515150A 11110A040A1111
1111110A040404 1F01020408101F""".split()))}


def glyph(c):
    f = FONT.get(c, FONT[" "])
    return np.array([[int(f[j:j + 2], 16) >> 4 - i & 1 for i in range(5)] for j in range(0, 14, 2)], np.uint8)


def planes(px, bits):
    """One 8 by 8 square as the chip has it: planes in pairs, a row at a time."""
    out = bytearray()
    for p in range(0, bits, 2):
        for row in px:
            for q in (p, p + 1):
                out.append(sum((int(v) >> q & 1) << 7 - i for i, v in enumerate(row)))
    return bytes(out)


class Tiles:
    """A pile of squares with no two alike, not even turned over."""

    def __init__(self, bits, most):
        self.bits, self.most, self.data, self.seen = bits, most, bytearray(), {}
        self.add(np.zeros((8, 8), np.uint8))

    def add(self, px):
        for flip, p in ((0, px), (0x4000, px[:, ::-1]), (0x8000, px[::-1]), (0xC000, px[::-1, ::-1])):
            if p.tobytes() in self.seen:
                return self.seen[p.tobytes()] | flip
        n = len(self.seen)
        assert n < self.most, "too many different squares"
        self.seen[px.tobytes()] = n
        self.data += planes(px, self.bits)
        return n

    def map(self, px, attr):
        h, w = px.shape
        return np.array([[self.add(px[y:y + 8, x:x + 8].copy()) | attr for x in range(0, w, 8)] for y in range(0, h, 8)], "<u2")


def colours(rgb):
    return b"".join(((r >> 3) | (g >> 3) << 5 | (b >> 3) << 10).to_bytes(2, "little") for r, g, b in rgb)


def writing():
    """The letters twice, bare (with a shadow, to show up on anything) and on a dark ground, then the edges of a box, then the name."""
    out = b""
    for ground in (0, 1):
        for c in range(32, 96):
            px = np.full((8, 8), ground, np.uint8)
            g = glyph(chr(c))
            g = g | np.pad(g, ((0, 0), (1, 0)))[:, :5]
            if not ground:
                px[1:8, 2:7][g > 0] = 1
            px[0:7, 1:6][g > 0] = 3
            out += planes(px, 2)
    for corner in range(8):                                           # top left, top, top right, left, right, bottom left, bottom, bottom right
        px = np.ones((8, 8), np.uint8)
        if corner in (0, 1, 2):
            px[0:2], px[2] = 0, 3
        if corner in (5, 6, 7):
            px[6:], px[5] = 0, 3
        if corner in (0, 3, 5):
            px[:, 0:2] = 0
            px[:, 2] = np.where(px[:, 2] == 0, 0, 3)
        if corner in (2, 4, 7):
            px[:, 6:] = 0
            px[:, 5] = np.where(px[:, 5] == 0, 0, 3)
        out += planes(px, 2)
    big = np.zeros((32, 224), np.uint8)
    for i, c in enumerate("LIGHTS ON"):
        g = np.repeat(np.repeat(glyph(c), 4, 0), 4, 1)
        big[2:30, 4 + 24 * i:24 + 24 * i][g > 0] = 2 if i > 6 else 3
    edge = big > 0
    for dy in (-1, 0, 1, 2):
        for dx in (-1, 0, 1, 2):
            edge = edge | np.roll(np.roll(big > 0, dy, 0), dx, 1)
    big[edge & (big == 0)] = 1
    for y in range(0, 32, 8):
        for x in range(0, 224, 8):
            out += planes(big[y:y + 8, x:x + 8], 2)
    return out


def everybody():
    """The sprites' own sheet, sixteen squares to a row: Ghostie four times, then once more, the bats and the sparks."""
    ghosts, bats, sparks = art.people()
    px = np.zeros((64, 128), np.uint8)
    for i, g in enumerate(ghosts):
        px[32 * (i // 4):32 * (i // 4) + 32, 32 * (i % 4):32 * (i % 4) + 32] = g
    for i, b in enumerate(bats + sparks):
        px[32:48, 32 + 16 * i:48 + 16 * i] = b
    return b"".join(planes(px[y:y + 8, x:x + 8], 4) for y in range(0, 64, 8) for x in range(0, 128, 8))


def parts():
    """What lights-on.s wants to include: {name: bytes}, and its numbers."""
    v = art.Village()
    dark = np.asarray(v.im).copy()
    for x, y in v.lamps:
        v.lantern(v.d, x, y, True)
    for x, y in v.panes:
        v.pane(v.d, x, y, True)
    lit = np.asarray(v.im)
    town, far = Tiles(4, 512), Tiles(4, 512)
    dark, lit = town.map(dark, 0x0400), town.map(lit, 0x0400)
    back = far.map(np.asarray(art.hills()), 0x0800)
    assert len(v.lamps) == len(v.panes)
    lamps = b""
    for spot in zip(v.lamps, v.panes):                                # where each is, in squares, and the four squares it turns into
        for x, y in spot:
            assert x % 8 == 0 and y % 8 == 0
            lamps += np.array([x // 8, y // 8, *lit[y // 8:y // 8 + 2, x // 8:x // 8 + 2].ravel()], "<u2").tobytes()
    tops = np.packbits(v.tops, axis=1, bitorder="little").tobytes()   # a bit for each square: can you stand on it?
    out = {"town.chr": bytes(town.data), "far.chr": bytes(far.data), "text.chr": writing(), "sprites.chr": everybody(),
           "town.map": dark.tobytes(), "lamps.bin": lamps, "tops.bin": tops,
           "far.map": back[:, :32].tobytes() + back[:, 32:].tobytes(),                     # two screens wide is one, and then the other
           "town.pal": colours(art.TOWN), "far.pal": colours(art.DUSK), "ghost.pal": colours(art.GHOST),
           "text.pal": colours([(0, 0, 0), (24, 20, 40), (255, 232, 120), (255, 255, 255)])}
    return out, {"LAMPS": len(v.lamps), **{n.upper() + "S": len(out[n + ".chr"]) for n in ("town", "far", "text")}, "SPRITES": len(out["sprites.chr"])}


CFG = """
MEMORY {
  ZP:  start = $10, size = $F0, type = rw;
  RAM: start = $0200, size = $1C00, type = rw;
  R0:  start = $8000, size = $7FB0, type = ro, file = %O, fill = yes, fillval = $FF;
  HD:  start = $FFB0, size = $50, type = ro, file = %O, fill = yes, fillval = $00;
  R1:  start = $018000, size = $8000, type = ro, file = %O, fill = yes, fillval = $FF;
  R2:  start = $028000, size = $8000, type = ro, file = %O, fill = yes, fillval = $FF;
  R3:  start = $038000, size = $8000, type = ro, file = %O, fill = yes, fillval = $FF;
}
SEGMENTS {
  ZEROPAGE: load = ZP, type = zp;
  BSS:      load = RAM, type = bss;
  CODE:     load = R0, type = ro;
  HEADER:   load = HD, type = ro;
  BANK1:    load = R1, type = ro;
  BANK2:    load = R2, type = ro;
}
"""


def cartridge():
    files, numbers = parts()
    with tempfile.TemporaryDirectory() as tmp:
        for name, data in files.items():
            with open(os.path.join(tmp, name), "wb") as fh:
                fh.write(data)
        with open(os.path.join(tmp, "numbers.inc"), "w", encoding="ascii") as fh:
            fh.write("".join(f"{k} = {v}\n" for k, v in numbers.items()))
        with open(os.path.join(tmp, "cart.cfg"), "w", encoding="ascii") as fh:
            fh.write(CFG)
        obj, out = os.path.join(tmp, "cart.o"), os.path.join(tmp, "cart.sfc")
        subprocess.run(["ca65", "-I", tmp, "--bin-include-dir", tmp, os.path.join(HERE, "lights-on.s"), "-o", obj], check=True)
        subprocess.run(["ld65", "-C", os.path.join(tmp, "cart.cfg"), obj, "-o", out], check=True)
        with open(out, "rb") as fh:
            rom = bytearray(fh.read())
    assert len(rom) == 0x20000
    rom[0x7FDC:0x7FE0] = b"\xff\xff\0\0"
    total = sum(rom) & 0xFFFF
    rom[0x7FDC:0x7FE0] = (total ^ 0xFFFF).to_bytes(2, "little") + total.to_bytes(2, "little")
    return bytes(rom)


if __name__ == "__main__":
    to = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "..", "..", "ghostink", "boo", "lights-on.sfc")
    rom = cartridge()
    with open(to, "wb") as fh:
        fh.write(rom)
    print(os.path.normpath(to))
