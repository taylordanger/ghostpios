"""Handheld home screen: a paged app list whose rows carry live readings, and an
After Hours portrait that changes with the weather and the hour, never while you
move through the list."""

import time

from PIL import Image

from . import clock, deck, gfx, kana
from .deck import chip
from .gfx import B, Wt

DIGITS = {
    "0": (14, 17, 19, 21, 25, 17, 14), "1": (4, 12, 4, 4, 4, 4, 14),
    "2": (14, 17, 1, 2, 4, 8, 31), "3": (30, 1, 1, 14, 1, 1, 30),
    "4": (2, 6, 10, 18, 31, 2, 2), "5": (31, 16, 16, 30, 1, 1, 30),
    "6": (14, 16, 16, 30, 17, 17, 14), "7": (31, 1, 2, 4, 8, 8, 8),
    "8": (14, 17, 17, 14, 17, 17, 14), "9": (14, 17, 17, 15, 1, 1, 14),
    ":": (0, 1, 1, 0, 1, 1, 0),
}


def digits(d, x, y, scale):
    for ch in clock.hhmm():
        width = 1 if ch == ":" else 5
        for row, bits in enumerate(DIGITS[ch]):
            for col in range(width):
                if bits & (1 << (width - col - 1)):
                    u, v = x + col * scale, y + row * scale
                    d.rectangle((u, v, u + scale - 1, v + scale - 1), fill=Wt)
        x += (width + 1) * scale


# First screen follows the icon grid. Keep all five additional town destinations.
EXTRAS = [("deadair", "Dead Air"), ("navigator", "GPS map"), ("airwaves", "Airwaves"),
          ("sensors", "Sensors"), ("tides", "Tides")]


def capacity(height):
    return max(1, min(8, (height - (74 if height >= 210 else 24)) // 20))


def move(index, key, count, total):
    if key in ("up", "down"):
        return (index + (1 if key == "down" else -1)) % total
    pages = (total + count - 1) // count
    page = (index // count + (1 if key == "right" else -1)) % pages
    return min(page * count + index % count, total - 1)


SCENES = ("first_contact", "midnight_matinee", "rain_check", "whale_frequency")


def scene(want, sky, hour):
    """Which portrait: the one asked for, or whichever suits outside."""
    if want in SCENES:
        return want
    if sky == "rain":
        return "rain_check"
    return "midnight_matinee" if hour >= 23 or hour < 5 else "whale_frequency" if 17 <= hour < 20 else "first_contact"


def readings(shell, s):
    """{kind: a few characters for its row} from town.facts()."""
    info, senses = shell.info, shell.senses
    out = {"files": f"{(info.disk[1] - info.disk[0]) / 2 ** 30:.0f}G"}
    if s["todos"]:
        out["notes"] = f"{s['todos']} DUE"
    if info.temp is not None:
        out["settings"] = f"{info.temp:.0f}C"
    if s.get("signal") is not None:
        out["deadair"] = str(s["signal"]) if s["signal"] < 10000 else f"{s['signal'] // 1000}k"
    if s.get("book"):
        out["reader"] = s["book"]
    if s.get("dbm") is not None:
        out["airwaves"] = str(s["dbm"])
    if s["humidity"] is not None:
        out["sensors"] = f"{s['humidity']:.0f}%"
    out["navigator"] = {"fix": "FIX", "talking": "..."}.get(senses.gps.state(), "")
    out["ghostie"] = {"hungry": "FEED", "sad": "PET"}.get(shell.pet.mood(), "")
    out["tides"] = s.get("tide_way", "")
    on, linked = shell.tooth or (None, 0)
    out["bluetooth"] = "" if on is None else "OFF" if not on else f"{linked} ON" if linked else "ON"
    return out


def backdrop(img, d, box, name="first_contact", mood=""):
    """Crop around the face. Only enlarge in whole pixels on larger panels."""
    x, y, right, bottom = box
    w, h = right - x, bottom - y
    art = deck.picture(name)
    scale = max(1, min(w // 200, h // 170))
    if scale > 1:
        art = art.resize((art.width * scale, art.height * scale), Image.NEAREST)
    (fx, fy), (gx, gy) = deck.FACES[name]
    top = max(0, min(art.height - h, (fy + 2) * scale - h // 3))
    if name == "first_contact":
        edge = art.width - max(0, 124 - w) // 2                   # she reaches in from the right
    else:
        mid = (fx + gx) // 2 if w >= 200 * scale else fx          # both of them, or just her
        edge = max(min(w, art.width), min(art.width, mid * scale + w // 2 - 8))
    d.rectangle((x, y, right - 1, bottom - 1), fill=B)
    pic = art.crop((max(0, edge - w), top, edge, min(art.height, top + h)))
    img.paste(pic, (right - pic.width, y))
    # The scanner has Ghostie, clear of the face on narrow panels.
    if w >= 234 * scale and h >= 197 * scale:
        cx, cy = right - edge + gx * scale, y + gy * scale - top
        r = 29 * scale
        deck.reticle(d, cx, cy, r)
        tag = f"GHOST {SCENES.index(name) + 1:02} {mood.upper()}".strip()
        half = int(d.textlength(tag, font=gfx.F12B)) // 2
        ty = cy - r - 15 if cy - r - 15 >= y else cy + r + 6
        tx = max(x + 24 + half, min(right - 22 - half, cx))
        if name != "first_contact" or ty > cy:                     # busier skies: give the words some black
            d.rectangle((tx - half - 2, ty, tx + half + 2, ty + 12), fill=B)
        d.text((tx, ty), tag, font=gfx.F12B, fill=Wt, anchor="ma")
        # The rail on the right is the day: midnight at the top, and where it's got to.
        d.rectangle((right - 17, y, right, bottom), fill=B)
        t = time.localtime()
        deck.ruler(d, right - 3, y + 6, bottom - 42, (t.tm_hour * 60 + t.tm_min) / 1440, left=False)
        d.line((right - 18, y, right - 18, bottom), fill=Wt)
    # Cut the leading edge like the diagonal stripe on a cartridge.
    d.polygon([(x, y), (x + 19, y), (x, y + h - 1)], fill=B)
    d.line((x + 21, y, x + 2, y + h - 1), fill=Wt)
    d.line((x + 18, y, x, y + h - 18), fill=Wt, width=2)


def draw(img, d, top, bottom, entries, selected, lines, art="first_contact", live=None, says="", mood=""):
    """`live` is {kind: reading} for the rows; `says` is a line about the selected one."""
    live = live or {}
    width, height = img.width, bottom - top
    count = capacity(height)
    page = selected // count
    pages = (len(entries) + count - 1) // count
    wide = width >= 340
    rail = 160 if wide else 112
    d.rectangle((0, top - 1, width, bottom - 1), fill=B)
    if width - rail >= 50:
        backdrop(img, d, (rail, top, width, bottom), art, mood)
    y = top + 3
    if height >= 210:
        digits(d, 10, y + 1, 4 if wide else 3)
        date = time.strftime("%a %d %b").upper()
        d.text((10, y + 32), date, font=gfx.F12B, fill=Wt)
        if wide:
            kana.draw(d, 112, y + 34, "シグナル", Wt)
            gfx.slashes(d, 118, y + 2, 10, n=4, gap=3, ink=Wt)
        if clock.ampm():
            d.text((119 if wide else 88, y + 16), clock.ampm(), font=gfx.F12B, fill=Wt)
        y += 50
    pitch = (bottom - y - 20) // count
    icons = []
    for row, (kind, name) in enumerate(entries[page * count:(page + 1) * count]):
        index = page * count + row
        mid = y + (pitch - 1) // 2
        on = index == selected
        ink = B if on else Wt
        if on:
            d.polygon([(4, y), (rail, y), (rail - 9, y + pitch - 2), (4, y + pitch - 2)], fill=Wt)
            gfx.sprite(img, gfx.CURSOR, 8, mid - 4, scale=1)
        chip(d, 17, mid - 9, kind, ink)
        font = gfx.F16B if wide else gfx.F12B
        d.text((42, mid), name.upper(), font=font, fill=ink, anchor="lm")
        if wide:
            d.text((rail - 14, mid), live.get(kind, ""), font=gfx.F12B, fill=ink, anchor="rm")
        icons.append(((3, y, rail - 4, y + pitch - 1), index))
        y += pitch
    y = bottom - 17
    d.line((5, y - 2, rail - 7, y - 2), fill=Wt)
    d.text((rail // 2, y + 1), f"<  {page + 1} / {pages}  >", anchor="ma", font=gfx.F12B, fill=Wt)
    hits = {"icons": icons, "launcher_pages": [((4, y, rail // 2, bottom - 1), "left"),
                                              ((rail // 2 + 1, y, rail, bottom - 1), "right")]}
    if width >= 360 and height >= 210 and not lines:
        x = rail + 10
        y = bottom - 34
        d.rectangle((rail + 2, y, width - 1, bottom - 1), fill=B)
        d.line((rail + 2, y, width - 1, y), fill=Wt)
        gfx.slashes(d, x, y + 6, 10, n=2, w=4, gap=3, ink=Wt)
        text = gfx.wrap(says or "Enter opens it. F1 for the menu.", width - x - 36)[:2]
        for i, t in enumerate(text):
            d.text((x + 28, y + 4 + i * 13), t, font=gfx.F12, fill=Wt)
        hits["open"] = (rail + 2, y, width - 1, bottom - 1)
    if lines:
        lines = lines[:3]
        w = min(width - 8, max(140, int(max(d.textlength(t, font=gfx.F12B) for t in lines)) + 18))
        x = width - w - 5
        y = bottom - 18 - len(lines) * 13
        gfx.rpg_box(d, (x, y, width - 5, bottom - 4), shadow=False)
        for i, line in enumerate(lines):
            d.text((x + 8, y + 7 + i * 13), gfx.fit_text(d, line, gfx.F12, w - 16), font=gfx.F12, fill=B)
        hits["message"] = (x, y, width - 5, bottom - 4)
    return hits
