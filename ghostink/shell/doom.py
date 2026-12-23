"""Doom, on a panel that never asked for it.

The engine (../doom_engine.py) is Doom's own, drawing in solid black and white:
no greys, no dither, and nothing that flickers for the sake of it. There are
two ways to play it here.

  live    on the Waveshare 4.2" V2. The app borrows the panel, keeps the ink's
          drive switched on and pushes it a little at a time (../panels/turbo.py).
          As many pictures a second as the ink will take, and the world slows
          down rather than getting away from you. Ten minutes at a time, then
          the panel gets a scrub, and leaving puts it back on its own settings
  still   anywhere. Time only moves when you do, and each move is an ordinary
          refresh. Doom, as a chess problem

Your place is kept when you stop, when you pause, and every minute or so.
"""

import json
import logging
import os
import queue
import threading
import time

import numpy as np
from PIL import Image, ImageDraw

from .. import doom_engine as E
from ..mirror import guarded
from ..panels import turbo as T
from . import deck, gfx
from .appbase import App
from .gfx import B, F12, F12B, F14B, Wt
from .pet import draw_ghost
from .speedtest import Quit, Sitting, frames_for, kept

log = logging.getLogger("ghostink.doom")

W, H = T.W, T.H
WIN = (40, 22, 360, 222)                 # where the picture goes: the x's on multiples of 8, so its bytes drop straight in
PUSHES = (16, 24, 32, 40, 48, 64, 80)    # ms a push. Shorter is quicker, longer is cleaner
PUSH_MS = 40
STILL_PUSH_MS = 80                       # when nothing's in a hurry
SKILLS = ("Just haunting", "A little fright", "Properly scared", "Grave mistake", "Unholy")
AUTOSAVE, FRESH, YOURS = 0, 1, 2         # save slots: every so often, the start of this level, when you ask
TICRATE = 35
SCRUB_AFTER_S = 600                      # of play
AUTOSAVE_S = 60
ICONS = {
    "heart": gfx.HEART_S,
    "shield": ["XXXXXXX", "X  X  X", "X  X  X", "XXXXXXX", " X X X ", "  XXX  "],
    "round": ["  XXX  ", " XXXXX ", " XXXXX ", " XXXXX ", " XXXXX ", " XXXXX "],
}
# What you'd have heard. There's no speaker, so it's written down, with where it came from.
HEARD = {E.WOKE: "Something's seen you", E.BANG: "An explosion", E.SHOT: "Gunfire", E.TELEPORT: "A crackle in the air",
         E.DOOR: "A door", E.LIFT: "Something heavy moving", E.GROWL: "Breathing", E.DEATH: "Something hits the floor"}
WHERE = {E.AHEAD: "", E.RIGHT: ", to the right", E.BEHIND: ", behind you", E.LEFT: ", to the left"}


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


def sorted_box(x0, y0, x1, y1):
    return min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)


def bits(img):
    """A PIL picture as packed rows, a bit a dot, 1 for black: what the panel wants."""
    return ~np.packbits(np.asarray(img.convert("1"), dtype=bool), axis=1)


# ============================================================================================================
# The cockpit
class Dash:
    """What the cockpit's showing. Two of these are equal when there's nothing to draw."""

    def __init__(self, **kw):
        self.__dict__.update(kw)

    def __eq__(self, other):
        return other is not None and self.__dict__ == other.__dict__


class Cockpit:
    """Everything round the window. It's only drawn again when something on it changes."""

    def __init__(self, sprites=None):
        self.sprites = sprites
        self.dash, self.page = None, None
        self.base = self._base()

    def __call__(self, dash):
        if dash != self.dash:
            self.dash, self.page = dash, bits(self.draw(dash))
        return self.page

    @staticmethod
    def _base():
        """The parts that never change."""
        im = Image.new("1", (W, H), B)
        d = ImageDraw.Draw(im)
        x0, y0, x1, y1 = WIN
        d.rectangle((x0 - 2, y0 - 2, x1 + 1, y1 + 1), outline=Wt, width=2)
        for x, s in ((x0 - 2, -1), (x1 + 1, 1)):                 # shoulders, and a rail with a scale on it
            d.line([(x, y0 + 8), (x + s * 7, y0 + 15), (x + s * 7, y0 + 62), (x, y0 + 69)], fill=Wt)
            d.line([(x, y1 - 70), (x + s * 7, y1 - 63), (x + s * 7, y1 - 16), (x, y1 - 9)], fill=Wt)
            for i in range(13):
                y = y0 + 16 + i * 4
                d.line((x + s * 2, y, x + s * (5 if i % 3 == 0 else 3), y), fill=Wt)
                d.line((x + s * 2, y1 - 17 - i * 4, x + s * (5 if i % 3 == 0 else 3), y1 - 17 - i * 4), fill=Wt)
        d.line([(0, 236), (6, 236), (12, 242), (152, 242), (164, 298)], fill=Wt)
        d.line([(399, 236), (393, 236), (387, 242), (247, 242), (235, 298)], fill=Wt)
        d.line([(0, 239), (5, 239), (11, 245), (150, 245)], fill=Wt)
        d.line([(399, 239), (394, 239), (388, 245), (249, 245)], fill=Wt)
        gfx.slashes(d, 6, 290, 7, n=3, w=3, gap=3, ink=Wt)
        gfx.slashes(d, 380, 290, 7, n=3, w=3, gap=3, ink=Wt)
        return im

    def draw(self, s):
        im = self.base.copy()
        d = ImageDraw.Draw(im)
        d.text((8, 4), s.label, font=F12B, fill=Wt)
        x = 8 + int(d.textlength(s.label, font=F12B)) + 8
        d.text((x, 4), gfx.fit_text(d, s.title.upper(), F12, 210), font=F12, fill=Wt)
        d.text((392, 4), f"kills {s.kills}/{s.all_kills}" + (f"   {s.fps}/s" if s.fps else ""), font=F12, fill=Wt, anchor="ra")
        if s.caption:
            w = int(d.textlength(s.caption, font=F12B))
            d.rectangle((200 - w // 2 - 6, 225, 200 + w // 2 + 6, 239), fill=B)
            d.text((200, 226), s.caption, font=F12B, fill=Wt, anchor="ma")
        self._dial(im, d, 44, s.health, 100, "heart")
        self._dial(im, d, 112, s.armor, 100, "shield")
        self._dial(im, d, 288, s.ammo, s.max_ammo, "round")
        self._rack(d, s)
        self._face(im, d, s)
        for side in s.arrows:
            self._arrow(d, side)
        return im

    @staticmethod
    def _dial(im, d, cx, value, full, icon):
        cy, r = 272, 25
        deck.dial(d, cx, cy, r, max(0, value) / max(1, full), n=18)
        gfx.sprite(im, ICONS[icon], cx - 3, cy - 13, scale=1, invert=True)
        d.text((cx, cy - 5), "--" if value < 0 else str(value), font=F14B, fill=Wt, anchor="ma")

    @staticmethod
    def _rack(d, s):
        """What you're carrying, 1 to 7, and the keys you've found."""
        have = [bool(s.weapons & 1) or bool(s.weapons & 128), *(bool(s.weapons >> i & 1) for i in range(1, 7))]
        up = {7: 0, 8: 2}.get(s.weapon, s.weapon)
        for i in range(7):
            x, y = 324 + i % 4 * 16, 250 + i // 4 * 16
            on = i == up
            d.rectangle((x, y, x + 13, y + 13), fill=Wt if on else B, outline=Wt if have[i] else B)
            if have[i]:
                d.text((x + 7, y + 1), str(i + 1), font=F12B, fill=B if on else Wt, anchor="ma")
            else:
                d.point((x + 7, y + 7), fill=Wt)
        for i, name in enumerate("BYR"):                          # blue, yellow, red: a card or a skull will do
            x = 324 + i * 16
            if s.keys >> i & 1 or s.keys >> i + 3 & 1:
                d.rectangle((x, 283, x + 13, 295), fill=Wt)
                d.text((x + 7, 283), name, font=F12B, fill=B, anchor="ma")
            else:
                d.line((x + 3, 295, x + 10, 295), fill=Wt)

    def _face(self, im, d, s):
        """Ghostie, who feels everything you do."""
        cx, foot = 200, 298
        if self.sprites:
            self.sprites.draw(im, s.mood, cx, foot, 45, s.turn, invert=True)
        else:
            draw_ghost(im, None, s.mood, cx - 16, foot - 44, 2, s.turn, invert=True)
        hurt = 0 if s.health > 75 else 1 if s.health > 50 else 2 if s.health > 25 else 3
        for i, (x, y) in enumerate(((cx + 11, foot - 40), (cx - 15, foot - 14), (cx + 8, foot - 11))[:hurt]):       # plasters
            k = -1 if i == 1 else 1
            d.line((x - 5, y + 4 * k, x + 5, y - 4 * k), fill=B, width=5)
            d.line((x - 4, y + 3 * k, x + 4, y - 3 * k), fill=Wt, width=3)
            d.point((x, y), fill=B)

    @staticmethod
    def _arrow(d, side):
        if side in (E.LEFT, E.RIGHT):
            x, s = (30, -1) if side == E.LEFT else (369, 1)
            y = (WIN[1] + WIN[3]) // 2
            d.polygon([(x, y - 17), (x + s * 22, y), (x, y + 17)], fill=Wt)
            d.polygon([(x - s * 1, y - 7), (x + s * 9, y), (x - s * 1, y + 7)], fill=B)
        elif side == E.BEHIND:
            for x in (172, 228):
                d.polygon([(x - 9, 243), (x + 9, 243), (x, 254)], fill=Wt)


# ============================================================================================================
# Full pages, for when the game's waiting on you. Drawn for the panel being pushed by hand: no greys, big shapes.
def screen(title, foot=""):
    im = Image.new("1", (W, H), B)
    d = ImageDraw.Draw(im)
    d.line([(10, 40), (268, 40), (280, 28), (390, 28)], fill=Wt)
    d.line([(10, 43), (269, 43), (281, 31), (390, 31)], fill=Wt)
    gfx.big_text(im, (12, 5), title, scale=2, anchor="la", invert=True)
    if foot:
        d.line([(10, 280), (390, 280)], fill=Wt)
        d.text((390, 284), foot, font=F12, fill=Wt, anchor="ra")
    gfx.slashes(d, 12, 285, 8, n=3, w=3, gap=3, ink=Wt)
    return im, d


def splash(label, title):
    im = Image.new("1", (W, H), B)
    d = ImageDraw.Draw(im)
    gfx.big_text(im, (200, 78), "DOOM", scale=5, invert=True)
    d.line((60, 172, 340, 172), fill=Wt)
    d.text((200, 182), f"{label}  {title}".strip().upper(), font=F14B, fill=Wt, anchor="ma")
    d.text((200, 276), "Ctrl or F shoots. Space opens doors. Esc stops for a breath.", font=F12, fill=Wt, anchor="ma")
    return im


class Menu:
    """Rows to pick from. `rows` is [(id, label, value)]; left and right change a value, enter picks."""

    def __init__(self, title, rows, notes=(), mood="content"):
        self.title, self.rows, self.notes, self.mood, self.at = title, rows, notes, mood, 0

    def key(self, name):
        """(id, "go" | -1 | 1) or None."""
        if name in ("up", "w"):
            self.at = (self.at - 1) % len(self.rows)
        elif name in ("down", "s", "tab"):
            self.at = (self.at + 1) % len(self.rows)
        elif name in ("left", "right", "a", "d"):
            return self.rows[self.at][0], -1 if name in ("left", "a") else 1
        elif name in ("enter", "space", " "):
            return self.rows[self.at][0], "go"
        return None

    def draw(self, sprites, turn=0):
        im, d = screen(self.title, "arrows, then enter")
        y, pitch = 56, 24 if len(self.rows) < 8 else 22
        for i, (_, label, value) in enumerate(self.rows):
            on = i == self.at
            if on:
                d.polygon([(14, y - 3), (296, y - 3), (288, y + 17), (14, y + 17)], fill=Wt)
            ink = B if on else Wt
            d.text((24, y), label, font=F14B, fill=ink)
            if value:
                d.text((284, y), f"< {value} >" if on else value, font=F14B, fill=ink, anchor="ra")
            y += pitch
        y = max(y + 6, 206)
        for ln in [w for t in self.notes for w in gfx.wrap(t, 270)][:3]:
            d.text((24, y), ln, font=F12, fill=Wt)
            y += 14
        draw_ghost(im, sprites, self.mood, 314, 150, 4, turn, invert=True)
        return im


def tally(state, label, title):
    im, d = screen(f"{label} DONE", "enter: down the next hole")
    d.text((390, 8), title.upper(), font=F12B, fill=Wt, anchor="ra")
    for i, (name, got, of) in enumerate((("KILLS", state.kills, state.all_kills), ("ITEMS", state.items, state.all_items),
                                         ("SECRETS", state.secrets, state.all_secrets))):
        cx = 70 + i * 130
        deck.dial(d, cx, 126, 46, got / of if of else 1.0, n=24)
        d.text((cx, 112), f"{100 * got // of if of else 100}%", font=F14B, fill=Wt, anchor="ma")
        d.text((cx, 128), f"{got}/{of}", font=F12, fill=Wt, anchor="ma")
        d.text((cx, 184), name, font=F14B, fill=Wt, anchor="ma")
    d.text((200, 226), f"{state.seconds // 60}:{state.seconds % 60:02d}", font=F14B, fill=Wt, anchor="ma")
    d.text((200, 244), "and you still have legs", font=F12, fill=Wt, anchor="ma")
    return im


# ============================================================================================================
class Order:
    """What to play and how: made on the title page, changed on the pause page."""

    def __init__(self, wad, episode=1, number=1, skill=2, resume=False, push=PUSH_MS, still=False, aim=True, lines=False):
        self.wad, self.episode, self.number, self.skill, self.resume = wad, episode, number, skill, resume
        self.push, self.still, self.aim = push, still, aim
        self.lines = lines                                            # draw every brick even while you're turning


class Story:
    """The game itself, whoever's showing it: starting, saving, dying, going down
    the next hole, and what there is to say about it. No drawing."""

    def __init__(self, order, clock=time.monotonic):
        self.o, self.clock = order, clock
        self.eng = E.Engine(order.wad, aim=3 if order.aim else 0)
        self.eng.lines(2 if order.lines else 3)
        self.level = None
        self.caption, self.caption_until, self.caption_rank = "", 0, 0
        self.arrows = {}
        self.mood, self.mood_until, self.turn = "content", 0, 0
        self.health = 100
        self.weapons = 0
        self.hurt = 0                      # how much the last step took off
        self.hurt_at = self.saved_at = clock()
        try:
            if order.resume and os.path.exists(self.eng.saved(AUTOSAVE)):
                self.eng.load(AUTOSAVE)
            else:
                self.eng.new(order.skill, order.episode, order.number)
            self._arrived()
        except E.Trouble:
            self.eng.close()
            raise

    @property
    def s(self):
        return self.eng.state

    def label(self):
        return self.o.wad.label(self.s.episode, self.s.map)

    def title(self):
        return self.o.wad.title(self.s.episode, self.s.map)

    # -- time passing --------------------------------------------------------------------------------------------
    def step(self, tics, events=()):
        s = self.eng.step(tics, events)
        self._notice(s)
        return s

    def _arrived(self):
        s = self.s
        if s.state != E.PLAYING:
            return
        self.level = s.episode, s.map
        self.health, self.weapons = s.health, s.weapons
        self.arrows.clear()
        self.say(self.title() or self.label(), 3, 3)
        fresh = note(self.o.wad, FRESH) if self.o.resume else None
        if not fresh or (fresh["episode"], fresh["map"]) != self.level:
            self.keep(FRESH)                                      # carrying on somewhere new counts as the start of it
        self.o.resume = False
        self.keep()

    def say(self, text, seconds=1.8, rank=1):
        now = self.clock()
        if now < self.caption_until and rank < self.caption_rank:
            return
        self.caption, self.caption_until, self.caption_rank = text[:56], now + seconds, rank

    def _notice(self, s):
        now = self.clock()
        self.hurt = max(0, self.health - s.health) if s.state == E.PLAYING else 0
        self.health = s.health
        if s.state != E.PLAYING:
            return
        if self.level != (s.episode, s.map):
            self._arrived()
            return
        if s.message and s.message != "game saved.":
            self.say(s.message.strip(), 1.8, 2)
        if s.noise in HEARD:
            self.say(HEARD[s.noise] + WHERE[s.noise_from], 1.6, 3 if s.noise == E.WOKE else 1)
            if s.noise >= E.SHOT and s.noise_from != E.AHEAD:
                self.arrows[s.noise_from] = now + 0.9
        if self.hurt:
            self.hurt_at = now
            if s.hit_from != E.AHEAD:
                self.arrows[s.hit_from] = now + 1.2
            self.feel("spooked", 0.7)
        elif s.weapons & ~self.weapons:
            self.feel("mischievous", 1.6)
        self.weapons = s.weapons
        if s.dead:
            self.feel("spooked", 60)
            self.say("You're one of us now.  Enter: from the start  L: last save", 60, 9)
        elif now - self.saved_at > AUTOSAVE_S and now - self.hurt_at > 3:
            self.keep()

    def feel(self, mood, seconds):
        self.mood, self.mood_until = mood, self.clock() + seconds

    def face(self):
        if self.clock() < self.mood_until:
            return self.mood
        h = self.s.health
        return "happy" if h > 80 else "content" if h > 55 else "worried" if h > 35 else "sad" if h > 15 else "glitched"

    def dash(self, fps=""):
        """Everything the cockpit needs to know."""
        s, now = self.s, self.clock()
        self.arrows = {k: t for k, t in self.arrows.items() if t > now}
        return Dash(label=self.label(), title=self.title(), kills=s.kills, all_kills=s.all_kills, fps=fps, health=s.health,
                    armor=s.armor, ammo=s.ammo, max_ammo=s.max_ammo, keys=s.keys, weapons=s.weapons, weapon=s.weapon,
                    caption=self.caption if now < self.caption_until else "", arrows=frozenset(self.arrows),
                    mood=self.face(), turn=int(now // 6))

    # -- keeping your place ---------------------------------------------------------------------------------------
    def keep(self, slot=AUTOSAVE):
        s = self.s
        self.saved_at = self.clock()
        if s.state != E.PLAYING or s.dead or not self.eng.save(slot):
            return False
        s = self.s
        note = {"episode": s.episode, "map": s.map, "skill": s.skill, "health": s.health, "seconds": s.seconds,
                "when": time.strftime("%Y-%m-%d %H:%M")}
        try:
            with open(os.path.join(self.eng.folder, f"slot{slot}.json"), "w", encoding="utf-8") as fh:
                json.dump(note, fh)
        except OSError as exc:
            log.info("note for slot %s: %s", slot, exc)
        return True

    def back_to(self, slot):
        """From a save. False if there isn't one."""
        if not os.path.exists(self.eng.saved(slot)):
            return False
        self.eng.load(slot)
        self.mood_until = self.caption_until = 0
        self.o.resume = True
        self._arrived()
        return True

    @property
    def over(self):
        """Is this the end? The Doom II kind also stops for a page of story here and there, which isn't."""
        return self.s.state == E.ENDING and (bool(self.o.wad.episodes) or self.s.map == 30)

    def onward(self):
        """Through the tally, and any story, to the next level. False if that was the end of it."""
        for _ in range(100):
            for down in (True, False):
                if self.over:
                    return False
                if self.step(4, [("use", down)]).state == E.PLAYING:
                    return True
        raise E.Trouble("stuck between levels")

    def close(self):
        try:
            self.keep()
        except E.Trouble as exc:
            log.info("couldn't save on the way out: %s", exc)
        self.eng.close()


def note(wad, slot=AUTOSAVE):
    """What's in a save, or None."""
    try:
        with open(os.path.join(wad.folder, f"slot{slot}.json"), encoding="utf-8") as fh:
            out = json.load(fh)
        return {k: out[k] for k in ("episode", "map", "health", "when")} if os.path.exists(wad.saved(slot)) else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


# ============================================================================================================
# Keys, by Linux's numbers, for playing live: held means held
CODES = {103: "up", 17: "up", 108: "down", 31: "down", 105: "left", 106: "right", 30: "sleft", 32: "sright", 51: "sleft", 52: "sright",
         29: "fire", 97: "fire", 33: "fire", 57: "use", 18: "use", 42: "run", 54: "run", 15: "map", 50: "map"}
ESC, ENTER, L = 1, 28, 38
LESS, MORE = (12, 74), (13, 78)          # - and =, and the ones on the number pad
LETTERS = {code: ch for start, row in ((16, "qwertyuiop"), (30, "asdfghjkl"), (44, "zxcvbnm")) for code, ch in enumerate(row, start)}
DIGITS = {code: str((code - 1) % 10) for code in range(2, 12)}


class Live(Sitting):
    """A game on the borrowed panel, on the mirror's thread."""

    LIGHT_WORK_S = 20

    def __init__(self, keys, held, order, sprites=None, name="", flip=False, clock=time.perf_counter):
        super().__init__(keys, name, flip, clock)
        self.held, self.o, self.sprites = held, order, sprites       # `held` brings (code, down) as keys go down and up
        self.fps = self.best_fps = 0.0
        self.down = set()                                             # engine keys held
        self.enter_is = "use"
        self.closing = self.was_dead = False
        self.story = None

    # -- the panel ------------------------------------------------------------------------------------------------
    def _go(self, t, shown):
        """(Re)start pushing by hand, with the panel showing `shown` (packed)."""
        fine = max(self.m["frame_ms"])
        self.frame_ms = self.m["frame_ms"][fine]
        frames = frames_for(self.m, fine, STILL_PUSH_MS if self.o.still else self.o.push)
        t.start(frames, fine, T.finish(frames * self.frame_ms), window=WIN, shown=shown)

    def _refeel(self, t, page):
        t.settle(page)
        self._go(t, page)

    def _dial(self, t, page, by):
        """Quicker or cleaner. True if there was any further to go."""
        i = PUSHES.index(self.o.push) + by
        if not 0 <= i < len(PUSHES):
            return False
        self.o.push = PUSHES[i]
        remember(push=self.o.push)
        self._refeel(t, page)
        return True

    def _sit(self, show, t):
        self.m = self.meet(show, t)
        clean = (kept().get("wire_20mhz") or {}).get("clean", True)
        hz = 20_000_000 if clean else 10_000_000
        label, title = self.o.wad.label(self.o.episode, self.o.number), self.o.wad.title(self.o.episode, self.o.number)
        if self.o.resume and (n := note(self.o.wad)):
            label, title = self.o.wad.label(n["episode"], n["map"]), self.o.wad.title(n["episode"], n["map"])
        card = splash(label, title)
        show(card)
        self.story = Story(self.o, self.clock)
        self.cockpit = Cockpit(self.sprites)
        try:
            guarded(t.enter, hz)
            self._go(t, bits(card))
            self._play(show, t, hz)
        finally:
            self.story.close()

    def flash(self, t, page, ms, whole=False):
        only = None
        if not whole:
            only = np.zeros((H, W // 8), np.uint8)
            only[WIN[1]:WIN[3], WIN[0] // 8:WIN[2] // 8] = 255
        t.flash(page, ms, self.frame_ms, only)
        if whole:
            t.settle(page)
        self.dirt, self.flashed = 0, self.clock()

    # -- keys -------------------------------------------------------------------------------------------------------
    def _keys(self):
        """[(key, down)] for the engine since last time, and any of ours: "pause", "enter", "load", "quicker", "cleaner"."""
        events, ours = [], []
        chart = self.story.s.automap
        while True:
            try:
                code, down = self.held.get_nowait()
            except queue.Empty:
                break
            if down and code == ESC:
                ours.append("pause")
            if code == ENTER:                                         # shoots if there's something to shoot, or opens what's in front
                if down:
                    ours.append("enter")
                    self.enter_is = "fire" if self.story.s.locked else "use"
                key = self.enter_is
            else:
                key = CODES.get(code)
            if down and code == L:
                ours.append("load")
            if key:
                events.append((key, down))
                (self.down.add if down else self.down.discard)(key)
            if code in DIGITS and DIGITS[code] in "1234567":
                events.append((DIGITS[code], down))
            elif code in LETTERS and not chart and key != "map":      # for anyone who remembers the old words
                events.append((LETTERS[code], down))
            elif code in LESS + MORE and chart:                       # on the map they zoom
                events.append(("-" if code in LESS else "=", down))
            elif code in LESS + MORE and down:
                ours.append("quicker" if code in LESS else "cleaner")
        self._forget()                                                # the same presses come as names too, for the menus
        return events, ours

    def _let_go(self):
        """Nothing's held any more, as far as the engine's concerned."""
        events = [(k, False) for k in self.down]
        self.down.clear()
        while not self.held.empty():
            self.held.get_nowait()
        return events

    # -- playing -----------------------------------------------------------------------------------------------------
    def _page(self):
        page = self.cockpit(self.story.dash(f"{self.shown_fps:.0f}" if self.shown_fps else "")).copy()
        page[WIN[1]:WIN[3], WIN[0] // 8:WIN[2] // 8] = self.story.eng.page
        return page

    def _play(self, show, t, hz):
        self.dirt, self.flashed, self.shown_fps = 0, 0.0, 0.0
        last = since = self.clock()
        owed, coast, pushes, played = 0.0, 4, 0, 0.0
        story = self.story
        self._let_go()                                                # whatever was pressed to get here
        page = self._page()
        self.flash(t, page, 100, whole=True)
        while not self.closing:
            now = self.clock()
            dt, last = min(0.25, now - last), now
            events, ours = self._keys()
            s = story.s
            if "pause" in ours:
                if not self._pause(show, t, hz):
                    return
                last = since = self.clock()
                pushes = 0
                continue
            if s.dead and ("enter" in ours or "load" in ours or ("use", True) in events):
                self._again(t, AUTOSAVE if "load" in ours else FRESH)
                continue
            for what in ours:
                if what in ("quicker", "cleaner") and not self.o.still:
                    self._dial(t, page, -1 if what == "quicker" else 1)
                    story.say(f"{self.o.push} ms a push.  - quicker  = cleaner", 2.5, 8)
                    since, pushes = self.clock(), 0
            if self.o.still:                                          # the world waits for you, bar a breath to finish what you began
                coast = 5 if self.down or events else max(0, coast - 1)
                if not coast and not s.dead:
                    dt = 0
            owed += dt * TICRATE
            tics = min(3, int(owed)) if owed >= 1 else 0
            if events and not tics:
                tics = 1
            owed = min(1.0, max(0.0, owed - tics))                     # what we can't keep up with never happened
            if tics:
                s = story.step(tics, events)
                played += tics / TICRATE
            if s.state != E.PLAYING:
                if not self._between(show, t, s):
                    return
                last = since = self.clock()
                pushes = 0
                continue
            page = self._page()
            if t.step(page):
                pushes += 1
                self.dirt += 1
            else:
                t.idle()
                time.sleep(0.004)
            self._flashes(t, page, s, now, bool(tics))
            if now - since >= 3:
                self.fps = pushes / (now - since)
                self.best_fps = max(self.best_fps, self.fps)
                if self.o.still:
                    self.shown_fps = 0
                elif abs(self.fps - self.shown_fps) >= 0.8:
                    self.shown_fps = self.fps
                since, pushes = now, 0
            if played > SCRUB_AFTER_S and (now - story.hurt_at > 3 or played > SCRUB_AFTER_S + 60):
                self._scrub(show, t, hz)
                played = 0.0
                last = since = self.clock()
                if not self._pause(show, t, hz, "INK BREAK", ["Ten minutes of being pushed about. The panel's had a scrub "
                                                              "and it's ready when you are."]):
                    return
                last = since = self.clock()

    def _flashes(self, t, page, s, now, news):
        """A flash wipes the ghosts that short pushes leave, so it's worth having
        when something deserves one. `news` is False when time hasn't passed."""
        calm = now - self.story.hurt_at > 2 and not self.down
        ago = now - self.flashed
        if s.dead and not self.was_dead:
            self.flash(t, page, 100, whole=True)
        elif news and self.story.hurt >= 12 and ago > 2:
            self.flash(t, page, 48)
        elif news and s.noise == E.TELEPORT and s.noise_from == E.AHEAD and ago > 2:
            self.flash(t, page, 60)
        elif news and s.noise == E.DOOR and "use" in self.down and self.dirt > 120:
            self.flash(t, page, 48)
        elif self.dirt > (600 if calm else 2400):
            self.flash(t, page, 60)
        self.was_dead = bool(s.dead)

    def _again(self, t, slot):
        self._let_go()
        if not self.story.back_to(slot):
            self.story.back_to(FRESH)
        self.was_dead = False
        self.flash(t, self._page(), 100, whole=True)

    # -- not playing ----------------------------------------------------------------------------------------------
    def _wait_key(self, t):
        """A key's name. The drive goes off if it's a long time coming."""
        while True:
            if self.closing:
                raise Quit
            try:
                return self.keys.get(timeout=1.0)
            except queue.Empty:
                t.idle()

    def _between(self, show, t, s):
        """The tally, or the end. True to go on playing."""
        story = self.story
        story.eng.step(1, self._let_go())
        if not story.over:
            page = tally(s, story.o.wad.label(*story.level), story.o.wad.title(*story.level))
            self._forget()
            self.flash(t, bits(page), 100, whole=True)
            while self._wait_key(t) not in ("enter", "space", " ", "esc"):
                pass
            if story.onward():
                self._let_go()
                self.flash(t, self._page(), 100, whole=True)
                return True
        im, d = screen("THE END", "enter: home")
        for i, ln in enumerate(gfx.wrap("That's the last of them. The lights come up, the ink dries, and somebody at the back "
                                        "is still hiding under a chair.", 250)):
            d.text((24, 80 + i * 16), ln, font=F12B, fill=Wt)
        draw_ghost(im, self.sprites, "happy", 300, 130, 5, 0, invert=True)
        self._forget()
        self.flash(t, bits(im), 100, whole=True)
        while self._wait_key(t) not in ("enter", "space", " ", "esc"):
            pass
        return False

    def _scrub(self, show, t, hz):
        """Off, a few of the panel's own full refreshes, and back on."""
        self.story.keep()
        t.leave()
        for shade in (Wt, B):
            show(Image.new("1", (W, H), shade))
        guarded(t.enter, hz)
        self._go(t, np.full((H, W // 8), 255, np.uint8))

    def _pause(self, show, t, hz, title="", notes=()):
        """False to stop playing. Runs on the same quick pushes, so it answers like a game's menu ought to."""
        story = self.story
        story.eng.step(1, self._let_go())
        story.keep()
        self._forget()
        pushed = f"{self.fps:.1f} pictures a second, {self.best_fps:.1f} at best." if self.fps else ""

        def rows():
            return [("go", "Back in", ""), ("save", "Save here", ""), ("load", "Load that save", ""),
                    ("push", "Ink", f"{self.o.push} ms"), ("lines", "Fine lines", "always" if self.o.lines else "not turning"),
                    ("still", "Time", "when you move" if self.o.still else "runs"),
                    ("aim", "Steady aim", "on" if self.o.aim else "off"), ("quit", "Back to GhostPiOS", "")]
        menu = Menu(title or f"{story.label()}, PAUSED", rows(), list(notes) or [pushed, f"{story.s.health} health. Your place is kept."],
                    mood="sleepy" if title else "content")
        first = True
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
                continue
            what, how = got
            if what == "go" and how == "go":
                break
            if what == "quit" and how == "go":
                return False
            if what == "save" and how == "go":
                menu.notes = ["Saved." if story.keep(YOURS) else "Can't save just now."]
            elif what == "load" and how == "go":
                if story.back_to(YOURS):
                    break
                menu.notes = ["There's no save of yours yet."]
            elif what == "push":
                moved = self._dial(t, page, 1 if how == "go" else how)
                menu.notes = ["Longer pushes: fewer pictures, less smear. Shorter: the other way about." if moved else "That's as far as it goes.",
                              "Or press - and = while you play."]
            elif what == "lines":
                self.o.lines = not self.o.lines
                menu.notes = ["Every brick, all the time." if self.o.lines else
                              "Seams and cracks go while you turn, because they'd only smear, and come back when you stop."]
                remember(lines=self.o.lines)
                story.eng.lines(2 if self.o.lines else 3)
            elif what == "still":
                self.o.still = not self.o.still
                menu.notes = ["Nothing moves until you do." if self.o.still else "As fast as the ink will go."]
                remember(still=self.o.still)
                self._refeel(t, page)
            elif what == "aim":
                self.o.aim = not self.o.aim
                menu.notes = ["A shot that nearly lines up will turn to meet it." if self.o.aim else "You're on your own."]
                remember(aim=self.o.aim)
                story.eng.aim(3 if self.o.aim else 0)
            menu.rows = rows()
        self._let_go()
        self.was_dead = False
        self.flash(t, self._page(), 100, whole=True)
        return True

    def _forget(self):
        """Keys pressed before now were for something else."""
        while not self.keys.empty():
            self.keys.get_nowait()


# ============================================================================================================
class Still:
    """A game a move at a time, for the shell to show with its own refreshes."""
    MOVES = {"up": ("up", 9), "w": ("up", 9), "down": ("down", 9), "s": ("down", 9), "left": ("left", 7), "right": ("right", 7),
             "a": ("sleft", 9), "d": ("sright", 9), "space": ("use", 6), "e": ("use", 6), "f": ("fire", 4)}

    def __init__(self, order, size):
        self.story = Story(order)
        self.story.eng.lines(2)                                       # a real refresh doesn't smear
        self.story.eng.step(12)                                       # the gun comes up
        self.fit(size)

    def fit(self, size):
        """As much of the page as there's room for, or two dots to one where there's plenty."""
        self.size = w, h = size
        self.scale = max(1, min(w // E.W, h // E.H))
        self.blocks = 11
        if w < E.W or h < E.H:
            self.blocks = next((b for b in range(10, 2, -1) if E.window(b)[2] <= w and E.window(b)[3] <= h), 3)
        self.story.eng.view(self.blocks)

    def picture(self):
        x, y, w, h = E.window(self.blocks)
        im = Image.frombytes("1", (E.W, E.H), (~self.story.eng.page).tobytes()).crop((x, y, x + w, y + h))
        return im.resize((w * self.scale, h * self.scale), Image.NEAREST) if self.scale > 1 else im

    def key(self, ev):
        """A move. False if it wasn't one."""
        s, story = self.story.s, self.story
        name = "space" if ev.name == " " else ev.name
        if s.state != E.PLAYING:
            if story.over:
                return False
            if name in ("enter", "space"):
                story.onward()
            return True
        if s.dead:
            if name in ("enter", "space", "l"):
                story.back_to(AUTOSAVE if name == "l" and os.path.exists(story.eng.saved(AUTOSAVE)) else FRESH)
            return True
        if name in ("tab", "m"):
            story.step(1, [("map", True)])
            story.step(1, [("map", False)])
            return True
        if name in "1234567" and len(name) == 1:
            story.step(2, [(name, True)])
            story.step(20, [(name, False)])
            return True
        if name == "enter":                                           # shoot what's in the sights, or open what's in front
            name = "f" if s.locked else "space"
        if name not in self.MOVES:
            return False
        key, tics = self.MOVES[name]
        run = [("run", True)] if ev.shift else []
        story.step(tics, [(key, True), *run])
        story.step(12 if key == "fire" else 2, [(key, False), *((k, False) for k, _ in run)])
        return True


# ============================================================================================================
class DoomApp(App):
    title = "doom"
    kind = "doom"

    def __init__(self, shell):
        super().__init__(shell)
        self.wads = []
        self.at = {}                                                  # which game, episode, map and so on
        self.sel = 0
        self.live = self.done = None                                  # a game on the borrowed panel, and whether it's over
        self.still = None
        self.keys, self.held = queue.Queue(), queue.Queue()
        self.why = ""
        self.job, self.progress, self.stop = None, None, False        # getting ready: a thread, and (what, done, of)
        self.preview = self.previewed = None
        self.showing = None
        self.told = 0.0
        self.box = (0, 0, E.W - 1, E.H + 15)
        s = settings()
        self.skill = s.get("skill", 2) if s.get("skill") in range(5) else 2
        self.push = s.get("push") if s.get("push") in PUSHES else PUSH_MS
        self.is_still, self.aim, self.lines = bool(s.get("still", False)), bool(s.get("aim", True)), bool(s.get("lines", False))
        self.look()

    # -- what there is -------------------------------------------------------------------------------------------------
    def look(self):
        self.wads = E.wads()
        file = settings().get("wad")
        self.game = next((i for i, w in enumerate(self.wads) if w.file == file), 0)
        self.episode = self.number = 1

    @property
    def wad(self):
        return self.wads[self.game] if self.wads else None

    def missing(self):
        """What has to happen before anything else can."""
        out = []
        if not E.built():
            out.append("engine")
        if not self.wads:
            out.append("levels")
        return out

    def quick(self):
        """Can this panel be pushed by hand?"""
        m = self.shell.mirror
        return m is not None and T.supported(m.panel) and m.rotate % 180 == 0 and self.shell.s2_app is not self

    # -- getting ready -----------------------------------------------------------------------------------------------
    def prepare(self):
        if self.job is not None and self.job.is_alive():
            return
        self.why, self.stop = "", False

        def say(what):
            def tell(done, of):
                now = time.monotonic()
                if done >= of or self.progress is None or self.progress[0] != what or now - self.told > 1.5:
                    self.told = now                                   # often enough to see it move, not so often it's all it does
                    self.progress = what, done, of
                    self.shell.dirty()
            return tell

        def work():
            try:
                if not E.built():
                    E.build(say("engine"), lambda: self.stop)
                if not self.wads:
                    E.fetch(say("levels"), stop=lambda: self.stop)
                    self.look()
            except E.Trouble as exc:
                self.why = str(exc)
            except Exception as exc:  # noqa: BLE001
                log.exception("getting Doom ready")
                self.why = str(exc)[:90] or type(exc).__name__
            self.progress = None
            self.shell.dirty()
        self.progress = "engine", 0, 1
        self.job = threading.Thread(target=work, name="doom-setup", daemon=True)
        self.job.start()

    def _want_preview(self):
        """A look through the door: the real first picture of whatever's picked, drawn in the background."""
        if self.missing() or self.live is not None and not self.done:
            return
        rows = self.rows()
        going = rows[min(self.sel, len(rows) - 1)][0] == "continue"
        want = (self.wad.path, "saved", note(self.wad)["when"]) if going else (self.wad.path, self.episode, self.number)
        if want == self.previewed:
            return
        self.previewed = want
        wad, episode, number = self.wad, self.episode, self.number

        def work():
            try:
                eng = E.Engine(wad)
                try:
                    if going:
                        eng.load(AUTOSAVE)
                    else:
                        eng.new(2, episode, number)
                        eng.step(20)
                    pic = Image.frombytes("1", (E.W, E.H), (~eng.page).tobytes())
                finally:
                    eng.close()
                if self.previewed == want:
                    self.preview = pic
                    self.shell.dirty()
            except (E.Trouble, OSError) as exc:
                log.info("preview: %s", exc)
        threading.Thread(target=work, name="doom-preview", daemon=True).start()

    # -- the title page's rows ------------------------------------------------------------------------------------------
    def rows(self):
        """[(id, label, value)]"""
        w = self.wad
        out = []
        n = note(w)
        if n:
            out.append(("continue", "Carry on", f"{w.label(n['episode'], n['map'])}, {n['health']} health"))
        out.append(("play", "New game", w.label(self.episode, self.number)))
        if len(self.wads) > 1:
            out.append(("wad", "Levels", w.name))
        title = w.title(self.episode, self.number)
        out.append(("episode", "Episode" if w.episodes else "Start at",
                    str(self.episode if w.episodes else self.number) + (f", {title}" if title else "")))
        out.append(("skill", "How hard", SKILLS[self.skill]))
        if self.quick():
            out.append(("still", "Time", "when you move" if self.is_still else "runs"))
        return out

    def _change(self, what, by):
        w = self.wad
        if what == "wad":
            self.game = (self.game + by) % len(self.wads)
            self.episode = self.number = 1
            remember(wad=self.wad.file)
        elif what == "episode" and w.episodes:
            self.episode = w.episodes[(w.episodes.index(self.episode) + by) % len(w.episodes)]
        elif what == "episode":
            self.number = (self.number - 1 + by) % len(w.levels) + 1
        elif what == "skill":
            self.skill = (self.skill + by) % len(SKILLS)
            remember(skill=self.skill)
        elif what == "still":
            self.is_still = not self.is_still
            remember(still=self.is_still)

    # -- starting and stopping ------------------------------------------------------------------------------------------
    def play(self, resume=False):
        self.why = ""
        order = Order(self.wad, self.episode, self.number, self.skill, resume, self.push, self.is_still, self.aim, self.lines)
        if not self.quick():
            try:
                self.still = Still(order, self._room())
            except E.Trouble as exc:
                self.why = str(exc)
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
                self.push, self.is_still, self.aim, self.lines = order.push, order.still, order.aim, order.lines
                self.previewed, self.sel = None, 0
                self.done = True
                self.shell.last_input = time.monotonic()
                self.shell.dirty()
        m.lend(sit)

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
            return "arrows: move  enter: shoot or open  tab: map  esc: stop"
        if self.missing():
            return "enter: get ready  esc: back"
        return "arrows: pick and change  enter: play  esc: back"

    def key(self, ev):
        if self.grabs:
            self.keys.put(ev.char.lower() if ev.char and ev.char.strip() else ev.name)
            return False                                              # the panel's not the shell's to draw on just now
        if self.still is not None:
            return self._still_key(ev)
        if self.missing():
            if ev.name == "enter":
                self.prepare()
                return True
            return False
        rows = self.rows()
        self.sel = min(self.sel, len(rows) - 1)
        what = rows[self.sel][0]
        if ev.name in ("up", "down"):
            self.sel = (self.sel + (1 if ev.name == "down" else -1)) % len(rows)
        elif ev.name in ("left", "right"):
            self._change(what, 1 if ev.name == "right" else -1)
        elif ev.name in ("enter", "space"):
            self.play(resume=what == "continue")
        else:
            return False
        return True

    def _still_key(self, ev):
        try:
            if ev.name == "esc" or self.still.story.over and ev.name in ("enter", "space"):
                self._put_away()
                return True
            return self.still.key(ev)
        except E.Trouble as exc:
            self.why = str(exc)
            self._put_away()
            return True

    def _put_away(self):
        if self.still is not None:
            self.still.story.close()
            self.still, self.previewed, self.sel = None, None, 0

    def close(self):
        self.stop = True
        self.keys.put("esc")
        self.held.put((ESC, True))
        if self.grabs:                                                # closed some other way: out of the pause page too
            self.live.closing = True
        self._put_away()

    def mouse(self, kind, x, y, button=""):
        if kind != "down" or button != "left" or self.grabs or self.still is not None or self.missing():
            return False
        for i, (y0, y1) in enumerate(self.showing or ()):
            if y0 <= y <= y1:
                if i == self.sel:
                    self.play(resume=self.rows()[i][0] == "continue")
                self.sel = i
                return True
        return False

    def tick(self, now):
        if self.still is None:
            self._want_preview()
        return False

    # -- drawing --------------------------------------------------------------------------------------------------------
    def _room(self):
        x0, y0, x1, y1 = self.box
        return x1 - x0 + 1, y1 - y0 + 1 - 16

    def draw(self, img, d, box, focused):
        self.box = box
        if self.still is not None:
            return self._draw_still(img, d, box)
        x0, y0, x1, y1 = box
        wide = x1 - x0 >= 340 and y1 - y0 >= 180
        k = 3 if wide else 2 if y1 - y0 >= 120 else 1
        right, foot = x1, y1
        if wide:                                                      # a window on where you'd be starting takes the right-hand side
            zoom = 2 if x1 - x0 >= 700 and y1 - y0 >= 400 else 1
            pw, ph = min(E.W * zoom, x1 - x0 - 184), min(E.H * zoom, y1 - y0 - 36)
            self._porthole(img, d, (x1 - pw - 2, y0 + 2, x1 - 3, y0 + ph + 1), zoom)
            right, foot = x1 - pw - 14, y0 + ph + 8
        gfx.big_text(img, (x0, y0 - 2 * k), "DOOM", scale=k, anchor="la", invert=True)
        top = y0 + 17 * k
        d.line((x0, top, right, top), fill=Wt)
        if self.missing():
            return self._draw_setup(d, (x0, top + 8, right, y1))
        y, pitch = top + 8, 24 if foot - top > 150 else 19 if foot - top > 110 else 15
        rows = self.rows()
        self.sel = min(self.sel, len(rows) - 1)
        fit = max(1, (foot - y) // pitch)
        first = max(0, min(self.sel - fit + 1, len(rows) - fit))
        self.showing = [(-99, -99)] * first
        for i, (what, label, value) in list(enumerate(rows))[first:first + fit]:
            on = i == self.sel
            if on:
                deck.bar(d, (x0, y, right, y + pitch - 3), focused, ink=Wt, paper=B)
            ink = B if on and focused else Wt
            ty = y + (pitch - 3 - 12) // 2
            d.text((x0 + 6, ty), label, font=F12B, fill=ink)
            free = right - x0 - 22 - int(d.textlength(label, font=F12B))
            d.text((right - 10, ty), gfx.fit_text(d, value, F12, free), font=F12, fill=ink, anchor="ra")
            self.showing.append((y - y0, y - y0 + pitch - 1))
            y += pitch
        if wide:
            y = foot
        words = [f"It stopped: {self.why}"] if self.why else [
            "Ctrl or F shoots. Space opens doors. Shift runs, Tab is the map, Esc stops for a breath." if self.quick() else
            "Nothing moves until you do. Enter shoots what's in the sights, or opens what's in front."]
        words = [w for t in words for w in gfx.wrap(t, x1 - x0)]
        if y + 13 * len(words) > y1 + 1 and not self.why:
            words = []                                                # half a hint is no help
        for ln in words:
            if y + 13 > y1 + 1:
                break
            d.text((x0, y), ln, font=F12B if self.why else F12, fill=Wt)
            y += 14 if wide else 13

    def _porthole(self, img, d, box, zoom):
        """A look at where you'd be starting: as much of the middle of it as fits."""
        x0, y0, x1, y1 = box
        w, h = x1 - x0 + 1, y1 - y0 + 1
        if self.preview is not None and not self.missing():
            cw, ch = w // zoom, h // zoom
            left, top = (E.W - cw) // 2, E.H - ch
            pic = self.preview.crop((left, top, left + cw, top + ch))
            img.paste(pic.resize((cw * zoom, ch * zoom), Image.NEAREST) if zoom > 1 else pic, (x0, y0))
        else:
            deck.grid(d, (x0 + 4, y0 + 4, x1 - 4, y1 - 4), 16, Wt)
            draw_ghost(img, self.shell.sprites, "spooked" if self.why else "mischievous", (x0 + x1) // 2 - 40, (y0 + y1) // 2 - 52, 5, 0,
                       invert=True)
        d.rectangle((x0 - 2, y0 - 2, x1 + 2, y1 + 2), outline=Wt)
        for cx, cy, sx, sy in ((x0 - 2, y0 - 2, 1, 1), (x1 + 2, y0 - 2, -1, 1), (x0 - 2, y1 + 2, 1, -1), (x1 + 2, y1 + 2, -1, -1)):
            d.rectangle(sorted_box(cx, cy, cx + 14 * sx, cy + sy), fill=Wt)
            d.rectangle(sorted_box(cx, cy, cx + sx, cy + 14 * sy), fill=Wt)

    def _draw_setup(self, d, box):
        """What it needs first, and how that's going."""
        x0, y, x1, y1 = box
        need = self.missing()
        tall = y1 - y > 150
        parts = [("engine", "The engine", "files"), ("levels", "The levels", "MB")]
        for what, label, unit in parts:
            busy = self.progress is not None and self.progress[0] == what
            have = what not in need and not busy
            d.rectangle((x0 + 1, y + 1, x0 + 10, y + 10), outline=Wt, fill=Wt if have else B)
            d.text((x0 + 18, y - 1), label, font=F12B, fill=Wt)
            if busy:
                done, of = self.progress[1:]
                text = f"{done}/{of} files" if unit == "files" else f"{done / 1e6:.0f}/{of / 1e6:.0f} MB"
                d.text((x1, y - 1), text, font=F12, fill=Wt, anchor="ra")
                if tall:
                    gfx.segments(d, x0 + 18, y + 15, 14, round(14 * done / max(1, of)), w=8, h=8, gap=2, invert=True)
            y += 30 if tall else 15
        y += 8 if tall else 2
        text = self.why or (
            "" if self.progress else "Enter builds the engine, right here, and fetches Freedoom: 68 levels, free, 24 MB. "
            "Got a .wad of your own? It goes in a folder called doom.")
        for ln in gfx.wrap(text, x1 - x0):
            if y + 13 > y1 + 1:
                return
            d.text((x0, y), ln, font=F12B if self.why else F12, fill=Wt)
            y += 14 if tall else 13

    def _draw_still(self, img, d, box):
        x0, y0, x1, y1 = box
        s, story = self.still.story.s, self.still.story
        if s.state != E.PLAYING and not story.over:
            w = story.o.wad
            lines = [f"{w.label(*story.level)} done", f"Kills {s.kills}/{s.all_kills}", f"Items {s.items}/{s.all_items}",
                     f"Secrets {s.secrets}/{s.all_secrets}", "", "Enter: on to the next"]
        elif s.state != E.PLAYING:
            lines = ["The end.", "", "Enter: back to the start"]
        else:
            lines = None
        if lines:
            for i, ln in enumerate(lines):
                d.text(((x0 + x1) // 2, y0 + 10 + i * 15), ln, font=F12B, fill=Wt, anchor="ma")
            return
        if self.still.size != self._room():                           # split view, or the other panel
            self.still.fit(self._room())
        pic = self.still.picture()
        px, py = x0 + (x1 - x0 + 1 - pic.width) // 2, y0 + max(0, (y1 - y0 + 1 - 16 - pic.height) // 2)
        d.rectangle((px - 2, py - 2, px + pic.width + 1, py + pic.height + 1), outline=Wt)
        img.paste(pic, (px, py))
        y = y1 - 12
        dash = story.dash()
        gfx.sprite(img, ICONS["heart"], x0, y + 3, scale=1, invert=True)
        d.text((x0 + 10, y), str(max(0, s.health)), font=F12B, fill=Wt)
        gfx.sprite(img, ICONS["shield"], x0 + 34, y + 3, scale=1, invert=True)
        d.text((x0 + 44, y), str(s.armor), font=F12B, fill=Wt)
        gfx.sprite(img, ICONS["round"], x0 + 68, y + 3, scale=1, invert=True)
        d.text((x0 + 78, y), "--" if s.ammo < 0 else str(s.ammo), font=F12B, fill=Wt)
        arrow = next((a for a in dash.arrows), None)
        text = dash.caption or f"{story.label()} {story.title()}"
        if arrow is not None:
            text = {E.LEFT: "<< ", E.RIGHT: ">> ", E.BEHIND: "vv "}.get(arrow, "") + text
        d.text((x1, y), gfx.fit_text(d, text, F12, x1 - x0 - 108), font=F12, fill=Wt, anchor="ra")

