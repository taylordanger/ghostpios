"""The look every screen shares, taken from the launcher: a black machine with
white paper in it.

  dark apps    menus, lists, gauges, the terminal: white on black, edge to edge
  paper apps   books, notes, maps, web pages: a white page with two cut corners

Dark apps draw themselves black on white like any other, and `show` turns the
result over. One that would rather paint its own black (dark = "native") gets a
black screen to do it on.

Where a list leaves room, somebody keeps it company: `HOSTS` says who.
"""

from pathlib import Path

from PIL import Image, ImageChops, ImageDraw

from . import afterhours, gfx, kana
from .gfx import B, F12, F12B, Wt

ART = Path(__file__).resolve().parent.parent / "art" / "dead_air" / "sixth_light" / "art"

# Nine-bit rows for the symbol etched on each chip.
GLYPHS = {
    "terminal": (0, 256, 128, 64, 32, 64, 128, 271, 0),
    "notes":    (508, 262, 263, 257, 381, 257, 369, 257, 511),
    "files":    (480, 288, 287, 257, 511, 257, 257, 257, 511),
    "reader":   (0, 455, 313, 273, 273, 273, 273, 313, 455),
    "apps":     (495, 297, 297, 495, 0, 495, 297, 297, 495),
    "settings": (16, 186, 238, 198, 387, 198, 238, 186, 16),
    "web":      (124, 146, 273, 511, 273, 511, 273, 146, 124),
    "ghostie":  (124, 130, 257, 325, 325, 257, 257, 341, 170),
    "deadair":  (124, 254, 511, 313, 313, 495, 254, 84, 84),
    "navigator": (16, 124, 146, 130, 403, 130, 146, 124, 16),
    "airwaves": (124, 130, 257, 124, 130, 0, 56, 0, 16),
    "sensors":  (16, 24, 40, 40, 108, 325, 130, 0, 511),
    "tides":    (0, 136, 340, 34, 0, 136, 340, 34, 0),
}


def _etch(*rows):
    return tuple(int("".join("1" if c == "X" else "0" for c in r.ljust(9)), 2) for r in rows)


GLYPHS.update({
    "feeds": _etch("XXXX     ", "    XX   ", "XXX   X  ", "   X  X  ", "X   X  X ", " X   X X ", "  X  X X ", "X X  X  X",
                   "  X  X  X"),
    "inbox": _etch("    X    ", "    X    ", "  X X X  ", "   XXX   ", "XX  X  XX", "X       X", "XXX   XXX", "X  XXX  X",
                   "XXXXXXXXX"),
    "writer": _etch("      XX ", "     X  X", "    X  X ", "   X  X  ", "  X  X   ", " X  X    ", " XXX     ", "XX       ",
                    "  XXXXXXX"),
    "bench": _etch("  X   X  ", "  X   X  ", " XXXXXXX ", " X     X ", " X     X ", "  X   X  ", "   XXX   ", "    X    ",
                   "    XXXX "),
    "gallery": _etch("XXXXXXXXX", "X       X", "X XX    X", "X XX  X X", "X    XX X", "X X XXXXX", "XXXXXXXXX", "XXXXXXXXX",
                     "XXXXXXXXX"),
    "timer": _etch("XXXXXXXXX", " X     X ", " XXXXXXX ", "  XXXXX  ", "   XXX   ", "  X X X  ", " X  X  X ", " X XXX X ",
                   "XXXXXXXXX"),
    "shelf": _etch("XX XX   X", "XX XX  XX", "XX XX XX ", "XX XX XX ", "XX XXXX  ", "XX XXXX  ", "XX XXX   ", "XXXXXXXXX",
                   "X       X"),
    "clock": _etch("  XXXXX  ", " X     X ", "X   X   X", "X   X   X", "X   XXX X", "X       X", "X       X", " X     X ",
                   "  XXXXX  "),
    "stats": _etch("X        ", "X      XX", "X      XX", "X   XX XX", "X   XX XX", "XXX XX XX", "XXX XX XX", "XXX XX XX",
                   "XXXXXXXXX"),
    "sixthlight": _etch("X   X   X", "  XXXXX  ", "X X X X X", "  XXXXX  ", "   XXX   ", "   X X   ", "  XXXXX  ", "  X X X  ",
                        " XXXXXXX "),
    "adventures": _etch("  XXXXXXX", " X      X", " X XXXX X", " X      X", " X XXX XX", " X      X", "XXXXXX  X", "X     X X",
                        "XXXXXXXX "),
    "update": _etch("    X    ", "   XXX   ", "  XXXXX  ", " XXXXXXX ", "   XXX   ", "   XXX   ", "   XXX   ", "         ",
                    " XXXXXXX "),
    "window": _etch("XXXXXXXXX", "XXXXXX X ", "XXXXXXXXX", "X       X", "X       X", "X       X", "X       X", "X       X",
                    "XXXXXXXXX"),
    "add": _etch("         ", "   XXX   ", "   X X   ", " XXX XXX ", " X     X ", " XXX XXX ", "   X X   ", "   XXX   ",
                 "         "),
})
GLYPHS["speedtest"] = _etch("  XXXXX  ", " X  X  X ", "X  X X  X", "X     X X", "XX   X XX", "X   X   X", "X  XXX  X", " X     X ",
                            "  XXXXX  ")
GLYPHS["doom"] = _etch("X       X", "XX     XX", "XXXXXXXXX", " XXXXXXX ", " X XXX X ", " X  X  X ", " XXXXXXX ", "  X X X  ",
                       "  X X X  ")
GLYPHS["gameboo"] = _etch(" XXXXXXX ", "XX     XX", "X  X X  X", "X  X X  X", "X       X", "XX     XX", "X XXXX XX", "   XX X  ",
                          "X XXXXXXX")
# Bluetooth, and what turns up on it
GLYPHS["bluetooth"] = _etch(" XX   XX ", "X  XXX  X", "X       X", "X       X", " X     X ", " X  X  X ", " X X X X ", " X X X X ",
                            "  X   X  ")
GLYPHS["keyboard"] = _etch("         ", "XXXXXXXXX", "X       X", "X X X X X", "X       X", "X X X X X", "X  XXX  X", "XXXXXXXXX",
                           "         ")
GLYPHS["mouse"] = _etch("  XXXXX  ", " X  X  X ", " X  X  X ", " X  X  X ", " XXXXXXX ", " X     X ", " X     X ", " X     X ",
                        "  XXXXX  ")
GLYPHS["controller"] = _etch("         ", "  XX XX  ", " X  X  X ", "X X    XX", "XXXX  X X", "X X    XX", "X  XXX  X", "X X   X X",
                             " X     X ")
GLYPHS["sound"] = _etch("  XXXXX  ", " X     X ", "X       X", "X       X", "XX     XX", "XXX   XXX", "XXX   XXX", "XXX   XXX",
                        " X     X ")
GLYPHS["phone"] = _etch(" XXXXXXX ", " X XXX X ", " X     X ", " X     X ", " X     X ", " X     X ", " XXXXXXX ", " X  X  X ",
                        " XXXXXXX ")
GLYPHS["computer"] = _etch(" XXXXXXX ", " X     X ", " X     X ", " X     X ", " XXXXXXX ", "    X    ", "XXXXXXXXX", "X X X X X",
                           "XXXXXXXXX")
GLYPHS["input"] = GLYPHS["keyboard"]
GLYPHS["other"] = _etch("  XXXXX  ", " X     X ", " X     X ", "       X ", "     XX  ", "    X    ", "    X    ", "         ",
                        "    X    ")
GLYPHS["network"] = GLYPHS["airwaves"]
GLYPHS["update-ghostpios"] = GLYPHS["updates"] = GLYPHS["update"]


def glyph(d, x, y, kind, ink, scale=1):
    """A 9 by 9 symbol, times scale. Anything without one gets a window."""
    for row, bits in enumerate(GLYPHS.get(kind) or GLYPHS["window"]):
        for col in range(9):
            if bits & (1 << (8 - col)):
                u, v = x + col * scale, y + row * scale
                if scale == 1:
                    d.point((u, v), fill=ink)
                else:
                    d.rectangle((u, v, u + scale - 1, v + scale - 1), fill=ink)


def chip(d, x, y, kind, ink, scale=1):
    """The symbol on a 19 by 19 pin package. Invert all the traces together on selection."""
    s = scale

    def line(*pts):
        for (ax, ay), (bx, by) in zip(pts, pts[1:]):
            if s == 1:
                d.line((x + ax, y + ay, x + bx, y + by), fill=ink)
                continue
            n = max(abs(bx - ax), abs(by - ay), 1)
            for i in range(n + 1):
                u, v = x + (ax + (bx - ax) * i // n) * s, y + (ay + (by - ay) * i // n) * s
                d.rectangle((u, v, u + s - 1, v + s - 1), fill=ink)
    for pin in range(5, 15, 3):
        for start, end in ((0, 2), (16, 18)):
            line((pin, start), (pin, end))
            line((start, pin), (end, pin))
    line((2, 5), (5, 2), (16, 2), (16, 16), (2, 16), (2, 5))
    glyph(d, x + 5 * s, y + 5 * s, kind, ink, s)


# ============================================================================================================
# The screen an app gets
def page(d, box):
    """A sheet of paper with two corners cut. Returns the room inside it."""
    x0, y0, x1, y1 = box
    c = 8
    d.rectangle(box, fill=B)
    d.polygon([(x0 + 3, y0 + 1), (x1 - 3 - c, y0 + 1), (x1 - 3, y0 + 1 + c), (x1 - 3, y1 - 1), (x0 + 3 + c, y1 - 1),
               (x0 + 3, y1 - 1 - c)], fill=Wt)
    return x0 + 9, y0 + 6, x1 - 9, y1 - 5


def inside(box):
    """The room inside, for a page or a dark screen alike."""
    x0, y0, x1, y1 = box
    return x0 + 9, y0 + 6, x1 - 9, y1 - 5


_kept = []


def keep(box, round=False):
    """Called while drawing: leave this patch as drawn when the screen's turned over. For
    photographs, faces, QR codes, and anything already painted as night."""
    _kept.append((tuple(int(v) for v in box), round, 1))


def let_go(box):
    """The other way about, for something drawn over a kept picture: a dialog, a label."""
    _kept.append((tuple(int(v) for v in box), False, 0))


def _turn_over(sheet, area):
    """White on black, except what was kept."""
    cut = (max(0, area[0]), max(0, area[1]), min(sheet.width, area[2] + 1), min(sheet.height, area[3] + 1))
    old = sheet.crop(cut)
    new = ImageChops.logical_xor(old, Image.new("1", old.size, Wt))
    if _kept:
        mask = Image.new("1", old.size, 0)
        m = ImageDraw.Draw(mask)
        for (x0, y0, x1, y1), round_, hold in _kept:
            (m.ellipse if round_ else m.rectangle)((x0 - cut[0], y0 - cut[1], x1 - cut[0], y1 - cut[1]), fill=hold)
        new.paste(old, (0, 0), mask)
    return new, cut[:2]


def show(img, d, app, box, focused, framed=True):
    """Draw an app into `box`, its way: on paper, turned over, or on its own black. Returns the content box."""
    dark = app.dark
    app.stage_box = None
    content = inside(box) if framed else box
    if not dark:
        if framed:
            page(d, box)
        app.draw(img, d, content, focused)
    elif dark == "native":
        d.rectangle(box if framed else _grow(box), fill=B)
        app.draw(img, d, content, focused)
    else:
        sheet = Image.new("1", img.size, Wt)
        _kept.clear()
        app.draw(sheet, ImageDraw.Draw(sheet), content, focused)
        img.paste(*_turn_over(sheet, box if framed else _grow(box)))
        _kept.clear()
    if app.stage_box:
        stage(img, d, app.stage_box, app.host)
    if dark is True and framed and box[3] - box[1] >= 190:
        x0, y0, x1, y1 = box                                  # cut corners, like the paper's, in light
        for ax, ay, bx, by in ((x1 - 9, y0 + 1, x1 - 1, y0 + 9), (x0 + 1, y1 - 9, x0 + 9, y1 - 1)):
            d.line((ax, ay, bx, by), fill=Wt, width=2)
    return content


def _grow(box):
    return box[0] - 3, box[1] - 2, box[2] + 3, box[3] + 2


# ============================================================================================================
# Whoever keeps a list company
HOSTS = {
    "files": ("friend_nell", "NELL", "ナビ", "Folders are only streets. Enter goes in, backspace goes back up."),
    "library": ("whale_frequency", "READING ROOM", "", "The lamp's lit. Pick something with a bad ending."),
    "timer": ("midnight_matinee", "INTERMISSION", "", "p for a pomodoro. The feature can wait."),
    "bench": ("friend_dev", "DEV", "カンカク", "Plug a board in and I'll read you what it says."),
    "feeds": ("friend_inez", "INEZ", "デンパ", "I kept a tape of everything you missed."),
    "gallery": ("friend_milo", "MILO", "", "House lights down. Enter runs the reel."),
    "shelf": ("friend_luz", "LUZ", "", "Everything you own, in order. Trade you for it?"),
    "writer": ("rain_check", "NIGHT DESK", "", "Good weather for it. n starts a page."),
    "adventures": ("ghostie", "GHOSTIE", "ゴースト", "You are in a dark place. Stay a while."),
    "clock": ("whale_frequency", "NIGHT WATCH", "", "It's later than it was."),
    "bluetooth": ("first_contact", "FIRST CONTACT", "", "Click a name. I'll do the introductions."),
}
# Where to look in each After Hours picture: the middle of her face, and Ghostie.
FACES = {"first_contact": ((330, 78), (212, 46)), "midnight_matinee": ((248, 62), (308, 48)),
         "rain_check": ((228, 92), (128, 116)), "whale_frequency": ((160, 100), (80, 168))}
_pics = {}
ASKING = ("naming", "adding", "asking", "form", "picking", "filter")      # a text box is up: it wants the full width


def picture(name):
    """An After Hours scene (400 by 300) or a portrait from The Sixth Light (144 by 144)."""
    if name in FACES:
        return afterhours.picture(name)
    if name not in _pics:
        with Image.open(ART / f"{name}.png") as im:
            _pics[name] = im.convert("1")
    return _pics[name]


def room(app, box, need=0):
    """Give `app`'s host the right-hand side of the box if there's room to spare.
    `need` is how wide the app's own things are. Returns what's left for them."""
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    app.stage_box = None
    if app.host not in HOSTS or w < 340 or h < 190 or any(getattr(app, a, None) is not None for a in ASKING):
        return box
    k = max(1, min(w // 380, h // 210))
    side = 146 * k
    if w - side - 16 < need:
        return box
    app.stage_box = (x1 - side, y0, x1, y1)
    return x0, y0, x1 - side - 16, y1


def stage(img, d, box, who):
    """The picture, a name and a line, on black."""
    name, title, job, line = HOSTS[who]
    x0, y0, x1, y1 = box
    w = x1 - x0
    d.rectangle((x0 - 6, y0 - 4, x1 + 6, y1 + 4), fill=B)
    words = gfx.wrap(line, w - 4)[:4]
    foot = y1 - 19 - 13 * len(words)
    art = picture(name)
    h = min(foot - y0 - 4, w if name not in FACES else foot)
    k = max(1, w // 146)
    if name in FACES:
        (fx, fy), _ = FACES[name]
        aw, ah = w // k, h // k
        left = max(0, min(art.width - aw, fx - aw // 2))
        top = max(0, min(art.height - ah, fy - ah // 3))
        art = art.crop((left, top, left + aw, top + ah))
    else:
        aw, ah = min(144, w // k), min(144, h // k)
        art = art.crop(((144 - aw) // 2, 0, (144 + aw) // 2, ah))
    if k > 1:
        art = art.resize((art.width * k, art.height * k), Image.NEAREST)
    ax, ay = x1 - art.width, y0 + (max(0, foot - 4 - y0 - art.height) if name not in FACES else 0)
    img.paste(art, (ax, ay))
    c = 14
    d.polygon([(ax, ay), (ax + c, ay), (ax, ay + art.height - 1)], fill=B)
    d.line((ax + c + 2, ay, ax + 2, ay + art.height - 1), fill=Wt)
    d.line((ax + c - 1, ay, ax, ay + art.height - 12), fill=Wt, width=2)
    tw = int(d.textlength(title, font=F12B))
    end = x0 + tw + 9 + (9 * len(job) + 3 if job else 0)
    d.polygon([(x0, foot), (end + 7, foot), (end, foot + 13), (x0, foot + 13)], fill=Wt)
    d.text((x0 + 4, foot), title, font=F12B, fill=B)
    if job:
        kana.draw(d, x0 + tw + 9, foot + 3, job, B)
    for i, t in enumerate(words):
        d.text((x0 + 1, foot + 17 + i * 13), t, font=F12, fill=Wt)


# ============================================================================================================
# Rows in a list
def bar(d, box, focused=True, ink=B, paper=Wt):
    """The selection, cut on the slant."""
    x0, y0, x1, y1 = box
    pts = [(x0, y0), (x1, y0), (x1 - min(7, (y1 - y0) // 2), y1), (x0, y1)]
    d.polygon(pts, fill=ink if focused else paper, outline=ink)


def type_size(d, box, rows, tall=170):
    """(font, bold font, letter width, row height) for a list: big if everything fits big."""
    x0, y0, x1, y1 = box
    if x1 - x0 >= 200 and y1 - y0 >= tall:
        widest = max((len(r[0]) + (len(r[1]) + 2 if r[1] else 0) for r in rows), default=0)
        if widest * 8 + 20 <= x1 - x0:
            return gfx.F14, gfx.F14B, 8, 20
        return F12, F12B, 6, 17
    return F12, F12B, 6, 14


def row(img, d, x0, y, x1, text, right, bold, on, focused, size):
    font, fontb, cw, h = size
    if on:
        bar(d, (x0 - 3, y, x1 + 3, y + h - 2), focused)
        gfx.sprite(img, gfx.CURSOR, x0, y + (h - 9) // 2, scale=1, invert=focused)
    ink = Wt if (on and focused) else B
    ty = y + (h - 2 - (16 if cw == 8 else 13)) // 2
    rw = len(right) * cw + 12 if right else 0
    keep = max(4, (x1 - x0 - 11 - rw) // cw)
    if len(text) > keep:
        text = text[:keep - 2].rstrip() + ".."
    d.text((x0 + 11, ty), text, font=fontb if (bold or on) else font, fill=ink)
    if right:
        d.text((x1 - 6, ty), right, font=font, fill=ink, anchor="ra")


def heading(d, x0, y, x1, text):
    """A small label and a rule that starts with the launcher's slashes."""
    d.text((x0, y), text, font=F12B, fill=B)
    x = x0 + int(d.textlength(text, font=F12B)) + 6
    if x1 - x > 40:
        gfx.slashes(d, x, y + 3, 8, n=2, w=3, gap=2)
        x += 16
    if x < x1:
        d.line([x, y + 7, x1, y + 7], fill=B)


# ============================================================================================================
# The cockpit: bezels, rulers, dials, callouts, and Ghostie in wireframe. Everything here shows a real reading.
def bezel(d, box, ink=Wt, c=9, title=""):
    """A thin instrument frame: cut corners, doubled on two of them, with a break in the rail."""
    x0, y0, x1, y1 = box
    d.line([(x0 + c, y0), (x1 - c, y0), (x1, y0 + c), (x1, y1 - c), (x1 - c, y1), (x0 + c, y1), (x0, y1 - c), (x0, y0 + c),
            (x0 + c, y0)], fill=ink)
    for ax, ay, bx, by in ((x0 + 1, y0 + c, x0 + c, y0 + 1), (x1 - 1, y1 - c, x1 - c, y1 - 1)):
        d.line((ax, ay, bx, by), fill=ink, width=2)
    mid = (y0 + y1) // 2
    for x in (x0, x1):                                         # the rail thickens halfway down
        d.rectangle((x - (x == x1), mid - 12, x + (x == x0), mid + 12), fill=ink)
    if title:
        w = int(d.textlength(title, font=F12B))
        d.rectangle((x0 + c + 5, y0 - 5, x0 + c + 13 + w, y0 + 6), fill=Wt if ink == B else B)
        d.text((x0 + c + 9, y0 - 6), title, font=F12B, fill=ink)


def ruler(d, x, y0, y1, frac=None, ink=Wt, left=True, n=24, every=6):
    """A scale down one side, with an arrow at `frac` (0 at the top)."""
    s = 1 if left else -1
    d.line((x, y0, x, y1), fill=ink)
    for i in range(n + 1):
        y = y0 + (y1 - y0) * i // n
        d.line((x, y, x + s * (6 if i % every == 0 else 3), y), fill=ink)
    if frac is not None:
        y = y0 + round((y1 - y0) * max(0.0, min(1.0, frac)))
        d.polygon([(x + s * 8, y), (x + s * 14, y - 4), (x + s * 14, y + 4)], fill=ink)


def dial(d, cx, cy, r, frac, ink=Wt, paper=B, n=20, sweep=300):
    """A ring of segments that fills clockwise from the lower left."""
    import math
    frac = max(0.0, min(1.0, frac))
    lit = round(frac * n) if frac < 0.02 else max(1, round(frac * n))
    a0 = 90 + (360 - sweep) / 2
    step = sweep / n
    for i in range(n):
        a, b = math.radians(a0 + i * step + 1.5), math.radians(a0 + (i + 1) * step - 1.5)
        inner = r - max(5, r // 4)
        pts = [(cx + q * math.cos(t), cy + q * math.sin(t)) for q, t in ((r, a), (r, b), (inner, b), (inner, a))]
        d.polygon(pts, fill=ink if i < lit else paper, outline=ink)
    t = math.radians(a0 + frac * sweep)
    d.line((cx + (r + 2) * math.cos(t), cy + (r + 2) * math.sin(t), cx + (r + 6) * math.cos(t), cy + (r + 6) * math.sin(t)),
           fill=ink, width=2)


def reticle(d, cx, cy, r, ink=Wt):
    """A dashed ring with four ticks: something's being watched."""
    for a in range(0, 360, 15):
        d.arc((cx - r, cy - r, cx + r, cy + r), a, a + 8, fill=ink)
    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        d.line((cx + dx * (r - 3), cy + dy * (r - 3), cx + dx * (r + 4), cy + dy * (r + 4)), fill=ink)


def callout(d, at, elbow, end, ink=Wt):
    """A leader line from a part to its label, with a dot where it touches."""
    d.line([at, elbow, end], fill=ink)
    d.rectangle((at[0] - 1, at[1] - 1, at[0] + 1, at[1] + 1), fill=ink)


def grid(d, box, step=12, ink=Wt):
    """Graph paper, in dots."""
    x0, y0, x1, y1 = box
    for y in range(y0, y1 + 1, step):
        d.point([(x, y) for x in range(x0, x1 + 1, 3)], fill=ink)
    for x in range(x0, x1 + 1, step):
        d.point([(x, y) for y in range(y0, y1 + 1, 3)], fill=ink)


def wire_ghost(d, cx, top, h, yaw=0.0, ink=Wt, paper=B, mood="happy"):
    """Ghostie as a ship's schematic: rings and ribs, seen from slightly above, turned by `yaw` radians."""
    import math
    R = h * 0.36
    tilt = 0.20

    def rad(t):                                                  # t: 0 crown .. 1 hem
        return R * math.sqrt(max(0.0, 1 - (1 - t / 0.42) ** 2)) if t < 0.42 else R * (1 + 0.10 * (t - 0.42) / 0.58)

    def at(t, a):                                                 # a: 0 faces us
        r = rad(t)
        y = top + h * 0.06 + t * h * 0.84
        if t >= 0.995:
            y += h * 0.045 * math.cos(6 * (a - yaw))              # the wavy hem goes round with the ghost
        return cx + r * math.sin(a), y + tilt * r * math.cos(a)
    span = [-math.pi / 2 + math.pi * i / 36 for i in range(37)]
    edge = [at(t / 40, -math.pi / 2) for t in range(41)] + [at(1.0, a) for a in span] + \
        [at(t / 40, math.pi / 2) for t in range(40, -1, -1)]
    d.polygon(edge, fill=paper)
    for t in (0.08, 0.2, 0.34, 0.5, 0.66, 0.82):
        d.line([at(t, a) for a in span], fill=ink)
    ribs = 14
    for i in range(ribs):
        a = (yaw + 2 * math.pi * i / ribs + math.pi) % (2 * math.pi) - math.pi
        if abs(a) < math.pi / 2 - 0.05:
            d.line([at(t / 30, a) for t in range(31)], fill=ink)
    d.line(edge + edge[:1], fill=ink, width=2)
    for side in (-1, 1):                                          # a stubby arm each side
        ax, ay = at(0.56, side * math.pi / 2)
        k = h * 0.075
        d.ellipse((ax - k, ay - k, ax + k, ay + k), fill=paper, outline=ink, width=2)
    for side in (-1, 1):                                          # the eyes, and a smile, stay solid
        a = yaw + side * 0.36
        if abs(a) < 1.35:
            ex, ey = at(0.40, a)
            w, k = max(1.5, h * 0.045 * math.cos(a)), h * 0.075
            d.ellipse((ex - w - 3, ey - k - 3, ex + w + 3, ey + k + 3), fill=paper)
            d.ellipse((ex - w, ey - k, ex + w, ey + k), fill=ink)
    mx, my = at(0.55, yaw)
    k = h * 0.05
    d.rectangle((mx - k - 2, my - k, mx + k + 2, my + k), fill=paper)
    if mood in ("sad", "hungry", "worried"):
        d.arc((mx - k, my - k * 0.2, mx + k, my + k * 1.4), 180, 360, fill=ink, width=2)
    else:
        d.arc((mx - k, my - k * 1.2, mx + k, my + k * 0.6), 0, 180, fill=ink, width=2)
