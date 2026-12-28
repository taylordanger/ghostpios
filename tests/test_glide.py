"""The pointer that keeps up with your hand (ghostink/glide.py), with a real shell and Waveshare's real driver in front of a
pretend controller (fake_ssd1683.py).

While the mouse is moving the glass gets a new picture for every push, and none of the panel's own refreshes. Whenever
it's had time to finish, the ink is the shell's picture dot for dot, pointer and all: during, after, whichever way up,
whatever else goes on. The panel goes back to its own settings without a flash and carries on from there. Chips that
aren't like the one this was written for are found out, and end up with ordinary refreshes. So do other panels, which
draw a pointer that's moved right away, and don't flash under it.

Run: python3 tests/test_glide.py
"""

import os
import random
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
os.environ["HOME"] = tempfile.mkdtemp(prefix="glide-")
os.environ.pop("XDG_CONFIG_HOME", None)

import fake_epdconfig  # noqa: E402
import fake_ssd1683  # noqa: E402
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

wire = fake_epdconfig.install(os.path.join(ROOT, "vendor"))

from ghostink import config as configmod  # noqa: E402
from ghostink import glide as GL  # noqa: E402
from ghostink import mirror as M  # noqa: E402
from ghostink.panels import turbo as T  # noqa: E402
from ghostink.panels import waveshare as WS  # noqa: E402
from ghostink.panels.base import logical_size  # noqa: E402
from ghostink.shell import gfx  # noqa: E402
from ghostink.shell import speedtest as S  # noqa: E402
from ghostink.shell.keys import KeyEvent  # noqa: E402
from ghostink.shell.ui import MENU_ROWS, Shell, ShellSource  # noqa: E402

WS._ensure_rpi_gpio_importable()
from waveshare_epd import epd4in2_V2  # noqa: E402

OUT = "/tmp/ghostink-glide-test"
os.makedirs(OUT, exist_ok=True)
# what the speed test found out about the panel this was written on
KNOWN = {"dead_ms": 14.0, "was_ms": 95.4, "quick": True, "black": 1, "panel": "waveshare-4in2-v2", "wire_20mhz": {"clean": True},
         "frame_ms": {"50": 20.0, "75": 13.33, "100": 10.0, "125": 8.0}}
M.LINGER_S = 0.5                                                     # nobody wants to wait four seconds every time
ok = True


def check(name, cond):
    global ok
    ok &= bool(cond)
    print(("PASS " if cond else "FAIL ") + name, flush=True)


def until(cond, s=8.0):
    end = time.monotonic() + s
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.01)
    return bool(cond())


class Desk:
    """A Pi with a panel on it, and a hand on the mouse."""

    def __init__(self, rotate=0, known=KNOWN, chip=None, name="waveshare-4in2-v2", glide=True, second=False, **cfg):
        if known is None:
            if os.path.exists(S.RESULTS):
                os.remove(S.RESULTS)
        else:
            S.keep(known)
        self.chip = fake_ssd1683.Chip(**{"dead_ms": 95, "quick_ms": 14, "black_ms": 90, "partial_s": 0.1, "full_s": 0.2, **(chip or {})})
        fake_ssd1683.install(wire, self.chip)
        self.panel = WS.WavesharePanel(name, WS.PROFILES["waveshare-4in2-v2"])
        self.panel._load = lambda: None
        self.panel._epd = epd4in2_V2.EPD()
        self.panel._epd.sleep = lambda: self.panel._epd.send_command(0x10)          # not for two seconds
        self.rotate = rotate
        self.cfg = configmod.Config(**{"inbox": "off", "timezone": "off", "senses": "off", "poll_ms": 50, "settle_ms": 60, "idle_cleanup_s": 0,
                                       "after_hours": 0, "sleep_after_s": 0, **cfg})
        self.sh = Shell(self.cfg, logical_size((400, 300), rotate))
        self.sh._tick = lambda: None                                   # no clocks changing under us
        self.mirror = M.Mirror(ShellSource(self.sh), self.panel, rotate, self.cfg)
        self.mirror.glide = GL.fit(self.panel) if glide else None
        self.sh.mirror = self.mirror
        self.stop = threading.Event()
        self.sh.render()
        self.sh.thread = threading.Thread(target=self.sh._run, daemon=True)
        self.sh.thread.start()
        self.thread = threading.Thread(target=self.mirror.run, args=(self.stop,), daemon=True)
        self.thread.start()
        until(lambda: self.mirror.done[1] and self.right())

    def ink(self):
        """What the glass shows, True for black, the way the shell sees it."""
        return np.rot90(self.chip.ink > 0.5, (self.rotate // 90) % 4)

    def wants(self):
        """What it ought to show, with the pointer whichever colour it had made up its mind to be."""
        look = ShellSource(self.sh)
        look.point.white = self.mirror.source.point.white
        return ~look.mono()

    def right(self):
        return (self.ink() == self.wants()).all()

    def move(self, dx, dy):
        self.sh.keyboard.move(dx / self.sh.mouse_speed, dy / self.sh.mouse_speed)

    def put(self, x, y):
        self.move(x - self.sh.px, y - self.sh.py)
        until(lambda: abs(self.sh.px - x) < 1 and abs(self.sh.py - y) < 1, 1)

    def stroll(self, s=1.0, speed=160, turn=0.0):
        """Round in circles, reported 125 times a second."""
        at, end = turn, time.perf_counter() + s
        while time.perf_counter() < end:
            at += speed * 0.008 / 60
            self.move(speed * 0.008 * np.cos(at), speed * 0.008 * np.sin(at))
            time.sleep(0.008)

    def back(self, s=5):
        """Is the panel on its own settings again?"""
        return until(lambda: not self.chip.powered and self.gliding() is False and self.memory(), s)

    def gliding(self):
        g = self.mirror.glide
        return bool(g and g.turbo and g.turbo.on)

    def memory(self):
        """Do both of the chip's memories hold what's on the glass?"""
        return all((self.chip.bits(r) == (self.chip.ink < 0.5)).all() for r in (0x24, 0x26))

    def off(self):
        self.stop.set()
        self.thread.join(5)
        self.sh.stop_event.set()
        self.sh.stop()
        return not self.thread.is_alive()


# --- keeping up ---------------------------------------------------------------------------------------------------------
d = Desk()
chip, sh = d.chip, d.sh
check("it starts the ordinary way: one full refresh", len(chip.fulls) == 1 and not chip.shows and d.right())
frame = sh.frame_no
t0 = time.perf_counter()
d.move(3, 2)
check("the first nudge shows within a fifth of a second", until(lambda: chip.shows, 0.2) and time.perf_counter() - t0 < 0.2)
shows = chip.shows
d.stroll(1.5)
rate = (chip.shows - shows) / 1.5
check(f"on the move there's a new picture nearly 20 times a second ({rate:.1f})", rate > 17)
check("...none of them the panel's own refreshes", len(chip.fulls) == 1 and not chip.partials)
check("...and the shell doesn't draw a frame for every one", sh.frame_no - frame <= 3)
check("when it stops, the ink's the picture, dot for dot", until(d.right, 1) and d.gliding())
check("...with the pointer in it", (d.wants() != ~np.asarray(sh.img, dtype=bool)).sum() > 60)
check("a few seconds later the panel has its own settings back, and both its memories right", d.back() and d.right())
check("...without a flash, or anything else to see", len(chip.fulls) == 1 and not chip.partials)
where = d.wants()
sh.handle(KeyEvent(30, "down", None))
sh.dirty()
check("the next ordinary refresh carries on from there", until(lambda: chip.partials and d.right(), 3) and len(chip.fulls) == 1
      and (d.wants() != where).any())
check("typing puts the pointer away", not sh.pointer_on)
powered = chip.switched_on
d.put(200, 150)
until(lambda: d.gliding() and d.right(), 2)
d.stroll(0.2)
check("a second go starts as quickly", chip.switched_on == powered + 1 and until(d.right, 1))

switched, rest, linger, T.REST_S, M.LINGER_S = chip.switched_on, T.REST_S, M.LINGER_S, 0.4, 5.0
time.sleep(0.3)                                                      # a dot can look right a push or two before it's finished
shows, at, end = chip.shows, d.sh.moused[0], time.monotonic() + 1.2
while time.monotonic() < end:
    sh.keyboard.move(0.01, 0)
    sh.keyboard.move(-0.01, 0)
    time.sleep(0.01)
check("a mouse that can't sit still, but isn't going anywhere, doesn't keep anything up", chip.shows == shows and sh.moused[0] == at and not chip.powered)
d.stroll(0.2)
check("...and the drive comes back on when it does", chip.switched_on == switched + 1 and until(d.right, 1))
T.REST_S, M.LINGER_S = rest, linger

# --- what else is going on -------------------------------------------------------------------------------------------------
partials = chip.partials
sh.keyboard.click("right")
check("a click shows at once: the menu", until(lambda: sh.menu and d.right(), 1) and chip.partials == partials)
frame = sh.frame_no
box = next(b for b, i in sh.hits["menu_items"] if i == MENU_ROWS[6])
d.put((box[0] + box[2]) // 2, (box[1] + box[3]) // 2)
check("a row lights up as you reach it", until(lambda: sh.menu_sel == MENU_ROWS[6] and d.right(), 1) and sh.frame_no > frame)
frame = sh.frame_no
d.move(4, 0)
until(d.right, 1)
check("...and moving about on it isn't a reason to draw it again", sh.frame_no == frame)
sh.keyboard.press(1)
until(lambda: not sh.menu and d.right(), 2)
d.move(5, 5)
sh.open_app("terminal")
sh.dirty()
check("a black window opens the same way", until(lambda: d.wants().mean() > 0.6 and d.right(), 2) and len(chip.fulls) == 1)
black = d.wants()
sh._remove(sh.apps[0])
d.move(5, 5)
sh.open_app("notes")
sh.dirty()
check("...and a white one over it, which is most of the page", until(lambda: d.wants().mean() < 0.3 and d.right(), 3)
      and (d.wants() != black).mean() > 0.6 and len(chip.fulls) == 1)
sh.go_home()
until(d.right, 3)
worn = d.mirror.partials
d.stroll(1.2)
check("moving the mouse wears the glass a little, not a lot", worn <= d.mirror.partials <= worn + 3)
check(f"nothing was ever said to a busy chip, no voltage changed, and every push is paid back {chip.sins[:3] or ''}", not chip.sins
      and chip.worst <= 5 * 32 + 1)
check("it stops when it's told", d.off() and not chip.powered)

# --- whichever way up ----------------------------------------------------------------------------------------------------
for rotate in (90, 180, 270):
    d = Desk(rotate=rotate)
    d.stroll(0.5)
    good = until(d.right, 1)
    good = good and d.back() and d.right()
    d.sh.handle(KeyEvent(30, "down", None))
    d.sh.dirty()
    check(f"turned {rotate}: right on the move, after, and after that", good and until(lambda d=d: d.chip.partials and d.right(), 3)
          and len(d.chip.fulls) == 1 and not d.chip.sins)
    d.off()
d = Desk()
d.stroll(0.3)
d.sh.turned = True
d.stroll(0.3)
check("held upside down half way", until(d.right, 2))
d.off()

# --- chips that are different -----------------------------------------------------------------------------------------------
d = Desk(chip={"plus_black": False}, known={**KNOWN, "black": 0})
d.stroll(0.4)
check("black's the other way round, and the speed test said so", until(d.right, 1) and d.back() and d.right())
d.off()
d = Desk(known=None)
shows = d.chip.shows
d.stroll(1.0)
check("nobody's run the speed test: it goes by the panel this was written on", d.chip.shows - shows > 14 and until(d.right, 1)
      and len(d.chip.fulls) == 1 and d.mirror.glide.able)
d.off()
d = Desk(chip={"swaps": False})
d.stroll(0.4)
check("a chip that doesn't swap its memories over", until(d.right, 1) and d.back() and d.right())
d.off()
busy, T.BUSY_LIMIT_S = T.BUSY_LIMIT_S, 0.4
for how in ("ignores", "hangs"):
    d = Desk(known=None, chip={"quick": how})
    d.stroll(0.2)
    until(lambda d=d: len(d.chip.fulls) == 2, 5)
    shows = d.chip.shows
    d.stroll(0.8)
    check(f"a chip that {how} when it's not switched on again: a full refresh, and then it is, every time",
          len(d.chip.fulls) == 2 and d.chip.shows - shows >= 3 and until(d.right, 2) and d.back() and d.mirror.glide.able)
    d.stroll(0.3)
    check("...and doesn't have to be found out again", until(d.right, 2) and len(d.chip.fulls) == 2 and not d.mirror.glide.misses)
    d.off()


for what, spoil in (("takes no notice of our table", "deaf"), ("goes on for far too long", "slow")):
    d = Desk(chip={"quick_ms": 400, "dead_ms": 400} if spoil == "slow" else {})
    d.chip.deaf = spoil == "deaf"
    if spoil == "deaf":
        d.chip._busy, stretch = (lambda s, b=d.chip._busy: b(0.3 if s == 0.05 else s)), None
    for _ in range(4):
        d.stroll(0.2)
        until(lambda d=d: not d.gliding() and d.right(), 4)
    n, partials = d.mirror.glide.misses, d.chip.partials
    d.stroll(0.5)
    check(f"a chip that {what}: two chances, and then ordinary refreshes", n == GL.CHANCES and not d.mirror.glide.able
          and until(lambda d=d: d.chip.partials > partials and d.right(), 2))
    d.off()
T.BUSY_LIMIT_S = busy
d = Desk()
done, late = T.Turbo.done, [0.3]


def dawdle(self):
    s = done(self)
    return s + late.pop() if s and late else s


T.Turbo.done = dawdle
d.stroll(0.3)
T.Turbo.done = done
check("a Pi that was busy elsewhere for a moment isn't the chip's fault", not late and until(d.right, 1) and not d.mirror.glide.misses
      and len(d.chip.fulls) == 1)
d.off()

# --- other people want the panel ----------------------------------------------------------------------------------------------
d = Desk()
d.stroll(0.3)
took = []


def borrow(show, panel):
    took.append((d.chip.powered, d.gliding()))
    show(Image.new("1", (400, 300), 0))
    took.append(d.ink().mean())


mover = threading.Thread(target=d.stroll, args=(1.2,))
mover.start()
time.sleep(0.2)
d.mirror.lend(borrow)
mover.join()
check("a game wants the panel in the middle of it: it's handed over switched off", until(lambda: len(took) == 2) and took[0] == (False, False))
check("...and comes back to the pointer", took[1] == 1 and until(d.right, 3))
fulls = len(d.chip.fulls)
mover = threading.Thread(target=d.stroll, args=(0.8,))
mover.start()
time.sleep(0.2)
d.mirror.request_full()
mover.join()
check("so does a full refresh, once", until(d.right, 3) and len(d.chip.fulls) == fulls + 1)
d.back()
d.panel.sleep()
fulls = len(d.chip.fulls)
d.stroll(0.3)
check("the panel's asleep and you touch the mouse: no flash, the pointer just moves", until(d.right, 2) and len(d.chip.fulls) == fulls
      and d.panel.awake and d.back() and d.right())
d.stroll(0.2)
d.sh.run_action("sleep")
check("Sleep panel, straight after moving: the last picture's up, and it sleeps", until(lambda: not d.panel.awake, 3) and d.right()
      and not d.chip.powered)
d.move(3, 3)
check("...till you touch something", until(lambda: d.panel.awake and d.right(), 3))
d.stroll(0.2)
until(d.right)
d.mirror.rest_after(d.sh.frame_no)
check("somebody wants this frame left up: it's asleep as soon as it's there", until(lambda: not d.panel.awake, 2) and d.right())
d.off()
tired, GL.TIRED_S = GL.TIRED_S, 0.5
d = Desk()
d.stroll(2.0)
check("push for long enough and the ink gets a proper refresh, even if you never let go", 2 <= len(d.chip.fulls) <= 5 and until(d.right, 2))
d.off()
GL.TIRED_S = tired
d = Desk(idle_cleanup_s=1, cleanup_min_partials=1)
d.stroll(1.3)
check("the screen's cleaned once you've been away for a while", until(lambda: len(d.chip.fulls) == 2 and not d.mirror.partials and d.right(), 4))
d.off()
d = Desk()
ticks = threading.Event()


def fidget():
    n = 0
    while not ticks.is_set():
        n += 1
        d.sh.toast, d.sh.toast_until = [f"{n}", "and counting"], time.monotonic() + 9
        d.sh.dirty()
        time.sleep(0.05)


threading.Thread(target=fidget, daemon=True).start()
d.stroll(0.4)
check("something that never stops changing doesn't keep it going after you've stopped", until(lambda: d.chip.partials > 1, 3) and not d.gliding())
ticks.set()
check("...and it's still right", until(d.right, 2))
d.off()

# --- ordinary refreshes ----------------------------------------------------------------------------------------------------------
d = Desk(pointer="plain", settle_ms=400, max_latency_ms=2000)
d.stroll(1.5)
check(f"switched off: a partial refresh at a time, without waiting for you to stop ({d.chip.partials} in 1.5 s)", d.chip.partials >= 8
      and not d.chip.shows and until(d.right, 1) and len(d.chip.fulls) == 1)
app = d.sh.open_app("speedtest")
d.sh.dirty()
until(lambda: app._plate and d.right(), 3)
pane = d.sh._pane_at(200, 150, 0)["content"]
x0, y0, x1, y1 = app._plate
d.put(pane[0] + (x0 + x1) // 2, pane[1] + (y0 + y1) // 2)
d.sh.keyboard.click()
check("...and on again, with a click, from the speed test's page", until(lambda: d.sh.quick_pointer() and d.cfg.pointer == "quick", 1))
d.stroll(0.4)
check("...from the next time you move, and it's remembered", d.chip.shows > 5 and until(d.right, 1)
      and configmod.load([configmod.state_path()]).pointer == "quick")
d.sh.keyboard.press(25)
check("P does it too", until(lambda: d.sh.quick_pointer() is False, 1) and configmod.load([configmod.state_path()]).pointer == "plain")
shows, partials = d.chip.shows, d.chip.partials
d.stroll(0.8)
check("...there and then", d.chip.shows - shows <= 7 and d.chip.partials > partials and not d.gliding() and until(d.right, 2))
d.off()
os.remove(configmod.state_path())
d = Desk(glide=False, full_every=5, settle_ms=60)
d.stroll(1.0)
n = len(d.chip.fulls)
check("a panel that can't: no flash under the mouse, though one's due", d.chip.partials > 5 and n == 1 and until(d.right, 1))
time.sleep(M.STROLL_S + 0.1)
d.sh.handle(KeyEvent(30, "down", None))
d.sh.dirty()
check("...it comes with the next thing that changes", until(lambda: len(d.chip.fulls) == n + 1 and d.right(), 2))
d.off()
d = Desk(glide=False, settle_ms=400, max_latency_ms=2000)
d.sh.keyboard.click("right")
until(lambda: d.sh.menu and d.right(), 3)
rows = [b for b, i in d.sh.hits["menu_items"]]
d.put((rows[1][0] + rows[1][2]) // 2, rows[1][1] + 3)
partials = d.chip.partials
for _ in range(100):
    d.move(0, (rows[12][1] - rows[1][1]) / 100)
    time.sleep(0.01)
check("...and the menu's rows light up on the way past, not once you've stopped", d.chip.partials - partials >= 5 and until(d.right, 2))
d.off()
d = Desk(glide=False)
app = d.sh.open_app("speedtest")
d.sh.render()
check("...and it isn't offered a switch", d.sh.quick_pointer() is None and app._plate is None and "pointer" not in app.hint())
d.off()
check("only the 4.2 inch V2 can", GL.fit(type("P", (), {"name": "waveshare-2in9-v2", "slot": 0})()) is None
      and GL.fit(type("P", (), {"name": "waveshare-4in2-v2", "slot": 1})()) is None)

# --- the pointer itself --------------------------------------------------------------------------------------------------------------
p = gfx.Pointer()
paper, night = np.ones((60, 60), dtype=bool), np.zeros((60, 60), dtype=bool)
p.stamp(paper, 20, 20)
p.stamp(night, 20, 20)
check("black on white, and white on black", not paper[21, 20] and paper[19, 19] and night[21, 20] and not night[19, 19]
      and (~paper).sum() == night.sum() == p.arrow.sum())
for x, y in ((0, 0), (59, 59), (59, 0), (0, 59), (-30, 5), (5, 90)):
    p.stamp(np.ones((60, 60), dtype=bool), x, y)
grey = np.indices((60, 60)).sum(0) % 2 == 0
changes = 0
for x in range(5, 45):
    was = p.white
    p.stamp(grey.copy(), x, 20)
    changes += p.white != was
check("over dots it makes up its mind", changes <= 1)
Image.fromarray(np.hstack([paper, night]).astype(np.uint8) * 255).resize((720, 360), 0).save(OUT + "/pointer.png")


class Dev:
    def __init__(self):
        self.said = []

    def __getattr__(self, name):
        return lambda *a: self.said.append((name, *a))


dev = Dev()
WS._SpiOn(dev, 0, 1).open(0, 0)
check("the data line's closed before it's opened again, which its library leaves to us", dev.said == [("close",), ("open", 0, 1)])

# --- a restless afternoon ----------------------------------------------------------------------------------------------------------
seed = int(sys.argv[1]) if len(sys.argv) > 1 else 7
rnd = random.Random(seed)
d = Desk(chip={"partial_s": 0.03, "full_s": 0.05}, full_every=12)
bad, checked = [], 0
for turn in range(60):
    what = rnd.choice(["move", "move", "move", "wheel", "click", "right", "home", "menu", "type", "app", "wait", "full", "bar"])
    if what == "move":
        d.stroll(rnd.uniform(0.02, 0.35), rnd.choice((30, 200, 900)), rnd.uniform(0, 6))
    elif what == "wheel":
        d.sh.keyboard.mouse("wheel", steps=rnd.choice((-1, 1)))
    elif what == "click" and d.sh.py > 40 and not d.sh.menu:
        d.sh.keyboard.mouse("up", button="left")
    elif what == "right":
        d.sh.keyboard.click("right")
    elif what == "home":
        d.sh.go_home()
    elif what == "menu":
        d.sh.keyboard.press(59)
    elif what == "type":
        d.sh.keyboard.press(rnd.choice((103, 108, 105, 106)))
    elif what == "app":
        if len(d.sh.apps) > 3:
            d.sh._remove(d.sh.apps[0])
        d.sh.open_app(rnd.choice(("notes", "files", "apps", "stats", "clock", "ghostie")))
        d.sh.dirty()
    elif what == "wait":
        time.sleep(rnd.choice((0.05, 0.3, 0.8)))
    elif what == "full":
        d.mirror.request_full()
    elif what == "bar":
        d.put(rnd.randrange(400), rnd.randrange(16))
    if turn % 3 == 2:
        checked += 1
        if not until(d.right, 4):
            bad.append((turn, what, int((d.ink() != d.wants()).sum())))
check(f"sixty things at random (seed {seed}): the ink always ends up right {bad or ''}", not bad and checked == 20)
check("...and the chip was never spoken to out of turn", not d.chip.sins)
check("...nor given up on", d.mirror.glide.able and not d.mirror.glide.misses)
d.back()
check("...and got its own settings back", d.memory() or until(d.memory, 3))
d.off()

print("\nALL PASSED" if ok else "\nFAILURES")
sys.exit(0 if ok else 1)
