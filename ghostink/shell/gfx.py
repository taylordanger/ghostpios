"""Drawing kit for the shell: 1-bit, 16-bit-game flavoured.

Everything draws into a PIL "1" image (0 = ink, 1 = paper). Sprites are
hand-placed character grids: X ink, o paper, : 50% dither, space = leave
whatever is underneath.
"""

import os
import random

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
# The mouse pointer: black with a white rim, so it shows on black and on white.
POINTER = [
    "X          ",
    "XX         ",
    "XoX        ",
    "XooX       ",
    "XoooX      ",
    "XooooX     ",
    "XoooooX    ",
    "XooooooX   ",
    "XoooooooX  ",
    "XooooXXXXX ",
    "XooXooX    ",
    "XoX XooX   ",
    "XX  XooX   ",
    "X    XooX  ",
    "     XooX  ",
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


def window(img, d, box, title, active=True):
    """An app frame. Returns the content box."""
    x0, y0, x1, y1 = box
    rpg_box(d, box, shadow=active)
    if active:
        static(img, (x0 + 5, y0 + 5, x1 - 4, y0 + 18), seed=x0 * 7 + y0 + len(title))
    d.line([x0 + 4, y0 + 19, x1 - 4, y0 + 19], fill=B)
    tag(d, ((x0 + x1) // 2, y0 + 6), f" {title} ", F12B, inverse=active)
    return (x0 + 8, y0 + 23, x1 - 8, y1 - 7)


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
