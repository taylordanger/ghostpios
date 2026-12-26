"""The pictures in Lights On, drawn by numbers: a village at dusk, 1024 dots long, with every lamp in it out.

`village` marks where you can stand as it goes, and where the lamps are, so the
drawing's the map as well. Colour 0 is always "nothing here".
"""

import glob
import os

import numpy as np
from PIL import Image, ImageDraw

W, H = 1024, 256
SPRITES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "ghostink", "shell", "sprites", "ghostie")

# sixteen colours to a sheet, the first of which nobody sees
TOWN = [(0, 0, 0), (24, 20, 40), (64, 64, 96), (104, 104, 136), (152, 152, 176), (240, 236, 224), (96, 40, 64), (152, 64, 80), (208, 112, 104),
        (80, 56, 56), (144, 104, 80), (40, 80, 72), (88, 144, 96), (255, 232, 120), (248, 168, 64), (200, 200, 208)]
INK, SLATE, STONE, PALE, WHITE, ROOF, TILES, TILELIT, WOOD, PLANK, GRASS, LEAF, GLOW, FLAME, CHALK = range(1, 16)
DUSK = [(0, 0, 0), (184, 192, 240), (200, 200, 240), (216, 208, 240), (232, 212, 232), (248, 216, 224), (255, 248, 232), (232, 224, 224),
        (168, 164, 212), (136, 136, 192), (108, 108, 168), (232, 232, 248), (208, 212, 244), (0, 0, 0), (0, 0, 0), (0, 0, 0)]
GHOST = [(0, 0, 0), (16, 12, 24), (96, 56, 88), (200, 136, 176), (232, 176, 208), (248, 208, 232), (255, 240, 248), (255, 255, 255),
         (72, 64, 104), (120, 112, 152), (176, 168, 200), (255, 232, 120), (248, 168, 64), (200, 40, 72), (0, 0, 0), (0, 0, 0)]


def sheet(w, h, palette, fill=0):
    im = Image.new("P", (w, h), fill)
    im.putpalette([v for c in palette for v in c] + [0] * (768 - 3 * len(palette)))
    return im, ImageDraw.Draw(im)


class Village:
    """The sheet you walk on. `tops` is where feet stop, a flag for each 8 by 8 square; `lamps` and `panes` are what lights up."""

    def __init__(self, seed=31):
        self.im, self.d = sheet(W, H, TOWN)
        self.tops = np.zeros((H // 8, W // 8), np.uint8)
        self.lamps, self.panes = [], []
        self.rng = np.random.default_rng(seed)
        self.draw()

    def stand(self, x0, x1, y):
        self.tops[y // 8, x0 // 8:x1 // 8] = 1

    def ground(self, y=224):
        d, r = self.d, self.rng
        for i in range(0, W, 16):
            d.rectangle((i, y, i + 15, H), fill=SLATE)
            d.line((i, y + 6, i + 15, y + 6), fill=INK)
            d.rectangle((i, y, i + 15, y + 5), fill=GRASS)
            for k in range(0, 16, 4):
                d.line((i + k, y + (k >> 2) % 2, i + k + 1, y + (k >> 2) % 2), fill=LEAF)
                d.point((i + k + 2, y + 6), fill=GRASS)
            if i // 16 % 3 == 0:
                d.rectangle((i + 3, y + 12, i + 8, y + 15), fill=STONE)
                d.line((i + 3, y + 12, i + 8, y + 12), fill=PALE)
            if i // 16 % 4 == 2:
                d.rectangle((i + 8, y + 21, i + 13, y + 24), fill=STONE)
        d.line((0, y - 1, W, y - 1), fill=INK)
        self.stand(0, W, y)
        for i in sorted(set(int(v) for v in r.integers(1, W // 16 - 1, 26))):              # a bit of it longer than the rest
            x = i * 16
            d.line((x + 5, y - 1, x + 3, y - 6), fill=GRASS)
            d.line((x + 7, y - 1, x + 8, y - 8), fill=LEAF)
            d.line((x + 9, y - 1, x + 12, y - 5), fill=GRASS)

    def house(self, x, w, wall, top, floors, door=None, chimney=None, panes=()):
        """Walls from `wall` down, a roof from there up to `top`, flat along the ridge so there's somewhere to stand."""
        d, ground = self.d, 224
        lean = 16
        d.rectangle((x, wall, x + w - 1, ground - 1), fill=CHALK, outline=INK)
        for y in range(wall + 4, ground, 8):                                               # stones, here and there
            for k in range(x + 8 + (y // 8 % 2) * 8, x + w - 12, 32):
                d.line((k, y, k + 6, y), fill=PALE)
                d.line((k + 6, y, k + 6, y + 3), fill=PALE)
        for y in range(wall, ground, 48):                                                  # beams
            d.rectangle((x, y, x + w - 1, y + 3), fill=WOOD, outline=INK)
        for k in (x, x + w - 5):
            d.rectangle((k, wall, k + 4, ground - 1), fill=WOOD, outline=INK)
        d.rectangle((x + w - 12, wall + 4, x + w - 6, ground - 1), fill=PALE)
        # the roof hangs over a bit
        n = wall - top
        for i in range(n):
            a = x - 8 + lean * (n - 1 - i) // n
            d.line((a, top + i, 2 * x + w - 1 - a, top + i), fill=TILES)
        for j, y in enumerate(range(top + 7, wall, 8)):                                    # rows of tiles, every other one shifted
            a = x - 8 + lean * (wall - 1 - y) // n
            b = 2 * x + w - 1 - a
            d.line((a, y, b, y), fill=INK)
            for k in range((a // 8) * 8 + 8 + (j % 2) * 4, b, 8):
                d.line((k, y - 7, k, y), fill=ROOF)
                if k + 5 < b:
                    d.line((k + 2, y - 6, k + 3, y - 6), fill=TILELIT)
        d.line((x - 8 + lean, top, x + w + 7 - lean, top), fill=INK)
        d.line((x - 8 + lean, top + 1, x + w + 7 - lean, top + 1), fill=TILELIT)
        d.line((x - 8, wall - 1, x + w + 7, wall - 1), fill=INK)
        d.line((x - 8, wall - 1, x - 8 + lean, top), fill=INK)
        d.line((x + w + 7, wall - 1, x + w + 7 - lean, top), fill=INK)
        self.stand((x + 8) // 8 * 8, (x + w - 8) // 8 * 8, top)
        if chimney is not None:
            c = x + chimney
            d.rectangle((c, top - 24, c + 15, top + 6), fill=STONE, outline=INK)
            d.rectangle((c - 2, top - 24, c + 17, top - 19), fill=PALE, outline=INK)
            for y in range(top - 16, top + 4, 6):
                d.line((c + 1, y, c + 14, y), fill=SLATE)
            self.stand(c, c + 16, top - 24)
        if door is not None:
            c = x + door
            d.rounded_rectangle((c, 184, c + 23, 230), 10, fill=PLANK, outline=INK)
            for k in range(c + 6, c + 22, 6):
                d.line((k, 187, k, 223), fill=WOOD)
            d.rectangle((c, 224, c + 23, 230), fill=GRASS)
            d.line((c, 223, c + 23, 223), fill=INK)
            d.ellipse((c + 17, 204, c + 19, 206), fill=GLOW)
        for (px, py) in panes:
            self.window(x + px, py)

    def window(self, x, y):
        """Sixteen square, on the grid, because it's one of the things that changes. The ledge isn't."""
        d = self.d
        d.rectangle((x - 2, y + 16, x + 17, y + 18), fill=PALE, outline=INK)
        self.panes.append((x, y))
        self.pane(d, x, y, False)

    @staticmethod
    def pane(d, x, y, lit):
        d.rectangle((x, y, x + 15, y + 15), fill=GLOW if lit else SLATE, outline=INK)
        d.line((x + 7, y, x + 7, y + 15), fill=INK)
        d.line((x + 8, y, x + 8, y + 15), fill=INK)
        d.line((x, y + 7, x + 15, y + 7), fill=INK)
        if lit:
            d.line((x + 1, y + 14, x + 6, y + 14), fill=FLAME)
            d.line((x + 9, y + 14, x + 14, y + 14), fill=FLAME)
        else:
            for a, b in ((2, 5), (10, 5), (2, 13), (10, 13)):
                d.line((x + a, y + b, x + a + 3, y + b - 3), fill=STONE)

    @staticmethod
    def lantern(d, x, y, lit):
        """The top of a lamp, sixteen square."""
        d.rectangle((x, y, x + 15, y + 15), fill=0)
        d.line((x + 7, y, x + 8, y), fill=INK)
        d.polygon([(x + 7, y + 1), (x + 8, y + 1), (x + 13, y + 5), (x + 2, y + 5)], fill=INK)
        d.polygon([(x + 3, y + 6), (x + 12, y + 6), (x + 10, y + 14), (x + 5, y + 14)], fill=GLOW if lit else SLATE, outline=INK)
        d.line((x + 4, y + 15, x + 11, y + 15), fill=INK)
        if lit:
            d.rectangle((x + 6, y + 9, x + 9, y + 13), fill=WHITE)
            d.line((x + 7, y + 8, x + 8, y + 8), fill=WHITE)
            for a, b in ((0, 8), (0, 12), (15, 8), (15, 12)):
                d.point((x + a, y + b), fill=GLOW)
            d.point((x + 1, y + 10), fill=GLOW)
            d.point((x + 14, y + 10), fill=GLOW)
        else:
            d.line((x + 6, y + 8, x + 6, y + 11), fill=PALE)

    def lamp(self, x, foot, tall):
        d, y = self.d, foot - tall
        d.rectangle((x + 6, y + 16, x + 9, foot - 1), fill=SLATE, outline=INK)
        d.rectangle((x + 4, foot - 6, x + 11, foot - 1), fill=STONE, outline=INK)
        d.line((x + 2, y + 18, x + 13, y + 18), fill=INK)
        self.lantern(d, x, y, False)
        self.lamps.append((x, y))

    def tree(self, x, y=224, big=1):
        d = self.d
        d.rectangle((x + 13, y - 28, x + 19, y - 1), fill=WOOD, outline=INK)
        for a, b, r in ((16, -56, 18), (4, -40, 13), (28, -42, 14), (16, -36, 15)):
            d.ellipse((x + a - r, y + b - r, x + a + r, y + b + r), fill=GRASS, outline=INK)
        for a, b, r in ((16, -56, 16), (4, -40, 11), (28, -42, 12), (16, -38, 14)):
            d.ellipse((x + a - r, y + b - r, x + a + r, y + b + r), fill=GRASS)
        for a, b in ((8, -64), (14, -68), (0, -46), (22, -50), (10, -44), (30, -50)):
            d.arc((x + a - 5, y + b - 4, x + a + 5, y + b + 4), 180, 320, fill=LEAF)

    def fence(self, x0, x1, y=224):
        d = self.d
        for x in range(x0, x1, 8):
            d.polygon([(x + 2, y - 1), (x + 2, y - 17), (x + 4, y - 20), (x + 6, y - 17), (x + 6, y - 1)], fill=CHALK, outline=INK)
        for y0 in (y - 13, y - 6):
            d.line((x0, y0, x1 - 1, y0), fill=INK)

    def stone(self, x, y=224):
        d = self.d
        d.rounded_rectangle((x + 1, y - 22, x + 15, y + 6), 7, fill=PALE, outline=INK)
        d.rectangle((x + 1, y, x + 15, y + 6), fill=GRASS)
        d.line((x + 1, y - 1, x + 15, y - 1), fill=INK)
        for i, a in enumerate((-15, -12, -9)):
            d.line((x + 4 + i % 2, y + a, x + 11 - i % 2, y + a), fill=SLATE)

    def shed(self, x, w, y):
        """A lean-to: two posts and a flat top."""
        d = self.d
        for k in (x + 4, x + w - 9):
            d.rectangle((k, y + 6, k + 4, 223), fill=WOOD, outline=INK)
        d.rectangle((x, y, x + w - 1, y + 6), fill=PLANK, outline=INK)
        for k in range(x + 8, x + w, 16):
            d.line((k, y + 1, k, y + 5), fill=WOOD)
        self.stand(x, x + w, y)

    def draw(self):
        self.ground()
        self.lamp(104, 224, 48)
        self.stone(32), self.stone(56)
        self.fence(152, 184)
        self.house(192, 96, 136, 96, 2, door=16, chimney=64, panes=((56, 152), (56, 192)))
        self.lamp(208, 96, 40)
        self.tree(312)
        self.shed(360, 64, 176)
        self.lamp(384, 176, 40)
        self.house(440, 112, 120, 72, 2, door=72, panes=((16, 144), (72, 144), (16, 192)))
        self.lamp(480, 72, 40)
        self.fence(560, 592)
        self.lamp(600, 224, 56)
        self.house(640, 80, 160, 120, 1, door=40, chimney=8, panes=((16, 184),))
        self.lamp(688, 120, 40)
        self.tree(736)
        self.stone(784), self.stone(808)
        self.shed(792, 48, 160)
        self.lamp(816, 160, 40)
        self.house(864, 104, 128, 80, 2, door=16, chimney=72, panes=((56, 144), (56, 192), (16, 144)))
        self.lamp(888, 80, 40)
        self.lamp(992, 224, 48)


def hills(w=512, h=256):
    """What's behind it all, and goes by at half the speed: the last of the light, the moon and a lot of trees. It repeats."""
    im, d = sheet(w, h, DUSK, 1)
    for i, y in enumerate((0, 56, 92, 122, 148)):
        d.rectangle((0, y, w, h), fill=i + 1)
    d.ellipse((330, 24, 385, 79), fill=6)
    for x, y, r in ((346, 40, 5), (364, 56, 7), (352, 63, 3)):
        d.ellipse((x - r, y - r, x + r, y + r), fill=7)
    for x, y, n in ((40, 44, 3), (150, 78, 4), (236, 30, 2), (430, 88, 3)):
        for k in range(n):
            d.ellipse((x + k * 14, y - (6 if 0 < k < n - 1 else 0), x + k * 14 + 26, y + 12), fill=11)
        d.rectangle((x + 4, y + 7, x + n * 14 + 8, y + 12), fill=12)
    def ridge(base, amp, waves):
        return [base - amp * sum(np.sin(2 * np.pi * f * x / w + p) * a for f, p, a in waves) for x in range(w)]
    for colour, base, amp, waves in ((8, 176, 26, ((1, 0.4, 0.7), (3, 1, 0.3))), (9, 204, 20, ((2, 2, 0.6), (5, 0, 0.25)))):
        for x, y in enumerate(ridge(base, amp, waves)):
            d.line((x, y, x, h), fill=colour)
    rng = np.random.default_rng(7)
    for x in range(0, w, 9):                                                               # firs along the near one
        y = ridge(204, 20, ((2, 2, 0.6), (5, 0, 0.25)))[x] + 12
        t = int(rng.integers(12, 26))
        for k in range(t):
            a = (k % 7) * (k + 6) // (t // 2 + 8) // 1 % 6 if k > 2 else 0
            d.line((x - a, y - t + k, x + a, y - t + k), fill=10)
    d.rectangle((0, 222, w, h), fill=10)
    return im


# ------------------------------------------------------------------ who's in it
def ghostie(pose):
    """One of the pack, thirty-two square. Shrinking loses faces, so his is drawn on again."""
    pack = Image.open(os.path.join(SPRITES, pose + ".png")).convert("RGBA")
    box = Image.open(os.path.join(SPRITES, "content_1.png")).convert("RGBA").getchannel("A").point(lambda v: 255 * (v > 127)).getbbox()
    im = pack.crop(box).resize((30, 30), Image.BOX)
    a = np.asarray(im).astype(int)
    out = np.zeros((32, 32), np.uint8)
    solid = np.zeros((32, 32), bool)
    solid[1:31, 1:31] = a[:, :, 3] > 110
    light = np.zeros((32, 32))
    light[1:31, 1:31] = a[:, :, :3].mean(axis=2)
    out[solid] = np.select([light[solid] > 232, light[solid] > 214, light[solid] > 190], [6, 5, 4], 3)
    edge = solid & ~(np.roll(solid, 1, 0) & np.roll(solid, -1, 0) & np.roll(solid, 1, 1) & np.roll(solid, -1, 1))
    inner = ~edge & solid
    out[inner & (out == 3)] = 4
    out[edge] = 1
    return out


def face(px, eyes, mouth):
    for x, y in eyes:
        px[y, x] = 1
    for x, y in mouth:
        px[y, x] = 1
    return px


def blank(px):
    """No face: the middle of him goes the colour of the rest."""
    px = px.copy()
    px[9:21, 8:24] = np.where(px[9:21, 8:24] == 0, 0, 5)
    return px


def open_eyes(dx=0):
    return [(x + dx, y) for x0 in (11, 19) for x in (x0, x0 + 1) for y in (12, 13, 14)]


def shut_eyes(dx=0):
    return [(x + dx, y) for x0 in (10, 19) for x, y in ((x0, 13), (x0 + 1, 14), (x0 + 2, 13))]


def people():
    """Five of Ghostie looking right (floating, twice; up; down; caught), a bat twice, and a spark twice."""
    base, other = blank(ghostie("happy_1")), blank(ghostie("happy_2"))
    smile, oh = [(14, 17), (15, 18), (16, 18), (17, 17)], [(15, 17), (16, 17), (15, 18), (16, 18), (15, 19), (16, 19)]
    out = [face(base.copy(), open_eyes(2), [(x + 2, y) for x, y in smile]), face(other.copy(), open_eyes(2), [(x + 2, y) for x, y in smile]),
           face(base.copy(), [(x, y - 1) for x, y in open_eyes(2)], [(x + 2, y - 1) for x, y in smile]),
           face(other.copy(), shut_eyes(2), [(x + 2, y) for x, y in smile]), face(base.copy(), open_eyes(0), oh)]
    return out, [bat(0), bat(1)], [spark(0), spark(1)]


BAT = ["""
................
................
.#............#.
.##..#....#..##.
.#o#.##..##.#o#.
.#oo########oo#.
.#ooo#o##o#ooo#.
.#o#oooooooo#o#.
..#.#oooooo#.#..
.....#oooo#.....
......#oo#......
.......##.......
................
................
................
................
""", """
................
................
................
.....#....#.....
.....##..##.....
....########....
..###o#oo#o###..
.#oo#oooooo#oo#.
#ooo#oooooo#ooo#
#o#o.#oooo#.o#o#
#.#...#oo#...#.#
.......##.......
................
................
................
................
"""]


def bat(n):
    return np.array([[{".": 0, "#": 1, "o": 9}[c] for c in row] for row in BAT[n].split()], np.uint8)


def spark(n):
    px = np.zeros((16, 16), np.uint8)
    r = 7 if n else 4
    for i in range(1, r + 1):
        for x, y in ((8 + i, 8), (8 - i, 8), (8, 8 + i), (8, 8 - i)):
            px[y, x] = 1 if i == r else 11
        if i < r // 2 + 1:
            for x, y in ((8 + i, 8 + i), (8 - i, 8 - i), (8 + i, 8 - i), (8 - i, 8 + i)):
                px[y, x] = 12
    px[8, 8] = 7
    return px


def preview(path):
    v = Village()
    town, far = np.asarray(v.im), np.asarray(hills())
    rgb = np.array(DUSK, np.uint8)[np.hstack([far, far])]
    rgb[town > 0] = np.array(TOWN, np.uint8)[town[town > 0]]
    gs, bs, ss = people()
    for i, px in enumerate(gs + bs + ss):
        x, y = 20 + 40 * i, 20
        m = px > 0
        rgb[y:y + px.shape[0], x:x + px.shape[1]][m] = np.array(GHOST, np.uint8)[px[m]]
    im = Image.fromarray(rgb)
    im.save(path)
    return v


if __name__ == "__main__":
    import sys
    v = preview(sys.argv[1])
    print(len(v.lamps), "lamps", len(v.panes), "panes", len(glob.glob(os.path.join(SPRITES, "*.png"))))
