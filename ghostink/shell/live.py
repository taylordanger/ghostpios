"""Games on the borrowed panel: what Doom and the Game Boy have in common.

Both keep the ink's drive switched on and push it a little at a time
(../panels/turbo.py), both let you say how hard, and both stop now and then so
the panel can have a scrub. `LiveGame` is that part. What a picture is, and what
the keys do to it, is up to doom.py and gameboo.py.
"""

import queue
import time

import numpy as np
from PIL import Image, ImageDraw

from ..mirror import guarded
from ..panels import turbo as T
from . import gfx
from .gfx import B, F12, F14B, Wt
from .pet import draw_ghost
from .speedtest import Quit, Sitting, frames_for, kept

W, H = T.W, T.H
PUSHES = (16, 24, 32, 40, 48, 64, 80)    # ms a push. Shorter is quicker, longer is cleaner
PUSH_MS = 40
STILL_PUSH_MS = 80                       # when nothing's in a hurry
SCRUB_AFTER_S = 600                      # of play
AUTOSAVE_S = 60
# Keys, by Linux's numbers
ESC, ENTER = 1, 28
LESS, MORE = (12, 74), (13, 78)          # - and =, and the ones on the number pad


def bits(img):
    """A PIL picture as packed rows, a bit a dot, 1 for black: what the panel wants."""
    return ~np.packbits(np.asarray(img.convert("1"), dtype=bool), axis=1)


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


class Menu:
    """Rows to pick from. `rows` is [(id, label, value)]; left and right change a value, enter picks."""
    WIDE = 288                                                        # where the rows end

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
        x1 = self.WIDE
        y, pitch = 56, 24 if len(self.rows) < 8 else 22 if len(self.rows) < 9 else 18
        for i, (_, label, value) in enumerate(self.rows):
            on = i == self.at
            if on:
                d.polygon([(14, y - 3), (x1 + 8, y - 3), (x1, y + pitch - 7 if pitch < 20 else y + 17),
                           (14, y + pitch - 7 if pitch < 20 else y + 17)], fill=Wt)
            ink = B if on else Wt
            d.text((24, y - (2 if pitch < 20 else 0)), label, font=F14B, fill=ink)
            if value:
                d.text((x1 - 4, y - (2 if pitch < 20 else 0)), f"< {value} >" if on else value, font=F14B, fill=ink, anchor="ra")
            y += pitch
        y = max(y + 6, 206)
        for ln in [w for t in self.notes for w in gfx.wrap(t, x1 - 18)][:max(1, min(3, (279 - y) // 14))]:
            d.text((24, y), ln, font=F12, fill=Wt)
            y += 14
        self.company(im, d, sprites, turn)
        return im

    def company(self, im, d, sprites, turn):
        """Whoever's on the right."""
        draw_ghost(im, sprites, self.mood, 314, 150, 4, turn, invert=True)


# ============================================================================================================
class LiveGame(Sitting):
    """A game on the borrowed panel, on the mirror's thread."""

    LIGHT_WORK_S = 20
    WINDOW = None                                                     # where on the page most of it happens

    def __init__(self, keys, held, sprites=None, name="", flip=False, clock=None):
        super().__init__(keys, name, flip, *([clock] if clock else []))
        self.held, self.sprites = held, sprites                       # `held` brings (code, down) as keys go down and up
        self.fps = self.best_fps = 0.0
        self.down = set()                                             # what's held, by the game's names
        self.closing = False
        self.push = PUSH_MS
        self.dirt, self.flashed = 0, 0.0                              # pushes since the last flash, and when that was
        self.think, self.began = 0.006, 0.0                           # seconds to work out the next page, lately

    def remember(self, **kw):
        """Keep a setting."""

    # -- the panel ------------------------------------------------------------------------------------------------
    def hz(self):
        return 20_000_000 if (kept().get("wire_20mhz") or {}).get("clean", True) else 10_000_000

    def push_ms(self):
        return self.push

    def _go(self, t, shown):
        """(Re)start pushing by hand, with the panel showing `shown` (packed)."""
        fine = max(self.m["frame_ms"])
        self.frame_ms = self.m["frame_ms"][fine]
        frames = frames_for(self.m, fine, self.push_ms())
        t.start(frames, fine, T.finish(frames * self.frame_ms), window=self.WINDOW, shown=shown)

    def _last_minute(self, t):
        """Hang on until there's only just time to work out the next page before the ink's ready for it. Then look at
        the buttons: whatever you've pressed in the meantime counts."""
        t.nearly(self.think + 0.0015)
        self.began = time.perf_counter()

    def _thought(self):
        """Ready with it. How long was that?"""
        self.think += (min(0.05, time.perf_counter() - self.began) - self.think) / 8

    def _refeel(self, t, page):
        t.settle(page)
        self._go(t, page)

    def _dial(self, t, page, by):
        """Quicker or cleaner. True if there was any further to go."""
        i = PUSHES.index(self.push) + by
        if not 0 <= i < len(PUSHES):
            return False
        self.push = PUSHES[i]
        self.remember(push=self.push)
        self._refeel(t, page)
        return True

    def flash(self, t, page, ms, whole=False):
        only = None
        if not whole and self.WINDOW:
            x0, y0, x1, y1 = self.WINDOW
            only = np.zeros((H, W // 8), np.uint8)
            only[y0:y1, x0 // 8:x1 // 8] = 255
        t.flash(page, ms, self.frame_ms, only)
        if whole:
            t.settle(page)
        self.dirt, self.flashed = 0, self.clock()

    def _scrub(self, show, t, hz, shades=(Wt, B)):
        """Off, a few of the panel's own full refreshes, and back on. The last of `shades` had better be black."""
        t.leave()
        for shade in shades:
            show(Image.new("1", (W, H), shade))
        guarded(t.enter, hz)
        self._go(t, np.full((H, W // 8), 255, np.uint8))

    # -- keys -------------------------------------------------------------------------------------------------------
    def _wait_key(self, t):
        """A key's name. The drive goes off if it's a long time coming."""
        while True:
            if self.closing:
                raise Quit
            try:
                return self.keys.get(timeout=1.0)
            except queue.Empty:
                t.idle()

    def _forget(self):
        """Keys pressed before now were for something else."""
        while not self.keys.empty():
            self.keys.get_nowait()
