"""Two panels in shell mode, against two simulated panels.

Screen 2 shows status until an app is sent there (alt+M); the reader becomes
a two-page book; focus moves with alt+arrows; the pointer crosses over;
exorcise and sleep reach both panels. Frames land in /tmp/ghostink-dual-test/.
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
os.makedirs(os.path.join(home, ".local/share/ghostink"))
with open(os.path.join(home, ".local/share/ghostink/notes.txt"), "w") as fh:
    fh.write("haunt list\n[ ] feed the ghost\n[x] buy candles\n[ ] wire panel two\n[ ] finish the grimoire\n")
os.makedirs(os.path.join(home, "books"))
with open(os.path.join(home, "books", "the-haunting.txt"), "w") as fh:
    for i in range(1, 400):
        fh.write(f"Line {i}: the house on the hill was not sane, and whatever walked there walked alone.\n")

from ghostink import config as configmod  # noqa: E402
from ghostink.mirror import Mirror  # noqa: E402
from ghostink.panels.mock import MockPanel  # noqa: E402
from ghostink.shell import keys as K  # noqa: E402
from ghostink.shell.ui import Shell, ShellSource, rest_card  # noqa: E402

OUT = "/tmp/ghostink-dual-test"
shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(OUT)
ok = True


def check(label, cond):
    global ok
    print(("ok  " if cond else "FAIL"), label)
    ok = ok and cond


def wait(s=0.6):
    time.sleep(s)


cfg = configmod.Config(timezone="off", inbox="off", panel="mock", panel2="mock", mode="shell", sleep_after_s=0, idle_cleanup_s=0)
p1 = MockPanel((400, 300), os.path.join(OUT, "p1"), partial_s=0.03, full_s=0.1)
p2 = MockPanel((400, 300), os.path.join(OUT, "p2"), partial_s=0.03, full_s=0.1)
shell = Shell(cfg, (400, 300), version="0.5.0", size2=(400, 300))
shell.start(keyboard=False)
m1, m2 = Mirror(ShellSource(shell), p1, 0, cfg), Mirror(ShellSource(shell, 1), p2, 0, cfg.second())
shell.mirror, shell.mirror2 = m1, m2
stop = threading.Event()
for m in (m1, m2):
    threading.Thread(target=m.run, args=(stop,), daemon=True).start()
kb = shell.keyboard


def snap(name):
    wait(0.4)
    with shell.lock:
        shell.img.save(os.path.join(OUT, f"{name}-1.png"))
        shell.img2.save(os.path.join(OUT, f"{name}-2.png"))


def alt(code):
    kb.press(code, (K.LEFTALT,))
    wait()


def ctrl_alt(code):
    kb.press(code, (K.LEFTCTRL, K.LEFTALT))
    wait()


wait(1)
snap("01-start")
check("screen 2 starts on the status screen", shell.s2_app is None and m2.stats["full"] >= 1)
dark = sum(1 for x in range(20, 380) for y in range(140, 250) if shell.img2.getpixel((x, y)) == 0)
check("status shows the to-do list", dark > 400)

# Terminal: open on main, send it to screen 2, type into it there.
ctrl_alt(20)                                 # ctrl+alt+T
term = shell.apps[shell.active]
alt(50)                                      # alt+M
check("alt+M sends the app to screen 2", shell.s2_app is term and shell.screen_focus == 1)
check("...and the main screen goes home", shell.view == "home")
kb.type("echo dual screens\n")
wait(1)
snap("02-terminal-on-2")
check("typing reaches the app on screen 2", any("dual screens" in ln for ln in term.screen.display))
check("screen 2 refreshed for it", m2.stats["partial"] >= 1)

# Notes on main while the terminal stays on screen 2.
alt(105)                                     # alt+left: focus main
check("alt+left focuses the main screen", shell.screen_focus == 0)
ctrl_alt(49)                                 # ctrl+alt+N
notes = shell.apps[shell.active]
check("new apps open where the focus is", notes.kind == "notes" and shell.s2_app is term)
kb.press(K.END)
kb.type("z")
wait()
check("keys go to the focused screen's app", notes.lines[notes.row].endswith("z"))
snap("03-notes-and-terminal")
alt(106)                                     # alt+right: focus screen 2
check("alt+right focuses screen 2", shell.screen_focus == 1)
kb.press(K.ESC)
wait()
check("Esc on screen 2's terminal goes to the terminal", shell.s2_app is term)
alt(17)                                      # alt+W
check("alt+W closes screen 2's app; status comes back", shell.s2_app is None and term not in shell.apps)

# The reader as a two-page book.
kb.press(K.ESC)                              # close notes (focus is back on main)
wait()
shell.open_app("reader")
wait()
reader = shell.apps[shell.active]
alt(50)                                      # alt+M in the library: nothing to open yet
check("alt+M in the library asks for a book first", shell.spread_app is None and shell.toast)
shell.toast = None                           # (keep the pictures below clean)
kb.press(K.ENTER)                            # open the-haunting.txt
wait()
alt(50)                                      # alt+M on the reader: book
snap("04-book")
check("alt+M on the reader opens a book", shell.spread_app is reader and reader.spread)
check("pages 1 and 2 side by side", reader.page == 0)
kb.press(K.SPACE)
wait()
check("space turns two pages", reader.page == 2)
shell.pointer_on = True
shell.px, shell.py, shell.pscreen = 390, 150, 0
kb.move(50 / shell.mouse_speed, 0)
wait()
check("the pointer crosses onto screen 2", shell.pscreen == 1 and 0 <= shell.px < 60)
kb.click()
wait()
check("clicking the right page turns forward", reader.page == 4)
kb.move(-80 / shell.mouse_speed, 0)
wait()
check("...and crosses back", shell.pscreen == 0 and shell.px > 300)
kb.click()
wait()
check("clicking the left page goes back", reader.page == 2)
snap("05-book-turned")
kb.press(K.ESC)
wait()
check("Esc closes the book, the reader stays", shell.spread_app is None and reader in shell.apps)

# Exorcise and sleep reach both panels.
f1, f2 = m1.stats["full"], m2.stats["full"]
ctrl_alt(19)                                 # ctrl+alt+R
wait(2.6)
check("exorcise: full refresh on both panels", m1.stats["full"] > f1 and m2.stats["full"] > f2)
ctrl_alt(31)                                 # ctrl+alt+S
wait(1.5)
check("sleep: both panels asleep", not p1.awake and not p2.awake)
kb.press(K.ESC)
end = time.time() + 15                       # (a full refresh, however long this machine takes over it)
while time.time() < end and not p1.awake:
    time.sleep(0.05)
check("a key wakes the main panel", p1.awake)
check("screen 2 sleeps on until its picture changes (e-paper keeps it)", not p2.awake)
n2 = m2.stats["full"]
ctrl_alt(20)                                 # a terminal...
alt(50)                                      # ...sent to screen 2
wait(1)
check("...then wakes with a full refresh", p2.awake and m2.stats["full"] > n2)
snap("06-after-wake")

stop.set()
shell.stop()

# Status-only second screen, and a panel on the left.
cfg_s = configmod.Config(panel="mock", panel2="mock", screen2="status", screen2_side="left")
s2 = Shell(cfg_s, (400, 300), size2=(296, 128))
s2.open_app("terminal")
s2.move_to_other()
check("screen2 = status: apps stay on the main screen", s2.s2_app is None and s2.toast)
s2.render()
s2.img2.save(os.path.join(OUT, "06-status-small-2.png"))
s2.pointer_on, s2.px, s2.py = True, 5, 100
s2._move_pointer(-20, 0)
check("screen2_side = left: the pointer crosses at the left edge", s2.pscreen == 1 and s2.px > 250)
for a in s2.apps:
    a.close()
rest_card((400, 300), second=True).save(os.path.join(OUT, "07-rest-2.png"))

# The real run loop's backend, with two simulated panels.
import ghostink.__main__ as gm  # noqa: E402
cfg_b = configmod.Config(timezone="off", inbox="off", panel="mock", panel2="mock", mock_dir=os.path.join(OUT, "b1"),
                         mock_dir2=os.path.join(OUT, "b2"), mode="shell")
from ghostink.panels import make_panel  # noqa: E402
backend = gm.ShellBackend(cfg_b, (400, 300), threading.Event(), make_panel(cfg_b))
backend.shell.keyboard.start = lambda: None
backend.start()
wait(1.5)
backend.stop()
log2 = open(os.path.join(OUT, "b2", "refresh.log")).read()
check("run loop: panel 2 drew, then the end card, then slept", log2.count("full") >= 2 and "sleep" in log2)

print("\nrefreshes: main", m1.stats, " screen 2", m2.stats)
print("\nALL PASSED" if ok else "\nFAILURES")
sys.exit(0 if ok else 1)
