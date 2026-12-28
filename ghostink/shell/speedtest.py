"""Panel speed test: how fast can the 4.2" go before the picture turns to soup?

It borrows the panel from the shell, works out how the controller behaves (one
question for you, the rest by stopwatch), then walks down the same corridor
again and again, each time pushing the ink for less. After each walk you say
how it looked. The answers, and the measured speeds, are kept in
~/.local/share/ghostink/speedtest.json and on the last screen.

What's being compared is in ../panels/turbo.py: one push per picture (`pulse`),
or several small ones the picture can change its mind between (`nudge`).

`Sitting` is the part anything else that drives the panel this way needs too
(doom.py): asking you things on a screen the shell isn't running, and getting
to know the panel once and remembering it.
"""

import json
import logging
import math
import os
import queue
import time

import numpy as np
from PIL import Image, ImageDraw

from ..mirror import guarded
from ..panels import turbo as T
from . import deck, gfx
from .appbase import App
from .gfx import B, F12, F12B, F14B, Wt

log = logging.getLogger("ghostink.speedtest")

W, H = T.W, T.H
RESULTS = os.path.expanduser("~/.local/share/ghostink/speedtest.json")
WALK_S = 6.0                      # one walk down the corridor
INK_LIMIT_S = 240                 # of actual pushing, however many times you say "again"
LOOP_FPS = 60
VERDICTS = {"3": "good", "2": "playable", "1": "soup"}


# ============================================================================================================
# The corridor. Solid black and white only: dither is the first thing a weak push loses.
def corridor(t):
    """What you see `t` seconds in, 400 by 300, as a PIL picture."""
    im = Image.new("1", (W, H), Wt)
    d = ImageDraw.Draw(im)
    view = 248
    cx, cy = 200 + int(26 * math.sin(t * 1.7)), 118 + int(5 * math.sin(t * 9))
    z0 = t * 2.2                                              # tiles walked

    def ring(z):
        s = 190 / max(0.25, z)
        return cx - s * 1.25, cy - s * 0.80, cx + s * 1.25, cy + s * 0.85
    d.rectangle((0, 0, W, cy), fill=B)                        # the ceiling is lost in the dark
    far = 9
    cells = [(k, k - z0) for k in range(int(z0) + far, int(z0) - 1, -1)]
    for k, z in cells:                                         # back to front, a tile at a time
        near, back = max(0.28, z), z + 1
        if back <= 0.28:
            continue
        ax0, ay0, ax1, ay1 = ring(near)
        bx0, by0, bx1, by1 = ring(back)
        dark = k % 3 == 0                                      # every third tile is an open side passage
        d.polygon([(ax0, ay1), (ax1, ay1), (bx1, by1), (bx0, by1)], fill=B if k % 2 else Wt)
        d.polygon([(ax0, ay0), (ax1, ay0), (bx1, by0), (bx0, by0)], fill=B)
        for fx, bx, side in ((ax0, bx0, -1), (ax1, bx1, 1)):
            d.polygon([(fx, ay0), (bx, by0), (bx, by1), (fx, ay1)], fill=B if dark else Wt, outline=B)
            if not dark and abs(fx - bx) > 14:                 # a stripe along the wall, and its edge
                for a, b in ((0.42, 0.50),):
                    d.polygon([(fx, ay0 + (ay1 - ay0) * a), (bx, by0 + (by1 - by0) * a), (bx, by0 + (by1 - by0) * b),
                               (fx, ay0 + (ay1 - ay0) * b)], fill=B)
                d.line((bx, by0, bx, by1), fill=B, width=max(1, int(6 / max(0.6, z))))
        if z > 0.5:                                             # a lamp in the ceiling
            lw = (bx1 - bx0) * 0.12
            d.polygon([(cx - lw * 1.3, by0 - (by0 - ay0) * 0.5), (cx + lw * 1.3, by0 - (by0 - ay0) * 0.5),
                       (cx + lw, by0), (cx - lw, by0)], fill=Wt)
    # Something's coming the other way, stepping side to side
    left = WALK_S - t % WALK_S
    mz = 0.75 + left * 0.95
    s = 190 / mz
    mx, foot, tall = cx + math.sin(t * 3.1) * s * 0.55, cy + s * 0.85, s * 1.15
    _monster(d, mx, foot, tall, t)
    d.rectangle((0, view, W, H), fill=B)                      # the cockpit
    d.line((0, view + 1, W, view + 1), fill=Wt, width=2)
    gun = 200 + int(8 * math.sin(t * 4.5))
    d.polygon([(gun - 26, view), (gun - 12, view - 52), (gun + 12, view - 52), (gun + 26, view)], fill=B, outline=Wt)
    d.rectangle((gun - 5, view - 62, gun + 5, view - 48), fill=B, outline=Wt)
    return im


def _monster(d, x, foot, h, t):
    """Horns, a grin and long arms: made to read as a shape at any size."""
    w = h * 0.34
    top = foot - h
    e = max(2, h * 0.025)

    def blob(pts, fill):
        d.polygon([(x + u * w, top + v * h) for u, v in pts], fill=fill)
    swing = 0.10 * math.sin(t * 6)
    body = [(-0.5, .22), (-1.0, .34), (-1.25, .62 + swing), (-1.0, .66 + swing), (-.72, .46), (-.62, .72), (-.70, 1.0), (-.18, 1.0),
            (-.08, .78), (.08, .78), (.18, 1.0), (.70, 1.0), (.62, .72), (.72, .46), (1.0, .66 - swing), (1.25, .62 - swing), (1.0, .34),
            (.5, .22), (.52, .06), (.86, -.08), (.62, .13), (.34, .02), (-.34, .02), (-.62, .13), (-.86, -.08), (-.52, .06)]
    pts = [(x + u * w, top + v * h) for u, v in body]
    d.line(pts + pts[:2], fill=Wt, width=int(e * 3), joint="curve")
    d.polygon(pts, fill=B)
    for s in (-1, 1):
        blob([(s * .10, .13), (s * .36, .08), (s * .34, .16), (s * .14, .18)], Wt)
    blob([(-.34, .22), (.34, .22), (.22, .31), (.11, .25), (0, .32), (-.11, .25), (-.22, .31)], Wt)


def cockpit_label(im, big, small):
    d = ImageDraw.Draw(im)
    gfx.big_text(im, (62, 258), big, scale=2, invert=True)
    d.text((388, 262), small, font=F14B, fill=Wt, anchor="ra")
    d.text((388, 280), "PANEL SPEED TEST", font=F12, fill=Wt, anchor="ra")
    return im


# ============================================================================================================
def frames_for(m, rate, ms):
    """How many frames at `rate` come closest to `ms` of pushing."""
    return max(1, min(T.MAX_PUSH_FRAMES, round(ms / m["frame_ms"][rate])))


def plan(m):
    """[(method, frames, rate, depth)] to try, gentle to rude, from what `measure` found."""
    fine = max(m["frame_ms"])                                  # the quickest speed that's real: the finest steps

    def nudge(ms):
        n = frames_for(m, fine, ms)
        return "nudge", n, fine, T.finish(n * m["frame_ms"][fine])
    out = [("pulse", frames_for(m, fine, total), fine, 1) for total in (100, 70)]
    out += [nudge(ms) for ms in (64, 48, 40, 32, 24, 16)]
    seen, keep = set(), []
    for o in out:                                               # a slow panel may round two of them together
        if o not in seen:
            seen.add(o)
            keep.append(o)
    return keep


def kept():
    """What earlier sittings found out about this panel. {} if nothing did."""
    try:
        with open(RESULTS, encoding="utf-8") as fh:
            out = json.load(fh)
        return out if isinstance(out, dict) else {}
    except (OSError, ValueError):
        return {}


def keep(out):
    try:
        os.makedirs(os.path.dirname(RESULTS), exist_ok=True)
        with open(RESULTS + ".tmp", "w", encoding="utf-8") as fh:
            json.dump(out, fh, indent=1)
        os.replace(RESULTS + ".tmp", RESULTS)
    except OSError as exc:
        log.info("couldn't keep the results: %s", exc)


class Quit(Exception):
    pass


class Sitting:
    """Someone in front of a borrowed panel. `keys` brings key names from the
    shell, and everything here runs on the mirror's thread."""

    LIGHT_WORK_S = 0                                          # pushing less than this only earns one white screen after

    def __init__(self, keys, name="", flip=False, clock=time.perf_counter):
        self.keys, self.name, self.flip, self.clock = keys, name, flip, clock
        self.why = ""

    def ask(self, show, img, allowed):
        """An ordinary clean screen, and one of the keys it offers. Esc gives up."""
        self.quitting()                                       # anything pressed before now was about something else
        show(img)
        return self._key(allowed)

    def quitting(self):
        while not self.keys.empty():
            if self.keys.get_nowait() == "esc":
                raise Quit

    def _key(self, allowed):
        """A key, with the panel left as it is."""
        while True:
            k = self.keys.get()
            if k == "esc":
                raise Quit
            if k in allowed:
                return k

    def __call__(self, show, panel):
        t = None
        try:
            t = T.open_turbo(panel, self.flip)
            self._sit(show, t)
        except Quit:
            self.why = "stopped"
        except Exception as exc:  # noqa: BLE001  the shell gets its panel back whatever happens
            log.exception("borrowed panel")
            self.why = str(exc)[:80] or type(exc).__name__
        finally:
            try:
                if t is not None:
                    t.leave()
            except Exception as exc:  # noqa: BLE001  the full refresh below resets the chip anyway
                log.info("leaving turbo: %s", exc)
            if t is not None and t.driven_s:                   # scrub: the panel's own full refreshes, both ways
                for shade in (Wt, B, Wt) if t.driven_s > self.LIGHT_WORK_S else (Wt,):
                    show(Image.new("1", (W, H), shade))
            self._after()

    def _sit(self, show, t):
        raise NotImplementedError

    def _after(self):
        pass

    # -- getting to know the panel ----------------------------------------------------------------------------------
    def meet(self, show, t, again=False):
        """What this panel's chip does, with `t` set up to match: the dict from
        Turbo.measure. Known already, unless it's to be done `again`.

        The stopwatch finds out most of it. Which way is black takes someone
        looking, once: `_arrow`."""
        old = kept()
        m = None if again else self.known(old)
        black = old.get("black") if m else None
        if m is None:
            show(notice("LISTENING TO THE PANEL", "Timing the chip. Nothing should move for ten seconds or so."))
            guarded(t.enter)
            m = t.measure()
            t.leave()
        t.quick = m["quick"]
        if black not in (0, 1):
            black = self._arrow(show, t, m)
            if black is None and t.quick:                       # it kept time and moved nothing: it wants switching on for every push
                t.quick = m["quick"] = False
                m["dead_ms"] = m["was_ms"]
                black = self._arrow(show, t, m)
            if black is None:
                raise RuntimeError("no arrow turned up: this panel doesn't take our pushes")
            for gone in ("box", "proven"):                      # how it used to ask, which you could get wrong without knowing
                old.pop(gone, None)
            old.update(self.facts(m), black=black, panel=self.name)
            keep(old)
        t.black = black
        return m

    @staticmethod
    def facts(m):
        return {"dead_ms": round(m["dead_ms"], 1), "was_ms": round(m["was_ms"], 1), "quick": m["quick"],
                "frame_ms": {T.RATE_HZ[r]: round(v, 2) for r, v in m["frame_ms"].items()}}

    @staticmethod
    def known(old):
        """`facts` the other way round, or None if they're not all there."""
        try:
            m = {k: old[k] for k in ("dead_ms", "was_ms", "quick")}
            m["frame_ms"] = {r: old["frame_ms"][str(hz)] for r, hz in T.RATE_HZ.items() if str(hz) in old["frame_ms"]}
        except (KeyError, TypeError):
            return None
        return m if m["frame_ms"].get(T.STOCK_RATE) else None

    def _arrow(self, show, t, m):
        """1 or 0, for `Turbo.black`, or None if pushing does nothing.

        Two arrows get pushed opposite ways, and only the one that went black can be seen. So there's no
        wrong answer to give: if it's not the one we meant, then we had black the wrong way round. The pushes
        stay well away from the words."""
        show(arrow_page())
        guarded(t.enter)
        fine = max(m["frame_ms"])
        frames = frames_for(m, fine, 40)
        t.start(frames, fine, T.finish(frames * m["frame_ms"][fine]))
        t.either(arrow(-1), arrow(1))
        t.leave()
        self.quitting()                                         # there was nothing to see until now, so that wasn't the answer
        k = self._key(("left", "right", "n"))
        return None if k == "n" else t.black if k == "left" else 1 - t.black


class Test(Sitting):
    """The whole speed test."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.out = {}
        self.runs = []

    def _after(self):
        if self.runs:
            self.save()

    def save(self):
        self.out["runs"] = self.runs
        keep(self.out)

    # -- the sitting --------------------------------------------------------------------------------------------------
    def _sit(self, show, t):
        m = self.meet(show, t, again=True)
        self.out = dict(kept(), when=time.strftime("%Y-%m-%d %H:%M"))
        clean = (self.out.get("wire_20mhz") or {}).get("clean")
        self.ask(show, question("NOW THE CORRIDOR", ["Six seconds at a time, faster each time.", "Then say how it looked.", "",
                                                     "space  start      esc  stop at any point"]), (" ", "space", "enter"))
        film = [~np.packbits(np.asarray(corridor(i / LOOP_FPS), dtype=bool), axis=1) for i in range(int(WALK_S * LOOP_FPS))]
        runs = plan(m)
        i, hz = 0, 20_000_000 if clean else 10_000_000
        while i < len(runs):
            how = runs[i]
            fps = self.walk(show, t, film, how, hz, f"{i + 1}/{len(runs)}")
            k = self.ask(show, question(f"{how[0].upper()}, {fps:.1f} A SECOND. HOW WAS IT?", [
                "3  good: I could read everything", "2  playable: smeary, but I knew what I was looking at",
                "1  soup", "", "r  show me again"]), "123r")
            if t.driven_s > INK_LIMIT_S:
                break
            if k == "r":
                continue
            self.note(how, m, fps, VERDICTS[k])
            i += 1
        best = self.best()
        if best is not None and not clean and t.driven_s <= INK_LIMIT_S:       # again, with the data line at its rated top speed
            how = tuple(best["how"])
            fps = self.walk(show, t, film, how, 20_000_000, "wire")
            k = self.ask(show, question("SAME AGAIN, FASTER WIRE. ANY SPECKLES OR TEARS?", [
                "n  no, it looked the same", "y  yes, there was junk on it"]), "ny")
            self.out["wire_20mhz"] = {"clean": k == "n", "fps": round(fps, 1)}
        self.save()
        self.ask(show, results_page(self.out), (" ", "space", "enter"))

    def note(self, how, m, fps, verdict):
        method, frames, rate, depth = how
        push = frames * m["frame_ms"][rate]
        self.runs.append({"method": method, "push_ms": round(push), "depth": depth, "fps": round(fps, 1),
                          "to_black_ms": round(1000 / fps * (depth - 1) + push + m["dead_ms"]), "verdict": verdict,
                          "how": list(how), "quick": m["quick"]})
        self.save()

    def best(self):
        """The fastest one you called good, or failing that, playable."""
        for v in ("good", "playable"):
            runs = [r for r in self.runs if r["verdict"] == v]
            if runs:
                return max(runs, key=lambda r: r["fps"])
        return None

    def walk(self, show, t, film, how, hz, tag):
        """Six seconds of corridor at one setting. Returns pictures a second."""
        method, frames, rate, depth = how
        label = cockpit_label(Image.new("1", (W, H), B), method.upper(), tag)
        bar = ~np.packbits(np.asarray(label, dtype=bool), axis=1)[252:]
        show(Image.new("1", (W, H), Wt))
        guarded(t.enter, hz)
        t.start(frames, rate, depth, window=(0, 0, W, 248))
        n, t0 = 0, self.clock()
        while (now := self.clock() - t0) < WALK_S:
            t.nearly(0.004)
            pic = film[min(len(film) - 1, int(now * LOOP_FPS))].copy()
            pic[252:] = bar
            n += bool(t.step(pic))
            self.quitting()
        took = self.clock() - t0
        t.settle(pic)
        time.sleep(0.6)
        t.settle(np.zeros((H, W), bool))                      # back to white by the same road, so the charge comes out even
        t.leave()
        return n / took


# -- pages, shown with the panel's own ordinary refresh ----------------------------------------------------------------
def _page(title):
    im = Image.new("1", (W, H), Wt)
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, W, 22), fill=B)
    d.text((10, 4), title, font=F14B, fill=Wt)
    return im, d


def notice(title, text):
    im, d = _page(title)
    for i, ln in enumerate(gfx.wrap(text, 370)):
        d.text((14, 120 + i * 15), ln, font=F12, fill=B)
    return im


def question(title, lines):
    im, d = _page(title)
    for i, ln in enumerate(lines):
        key, gap, rest = ln.partition("  ")
        y = 70 + i * 30
        if gap and len(key) <= 5:
            w = int(d.textlength(key, font=F14B)) + 14
            d.rectangle((24, y - 3, 24 + w, y + 18), outline=B, width=2)
            d.text((31, y), key, font=F14B, fill=B)
            d.text((34 + w, y + 1), rest, font=F12B, fill=B)
        else:
            d.text((24, y), ln, font=F12B, fill=B)
    d.text((388, 282), "esc: stop and go home", font=F12, fill=B, anchor="ra")
    return im


def arrow_page():
    im, d = _page("ONE QUICK QUESTION")
    for i, ln in enumerate(("The panel's about to print an arrow, all by itself.", "Press the arrow key that points the same way.")):
        d.text((24, 40 + i * 20), ln, font=F12B, fill=B)
    d.text((24, 282), "n: nothing turned up", font=F12, fill=B)
    d.text((388, 282), "esc: stop and go home", font=F12, fill=B, anchor="ra")
    return im


def arrow(way):
    """The dots of a fat arrow in that page's empty half, -1 for left (and on the left) or 1 for right."""
    im = Image.new("1", (W, H), 0)
    ImageDraw.Draw(im).polygon([(200 + way * x, 178 + y) for x, y in
                                ((165, 0), (95, -62), (95, -28), (30, -28), (30, 28), (95, 28), (95, 62))], fill=1)
    return np.asarray(im, dtype=bool)


def results_page(out):
    im, d = _page("HOW FAST YOUR PANEL GOES")
    cols = ((14, "METHOD"), (84, "PUSH"), (142, "TO BLACK"), (216, "PER SECOND"), (306, "YOU SAID"))
    for x, t in cols:
        d.text((x, 28), t, font=F12B, fill=B)
    y = 44
    best = max((r for r in out["runs"] if r["verdict"] == "good"), key=lambda r: r["fps"], default=None) or \
        max((r for r in out["runs"] if r["verdict"] == "playable"), key=lambda r: r["fps"], default=None)
    for r in out["runs"]:
        on = r is best
        if on:
            deck.bar(d, (8, y - 1, 392, y + 13))
        ink = Wt if on else B
        for (x, _), t in zip(cols, (r["method"], f"{r['push_ms']} ms", f"{r['to_black_ms']} ms", f"{r['fps']:.1f}", r["verdict"])):
            d.text((x, y), t, font=F12B if on else F12, fill=ink)
        y += 16
    y = max(y + 6, 208)
    wire = out.get("wire_20mhz")
    was = f", not {out['was_ms']}" if out.get("quick") else ""
    lines = [f"Dead time a push: {out['dead_ms']} ms{was}.  A frame: " +
             ", ".join(f"{v} ms at {k} Hz" for k, v in out["frame_ms"].items())]
    if wire:
        lines.append(f"Data line at 20 MHz: {'clean' if wire['clean'] else 'junk, stay at 10'}, {wire['fps']} a second.")
    lines += ["Kept in ~/.local/share/ghostink/speedtest.json", "Take a photo of this one. Enter goes home."]
    for ln in [w for t in lines for w in gfx.wrap(t, 372)][:6]:
        d.text((14, y), ln, font=F12, fill=B)
        y += 14
    return im


# ============================================================================================================
class SpeedTestApp(App):
    title = "speed test"
    kind = "speedtest"
    dark = True

    def __init__(self, shell):
        super().__init__(shell)
        self.test = None
        self.keys = queue.Queue()
        self.done = False
        self._plate = None                                    # where the pointer's switch is, inside our box

    @property
    def grabs(self):
        return self.test is not None and not self.done

    @property
    def keeps_awake(self):
        return self.grabs

    def ready(self):
        """'' if it can run here, or why not."""
        m = self.shell.mirror
        if m is None or not T.supported(m.panel):
            return 'This one\'s only for the Waveshare 4.2" V2, on a real Pi.'
        if m.rotate % 180:
            return "Turn the panel back to landscape first (rotate = 0)."
        return ""

    def hint(self):
        return ("enter: start  " if not self.ready() else "") + ("p: pointer  " if self.shell.quick_pointer() is not None else "") + "esc: back"

    def key(self, ev):
        if self.grabs:
            self.keys.put(ev.char.lower() if ev.char and ev.char.strip() else ev.name)
            return False                                      # the panel's not the shell's to draw on just now
        if ev.name == "enter" and not self.ready():
            self.keys = queue.Queue()
            m = self.shell.mirror
            self.test, self.done = Test(self.keys, m.panel.name, flip=m.rotate % 360 == 180), False

            def sit(show, panel):
                try:
                    self.test(show, panel)
                finally:
                    self.done = True
                    self.shell.dirty()
            self.shell.mirror.lend(sit)
            return True
        if ev.name == "p" and self.shell.quick_pointer() is not None:
            self.shell.switch_pointer()
            return True
        return False

    def mouse(self, kind, x, y, button=""):
        if kind != "down" or button != "left" or self.grabs or self._plate is None:
            return False
        x0, y0, x1, y1 = self._plate
        if x0 <= x <= x1 and y0 <= y <= y1:
            self.shell.switch_pointer()
            return True
        return False

    def close(self):
        self.keys.put("esc")                                  # closed some other way: hand the panel back

    def saved(self):
        out = kept()
        return out if out.get("runs") and out.get("when") else None

    def draw(self, img, d, box, focused):
        x0, y0, x1, y1 = box
        wide = x1 - x0 >= 340 and y1 - y0 >= 200
        tx = x1 - 172 if wide else x1
        deck.heading(d, x0, y0, tx, "PANEL SPEED TEST")
        out = self.saved()
        no = self.ready()
        lines = ["Pushes the ink faster than it's meant to go, to see where the picture falls apart.", "",
                 "You'll walk down the same corridor eight times and say how each one looked. Five minutes or so.", "",
                 "The voltages stay as they are, the pushes are kept even, and it scrubs the panel after. It's still "
                 "harder on the ink than reading a book.", ""]
        if self.test is not None and self.test.why:
            lines = [f"It stopped: {self.test.why}.", "The panel's back on its own settings.", ""] + lines[2:4]
        lines.append(no or "Enter starts it. Esc stops it at any point.")
        foot = self._switch(d, box, wide)
        y = y0 + 20
        for t in [w for ln in lines for w in (gfx.wrap(ln, tx - x0) or [""])]:
            if y + 13 > (y1 if wide else foot):
                break
            d.text((x0, y), t, font=F12B if t.startswith(("Enter starts", "It stopped")) else F12, fill=B)
            y += 13
        if not wide:
            return
        if out is None:
            pic = corridor(3.6).resize((160, 120), Image.BOX).convert("L").point(lambda v: 255 if v > 110 else 0).convert("1")
            img.paste(pic, (x1 - 160, y0 + 20))
            deck.keep((x1 - 160, y0 + 20, x1 - 1, y0 + 139))
            return
        d.text((x1 - 160, y0), f"LAST TIME, {out['when'][5:10]}", font=F12B, fill=B)
        for i, r in enumerate(out["runs"][:min(12, (foot - y0 - 24) // 15)]):
            d.text((x1 - 160, y0 + 20 + i * 15), f"{r['method']} {r['push_ms']}ms", font=F12, fill=B)
            d.text((x1, y0 + 20 + i * 15), f"{r['fps']:.1f}/s {r['verdict']}", font=F12, fill=B, anchor="ra")

    def _switch(self, d, box, wide):
        """The other thing a quick panel's good for. Returns how far down everything else can go."""
        x0, y0, x1, y1 = box
        on = self.shell.quick_pointer()
        self._plate = None
        if on is None:
            return y1
        left, top = (x1 - 160 if wide else x0), y1 - 38
        d.text((left, top + 3), "QUICK POINTER", font=F12B, fill=B)
        d.text((left, top + 23), "Keeps up with your hand." if on else "Hops along behind you.", font=F12, fill=B)
        px0, py0, px1, py1 = plate = (left + 108, top, left + 160, top + 18)
        d.polygon([(px0, py0), (px1 - 5, py0), (px1, py0 + 5), (px1, py1), (px0 + 5, py1), (px0, py1 - 5)], fill=B if on else Wt, outline=B)
        d.text(((px0 + px1) // 2, (py0 + py1) // 2 + 1), "ON" if on else "OFF", font=F12B, fill=Wt if on else B, anchor="mm")
        self._plate = plate[0] - x0, plate[1] - y0, plate[2] - x0, plate[3] - y0
        return top - 6
