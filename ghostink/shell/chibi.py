"""Little people for The Sixth Light's rooms: the kids, and everyone they meet.

The kids are placed by hand, 16 pixels wide, drawn two or three times up. Who
they meet is cut out of the card art: the paper round the drawing is made
clear, so each creature stands on the floor by itself.
X ink, o paper, : dither, space clear.
"""

from collections import deque

from PIL import Image, ImageFilter

from . import gfx
from .deadair import card_art

BODY = {
    "down": ["   XXXXXXXXXX   ", "  X:::XooX:::X  ", " X::X::XX::X::X ", " X::X::::::X::X ", " XooXXXXXXXXooX ",
             "  XXX::XX::XXX  ", "    X::XX::X    ", "    XXXXXXXX    "],
    "up": ["   XXXXXXXXXX   ", "  X::::::::::X  ", " X::XooooooX::X ", " X::XooXXooX::X ", " XooXooooooXooX ",
           "  XXXXXXXXXXXX  ", "    X::XX::X    ", "    XXXXXXXX    "],
    "side": ["    XXXXXXXX    ", "   X::::::::X   ", "   X::XXX:::X   ", "   X::X:X:::X   ", "   XXXXooX::X   ",
             "    XXXXXXXX    ", "    X:::X::X    ", "    XXXXXXXX    "],
}
STEP = {"down": ["  XXX::XXXXXXX  ", "    X::X  XX    ", "    XXXX        "],
        "up": ["  XXXXXXXXXXXX  ", "    X::X  XX    ", "    XXXX        "],
        "side": ["    XXXXXXXX    ", "   X::X  X::X   ", "  XXXX    XXXX  "]}
HEADS = {
    "short": {
        "down": ["     XXXXXXX    ", "   XXXXXXXXXXX  ", "  XXXXXXXXXXXXX ", "  XXXXXXXXXXXX  ", " XXXoXXXooXXoXX ",
                 "  XooooooooooX  ", "  XooXooooXooX  ", "  XooXooooXooX  ", "   XooooooooX   ", "    XXXooXXX    "],
        "up": ["    XXXXXXX     ", "  XXXXXXXXXXX   ", " XXXXXXXXXXXXX  ", "  XXXXXXXXXXXX  ", " XXXXXXXXXXXXXX ",
               "  XXXXXXXXXXXX  ", "  XXXXXXXXXXXX  ", "  XXXXXXXXXXXX  ", "   XXXXXXXXXX   ", "    XXXooXXX    "],
        "side": ["     XXXXXXX    ", "   XXXXXXXXXXX  ", "  XXXXXXXXXXXXX ", "  XXXXXXXXXXXX  ", "  XXXXXXXooXoX  ",
                 "  XXXXXooooooX  ", "  XXXoXoooXooX  ", "   XXooooXooX   ", "    XoooooooX   ", "     XXXXXXX    "]},
    "long": {
        "down": ["     XXXXXX     ", "   XXXXXXXXXX   ", "  XXXXXXXXXXXX  ", " XXXXXXXXXXXXXX ", " XXXXoooXXoooXX ",
                 " XXooooooooooXX ", " XXooXooooXooXX ", " XXooXooooXooXX ", " XXXooooooooXXX ", " XXXXXXooXXXXXX "],
        "up": ["     XXXXXX     ", "   XXXXXXXXXX   ", "  XXXXXXXXXXXX  ", " XXXXXXXXXXXXXX ", " XXXXXXXXXXXXXX ",
               " XXXXXXXXXXXXXX ", " XXXXXXXXXXXXXX ", " XXXXXXXXXXXXXX ", " XXXXXXXXXXXXXX ", " XXXXXXXXXXXXXX "],
        "side": ["     XXXXXX     ", "   XXXXXXXXXX   ", "  XXXXXXXXXXXX  ", " XXXXXXXXXXXXX  ", " XXXXXXXXooXoX  ",
                 " XXXXXXooooooX  ", " XXXXXoooXoooX  ", " XXXXXoooXooX   ", " XXXXXooooooX   ", " XXXXXXXXXXX    "]},
    "cap": {
        "down": ["     XXXXXX     ", "   XXooooooXX   ", "  XoooXXXXoooX  ", "  XooXXXXXXooX  ", " XXXXXXXXXXXXXX ",
                 "XXooooooooooooXX", "  XooXooooXooX  ", "  XooXooooXooX  ", "   XooooooooX   ", "    XXXooXXX    "]},
    "bun": {
        "down": ["  XXXX    XXXX  ", " XXXXXXXXXXXXXX ", " XXXXXXXXXXXXXX ", "  XXXXXXXXXXXX  ", "  XXXXooooXXXX  ",
                 "  XooooooooooX  ", "  XooXooooXooX  ", "  XooXooooXooX  ", "   XooooooooX   ", "    XXXooXXX    "]},
    "curly": {
        "down": ["   XXX XXX XXX  ", "  XXXXXXXXXXXXX ", " XXXXXXXXXXXXXX ", "XXXXXXXXXXXXXXXX", " XXXXoXXXXoXXXX ",
                 "XXXooooooooooXXX", " XXooXooooXooXX ", " XXooXooooXooXX ", "  XXooooooooXX  ", "    XXXooXXX    "]},
    "phones": {
        "down": ["     XXXXXX     ", "   XXXXXXXXXX   ", "  XXooooooooXX  ", "  XXXXXXXXXXXX  ", " XXXXooXXooXXXX ",
                 "XXXooooooooooXXX", "X:XooXooooXooX:X", "X:XooXooooXooX:X", "XXXXooooooooXXXX", "    XXXooXXX    "]},
}
FRIEND_HAIR = {"nell": "curly", "milo": "short", "inez": "phones", "dev": "cap", "luz": "bun"}


def kid(hair, facing="down", step=False):
    """Rows for a kid. Left is the right-hand side view, mirrored."""
    way = "side" if facing in ("left", "right") else facing
    head = HEADS[hair].get(way) or HEADS["short"][way]
    body = BODY[way]
    if step:
        body = body[:5] + STEP[way]
    rows = head + body
    return [r[::-1] for r in rows] if facing == "left" else rows


def draw_kid(img, cx, foot, hair, facing="down", step=False, scale=2):
    """A kid standing with their feet at (cx, foot), in a thin halo of paper."""
    rows = kid(hair, facing, step)
    w, h = 16 * scale, len(rows) * scale
    x, y = cx - w // 2, foot - h
    halo = Image.new("L", (w + 4, h + 4), 0)
    for r, row in enumerate(rows):
        for c, ch in enumerate(row):
            if ch != " ":
                halo.paste(255, (2 + c * scale, 2 + r * scale, 2 + (c + 1) * scale, 2 + (r + 1) * scale))
    img.paste(1, (x - 2, y - 2), halo.filter(ImageFilter.MaxFilter(3)).convert("1"))
    gfx.sprite(img, rows, x, y, scale=scale)
    return x, y, x + w, y + h


_cut = {}


def cutout(cid, size=40):
    """(picture, mask) of a card's creature, `size` pixels square, with the paper around it clear."""
    key = (cid, size)
    if key not in _cut:
        art = card_art(cid, 96)
        g = art.convert("L").resize((size, size), Image.BOX).point(lambda v: 255 if v >= 150 else 0)
        n = size + 2
        solid = Image.new("L", (n, n), 0)
        solid.paste(g.point(lambda v: 0 if v else 255), (1, 1))
        fat = solid.filter(ImageFilter.MaxFilter(3))
        px = fat.load()
        seen = {(0, 0)}
        todo = deque(seen)
        while todo:                                    # everything you can reach from outside is background
            x, y = todo.popleft()
            for p in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if 0 <= p[0] < n and 0 <= p[1] < n and p not in seen and not px[p]:
                    seen.add(p)
                    todo.append(p)
        mask = Image.new("1", (n, n), 1)
        mp = mask.load()
        for p in seen:
            mp[p] = 0
        pic = Image.new("1", (n, n), 1)
        pic.paste(g.convert("1"), (1, 1))
        _cut[key] = (pic, mask)
    return _cut[key]


def draw_creature(img, cx, foot, cid, size=40, faded=False):
    """A card's creature standing at (cx, foot). Beaten ones are drawn in every other dot."""
    pic, mask = cutout(cid, size)
    x, y = cx - pic.width // 2, foot - pic.height
    if faded:
        pic = pic.copy()
        px = pic.load()
        for yy in range(pic.height):
            for xx in range(pic.width):
                if (xx + yy) % 2:
                    px[xx, yy] = 1
    img.paste(pic, (x, y), mask)
    return x, y, x + pic.width, y + pic.height
