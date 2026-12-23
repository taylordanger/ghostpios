"""The panel speed test, on a pretend controller (fake_ssd1683.py) through
Waveshare's real driver.

Whichever way round the real chip turns out to be, the test finds out and the
picture comes out right. It leaves the drive on between pushes if the chip
allows it, and notices if it doesn't. The voltages are never touched, nobody
speaks while the chip's busy, every push is paid back, and however it ends
(finished, stopped, unplugged, or on a panel that ignores us) the shell gets
its panel back scrubbed and on its own settings.

Run: python3 tests/test_turbo.py
"""

import json
import os
import queue
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
os.environ["HOME"] = tempfile.mkdtemp(prefix="turbo-")

import fake_epdconfig  # noqa: E402
import fake_ssd1683  # noqa: E402
import numpy as np  # noqa: E402

wire = fake_epdconfig.install(os.path.join(ROOT, "vendor"))

from ghostink import config as configmod  # noqa: E402
from ghostink.mirror import Mirror  # noqa: E402
from ghostink.panels import turbo as T  # noqa: E402
from ghostink.panels import waveshare as WS  # noqa: E402
from ghostink.shell import speedtest as S  # noqa: E402
from ghostink.shell.keys import KeyEvent  # noqa: E402
from ghostink.shell.ui import Shell, ShellSource  # noqa: E402

ok = True
OUT = "/tmp/ghostink-turbo-test"
os.makedirs(OUT, exist_ok=True)


def check(what, cond):
    global ok
    print(("ok   " if cond else "FAIL ") + what)
    ok = ok and bool(cond)


def refused(*a):
    try:
        T.table(*a)
        return False
    except ValueError:
        return True


# --- the table ---------------------------------------------------------------------------------------------------------
t = T.table((T.PLUS, T.HOLD, T.HOLD, T.MINUS), 5, 4)
stock = __import__("waveshare_epd.epd4in2_V2", fromlist=["EPD"]).EPD.LUT_ALL if WS._ensure_rpi_gpio_importable() is None else []
check("227 bytes, laid out like Waveshare's own", len(t) == 227 and len(stock) == 233
      and all(t[(b * 6 + g) * 7 + k] == 1 for b in range(5) for g in range(6) for k in (0, 5, 6)))
check("the common electrode rests; two programs push opposite ways", t[1] == 5 and t[43] == 0x45 and t[169] == 0x85)
check("a longer push than makes sense is cut short", T.table((1, 2, 0, 0), 500)[1] == T.MAX_PUSH_FRAMES)
check("the voltage nobody uses, and made-up speeds, are refused", refused((3, 0, 0, 0), 5) and refused((1, 0, 0, 0), 5, 9)
      and refused((1, 0), 5))

S.WALK_S, S.LOOP_FPS = 0.7, 30
real_sleep = time.sleep


class Person(queue.Queue):
    """Sits in front of the pretend panel and answers what's on it."""

    def __init__(self, chip, says="3", stop_at=None):
        super().__init__()
        self.chip, self.says, self.stop_at = chip, says, stop_at
        self.asked, self.page, self.square = [], "", 0.0

    def get(self, *a, **k):
        q = self.page
        self.asked.append(q)
        if len(self.asked) > 200:
            raise RuntimeError(f"stuck on {q}")
        if self.stop_at and self.stop_at in q:
            return "esc"
        if q == "boxes":
            real_sleep(0.3)
            dark = [self.chip.ink[y:y + 60, x + 20:x + 60].mean() for y in (80, 160) for x in (0, 200)]
            self.dark = dark
            if max(dark) < 0.5:
                return "0"
            n = int(np.argmax(dark))
            return str(4 - n if getattr(self, "upside", False) else n + 1)
        if "SQUARE" in q:
            return "y" if self.seen_square else "n"
        if "HOW WAS IT" in q:
            return self.says
        if "SPECKLES" in q:
            return "n"
        return "enter"


def sit(says="3", stop_at=None, upside=False, known=None, **chip_kw):
    """The whole test, on a chip like that. `known` is what's in the results file beforehand."""
    if os.path.exists(S.RESULTS):
        os.remove(S.RESULTS)
    if known:
        S.keep(known)
    chip = fake_ssd1683.Chip(**chip_kw)
    fake_ssd1683.install(wire, chip)
    panel = WS.WavesharePanel("waveshare-4in2-v2", WS.PROFILES["waveshare-4in2-v2"])
    panel._load = lambda: None
    panel._epd = __import__("waveshare_epd.epd4in2_V2", fromlist=["EPD"]).EPD()
    who = Person(chip, says, stop_at)
    who.upside, who.seen_square = upside, False
    charges = []
    q0, b0, set0, start0, r0 = S.question, S.boxes_page, T.Turbo.settle, T.Turbo.leave, S.results_page

    def question(title, lines):
        who.page = title
        return q0(title, lines)

    def boxes():
        who.page = "boxes"
        return b0()

    def settle(self, black):
        set0(self, black)
        if black.shape == (300, 400) and black.sum() == 120 * 120:
            c = chip.ink
            who.seen_square = c[100:200, 150:250].mean() > 0.9 and c[:80].mean() < 0.05

    def leave(self):
        start0(self)
        if self.blocks is not None:
            charges.append(float(np.abs(chip.charge).max()))

    def results(out):
        who.page = "results"
        return r0(out)
    S.question, S.boxes_page, T.Turbo.settle, T.Turbo.leave, S.results_page = question, boxes, settle, leave, results
    S.time.sleep = lambda s: None if s > 0.1 else real_sleep(s)
    test = S.Test(who, panel.name, flip=upside)

    def show(img):
        mono = np.asarray(img.convert("1"), dtype=bool)
        panel.show_full(panel.encode(mono[::-1, ::-1] if upside else mono))
    try:
        test(show, panel)
    finally:
        S.question, S.boxes_page, T.Turbo.settle, T.Turbo.leave, S.results_page = q0, b0, set0, start0, r0
        S.time.sleep = real_sleep
    return chip, who, test, charges


T.Turbo.measure.__defaults__ = (2,)                             # the clock's a good one here
MANY = len(S.plan({"frame_ms": {5: 8.0}}))


def back_to_normal(chip):
    last = chip.fulls[-3:]
    return chip.lut is None and not chip.powered and last[0].all() and not last[1].any() and last[2].all() and chip.speeds[-1] <= 4_000_000


# --- every way round the chip might be ---------------------------------------------------------------------------------
for plus in (True, False):
    for backwards in (True, False):
        chip, who, test, charges = sit(plus_black=plus, backwards=backwards)
        runs = test.out["runs"]
        name = f"black is {'+' if plus else '-'}, programs {'last' if backwards else 'first'} to first"
        check(f"{name}: works it out, and finishes", not test.why and len(runs) == MANY and who.seen_square)
        check("...never touching a voltage, never talking over it", chip.sins == [])
        check("...every push paid back by the end of each walk", len(charges) > 8 and max(charges[1:]) < 0.5)
        check("...and scrubbed, reset, powered down", back_to_normal(chip))
fps = {(r["method"], r["push_ms"]): r["fps"] for r in runs}
print("     " + ", ".join(f"{m} {p} ms: {v}/s" for (m, p), v in fps.items()))
check("it measured the chip: 25 ms of dead time switching on each time, 4 leaving it on, and all four speeds",
      abs(test.out["was_ms"] - 25) < 3 and abs(test.out["dead_ms"] - 4) < 3 and test.out["quick"]
      and set(test.out["frame_ms"]) == {"50", "75", "100", "125"} and abs(test.out["frame_ms"]["100"] - 10) < 1)
check("the drive goes on once a walk, not once a push", chip.switched_on < 20 and chip.shows > 100)
check("shorter pushes really are faster", runs[-1]["push_ms"] < runs[0]["push_ms"] / 4 and runs[-1]["fps"] > runs[0]["fps"] * 2)
check("every nudge is finished off", all(r["depth"] == T.finish(r["push_ms"]) and (r["push_ms"] - T.WASTE_MS) * r["depth"] >= T.CROSSING_MS * 0.9
                                         for r in runs if r["method"] == "nudge"))
check("the results are kept", json.load(open(S.RESULTS))["runs"] == runs and test.out["wire_20mhz"]["clean"])
check("the data line never goes past what the chip's rated for", max(chip.speeds) <= 20_000_000)
S.results_page(test.out).save(OUT + "/results.png")

chip, who, test, _ = sit(rate_works=False)
check("if the speed byte turns out to do nothing, it says so by the clock and works at the stock speed",
      not test.why and set(test.out["frame_ms"]) == {"50"} and all(r["how"][2] == T.STOCK_RATE for r in test.out["runs"]))
chip, who, test, _ = sit(upside=True)
check("mounted upside down", not test.why and who.seen_square)

# --- leaving the drive on ----------------------------------------------------------------------------------------------
busy, T.BUSY_LIMIT_S = T.BUSY_LIMIT_S, 0.8
for quick, what in (("ignores", "won't push unless it's switched on each time"), ("hangs", "jams when it isn't switched on each time"),
                    ("nothing", "keeps time but pushes nothing")):
    chip, who, test, _ = sit(quick=quick)
    check(f"a chip that {what}: done the old way instead", not test.why and not test.out["quick"] and who.seen_square
          and len(test.out["runs"]) == MANY and abs(test.out["dead_ms"] - 25) < 3 and chip.sins == [])
T.BUSY_LIMIT_S = busy

# --- what it already knows ---------------------------------------------------------------------------------------------
before = {"when": "2026-12-22 19:49", "panel": "waveshare-4in2-v2", "runs": [], "dead_ms": 95.4, "box": 4,
          "frame_ms": {"50": 20.19, "75": 13.42, "100": 10.09, "125": 8.05}, "wire_20mhz": {"clean": True, "fps": 5.9}}
chip, who, test, _ = sit(known=before)
check("the last version's results: it remembers which box, and that the fast wire's clean", not test.why and "boxes" not in who.asked
      and not any("SPECKLES" in q for q in who.asked) and 20_000_000 in chip.speeds and test.out["box"] == 4 and test.out["quick"])
chip, who, test, _ = sit(known=before, plus_black=False)
check("...but if that box is wrong now, it asks again", not test.why and "boxes" in who.asked and test.out["box"] != 4 and who.seen_square)
met = S.Sitting(who, "x")
t = T.Turbo(__import__("waveshare_epd.epd4in2_V2", fromlist=["EPD"]).EPD())
who.asked = []
m = met.meet(None, t)
check("once met, a panel isn't asked about again", not who.asked and t.quick and t.blocks and set(m["frame_ms"]) == {2, 3, 4, 5})

# --- the ways it can end -----------------------------------------------------------------------------------------------
for stop in ("boxes", "SQUARE", "CORRIDOR", "HOW WAS IT", "SPECKLES"):
    chip, who, test, _ = sit(stop_at=stop)
    check(f"Esc at '{stop.lower()}': stopped, and back to normal", test.why == "stopped" and back_to_normal(chip) and not chip.sins)
os.remove(S.RESULTS)
real = fake_ssd1683.Chip.__init__


def deaf(self, *a, **k):
    real(self, *a, **k)
    self.deaf = True


fake_ssd1683.Chip.__init__ = deaf
chip, who, test, _ = sit()
check("a panel that ignores the table: gives up before pushing anything", "ignored" in test.why and not chip.powered
      and "boxes" not in who.asked)
fake_ssd1683.Chip.__init__ = real
busy, T.BUSY_LIMIT_S = T.BUSY_LIMIT_S, 0.3
go = fake_ssd1683.Chip._go


def jam(self):
    go(self)
    if self.shows == 60:
        self.shows += 1
        self.busy_until = time.perf_counter() + 0.6             # hangs, then comes back
fake_ssd1683.Chip._go = jam
chip, who, test, _ = sit()
check("it hangs halfway: we notice, stop, and put it right", "stopped answering" in test.why and back_to_normal(chip))
fake_ssd1683.Chip._go, T.BUSY_LIMIT_S = go, busy
limit, S.INK_LIMIT_S = S.INK_LIMIT_S, 1.0
chip, who, test, _ = sit()
check("there's a limit to how long the ink gets pushed", not test.why and len(test.out["runs"]) < 4)
S.INK_LIMIT_S = limit

# --- from the shell ----------------------------------------------------------------------------------------------------
chip = fake_ssd1683.Chip()
fake_ssd1683.install(wire, chip)
panel = WS.WavesharePanel("waveshare-4in2-v2", WS.PROFILES["waveshare-4in2-v2"])
panel._load = lambda: None
panel._epd = __import__("waveshare_epd.epd4in2_V2", fromlist=["EPD"]).EPD()
cfg = configmod.Config(inbox="off", timezone="off", senses="off", poll_ms=20, settle_ms=20)
sh = Shell(cfg, (400, 300))
sh.mirror = Mirror(ShellSource(sh), panel, 0, cfg)
stop = threading.Event()
threading.Thread(target=sh.mirror.run, args=(stop,), daemon=True).start()


def until(cond, s=8):
    end = time.monotonic() + s
    while time.monotonic() < end:
        if cond():
            return True
        real_sleep(0.02)
    return False


def key(name):
    sh.handle(KeyEvent(30, name, name if len(name) == 1 else None))
    sh.render()


app = sh.open_app("speedtest")
sh.render()
sh.img.convert("L").save(OUT + "/app.png")
check("it's an app, and says it can run here", app.ready() == "")
key("enter")
check("Enter: the panel's borrowed, and the chip has our table", until(lambda: chip.shows > 0))
key("f1")
check("every key is the test's while it runs, F1 too", app.grabs and not sh.menu)
key("esc")
check("Esc: the shell has its panel back", until(lambda: not app.grabs) and until(
    lambda: chip.lut is None and not chip.powered and (chip.fulls[-1] == np.asarray(sh.img.convert("1"), dtype=bool)).mean() > 0.97))
check("...and says what happened", app.test.why == "stopped")
key("esc")
check("Esc again leaves", not sh.apps)
stop.set()
sh.stop()
plain = Shell(configmod.Config(panel="mock", inbox="off", timezone="off", senses="off"), (400, 300))
app = plain.open_app("speedtest")
plain.handle(KeyEvent(28, "enter", None))
plain.render()
check("on any other panel it only explains itself", app.ready() and app.test is None and not app.grabs)
plain.stop()
for w, h in ((264, 176), (250, 122), (800, 480), (640, 384)):
    p = Shell(configmod.Config(panel="mock", inbox="off", timezone="off", senses="off"), (w, h))
    p.open_app("speedtest")
    p.render()
    p.img.convert("L").save(f"{OUT}/app-{w}.png")
    p.stop()
check("the corridor is drawn quicker than any panel could show it", (lambda t0: [S.corridor(i / 10) for i in range(50)] and
      (time.perf_counter() - t0) / 50 < 0.02)(time.perf_counter()))

print("\nALL PASSED" if ok else "\nFAILURES")
sys.exit(0 if ok else 1)
