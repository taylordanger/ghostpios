"""Does it always come up with something? Settings that make no sense, saves
that have been trodden on, apps that fall over, starts that go wrong one after
another: whatever happens there ought to be a picture, and it ought to say why.

  python3 tests/test_tough.py      (needs Pillow and numpy; writes frames to /tmp/ghostink-tough)
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
HOME = tempfile.mkdtemp(prefix="tough-")
os.environ["HOME"] = HOME
os.environ.pop("XDG_CONFIG_HOME", None)
RUN = os.environ["GHOSTINK_RUN"] = os.path.join(HOME, "run")
KEEP = os.environ["GHOSTINK_STATE"] = os.path.join(HOME, "keep")
BASE = os.environ["GHOSTINK_BASE"] = os.path.join(HOME, "opt", "ghostink")
for d in (RUN, KEEP):
    os.makedirs(d)
OUT = "/tmp/ghostink-tough"
shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(OUT)

import logging  # noqa: E402

import numpy as np  # noqa: E402

from ghostink import alive, mirror as mirrormod, panels, safemode  # noqa: E402
from ghostink import config as C  # noqa: E402
from ghostink.shell import afterhours, launcher, mend, town, ui  # noqa: E402
from ghostink.shell.appbase import App  # noqa: E402
from ghostink.shell.keys import KeyEvent, MouseEvent  # noqa: E402
from ghostink.shell.ui import Shell  # noqa: E402
from ghostink.textfile import decode, read_json, write_text  # noqa: E402

logging.disable(logging.CRITICAL)
fails = 0


def check(what, ok, more=""):
    global fails
    fails += not ok
    print(("ok   " if ok else "FAIL ") + what + (f"  {more}" if not ok and more != "" else ""), flush=True)


def put(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data if isinstance(data, bytes) else data.encode())


def get(path):
    try:
        with open(path) as fh:
            return fh.read().strip()
    except OSError:
        return None


# --- files, however they were saved ------------------------------------------------------------------------------------
text = "panel = waveshare-4in2-v2\nplace = Göteborg\n"
for how, data in (("UTF-8", text.encode()), ("UTF-8 with a mark", b"\xef\xbb\xbf" + text.encode()), ("Notepad's Unicode", text.encode("utf-16")),
                  ("the other way round", b"\xfe\xff" + text.encode("utf-16-be")), ("UTF-16 with no mark", text.encode("utf-16-le")),
                  ("an old Windows program", text.encode("cp1252")), ("Windows line ends", text.replace("\n", "\r\n").encode()),
                  ("a run of zeros on the end", text.encode() + b"\0" * 900)):
    check(f"read all the same: {how}", decode(data) == text, repr(decode(data))[:60])
check("nothing but zeros is nothing", decode(b"\0" * 500) == "")
check("a book cut off in the middle of a letter isn't taken for Windows", decode("Göteborg é".encode()[:-1], cut=True) == "Göteborg ")
put(HOME + "/a.json", "[1, 2")
check("JSON that's been cut short", read_json(HOME + "/a.json", {"x": 1}) == {"x": 1})
put(HOME + "/a.json", "[1, 2]")
check("JSON of the wrong shape", read_json(HOME + "/a.json", {}) == {} and read_json(HOME + "/a.json", []) == [1, 2])
check("a file's only written when there's something new to say", write_text(HOME + "/b", "x") and not write_text(HOME + "/b", "x")
      and write_text(HOME + "/b", "y") and get(HOME + "/b") == "y" and os.listdir(HOME).count("b.new") == 0)

# --- settings ------------------------------------------------------------------------------------------------------------
TXT = HOME + "/ghostink.txt"


def load(data, state=None):
    put(TXT, data)
    if state is None:
        return C.load([TXT])
    put(C.state_path(), state)
    return C.load([C.state_path(), TXT])


for line, key, want, says in (
        ("full_every = lots", "full_every", 40, "number"), ("rotate =", "rotate", -1, None), ("rotate = 45", "rotate", -1, "0, 90, 180 or 270"),
        ("rotate = 360", "rotate", 0, None), ("panel: waveshare-4in2-v2", "panel", "waveshare-4in2-v2", None),
        ("panel waveshare-4in2-v2", "panel", "", "needs an ="), ("mode = desktp", "mode", "shell", "shell, terminal or desktop"),
        ("MODE = Terminal", "mode", "terminal", None), ("full_threshold = 0,5", "full_threshold", 0.5, None), ("mouse_speed = nan", "mouse_speed", 0.6, "number"),
        ("keyboard = perhaps", "keyboard", True, "yes or no"), ("dc_pin = 99", "dc_pin", -1, "GPIO"), ("inbox_port = 80", "inbox_port", 8475, "1024"),
        ("inbox = maybe", "inbox", "on", "on or off"), ("battery_address = 0x41", "battery_address", 65, None), ("rotat = 90", "rotate", -1, "Is it rotate?"),
        ("hello there", "mode", "shell", "isn't a setting"), ("poll_ms = -5", "poll_ms", 100, "from 5"), ("mock_size = big", "mock_size", "400x300", "400x300")):
    c = load(line)
    said = "; ".join(map(str, c.problems))
    check(f"{line!r}: {'no fuss' if says is None else 'it says so'}, and carries on", getattr(c, key) == want and (says in said if says else not said), (getattr(c, key), said))
c = load("# x\n\nrotate = 90\nfull_every = lots\n")
check("it knows which line", [p.line for p in c.problems] == [4] and c.rotate == 90)
check("one that's no good doesn't undo a good one", load("rotate = 45\n", "rotate = 90\n").rotate == 90)
with open(os.path.join(ROOT, "ghostink.txt.example")) as fh:
    example = fh.read()
import re  # noqa: E402
check("nothing in the example is a mistake, even with every line switched on",
      not load(example).problems and not load(re.sub(r"(?m)^#(\w+ *=)", r"\1", example)).problems)
missing = [f for f in C._types() if f not in example and f not in ("not_panel", "display", "font", "session", "desktop_backends", "desktop_renderer") and not f.startswith("mock_")]
check("everything there is to set is in the example", not missing, missing)
c = load("panel = waveshare-4in2\n", "panel = waveshare-4in2-v2\nnot_panel = waveshare-4in2\n")
check("a panel you've picked since beats the one that didn't answer", c.panel == "waveshare-4in2-v2" and "didn't answer" in str(c.problems[0]))
check("until ghostink.txt says something else", load("panel = waveshare-2in9-v2\n", "panel = waveshare-4in2-v2\nnot_panel = waveshare-4in2\n").panel == "waveshare-2in9-v2")
os.remove(C.state_path())

for name, want in (("waveshare-4in2v2", "waveshare-4in2-v2"), ('Waveshare 4.2" V2', "waveshare-4in2-v2"), ("epd4in2_V2", "waveshare-4in2-v2"), ("WAVESHARE_4IN2", "waveshare-4in2"),
                   ("wavehsare-4in2-v2", "waveshare-4in2-v2"), ("4.2", None), ("waveshare-4in2-v3", None), ("2.13 v4", "waveshare-2in13-v4"), ("banana", None), ("7.5 V2", "waveshare-7in5-v2")):
    check(f"{name!r} is {want or 'anybody’s guess'}", panels.find(name)[0] == want, panels.find(name))
check("every panel's called what it's called", all(panels.find(n) == (n, True) for n in panels.PROFILES))
c = panels.settle(C.Config(panel="waveshare-4in2-v3"), {"panel": "waveshare-4in2-v2"})
check("if there's no telling, it's the last one that worked", c.panel == "waveshare-4in2-v2" and "last one that worked" in str(c.problems[0]))
c = panels.settle(C.Config(panel="banana", panel2="also banana"), {"panel": "gone"})
check("and if there isn't one, it asks", c.panel == "" and c.panel2 == "" and len(c.problems) == 2)

# --- started the way the service starts it -----------------------------------------------------------------------------------
GLASS = HOME + "/glass"
GOOD = f"panel = mock\nmock_dir = {GLASS}\nboot_reel = no\nsenses = off\ninbox = off\ntimezone = off\nkeyboard = no\n"


def start(settings=GOOD, seconds=25, until=2, home=None, args=("run",), files=()):
    """(pictures, exit code or None if it was still going, what it said went wrong)"""
    where = home or tempfile.mkdtemp(prefix="home-", dir=HOME)
    shutil.rmtree(GLASS, ignore_errors=True)
    for n in ("ok", "why", "next"):
        put(os.path.join(RUN, n), "")
    put(where + "/.config/ghostink/ghostink.txt", settings)
    for name, data in files:
        put(os.path.join(where, name), data)
    env = {"PATH": os.environ["PATH"], "HOME": where, "PYTHONPATH": ROOT, "GHOSTINK_RUN": RUN, "GHOSTINK_STATE": KEEP, "GHOSTINK_BASE": BASE}
    p = subprocess.Popen([sys.executable, "-P", "-m", "ghostink", *args], cwd=where, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    t0 = time.monotonic()

    def pics():
        return len([n for n in os.listdir(GLASS) if n.startswith("frame")]) if os.path.isdir(GLASS) else 0
    while time.monotonic() - t0 < seconds and p.poll() is None and pics() < until:
        time.sleep(0.05)
    going = p.poll() is None
    if going:
        p.terminate()
    try:
        said = p.communicate(timeout=20)[0]
    except subprocess.TimeoutExpired:
        p.kill()
        said = p.communicate()[0]
    return pics(), None if going else p.returncode, get(os.path.join(RUN, "why")), said


n, code, why, said = start(until=1)
check("as it should be", n >= 1 and code is None and not why, (n, code, why, said[-400:]))
check("and a start that got a picture up counts as a good one", get(RUN + "/ok") == "ok")
n, code, why, said = start(GOOD + "full_every = lots\nrotate =\nmode = shel\nnonsense\n", until=1)
check("four mistakes in ghostink.txt", n >= 1 and code is None, said[-400:])
n, code, why, said = start((GOOD + "place = Göteborg\n").encode("utf-16"), until=1)
check("ghostink.txt out of Notepad", n >= 1 and code is None, said[-400:])
n, code, why, said = start(files=[(".local/share/ghostink/notes.txt", "[ ] caf\xe9\n".encode("latin-1"))], until=1)
check("an accent in the to-dos", n >= 1 and code is None, said[-400:])
n, code, why, said = start(files=[(f"{m}.py", "print('my first program')\n") for m in ("random", "queue", "socket", "json", "numpy")], until=1)
check("programs of yours called random.py and so on", n >= 1 and code is None and "my first" not in said, said[-400:])
n, code, why, said = start(files=[(".local/share/ghostink/" + f, "[null]") for f in ("ghostie.json", "timers.json", "clock.json", "reader.json", "running.json", "tides-weather.json", "place.json")], until=1)
check("every save turned into something else", n >= 1 and code is None, said[-400:])
n, code, why, said = start("panel = mock-hang\nboot_reel = no\n", seconds=4)
check("a panel that never answers: still waiting for it", n == 0 and code is None)
n, code, why, said = start(f"panel = mock\nmock_dir = {TXT}/not/a/folder\n", seconds=20)
check("something nobody thought of: it stops, and says what it was", code == 1 and why and "(" in why, (code, why))
n, code, why, said = start(args=("run", "--plain"), files=[("notes.txt", "mine")], until=1)
check("a plain start, in a home nobody's lived in", n >= 1 and code is None and "plain" in said, said[-400:])
check("(which it clears away after itself)", not [n for n in os.listdir(tempfile.gettempdir()) if n.startswith("ghostink-plain-")])

# --- the launcher ------------------------------------------------------------------------------------------------------------------
LAUNCH = os.path.join(ROOT, "system", "ghostink-launch")
FAKES = HOME + "/fakes"
put(FAKES + "/sleep", "#!/bin/sh\necho \"slept $1\" >> $GHOSTINK_RUN/slept\n")
os.chmod(FAKES + "/sleep", 0o755)
LOG = HOME + "/started"


def copy(where, build, does="", whole=True):
    """A version, as far as the launcher's concerned."""
    shutil.rmtree(where, ignore_errors=True)
    put(where + "/ghostink/__init__.py", f'__version__ = "{build.split("+")[0]}"\n')
    put(where + "/BUILD", build + "\n")
    put(where + "/ghostink-start", f'#!/bin/sh\necho "{build} $*" >> {LOG}\n{does}\n')
    os.chmod(where + "/ghostink-start", 0o755)
    if whole:
        put(where + "/.whole", "")


def clean():
    for d in (RUN, KEEP):
        shutil.rmtree(d, ignore_errors=True)
        os.makedirs(d)
    for n in ("ok", "why", "next"):
        put(os.path.join(RUN, n), "")
    put(KEEP + "/drew", "")
    shutil.rmtree(os.path.dirname(BASE), ignore_errors=True)
    put(LOG, "")


def launch(times=1):
    """What was started, one line for each go."""
    before = len((get(LOG) or "").splitlines())
    for _ in range(times):
        subprocess.run(["sh", LAUNCH], env={**os.environ, "PATH": FAKES + ":" + os.environ["PATH"]}, capture_output=True, timeout=20)
    return [ln.strip() for ln in (get(LOG) or "").splitlines()[before:]]


OK = 'echo ok > $GHOSTINK_RUN/ok'
DREW = OK + '; cat $GHOSTINK_BASE/BUILD > $GHOSTINK_STATE/drew'
FELL = 'echo "KeyError: crates (shelf.py, line 3)" > $GHOSTINK_RUN/why; exit 1'
clean()
copy(BASE, "0.18.0+a", OK)
check("good starts are just starts", launch(5) == ["0.18.0+a"] * 5)
copy(BASE, "0.18.0+a", FELL)
check("three that go wrong, and it's safe mode", launch(4) == ["0.18.0+a"] * 3 + ["0.18.0+a safe"])
copy(BASE, "0.18.0+a", 'if [ "$1" = safe ]; then ' + OK + "; else " + FELL + "; fi")
clean()
copy(BASE, "0.18.0+a", 'if [ "$1" = safe ]; then ' + OK + "; else " + FELL + "; fi")
check("safe mode that worked is a good start: it tries again from there", launch(6) == ["0.18.0+a"] * 3 + ["0.18.0+a safe"] + ["0.18.0+a"] * 2)
clean()
copy(BASE, "0.18.0+a", FELL)
got = launch(12)
check("if safe mode's no good either, it slows down and goes round again", got[:3] == ["0.18.0+a"] * 3 and got.count("0.18.0+a safe") >= 3
      and got[-3:] != ["0.18.0+a safe"] * 3 and "slept 20" in (get(RUN + "/slept") or ""), got)
for how in ("plain", "terminal", "setup"):
    clean()
    copy(BASE, "0.18.0+a", OK)
    put(RUN + "/next", how + "\n")
    check(f"asked for {how}, once", launch(2) == [f"0.18.0+a {how}", "0.18.0+a"])
clean()
copy(BASE, "0.18.0+a", OK)
put(RUN + "/next", "$(touch /tmp/ghostink-oops); reboot\n")
check("anything else it's asked for is nothing at all", launch(1) == ["0.18.0+a"] and not os.path.exists("/tmp/ghostink-oops"))

clean()
copy(BASE + ".old", "0.18.0+a", OK)
copy(BASE, "0.19.0+b", DREW)
put(KEEP + "/trial", "0.19.0+b\n")
launch(2)
check("a new version that's drawn something isn't on trial any more", get(KEEP + "/trial") is None and get(BASE + "/BUILD") == "0.19.0+b")
copy(BASE, "0.19.0+b", FELL)
check("and doesn't get swapped after that, whatever goes wrong", launch(5)[-1].startswith("0.19.0+b") and get(BASE + "/BUILD") == "0.19.0+b")
clean()
copy(BASE + ".old", "0.18.0+a", OK)
copy(BASE, "0.19.0+b", FELL)
put(KEEP + "/trial", "0.19.0+b\n")
got = launch(5)
check("one that hasn't, in three goes, makes way for the old one", got == ["0.19.0+b"] * 3 + ["0.18.0+a"] * 2 and not os.path.exists(BASE + ".old"), got)
check("and there's a note of why", (get(KEEP + "/went-back") or "").startswith("0.19.0+b KeyError: crates") and alive.went_back()[:2] == ("0.19.0", "KeyError: crates (shelf.py, line 3)"), get(KEEP + "/went-back"))
clean()
copy(BASE + ".old", "0.18.0+a", OK)
copy(BASE, "0.19.0+b", OK)
put(KEEP + "/trial", "0.19.0+b\n")
got = []
for _ in range(6):                                           # it starts, but it's switched off each time before it's settled
    shutil.rmtree(RUN)
    os.makedirs(RUN)
    got += launch(1)
check("the count's kept when the Pi's turned off in between", got[2:] == ["0.19.0+b"] + ["0.18.0+a"] * 3, got)
clean()
copy(BASE, "0.19.0+b", FELL)
put(KEEP + "/trial", "0.19.0+b\n")
check("with nothing to go back to, it's safe mode", launch(4)[-1] == "0.19.0+b safe")

clean()
copy(BASE + ".old", "0.18.0+a", OK)
copy(BASE, "0.19.0+b", OK)
check("there's a version to go back to", alive.previous() == "0.18.0")
check("asking works", alive.listening() and alive.next_time("back") and not alive.next_time("sideways"))
check("back, when you ask for it", launch(1) == ["0.18.0+a"] and get(BASE + ".old/BUILD") == "0.19.0+b")
alive.next_time("back")
check("and forward again", launch(1) == ["0.19.0+b"] and get(BASE + ".old/BUILD") == "0.18.0+a")

for what, setup, want in (
        ("the old one's been moved out and the new one isn't in yet", lambda: (copy(BASE + ".old", "0.18.0+a", OK), copy(BASE + ".new", "0.19.0+b", OK)), "0.18.0+a"),
        ("half a new one's on the card", lambda: (copy(BASE, "0.18.0+a", OK), copy(BASE + ".new", "0.19.0+b", OK, whole=False)), "0.18.0+a"),
        ("a new one's ready, but it hadn't been swapped", lambda: (copy(BASE, "0.18.0+a", OK), copy(BASE + ".new", "0.19.0+b", OK), put(KEEP + "/trial", "0.19.0+b\n")), "0.18.0+a"),
        ("the one before's half deleted", lambda: (copy(BASE, "0.18.0+a", OK), copy(BASE + ".old", "0.17.1+z", OK, whole=False)), "0.18.0+a"),
        ("on the way back, with one aside", lambda: (copy(BASE + ".aside", "0.19.0+b", OK), copy(BASE + ".old", "0.18.0+a", OK)), "0.18.0+a"),
        ("nothing but the new one", lambda: copy(BASE + ".new", "0.19.0+b", OK), "0.19.0+b"),
        ("what's in use isn't all there", lambda: (copy(BASE, "0.19.0+b", OK, whole=False), copy(BASE + ".old", "0.18.0+a", OK)), "0.18.0+a")):
    clean()
    setup()
    got = launch(1)
    lying = [n for n in os.listdir(os.path.dirname(BASE)) if n not in ("ghostink", "ghostink.old")]
    check(f"the power went while {what}", got == [want] and not lying, (got, lying))
clean()
copy(BASE, "0.18.0+a", OK)
copy(BASE + ".new", "0.19.0+b", OK, whole=False)
busy = subprocess.Popen(["flock", KEEP + "/lock", "sleep", "30"])
until = time.time() + 5
while time.time() < until and subprocess.run(["flock", "-n", KEEP + "/lock", "true"]).returncode == 0:
    time.sleep(0.05)
launch(1)
check("it keeps its hands off what an installer's in the middle of", os.path.exists(BASE + ".new"))
busy.kill()
busy.wait()

# --- safe mode ----------------------------------------------------------------------------------------------------------------------------
os.makedirs(GLASS, exist_ok=True)
clean()
copy(BASE + ".old", "0.17.1+z", OK)
for size in ((400, 300), (296, 128), (250, 122), (200, 200), (800, 480)):
    s = safemode.SafeMode(size, "ImportError: cannot import name 'Random' from 'random' (/home/robin/random.py) (tempfile.py, line 45)", "0.17.1")
    from PIL import Image
    Image.fromarray(s.raw()).save(f"{OUT}/safe-{size[0]}x{size[1]}.png")
    inside = all(0 <= b[0] < b[2] < size[0] and 0 <= b[1] < b[3] < size[1] for b in s.boxes)
    apart = all(a[3] < b[1] or a[2] < b[0] for i, a in enumerate(s.boxes) for b in s.boxes[i + 1:])
    check(f"safe mode, {size[0]} by {size[1]}: five things to do, all on the screen", len(s.boxes) == 5 and inside and apart, s.boxes)
    b = s.boxes[2]
    s.event(MouseEvent("abs", dx=(b[0] + b[2]) / 2 / size[0], dy=(b[1] + b[3]) / 2 / size[1]))
    check("  what you point at lights up", s.lit == 2 and s.picked is None)
    s.event(MouseEvent("down", button="left"))
    check("  and a click does it", s.picked == "back" and s.done.is_set())
s = safemode.SafeMode((400, 300), "", None)
s.event(KeyEvent(0, "down", None))
s.event(KeyEvent(0, "enter", None))
check("keys work too", s.picked == "plain")
s = safemode.SafeMode((400, 300), "", None)
s.event(KeyEvent(0, "3", "3"))
check("so do numbers (and there's no going back when there's nowhere to go)", s.picked == "terminal")
now = [0.0]
s = safemode.SafeMode((400, 300), "", None, clock=lambda: now[0])
now[0] = safemode.AGAIN_S - 1
s.tick()
was = s.picked
now[0] += 2
s.tick()
check("left alone, it has another go", was is None and s.picked == "again")
n, code, why, said = start(args=("safe",), until=1, seconds=30)
check("on the panel, for real", n >= 1 and code is None, said[-300:])

# --- one bad part of the screen ------------------------------------------------------------------------------------------------------------
clean()
put(HOME + "/.local/share/ghostink/running.json", json.dumps({"version": "0.18.0", "undone": None}))


def shell(size=(400, 300), **kw):
    s = Shell(C.Config(**{"panel": "mock", "inbox": "off", "timezone": "off", "senses": "off", "after_hours": 0, **kw}), size, version="0.18.0")
    s.keyboard.start = lambda: None
    return s


def snap(s, name):
    s.render()
    s.img.convert("L").save(f"{OUT}/{name}.png")
    return np.asarray(s.img, dtype=bool)


def boom(*a, **k):
    raise ZeroDivisionError("on purpose")


sh = shell()
snap(sh, "home")
real = launcher.draw
launcher.draw = boom
pic = snap(sh, "home-launcher-broken")
check("a launcher that can't draw: one of the other homes", sh.home_style == "town" and 0.05 < pic.mean() < 0.95)
real_town, town.Town.draw = town.Town.draw, boom
sh._bad_homes.clear()
snap(sh, "home-two-broken")
check("two that can't: the third", sh.home_style == "icons")
real_big, ui.gfx.big_text = ui.gfx.big_text, boom
sh._bad_homes.clear()
snap(sh, "home-all-broken")
check("none of them: a plain list you can click on", len(sh.hits["icons"]) == len(ui.LAUNCHER))
box, i = sh.hits["icons"][1]
sh._click((box[0] + box[2]) // 2, (box[1] + box[3]) // 2, "left")
check("and it works", sh.apps and sh.apps[0].kind == ui.LAUNCHER[1][0])
sh.close_active()
launcher.draw, town.Town.draw, ui.gfx.big_text = real, real_town, real_big
sh._bad_homes.clear()
snap(sh, "home-again")
check("once it's better, it's your own home again", sh.home_style == "launcher" and sh._home_wanted is None and "launcher_pages" in sh.hits)
real, Shell._draw_menubar = Shell._draw_menubar, boom
snap(sh, "bar-broken")
x0, y0, x1, y1 = sh.hits["menu_btn"]
sh._click((x0 + min(x1, 399)) // 2, 5, "left")
check("a top bar that can't draw still has a menu", sh.menu)
sh.menu = False
Shell._draw_menubar = real
real, Shell._draw_hud = Shell._draw_hud, boom
check("nor is a footer worth losing the screen for", snap(sh, "foot-broken").mean() > 0.05)
Shell._draw_hud = real


# --- an app that falls over -----------------------------------------------------------------------------------------------------------------------
class Bad(App):
    title, kind = "bad", "timer"
    broken = "draw"
    esc_closes = False
    grabs = True

    def draw(self, img, d, box, focused):
        if self.broken == "draw":
            boom()

    def key(self, ev):
        boom()

    def tick(self, now):
        boom()


ui.APP_TYPES["bad"] = Bad
a = sh.open_app("bad")
snap(sh, "app-broken")
check("an app that can't draw: there's a page that says so", a in sh._broken and "ZeroDivisionError" in alive.explain(sh._broken[a]))
for _ in range(50):
    sh._tick()
sh.handle(KeyEvent(0, "f1", None))
check("it doesn't get to keep the keys", sh.menu)
sh.menu = False
sh.handle(KeyEvent(0, "esc", None))
check("esc closes it, even if it says it doesn't", a not in sh.apps and not sh._broken)
a = sh.open_app("bad")
sh.render()
x0, y0, x1, y1 = sh.hits["close"]
sh._click((x0 + min(x1, 399)) // 2, 5, "left")
check("so does the [x]", not sh.apps)
Bad.broken = ""
Bad.grabs = False
a = sh.open_app("bad")
sh.render()
sh.keyboard.events.put(KeyEvent(0, "a", "a"))
sh.start(keyboard=False)
until = time.time() + 5
while time.time() < until and not sh.toast:
    time.sleep(0.02)
check("a key it can't take is only a key: it stays open, and you're told", sh.toast and "work" in sh.toast[0] and a in sh.apps and sh.alive(), sh.toast)
beat = sh.beat
time.sleep(0.6)
check("and the shell's still going round", sh.beat > beat)
sh.stop()

# --- one that can't get past its own save ------------------------------------------------------------------------------------------------------------
sh = shell()
put(mend.HOME + "/feeds.json", '{"feeds": 7}')
check("an app that won't open its save offers to start afresh", sh.open_app("feeds") is None and sh.notice and sh.notice[3] == "START AFRESH", sh.notice)
sh.render()
x0, y0, x1, y1 = sh.hits["notice"]
sh._click((x0 + x1) // 2, (y0 + y1) // 2, "left")
check("it asks first", sh.confirm and "feeds" in sh.confirm[0] and os.path.exists(mend.HOME + "/feeds.json"))
stopped = []
sh.start_again = lambda: stopped.append(1)
snap(sh, "afresh")
x0, y0, x1, y1 = sh.hits["confirm"]
sh._click((x0 + x1) // 2, (y0 + y1) // 2, "left")
old = [n for n in os.listdir(mend.HOME) if n.startswith("feeds.json.old-")]
check("the old one's kept, and the shell starts again without it", stopped and len(old) == 1 and get(mend.HOME + "/" + old[0]) == '{"feeds": 7}'
      and not os.path.exists(mend.HOME + "/feeds.json"))
check("and then it opens", sh.open_app("feeds") is not None)
sh.close_active()
put(mend.HOME + "/timers.json", "[]")
Bad.broken = "draw"
a = sh.open_app("bad")                                           # (it says it's the timer)
snap(sh, "app-broken-with-a-save")
(x0, y0, x1, y1), who = sh.hits["afresh"][0]
sh._click((x0 + x1) // 2, (y0 + y1) // 2, "left")
check("one that opens but can't draw has the same way out", who is a and sh.confirm and "timer" in sh.confirm[0])
sh.confirm = None
check("your own things aren't on the list", not any(w in " ".join(sum(mend.SAVES.values(), [])) for w in ("notes", "writing", "shelf", "books")))

# --- what you're told when it's up ---------------------------------------------------------------------------------------------------------------------


def news(**kw):
    """The alerts a start comes with, in order."""
    plain = kw.pop("plain", False)
    problems = kw.pop("problems", [])
    version = kw.pop("version", "0.18.0")
    s = Shell(C.Config(panel="mock", inbox="off", timezone="off", senses="off", problems=problems, **kw), (400, 300), version=version, plain=plain)
    s._what_happened()
    out = []
    while s.waiting or s.notice:
        s._tick()
        if s.notice:
            snap(s, "news-" + re.sub(r"\W+", "-", s.notice[1].lower()))
            out.append(s.notice)
            s.handle(KeyEvent(0, "esc", None))
    return out, s


check("nothing, if there's nothing to tell", news()[0] == [])
one = [C.Problem("ghostink.txt", 7, "full_every = lots", "it wants a number. Using 40")]
got, _ = news(problems=one)
check("a setting that makes no sense: which line, and what's wrong", len(got) == 1 and "line 7" in got[0][1] and "lots" in got[0][2][0], got)
got, s = news(problems=one)
check("you only hear about it once", got == [], got)
s.run_action("about")
snap(s, "about-with-a-problem")
check("but it's in About until it's put right", s.notice and "1 to put right" in " ".join(s.notice[2]) and s.notice[3] == "SHOW ME")
s.handle(KeyEvent(0, "enter", None))
check("which shows you", s.apps and s.apps[0].kind == "checkup")
got, s = news()
s.run_action("about")
snap(s, "about")
check("otherwise About's a way to the updates", s.notice[3] == "UPDATES")
s.handle(KeyEvent(0, "enter", None))
check("which open", s.apps and s.apps[0].kind == "updates")
s.close_active()
got, s = news(problems=one * 4)
check("four of them: one alert, with a button", len(got) == 1 and got[0][3] == "SHOW ME")
got[0][5]()
snap(s, "checkup")
check("that lists them", s.apps and s.apps[0].kind == "checkup" and len(s.apps[0].problems) == 4)
put(RUN + "/why", "ValueError: too many crates (shelf.py, line 9)\n")
got, _ = news()
check("if it fell over, it says so when it's up again", len(got) == 1 and "fell over" in got[0][1] and "crates" in " ".join(got[0][2]), got)
check("once", news()[0] == [])
put(KEEP + "/went-back", "0.19.0+b KeyError: crates (shelf.py, line 3)\n")
got, _ = news()
check("an update that was undone", len(got) == 1 and got[0][1].startswith("0.19.0") and "0.18.0" in got[0][2][0], got)
check("once, too", news()[0] == [])
check("a plain start says it's one", [g[1] for g in news(plain=True)[0]] == ["A plain start"])
got, s = news(version="0.19.0")
check("a new version says hello", s.toast and "0.19.0" in s.toast[0], s.toast)
check("only the first time", news(version="0.19.0")[1].toast is None)

# --- a card that's full, or on its way out ------------------------------------------------------------------------------------------------------------------
s = shell()
s.info.update = lambda: None                                # (this machine's own card doesn't come into it)
for what, room, ro, want in (("plenty of room", 9e9, False, None), ("a full card", 12e6, False, "The card's full"), ("still full", 9e6, False, None), ("a little less full", 70e6, False, None),
                             ("room again", 9e9, False, None), ("full again", 1e6, False, "The card's full"), ("one that's gone read-only", 9e9, True, "Nothing's being saved")):
    s.waiting.clear()
    s.info.room, s.info.read_only = int(room), ro
    s._mind_the_card()
    check(f"{what}: {'it says so' if want else 'not a word'}", [w[1] for w in s.waiting] == ([want] if want else []), s.waiting)
    if want:
        s._tick()
        snap(s, "card-" + want.split()[-1])
        s.handle(KeyEvent(0, "esc", None))
r = subprocess.run([sys.executable, "-P", "-c", """
import logging, tempfile
def nowhere(): raise FileNotFoundError(2, 'No usable temporary directory found')
tempfile._get_default_tempdir = nowhere
from ghostink import __main__ as m
m._elbow_room()
import os; print(tempfile.gettempdir(), os.environ['TMPDIR'], m._pidfile())
"""], cwd=HOME, env={k: v for k, v in {**os.environ, "PYTHONPATH": ROOT}.items() if k not in ("TMPDIR", "XDG_RUNTIME_DIR")}, capture_output=True, text=True, timeout=30)
check("no room for temporary files: they go in memory", r.stdout.startswith("/dev/shm /dev/shm /dev/shm/"), (r.stdout, r.stderr[-300:]))

# --- starting again when it's asked to -----------------------------------------------------------------------------------------------------------------------
ui.RESTART_FLAG = HOME + "/restart"
sh = shell()
went = []
os_kill, os.kill = os.kill, lambda *a: went.append(a)
put(ui.RESTART_FLAG, "")
os.utime(ui.RESTART_FLAG, (sh.began - 60, sh.began - 60))
sh._tick()
check("a request from before it started isn't for it", not went and not sh.leaving)
os.utime(ui.RESTART_FLAG, (sh.began + 1, sh.began + 1))
real, os.remove = os.remove, lambda p: (_ for _ in ()).throw(PermissionError("root's"))
sh._tick()
sh._tick()
os.remove = real
check("one from after is, once, even if it can't be cleared away", len(went) == 1 and sh.leaving and sh.cfg.exit_card is False, went)
os.kill = os_kill

# --- closing a terminal ---------------------------------------------------------------------------------------------------------------------------------------------
# Bash won't go while it's asking you something ("Display all 1943 possibilities?"). Nor will this, ever.
put(HOME + "/stubborn", "#!/bin/sh\ntrap '' HUP TERM INT\necho staying put\nwhile :; do sleep 0.2; done\n")
os.chmod(HOME + "/stubborn", 0o755)
was, os.environ["SHELL"] = os.environ.get("SHELL"), HOME + "/stubborn"
sh = shell()
t = sh.open_app("terminal")
until = time.time() + 20
while time.time() < until and not any("staying put" in ln for ln in t.screen.display):
    time.sleep(0.05)
check("there's something in a terminal that won't be told", any("staying put" in ln for ln in t.screen.display), [ln for ln in t.screen.display if ln.strip()][-2:])
os.kill(t.pid, 15)
os.kill(t.pid, 1)
time.sleep(0.5)
check("(it really won't)", not t.gone.is_set() and os.path.exists(f"/proc/{t.pid}"))
sh.close_active()
check("it goes when its window does, all the same", t.gone.wait(10))
if was:
    os.environ["SHELL"] = was
else:
    del os.environ["SHELL"]
os.environ["PYTHONPATH"] = BASE
check("your programs aren't told to look for Python modules in ours", "PYTHONPATH" not in alive.outside() and alive.outside(X="1")["X"] == "1")
os.environ["PYTHONPATH"] = "/somewhere/of/yours"
check("(or have yours taken away)", alive.outside()["PYTHONPATH"] == "/somewhere/of/yours")
del os.environ["PYTHONPATH"]

# --- a panel that stops answering ----------------------------------------------------------------------------------------------------------------------------------------
r = subprocess.run([sys.executable, "-c", """
import sys, time
from ghostink import alive, mirror
mirror.on_stuck = lambda: (alive.why('The panel stopped answering'), alive.next_time('setup'))
mirror.guarded(time.sleep, 30, timeout=0.3)
"""], cwd=ROOT, env={**os.environ, "PYTHONPATH": ROOT}, capture_output=True, timeout=30)
check("a stuck panel: it stops, says so, and has the setup page come up next", r.returncode == 3 and get(RUN + "/why") == "The panel stopped answering" and get(RUN + "/next") == "setup", (r.returncode, r.stderr[-300:]))

assert mirrormod and afterhours
shutil.rmtree(HOME, ignore_errors=True)
print("\n%s" % ("ALL PASSED" if not fails else f"{fails} FAILED"))
sys.exit(bool(fails))
