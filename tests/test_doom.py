"""Doom: getting it ready, playing it live on a pretend panel, and a move at a time on all the others.

Most of this talks to a pretend engine (fake_doom.py), so it needs no levels
and no compiler. If there are both (FREEDOOM=/folder/with/the/wads, or the
Debian package), the last part builds the real one and plays that.

Run: python3 tests/test_doom.py
"""

import glob
import hashlib
import os
import queue
import shutil
import struct
import sys
import tempfile
import threading
import time
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
os.environ["HOME"] = HOME = tempfile.mkdtemp(prefix="doom-")

import fake_epdconfig  # noqa: E402
import fake_ssd1683  # noqa: E402
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

wire = fake_epdconfig.install(os.path.join(ROOT, "vendor"))

from ghostink import config as configmod  # noqa: E402
from ghostink import doom_engine as E  # noqa: E402
from ghostink.mirror import Mirror  # noqa: E402
from ghostink.panels import turbo as T  # noqa: E402
from ghostink.panels import waveshare as WS  # noqa: E402
from ghostink.shell import doom as D  # noqa: E402
from ghostink.shell import speedtest as S  # noqa: E402
from ghostink.shell.keys import Keyboard, KeyEvent  # noqa: E402
from ghostink.shell.ui import Shell, ShellSource  # noqa: E402

WS._ensure_rpi_gpio_importable()
ok = True
OUT = "/tmp/ghostink-doom-test"
os.makedirs(OUT, exist_ok=True)
FAKE = os.path.join(ROOT, "tests", "fake_doom.py")


def check(what, cond):
    global ok
    print(("ok   " if cond else "FAIL ") + what)
    ok = ok and bool(cond)


def until(cond, s=6):
    end = time.monotonic() + s
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.01)
    return False


def trouble(fn, *a, **k):
    try:
        fn(*a, **k)
        return ""
    except E.Trouble as exc:
        return str(exc)


def make_wad(path, names, patch=""):
    lumps = [(n, b"") for n in names] + ([("DEHACKED", patch.encode())] if patch else [])
    data, table, at = b"", b"", 12
    for n, body in lumps:
        table += struct.pack("<ii8s", at + len(data), len(body), n.encode())
        data += body
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(b"IWAD" + struct.pack("<ii", len(lumps), 12 + len(data)) + data + table)


# --- the levels ---------------------------------------------------------------------------------------------------------
check("nothing here to begin with", E.wads() == [])
make_wad(f"{HOME}/doom/PRETEND.wad", ["E1M1", "E1M2", "E1M3", "E2M1", "THINGS"], "HUSTR_E1M1 = E1M1: The Lobby\r\nHUSTR_E1M2 = E1M2: The Stairs\r\n")
make_wad(f"{HOME}/doom/two.wad", ["MAP01", "MAP02"], "HUSTR_1 = level 1: The Dock\n")
for name, body in (("notes.txt", b"hello"), ("mod.wad", b"PWAD" + bytes(20)), ("half.wad", b"IWAD\x05"), ("empty.wad", b""),
                   ("huge.wad", b"IWAD" + struct.pack("<ii", 2**30, 12))):
    with open(f"{HOME}/doom/{name}", "wb") as fh:
        fh.write(body)
wads = E.wads()
check("finds the games in ~/doom, and steps over anything that isn't one", [w.file for w in wads] == ["PRETEND.wad", "two.wad"])
one, two = wads
check("reads their levels and what they're called", one.episodes == [1, 2] and one.title(1, 2) == "The Stairs" and one.label(2, 1) == "E2M1"
      and two.episodes == [] and two.label(1, 2) == "MAP02" and two.title(1, 1) == "The Dock" and one.title(2, 1) == "")

src = tempfile.mkdtemp()
with zipfile.ZipFile(f"{src}/f.zip", "w") as z:
    for n in (*E.WANTED, "README.html", "../../evil.txt"):
        z.writestr(f"{E.FREEDOOM}/{n}", b"IWAD" + struct.pack("<ii", 1, 12) + struct.pack("<ii8s", 0, 0, b"E1M1") if n.endswith("wad") else b"words")
with open(f"{src}/f.zip", "rb") as fh:
    good = hashlib.sha256(fh.read()).hexdigest()
seen = []
E.fetch(lambda a, b: seen.append((a, b)), url=f"file://{src}/f.zip", sha=good)
check("fetches the free levels: only what's needed, with their licence", sorted(os.listdir(os.path.join(E.HOME, E.FREEDOOM))) == sorted(E.WANTED)
      and seen[-1][0] == seen[-1][1] and [w.file for w in E.wads()][:2] == ["freedoom1.wad", "freedoom2.wad"])
shutil.rmtree(os.path.join(E.HOME, E.FREEDOOM))
msg = trouble(E.fetch, url=f"file://{src}/f.zip", sha="0" * 64)
check("a download that isn't what it should be is thrown away", "wasn't what" in msg and os.listdir(E.HOME) == [])
check("no network: says so, leaves nothing", "Couldn't fetch" in trouble(E.fetch, url=f"file://{src}/nope.zip") and os.listdir(E.HOME) == [])
check("changing your mind halfway leaves nothing either", trouble(E.fetch, stop=lambda: True, url=f"file://{src}/f.zip", sha=good) == "stopped"
      and os.listdir(E.HOME) == [])

# --- building ------------------------------------------------------------------------------------------------------------
source, E.SOURCE = E.SOURCE, f"{src}/c"
os.makedirs(E.SOURCE)
with open(f"{E.SOURCE}/a.c", "w") as fh:
    fh.write("int two(void) { return 2; }\n")
with open(f"{E.SOURCE}/b.c", "w") as fh:
    fh.write("int two(void); int main(void) { return two(); }\n")
E._stamp = None
if E.compiler():
    seen.clear()
    check("not built yet", not E.built())
    E.build(lambda a, b: seen.append((a, b)))
    check("builds what's there, counting as it goes", E.built() and seen[0] == (0, 3) and seen[-1] == (3, 3)
          and os.waitstatus_to_exitcode(os.system(E.program())) == 2)
    going = threading.Event()
    slow = threading.Thread(target=E.build, args=(lambda a, b: (going.set(), time.sleep(0.2)),))
    slow.start()
    going.wait()
    seen.clear()
    E.build(lambda a, b: seen.append((a, b)))
    slow.join()
    check("somebody building it already: waits for theirs, and says how that's getting on", E.built() and seen and all(b == 3 for _, b in seen)
          and len(os.listdir(E.HOME)) == 1)
    before = E.program()
    with open(f"{E.SOURCE}/a.c", "w") as fh:
        fh.write("int two(void) { return 3; }\n")
    E._stamp = None
    check("when an update changes the source, it isn't built any more", not E.built() and E.program() != before)
    E.build()
    check("...and building it again puts the old one out", os.waitstatus_to_exitcode(os.system(E.program())) == 3 and not os.path.exists(before)
          and len(os.listdir(E.HOME)) == 1)
    with open(f"{E.SOURCE}/a.c", "w") as fh:
        fh.write("int two(void) { return\n")
    E._stamp = None
    check("source that won't compile: says which file", trouble(E.build) == "a.c wouldn't compile" and not E.built())
compiler, E.compiler = E.compiler, lambda: None
check("no compiler: says what to install", "apt install gcc" in trouble(E.build))
E.compiler, E.SOURCE, E._stamp = compiler, source, None
shutil.rmtree(E.HOME)
os.makedirs(E.HOME)

# --- the pipe ------------------------------------------------------------------------------------------------------------
program, built = E.program, E.built
E.program, E.built = lambda: FAKE, lambda: True


def told(wad):
    with open(os.path.join(wad.folder, "heard.txt")) as fh:
        return fh.read().split("\n")


eng = E.Engine(one)
check("the engine starts, and says it's nowhere yet", eng.state.state == E.NOWHERE and eng.page.shape == (200, 40) and not eng.page.any())
eng.new(3, 1, 2)
check("a new game", (eng.state.state, eng.state.skill, eng.state.episode, eng.state.map, eng.state.health) == (E.PLAYING, 3, 1, 2, 100))
check("the page is 1 for black", int(np.unpackbits(eng.page).sum()) == 200 * 8)
eng.step(2, [("up", True), ("g", True)])
check("keys go in, words come out", "down 173 2" in told(one) and eng.state.message == "You got the shotgun!" and eng.state.weapons & 4)
check("saving and loading", eng.save(2) and eng.step(9) and eng.load(2).seconds == 0 and "nothing saved" in trouble(eng.load, 5))
check("when it falls over, you get its last words", trouble(eng.step, 1, [("n", True)]) == "the engine gave up: R_Something: the wheels came off")
check("...and asking again doesn't hang", "gave up" in trouble(eng.step, 1))
eng.close()
eng, E.ANSWER_S = E.Engine(one), 0.4
check("when it goes quiet, we don't wait for ever", "stopped answering" in trouble(eng.step, 1, [("q", True)]))
eng.close()
E.ANSWER_S = 15
check("the sizes of picture match the engine's", [E.window(b) for b in (11, 10, 8, 5)] ==
      [(0, 0, 320, 200), (0, 0, 320, 168), (32, 20, 256, 128), (80, 44, 160, 80)])

# --- the story ------------------------------------------------------------------------------------------------------------
shutil.rmtree(os.path.join(E.HOME, "games"))
now = [100.0]
story = D.Story(D.Order(one, 1, 1, 2), clock=lambda: now[0])
check("your place is kept from the first moment", D.note(one)["map"] == 1 and D.note(one, D.FRESH)["map"] == 1 and story.caption == "The Lobby")


def dash():
    return story.dash()


now[0] += 5
check("quiet: nothing to say, Ghostie's fine", dash().caption == "" and dash().mood == "happy")
story.step(1, [("b", True)])
check("what you'd have heard is written down, with an arrow", dash().caption == "Something's seen you, behind you" and dash().arrows == {E.BEHIND})
now[0] += 3
story.step(1, [("z", True)])
check("a hit: Ghostie flinches, and an arrow says where from", dash().mood == "spooked" and dash().arrows == {E.LEFT} and story.hurt == 15)
now[0] += 3
check("...and it passes", dash().mood == "happy" and not dash().arrows)
for _ in range(3):
    story.step(1, [("z", True)])
now[0] += 3
check("the worse it goes, the worse Ghostie looks", dash().mood == "worried" and dash().health == 40)
story.step(1, [("g", True)])
check("a new gun cheers anyone up", dash().mood == "mischievous" and dash().caption == "You got the shotgun!")
now[0] += D.AUTOSAVE_S + 1
story.step(1)
check("your place is kept every so often", D.note(one)["health"] == 40)
story.step(1, [("x", True)])
now[0] += D.AUTOSAVE_S + 1
story.step(1)
check("dead: says so, and doesn't keep that", "one of us" in dash().caption and D.note(one)["health"] == 40)
check("back to the last save", story.back_to(D.AUTOSAVE) and story.s.health == 40 and not story.s.dead)
story.step(1, [("x", True)])
check("or to the start of the level", story.back_to(D.FRESH) and story.s.health == 100)
check("there's no save of yours until you make one", not story.back_to(D.YOURS) and story.keep(D.YOURS) and story.back_to(D.YOURS))
story.step(1, [("c", True)])
check("the end of a level, and down to the next", story.s.state == E.TALLY and story.onward() and story.s.map == 2 and story.caption == "The Stairs"
      and D.note(one, D.FRESH)["map"] == 2)
check("loading a save from another level moves the start with it", story.back_to(D.YOURS) and D.note(one, D.FRESH)["map"] == 1)
story.step(1, [("c", True)])
story.onward()
story.close()
again = D.Story(D.Order(one, 2, 1, 4, resume=True))
check("carry on: right where you were, whatever else was picked", (again.s.episode, again.s.map, again.s.skill) == (1, 2, 2))
again.step(1, [("v", True)])
check("the end of the game is the end", again.s.state == E.ENDING and not again.onward())
again.close()

# --- live, on a pretend panel ----------------------------------------------------------------------------------------------
KNOWN = {"dead_ms": 4.0, "was_ms": 95.0, "quick": True, "black": 1, "wire_20mhz": {"clean": True},
         "frame_ms": {"50": 20.0, "75": 13.33, "100": 10.0, "125": 8.0}}
UP, FIRE, USE, ENTER, ESC, L, SHIFT = 103, 29, 57, 28, 1, 38, 42
LETTER = {ch: code for code, ch in D.LETTERS.items()}


def make_panel(chip):
    fake_ssd1683.install(wire, chip)
    panel = WS.WavesharePanel("waveshare-4in2-v2", WS.PROFILES["waveshare-4in2-v2"])
    panel._load = lambda: None
    panel._epd = __import__("waveshare_epd.epd4in2_V2", fromlist=["EPD"]).EPD()
    return panel


class Sat:
    """Somebody playing."""

    def __init__(self, order, flip=False, known=KNOWN, **chip):
        S.keep(known)
        self.chip = fake_ssd1683.Chip(**{"dead_ms": 20, "black_ms": 30, **chip})
        self.panel, self.flip = make_panel(self.chip), flip
        self.keys, self.held = queue.Queue(), queue.Queue()
        self.live = D.Live(self.keys, self.held, order, None, self.panel.name, flip)
        self.thread = threading.Thread(target=self.live, args=(self.show, self.panel), daemon=True)
        self.thread.start()

    def show(self, img):
        mono = np.asarray(img.convert("1"), dtype=bool)
        self.panel.show_full(self.panel.encode(mono[::-1, ::-1] if self.flip else mono))

    def playing(self):
        return until(lambda: self.live.story is not None and getattr(self.live, "flashed", 0))

    def tap(self, code, s=0.05):
        self.held.put((code, True))
        time.sleep(s)
        self.held.put((code, False))

    def ink(self):
        ink = self.chip.ink > 0.5
        return ink[::-1, ::-1] if self.flip else ink

    def right(self, s=4):
        """Does the ink settle on what it's meant to show?"""
        return until(lambda: (self.ink() == np.unpackbits(self.live._page(), axis=1)).all(), s)

    def picture(self, name):
        Image.fromarray(((1 - np.clip(self.chip.ink, 0, 1)) * 255).astype(np.uint8)).save(f"{OUT}/{name}.png")

    def over(self, s=10):
        self.thread.join(s)
        return not self.thread.is_alive()

    def leave(self):
        self.held.put((ESC, True))
        self.held.put((ESC, False))
        time.sleep(0.3)
        self.keys.put("up")
        self.keys.put("enter")
        return self.over()


def fresh():
    shutil.rmtree(os.path.join(E.HOME, "games"), ignore_errors=True)


for flip in (False, True):
    fresh()
    sat = Sat(D.Order(one), flip=flip, plus_black=not flip, known=dict(KNOWN, black=0 if flip else 1))
    name = "upside down: " if flip else ""
    check(name + "it's playing, asking nothing", sat.playing() and sat.keys.empty())
    check(name + "the ink settles on exactly what it should show", sat.right())
    x = sat.live.story.eng.page.copy()
    sat.tap(UP, 0.4)
    check(name + "hold a key and you move", sat.right() and not np.array_equal(x, sat.live.story.eng.page))
    if not flip:
        sat.picture("live")
        time.sleep(0.5)                                         # the last few pushes, which finish the job
        shows, sent = sat.chip.shows, sat.chip.sent
        time.sleep(0.3)
        check("nothing changing: nothing's pushed", sat.chip.shows - shows <= 2)
        sat.held.put((UP, True))
        time.sleep(1.0)
        n = sat.chip.shows - shows
        check(f"moving: only what's changed goes down the wire ({(sat.chip.sent - sent) / max(1, n):.0f} bytes a push)",
              n > 10 and (sat.chip.sent - sent) / n < 4000)
        sat.held.put((UP, False))
    check(name + "Esc, up, Enter: back to the shell", sat.leave() and sat.live.why == "stopped" or sat.live.why == "")
    c = sat.chip
    check(name + "...drive off, panel on its own settings, scrubbed", not c.powered and c.lut is None and c.fulls[-1].all())
    check(name + "...and all by the rules: no voltage touched, never talking over it, switched on once", c.sins == [] and c.switched_on == 1)

fresh()
sat = Sat(D.Order(one))
sat.playing()
charges = []
real_leave = T.Turbo.leave


def leave(self):
    real_leave(self)
    charges.append(float(np.abs(sat.chip.charge).max()))


T.Turbo.leave = leave
for code in (LETTER["z"], LETTER["b"], LETTER["g"]):
    sat.tap(code)
    time.sleep(0.25)
sat.tap(UP, 0.3)
check("hit, and the cockpit shows it", sat.live.story.s.health == 85 and sat.right())
sat.tap(FIRE, 0.2)
check("Ctrl shoots", sat.live.story.s.ammo < 50)
for code, ms in ((12, 32), (12, 24), (12, 16), (12, 16), (13, 24), (78, 32), (13, 40)):
    sat.tap(code)
    until(lambda: sat.live.o.push == ms, 2)
    if sat.live.o.push != ms:
        break
check("- and = change how long the pushes are, without stopping", until(lambda: "40 ms a push" in sat.live.story.caption)
      and sat.live.o.push == 40 and sat.right())
time.sleep(0.1)
sat.tap(ENTER)
check("Enter opens what's in front when there's nothing to shoot", until(lambda: any(t.startswith("down 162") for t in told(one))))
sat.held.put((FIRE, True))                                     # the pretend engine has something in its sights while you hold that
time.sleep(0.1)
shots = sat.live.story.s.ammo
sat.held.put((FIRE, False))
sat.tap(ENTER, 0.15)
check("...and shoots when there is", until(lambda: sat.live.story.s.ammo < shots))
sat.held.put((15, True))
sat.held.put((15, False))
check("Tab: the map", until(lambda: sat.live.story.s.automap) and sat.right())
sat.tap(15)
until(lambda: not sat.live.story.s.automap)
sat.tap(LETTER["m"])
check("so does m, without the engine hearing an m as well", until(lambda: sat.live.story.s.automap) and "down 109 1" not in told(one)
      and not any(t.startswith("down 109") for t in told(one)))
sat.tap(15)
sat.tap(LETTER["x"])
check("dead: a flash, and an offer", until(lambda: sat.live.was_dead) and sat.right() and "one of us" in sat.live.story.caption)
sat.tap(ENTER)
check("Enter: the level again, from the start", until(lambda: not sat.live.story.s.dead) and sat.live.story.s.health == 100 and sat.right())
sat.tap(LETTER["x"])
until(lambda: sat.live.was_dead)
sat.tap(USE)
check("Space does the same", until(lambda: not sat.live.story.s.dead) and sat.right())
sat.tap(LETTER["c"])
check("the end of the level: a tally, waiting for you", until(lambda: sat.live.story.s.state == E.TALLY) and until(
    lambda: (sat.ink() == ~np.asarray(D.tally(sat.live.story.s, "E1M1", "The Lobby"), dtype=bool)).all()))
sat.picture("tally")
sat.keys.put("enter")
check("...then the next one", until(lambda: sat.live.story.s.map == 2) and sat.right())

# the pause page
sat.tap(ESC)
time.sleep(0.3)
sat.picture("pause")
shows = sat.chip.shows
n = len(sat.chip.fulls)
for k in ("down", "enter"):
    sat.keys.put(k)
check("Esc: paused, and Save here saves", until(lambda: D.note(one, D.YOURS)) and D.note(one, D.YOURS)["map"] == 2)
for k in ("down", "down", "right"):
    sat.keys.put(k)
check("longer pushes, from there", until(lambda: sat.live.o.push == 48) and D.settings()["push"] == 48)
for k in ("down", "right"):
    sat.keys.put(k)
check("every line, all the time, if you'd rather", until(lambda: sat.live.o.lines and D.settings().get("lines")) and until(lambda: "lines 2" in told(one)))
time.sleep(0.3)
check("...all on the same quick pushes: the panel's own refresh stays out of it", len(sat.chip.fulls) == n and sat.chip.shows > shows)
for k in ("down", "right"):
    sat.keys.put(k)
check("time only when you move", until(lambda: sat.live.o.still))
sat.keys.put("esc")
time.sleep(0.6)
sec = sat.live.story.s.seconds, len(told(one))
time.sleep(0.5)
check("nothing moves until you do", sat.right() and sat.live.story.s.seconds == sec[0])
x = sat.live.story.eng.page.copy()
sat.tap(UP, 0.3)
check("...and then it does", sat.right() and not np.array_equal(x, sat.live.story.eng.page))
sat.tap(LETTER["v"])
time.sleep(0.4)
sat.keys.put("enter")
check("the end of the game: a last page, then home", sat.over() and sat.live.why == "" and not sat.chip.powered and sat.chip.sins == [])
T.Turbo.leave = real_leave
check(f"no dot is left more than a push or two out of balance ({charges[-1]:.0f} ms)", charges[-1] < 200)

fresh()
sat = Sat(D.Order(one))
sat.playing()
sat.tap(LETTER["n"])
check("the engine falls over: the shell gets its panel back, and why", sat.over() and "wheels came off" in sat.live.why and not sat.chip.powered
      and sat.chip.lut is None)
fresh()
sat = Sat(D.Order(one))
sat.playing()
sat.live.closing = True
check("closed some other way: it stops", sat.over(5) and not sat.chip.powered)
fresh()
D.SCRUB_AFTER_S, was = 0.5, D.SCRUB_AFTER_S
sat = Sat(D.Order(one))
sat.playing()
n = len(sat.chip.fulls)
check("after long enough, the ink gets a rest and a scrub", until(lambda: len(sat.chip.fulls) >= n + 2, 8))
D.SCRUB_AFTER_S = was
time.sleep(0.5)
sat.keys.put("enter")
check("...and then you carry on", sat.right() and sat.leave() and sat.chip.sins == [])


def leftovers(ms, depth):
    """Everything black that was white and the other way about, on slow ink that had gone all the way over: how much is missing after?"""
    chip = fake_ssd1683.Chip(black_ms=105, waste_ms=4, dead_ms=1, quick_ms=1)
    make_panel(chip)
    t = T.Turbo(__import__("waveshare_epd.epd4in2_V2", fromlist=["EPD"]).EPD())
    t.enter()
    t.quick = True
    was = np.zeros((300, 400), bool)
    was[:, ::3] = True
    chip.ink[:] = was
    t.start(ms // 8, 5, depth, shown=was)
    t.settle(~was)
    t.leave()
    return float(np.abs(chip.ink - ~was).max())


check("nothing's left printed underneath, however short the pushes", all(leftovers(ms, T.finish(ms)) < 0.02 for ms in D.PUSHES))
check("...as it was when a dot got two pushes of 24 and that was that", leftovers(24, 2) > 0.5)

# --- the keyboard ------------------------------------------------------------------------------------------------------------
kb, got = Keyboard(), []
kb.watch = lambda *a: got.append(a)
for code, v in ((103, 1), (103, 2), (103, 2), (42, 1), (103, 0), (42, 0)):
    kb.raw(code, v)
check("held means held: down and up, no repeats, shift too", got == [(103, True), (42, True), (103, False), (42, False)] and kb.events.qsize() == 3)


# --- in the shell --------------------------------------------------------------------------------------------------------------
def shell(size=(400, 300), **kw):
    return Shell(configmod.Config(**{"panel": "mock", "inbox": "off", "timezone": "off", "senses": "off", **kw}), size)


def key(sh, *names, shift=False):
    for n in names:
        sh.handle(KeyEvent(30, n, n if len(n) == 1 else None, shift=shift))
        sh.render()


fresh()
for size in ((400, 300), (264, 176), (250, 122), (296, 128), (200, 200), (800, 480), (640, 384)):
    sh = shell(size)
    app = sh.open_app("doom")
    sh.render()
    sh.img.convert("L").save(f"{OUT}/title-{size[0]}.png")
    app.tick(0)
    until(lambda: app.preview is not None, 3)
    sh.render()
    key(sh, "enter")
    key(sh, "right", "up", "enter", "2")
    still = app.still
    x0, y0, x1, y1 = app.box
    pic = still.picture() if still else None
    fits = still and pic.width <= x1 - x0 + 1 and pic.height <= y1 - y0 + 1 - 16
    sh.img.convert("L").save(f"{OUT}/still-{size[0]}.png")
    check(f"{size[0]}x{size[1]}: a move at a time, {pic.width}x{pic.height}" if still else f"{size}: didn't start: {app.why}", fits)
    if size == (400, 300) and still:
        before = still.story.s.seconds, still.story.eng.page.tobytes()
        time.sleep(0.3)
        sh._tick()
        check("...time doesn't pass by itself", (still.story.s.seconds, still.story.eng.page.tobytes()) == before)
        for _ in range(6):
            key(sh, "up")
        check("...but it does when you walk", still.story.s.seconds > before[0])
        key(sh, "x")
        check("...a letter that isn't a move does nothing", not still.story.s.dead)
        still.story.step(1, [("x", True)])
        key(sh, "enter")
        check("...dead: Enter starts the level again", still.story.s.health == 100 and not still.story.s.dead)
        still.story.step(1, [("c", True)])
        sh.render()
        key(sh, "enter")
        check("...and on to the next", still.story.s.map == 2)
        key(sh, "f1")
        check("...F1 is still the ghost menu", sh.menu)
        key(sh, "f1")
        sh.open_app("clock")
        sh.handle(KeyEvent(30, "s", None, alt=True))
        sh.render()
        x0, y0, x1, y1 = app.box
        check("...in split view it shrinks to fit", sh.split and still.picture().width <= x1 - x0 + 1 < 220)
        sh.handle(KeyEvent(30, "s", None, alt=True))
        sh._switch(sh.apps.index(app))
        sh.render()
        check("...and grows back", still.picture().size == (320, 200))
        key(sh, "esc")
        check("Esc: back to the title page, with somewhere to carry on from", app.still is None and sh.apps and app.rows()[0][0] == "continue"
              and app.rows()[0][2] == "E1M2, 100 health")
        key(sh, "enter")
        check("...and Enter does", app.still.story.s.map == 2)
        app.still.story.eng.p.kill()
        key(sh, "up")
        check("if the engine dies, it says so and the shell carries on", app.still is None and "gave up" in app.why)
        sh.render()
        key(sh, "down", "right")
        key(sh, "down", "right")
        check("the rows can be changed", app.wad.file == "two.wad" and D.settings()["wad"] == "two.wad")
        key(sh, "esc")
        check("Esc again leaves", app not in sh.apps)
        check("it's remembered which levels you were on", sh.open_app("doom").wad.file == "two.wad")
        D.remember(wad="PRETEND.wad")
    sh.stop()

# getting ready, from the page
E.built = lambda: False
shutil.move(f"{HOME}/doom", f"{HOME}/away")
sh = shell()
app = sh.open_app("doom")
sh.render()
sh.img.convert("L").save(OUT + "/setup.png")
check("nothing here yet: it says what it needs", app.missing() == ["engine", "levels"] and app.hint().startswith("enter: get ready"))
gate = threading.Event()
real_build, real_fetch = E.build, E.fetch


def build(say, stop):
    say(10, 83)
    gate.wait(5)
    if stop():
        raise E.Trouble("stopped")
    say(83, 83)
    E.built = lambda: True


def fetch(say, stop):
    say(5, 10)
    shutil.move(f"{HOME}/away", f"{HOME}/doom")


E.build, E.fetch = build, fetch
key(sh, "enter")
check("Enter: it gets on with it, and shows how far it's got", until(lambda: app.progress == ("engine", 10, 83)) and app.keeps_awake)
sh.render()
sh.img.convert("L").save(OUT + "/setup-busy.png")
gate.set()
check("...and then there's a game to play", until(lambda: not app.missing() and app.progress is None) and app.rows()[0][0] in ("play", "continue"))
E.built = lambda: False
E.build = lambda say, stop: (_ for _ in ()).throw(E.Trouble("d_main.c wouldn't compile"))
app.prepare()
check("if it can't be done, it says why", until(lambda: app.why == "d_main.c wouldn't compile"))
sh.render()
E.build, E.fetch, E.built = real_build, real_fetch, lambda: True
sh.stop()

# the whole way through: the shell lends its panel, and gets it back
fresh()
S.keep(KNOWN)
chip = fake_ssd1683.Chip(dead_ms=20, black_ms=30)
panel = make_panel(chip)
cfg = configmod.Config(inbox="off", timezone="off", senses="off", poll_ms=20, settle_ms=20)
sh = Shell(cfg, (400, 300))
sh.mirror = Mirror(ShellSource(sh), panel, 0, cfg)
stop = threading.Event()
threading.Thread(target=sh.mirror.run, args=(stop,), daemon=True).start()
app = sh.open_app("doom")
sh.render()
check("on the 4.2\" V2, time can run", app.quick() and any(r[0] == "still" for r in app.rows()))
key(sh, "enter")
check("Enter: the panel's borrowed, and the keyboard's listened to directly", until(lambda: chip.shows > 3) and sh.keyboard.watch is not None and app.grabs)
frames = sh.frame_no
for v in (1, 2, 2, 2, 0):
    sh.keyboard.raw(103, v)
    while not sh.keyboard.events.empty():
        sh.handle(sh.keyboard.events.get())
sh._dirty.clear()
sh.handle(KeyEvent(103, "up", None))
check("keys don't make the shell redraw a screen nobody can see", not sh._dirty.is_set())
check("...and reach the game", until(lambda: "up 173 1" in told(one) or any(t.startswith("up 173") for t in told(one))))
sh.keyboard.raw(1, 1)
sh.keyboard.raw(1, 0)
time.sleep(0.4)
for n in ("up", "enter"):
    sh.handle(KeyEvent(30, n, None))
check("leaving: the shell's screen is back", until(lambda: not app.grabs) and sh.keyboard.watch is None and until(
    lambda: chip.lut is None and not chip.powered and (chip.fulls[-1] == np.asarray(sh.img.convert("1"), dtype=bool)).mean() > 0.97 or sh.render()))
check("...with a place to carry on from, and nothing broken", app.rows()[0][0] == "continue" and chip.sins == [] and app.why == "")
stop.set()
sh.stop()
sh = shell()
row = [r for r in __import__("ghostink.shell.apps", fromlist=["x"]).AppsApp(sh).rows if r[2] == "doom"]
check("it's in the parts bay, with the games", len(row) == 1 and row[0][0] == "Doom")
sh.stop()

# --- the real thing ------------------------------------------------------------------------------------------------------------
E.program, E.built = program, built
folder = next((d for d in (os.environ.get("FREEDOOM"), "/usr/share/games/doom") if d and glob.glob(os.path.join(d, "freedoom1.wad"))), None)
if not (folder and E.compiler()):
    print("---  no levels here (FREEDOOM=folder), so the real engine wasn't tried")
else:
    shutil.rmtree(f"{HOME}/doom")
    os.symlink(folder, f"{HOME}/doom")
    t0 = time.time()
    E.build()
    check(f"the real engine builds ({time.time() - t0:.0f} s)", E.built())
    wad = next(w for w in E.wads() if w.file == "freedoom1.wad")
    check("the free levels have names", len(wad.levels) == 36 and wad.title(1, 1) == "Outer Prison" and wad.episodes == [1, 2, 3, 4])

    def walk(eng, n, keys):
        for i in range(n):
            eng.step(2, [(keys[i % len(keys)], i // len(keys) % 2 == 0)])
            yield eng

    a, b = [], []
    for out in (a, b):
        story = D.Story(D.Order(wad, 1, 1, 2))
        for e in walk(story.eng, 120, ["up", "left", "fire", "run", "right"]):
            out.append((e.page.tobytes(), e.state.health, e.state.ammo))
        story.close()
    check("the same keys make the same game, to the dot", a == b and len({p for p, _, _ in a}) > 60)
    eng = E.Engine(wad)
    eng.lines(2)
    eng.new(2, 1, 1)
    list(walk(eng, 60, ["up", "run"]))
    eng.step(1, [("up", False), ("run", False)])
    eng.save(0)
    kept_page, kept_state = eng.page.copy(), eng.state.health
    list(walk(eng, 40, ["left", "fire"]))
    eng.load(0)
    same = (np.unpackbits(eng.page) == np.unpackbits(kept_page)).mean()
    check(f"a save comes back where it was ({same:.0%} of the picture the same)", same > 0.93 and eng.state.health == kept_state)
    black = np.unpackbits(eng.page).mean()
    check(f"black and white, and some of each ({black:.0%} black)", 0.1 < black < 0.9)
    for blocks in (10, 7, 5, 3):
        eng.view(blocks)
        x, y, w, h = E.window(blocks)
        bits = np.unpackbits(eng.page, axis=1).copy()
        inside = bits[y:y + h, x:x + w].mean()
        bits[max(0, y - 1):y + h + 1, max(0, x - 1):x + w + 1] = 0
        check(f"the picture at size {blocks} is where we think it is", inside > 0.05 and not bits.any())
    eng.view(11)
    # walk straight: no bob, no sway
    eng.new(2, 1, 1)
    eng.step(30, [(k, False) for k in ("up", "run", "left", "fire")])
    gun = np.unpackbits(eng.page, axis=1)[165:200, 148:172].copy()
    eng.step(1, [("up", True)])
    check("the gun holds still while you walk", all((np.unpackbits(eng.step(2) and eng.page, axis=1)[165:200, 148:172] == gun).all() for _ in range(8)))
    eng.step(20, [("up", False)])

    def busy():
        return int((np.diff(np.unpackbits(eng.page, axis=1), axis=1) != 0).sum())
    turned = {}
    for how in (2, 3):                                          # the same turn, with every line and without
        eng.lines(how)
        eng.new(2, 1, 1)
        eng.step(30)
        eng.step(2, [("left", True)])
        eng.step(6)
        spin = [eng.step(2) and busy() for _ in range(8)]
        eng.step(2, [("left", False)])
        eng.step(9)
        eng.step(2)
        eng.step(2)
        turned[how] = sum(spin), eng.page.copy()
    check(f"fine lines go while you turn ({1 - turned[3][0] / turned[2][0]:.0%} less to draw), and come back when you stop",
          turned[3][0] < turned[2][0] * 0.85 and np.array_equal(turned[3][1], turned[2][1]))
    worst, flips, last = 0.0, [], None
    for m in (1, 3, 5, 7):
        eng.new(3, 1, m)
        for e in walk(eng, 80, ["up", "run", "left", "fire", "up", "use"]):
            t0 = time.perf_counter()
            e.step(2)
            worst = max(worst, time.perf_counter() - t0)
            p = np.unpackbits(e.page)
            if last is not None:
                flips.append((p != last).mean())
            last = p
    check(f"quick enough: {worst * 1000:.0f} ms at worst, {np.median(flips):.0%} of the dots change from one to the next", worst < 0.25)
    eng.close()
    # out by the exit, and on
    def leave_by(wad, episode, number):
        story = D.Story(D.Order(wad, episode, number, 1))
        try:
            story.eng.send(ord("X"))
            was, going = story.s.state, story.onward()
            return was, going, story.s.map, story.over
        finally:
            story.eng.close()
    phase2 = next(w for w in E.wads() if w.file == "freedoom2.wad")
    check("a level ends in a tally, and the next one follows", leave_by(wad, 1, 1) == (E.TALLY, True, 2, False))
    check("the last level of an episode is the end of it", leave_by(wad, 1, 8)[1::2] == (False, True))
    check("a page of story between levels isn't the end", leave_by(phase2, 1, 6) == (E.TALLY, True, 7, False))
    check("...but the thirtieth is", leave_by(phase2, 1, 30)[1::2] == (False, True))
    broken = f"{HOME}/broken.wad"
    make_wad(broken, ["E1M1"])
    check("a WAD with nothing in it: the engine's own words, not a hang", "gave up" in trouble(E.Engine, E.Wad(broken)))
    sat = Sat(D.Order(wad, 1, 1, 2), black_ms=40)
    sat.playing()
    sat.held.put((SHIFT, True))
    sat.tap(UP, 1.5)
    sat.tap(FIRE, 0.4)
    fps = sat.live.fps or sat.live.best_fps
    sat.picture("real")
    check("and live, on the pretend panel", sat.live.story.s.seconds >= 1 and sat.leave() and sat.chip.sins == [] and D.note(wad))

print("\nALL PASSED" if ok else "\nFAILURES")
sys.exit(0 if ok else 1)
