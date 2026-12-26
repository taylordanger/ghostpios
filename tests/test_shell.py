"""Drive the ghostpios shell with scripted keys against a simulated panel.

Runs a real login shell in the terminal app. Frames land in
/tmp/ghostink-shell-test/*.png. Run: python3 tests/test_shell.py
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
os.makedirs(os.path.join(home, "books"))
with open(os.path.join(home, "books", "the-haunting.txt"), "w") as fh:
    fh.write("CHAPTER ONE\n\n" + " ".join(["The panel flickered, and something looked back."] * 120))
os.makedirs(os.path.join(home, "projects", "grim"))

from ghostink import config as configmod  # noqa: E402
from ghostink.mirror import Mirror  # noqa: E402
from ghostink.panels.mock import MockPanel  # noqa: E402
from ghostink.shell import keys as K  # noqa: E402
from ghostink.shell.ui import MENU, MENU_ROWS, Shell, ShellSource  # noqa: E402

OUT = "/tmp/ghostink-shell-test"
shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(OUT)

cfg = configmod.Config(timezone="off", inbox="off", panel="mock", mode="shell", sleep_after_s=0, idle_cleanup_s=0)
panel = MockPanel((400, 300), os.path.join(OUT, "panel"), partial_s=0.05, full_s=0.2)
shell = Shell(cfg, (400, 300), version="0.3.0", panel_label='Simulated 4.2"')
shell.start(keyboard=False)
mirror = Mirror(ShellSource(shell), panel, 0, cfg)
shell.mirror = mirror
stop = threading.Event()
threading.Thread(target=mirror.run, args=(stop,), daemon=True).start()
kb = shell.keyboard
ok = True


def wait(s=0.8):
    time.sleep(s)


def snap(name):
    wait(0.6)
    with shell.lock:
        shell.img.save(os.path.join(OUT, f"{name}.png"))
    shell.img.resize((800, 600)).save(os.path.join(OUT, f"{name}@2x.png"))


def check(label, cond):
    global ok
    print(("ok  " if cond else "FAIL"), label)
    ok = ok and cond


wait(1)
snap("01-home")
check("first frame pushed as a full refresh", panel.history[:1] == ["full"])

kb.press(K.ENTER)                      # Terminal is selected first on the home screen
wait(2.5)
kb.type("echo hello from the shell; ls ~\n")
wait(1.5)
snap("02-terminal")
term = shell.apps[0]
text = "\n".join(term.screen.display)
check("terminal ran a real command", "hello from the shell" in text and "books" in text)

kb.press(49, (K.LEFTCTRL, K.LEFTALT))  # ctrl+alt+N
kb.type("[ ] wire the 7.5in panel\n[ ] print the case\n")
kb.press(K.UP)
kb.press(45, (K.LEFTALT,))             # alt+x toggles the checkbox
snap("03-notes")
check("notes saved", os.path.exists(os.path.join(home, ".local/share/ghostink/notes.txt")))

kb.press(31, (K.LEFTALT,))             # alt+s: split with the terminal
snap("04-split")
check("split view shows two apps", len(shell._visible()) == 2)
kb.press(31, (K.LEFTALT,))

kb.press(33, (K.LEFTCTRL, K.LEFTALT))  # ctrl+alt+F
kb.press(K.DOWN)
kb.press(K.ENTER)                      # into books/
kb.press(K.DOWN)
kb.press(K.ENTER)                      # open the-haunting.txt in the reader
snap("05-reader")
kb.press(K.SPACE)
wait(0.5)
check("reader opened the book and paged", shell.apps[shell.active].kind == "reader"
      and shell.apps[shell.active].page == 1)

def down_to(action):
    """The menu's open: walk down it."""
    for _ in range([MENU[i][2] for i in MENU_ROWS].index(action)):
        kb.press(K.DOWN)


kb.press(59)                           # F1: ghost menu
down_to("open:stats")
snap("06-menu")
kb.press(K.ENTER)
snap("07-stats")
check("stats opened from the menu", shell.apps[shell.active].kind == "stats")

kb.press(11, (K.LEFTALT,))             # alt+0: home
shell.launch_sel = 7
kb.press(K.ENTER)                      # Ghostie
kb.press(K.ENTER)
snap("08-ghostie")

before = list(panel.history)
kb.press(19, (K.LEFTCTRL, K.LEFTALT))  # ctrl+alt+R
wait(0.5)
with shell.lock:
    shell.img.save(os.path.join(OUT, "09-exorcise.png"))
    shell.img.resize((800, 600)).save(os.path.join(OUT, "09-exorcise@2x.png"))
wait(2.5)
check("exorcise ended in a full refresh", "full" in panel.history[len(before):])

kb.press(11, (K.LEFTALT,))
kb.press(59)
down_to("sleep")
kb.press(K.ENTER)
wait(1.5)
log = open(os.path.join(OUT, "panel", "refresh.log")).read()
check("sleep request put the panel to sleep", log.rstrip().endswith("sleep"))
n = len(panel.history)
wait(1.5)
check("nothing drawn while asleep", len(panel.history) == n)
kb.press(K.ESC)
wait(1)
check("a key wakes it with a full refresh", panel.history[n:n + 1] == ["full"])

for _ in range(6):
    kb.press(17, (K.LEFTALT,))         # alt+w closes apps
wait(0.5)
check("all apps closed, back home", not shell.apps and shell.view == "home")

print("\nrefreshes:", mirror.stats)
stop.set()
shell.stop()
print("\nALL PASSED" if ok else "\nFAILURES")
sys.exit(0 if ok else 1)
