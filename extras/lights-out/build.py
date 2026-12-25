#!/usr/bin/env python3
"""Lights Out, from its source to a cartridge.

    python3 extras/lights-out/build.py [somewhere.gb]

Without a name it goes where GhostPiOS looks for it, ghostink/boo/lights-out.gb.
A real Game Boy also wants Nintendo's logo in the label before it'll start, and
that's not ours to give away: `rgbfix -v` from RGBDS puts it in, if you've a
flash cartridge to try this on.
"""

import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import asm  # noqa: E402

FONT = """0E11131519110E 040C040404040E 0E11010204081F 1F02040201110E 02060A121F0202 1F101E0101110E 0608101E11110E 1F010204080808
0E11110E11110E 0E11110F01020C 0E1111111F1111 1E11111E11111E 0E11101010110E 1C12111111121C 1F10101E10101F 1F10101E101010
0E11101711110F 1111111F111111 0E04040404040E 0702020202120C 11121418141211 1010101010101F 111B1515111111 11111915131111
0E11111111110E 1E11111E101010 0E11111115120D 1E11111E141211 0F10100E01011E 1F040404040404 1111111111110E 11111111110A04
1111111515150A 11110A040A1111 1111110A040404 1F01020408101F 00000000000C0C 04040404040004 000C0C000C0C00 0000001F000000""".split()
LETTERS = {c: i for i, c in enumerate(" 0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ.!:-")}
RULE, BLOCKS, GHOST, WATCHMAN = 41, 48, 96, 100
STILL = ["grass", "tuft", "path", "lit", "out", "tree", "stone", "hedge", "crypt", "fence"]
WORLD = {".": 0, ",": 1, "=": 2, "c": 3, "T": 5, "S": 6, "H": 7, "X": 8, "f": 9}


def tile(rows):
    """Eight rows of eight shades, as the chip has them: a byte of low bits, a byte of high ones."""
    out = bytearray()
    for r in rows:
        out += bytes((sum((v & 1) << 7 - i for i, v in enumerate(r)), sum((v >> 1) << 7 - i for i, v in enumerate(r))))
    return bytes(out)


def art():
    blocks, name = {}, None
    with open(os.path.join(HERE, "art.txt"), encoding="utf-8") as fh:
        for ln in fh.read().splitlines():
            if ln.startswith(";") or not ln:
                continue
            if m := re.match(r"\[(\w+)\]", ln):
                name = m[1]
                blocks[name] = []
            else:
                blocks[name].append(ln.strip("|") if name != "world" else ln)
    return blocks


def cartridge():
    blocks = art()
    tiles = {0: bytes(16), RULE: tile([[0] * 8, [0] * 8, [3] * 8, [3] * 8, [0] * 8, [0] * 8, [0] * 8, [0] * 8])}
    for i, f in enumerate(FONT):                                      # a dot wider than usual: thin strokes are the first thing ink loses
        rows = [int(f[j:j + 2], 16) << 2 for j in range(0, 14, 2)]
        tiles[i + 1] = tile([[3 * ((r | r >> 1) >> 7 - x & 1) for x in range(8)] for r in rows] + [[0] * 8])
    shade = {" ": 0, ".": 1, "o": 1, "+": 2, "#": 3}
    for n, name in enumerate([*STILL, "ghost", "watchman"]):
        px = [[shade[c] for c in row] for row in blocks[name]]
        first = BLOCKS + n * 4 if name in STILL else {"ghost": GHOST, "watchman": WATCHMAN}[name]
        corners = ((0, 0), (0, 8), (8, 0), (8, 8)) if name in STILL else ((0, 0), (8, 0), (0, 8), (8, 8))     # tall things go down, then across
        for i, (y, x) in enumerate(corners):
            tiles[first + i] = tile([r[x:x + 8] for r in px[y:y + 8]])
    data = b"".join(tiles.get(i, bytes(16)) for i in range(max(tiles) + 1))
    world = bytes(WORLD[c] for row in blocks["world"] for c in row)
    assert len(world) == 256

    with open(os.path.join(HERE, "lights-out.asm"), encoding="utf-8") as fh:
        source = fh.read()
    names = {"block_tile": BLOCKS, "ghost_tile": GHOST, "man_tile": WATCHMAN, "tiles": 0x4000, "tiles_end": 0x4000 + len(data), "world": 0x3F00}
    rom, _ = asm.assemble(source, names=names, letters=LETTERS)
    rom = bytearray(rom)
    assert not any(rom[0x3F00:0x4000]), "the game's grown into its map"
    rom[0x4000:0x4000 + len(data)] = data
    rom[0x3F00:0x4000] = world
    rom[0x134:0x144] = b"LIGHTS OUT".ljust(16, b"\0")
    rom[0x147:0x14C] = bytes((0x03, 0x00, 0x02, 0x01, 0x33))          # a battery, 32K, 8K to save in
    rom[0x144:0x146] = b"BO"
    rom[0x14D] = (-sum(rom[0x134:0x14D]) - 25) & 255
    total = sum(rom) & 0xFFFF
    rom[0x14E:0x150] = total.to_bytes(2, "big")
    return bytes(rom)


if __name__ == "__main__":
    to = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "..", "..", "ghostink", "boo", "lights-out.gb")
    with open(to, "wb") as fh:
        fh.write(cartridge())
    print(os.path.normpath(to))
