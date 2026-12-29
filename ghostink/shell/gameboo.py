"""Game Boo: Game Boy and Super Nintendo cartridges, on paper.

There's a machine for each. The Game Boy is our own (../boo, in C, and
../boo_engine.py). The Super Nintendo is bsnes, with an artist of ours looking
over its shoulder (../../vendor/bsnes, and ../super_engine.py). Both know what's
scenery, who's a character and what's a panel laid over the top, and that's what
makes them fit for ink: the page holds still and you walk across it (and goes
with the game when it moves its own camera), fades don't happen, and nothing
flickers (boo/ink.c and bsnes/ghost/art.c say how).

  live    on the Waveshare 4.2" V2: a borrowed panel, pushed by hand (live.py),
          with the game filling most of it
  still   anywhere big enough. Press something and the game carries on until the
          page settles, then you get an ordinary refresh. Fine for anything
          that waits its turn

Where you'd got to is kept when you stop, when you pause, and every minute or
so, and R takes back up to a minute of whatever just happened to you.
"""

import json
import logging
import os
import queue
import threading
import time

import numpy as np
from PIL import Image, ImageDraw

from .. import boo_engine as E
from .. import cartridges
from .. import super_engine as S
from ..mirror import guarded
from ..panels import turbo as T
from . import deck, gfx
from .appbase import App
from .gfx import B, F12, F12B, Wt
from .live import AUTOSAVE_S, ESC, H, LESS, MORE, PUSH_MS, PUSHES, W, LiveGame, Menu, bits
from .pet import draw_ghost

log = logging.getLogger("ghostink.gameboo")

YOURS = 1                                # save slots: 0 is your place, kept for you, and 1 is when you ask
MOST = 6                                 # pictures of the game to one push. Slower than that and the world slows down
SPEEDS = ((1.0, "full"), (0.75, "three quarters"), (0.5, "half"))
FAST = 4
AHEAD_MOST = 6                           # pictures to guess ahead. More, and you'd see it change its mind
CAMERAS = ((E.PAGES, "holds still"), (E.STEPS, "in steps"), (E.FOLLOWS, "slides"))
SHADES = ((E.FOUR, "all four"), (E.COMIC, "comic"), (E.WOODCUT, "woodcut"))
SCRUB_PUSHED_S = 380                     # of actual pushing: ten minutes of something busy, or an evening of something calm
PHOTOS = os.path.expanduser("~/Pictures/gameboo")
TW, TH = 160, 144                        # the picture on a headstone, whatever it's a picture of

# Keys, by Linux's numbers: held means held. Arrows or WASD, then X and Z the way round they were
PAD = {103: E.UP, 17: E.UP, 108: E.DOWN, 31: E.DOWN, 105: E.LEFT, 30: E.LEFT, 106: E.RIGHT, 32: E.RIGHT,
       45: E.A, 37: E.A, 57: E.A, 44: E.B, 36: E.B, 28: E.START, 96: E.START, 14: E.SELECT, 15: E.SELECT, 54: E.SELECT,
       305: E.A, 307: E.A, 304: E.B, 308: E.B, 315: E.START, 314: E.SELECT}
OURS = {ESC: "pause", 316: "pause", 46: "camera", 47: "shades", 25: "photo"}
BACK, HURRY = (19, 310), (33, 311)       # R and F, or a controller's shoulders. (Its triggers, on a machine that has shoulders)
# and by name, for a move at a time
NAMED = {"up": E.UP, "w": E.UP, "down": E.DOWN, "s": E.DOWN, "left": E.LEFT, "a": E.LEFT, "right": E.RIGHT, "d": E.RIGHT, "x": E.A, "k": E.A,
         "space": E.A, "z": E.B, "j": E.B, "enter": E.START, "backspace": E.SELECT, "tab": E.SELECT}
# The other one has six buttons where that had two. X and Z are still A and B, the keys over them (S and A) are the buttons over
# those (X and Y), and the ones over them (Q and W) are the shoulders
SUPER_PAD = {103: S.UP, 108: S.DOWN, 105: S.LEFT, 106: S.RIGHT, 45: S.A, 44: S.B, 57: S.B, 31: S.X, 30: S.Y, 16: S.L, 17: S.R,
             28: S.START, 96: S.START, 14: S.SELECT, 15: S.SELECT, 54: S.SELECT,
             305: S.A, 304: S.B, 307: S.X, 308: S.Y, 310: S.L, 311: S.R, 315: S.START, 314: S.SELECT}
SUPER_NAMED = {"up": S.UP, "down": S.DOWN, "left": S.LEFT, "right": S.RIGHT, "x": S.A, "z": S.B, "space": S.B, "s": S.X, "a": S.Y, "q": S.L,
               "w": S.R, "enter": S.START, "backspace": S.SELECT, "tab": S.SELECT}


class Kind:
    """What's different about a machine, as far as the page and the keyboard are concerned."""

    def __init__(self, engine, title, pad, named, back, hurry, edges, letters, hint):
        self.E, self.title, self.pad, self.named, self.back, self.hurry = engine, title, pad, named, set(back), set(hurry)
        self.edges = edges                                            # dots of paper either side, when the scenery doesn't reach that far
        self.letters, self.hint = letters, hint                       # which key's which
        self.arrows = engine.UP, engine.DOWN, engine.LEFT, engine.RIGHT


BOO = Kind(E, "GAME BOO", PAD, NAMED, BACK, HURRY, (40, 40), (("X", "A"), ("Z", "B")), "arrows, x: A  z: B  enter: start  r: take it back  f: wait  esc: stop")
SUPER = Kind(S, "SUPER BOO", SUPER_PAD, SUPER_NAMED, (19, 312), (33, 313), (30, 29),
             (("X", "A"), ("Z", "B"), ("S", "X"), ("A", "Y"), ("Q", "L"), ("W", "R")), "x: A  z: B  s: X  a: Y  q w: L R  enter: start  r: back  f: wait  esc: stop")


def kind_of(cart):
    return SUPER if isinstance(cart, S.Cart) else BOO


def everything():
    """Every cartridge for either, the ones you played last at the front, and then ours."""
    out = E.carts() + S.carts()
    names = [c.name.lower() for c in out]
    out = [cartridges.longer(c) if names.count(name) > 1 else c for c, name in zip(out, names)]
    when = {c.key: c.note().get("when", "") for c in out}
    out.sort(key=lambda c: (c.free not in (E.OURS, S.OURS), c.name.lower()))
    out.sort(key=lambda c: when[c.key], reverse=True)
    return out


# What the pause page says underneath. There's room for two lines
SAYS = {"crash": "The game fell over. Load a save, or start it again.", "break": "The panel's had a scrub. Ready when you are.",
        "again": "Its own saves are kept. Enter again to do it.", "saved": "Saved.", "unsaved": "Couldn't save. Is the card full?",
        "nothing": "There's no save of yours yet.", "push": "Longer is cleaner. Or press - and = as you play.",
        "far": "That's as far as it goes.", "speed": "Slower gives you longer to see it coming.",
        ("camera", E.PAGES): "You walk, and it turns when you run out of it.", ("camera", E.STEPS): "A little at a time. Nothing's ever off the edge.",
        ("camera", E.FOLLOWS): "Like the real thing. Smearier.", ("shades", E.FOUR): "Every shade the game has, as dots.",
        ("shades", E.COMIC): "Pale things go white. Bolder.", ("shades", E.WOODCUT): "Black and white and nothing else. Least smear."}


def settings():
    try:
        with open(os.path.join(E.HOME, "settings.json"), encoding="utf-8") as fh:
            out = json.load(fh)
        return out if isinstance(out, dict) else {}
    except (OSError, ValueError):
        return {}


def remember(**kw):
    out = dict(settings(), **kw)
    try:
        os.makedirs(E.HOME, exist_ok=True)
        path = os.path.join(E.HOME, "settings.json")
        with open(path + ".tmp", "w", encoding="utf-8") as fh:
            json.dump(out, fh, indent=1)
        os.replace(path + ".tmp", path)
    except OSError as exc:
        log.info("settings: %s", exc)


def first_push():
    """How hard to push to start with: what you settled on here, or in Doom, which is the same ink."""
    from .doom import settings as doom_settings
    for s in (settings(), doom_settings()):
        if s.get("push") in PUSHES:
            return s["push"]
    return PUSH_MS


# ============================================================================================================
# Pictures
def greys(shades):
    """Shades as a grey picture, 0 for white to 3 for black."""
    return Image.fromarray((255 - 85 * shades.astype(np.int16)).astype(np.uint8), "L")


def inked(shades, scale=1):
    """The same in black and white, with the emulator's own patterns."""
    big = np.repeat(np.repeat(shades, scale, axis=0), scale, axis=1)
    y, x = np.indices(big.shape)
    need = np.array([[1, 9], [9, 2]])[y & 1, x & 1]
    return Image.fromarray(~((big >= need) & (big > 0) | (big == 3)))


def keep_photo(shades, name):
    """A picture in ~/Pictures/gameboo, big enough to look at. Its path."""
    os.makedirs(PHOTOS, exist_ok=True)
    safe = "".join(c for c in name if c.isalnum() or c in " -_").strip() or "photo"
    stem = os.path.join(PHOTOS, f"{safe} {time.strftime('%Y-%m-%d %H.%M.%S')}")
    path, n = stem + ".png", 2
    while os.path.exists(path):
        path, n = f"{stem} {n}.png", n + 1
    im = greys(shades)
    im.resize((im.width * 4, im.height * 4), Image.NEAREST).save(path)
    return path


def ribbon(d, x, y, ink):
    """A bookmark: there's somewhere to go back to."""
    d.polygon([(x, y), (x + 6, y), (x + 6, y + 10), (x + 3, y + 7), (x, y + 10)], fill=ink)


def thumb(shades):
    """The same, the size of a Game Boy's screen, if it wasn't."""
    if shades.shape == (TH, TW):
        return shades
    im = greys(shades)
    tall = round(im.height * TW / im.width)
    small = 255 - np.asarray(im.resize((TW, tall), Image.BOX), np.int16)
    out = np.zeros((TH, TW), np.uint8)
    top = (TH - tall) // 2
    out[top:top + tall] = (small + 42) // 85
    out[:top], out[top + tall:] = out[top], out[top + tall - 1]       # it's a little wider than it was tall. Let the edges run on
    return out


def key_cap(d, x, y, text, w=0):
    """A key, on paper. How wide it came out."""
    w = w or int(d.textlength(text, font=F12B)) + 7
    d.rounded_rectangle((x, y, x + w, y + 15), 3, outline=B, fill=Wt)
    d.line((x + 2, y + 16, x + w - 1, y + 16), fill=B)
    d.text((x + w // 2 + 1, y + 1), text, font=F12B, fill=B, anchor="ma")
    return w


def margins(kind, sprites):
    """What's on the paper either side of a game that doesn't fill it: Ghostie, looking on, and what the keys are."""
    im = Image.new("1", (W, H), Wt)
    d = ImageDraw.Draw(im)
    for y in range(0, H, 16):
        for x in range(0, W, 16):
            d.point((x, y), fill=B)
    x0 = W - kind.edges[1]
    mid = (x0 + W) // 2

    def named(middle, y, key, what):
        w = int(d.textlength(key, font=F12B)) + 7
        d.rectangle((middle - w // 2 - 1, y - 1, middle + w // 2 + 1, y + 31), fill=Wt)
        key_cap(d, middle - w // 2, y, key)
        d.text((middle, y + 19), what, font=F12, fill=B, anchor="ma")
    rest = [("Ent", "start"), ("Tab", "sel"), ("C", "page"), ("R", "back"), ("Esc", "stop")]
    n = len(kind.letters)
    d.rectangle((x0 + 1, 6, W - 1, 12 + 24 * n), fill=Wt)
    for i, (key, what) in enumerate(kind.letters):
        key_cap(d, mid - 14, 12 + i * 24, key, 14)
        d.text((mid + 10, 14 + i * 24), what, font=F12B, fill=B, anchor="ma")
    if n < 4:
        draw_ghost(im, sprites, "content", 4, 250, 2, 0)
        for i, (key, what) in enumerate(rest):
            named(mid, 76 + i * 44, key, what)
    else:                                                             # there's only room for so many down one side
        d.rectangle((0, 6, kind.edges[0] - 2, 12 + 44 * 3), fill=Wt)
        for i, (key, what) in enumerate(rest[2:]):
            named(kind.edges[0] // 2, 12 + i * 44, key, what)
        for i, (key, what) in enumerate(rest[:2]):
            named(mid, 40 + 24 * n + i * 44, key, what)
        if sprites:
            sprites.draw(im, "content", kind.edges[0] // 2, 294, 28)
        else:
            draw_ghost(im, sprites, "content", kind.edges[0] // 2 - 8, 274, 1, 0)
    return bits(im)


def headstone(img, d, box, title, shades, lines, sprites, mood="content"):
    """A cartridge, as a stone with the last thing you saw carved in it, and `lines` underneath that. If there's room it
    has some ground to stand in, and somebody visiting."""
    x0, y0, x1, y1 = box
    cx, arch = (x0 + x1) // 2, 22
    deep = y0 + 24 + TH + 8 + 13 * len(lines)
    if y1 - deep > 20:
        d.line((x0 - 6, y1 - 1, x1, y1 - 1), fill=Wt)
        for i in range(x0 - 6, x1, 7):                                # grass, a bit of it longer than the rest
            tall = 3 + (i * 37 >> 2) % 5
            d.line((i, y1 - 2, i + (i >> 1) % 3 - 1, y1 - 2 - tall), fill=Wt)
            d.line((i + 3, y1 - 2, i + 4, y1 - 5), fill=Wt)
        for u in (x0 + 14, x1 - 18):                                  # and someone's left flowers
            d.line((u, y1 - 2, u, y1 - 11), fill=Wt)
            d.rectangle((u - 2, y1 - 14, u + 2, y1 - 12), fill=Wt)
            d.rectangle((u - 1, y1 - 15, u + 1, y1 - 11), fill=Wt)
            d.point((u, y1 - 13), fill=B)
        y1 = max(deep, y1 - 21)
    d.rounded_rectangle((x0, y0, x1, y0 + 2 * arch + 40), arch, fill=Wt)
    d.rectangle((x0, y0 + arch + 6, x1, y1), fill=Wt)
    d.arc((x0 + 3, y0 + 3, x0 + 3 + 2 * arch, y0 + 3 + 2 * arch), 180, 270, fill=B)
    d.arc((x1 - 3 - 2 * arch, y0 + 3, x1 - 3, y0 + 3 + 2 * arch), 270, 360, fill=B)
    d.line((x0 + 3 + arch, y0 + 3, x1 - 3 - arch, y0 + 3), fill=B)
    d.text((cx, y0 + 7), gfx.fit_text(d, title, F12B, x1 - x0 - 34), font=F12B, fill=B, anchor="ma")
    px, py = cx - TW // 2, y0 + 24
    if shades is not None:
        img.paste(inked(thumb(shades)), (px, py))
    else:
        deck.grid(d, (px + 4, py + 4, px + TW - 5, py + TH - 5), 16, B)
        draw_ghost(img, sprites, mood, cx - 40, py + 20, 5, 0)
    d.rectangle((px - 1, py - 1, px + TW, py + TH), outline=B)
    y = py + TH + 4
    for ln in lines:
        if y + 13 > y1:
            break
        d.text((cx, y), gfx.fit_text(d, ln, F12, x1 - x0 - 8), font=F12, fill=B, anchor="ma")
        y += 13


def ago(when):
    """'2026-12-25 14:02:11' is "3 days ago"."""
    try:
        days = int(time.strftime("%j")) - int(time.strftime("%j", t := time.strptime(when[:10], "%Y-%m-%d")))
        days += 365 * (time.localtime().tm_year - t.tm_year)
    except (ValueError, TypeError):
        return ""
    return "today" if days <= 0 else "yesterday" if days == 1 else f"{days} days ago" if days < 60 else f"{days // 30} months ago"


def spent(seconds):
    m = int(seconds) // 60
    return f"{m // 60} h {m % 60} min" if m >= 60 else f"{m} min" if m else "a moment"


# ============================================================================================================
class Order:
    """What to play and how. What suits a cartridge is remembered with it."""

    def __init__(self, cart, resume=True, push=PUSH_MS):
        note = cart.note()
        self.cart, self.kind, self.resume, self.push = cart, kind_of(cart), resume, push
        self.camera = note.get("camera") if note.get("camera") in (0, 1, 2) else E.PAGES
        self.shades = note.get("shades") if note.get("shades") in (0, 1, 2) else E.FOUR
        self.speed = note.get("speed") if note.get("speed") in range(len(SPEEDS)) else 0

    def change(self, what, by):
        """The next camera, shades or speed along. What it's called."""
        if what == "speed":
            self.speed = (self.speed + by) % len(SPEEDS)
            name = SPEEDS[self.speed][1]
        else:
            table = CAMERAS if what == "camera" else SHADES
            i = (next(i for i, (v, _) in enumerate(table) if v == getattr(self, what)) + by) % len(table)
            setattr(self, what, table[i][0])
            name = table[i][1]
        self.cart.write_note(**{what: getattr(self, what)})
        return name

    def called(self, what):
        return SPEEDS[self.speed][1] if what == "speed" else dict(CAMERAS if what == "camera" else SHADES)[getattr(self, what)]


class Pause(Menu):
    """The rows, and a snapshot of where you stopped."""
    WIDE = 206

    def __init__(self, title, rows, notes, shades, name):
        super().__init__(title, rows, notes)
        self.shades, self.name = shades, name

    def company(self, im, d, sprites, turn):
        d.rectangle((222, 50, 391, 218), fill=Wt)
        im.paste(inked(thumb(self.shades)), (227, 55))
        d.rectangle((226, 54, 387, 199), outline=B)
        d.text((307, 203), gfx.fit_text(d, self.name, F12B, 156), font=F12B, fill=B, anchor="ma")
        draw_ghost(im, sprites, self.mood, 340, 234, 2, turn, invert=True)


class Live(LiveGame):
    """A cartridge on the borrowed panel."""

    def __init__(self, keys, held, order, sprites=None, name="", flip=False, clock=time.perf_counter):
        super().__init__(keys, held, sprites, name, flip, clock)
        self.o, self.kind, self.push = order, order.kind, order.push
        self.eng = None
        self.fresh = 0                                                # buttons pressed since the game last looked, up again or not
        self.words, self.words_until = "", 0.0
        self.seconds = 0.0                                            # played since your place was last kept
        self.each = 0.001                                             # and what a picture's worth of game takes to work out, lately
        self.prints = 0

    def remember(self, **kw):
        remember(**kw)

    def _dial(self, t, page, by):
        moved = super()._dial(t, page, by)
        self.o.push = self.push
        return moved

    # -- the sitting --------------------------------------------------------------------------------------------------
    def _sit(self, show, t):
        self.m = self.meet(show, t)
        hz = self.hz()
        dark = Image.new("1", (W, H), B)
        show(dark)
        cart = self.o.cart
        self.eng = self.kind.E.Engine.live(cart)
        try:
            self.eng.camera(self.o.camera)
            self.eng.shades(self.o.shades)
            back = self.o.resume and os.path.exists(cart.slot(0)) and self.eng.load(0)
            self.margin = margins(self.kind, self.sprites)
            across = np.arange(W)
            self.paper = np.packbits((across < self.kind.edges[0]) | (across >= W - self.kind.edges[1]))
            self.margin &= self.paper
            self.driven = t.driven_s
            guarded(t.enter, hz)
            self._go(t, bits(dark))
            self._boot(t)
            if back:
                self.eng.run(2)
                self.say("Right where you left it.", 2)
            self._play(show, t, hz)
        finally:
            try:
                self._keep()
            except E.Trouble as exc:
                log.info("couldn't keep your place: %s", exc)
            self.eng.close()

    def _boot(self, t):
        """A real one drops a logo down the screen. This one drops a ghost."""
        self._forget()
        for i in range(13):
            im = Image.new("1", (W, H), B)
            y = round(92 - 170 * (1 - i / 12) ** 2)
            draw_ghost(im, self.sprites, "content" if i < 12 else "happy", 160, y, 5, 0, invert=True)
            if i == 12:
                gfx.big_text(im, (200, 210), self.kind.title, scale=2, invert=True)
            t.step(bits(im))
            if not self.keys.empty() or self.closing:
                break
        t.settle(bits(im))
        end = self.clock() + 0.7
        while self.clock() < end and self.keys.empty() and not self.closing:
            time.sleep(0.02)

    def _keep(self):
        """Your place. Quick, but it does write to the card."""
        s = self.eng.state
        if s.stuck:
            return False
        ok = self.eng.keep(0, self.seconds)
        self.eng.flush()
        self.seconds = 0.0
        return ok

    # -- the page ---------------------------------------------------------------------------------------------------------
    def say(self, text, seconds=1.8):
        self.words, self.words_until = text, self.clock() + seconds

    def _page(self):
        page = self.eng.page.copy()
        if not self.eng.state.wide:
            page &= ~self.paper
            page |= self.margin
        if self.words:
            if self.clock() < self.words_until:
                self._stamp(page, self.words)
            else:
                self.words = ""
        return page

    def _stamp(self, page, text):
        """A few words along the bottom, over whatever's there."""
        if getattr(self, "stamped", ("",))[0] != text:
            im = Image.new("1", (W, 20), B)
            d = ImageDraw.Draw(im)
            w = min(W - 16, int(d.textlength(text, font=F12B)) + 20)
            w = (w + 15) // 16 * 16                                   # so that it starts and ends on a byte
            d.rectangle((W // 2 - w // 2, 0, W // 2 + w // 2 - 1, 19), outline=Wt)
            d.text((W // 2, 3), text, font=F12B, fill=Wt, anchor="ma")
            self.stamped = text, bits(im), (W // 2 - w // 2) // 8, (W // 2 + w // 2) // 8
        _, b, x0, x1 = self.stamped
        page[276:296, x0:x1] = b[:, x0:x1]

    # -- keys -------------------------------------------------------------------------------------------------------------
    def _keys(self):
        """What's been asked of us, and not of the game, since last time."""
        ours = []
        while True:
            try:
                code, down = self.held.get_nowait()
            except queue.Empty:
                break
            (self.down.add if down else self.down.discard)(code)
            if not down:
                continue
            self.fresh |= self.kind.pad.get(code, 0)
            if code in OURS:
                ours.append(OURS[code])
            elif code in LESS + MORE:
                ours.append("quicker" if code in LESS else "cleaner")
        self._forget()                                                # the same presses come as names too, for the menus
        return ours

    def _buttons(self):
        out = self.fresh
        for code in self.down:
            out |= self.kind.pad.get(code, 0)
        up, down, left, right = self.kind.arrows
        if out & left and out & right:                                # a real pad can't, and some games go to pieces
            out &= ~(left | right)
        if out & up and out & down:
            out &= ~(up | down)
        return out

    def _let_go(self):
        self.down.clear()
        self.fresh = 0
        while not self.held.empty():
            self.held.get_nowait()

    # -- playing ------------------------------------------------------------------------------------------------------------
    def _ahead(self, t, n):
        """How many of the game's pictures from now this one will be there, dry, on the page. That's as well as the `n` that
        have to happen first, and if this Pi's not up to so many before the ink's ready then it's fewer."""
        push = t.takes.get((t.frames, t.rate, t.quick), 0.05)
        want = min(AHEAD_MOST, round((self.think + push) * self.o.cart.a_second * SPEEDS[self.o.speed][0]))
        return max(0, min(want, int(0.8 * push / self.each) - n))

    def _play(self, show, t, hz):
        eng = self.eng
        self._let_go()
        page = self._page()
        self.flash(t, page, 100, whole=True)
        last = since = kept_at = self.clock()
        owed, pushes, played = 0.0, 0, 0.0
        while not self.closing:
            self._last_minute(t)
            now = self.clock()
            dt, last = min(0.25, now - last), now
            ours = self._keys()
            if "pause" in ours or eng.state.stuck:
                stuck = eng.state.stuck
                if not self._pause(show, t, hz, *(("IT CRASHED", [SAYS["crash"]]) if stuck else ())):
                    return
                last = since = kept_at = self.clock()
                owed, pushes = 0.0, 0
                continue
            for what in ours:
                if what in ("quicker", "cleaner"):
                    self._dial(t, page, -1 if what == "quicker" else 1)
                    self.say(f"{self.push} ms a push.  - quicker  = cleaner", 2.5)
                    since, pushes = self.clock(), 0
                elif what == "camera":
                    self.say(f"The page {self._change('camera', 1)}" + (". You walk." if self.o.camera == E.PAGES else "."), 2.2)
                elif what == "shades":
                    self.say(f"Shades: {self._change('shades', 1)}", 1.6)
                elif what == "photo":
                    self._photo(show, t, hz, eng.picture(), self.o.cart.name)
                    self._let_go()
                    page = self._page()
                    self.flash(t, page, 100, whole=True)
                    last = since = self.clock()
                    owed, pushes = 0.0, 0
            if self.down & self.kind.back:                            # that didn't happen
                if eng.back(1):
                    self.seconds = max(0.0, self.seconds - 0.5)
                    self.say(f"Taking it back. {eng.state.behind // 2} s left.", 0.8)
                else:
                    self.say("That's as far back as I go.", 0.8)
                page = self._page()
                for _ in range(2):
                    self.dirt += bool(t.step(page))
                self.fresh = 0
                last, owed = self.clock(), 0.0
                continue
            fast = FAST if self.down & self.kind.hurry else 1
            owed += dt * self.o.cart.a_second * SPEEDS[self.o.speed][0] * fast
            n = min(MOST * fast, int(owed))
            owed = min(1.0, owed - n)                                  # what we can't keep up with never happened
            if n:
                keys, self.fresh = self._buttons(), 0
                ahead = self._ahead(t, n) if fast == 1 else 0
                before = time.perf_counter()
                eng.play(n, keys, self._buttons(), ahead)
                self.each += ((time.perf_counter() - before) / (n + ahead) - self.each) / 16
                self.seconds += n / self.o.cart.a_second
                played += n / self.o.cart.a_second / fast
            if eng.state.prints != self.prints:
                self.prints = eng.state.prints
                self._printed(show, t, hz)
                page = self._page()
                self.flash(t, page, 100, whole=True)
                last, owed = self.clock(), 0.0
                continue
            page = self._page()
            self._thought()
            if t.step(page):
                pushes += 1
                self.dirt += 1
            else:
                t.idle()                                              # nothing's moving, and nothing's pushed
                time.sleep(0.006)
            self._flashes(t, page)
            if now - since >= 3:
                self.fps = pushes / (now - since)
                self.best_fps = max(self.best_fps, self.fps)
                since, pushes = now, 0
            calm = eng.state.quiet > 20
            if now - kept_at > AUTOSAVE_S * (1 if calm else 3) and self.seconds > 5:
                self._keep()
                kept_at = last = self.clock()
            if (t.driven_s - self.driven > SCRUB_PUSHED_S or played > 3600) and (calm or t.driven_s - self.driven > SCRUB_PUSHED_S + 60):
                played = 0.0
                self._keep()
                self._scrub(show, t, hz)
                self.driven = t.driven_s
                if not self._pause(show, t, hz, "INK BREAK", [SAYS["break"]]):
                    return
                last = since = kept_at = self.clock()
                owed, pushes = 0.0, 0

    def _flashes(self, t, page):
        """A flash shakes loose what short pushes leave behind. A new room is the time for one, or a lull."""
        s = self.eng.state
        new, self.scenes = s.scenes != getattr(self, "scenes", s.scenes), s.scenes
        if new and self.dirt > 200 or self.dirt > (600 if s.quiet > 30 else 2400):
            self.flash(t, page, 60)

    def _change(self, what, by):
        name = self.o.change(what, by)
        if what == "camera":
            self.eng.camera(self.o.camera)
        elif what == "shades":
            self.eng.shades(self.o.shades)
        return name

    # -- not playing ----------------------------------------------------------------------------------------------------------
    def _pause(self, show, t, hz, title="", notes=()):
        """False to stop playing."""
        eng, o = self.eng, self.o
        self._let_go()
        self._keep()
        self._forget()
        pushed = f"{self.fps:.0f} pictures a second, {self.best_fps:.0f} at best." if self.fps else ""

        def rows():
            return [("go", "Back in", ""), ("save", "Save here", ""), ("load", "Load that save", ""), ("push", "Ink", f"{self.push} ms"),
                    ("camera", "The page", o.called("camera")), ("shades", "Shades", o.called("shades")), ("speed", "Speed", o.called("speed")),
                    ("photo", "Take a photo", ""), ("again", "Switch off and on", ""), ("quit", "Back to GhostPiOS", "")]
        shot = eng.picture().copy()
        menu = Pause(title or "PAUSED", rows(), list(notes) or [f"Your place is kept. {pushed}"], shot, o.cart.name)
        first = True
        sure = False
        while True:
            page = bits(menu.draw(self.sprites))
            if first:
                self.flash(t, page, 100, whole=True)
                first = False
            else:
                t.settle(page)
            k = self._wait_key(t)
            got = ("go", "go") if k == "esc" else menu.key(k)
            if not got:
                sure = False
                continue
            what, how = got
            if what != "again":
                sure = False
            if what == "go" and how == "go":
                break
            if what == "quit" and how == "go":
                return False
            if what == "save" and how == "go":
                menu.notes = [SAYS["saved" if eng.keep(YOURS) else "unsaved"]]
            elif what == "load" and how == "go":
                if eng.load(YOURS):
                    eng.run(2)
                    break
                menu.notes = [SAYS["nothing"]]
            elif what == "photo" and how == "go":
                self._photo(show, t, hz, shot, o.cart.name)
                first = True
            elif what == "again" and how == "go":
                if sure:
                    eng.restart()
                    break
                sure = True
                menu.notes = [SAYS["again"]]
            elif what == "push":
                moved = self._dial(t, page, 1 if how == "go" else how)
                menu.notes = [SAYS["push" if moved else "far"]]
            elif what in ("camera", "shades", "speed"):
                self._change(what, 1 if how == "go" else how)
                menu.notes = [SAYS[what] if what == "speed" else SAYS[what, getattr(self.o, what)]]
            menu.rows = rows()
        self._let_go()
        self.flash(t, self._page(), 100, whole=True)
        return True

    def _photo(self, show, t, hz, shades, name, printed=False):
        """The panel's own four greys, which take their time but look like a photograph, and a copy in Pictures."""
        try:
            keep_photo(shades, name)
            where = "It's in Pictures."
        except OSError as exc:
            log.warning("photo: %s", exc)
            where = "Couldn't keep a copy: the card's full."
        up, down = (2, 1) if shades.shape[0] <= H // 2 else (4, 3) if shades.shape[0] <= H * 3 // 4 else (1, 1)
        big = shades[np.arange(shades.shape[0] * up // down) * down // up][:, np.arange(shades.shape[1] * up // down) * down // up][:H]
        page = np.zeros((H, W), np.uint8)
        y, x = (H - big.shape[0]) // 2, (W - big.shape[1]) // 2
        page[y:y + big.shape[0], x:x + big.shape[1]] = big
        t.leave()
        guarded(t.develop, page)
        self._forget()
        self._wait_key(t)
        self.say(("Printed. " if printed else "") + where, 2.2)
        self._scrub(show, t, hz, (B,))

    def _printed(self, show, t, hz):
        """Something came out of the printer."""
        try:
            with Image.open(os.path.join(self.o.cart.folder, "print.pgm")) as im:
                shades = np.round((255 - np.asarray(im.convert("L"), np.float32)) / 85).astype(np.uint8)
        except (OSError, ValueError) as exc:
            log.warning("print: %s", exc)
            return
        self._photo(show, t, hz, shades, f"{self.o.cart.name} print", printed=True)


# ============================================================================================================
class Still:
    """A cartridge a move at a time, for the shell to show with its own refreshes."""

    def __init__(self, order, size):
        self.o, self.kind, self.eng, self.words = order, order.kind, None, ""
        self.fit(size, order.resume)

    def fit(self, size, resume=True):
        """As big as there's room for."""
        self.size = size
        if self.eng is not None:
            self.keep()
            self.eng.close()
        self.eng = self.kind.E.Engine.still(self.o.cart, *size)
        self.eng.shades(self.o.shades)
        if not (resume and os.path.exists(self.o.cart.slot(0)) and self.eng.load(0)):
            self.eng.move(0, 60, 30)
        else:
            self.eng.move(0, 2, 6)

    def picture(self):
        w, h = self.eng.width, self.eng.height
        return Image.frombytes("1", (self.eng.stride * 8, h), (~self.eng.page).tobytes()).crop((0, 0, w, h))

    def key(self, ev):
        """A move. False if it wasn't one."""
        name = "space" if ev.name == " " else ev.name
        self.words = ""
        if name == "r":
            self.words = "Took that back." if self.eng.back(3) else "That's as far back as I go."
        elif name == "v":
            self.words = f"Shades: {self.o.change('shades', 1)}"
            self.eng.shades(self.o.shades)
        elif name == "p":
            keep_photo(self.eng.picture(), self.o.cart.name)
            self.words = "Kept in Pictures."
        elif name == "f":
            self.eng.move(0, 120, 24)
        elif name in self.kind.named:
            b = self.kind.named[name]
            self.eng.move(b, (40 if ev.shift else 10) if b in self.kind.arrows else 6)
        else:
            return False
        return True

    def keep(self):
        if not self.eng.state.stuck:
            self.eng.keep(0)
            self.eng.flush()

    def close(self):
        try:
            self.keep()
        except E.Trouble as exc:
            log.info("couldn't keep your place: %s", exc)
        self.eng.close()


# ============================================================================================================
class GameBooApp(App):
    title = "game boo"
    kind = "gameboo"

    def __init__(self, shell, path=""):
        super().__init__(shell)
        self.sel, self.top = 0, 0
        self.carts = []
        self.live = self.done = None                                  # a game on the borrowed panel, and whether it's over
        self.still = None
        self.keys, self.held = queue.Queue(), queue.Queue()
        self.why = ""
        self.job, self.progress, self.stop = None, None, False        # building or fetching: a thread, and (what, done, of)
        self.wish, self.wanted = None, True                           # what to do after that, and whether to carry on where it was left
        self.doing = self.fetched = None                              # what that's for, and what's come of it
        self.told = 0.0
        self.showing = []
        self.box = (0, 0, TW - 1, TH + 15)
        self.push = first_push()
        self.look()
        if path:
            key = next((i for i, c in enumerate(self.carts) if os.path.abspath(c.path) == os.path.abspath(path)), None)
            self.sel = key or 0
            if key is None:
                self.why = f"{os.path.basename(path)} isn't a cartridge I know."
        if not E.built():
            self.prepare()

    # -- what there is ---------------------------------------------------------------------------------------------------------
    def look(self):
        was = self.picked() if self.carts else None
        self.carts = everything()
        self.strange = cartridges.turned_down()
        have = {c.free[0] for c in self.carts if c.free}
        self.rows = [("cart", c) for c in self.carts] + [("free", g) for g in E.FREE if g[0] not in have]
        if was is not None:
            self.sel = next((i for i, r in enumerate(self.rows) if r[0] == was[0] and getattr(r[1], "key", r[1]) == getattr(was[1], "key", was[1])), 0)
        self.sel = max(0, min(self.sel, len(self.rows) - 1))
        self.seen = {}

    def picked(self):
        return self.rows[self.sel] if self.rows else None

    def quick(self):
        """Can this panel be pushed by hand?"""
        m = self.shell.mirror
        return m is not None and T.supported(m.panel) and m.rotate % 180 == 0 and self.shell.s2_app is not self

    # -- getting ready ---------------------------------------------------------------------------------------------------------
    def prepare(self, kind=BOO, game=None, cart=None):
        """Build that machine if need be, fetch `game` if there is one, and then play it, or `cart`."""
        this = kind, game, cart
        if self.job is not None and self.job.is_alive():              # one thing at a time, and asking again doesn't make it two
            self.wish = this if [getattr(w, "key", w) for w in this] != [getattr(w, "key", w) for w in self.doing] else None
            return
        self.doing = this
        self.why, self.stop = "", False

        def say(what):
            def tell(done, of):
                now = time.monotonic()
                if done >= of or self.progress is None or self.progress[0] != what or now - self.told > 1.5:
                    self.told = now
                    self.progress = what, done, of
                    self.shell.dirty()
            return tell

        building = "Building the machine" if kind is BOO else "Building a Super Nintendo, just this once. Your game starts by itself"

        def work():
            got = cart
            try:
                if not kind.E.built():
                    kind.E.build(say(building), self.shell.stop_event.is_set)     # leave if you like: it'll be done when you're back
                if game:
                    got = kind.E.fetch(game, say(f"Fetching {game[1]}"), lambda: self.stop)
            except E.Trouble as exc:
                self.why, got = str(exc), None
            except Exception as exc:  # noqa: BLE001
                log.exception("getting it ready")
                self.why, got = str(exc)[:90] or type(exc).__name__, None
            self.progress = None
            if got is not None:
                self.fetched = got
            self.shell.dirty()
        self.fetched = None
        self.progress = (f"Fetching {game[1]}" if game and kind.E.built() else building), 0, 1
        self.job = threading.Thread(target=work, name="gameboo-setup", daemon=True)
        self.job.start()

    def tick(self, now):
        if self.grabs:
            return False
        got, self.fetched = self.fetched, None
        if got and not self.wish:                                     # it's arrived, or there's something to play it on. Straight in
            self.look()
            self.sel = next((i for i, r in enumerate(self.rows) if r[0] == "cart" and r[1].key == got.key), self.sel)
            if not self.stop:
                self.play(self.wanted)
            return True
        if self.wish and not self.job.is_alive():
            wish, self.wish = self.wish, None
            self.prepare(*wish)
            return True
        return False

    # -- starting and stopping ---------------------------------------------------------------------------------------------------
    def play(self, resume=True):
        if self.grabs:
            return
        row, what = self.picked() or ("", None)
        self.why, self.wanted = "", resume
        if row == "free":
            self.prepare(game=what)
            return
        if what is None:
            return
        if what.odd:
            self.why = f"That one has a {what.odd} chip in it, and I don't know how those work." if kind_of(what) is BOO else \
                f"That's a {what.odd}, for putting other cartridges in. Those go on the shelf by themselves."
            return
        if not kind_of(what).E.built():
            self.prepare(kind_of(what), cart=what)
            return
        order = Order(what, resume, self.push)
        if not self.quick():
            try:
                self.still = Still(order, self._room())
            except (E.Trouble, OSError) as exc:
                self.why = self._blame(what, str(exc))
            return
        m = self.shell.mirror
        self.keys, self.held = queue.Queue(), queue.Queue()
        self.live, self.done = Live(self.keys, self.held, order, self.shell.sprites, m.panel.name, flip=m.rotate % 360 == 180), False
        self.shell.keyboard.watch = lambda code, down: self.held.put((code, down))

        def sit(show, panel):
            try:
                self.live(show, panel)
            finally:
                self.shell.keyboard.watch = None
                self.why = "" if self.live.why == "stopped" else self.live.why
                if self.why and self.live.eng is None:                # it never got going at all
                    self.why = self._blame(what, self.why)
                self.push = order.push
                self.done = True
                self.back = True
                self.shell.last_input = time.monotonic()
                self.shell.dirty()
        m.lend(sit)

    def _blame(self, cart, why):
        """It wouldn't start. Is that the cartridge, or the machine? Ours starts in one that works. If it doesn't, that one goes
        in the bin, and the next go builds another."""
        kind = kind_of(cart)
        ours = next((c for c in self.carts if c.free is kind.E.OURS), None)
        if ours is None:
            return why
        try:
            kind.E.Engine.live(ours).close()
            return why
        except (E.Trouble, OSError) as exc:
            log.error("%s doesn't start with our own cartridge in it either: %s", kind.E.program(), exc)
        try:
            os.unlink(kind.E.program())
        except OSError:
            return why
        return "The machine's broken, not your game, so it's gone. Open the game again and I'll build a new one."

    @property
    def grabs(self):
        return self.live is not None and not self.done

    @property
    def keeps_awake(self):
        return self.grabs or self.job is not None and self.job.is_alive()

    @property
    def esc_closes(self):
        return self.still is None

    @property
    def dark(self):
        return "native"

    def hint(self):
        if self.still is not None:
            return self.still.kind.hint
        kind, what = self.picked() or ("", None)
        if kind == "free":
            return "enter: fetch it and play  esc: back"
        if what is not None and os.path.exists(what.slot(0)):
            return "enter: carry on  n: switch it on fresh  esc: back"
        return "enter: play  esc: back"

    def key(self, ev):
        if self.grabs:
            self.keys.put(ev.char.lower() if ev.char and ev.char.strip() else ev.name)
            return False                                              # the panel's not the shell's to draw on just now
        if getattr(self, "back", False):
            self.back = False
            self.look()
        if self.still is not None:
            return self._still_key(ev)
        if ev.name in ("up", "down", "pageup", "pagedown", "home", "end") and self.rows:
            n = len(self.rows)
            self.sel = {"up": (self.sel - 1) % n, "down": (self.sel + 1) % n, "pageup": max(0, self.sel - 6),
                        "pagedown": min(n - 1, self.sel + 6), "home": 0, "end": n - 1}[ev.name]
            self.why = ""
        elif ev.name in ("enter", "space", "x"):
            self.play()
        elif ev.name == "n":
            self.play(resume=False)
        else:
            return False
        return True

    def _still_key(self, ev):
        try:
            if ev.name == "esc":
                self._put_away()
                return True
            return self.still.key(ev)
        except E.Trouble as exc:
            self.why = str(exc)
            self._put_away()
            return True

    def _put_away(self):
        if self.still is not None:
            self.still.close()
            self.still = None
            self.look()

    def close(self):
        self.stop = True
        self.keys.put("esc")
        self.held.put((ESC, True))
        if self.grabs:                                                # closed some other way: out of the pause page too
            self.live.closing = True
        self._put_away()

    def mouse(self, kind, x, y, button=""):
        if kind != "down" or button != "left" or self.grabs or self.still is not None:
            return False
        for i, y0, y1 in self.showing:
            if y0 <= y <= y1:
                if i == self.sel:
                    self.play()
                self.sel = i
                return True
        return False

    # -- drawing ------------------------------------------------------------------------------------------------------------------
    def _room(self):
        x0, y0, x1, y1 = self.box
        return x1 - x0 + 1, y1 - y0 + 1 - 16

    def draw(self, img, d, box, focused):
        self.box = box
        if getattr(self, "back", False) and not self.grabs:
            self.back = False
            self.look()
        if self.still is not None:
            return self._draw_still(img, d, box)
        x0, y0, x1, y1 = box
        wide = x1 - x0 >= 340 and y1 - y0 >= 190
        k = 2 if y1 - y0 >= 120 else 1
        right = x1 - 188 if wide else x1
        gfx.big_text(img, (x0, y0 - 2 * k), "GAME BOO", scale=k, anchor="la", invert=True)
        top = y0 + 17 * k
        d.line((x0, top, right, top), fill=Wt)
        foot = y1 - (44 if wide else 0)
        self._list(d, (x0, top + 6, right, foot), focused)
        if wide:
            self._stone(img, d, (x1 - 173, y0, x1 - 1, y1))
        words = self.why or (f"{self.progress[0]}: {100 * self.progress[1] // max(1, self.progress[2])}%" if self.progress else "")
        if not words and wide and self.strange:
            words = self.strange[0] + (f" (And {len(self.strange) - 1} more like that.)" if len(self.strange) > 1 else "")
        if not words and wide:
            words = "Yours go in the roms folder on the SD card: .gb, .gbc, .sfc or .smc." if cartridges.card() else \
                "Your own .gb, .gbc, .sfc and .smc files go in a folder called roms, or send them from a phone."
        if words:
            lines = gfx.wrap(words, right - x0)[:3 if wide else 2]
            y = y1 - 13 * len(lines) + 1
            if not wide:
                d.rectangle((x0, y - 3, x1, y1), fill=B)
            for ln in lines:
                d.text((x0, y), ln, font=F12B if self.why or self.progress else F12, fill=Wt)
                y += 13

    def _list(self, d, box, focused):
        x0, y0, x1, y1 = box
        pitch = 20 if y1 - y0 > 130 else 16
        fit = max(1, (y1 - y0) // pitch)
        self.top = max(0, min(self.top, self.sel, len(self.rows) - fit))
        self.top = max(self.top, self.sel - fit + 1)
        self.showing = []
        y = y0
        for i, (kind, what) in list(enumerate(self.rows))[self.top:self.top + fit]:
            on = i == self.sel
            if on:
                deck.bar(d, (x0, y, x1, y + pitch - 3), focused, ink=Wt, paper=B)
            ink = B if on and focused else Wt
            name, tag = (what.name, "super" if kind_of(what) is SUPER else "") if kind == "cart" else (what[1], "free")
            kept = kind == "cart" and bool(self._note(what).get("when"))
            ty = y + (pitch - 3 - 12) // 2
            tw = (int(d.textlength(tag, font=F12)) + 8 if tag else 0) + (14 if kept else 0)
            d.text((x0 + 6, ty), gfx.fit_text(d, name, F12B, x1 - x0 - 20 - tw), font=F12B, fill=ink)
            if tag:
                d.text((x1 - 10 - 14 * kept, ty), tag, font=F12, fill=ink, anchor="ra")
            if kept:
                ribbon(d, x1 - 18, y, ink)
            self.showing.append((i, y - self.box[1], y - self.box[1] + pitch - 1))
            y += pitch
        if len(self.rows) > fit:                                      # how far down the shelf this is
            h = y1 - y0 - 4
            a, b = y0 + h * self.top // len(self.rows), y0 + h * (self.top + fit) // len(self.rows)
            d.line((x1 + 4, y0, x1 + 4, y0 + h), fill=Wt)
            d.rectangle((x1 + 3, a, x1 + 5, b), fill=Wt)

    def _note(self, cart):
        if cart.key not in self.seen:
            self.seen[cart.key] = cart.note(), cart.last_picture()
        return self.seen[cart.key][0]

    def _stone(self, img, d, box):
        kind, what = self.picked() or ("", None)
        sprites = self.shell.sprites
        if kind == "cart":
            note = self._note(what)
            shades = self.seen[what.key][1]
            lines = [f"{ago(note['when'])}, {spent(note.get('seconds', 0))} in all"] if note.get("when") else ["Never been played."]
            if what.odd:
                lines = [f"{what.odd}: can't play it"]
            lines += [f"by {what.free[2]}", what.free[3]] if what.free else [what.about()]
            headstone(img, d, box, what.name, shades, lines, sprites, "worried" if what.odd else "content")
        elif kind == "free":
            headstone(img, d, box, what[1], None, [f"by {what[2]}", f"{what[3]}, {what[5] // 1024}K"], sprites, "mischievous")
            x0, y0, x1, y1 = box
            words = gfx.wrap(what[4], 146)
            y = y0 + 24 + TH - 6 - 13 * len(words)
            d.rectangle((x0 + 7, y - 3, x1 - 7, y0 + 24 + TH - 1), fill=Wt)
            d.line((x0 + 7, y - 3, x1 - 7, y - 3), fill=B)
            for ln in words:
                d.text(((x0 + x1) // 2, y), ln, font=F12, fill=B, anchor="ma")
                y += 13

    def _draw_still(self, img, d, box):
        x0, y0, x1, y1 = box
        if self.still.size != self._room():                           # split view, or the other panel
            try:
                self.still.fit(self._room())
            except E.Trouble as exc:
                self.why = str(exc)
                self.still = None
                return
        pic = self.still.picture()
        px, py = x0 + (x1 - x0 + 1 - pic.width) // 2, y0 + max(0, (y1 - y0 + 1 - 16 - pic.height) // 2)
        d.rectangle((px - 2, py - 2, px + pic.width + 1, py + pic.height + 1), outline=Wt)
        img.paste(pic, (px, py))
        s = self.still
        d.text((x0, y1 - 12), gfx.fit_text(d, s.o.cart.name, F12B, 200), font=F12B, fill=Wt)
        d.text((x1, y1 - 12), s.words or "nothing moves until you do", font=F12, fill=Wt, anchor="ra")
