"""Handheld home screen with a paged app list and a static After Hours portrait."""

import time

from PIL import Image

from . import afterhours, clock, gfx, kana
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
# Nine-bit rows for the etched symbol on each chip.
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


def chip(d, x, y, kind, ink):
    """A 19 by 19 pin package. Invert all the traces together on selection."""
    for pin in range(5, 15, 3):
        for start, end in ((0, 2), (16, 18)):
            d.line((x + pin, y + start, x + pin, y + end), fill=ink)
            d.line((x + start, y + pin, x + end, y + pin), fill=ink)
    d.line([(x + 2, y + 5), (x + 5, y + 2), (x + 16, y + 2), (x + 16, y + 16),
            (x + 2, y + 16), (x + 2, y + 5)], fill=ink)
    for row, bits in enumerate(GLYPHS[kind]):
        for col in range(9):
            if bits & (1 << (8 - col)):
                d.point((x + 5 + col, y + 5 + row), fill=ink)


def capacity(height):
    return max(1, min(8, (height - (74 if height >= 210 else 24)) // 20))


def move(index, key, count, total):
    if key in ("up", "down"):
        return (index + (1 if key == "down" else -1)) % total
    pages = (total + count - 1) // count
    page = (index // count + (1 if key == "right" else -1)) % pages
    return min(page * count + index % count, total - 1)


def backdrop(img, d, box):
    """Crop around the face. Only enlarge in whole pixels on larger panels."""
    x, y, right, bottom = box
    w, h = right - x, bottom - y
    art = afterhours.picture("first_contact")
    scale = max(1, min(w // 200, h // 170))
    if scale > 1:
        art = art.resize((art.width * scale, art.height * scale), Image.NEAREST)
    top = max(0, 80 * scale - h // 3)
    edge = art.width - max(0, 124 - w) // 2
    img.paste(art.crop((edge - w, top, edge, top + h)), (x, y))
    # Camera brackets around the floating Ghostie, clear of the face on narrow panels.
    if w >= 234 * scale and h >= 197 * scale:
        cx, cy = right - 188 * scale, y + 46 * scale - top
        for dx in (-1, 1):
            for dy in (-1, 1):
                u, v = cx + dx * 33 * scale, cy + dy * 28 * scale
                d.line((u - dx * 8, v, u, v, u, v - dy * 8), fill=Wt)
        if cy - 28 * scale - y >= 15:
            d.text((cx, cy - 28 * scale - 14), "GHOST 01", font=gfx.F12B, fill=Wt, anchor="ma")
    # Cut the leading edge like the diagonal stripe on a cartridge.
    d.polygon([(x, y), (x + 19, y), (x, y + h - 1)], fill=B)
    d.line((x + 21, y, x + 2, y + h - 1), fill=Wt)
    d.line((x + 18, y, x, y + h - 18), fill=Wt, width=2)


def draw(img, d, top, bottom, entries, selected, lines):
    width, height = img.width, bottom - top
    count = capacity(height)
    page = selected // count
    pages = (len(entries) + count - 1) // count
    wide = width >= 340
    rail = 160 if wide else 112
    d.rectangle((0, top - 1, width, bottom - 1), fill=B)
    if width - rail >= 50:
        backdrop(img, d, (rail, top, width, bottom))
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
            d.text((rail - 17, mid), f"{index + 1:02}", font=gfx.F12, fill=ink, anchor="rm")
        icons.append(((3, y, rail - 4, y + pitch - 1), index))
        y += pitch
    y = bottom - 17
    d.line((5, y - 2, rail - 7, y - 2), fill=Wt)
    d.text((rail // 2, y + 1), f"<  {page + 1} / {pages}  >", anchor="ma", font=gfx.F12B, fill=Wt)
    hits = {"icons": icons, "launcher_pages": [((4, y, rail // 2, bottom - 1), "left"),
                                              ((rail // 2 + 1, y, rail, bottom - 1), "right")]}
    if width >= 360 and height >= 210 and not lines:
        x = rail + 21
        y = bottom - 24
        d.rectangle((x - 3, y - 3, width - 1, bottom - 1), fill=B)
        gfx.slashes(d, x, y + 4, 12, n=2, w=4, gap=3, ink=Wt)
        d.text((x + 30, y + 3), "ENTER OPEN", font=gfx.F12B, fill=Wt)
        d.text((width - 12, y + 3), "F1 MENU", font=gfx.F12B, anchor="ra", fill=Wt)
        hits["open"] = (x, y, x + 94, bottom - 1)
        hits["menu"] = (width - 67, y, width - 1, bottom - 1)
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
