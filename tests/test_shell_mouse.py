"""Mouse, Apps and Settings in the ghostpios shell, against a simulated panel.

A stand-in raspi-config checks the Settings path. A tiny real X11 program
(an Xlib window that logs what it receives) checks that GUI programs draw
into a shell window and get keys and clicks. Needs Xvfb + python3-xlib.
Frames land in /tmp/ghostink-mouse-test/.
"""

import os
import shutil
import sys
import tempfile
import threading
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

home = tempfile.mkdtemp(prefix="ghosthome-")
os.environ["HOME"] = home
os.environ["SHELL"] = "/bin/bash"
bindir = os.path.join(home, "bin")
os.makedirs(bindir)
os.environ["PATH"] = bindir + os.pathsep + os.environ["PATH"]

for name, does in (("raspi-config", "echo 'RASPI-CONFIG STUB'\nread x\nexit 0"), ("sudo", 'exec "$@"')):      # (sudo wouldn't look in here)
    with open(os.path.join(bindir, name), "w") as fh:
        fh.write(f"#!/bin/sh\n{does}\n")
    os.chmod(os.path.join(bindir, name), 0o755)

XLOG = os.path.join(home, "xclient.log")
XCLIENT = os.path.join(home, "ghostpad.py")
with open(XCLIENT, "w") as fh:
    fh.write('''import sys
from Xlib import X, display
d = display.Display()
s = d.screen()
w = s.root.create_window(0, 0, s.width_in_pixels, s.height_in_pixels, 0, s.root_depth, X.InputOutput,
                         X.CopyFromParent, background_pixel=s.white_pixel,
                         event_mask=X.ExposureMask | X.KeyPressMask | X.ButtonPressMask | X.StructureNotifyMask)
w.set_wm_name("ghostpad")
gc = w.create_gc(foreground=s.black_pixel)
w.map()
log = open(sys.argv[1], "a")
marks = []
def paint():
    w.fill_rectangle(gc, 10, 10, 50, 30)
    for x, y in marks:
        w.fill_rectangle(gc, x - 4, y - 4, 9, 9)
    d.flush()
while True:
    ev = d.next_event()
    if ev.type in (X.Expose, X.ConfigureNotify, X.MapNotify):
        paint()
    elif ev.type == X.KeyPress:
        log.write("key %d\\n" % ev.detail); log.flush()
    elif ev.type == X.ButtonPress:
        log.write("button %d %d %d\\n" % (ev.detail, ev.event_x, ev.event_y)); log.flush()
        marks.append((ev.event_x, ev.event_y)); paint()
''')
appdir = os.path.join(home, ".local", "share", "applications")
os.makedirs(appdir)
with open(os.path.join(appdir, "ghostpad.desktop"), "w") as fh:
    fh.write(f"[Desktop Entry]\nType=Application\nName=Ghost Pad\nExec={sys.executable} {XCLIENT} {XLOG} %F\n")
with open(os.path.join(appdir, "haunttop.desktop"), "w") as fh:
    fh.write("[Desktop Entry]\nType=Application\nName=Haunt Top\nTerminal=true\nExec=sh -c 'echo spooky; read x'\n")

from ghostink import config as configmod  # noqa: E402
from ghostink.mirror import Mirror, decide  # noqa: E402
from ghostink.panels.mock import MockPanel  # noqa: E402
from ghostink.shell import keys as K  # noqa: E402
from ghostink.shell import xapp  # noqa: E402
from ghostink.shell.keys import KeyEvent  # noqa: E402
from ghostink.shell.ui import LAUNCHER, Shell, ShellSource  # noqa: E402

OUT = "/tmp/ghostink-mouse-test"
shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(OUT)

cfg = configmod.Config(timezone="off", inbox="off", panel="mock", mode="shell", sleep_after_s=0, idle_cleanup_s=0)
panel = MockPanel((400, 300), os.path.join(OUT, "panel"), partial_s=0.05, full_s=0.2)
shell = Shell(cfg, (400, 300), version="0.4.0", panel_label='Simulated 4.2"')
shell.start(keyboard=False)
mirror = Mirror(ShellSource(shell), panel, 0, cfg)
shell.mirror = mirror
stop = threading.Event()
threading.Thread(target=mirror.run, args=(stop,), daemon=True).start()
kb = shell.keyboard
ok = True


def wait(s=0.6):
    time.sleep(s)


def snap(name):
    wait(0.4)
    with shell.lock:
        shell.img.save(os.path.join(OUT, f"{name}.png"))


def check(label, cond):
    global ok
    print(("ok  " if cond else "FAIL"), label)
    ok = ok and cond


def point(x, y):
    kb.mouse("abs", dx=x / 400, dy=y / 300)


def click_at(x, y, button="left"):
    point(x, y)
    kb.click(button)
    wait()


def hit(name):
    """Where that is on the screen. (It's not there while the next frame's being drawn.)"""
    for _ in range(100):
        got = shell.hits.get(name)
        if got:
            return got
        time.sleep(0.02)
    return shell.hits[name]


def center(box):
    return (box[0] + box[2]) // 2, (box[1] + box[3]) // 2


def active():
    return shell.apps[shell.active] if shell.apps and shell.view == "apps" else None


wait(1)
icons = dict((i, box) for box, i in hit("icons"))
point(200, 200)
wait()
check("moving the mouse shows the pointer", shell.pointer_on)
click_at(*center(icons[next(i for i, (kind, _) in enumerate(LAUNCHER) if kind == "apps")]))
snap("01-apps")
check("clicking the Apps icon opens Apps", active() and active().kind == "apps")
apps = active()
labels = [r[0] for r in apps.rows]
check("Apps lists the Pi's settings tool", "Settings (raspi-config)" in labels)
check("Apps lists installed programs", "Ghost Pad" in labels and "Haunt Top" in labels)

# Settings: pick its row (one click on the highlighted row opens it).
row = labels.index("Settings (raspi-config)")
apps.sel = apps.pickable.index(row)
shell.dirty()
wait()
content = hit("panes")[0]["content"]
mx, my = apps.middle_of(apps.sel)
click_at(content[0] + mx, content[1] + my)
wait(1)
snap("02-settings")
term = active()
check("Settings runs raspi-config in a window", term and term.kind == "settings")
screen_text = "\n".join(term.screen.display) if term else ""
check("raspi-config's output shows", "RASPI-CONFIG STUB" in screen_text)
kb.press(K.ENTER)                                # the stub exits 0 -> window closes
wait(1.5)
check("the window closes when raspi-config exits", all(a.kind != "settings" for a in shell.apps))

# Ghost Pad: a real X11 program in a shell window.
row = labels.index("Ghost Pad")
apps.sel = apps.pickable.index(row)
shell.dirty()
wait()
content = hit("panes")[0]["content"]
mx, my = apps.middle_of(apps.sel)
click_at(content[0] + mx, content[1] + my)
deadline = time.time() + 10
while time.time() < deadline and not (active() and active().kind == "x" and active().shown is not None):
    time.sleep(0.2)
wait(1)
snap("03-xapp")
x = active()
check("a GUI program opens in a window", x is not None and x.kind == "x")
content = hit("panes")[0]["content"]
px = shell.img.getpixel((content[0] + 30, content[1] + 25))
check("its drawing reaches the shell's frame", px == 0)
kb.type("hi")
wait(1)
click_at(content[0] + 100, content[1] + 50)
wait(1.2)
snap("04-xapp-clicked")
xlog = open(XLOG).read() if os.path.exists(XLOG) else ""
check("keys reach the program (h=43, i=31)", "key 43" in xlog and "key 31" in xlog)
check("clicks reach the program at the right spot", "button 1 100 50" in xlog)
check("what the program draws after a click shows", shell.img.getpixel((content[0] + 100, content[1] + 50)) == 0)
check("typing hides the pointer, the mouse brings it back", shell.pointer_on)
was = x.sharp
shell.handle(KeyEvent(32, "d", "d", ctrl=True, alt=True))       # ctrl+alt+D
wait(1)
check("ctrl+alt+D flips a program window between sharp and dither", x.sharp != was and shell.toast)
shell.toast = None

# Zoomed out: the same window with more in it, and everything still where you click on it
def marked(cx, cy):
    """Is there ink there?"""
    return shell.img.getpixel((cx, cy)) == 0


def press(name, code, **mods):
    shell.handle(KeyEvent(code, name, name if len(name) == 1 else None, **mods))


def logged():
    return open(XLOG).read().splitlines()


view = x.view
check("a program starts at life size, with a screen the size of its window", x.zoom == 100 and x.size == view == shell.content_size())
minus, plus, full = (next(b for b, act in hit("zoom") if abs(center(b)[0] - at) < 9) for at in (
    center(hit("zoom")[2][0])[0], center(hit("zoom")[1][0])[0], center(hit("zoom")[0][0])[0]))
for _ in range(4):
    click_at(*center(minus))
wait(1)
snap("04b-zoomed")
check("- on the bottom line, four times: half size, on a screen twice as big", x.zoom == 50 and x.size == (view[0] * 2, view[1] * 2) and x.view == view)
check("...and the program's been told", x._x().screen().root.get_geometry().width == view[0] * 2 and x.shown.shape == view[::-1])
check("...so what it draws is half the size", marked(content[0] + 15, content[1] + 12) and not marked(content[0] + 45, content[1] + 25))
click_at(content[0] + 200, content[1] + 150)
wait(1)
b, bx, by = map(int, logged()[-1].split()[1:])
check("...and a click lands on what's under the pointer", b == 1 and abs(bx - 400) <= 1 and abs(by - 300) <= 1 and marked(content[0] + 200, content[1] + 150))
click_at(*center(plus))
check("+ goes back in", x.zoom == 57)
press("-", 12, ctrl=True, alt=True)
check("ctrl+alt+- does the same as -", x.zoom == 50)
press("=", 13, ctrl=True, alt=True)
check("...and ctrl+alt+= as +, and neither gets to the program", x.zoom == 57 and not {"key 20", "key 21"} & set(logged()))
press("-", 12, ctrl=True)
wait(0.3)
check("ctrl+- is the program's own", "key 20" in logged() and x.zoom == 57)
point(200, 150)
kb.held.add(29)
kb.mouse("wheel", steps=1)
wait(0.3)
kb.held.clear()
check("ctrl and the wheel gets there with the ctrl", logged()[-2:] and logged()[-2] == "key 37" and logged()[-1].startswith("button 4"))
check("it's remembered", xapp.kept()["ghostpad"]["zoom"] == 57 if "ghostpad" in xapp.kept() else 57 in [v.get("zoom") for v in xapp.kept().values()])
for _ in range(9):
    press("-", 12, ctrl=True, alt=True)
check("there's an end to it, and it says so", x.zoom == xapp.ZOOMS[-1] and shell.toast)
wait(1)
check("...with nothing cut off", x.size[0] <= x.most[0] and x.size[1] <= x.most[1] and abs(x.size[0] / x.size[1] - view[0] / view[1]) < 0.01)
while x.zoom != 50:
    press("=", 13, ctrl=True, alt=True)
shell.toast = None

# the whole panel
click_at(*center(full))
wait(1.2)
shell.toast = None
shell.dirty()
snap("04c-full")
check("FULL: it has every dot of the panel", shell._full_live() and x.view == (400, 300) and x.size == (800, 600) and "tabs" not in shell.hits)
for px, py in ((3, 5), (396, 8), (200, 296)):                          # where the menu, the [x] and the dock would be
    point(200, 100)
    click_at(px, py)
check("...corners and all: a click there's the program's, and nobody else's", x in shell.apps and not shell.menu and shell.view == "apps"
      and [ln.split()[2:] for ln in logged()[-3:]] == [["7", "11"], ["793", "17"], ["401", "593"]])
point(200, 0)
wait()
snap("04d-peek")
check("the pointer against the top edge: there are the bars", shell.peek and "close" in shell.hits and len(hit("zoom")) == 3)
point(200, 200)
wait()
check("...and away again, and they're gone", not shell.peek and "close" not in shell.hits)
press("enter", 28, ctrl=True, alt=True)
wait(1)
check("ctrl+alt+Enter: back in its window", not shell._full_live() and x.view == view and "tabs" in shell.hits)
press("enter", 28, ctrl=True, alt=True)
wait(0.6)
point(200, 0)
wait()
click_at(*center(hit("zoom")[0][0]))
wait(1)
check("...and so does BARS", not shell._full_live() and x.view == view)
check("F11's only for those that know what it is", not x.hides and "key 95" not in logged())
other = shell.open_app("stats")
shell._switch(shell.apps.index(x))
press("s", 31, alt=True)
wait(1.2)
check("side by side with something else: it fits in what there is", shell.split and x.view[0] < 200 and x.shown.shape == x.view[::-1])
press("s", 31, alt=True)
shell._remove(other)
shell._switch(shell.apps.index(x))
wait(1)
check("...and grows back", x.view == view)

# letters and pictures on the same page
from PIL import Image, ImageDraw  # noqa: E402
page = Image.new("L", (381, 254), 255)
d = ImageDraw.Draw(page)
from ghostink.shell.gfx import F12  # noqa: E402
for i in range(9):
    d.text((8, 8 + i * 13), "the quick brown fox jumps over it all", font=F12, fill=70)
pic = np.tile(np.linspace(60, 200, 160).astype(np.uint8), (90, 1))
gray = np.asarray(page).copy()
gray[150:240, 200:360] = pic
from ghostink.shell import picture  # noqa: E402
out = picture.Painter().paint(gray, 160)
check("letters are crisp", (out[:130] == (gray[:130] >= 160)).all())
part = out[158:232, 208:352]
check("...and a picture's in dots, darker where it was darker", (np.diff([part[:, i:i + 36].mean() for i in range(0, 144, 36)]) > 0.1).all())
night = 255 - np.asarray(page)
check("...in the dark as well", (picture.Painter().paint(night, 160) == (night >= 160)).all())

# video: a round thing going across a wall, with the noise there always is
rng = np.random.default_rng(5)
Y, X = np.mgrid[:300, :400]


def film(i, light=1.0):
    wall = 90 + 40 * np.sin(X / 60) + 20 * np.sin(Y / 40)
    ball = np.hypot(X - 60 - i * 14, Y - 150) < 40
    return np.clip(np.where(ball, 215 - (Y - 110) / 2, wall) * light + rng.normal(0, 1.2, X.shape), 0, 255).astype(np.uint8)


p = picture.Painter()
got = []
for i in range(14):
    got.append(p.paint(film(i), 160))
still = np.s_[:80, :]                                                  # nothing goes by up there
crawl = np.mean([(a[still] != b[still]).mean() for a, b in zip(got[6:], got[7:])])
check("in a video, what isn't moving stays put: the dots don't crawl", crawl < 0.04)
check("it knows there's a video on", p.playing)
p.changes = [t - 5 for t in p.changes]
check("...and when it's stopped", not p.playing)
page_only = picture.Painter()
for i in range(8):
    page_only.paint(np.roll(np.asarray(page), i * 13, axis=0), 160)
check("...and that a page being scrolled isn't one", not page_only.playing)
dark = picture.Painter()
for i in range(8):
    out = dark.paint(film(6, 0.3), 160)
check("a dark scene isn't just black: there's a wall, and a ball in front of it", out[still].mean() > 0.15 and out[130:170, 130:158].mean() > out[still].mean() + 0.2)


def watching(paper, i=6):
    """A video in the middle of a page, with a flat black floor to it, and words over that."""
    im = Image.new("L", (400, 300), paper)
    shot = film(i)[:220, 60:340].copy()
    shot[160:] = 12
    im.paste(Image.fromarray(shot), (60, 40))
    d = ImageDraw.Draw(im)
    d.rectangle((20, 8, 48, 24), fill=80)
    for i in range(6):
        d.text((346, 60 + i * 30), "Share", font=F12, fill=255 - paper)
    d.text((80, 230), "words over it", font=F12, fill=250)
    return np.asarray(im)


for paper, name in ((255, "a light page"), (15, "a dark one")):
    p2 = picture.Painter()
    for i in range(5):
        out = p2.paint(watching(paper), 160)
    floor = out[205:258, 200:338]
    check(f"a video on {name}: its flat black floor's all black, right to the edges", not floor.any())
    check("...and so's what's round the video what it was", out[270:296, 100:300].mean() == (paper > 128) and out[60:210, 4:50].mean() == (paper > 128))
    check("...and there's a picture in it", 0.1 < out[44:190, 70:330].mean() < 0.9)
light = picture.Painter().paint(watching(255), 160)
check("a logo's too small to be a picture: it stays solid", not light[9:23, 21:47].any())
check("a page another size doesn't upset it", dark.paint(film(1)[:200, :300], 160).shape == (200, 300))

# ...and what the panel does about it
source = ShellSource(shell)
wait(0.6)
check("nothing on: the panel waits for things to settle, as ever", not source.playing)
x.look, x.painter = xapp.BOTH, p
p.changes = [time.monotonic() + 30] * 5
wait(0.8)
check("a video on: it doesn't", source.playing and shell.playing == (True, False))
partials = 2 * cfg.full_every
check("...and it isn't interrupted for a flash so often", decide(0.2, partials, True, True, cfg, playing=True) == "partial" == decide(0.2, 1, True, True, cfg)
      and decide(0.2, partials, True, True, cfg) == "full" == decide(0.2, 2 * partials, True, True, cfg, playing=True))
p.changes = []
wait(0.8)
check("...till it's over", not source.playing)

xvfb = x.xvfb
close = hit("panes")[0]["close"]
click_at(*center(close))
wait(1)
check("[x] closes the window", all(a.kind != "x" for a in shell.apps))
check("...and its X screen", xvfb.poll() is not None)

# Haunt Top: a Terminal=true program runs in a terminal window.
apps = active()
row = [r[0] for r in apps.rows].index("Haunt Top")
apps.sel = apps.pickable.index(row)
kb.press(K.ENTER)
wait(1)
t = active()
check("text programs open in a terminal window", t and t.kind == "haunttop" and
      "spooky" in "\n".join(t.screen.display))
kb.press(K.ENTER)
wait(1.2)

# Typing hides the pointer.
kb.press(K.DOWN)
wait()
check("typing hides the pointer", not shell.pointer_on)

# Home, right-click for the menu, click Stats.
kb.press(11, (K.LEFTALT,))
wait()
click_at(250, 200, "right")
check("right-click opens the ghost menu", shell.menu)
items = dict((shell.hits and i, box) for box, i in hit("menu_items"))
from ghostink.shell.ui import MENU  # noqa: E402
stats_i = next(i for i, m in enumerate(MENU) if m and m[2] == "open:stats")
snap("05-menu")
click_at(*center(items[stats_i]))
check("clicking a menu item runs it", active() and active().kind == "stats")

# Files: the wheel scrolls, a second click opens.
kb.press(33, (K.LEFTCTRL, K.LEFTALT))       # ctrl+alt+F
wait()
files = active()
for n in ("a", "b", "c", "d", "e"):
    os.makedirs(os.path.join(home, f"dir-{n}"), exist_ok=True)
files._load()
content = hit("panes")[0]["content"]
point(content[0] + 50, content[1] + 60)
kb.mouse("wheel", steps=-1)
wait()
check("the wheel scrolls lists", files.sel == 3)
target = files.entries.index("dir-b/")
y = content[1] + files.lv.y_of(target)
click_at(content[0] + 50, y)
click_at(content[0] + 50, y)
check("click, click again opens a folder", files.cwd.endswith("dir-b"))

# Tabs: click the first tab.
tabs = hit("tabs")
click_at(*center(tabs[0][0]))
check("clicking a tab switches to it", shell.active == 0)
snap("06-tabs")

# Plugging in a mouse: Ghostie says so, even over an app, and the pointer appears.
from ghostink.shell.keys import DeviceEvent  # noqa: E402
shell.pointer_on = False
kb.events.put(DeviceEvent("added", "mouse", "Spooky Optical Mouse"))
wait()
check("a new mouse shows the pointer", shell.pointer_on)
check("...and Ghostie announces it", shell.toast and "Spooky Optical Mouse" in shell.toast[1])
snap("07-mouse-found")
dialog_px = shell.img.getpixel((400 - 10 - 100, shell.BOTTOM - 16 - 10 - 30))
check("messages show over apps, not just at home", dialog_px in (0, 1) and shell.toast is not None)

# Esc backs out of the shell's own apps; terminals keep Esc for themselves.
kb.press(30, (K.LEFTCTRL, K.LEFTALT))       # ctrl+alt+A
wait()
check("hint says esc: back", active().kind == "apps")
n = len(shell.apps)
kb.press(K.ESC)
wait()
check("Esc closes Apps", len(shell.apps) == n - 1 and all(a.kind != "apps" for a in shell.apps))
kb.press(20, (K.LEFTCTRL, K.LEFTALT))       # ctrl+alt+T
wait()
n = len(shell.apps)
kb.press(K.ESC)
wait()
check("Esc goes to the program in a terminal", len(shell.apps) == n and active().kind == "terminal")

print("\nrefreshes:", mirror.stats)
stop.set()
for a in list(shell.apps):
    a.close()
shell.stop()
print("\nALL PASSED" if ok else "\nFAILURES")
sys.exit(0 if ok else 1)
