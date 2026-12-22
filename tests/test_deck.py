"""The look every screen shares: one frame, black machines, white paper.

What an app gets is most of the panel; what's meant to stay as drawn (faces,
card art, QR codes) does when a screen is turned over; the parts bay can be
walked with four arrows or with two buttons; hosts step aside for long lists;
the portrait follows the weather and the hour; and going from home into the
machine's own screens doesn't cost a full flash.

Run: python3 tests/test_deck.py
"""

import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["HOME"] = tempfile.mkdtemp(prefix="deck-")

from PIL import Image, ImageChops  # noqa: E402

from ghostink import config as configmod  # noqa: E402
from ghostink.shell import deck, launcher  # noqa: E402
from ghostink.shell.apps import APP_TYPES  # noqa: E402
from ghostink.shell.keys import DeviceEvent, KeyEvent  # noqa: E402
from ghostink.shell.ui import Shell  # noqa: E402

ok = True


def check(what, cond):
    global ok
    print(("ok   " if cond else "FAIL ") + what)
    ok = ok and bool(cond)


def shell(size=(400, 300), **kw):
    return Shell(configmod.Config(**{"panel": "mock", "inbox": "off", "timezone": "off", "senses": "off", **kw}), size)


def key(sh, *names):
    for n in names:
        sh.handle(KeyEvent(30, n, n if len(n) == 1 else None))


def black(im, box=None):
    im = (im.crop(box) if box else im).convert("L")
    return im.histogram()[0] / (im.width * im.height)


# --- the frame ---------------------------------------------------------------------------------------------------------
for size, least in (((400, 300), 0.80), ((264, 176), 0.66), ((250, 122), 0.55), ((800, 480), 0.85)):
    sh = shell(size)
    sh.open_app("notes")
    sh.render()
    x0, y0, x1, y1 = sh.hits["panes"][0]["content"]
    share = (x1 - x0) * (y1 - y0) / (size[0] * size[1])
    check(f"{size[0]}x{size[1]}: an app gets {share:.0%} of the panel", share >= least)
    check("...and a program's window is told the same size", sh.content_size() == (x1 - x0, y1 - y0))
    sh.stop()

sh = shell()
sh.open_app("notes")
sh.render()
page = (12, 60, 388, 270)
check("notes are paper", black(sh.img, page) < 0.05)
for kind in ("terminal", "files", "apps", "stats", "ghostie"):
    sh.open_app(kind)
    sh.render()
    check(f"{kind} is the machine: black", black(sh.img, page) > 0.55)
    if len(sh.apps) > 4:
        sh.close_active()
sh.stop()
sh = shell(terminal="paper")
sh.open_app("terminal")
sh.render()
check("terminal = paper turns it back", black(sh.img, page) < 0.2)
sh.open_app("files")
key(sh, "esc")
check("Esc still closes", [a.kind for a in sh.apps] == ["terminal"])
sh.open_app("notes")
sh.split, sh.other = True, 0
sh.render()
panes = sh.hits["panes"]
check("side by side: two windows, each with its own [x]", len(panes) == 2 and panes[0]["close"] != panes[1]["close"])
sh._click(panes[1]["close"][0] + 3, panes[1]["close"][1] + 3, "left")
check("...that closes the one it's on", len(sh.apps) == 1)
sh.split = False
sh.render()
sh._click(sh.hits["close"][0] + 5, 5, "left")
check("on its own: [x] in the top bar", not sh.apps)
sh.stop()

# --- turned over, except what's kept -----------------------------------------------------------------------------------
sheet = Image.new("1", (100, 60), 1)
sheet.paste(0, (10, 10, 20, 20))                    # ink
photo = Image.effect_noise((30, 30), 90).convert("1")
sheet.paste(photo, (50, 10))
deck._kept.clear()
deck.keep((50, 10, 79, 39))
out, at = deck._turn_over(sheet, (0, 0, 99, 59))
deck._kept.clear()
check("ink turns white on black", out.getpixel((15, 15)) and not out.getpixel((5, 5)))
check("a kept picture doesn't change", ImageChops.logical_xor(out.crop((50, 10, 80, 40)), photo).getbbox() is None)
sh = shell(senses="demo")
a = sh.open_app("airwaves")
a.code, a.tab = ("lunch-tin-camp", "WIFI:T:WPA;S:lunch-tin-camp;P:not-a-password;;", time.monotonic()), 4
sh.render()
try:
    import cv2
    import numpy as np
    big = np.array(sh.img.convert("L").resize((1600, 1200), Image.NEAREST))
    check("a QR code on a dark screen still scans", cv2.QRCodeDetector().detectAndDecode(big)[0] == a.code[1])
except ImportError:
    print("     (no OpenCV here: QR code not read back)")
sh.stop()

# --- the parts bay -----------------------------------------------------------------------------------------------------
sh = shell()
apps = sh.open_app("apps")
sh.render()
n = len(apps.pickable)
seen, todo = {0}, [0]
while todo:
    at = todo.pop()
    for k in ("left", "right", "up", "down", "tab"):
        apps.sel = at
        key(sh, k)
        if apps.sel not in seen:
            seen.add(apps.sel)
            todo.append(apps.sel)
check(f"the arrows reach all {n} cards", seen == set(range(n)))
hidden = []
for p in range(n):
    apps.sel = p
    sh.render()
    if apps.middle_of(p) is None:
        hidden.append(p)
check("the chosen card is always on the page", not hidden)
check("everything GhostPiOS ships has its own symbol and a line about it", all(
    row[2] in deck.GLYPHS and row[2] in apps.ABOUT for row in apps.rows if row[1] == "app"))
apps.sel = 0
sh.render()
x0, y0 = sh.hits["panes"][0]["content"][:2]
mx, my = apps.middle_of(4)
sh._click(x0 + mx, y0 + my, "left")
picked = apps.sel == 4 and sh.apps[sh.active] is apps
sh._click(x0 + mx, y0 + my, "left")
check("click picks a card, click again opens it", picked and sh.apps[sh.active].kind == apps.rows[apps.pickable[4]][2])
sh.stop()
sh = shell(buttons="up:5 down:6 enter:13 esc:19")
apps = sh.open_app("apps")
walked = []
for _ in range(n):
    walked.append(apps.sel)
    key(sh, "down")
check("two buttons and no keyboard: down goes through every card", walked == list(range(n)))
g = sh.open_app("ghostie")
sh.render()
walked = []
for _ in range(4):
    walked.append(g.sel)
    key(sh, "down")
check("...and every one of Ghostie's", walked == [0, 1, 2, 3])
sh.on_device(DeviceEvent("added", "keyboard", "a keyboard"))
check("plug a keyboard in and the arrows are arrows again", not sh.buttons_only())
sh.stop()

# --- company -----------------------------------------------------------------------------------------------------------
check("every host has a picture", all(deck.picture(p).size for p, *_ in deck.HOSTS.values()))
check("...and only apps that exist name one", all(t.host in ("", *deck.HOSTS) for t in APP_TYPES.values()
                                                 if isinstance(t, type) and isinstance(t.host, str)))
sh = shell()
f = sh.open_app("files")
f.entries = ["..", "short.txt"]
sh.render()
there = f.stage_box is not None
f.entries = ["..", "a very long file name that needs the whole width of the panel.txt"]
sh.render()
check("company for a short list; out of the way for a long one", there and f.stage_box is None)
sh.stop()

# --- the portrait ------------------------------------------------------------------------------------------------------
check("rain outside, rain inside", launcher.scene("auto", "rain", 12) == "rain_check")
check("day, dusk, midnight", [launcher.scene("auto", "clear", h) for h in (12, 18, 0)] ==
      ["first_contact", "whale_frequency", "midnight_matinee"])
check("or just the one you like", launcher.scene("first_contact", "rain", 0) == "first_contact")

# --- how much of the panel changes -------------------------------------------------------------------------------------
sh = shell(home_art="first_contact")
sh.render()
home = sh.img
costs = {}
for kind in ("files", "apps", "stats", "terminal"):
    sh.open_app(kind)
    sh.render()
    costs[kind] = ImageChops.logical_xor(home, sh.img).convert("L").histogram()[255] / (400 * 300)
    sh.go_home()
limit = sh.cfg.full_threshold
check(f"home to a dark app is a quick refresh, not a flash ({max(costs.values()):.0%} changes, limit {limit:.0%})",
      max(costs.values()) < limit)
sh.stop()

print("\nALL PASSED" if ok else "\nFAILURES")
sys.exit(0 if ok else 1)
