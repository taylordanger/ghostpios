"""Drawing kit for the shell: 1-bit, 16-bit-game flavoured.

Everything draws into a PIL "1" image (0 = ink, 1 = paper). Sprites are
hand-placed character grids: X ink, o paper, : 50% dither, space = leave
whatever is underneath.
"""

import os
import random

import numpy as np
from PIL import Image, ImageDraw, ImageFont

B, Wt = 0, 1
FONT_DIRS = ["/usr/share/fonts/opentype/terminus/", "/usr/share/fonts/truetype/terminus/"]


def font(size, bold=False):
    name = "terminus-bold.otb" if bold else "terminus-normal.otb"
    for d in FONT_DIRS:
        path = os.path.join(d, name)
        if os.path.exists(path):
            return ImageFont.truetype(path, size)
    # Fallback keeps things running without fonts-terminus-otb; it won't be as crisp.
    try:
        return ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSansMono%s.ttf" % ("-Bold" if bold else ""), size - 1)
    except OSError:
        return ImageFont.load_default()


F12, F12B, F14B, F16B = font(12), font(12, True), font(14, True), font(16, True)
F14 = font(14)                  # lists with room to breathe: 8x14
F16 = font(16)                  # Writer: 8x16, easier on the eyes for long typing
CELL_W, CELL_H = 6, 13          # terminal cell for F12 (6x12 glyphs + 1 px leading)

GHOST = [
    "     XXXXXX     ",
    "   XXooooooXX   ",
    "  XXooooooooXX  ",
    " XXooooooooooXX ",
    " XooooooooooooX ",
    " XooXXooooXXooX ",
    " XooXXooooXXooX ",
    " XooXXooooXXooX ",
    " Xo:oooooooo:oX ",
    " XooooXooXooooX ",
    " XoooooXXoooooX ",
    " Xoooooooooo:oXX",
    "XXoooooooooo:oX ",
    " Xoooooooooo:oX ",
    " XXoooooooo:oXX ",
    "  XXoooooo:oXX  ",
    "   XXXooo:oXX   ",
    "     XXXooXX    ",
    "       XXoXX    ",
    "         XXX    ",
]


def ghost_pose(mood):
    g = [list(r) for r in GHOST]
    if mood == "spooked":
        for r in (5, 6, 7):
            g[r][3] = "X"
            g[r][12] = "X"
        for r, c, v in ((9, 6, "o"), (9, 9, "o"), (9, 7, "X"), (9, 8, "X"), (10, 6, "X"), (10, 9, "X"),
                        (10, 7, "o"), (10, 8, "o"), (11, 7, "X"), (11, 8, "X")):
            g[r][c] = v
    elif mood == "sleepy":
        for r in (5, 7):
            for c in (4, 5, 10, 11):
                g[r][c] = "o"
    elif mood == "sad":
        for c in (4, 5, 10, 11):
            g[5][c] = "o"                      # eyelids down
        for r, c, v in ((9, 6, "o"), (9, 9, "o"), (9, 7, "X"), (9, 8, "X"),   # frown
                        (10, 6, "X"), (10, 9, "X"), (10, 7, "o"), (10, 8, "o")):
            g[r][c] = v
    elif mood == "hungry":
        for r in (9, 10, 11):                  # mouth wide open
            for c in (6, 7, 8, 9):
                g[r][c] = "X"
        g[12][8] = "X"                         # a drip
    elif mood == "eating":
        for c in (4, 5, 10, 11):
            g[6][c] = "o"
            g[7][c] = "o"                      # eyes shut, happily
        for r, c, v in ((9, 6, "o"), (9, 9, "o"), (10, 6, "X"), (10, 7, "X"), (10, 8, "X"), (10, 9, "X")):
            g[r][c] = v
    return ["".join(r) for r in g]


MINI_GHOST = [
    "   XXXXXX   ",
    "  XXooooXX  ",
    " XXooooooXX ",
    " XoXXooXXoX ",
    " XoXXooXXoX ",
    " XooooooooX ",
    " XooXooXooX ",
    " XoooXXoooX ",
    " XooooooooX ",
    " XooooooooX ",
    " XXoooooXXX ",
    "   XXXXXXX  ",
]

ICONS = {
    "terminal": [
        "                ",
        "XXXXXXXXXXXXXXXX",
        "X::::::::::::::X",
        "XXXXXXXXXXXXXXXX",
        "XooooooooooooooX",
        "XoXooooooooooooX",
        "XooXoooooooooooX",
        "XoXooXXXXooooooX",
        "XooooooooooooooX",
        "XooooooooooooooX",
        "XXXXXXXXXXXXXXXX",
        "      XXXX      ",
        "    XXXXXXXX    ",
        "                ",
    ],
    "notes": [
        "  XXXXXXXXX     ",
        "  XoooooooXX    ",
        "  XoooooooX:X   ",
        "  XoooooooXXXX  ",
        "  XoXXXXXooooX  ",
        "  XooooooooooX  ",
        "  XoXXXXXXXooX  ",
        "  XooooooooooX  ",
        "  XoXXXXXXoooX  ",
        "  XooooooooooX  ",
        "  XoXXXXXXXooX  ",
        "  XooooooooooX  ",
        "  XXXXXXXXXXXX  ",
    ],
    "files": [
        "                ",
        " XXXXXX         ",
        "XooooooXXXXXXXX ",
        "XooooooooooooooX",
        "XXXXXXXXXXXXXXXX",
        "X::::::::::::::X",
        "X::::::::::::::X",
        "X::::::::::::::X",
        "X::::::::::::::X",
        "X::::::::::::::X",
        "X::::::::::::::X",
        "XXXXXXXXXXXXXXXX",
        "                ",
    ],
    "reader": [
        "                ",
        "XXXXXXXXXXXXXXXX",
        "XooooooXXooooooX",
        "XoXXXXoXXoXXXXoX",
        "XooooooXXooooooX",
        "XoXXXXoXXoXXXXoX",
        "XooooooXXooooooX",
        "XoXXXooXXoXXXooX",
        "XooooooXXooooooX",
        "XXXXXXXXXXXXXXXX",
        " :::::XXXX::::: ",
        "                ",
    ],
    "stats": [
        "XXXXXXXXXXXXXXXX",
        "XooooooooooooooX",
        "XooooooooooXXooX",
        "XooooooooooXXooX",
        "XooooXXooooXXooX",
        "XooooXXooooXXooX",
        "XooooXXooXXXXooX",
        "XoXXoXXooXXXXooX",
        "XoXXoXXooXXXXooX",
        "XoXXoXXooXXXXooX",
        "XooooooooooooooX",
        "XXXXXXXXXXXXXXXX",
    ],
    "ghostie": ["  " + r + "  " for r in MINI_GHOST],
    "apps": [
        "                ",
        " XXXXXX  XXXXXX ",
        " XooooX  XooooX ",
        " XoXXoX  XoooXX ",
        " XoXXoX  XooXoX ",
        " XooooX  XoXooX ",
        " XXXXXX  XXXXXX ",
        "                ",
        " XXXXXX  XXXXXX ",
        " X::::X  XooooX ",
        " X::::X  XoXXoX ",
        " X::::X  XoXXoX ",
        " X::::X  XooooX ",
        " XXXXXX  XXXXXX ",
    ],
    "settings": [
        "      XXXX      ",
        "  XX  XooX  XX  ",
        " XooXXXooXXXooX ",
        " XooooooooooooX ",
        "  XoooXXXXoooX  ",
        "XXXooXX  XXooXXX",
        "XoooX      XoooX",
        "XoooX      XoooX",
        "XXXooXX  XXooXXX",
        "  XoooXXXXoooX  ",
        " XooooooooooooX ",
        " XooXXXooXXXooX ",
        "  XX  XooX  XX  ",
        "      XXXX      ",
    ],
}

CURSOR = ["X    ", "XX   ", "XoX  ", "XooX ", "XoX  ", "XX   ", "X    "]
# The mouse pointer. Solid: on the move each place it passes gets one short push of ink, and a thin outline would hardly show.
POINTER = [
    "X          ",
    "XX         ",
    "XXX        ",
    "XXXX       ",
    "XXXXX      ",
    "XXXXXX     ",
    "XXXXXXX    ",
    "XXXXXXXX   ",
    "XXXXXXXXX  ",
    "XXXXXXXXXX ",
    "XXXXXXX    ",
    "XXX XXXX   ",
    "XX  XXXX   ",
    "X    XXXX  ",
    "     XXXX  ",
    "      XX   ",
]
CLOSE_BOX = ["XXXXXXXXX", "XoooooooX", "XoXoooXoX", "XooXoXooX", "XoooXoooX", "XooXoXooX",
             "XoXoooXoX", "XoooooooX", "XXXXXXXXX"]
DOWN_ARROW = ["XXXXXXX", " XoooX ", "  XoX  ", "   X   "]


def sprite(img, rows, x, y, scale=2, invert=False):
    px = img.load()
    w, h = img.size
    ink, paper = (Wt, B) if invert else (B, Wt)
    for ry, row in enumerate(rows):
        for rx, ch in enumerate(row):
            if ch == " ":
                continue
            if ch == ":":
                v = ink if (rx + ry) % 2 == 0 else paper
            else:
                v = ink if ch == "X" else paper
            for dy in range(scale):
                for dx in range(scale):
                    xx, yy = x + rx * scale + dx, y + ry * scale + dy
                    if 0 <= xx < w and 0 <= yy < h:
                        px[xx, yy] = v


class Pointer:
    """The mouse pointer, put on top of a finished picture (rows of bools, True for white): black with a white rim, or
    the other way round where it's dark."""

    def __init__(self):
        arrow = np.array([[c == "X" for c in row] for row in POINTER])
        self.arrow = np.pad(arrow, 1)                         # the rim starts a dot outside the tip
        fat = np.zeros_like(self.arrow)
        for dy, dx in ((0, 1), (0, -1), (1, 0), (-1, 0), (1, 1), (1, -1), (-1, 1), (-1, -1)):
            fat |= np.roll(self.arrow, (dy, dx), (0, 1))
        self.rim = fat & ~self.arrow
        self.white = False

    def stamp(self, mono, x, y):
        """With the tip at x, y."""
        h, w = self.arrow.shape
        x, y = x - 1, y - 1
        x0, y0, x1, y1 = max(0, x), max(0, y), min(mono.shape[1], x + w), min(mono.shape[0], y + h)
        if x0 >= x1 or y0 >= y1:
            return
        under, part = mono[y0:y1, x0:x1], (slice(y0 - y, y1 - y), slice(x0 - x, x1 - x))
        self.white = bool(under.mean() < (0.6 if self.white else 0.4))       # it takes more than a dot or two to change its mind
        under[self.rim[part]] = not self.white
        under[self.arrow[part]] = self.white


def static(img, box, seed=7, ink=B, density=0.42):
    """TV static: active title bars and the exorcism screen."""
    x0, y0, x1, y1 = box
    rnd = random.Random(seed)
    px = img.load()
    for y in range(max(0, y0), min(img.size[1], y1)):
        for x in range(max(0, x0), min(img.size[0], x1)):
            if rnd.random() < density:
                px[x, y] = ink


def checker(img, box, ink=B):
    x0, y0, x1, y1 = box
    px = img.load()
    for y in range(max(0, y0), min(img.size[1], y1)):
        for x in range(max(0, x0), min(img.size[0], x1)):
            if (x + y) % 2 == 0:
                px[x, y] = ink


def starfield(size, seed=3):
    """The desktop: scattered pixels, a few sparkles and big four-point stars."""
    w, h = size
    img = Image.new("1", size, Wt)
    d = ImageDraw.Draw(img)
    rnd = random.Random(seed)
    area = w * h
    for _ in range(area // 260):
        d.point((rnd.randrange(w), rnd.randrange(h)), fill=B)
    for _ in range(area // 2600):
        x, y = rnd.randrange(2, w - 2), rnd.randrange(2, h - 2)
        d.point([(x, y), (x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)], fill=B)
    for _ in range(max(1, area // 9000)):
        x, y = rnd.randrange(4, w - 4), rnd.randrange(4, h - 4)
        d.point([(x + dx, y) for dx in range(-3, 4)] + [(x, y + dy) for dy in range(-3, 4)], fill=B)
    return img


def big_text(img, xy, text, scale=2, f=F16B, anchor="ma", invert=False):
    """Pixel-doubled bitmap text: the chunky headline look."""
    tmp = Image.new("1", (int(f.getlength(text)) + 2, 18), Wt)
    ImageDraw.Draw(tmp).text((0, 0), text, font=f, fill=B)
    big = tmp.resize((tmp.width * scale, tmp.height * scale), Image.NEAREST)
    x, y = xy
    if anchor == "ma":
        x -= big.width // 2
    elif anchor == "ra":
        x -= big.width
    mask = big.point(lambda v: 255 if v == 0 else 0, "L")
    img.paste(Wt if invert else B, (x, y), mask)
    return big.width, big.height


def fit_text(d, text, font, width):
    if d.textlength(text, font=font) <= width:
        return text
    text = text[:max(0, width)]
    while text and d.textlength(text + "...", font=font) > width:
        text = text[:-1]
    return text + "..." if text else ""


def tag(d, xy, text, f=F12, anchor="ma", inverse=False):
    x, y = xy
    l, t, r, b = d.textbbox((x, y), text, font=f, anchor=anchor)
    d.rectangle([l - 3, t - 2, r + 2, b + 1], fill=B if inverse else Wt, outline=B)
    d.text((x, y), text, font=f, fill=Wt if inverse else B, anchor=anchor)
    return l - 3, t - 2, r + 2, b + 1


def rpg_box(d, box, shadow=True):
    """Double-line frame with notched corners and a hard shadow."""
    x0, y0, x1, y1 = box
    if shadow:
        d.rectangle([x0 + 3, y0 + 3, x1 + 3, y1 + 3], fill=B)
    d.rectangle([x0, y0 + 2, x1, y1 - 2], fill=B)
    d.rectangle([x0 + 2, y0, x1 - 2, y1], fill=B)
    d.rectangle([x0 + 2, y0 + 2, x1 - 2, y1 - 2], fill=Wt)
    d.rectangle([x0 + 4, y0 + 4, x1 - 4, y1 - 4], outline=B, width=1)
    return x0 + 8, y0 + 8, x1 - 8, y1 - 8


def dialogue(img, d, box, name, lines):
    x0, y0, x1, y1 = box
    rpg_box(d, box)
    tag(d, (x0 + 10, y0 - 6), f" {name} ", F12B, anchor="la", inverse=True)
    y = y0 + 10
    for t in lines:
        d.text((x0 + 10, y), t, font=F12, fill=B)
        y += 13
    sprite(img, DOWN_ARROW, x1 - 16, y1 - 11, scale=1)


def segments(d, x, y, n, filled, w=4, h=8, gap=1, invert=False):
    ink, paper = (Wt, B) if invert else (B, Wt)
    for i in range(n):
        bx = x + i * (w + gap)
        if i < filled:
            d.rectangle([bx, y, bx + w - 1, y + h - 1], fill=ink)
        else:
            d.rectangle([bx, y, bx + w - 1, y + h - 1], fill=paper, outline=ink)
    return n * (w + gap)


def wrap(text, width_px, f=F12):
    """Greedy word wrap for a bitmap font."""
    cw = f.getlength("M") or 6
    cols = max(1, int(width_px // cw))
    out = []
    for para in text.split("\n"):
        line = ""
        for word in para.split(" "):
            while len(word) > cols:
                if line:
                    out.append(line)
                    line = ""
                out.append(word[:cols])
                word = word[cols:]
            cand = word if not line else line + " " + word
            if len(cand) <= cols:
                line = cand
            else:
                out.append(line)
                line = word
        out.append(line)
    return out
# Ghostie OS icons: cut from the Ghostie OS sprite sheet and reduced to 1-bit.
OS_ICONS = {
    "folder": [
        "XXXXXX          ",
        "XooooXX         ",
        "XoooooXXXXXXX   ",
        "XooooooooooooX  ",
        "XooooooooooooXX ",
        "XoooXXXXXXXXXXXX",
        "XooXoooooooooooX",
        "XooXoooooooooooX",
        "XooXoooooooooooX",
        "XoXooooooooooooX",
        "XoXoooooooooooXX",
        "XXoooooooooooXX ",
        "XXXXXXXXXXXXXXX ",
        " XXXXXXXXXXXXX  ",
    ],
    "doc": [
        "XXXXXXX     ",
        "XXooooXXX   ",
        "XXooooXXX   ",
        "XXooooXooXX ",
        "XXooooXoooXX",
        "XXooooXXXXXX",
        "XXoooooooooX",
        "XXoXXXXXXooX",
        "XXoooooooooX",
        "XXoXXXoXXooX",
        "XXoooooooooX",
        "XXoooXoooooX",
        "XXoXXXXooooX",
        "XXoooooooooX",
        "XXoXXXXXXXXX",
        " XXXXXXXXXXX",
    ],
    "file": [
        "XXXXXXX     ",
        "XoooooXX    ",
        "XoooooXXX   ",
        "XoooooXoXX  ",
        "XoooooXooXX ",
        "XoooooXXXXXX",
        "XoooooooooXX",
        "XooXXXXXXoXX",
        "XooXoooooooX",
        "XooooooooooX",
        "XooXXXXXXooX",
        "XooooooooooX",
        "XooXXXXXXooX",
        "XooooooooooX",
        "XoooooooooXX",
        "XXXXXXXXXXXX",
    ],
    "terminal": [
        " XXXXXXXXXXXXXX ",
        "XoooooooooooooXX",
        "XoooooooooooooXX",
        "XooXooooooooooXX",
        "XoooXoooooooooXX",
        "XooooXooooooooXX",
        "XoooooXoooooooXX",
        "XooooXXoooooooXX",
        "XoooXXooooooooXX",
        "XooXXoooXXXXooXX",
        "XoooooooooooooXX",
        "XoooooooooooooXX",
        "XXXXXXXXXXXXXXXX",
        " XXXXXXXXXXXXXX ",
    ],
    "gear": [
        "      XXXX       ",
        "   X XXooXX X    ",
        "  XXXXXooXXXXX   ",
        " XXoXXoooooXoXX  ",
        "  XooooooooooXX  ",
        "  XXoooXXXoooXX  ",
        "XXXoooXXoXXooXXX ",
        "XXoooXXoooXooooXX",
        "XooooXXoooXooooXX",
        "XXXoooXooXXooXXX ",
        "  XXoooXXXoooXX  ",
        "  XXoooooooooXX  ",
        "  XooooooooXooX  ",
        "  XXXXXooXXXXXX  ",
        "   X  XXoXX XX   ",
        "      XXXX       ",
    ],
    "ghost": [
        "    XXXXXX    ",
        "   XooooooX   ",
        "  XooooooooX  ",
        " XooooooooooX ",
        " XooooooooooX ",
        " XooooooooooXX",
        " XoooooooooooX",
        "XoooXooooXoooX",
        "XoooooXXoooooX",
        "XoooooXXXooooX",
        "XooooXXXXooooX",
        "XooooXoooooooX",
        "XooooooooooooX",
        "XooooooooooooX",
        "XooooXoooooooX",
        "XXXXXXXXXXXXXX",
        " XXXXXXXXXXXX ",
    ],
    "ghost2": [
        "     XXXXXX     ",
        "    XooooooXX   ",
        "  XXooooooooXX  ",
        "  XooooooooooX  ",
        " XXoooooooooooX ",
        " XooooooooooooX ",
        " XoooXoooooXooX ",
        " XoooXoooooXooX ",
        " XooooooXoooooX ",
        " XooooooooooooX ",
        " XXoooooooooooX ",
        " XXoooooooooooX ",
        " XXoooooooooooX ",
        " XooooooooooooXX",
        "XooooooooooooooX",
        "XoXoXXoooooXooXX",
        " XXXXXXooXXXXXXX",
        "  XX  XXXXX  XX ",
    ],
    "signal": [
        "             XX",
        "             XX",
        "             XX",
        "          XX XX",
        "          XX XX",
        "       XX XX XX",
        "       XX XX XX",
        "    X  XX XX XX",
        "   XX  XX XX XX",
        "   XX  XX XX XX",
        "XX XX  XX XX XX",
        "XX XX  XX XX XX",
        "XX XX  XX XX XX",
    ],
    "wifi": [
        "    XXXXXXXXX    ",
        "  XXXXXXXXXXXX   ",
        " XXXXX     XXXXX ",
        "XXXX  XXXXX  XXXX",
        " X  XXXXXXX X XXX",
        "   XXXXXXXXXXX   ",
        "   XX       XX   ",
        "   X  XXXXX      ",
        "     XXXXXXX     ",
        "     X           ",
        "       XXX       ",
        "       XXX       ",
        "       XX        ",
    ],
    "heart": [
        "  XXXXX  XXXXX  ",
        " XX:::X XX:::XX ",
        " X:::::XX::o::XX",
        "XX:o:::::::::::X",
        "XX:::::::::::::X",
        "XX::::::::::::XX",
        "XX::::::::::::XX",
        " XX::::::::::XXX",
        "  XX::::::::XXX ",
        "   XX::::::XXX  ",
        "    XX::::XXX   ",
        "     XX::XXX    ",
        "      X:XXX     ",
        "       XXX      ",
        "       XX       ",
    ],
    "burger": [
        "    XXXXXXXX    ",
        "   XooooooooXX  ",
        "  XooooooooooXX ",
        " XoooooXXoooooX ",
        " XooooooooooXoXX",
        "XXooooooooooooXX",
        " XXoXXXXXXXXXXX ",
        "XXXXXXXXXXXXXXX ",
        "XXXoXXoooXXXXXXX",
        "XXXXXXXooXXXXXXX",
        " XXXXXXXXXXXXXX ",
        "XXXXooooooooooXX",
        "XXooooooooooooX ",
        " XXXXXXXXXXXXXX ",
        "  XXXXXXXXXXXX  ",
    ],
    "moon": [
        "     XXX       ",
        "   XXXX        ",
        "  XooXX        ",
        " XooXX         ",
        " XoooX         ",
        "XoooXX         ",
        "XooooX         ",
        "XooooX         ",
        "XoooooX        ",
        "XoooooXX      X",
        "XoooooooX   XXX",
        "XXoooooooXXXooX",
        " XXooooooooooX ",
        "  XXooooooooX  ",
        "   XXXooooXX   ",
        "     XXXXXX    ",
    ],
    "broom": [
        "              XX ",
        "             XXXX",
        "            XXXX ",
        "           XXXX  ",
        "       XXXXXXX   ",
        "     XXXoXXXX    ",
        " XXXXoooXXXXX    ",
        "XXXooooooXXXXX   ",
        "XXXXooooooXXXX   ",
        "XXXXoooooooXX    ",
        "XXXXXooooooXX    ",
        " XXXXXoooooXX    ",
        "  XXXXXXoooX     ",
        "   XXXXXXoXX     ",
        "    XXXXXXX      ",
        "     XXXXX       ",
    ],
    "candle": [
        "    X    ",
        "    XX   ",
        "   XoX   ",
        "   XooX  ",
        "  XoooX  ",
        "   XoXX  ",
        "  XXXXX  ",
        " XoooooX ",
        "XXooooooX",
        "XoooooooX",
        "XoooXoooX",
        "XoooXXooX",
        "XoooooooX",
        "XooooXooX",
        "XooooXooX",
        "XoooooooX",
        "XXooooooX",
        " XXXXXXXX",
    ],
    "bolt": [
        "    XXXXX ",
        "   XooooX ",
        "   XoooX  ",
        "  XooooX  ",
        "  XoooX   ",
        " XooooX   ",
        " XooooXXXX",
        "XXoooooooX",
        "XXXoooooX ",
        "XXXXXooX  ",
        "    XoXX  ",
        "   XXoX   ",
        "   XXX    ",
        "   XXX    ",
        "  XXX     ",
        "  XX      ",
    ],
    "warning": [
        "       XXX       ",
        "      XoooX      ",
        "      XoooXX     ",
        "     XoooooX     ",
        "     XoXXXoXX    ",
        "    XooXXXooX    ",
        "   XXooXXXooXX   ",
        "   XoooXXXoooX   ",
        "  XooooXXXooooX  ",
        "  XooooXXXooooX  ",
        " XoooooooooooooX ",
        "XXoooooXXXoooooX ",
        "XooooooXXXooooooX",
        "XoooooooXoooooooX",
        "XXXXXXXXXXXXXXoXX",
        " XXXXXXXXXXXXXXX ",
    ],
    "skull": [
        "    XXXXXXX     ",
        "   XoooooooXX   ",
        "  XoooooooooXX  ",
        " XoooooooooooXX ",
        "XoooooooooooooXX",
        "XoooooooooooooXX",
        "XoooooooooooooXX",
        "XooXXXooooXXooXX",
        "XooXXXoooXXXXoXX",
        "XooXXXooooXXoooX",
        "XXoooooXooooooX ",
        " XoooooXooooooX ",
        " XXoooooooooXX  ",
        "  XXoooooooXX   ",
        "   XoooooooXX   ",
        "   XoXXoXXoX    ",
        "   XXXXoXXXX    ",
        "    XXXXXXXX    ",
    ],
    "x": [
        "      XXXXX     ",
        "   XXXooooXXX   ",
        "  XXooooooooXX  ",
        " XXooooooooooXX ",
        " XoooXooooXooXX ",
        "XXXoXXXooXXXooXX",
        "XXoooXXXXXXoooXX",
        "XXooooXXXXooooXX",
        "XXooooXXXXooooXX",
        "XXoooXXXXXXoooXX",
        "XXXoXXXooXXoooXX",
        " XXooXoooooooXX ",
        " XXXoooooooooXX ",
        "  XXXXooooXXXX  ",
        "   XXXXXXXXXX   ",
        "     XXXXXX     ",
    ],
    "trash": [
        "     XXXX     ",
        "   XXooooX    ",
        "XXXXXXXXXXXXXX",
        "XXXXXXXXXXXXXX",
        " XXooooooooXX ",
        " XooooooooooX ",
        " XooXoXXoXooX ",
        " XooXoXXoXooX ",
        " XooXoXXoXooX ",
        " XooXoXXoXooX ",
        " XooXoXXoXooX ",
        " XooXoXXoXooX ",
        " XooXoXXoXooX ",
        " XooXoXXoXooX ",
        " XoooooooooXX ",
        " XXooooooooXX ",
        "  XXXXXXXXXX  ",
    ],
    "search": [
        "   XXXXXX      ",
        " XXooooooX     ",
        "XXooXXooooX    ",
        "XooXXooooooX   ",
        "XoXXoooooooX   ",
        "XoXooooooooX   ",
        "XoXooooooooX   ",
        "XooooooooooX   ",
        "XXooooooooXX   ",
        " XXooooooXX    ",
        "  XXooooXXXX   ",
        "   XXXXXX XXX  ",
        "           XXX ",
        "            XXX",
        "             XX",
    ],
    "database": [
        "  XXXXXXXXX   ",
        " XXoooooooXXX ",
        "XoooooooooooXX",
        "XoooooooooooXX",
        "XXooooooooooXX",
        "XXXXooooooXXXX",
        "XooXXXXXXXXooX",
        "XoooooooooooXX",
        "XoooooooooooXX",
        "XXoooooooooXXX",
        "XoXXXXXXXXXooX",
        "XooooXXXXooooX",
        "XoooooooooooXX",
        "XXooooooooooX ",
        " XXXooooooXXX ",
        "  XXXXXXXXX   ",
    ],
    "code": [
        "          XX      ",
        "     X   XX X     ",
        "    XX   XX XX    ",
        "   XX    X    X   ",
        "  X      X     X  ",
        " X      XX      X ",
        "XX      X       XX",
        " XX     X      XX ",
        "  XX    X     XX  ",
        "   XX  XX    XX   ",
        "    XX X    XX    ",
        "       X    X     ",
        "      XX          ",
    ],
    "key": [
        "         XXXXX   ",
        "        XXoooXX  ",
        "       XXoooooXX ",
        "      XXooXXoooXX",
        "      XooooooXooX",
        "      XoooooXXooX",
        "      XoooooooooX",
        "      XXoooooooXX",
        "     XXoooooooXX ",
        "     XooXXoooXX  ",
        "   XXooXX XXXX   ",
        "  XXooXX         ",
        "  XooXX          ",
        "XXooooXX         ",
        "XooooooX         ",
        "XXXXoXXX         ",
        "   XXXX          ",
        "    X            ",
    ],
    "lock": [
        "     XXXXX      ",
        "   XXXooooXX    ",
        "  XXooXXXoooX   ",
        " XXooXXXXXXXoX  ",
        " XooXXoooXXXXXX ",
        "XXooXoXXXooXoXXX",
        "XoXXooXoXooXXoXX",
        "XoXXooXXXoooXoXX",
        "XoXXooXoXXooXoXX",
        "XXXXooXooXooXoXX",
        "XXXXXoXooXoXooXX",
        "XXXXXXXXXXXXoXX ",
        " XXXXooooXooXXX ",
        "  XXXXoooXXXXX  ",
        "   XXXXXXXXX    ",
        "    XXXXXX      ",
    ],
    "download": [
        "      XX      ",
        "      XXX     ",
        "      XXX     ",
        "      XXX     ",
        "      XXX     ",
        "      XXX     ",
        "     XXXX     ",
        "   XXXXXXXXX  ",
        "   XXXXXXXX   ",
        "    XXXXXX    ",
        "     XXXX     ",
        "      XX      ",
        "X            X",
        "XXXXXXX     XX",
        "XXXXXXXXXXXXXX",
    ],
    "mail": [
        " XXXXXXXXXXXXXX ",
        "XXooooooooooooXX",
        "XXXooooooooooXoX",
        "XoXXooooooooXXoX",
        "XooXXooooooXXooX",
        "XoooXoooooXXoooX",
        "XooooXoooXXooooX",
        "XoooXXXoXXXXoooX",
        "XooXoooXXooXXooX",
        "XoXXooooooooXXoX",
        "XXoooooooooooXXX",
        "XXXXXXXXXXXXXXXX",
        " XXXXXXXXXXXXXX ",
    ],
    "cookie": [
        "     XXXXXX        ",
        "    XX::::XX       ",
        "  XX:oooooo:XX     ",
        " XXooooooo:ooXX    ",
        "XXoooooooo:oo:X    ",
        "XXooooooooooooXX   ",
        "X:ooXXooo::ooo:XX  ",
        "X:ooo:ooXXoooooXX  ",
        "X:ooooooooo:ooo:XX ",
        "XXoooooooo::ooooXX ",
        "XX:oooooooXooooooXX",
        " XXXooooooXooo::oXX",
        "  X:::oooooooo:oo:X",
        "   X::::oooooooooXX",
        "    XX:::::oooo::XX",
        "     XXXX:::::::XX ",
        "       XXXXXXXXXX  ",
        "          XXXXXX   ",
    ],
}

# Small pieces for the bars, drawn at 1x in the Ghostie OS style.
HEART_S = [" XX XX ", "XXXXXXX", "XXXXXXX", " XXXXX ", "  XXX  ", "   X   "]
HEART_S_EMPTY = [" XX XX ", "X  X  X", "X     X", " X   X ", "  X X  ", "   X   "]
WIFI_S = ["  XXXXX  ", " X     X ", "X  XXX  X", "  X   X  ", "         ", "    X    "]
MENU_S = ["XXXXXXXXX", "         ", "         ", "XXXXXXXXX", "         ", "         ", "XXXXXXXXX"]
MIN_GLYPH = ["XXXXX"]
X_GLYPH = ["X   X", " X X ", "  X  ", " X X ", "X   X"]
LOCK_S = [" XXX ", "X   X", "X   X", "XXXXX", "XX XX", "XXXXX"]


def hazard(img, box, ink=B, period=6, corner=None):
    """Caution tape: diagonal stripes. corner="br"/"tl"/... keeps one triangle."""
    x0, y0, x1, y1 = box
    px = img.load()
    w = x1 - x0
    for y in range(max(0, y0), min(img.size[1], y1)):
        for x in range(max(0, x0), min(img.size[0], x1)):
            dx, dy = x - x0, y - y0
            if corner == "br" and dx + dy < w - 1:
                continue
            if corner == "tl" and dx + dy > w - 1:
                continue
            if corner == "tr" and dx < dy:
                continue
            if corner == "bl" and dx > dy:
                continue
            if (x + y) % period < period // 2:
                px[x, y] = ink


def slashes(d, x, y, h, n=3, w=4, gap=3, slant=None, ink=B):
    """The footer's diagonal slashes: n parallelograms leaning right."""
    slant = h if slant is None else slant
    for i in range(n):
        bx = x + i * (w + gap)
        d.polygon([(bx + slant, y), (bx + slant + w, y), (bx + w, y + h - 1), (bx, y + h - 1)], fill=ink)
    return n * (w + gap) + slant


def bevel(d, box, pressed=False):
    """A chunky button: white face, black edge, hard shadow bottom-right."""
    x0, y0, x1, y1 = box
    d.rectangle([x0, y0, x1, y1], fill=Wt, outline=B)
    if not pressed:
        d.line([x0 + 1, y1 - 1, x1 - 1, y1 - 1], fill=B)
        d.line([x1 - 1, y0 + 1, x1 - 1, y1 - 1], fill=B)


def window_buttons(box):
    """Where a window's [_] and [x] sit: {'min': box, 'close': box}."""
    x0, y0, x1, y1 = box
    close = (x1 - 18, y0 + 5, x1 - 6, y0 + 17)
    mini = (close[0] - 14, y0 + 5, close[0] - 2, y0 + 17)
    return {"min": mini, "close": close}


def window(img, d, box, title, active=True):
    """An app frame in the Ghostie OS style: double border, black title bar with
    [_] and [x], caution tape on the active one. Returns the content box."""
    x0, y0, x1, y1 = box
    rpg_box(d, box, shadow=active)
    btn = window_buttons(box)
    bar = (x0 + 5, y0 + 5, x1 - 5, y0 + 18)
    title = fit_text(d, title, F12B if active else F12, btn["min"][0] - x0 - 15)
    if active:
        d.rectangle(bar, fill=B)
        tw = int(d.textlength(title, font=F12B))
        d.text((x0 + 10, y0 + 5), title, font=F12B, fill=Wt)
        tape = (max(x0 + 18 + tw, btn["min"][0] - 40), y0 + 8, btn["min"][0] - 6, y0 + 16)
        if tape[2] - tape[0] >= 12:
            d.rectangle(tape, fill=Wt)
            hazard(img, (tape[0] + 1, tape[1] + 1, tape[2], tape[3]))
    else:
        checker(img, (bar[0], bar[1], bar[2] + 1, bar[3] + 1))
        l, t, r, b = d.textbbox((x0 + 10, y0 + 5), title, font=F12)
        d.rectangle([l - 3, y0 + 5, r + 3, y0 + 18], fill=Wt)
        d.text((x0 + 10, y0 + 5), title, font=F12, fill=B)
    d.line([x0 + 4, y0 + 19, x1 - 4, y0 + 19], fill=B)
    for name, glyph in (("min", MIN_GLYPH), ("close", X_GLYPH)):
        bx0, by0, bx1, by1 = btn[name]
        bevel(d, (bx0, by0, bx1, by1))
        gy = by1 - 5 if name == "min" else by0 + 3
        sprite(img, glyph, bx0 + 3, gy, scale=1)
    return (x0 + 8, y0 + 23, x1 - 8, y1 - 7)


ALERT_ICON = {"warning": "warning", "failure": "skull", "info": None, "error": "x"}


def alert(img, d, box, kind, title, lines, button="OK"):
    """A Ghostie OS alert panel: icon, title, message and a button."""
    x0, y0, x1, y1 = box
    d.rectangle([x0 + 3, y0 + 3, x1 + 3, y1 + 3], fill=B)          # hard shadow
    d.rectangle([x0, y0, x1, y1], fill=B)
    d.rectangle([x0 + 2, y0 + 2, x1 - 2, y1 - 2], outline=Wt)
    if kind == "failure":
        hazard(img, (x0 + 4, y0 + 4, x1 - 3, y0 + 8), ink=Wt)
        hazard(img, (x0 + 4, y1 - 7, x1 - 3, y1 - 3), ink=Wt)
    name = ALERT_ICON.get(kind)
    ix, iy = x0 + 9, y0 + 11
    if name:
        sprite(img, OS_ICONS[name], ix, iy, scale=1, invert=True)
    else:                                                         # info: an i in a ring
        d.ellipse([ix, iy, ix + 15, iy + 15], outline=Wt)
        d.rectangle([ix + 7, iy + 3, ix + 8, iy + 4], fill=Wt)
        d.rectangle([ix + 7, iy + 6, ix + 8, iy + 12], fill=Wt)
    tx = ix + 24
    d.text((tx, y0 + 9), title.upper(), font=F12B, fill=Wt)
    y = y0 + 24
    for t in lines:
        d.text((tx, y), t, font=F12, fill=Wt)
        y += 13
    if button:
        bw = int(d.textlength(button, font=F12B)) + 20
        bx1, by1 = x1 - 9, y1 - 8
        bevel(d, (bx1 - bw, by1 - 14, bx1, by1))
        d.text((bx1 - bw // 2 - 1, by1 - 13), button, font=F12B, fill=B, anchor="ma")


def bold_text(d, xy, text, fill=B, font=None):
    """Bold for the 12px Terminus, which has no real bold at that size: the
    text twice, a pixel apart. Stays on the 6px grid."""
    font = font or F12
    x, y = xy
    d.text((x, y), text, font=font, fill=fill)
    d.text((x + 1, y), text, font=font, fill=fill)
