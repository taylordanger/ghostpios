"""Port Signal at night: the home screen, as a town.

Every building is an app and keeps its name on the kerb. Ghostie floats over
the one you're pointing at, and the strip along the bottom says what's going
on in there. The rest of the picture is the evening as it really is: the moon
in its phase, the tide as high as it is at the pier, rain when it's raining,
smoke when the Pi's working hard, rings off the mast for the Wi-Fi, and the
lighthouse lit once GPS knows where you are.

E-paper holds a picture for free, so the town only redraws when something in
it changes. Panels under 340x240 walk down one long street instead, a few
doors at a time. `home = icons` puts the plain icon grid back.
"""

import logging
import math
import random
import time

from PIL import Image, ImageDraw

from . import clock, gfx, kana
from .gfx import B, F12, F12B, F14B, Wt

log = logging.getLogger("ghostink.town")

UPPER = [("reader", "Reader"), ("sensors", "Sensors"), ("settings", "Settings"), ("airwaves", "Airwaves"),
         ("navigator", "GPS map")]
LOWER = [("ghostie", "Ghostie"), ("terminal", "Terminal"), ("notes", "Notes"), ("files", "Files"), ("web", "Web"),
         ("deadair", "Dead Air"), ("apps", "Apps"), ("tides", "Tides")]
PLACES = UPPER + LOWER
KINDS = [k for k, _ in PLACES]
FIRST = KINDS.index("terminal")
CAPTION = 31

TINY = {                                       # 3x5 letters, for signs
    "A": "757575", "D": "655556", "E": "746447", "I": "722227", "R": "756565", "O": "755557", "N": "577755",
    "S": "743117", "T": "722222", "G": "745557", "F": "746444", "H": "557555", "L": "444447", "M": "577555",
    "P": "757444", "C": "744447", "U": "555557", "W": "555775", "K": "556655", "B": "656656", "V": "555552",
    "X": "552255", "Y": "557222", "!": "222022", "4": "557111", "2": "717447", "7": "711222", " ": "000000",
}


def tiny(d, x, y, text, fill=Wt):
    for ch in text:
        rows = TINY.get(ch, "000000")
        for r, bits in enumerate(rows):
            for c in range(3):
                if int(bits) >> (2 - c) & 1:
                    d.point((x + c, y + r), fill=fill)
        x += 4
    return x


def fits(size):
    return size[0] >= 340 and size[1] >= 240


def moon_phase(t=None):
    """0 new, 0.5 full, on to 1."""
    return (((t or time.time()) - 947182440) / 86400 / 29.530588853) % 1


# ============================================================================================================
# Building blocks. Everything sits on a black night: walls are white, detail is ink.
def wall(d, x0, y0, x1, y1):
    d.rectangle([x0, y0, x1, y1], fill=Wt)


def windows(d, x0, y0, cols, rows, w=3, h=4, gx=3, gy=4, lit=None, seed=0):
    """Black windows, some lit (left open with a sill)."""
    rnd = random.Random(seed)
    for r in range(rows):
        for c in range(cols):
            x, y = x0 + c * (w + gx), y0 + r * (h + gy)
            on = (rnd.random() < 0.35) if lit is None else (r * cols + c < lit)
            d.rectangle([x, y, x + w - 1, y + h - 1], fill=None if on else B, outline=B)


def shade(img, box, step=3, phase=0):
    """A scatter of ink over a wall, for the side away from the moon."""
    px = img.load()
    for y in range(box[1], box[3] + 1):
        for x in range(box[0], box[2] + 1):
            if 0 <= x < img.width and 0 <= y < img.height and (x + (y % 2) * (step // 2 + 1) + phase) % step == 0 \
                    and y % 2 == 0:
                px[x, y] = B


def b_reader(img, d, cx, y, s):
    """The library: steps, columns, a pediment, a book over the door."""
    wall(d, cx - 21, y - 34, cx + 21, y)
    d.polygon([(cx - 24, y - 34), (cx, y - 50), (cx + 24, y - 34)], fill=Wt)
    d.line([(cx - 17, y - 37), (cx, y - 48), (cx + 17, y - 37), (cx - 17, y - 37)], fill=B)
    d.line([cx - 21, y - 31, cx + 21, y - 31], fill=B)
    for i in range(6):
        x = cx - 18 + i * 7
        d.rectangle([x, y - 28, x + 1, y - 6], fill=B)
    d.rectangle([cx - 5, y - 18, cx + 5, y - 5], fill=B)
    for i in (0, 2, 4):
        d.line([cx - 21, y - 4 + i, cx + 21, y - 4 + i], fill=B)
    d.polygon([(cx - 6, y - 43), (cx, y - 41), (cx + 6, y - 43), (cx + 6, y - 39), (cx, y - 37), (cx - 6, y - 39)],
              fill=B)
    d.line([cx, y - 42, cx, y - 38], fill=Wt)


def b_sensors(img, d, cx, y, s):
    """The observatory: a dome with a slit, a thermometer, a spinning vane."""
    wall(d, cx - 19, y - 22, cx + 19, y)
    d.pieslice([cx - 19, y - 42, cx + 19, y - 4], 180, 360, fill=Wt)
    d.line([cx - 19, y - 22, cx + 19, y - 22], fill=B)
    d.line([cx - 19, y - 20, cx + 19, y - 20], fill=B)
    d.polygon([(cx - 3, y - 41), (cx + 5, y - 40), (cx + 9, y - 23), (cx + 1, y - 23)], fill=B)
    d.line([cx + 2, y - 30, cx + 13, y - 47], fill=Wt, width=3)
    d.rectangle([cx - 13, y - 16, cx - 9, y - 5], outline=B)      # the thermometer
    h = s.get("humidity")
    d.rectangle([cx - 12, y - 5 - (10 * h // 100 if h is not None else 3), cx - 10, y - 5], fill=B)
    d.rectangle([cx - 4, y - 13, cx + 4, y], fill=B)
    d.rectangle([cx + 9, y - 15, cx + 15, y - 9], outline=B)
    d.line([cx - 17, y - 34, cx - 17, y - 48], fill=Wt)            # the vane
    d.line([cx - 22, y - 48, cx - 12, y - 48], fill=Wt)
    d.ellipse([cx - 24, y - 50, cx - 21, y - 47], fill=Wt)
    d.ellipse([cx - 13, y - 50, cx - 10, y - 47], fill=Wt)


def b_settings(img, d, cx, y, s):
    """The power station: stacks, a big gear, smoke by how hard the Pi's working."""
    wall(d, cx - 21, y - 28, cx + 21, y)
    for x in (cx + 6, cx + 14):
        wall(d, x, y - 48, x + 5, y - 28)
        d.line([x, y - 44, x + 5, y - 44], fill=B)
        d.line([x, y - 42, x + 5, y - 42], fill=B)
    d.polygon([(cx - 21, y - 28), (cx - 21, y - 34), (cx - 14, y - 28), (cx - 14, y - 34), (cx - 7, y - 28),
               (cx - 7, y - 34), (cx, y - 28)], fill=Wt)
    d.line([cx - 21, y - 27, cx + 21, y - 27], fill=B)
    gx, gy = cx - 7, y - 13
    for k in range(8):
        a = math.pi * k / 4
        x1, y1 = gx + 9 * math.cos(a), gy + 9 * math.sin(a)
        d.rectangle([round(x1) - 1, round(y1) - 1, round(x1) + 1, round(y1) + 1], fill=B)
    d.ellipse([gx - 8, gy - 8, gx + 8, gy + 8], fill=B)
    d.ellipse([gx - 3, gy - 3, gx + 3, gy + 3], fill=Wt)
    d.polygon([(cx + 14, y - 22), (cx + 8, y - 11), (cx + 12, y - 11), (cx + 9, y - 3), (cx + 18, y - 14),
               (cx + 13, y - 14)], fill=B)
    puffs = 1 + round(3 * min(1, s.get("cpu", 0)))
    for k in range(puffs):
        r = 2 + k
        px, py = cx + 10 + k * 5, y - 52 - k * 5
        d.ellipse([px - r, py - r, px + r, py + r], outline=Wt)


def b_airwaves(img, d, cx, y, s):
    """The mast, throwing one ring per bar of signal; a dead mast throws none."""
    top = y - 52
    for a, b in ((-13, -2), (13, 2)):
        d.line([cx + a, y, cx + b, top], fill=Wt)
    prev = None
    for k in range(6):
        yy = y - k * 9
        w = 13 - k * 2
        d.line([cx - w, yy, cx + w, yy], fill=Wt)
        if prev:
            d.line([cx - prev[1], prev[0], cx + w, yy], fill=Wt)
            d.line([cx + prev[1], prev[0], cx - w, yy], fill=Wt)
        prev = (yy, w)
    d.line([cx, top, cx, top - 9], fill=Wt)
    d.ellipse([cx - 2, top - 12, cx + 2, top - 8], fill=Wt)
    wall(d, cx - 21, y - 13, cx - 8, y)
    d.rectangle([cx - 18, y - 9, cx - 15, y - 6], fill=B)
    d.rectangle([cx - 13, y - 9, cx - 10, y], fill=B)
    bars = s.get("wifi", 0)
    for k in range(bars):
        r = 6 + k * 5
        d.arc([cx - r, top - 10 - r, cx + r, top - 10 + r], 200, 250, fill=Wt)
        d.arc([cx - r, top - 10 - r, cx + r, top - 10 + r], 290, 340, fill=Wt)
    if not bars:
        d.line([cx - 9, top - 14, cx - 4, top - 9], fill=Wt)
        d.line([cx - 4, top - 14, cx - 9, top - 9], fill=Wt)


def b_navigator(img, d, cx, y, s):
    """The lighthouse. The lamp burns once there's a GPS fix."""
    d.polygon([(cx - 11, y), (cx + 11, y), (cx + 7, y - 38), (cx - 7, y - 38)], fill=Wt)
    for k in (0, 2):
        a, b = y - 8 - k * 8, y - 16 - k * 8
        wa, wb = 11 - 4 * (y - a) / 38, 11 - 4 * (y - b) / 38
        d.polygon([(cx - wa, a), (cx + wa, a), (cx + wb, b), (cx - wb, b)], fill=B)
        d.line([cx - wa, a, cx - wb, b], fill=Wt)
        d.line([cx + wa, a, cx + wb, b], fill=Wt)
    d.rectangle([cx - 10, y - 41, cx + 10, y - 39], fill=Wt)
    d.rectangle([cx - 6, y - 50, cx + 6, y - 42], outline=Wt)
    d.polygon([(cx - 8, y - 51), (cx, y - 58), (cx + 8, y - 51)], fill=Wt)
    d.rectangle([cx - 2, y - 6, cx + 2, y], fill=B)
    if s.get("fix"):
        d.rectangle([cx - 4, y - 49, cx + 4, y - 43], fill=Wt)
    else:
        d.line([cx, y - 48, cx, y - 44], fill=Wt)


def beam(img, cx, y):
    """The lighthouse's light, thinning out behind the town."""
    px, rnd = img.load(), random.Random(4)
    for x in range(8, 210):
        half = 2 + x // 8
        for dy in range(-half, half + 1):
            xx, yy = cx - x, y - 46 + dy - x // 9
            if 0 <= xx < img.width and 18 <= yy < img.height and rnd.random() < 0.42 * (1 - x / 210):
                px[xx, yy] = Wt


def b_ghostie(img, d, cx, y, s):
    """A crooked little haunted house."""
    d.polygon([(cx - 15, y), (cx + 16, y), (cx + 18, y - 27), (cx - 17, y - 25)], fill=Wt)
    d.polygon([(cx - 21, y - 24), (cx - 2, y - 47), (cx + 22, y - 26)], fill=Wt)
    d.line([(cx - 21, y - 24), (cx + 22, y - 26)], fill=B)
    wall(d, cx + 9, y - 48, cx + 14, y - 36)
    d.pieslice([cx - 8, y - 38, cx + 4, y - 26], 180, 360, fill=B)
    d.line([cx - 2, y - 38, cx - 2, y - 32], fill=Wt)
    d.pieslice([cx - 5, y - 18, cx + 5, y - 6], 180, 360, fill=B)
    d.rectangle([cx - 5, y - 12, cx + 5, y], fill=B)
    d.ellipse([cx - 3, y - 11, cx - 1, y - 8], fill=Wt)            # somebody's in
    d.ellipse([cx + 1, y - 11, cx + 3, y - 8], fill=Wt)
    d.rectangle([cx - 13, y - 19, cx - 9, y - 13], fill=B)
    d.rectangle([cx + 9, y - 20, cx + 13, y - 14], fill=B)
    d.line([cx + 9, y - 14, cx + 13, y - 20], fill=Wt)


def b_terminal(img, d, cx, y, s):
    """A server block with one big screen."""
    wall(d, cx - 17, y - 50, cx + 17, y)
    d.rectangle([cx - 14, y - 46, cx + 14, y - 26], fill=B)
    d.line([(cx - 10, y - 42), (cx - 5, y - 38), (cx - 10, y - 34)], fill=Wt, width=2)
    d.rectangle([cx - 2, y - 34, cx + 6, y - 33], fill=Wt)
    for k in range(3):
        yy = y - 22 + k * 7
        d.rectangle([cx - 14, yy, cx + 14, yy + 4], outline=B)
        d.point([(cx + 11, yy + 2), (cx + 8, yy + 2)], fill=B)
        d.line([cx - 12, yy + 2, cx + (2 if k else -2), yy + 2], fill=B)
    d.line([cx - 12, y - 50, cx - 12, y - 57], fill=Wt)
    d.line([cx + 10, y - 50, cx + 10, y - 55], fill=Wt)


def b_notes(img, d, cx, y, s):
    """The print shop: a rolled awning and a page for a sign. A light for every to-do."""
    wall(d, cx - 19, y - 32, cx + 19, y)
    for k in range(6):
        x = cx - 21 + k * 7
        d.polygon([(x, y - 18), (x + 7, y - 18), (x + 7, y - 12), (x + 3, y - 9), (x, y - 12)],
                  fill=B if k % 2 else Wt)
    d.line([cx - 21, y - 19, cx + 21, y - 19], fill=B)
    windows(d, cx - 15, y - 29, 6, 1, w=3, h=5, gx=2, lit=min(6, s.get("todos", 0)))
    d.rectangle([cx - 15, y - 7, cx - 1, y - 2], outline=B)
    d.rectangle([cx + 5, y - 9, cx + 12, y], fill=B)
    d.polygon([(cx - 8, y - 33), (cx - 8, y - 55), (cx + 4, y - 55), (cx + 9, y - 50), (cx + 9, y - 33)], fill=Wt)
    d.line([(cx + 4, y - 55), (cx + 4, y - 50), (cx + 9, y - 50)], fill=B)
    for k in range(4):
        d.line([cx - 5, y - 47 + k * 4, cx + (6 if k % 2 else 3), y - 47 + k * 4], fill=B)
    d.line([cx - 8, y - 32, cx + 9, y - 32], fill=B)


def b_files(img, d, cx, y, s):
    """A warehouse with a folder for a roof."""
    d.polygon([(cx - 21, y), (cx - 21, y - 40), (cx - 18, y - 44), (cx - 7, y - 44), (cx - 3, y - 39),
               (cx + 21, y - 39), (cx + 21, y)], fill=Wt)
    d.line([cx - 21, y - 33, cx + 21, y - 33], fill=B)
    for k in range(3):
        for j in range(2):
            x, yy = cx - 18 + k * 13, y - 29 + j * 15
            d.rectangle([x, yy, x + 10, yy + 11], outline=B)
            d.rectangle([x + 3, yy + 4, x + 7, yy + 6], fill=B)
    shade(img, (cx + 15, y - 38, cx + 21, y - 34))


def b_web(img, d, cx, y, s):
    """The net cafe: a globe in neon over a wide window."""
    wall(d, cx - 20, y - 27, cx + 20, y)
    d.rectangle([cx - 17, y - 23, cx + 6, y - 7], fill=B)
    d.line([cx - 17, y - 11, cx + 6, y - 11], fill=Wt)
    d.ellipse([cx - 13, y - 19, cx - 9, y - 15], fill=Wt)
    d.rectangle([cx - 14, y - 14, cx - 8, y - 11], fill=Wt)
    d.rectangle([cx - 4, y - 17, cx + 2, y - 13], outline=Wt)
    d.rectangle([cx + 10, y - 20, cx + 17, y], fill=B)
    d.point((cx + 12, y - 9), fill=Wt)
    gy = y - 40
    d.ellipse([cx - 13, gy - 12, cx + 11, gy + 12], outline=Wt, width=2)
    d.ellipse([cx - 6, gy - 12, cx + 4, gy + 12], outline=Wt)
    d.line([cx - 12, gy, cx + 10, gy], fill=Wt)
    d.line([cx - 10, gy - 6, cx + 8, gy - 6], fill=Wt)
    d.line([cx - 10, gy + 6, cx + 8, gy + 6], fill=Wt)


def b_deadair(img, d, cx, y, s):
    """The arcade: marquee, bulbs, two cabinets inside."""
    wall(d, cx - 20, y - 37, cx + 20, y)
    d.rectangle([cx - 23, y - 53, cx + 23, y - 36], fill=Wt)
    d.rectangle([cx - 20, y - 50, cx + 20, y - 39], fill=B)
    tiny(d, cx - 16, y - 47, "DEAD AIR")
    for k in range(12):
        d.point([(cx - 22 + k * 4, y - 52), (cx - 22 + k * 4, y - 37)], fill=B)
    d.polygon([(cx - 5, y - 54), (cx, y - 62), (cx + 5, y - 54)], fill=Wt)
    d.rectangle([cx - 17, y - 32, cx + 17, y], fill=B)
    for x in (cx - 14, cx + 4):
        d.polygon([(x, y), (x, y - 24), (x + 8, y - 26), (x + 10, y - 22), (x + 10, y)], fill=Wt)
        d.rectangle([x + 2, y - 21, x + 7, y - 15], fill=B)
        d.line([x + 2, y - 11, x + 8, y - 11], fill=B)
        d.point((x + 5, y - 6), fill=B)
    if s.get("pack"):                                   # enough Signal for a pack
        for a in ((-27, -58), (27, -58)):
            x, yy = cx + a[0], y + a[1]
            d.line([x - 3, yy, x + 3, yy], fill=Wt)
            d.line([x, yy - 3, x, yy + 3], fill=Wt)


def b_apps(img, d, cx, y, s):
    """A shopping block: a door for everything."""
    wall(d, cx - 18, y - 46, cx + 18, y)
    n = 0
    for r in range(3):
        for c in range(3):
            x, yy = cx - 15 + c * 11, y - 43 + r * 11
            d.rectangle([x, yy, x + 8, yy + 8], outline=B)
            if (n * 5 + 1) % 3 == 0:
                d.rectangle([x + 2, yy + 2, x + 6, yy + 6], fill=B)
            elif n % 3 == 1:
                d.ellipse([x + 2, yy + 2, x + 6, yy + 6], outline=B)
            else:
                d.line([x + 2, yy + 6, x + 6, yy + 2], fill=B)
            n += 1
    d.rectangle([cx - 15, y - 8, cx - 3, y], fill=B)
    d.rectangle([cx + 2, y - 8, cx + 15, y - 3], outline=B)


def b_tides(img, d, cx, y, s):
    """The pier: a hut, a lifebelt, and a boat riding the tide."""
    wall(d, cx - 17, y - 24, cx + 6, y - 2)
    d.polygon([(cx - 21, y - 23), (cx - 6, y - 37), (cx + 10, y - 23)], fill=Wt)
    d.line([cx - 21, y - 22, cx + 10, y - 22], fill=B)
    d.ellipse([cx - 14, y - 18, cx - 5, y - 9], fill=B)
    d.ellipse([cx - 11, y - 15, cx - 8, y - 12], fill=Wt)
    d.rectangle([cx - 1, y - 15, cx + 4, y - 2], fill=B)
    d.rectangle([cx - 21, y - 2, cx + 26, y + 1], fill=Wt)
    d.line([cx + 14, y - 2, cx + 14, y - 44], fill=Wt)
    d.polygon([(cx + 14, y - 44), (cx + 24, y - 40), (cx + 14, y - 36)], fill=Wt)
    for x in (cx - 20, cx + 20):
        d.line([x, y + 2, x, y + 22], fill=Wt)


BUILD = {"reader": b_reader, "sensors": b_sensors, "settings": b_settings, "airwaves": b_airwaves,
         "navigator": b_navigator, "ghostie": b_ghostie, "terminal": b_terminal, "notes": b_notes,
         "files": b_files, "web": b_web, "deadair": b_deadair, "apps": b_apps, "tides": b_tides}
HEIGHT = {"reader": 50, "sensors": 50, "settings": 52, "airwaves": 64, "navigator": 58, "ghostie": 48,
          "terminal": 52, "notes": 55, "files": 44, "web": 54, "deadair": 60, "apps": 46, "tides": 44}


# ============================================================================================================
def layout(W, top, bottom):
    """Where everything stands: {kind: (cx, base)} and the lines of the scene."""
    cap = bottom - CAPTION
    street = cap - 27
    terrace = street - 82
    left = max(142, W * 36 // 100)
    pos = {}
    pitch = (W - left - 2) / len(UPPER)
    for i, (k, _) in enumerate(UPPER):
        pos[k] = (round(left + pitch * (i + 0.5)), terrace)
    pitch = W / len(LOWER)
    for i, (k, _) in enumerate(LOWER):
        pos[k] = (round(pitch * (i + 0.5)), street)
    return {"pos": pos, "cap": cap, "street": street, "terrace": terrace, "left": left, "top": top}


ONE_STREET = [KINDS.index(k) for k, _ in LOWER + UPPER]       # small panels: everybody on one road


def move(sel, key, wide=True):
    """The next building from KINDS[sel] when an arrow is pressed, by where things stand."""
    if not wide:
        i = ONE_STREET.index(sel) + {"left": -1, "up": -1, "right": 1, "down": 1}.get(key, 0)
        return ONE_STREET[i % len(ONE_STREET)]
    n = len(UPPER)
    up = sel < n
    row = range(n) if up else range(n, len(KINDS))
    if key in ("left", "right"):
        i = row.index(sel) + (1 if key == "right" else -1)
        return row[i % len(row)]
    if key in ("up", "down"):
        pos = layout(400, 18, 286)["pos"]
        other = range(n, len(KINDS)) if up else range(n)
        return min(other, key=lambda j: abs(pos[KINDS[j]][0] - pos[KINDS[sel]][0]))
    return sel


def draw_moon(d, cx, cy, r, phase):
    """The lit part only: the rest is night. The Northern Hemisphere's way round."""
    lit = phase * 2 * math.pi
    for dy in range(-r, r + 1):
        w = math.sqrt(r * r - dy * dy)
        edge = w * math.cos(lit)
        a, b = (edge, w) if phase < 0.5 else (-w, -edge)
        if b - a >= 1:
            d.line([round(cx + a), cy + dy, round(cx + b), cy + dy], fill=Wt)
    if 0.2 < phase < 0.8:
        for x, y, s in ((-4, -3, 2), (3, 4, 3), (4, -5, 1), (-2, 6, 1)):
            if abs(phase - 0.5) < 0.12:
                d.ellipse([cx + x - s, cy + y - s, cx + x + s, cy + y + s], outline=B)


class Town:
    """The picture. draw() takes the shell's facts in a dict, so it's easy to test."""

    def __init__(self):
        self.boxes = []                 # [(box, index into KINDS)] from the last drawing

    def _street(self, img, d, W, top, bottom, sel, s, ghost):
        """The small-panel town: a stretch of road with the chosen door in the middle."""
        d.rectangle([0, top - 1, W, bottom], fill=B)
        cap = bottom - 15
        road = cap - 15
        rnd = random.Random(11)
        for _ in range(W * (road - top) // 330):
            d.point((rnd.randrange(W), rnd.randrange(top, max(top + 1, road - 30))), fill=Wt)
        self.L = {"left": W // 3, "top": top}
        at = ONE_STREET.index(sel)
        self.boxes = []
        for k in range(-3, 4):
            cx = W // 2 + k * 56
            i = ONE_STREET[(at + k) % len(ONE_STREET)]
            if -24 < cx < W + 24:
                kind, label = PLACES[i]
                BUILD[kind](img, d, cx, road, s)
                w = int(d.textlength(label, font=F12B)) // 2
                d.rectangle([cx - w - 3, road + 1, cx + w + 2, road + 13], fill=Wt if k == 0 else B)
                d.text((cx, road + 1), label, font=F12B if k == 0 else F12, fill=B if k == 0 else Wt, anchor="ma")
                self.boxes.append(((cx - 26, road - 60, cx + 26, road + 14), i))
        d.line([0, road, W, road], fill=Wt)
        if road - top > 84:
            gfx.big_text(img, (6, top + 2), clock.hhmm(), scale=2, anchor="la", invert=True)
            draw_moon(d, W - 18, top + 14, 9, s.get("moon", moon_phase()))
        if ghost and road - HEIGHT[PLACES[sel][0]] - 22 >= top:
            ghost(W // 2 - 8, road - HEIGHT[PLACES[sel][0]] - 22)
        d.rectangle([0, cap, W, bottom], fill=Wt)
        d.text((4, cap + 1), s.get("says", {}).get(KINDS[sel], ("", ""))[1][: (W - 8) // 6], font=F12, fill=B)

    def draw(self, img, d, W, top, bottom, sel, s, ghost=None, focused=True):
        if not fits((W, bottom + 14)):
            return self._street(img, d, W, top, bottom, sel, s, ghost)
        L = layout(W, top, bottom)
        self.L = L
        cap, street, terrace, left = L["cap"], L["street"], L["terrace"], L["left"]
        d.rectangle([0, top - 1, W, bottom], fill=B)
        # sky
        rnd = random.Random(11)
        cloudy = s.get("sky") in ("cloud", "rain", "fog")
        for _ in range(W * (terrace - top) // (900 if cloudy else 330)):
            d.point((rnd.randrange(W), rnd.randrange(top + 2, terrace)), fill=Wt)
        for _ in range(0 if cloudy else W // 45):
            x, y = rnd.randrange(left, W - 4), rnd.randrange(top + 4, terrace - 50)
            d.line([x - 2, y, x + 2, y], fill=Wt)
            d.line([x, y - 2, x, y + 2], fill=Wt)
        mx = W - 34
        draw_moon(d, mx, top + 24, 13, s.get("moon", moon_phase()))
        if cloudy:
            for bx, by, bw in ((mx - 34, top + 28, 44), (left + 24, top + 20, 36)):
                d.rounded_rectangle([bx, by, bx + bw, by + 6], 3, fill=Wt)
                d.ellipse([bx + 8, by - 6, bx + 22, by + 6], fill=Wt)
                d.ellipse([bx + 18, by - 9, bx + 34, by + 6], fill=Wt)
        self._far_city(img, d, W, L)
        # the hill the upper town stands on
        d.polygon([(left - 34, street), (left - 12, terrace + 6), (left, terrace), (W, terrace), (W, street)], fill=B)
        d.line([(left - 34, street - 6), (left - 12, terrace + 6), (left, terrace), (W, terrace)], fill=Wt)
        px = img.load()
        for y in range(terrace + 16, terrace + 24):
            for x in range(left - 20, W):
                if (x * 7 + y * 13) % 23 == 0:
                    px[x, y] = Wt
        # the clock, hung in the sky
        gfx.big_text(img, (8, top + 6), clock.hhmm(), scale=3, anchor="la", invert=True)
        d.text((10, top + 54), (time.strftime("%a %d %b").upper() + (" " + clock.ampm() if clock.ampm() else "")),
               font=F14B, fill=Wt)
        # the street and the sea
        d.line([0, street, W, street], fill=Wt)
        d.rectangle([0, street + 1, W, cap - 1], fill=B)
        tide = max(0.0, min(1.0, s.get("tide", 0.5)))
        sea = cap - 3 - round(5 * tide)
        for y in range(sea, cap):
            for x in range(0, W):
                if (x + (y - sea) * 5 + int(3 * math.sin((x + y * 9) / 9))) % (9 - min(5, y - sea)) < 3 and \
                        (y - sea) % 2 == 0:
                    px[x, y] = Wt
        mid = W / len(LOWER)
        kana.sign(d, round(mid) - 7, street - 98, "ゴースト", Wt, B, inverse=True)
        kana.sign(d, round(mid * 2) - 5, street - 102, "シグナル", Wt, B)
        if s.get("fix"):
            beam(img, *L["pos"]["navigator"])
        # everyone's doors
        self.boxes = []
        for i, (kind, label) in enumerate(PLACES):
            cx, base = L["pos"][kind]
            BUILD[kind](img, d, cx, base, s)
        for i, (kind, label) in enumerate(PLACES):
            cx, base = L["pos"][kind]
            on = i == sel
            tw = int(d.textlength(label, font=F12B if on else F12))
            if on:
                d.rectangle([cx - tw // 2 - 3, base + 1, cx + tw // 2 + 2, base + 14], fill=Wt)
                d.text((cx, base + 2), label, font=F12B, fill=B, anchor="ma")
            else:
                d.rectangle([cx - tw // 2 - 1, base + 2, cx + tw // 2 + 1, base + 13], fill=B)
                d.text((cx, base + 2), label, font=F12, fill=Wt, anchor="ma")
            self.boxes.append(((cx - 24, base - HEIGHT[kind], cx + 24, base + 15), i))
        if s.get("sky") == "rain":
            rnd = random.Random(int(time.time() // 60))
            for _ in range(W * (cap - top) // 700):
                x, y = rnd.randrange(W), rnd.randrange(top + 70, street - 4)
                d.line([x, y, x - 1, y + 4], fill=Wt if img.getpixel((x, y)) == B else B)
        self._pointer(img, d, L, sel, ghost)
        self._caption(d, W, cap, bottom, sel, s)

    def _far_city(self, img, d, W, L):
        """Blocks across the bay, half lost in the dark."""
        rnd = random.Random(5)
        px = img.load()
        x, base = 0, L["street"] - 1
        while x < L["left"] + 6:
            w, h = rnd.randrange(9, 19), rnd.randrange(58, 98)
            y0 = base - h
            for xx in range(x, min(x + w, L["left"] + 6)):
                for yy in range(y0, base):
                    if yy > L["terrace"] + 6 and xx > L["left"] - 26:
                        continue
                    edge = yy == y0 or xx == x
                    if edge and (xx + yy) % 2 == 0 or (xx - x) % 4 == 2 and (yy - y0) % 6 == 3 and rnd.random() < 0.5:
                        px[xx, yy] = Wt
            if rnd.random() < 0.4:
                d.line([x + w // 2, y0 - 7, x + w // 2, y0], fill=Wt)
            x += w + 1

    def _pointer(self, img, d, L, sel, ghost):
        """Ghostie, over the building you're on."""
        kind = KINDS[sel]
        cx, base = L["pos"][kind]
        gy = base - HEIGHT[kind] - 23
        lo = L["top"] + (1 if kind in dict(UPPER) else 30)
        gy = max(lo, gy)
        self.ghost_at = (cx - 8, gy)
        if ghost:
            d.ellipse([cx - 12, gy - 2, cx + 12, gy + 22], fill=B)
            ghost(cx - 8, gy)

    def _caption(self, d, W, cap, bottom, sel, s):
        d.rectangle([0, cap, W, bottom], fill=Wt)
        d.line([0, cap + 1, W, cap + 1], fill=B)
        title, line = s.get("says", {}).get(KINDS[sel], (PLACES[sel][1], ""))
        d.rectangle([4, cap + 4, 10 + int(d.textlength(title, font=F12B)), cap + 16], fill=B)
        d.text((7, cap + 4), title, font=F12B, fill=Wt)
        d.text((W - 5, cap + 4), "enter: go in", font=F12, fill=B, anchor="ra")
        d.text((7, cap + 17), line[: (W - 14) // 6], font=F12, fill=B)


def bubble(d, box, lines):
    """What Ghostie says, in the sky beside the clock."""
    x0, y0, x1, y1 = box
    d.rounded_rectangle([x0, y0, x1, y1], 5, fill=Wt)
    d.polygon([(x0 + 14, y1), (x0 + 24, y1), (x0 + 12, y1 + 7)], fill=Wt)
    for i, t in enumerate(lines[:3]):
        d.text((x0 + 7, y0 + 3 + i * 13), t, font=F12B if i == 0 else F12, fill=B)


# ============================================================================================================
# What's true tonight, gathered from the rest of the shell
def _tide(svc):
    """How high the water is between today's lowest and highest, 0..1, or None."""
    curve = svc.cache.get("curve") or []
    try:
        vals = [float(p["v"]) for p in curve]
        lt = time.localtime()
        now = time.strftime("%Y-%m-%d", lt)
        i = (lt.tm_hour * 60 + lt.tm_min) / 30
        if len(vals) < 2 or not curve[0]["t"].startswith(now):
            return None
        a = min(len(vals) - 2, int(i))
        v = vals[a] + (vals[a + 1] - vals[a]) * min(1, i - a)
        return (v - min(vals)) / ((max(vals) - min(vals)) or 1)
    except (KeyError, ValueError, TypeError):
        return None


def _open_book():
    """(title, "43%") of the book you're in the middle of, or ("", "")."""
    from .reader import last_book
    return last_book()


def sky_of(forecast):
    f = (forecast or "").lower()
    for word, sky in (("rain", "rain"), ("shower", "rain"), ("drizzle", "rain"), ("storm", "rain"), ("snow", "rain"),
                      ("fog", "fog"), ("cloud", "cloud"), ("overcast", "cloud")):
        if word in f and not f.startswith(("partly", "mostly sunny", "mostly clear", "a slight", "slight")):
            return sky
    return "clear"


def _fact(find, otherwise):
    """One of the things below, or what to say if it can't be had. Home stands, whatever's wrong with the rest."""
    try:
        return find()
    except Exception:  # noqa: BLE001
        log.debug("a fact", exc_info=True)
        return otherwise


def facts(shell):
    from . import airwaves
    from .apps import NotesApp
    from .tides import Service
    from ..club.collection import collection
    out, says = {}, {}
    info = shell.info
    todos = _fact(NotesApp.open_todos, 0)
    link = _fact(airwaves.quick, None)
    out["wifi"] = link["bars"] if link else (4 if info.ip else 0)
    svc = Service.shared(shell.cfg)
    tide = _fact(lambda: _tide(svc), None)
    out["tide"] = tide if tide is not None else 0.5
    out["sky"] = _fact(lambda: sky_of((svc.cache.get("periods") or [{}])[0].get("shortForecast")), "clear")
    out["cpu"], out["todos"] = info.cpu, todos
    out["dbm"] = link["dbm"] if link else None
    senses = shell.senses
    air, gps = senses.air, senses.gps
    out["humidity"] = air.h if air.fresh else None
    out["fix"] = gps.fresh()
    try:
        col = collection()
        out["pack"] = col.data["signal"] >= 100
        out["signal"] = col.data["signal"]
        says["deadair"] = ("The arcade", f"{col.data['signal']} Signal. {len(col.distinct())} cards. "
                                         "Duels, packs and The Sixth Light.")
    except Exception:  # noqa: BLE001  the town stands whatever the game's doing
        says["deadair"] = ("The arcade", "Duels, packs and The Sixth Light.")
    says["ghostie"] = ("Ghostie's house", " ".join(shell.pet.lines() or [f"Feeling {shell.pet.mood()}."]))
    says["terminal"] = ("The server block", f"A shell on this Pi. Up {info.uptime()}, CPU {info.cpu * 100:.0f}%.")
    says["notes"] = ("The print shop", f"{todos} to-do{'s' if todos != 1 else ''} still lit." if todos
                     else "Notes, and nothing to do. Odd.")
    says["files"] = ("The warehouse", "Everything on the card, in folders.")
    says["web"] = ("The net cafe", f"Online as {info.ip}." if info.ip else "Offline. The barista shrugs.")
    says["apps"] = ("The market", "Everything else: feeds, timer, bench, programs.")
    says["tides"] = ("The pier", _fact(svc.summary, "") or "Tides and weather. Tell it where you are.")
    book, out["book"] = _fact(_open_book, ("", ""))
    says["reader"] = ("The library", f"{book}, {out['book']} in." if book else "Books, turned by key, wheel or tilt." if senses.motion_label
                      else "Your books.")
    says["settings"] = ("The power station", f"Settings. {info.temp:.0f}C inside." if info.temp is not None
                        else "Settings.")
    says["airwaves"] = ("The mast", f"{link['ssid']}, {link['dbm']} dBm." if link and link.get("ssid")
                        else f"Signal {link['dbm']} dBm." if link else "Wi-Fi tools: who's on the air.")
    says["sensors"] = ("The observatory", f"{air.h:.0f}% humidity, {air.t:.1f}C, dew point {air.dew:.0f}C."
                       if air.fresh else "No sensors yet. Go in for the wiring.")
    f = gps.fix
    says["navigator"] = ("The lighthouse", {"fix": f"Fix on {f.used} satellites. {abs(f.lat):.4f}, {abs(f.lon):.4f}.",
                                            "talking": f"GPS is awake, {len(f.sats)} satellites in view. No fix yet.",
                                            "off": "GPS is off.",
                                            "looking": "No GPS yet. Go in to plug one in, or take the demo walk."
                                            }[gps.state()])
    if senses.demo or gps.want == "demo":
        says["navigator"] = ("The lighthouse", "Demo walk around Port Signal. Nobody's really out there.")
    out["says"] = says
    return out


if __name__ == "__main__":                              # python3 -m ghostink.shell.town out.png
    import sys
    im = Image.new("1", (400, 300), Wt)
    Town().draw(im, ImageDraw.Draw(im), 400, 18, 286, FIRST, {"wifi": 3, "fix": True, "cpu": 0.4, "todos": 3})
    im.save(sys.argv[1])
