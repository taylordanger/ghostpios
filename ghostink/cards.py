"""Full-screen cards drawn straight to the panel (no X involved):
the wizard's test card and the card left behind when ghostink stops."""

import socket
import time

from PIL import Image, ImageDraw, ImageFont

FONT_PATHS = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
]


def font(size):
    for path in FONT_PATHS:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # Pillow < 10.1
        return ImageFont.load_default()


def fit_font(draw, text, max_w, start):
    size = start
    while size > 8:
        f = font(size)
        if draw.textlength(text, font=f) <= max_w:
            return f
        size -= 1
    return font(8)


def card(size, title, lines, inverted_title=True):
    """White card, black title bar, a few lines of text, scaled to the panel."""
    w, h = size
    img = Image.new("L", size, 255)
    d = ImageDraw.Draw(img)
    pad = max(3, w // 40)
    bar_h = max(16, h // 4)
    title_font = fit_font(d, title, w - 2 * pad, int(bar_h * 0.7))
    if inverted_title:
        d.rectangle([0, 0, w, bar_h], fill=0)
    d.text((pad, bar_h // 2), title, font=title_font, fill=255 if inverted_title else 0, anchor="lm")
    body_h = h - bar_h - pad
    n = max(1, len(lines))
    line_h = max(9, min(body_h // n, h // 7))
    y = bar_h + pad
    for line in lines:
        f = fit_font(d, line, w - 2 * pad, int(line_h * 0.8))
        d.text((pad, y), line, font=f, fill=0)
        y += line_h
    d.rectangle([0, 0, w - 1, h - 1], outline=0)
    return img


def test_card(size, panel_label, port):
    host = socket.gethostname()
    return card(size, "IT WORKS", [
        panel_label,
        f"{size[0]} x {size[1]}",
        f"http://{host}.local:{port}",
        "click 'Use this panel'",
    ])


def exit_card(size):
    return card(size, "ghostink", ["stopped", time.strftime("%a %d %b  %H:%M")], inverted_title=False)
