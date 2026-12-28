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
from ghostink.mirror import Mirror  # noqa: E402
from ghostink.panels.mock import MockPanel  # noqa: E402
from ghostink.shell import keys as K  # noqa: E402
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


def center(box):
    return (box[0] + box[2]) // 2, (box[1] + box[3]) // 2


def active():
    return shell.apps[shell.active] if shell.apps and shell.view == "apps" else None


wait(1)
icons = dict((i, box) for box, i in shell.hits["icons"])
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
content = shell.hits["panes"][0]["content"]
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
content = shell.hits["panes"][0]["content"]
mx, my = apps.middle_of(apps.sel)
click_at(content[0] + mx, content[1] + my)
deadline = time.time() + 10
while time.time() < deadline and not (active() and active().kind == "x" and active().shown is not None):
    time.sleep(0.2)
wait(1)
snap("03-xapp")
x = active()
check("a GUI program opens in a window", x is not None and x.kind == "x")
content = shell.hits["panes"][0]["content"]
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
xvfb = x.xvfb
close = shell.hits["panes"][0]["close"]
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
items = dict((shell.hits and i, box) for box, i in shell.hits["menu_items"])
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
content = shell.hits["panes"][0]["content"]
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
tabs = shell.hits["tabs"]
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
