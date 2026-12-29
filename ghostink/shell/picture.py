"""Pictures and video in black and white, and letters next to them.

A dot of ink's either there or it isn't, so a grey has to be so many dots out
of so many. Which dots makes all the difference:

  * They're put down in blue noise (grain.png), as evenly as can be without
    being in rows. The usual little checkerboard has sixteen greys to it and
    draws its own pattern over everything. This has two hundred and fifty-six
    and doesn't.
  * It's always the same dots for the same grey. Spreading the error about
    looks a shade better standing still, but then one thing moving shakes loose
    every dot below it, and a panel has to redraw them all.
  * Before that, whatever greys there are get spread from black to white, what's
    different from its surroundings gets more so, and edges get sharpened. Ink
    can't do subtle.

Letters only need to be crisp. A picture's told from a page by how much of it is
neither light nor dark, or changing gently from one dot to the next.
"""

import os
import time

import numpy as np
from PIL import Image, ImageFilter

CELL = 8                 # looking for pictures, this many dots at a time
SURROUND = 12            # dots: how far round "its surroundings" goes
LIFT, SHARPEN = 0.5, 1.2
MIDDLE = 0.42            # where the middle grey ought to be, from black to white...
BEND = 0.45, 1.3         # ...and how far they'll be bent to get it there
NARROWEST = 60           # greys fewer than this apart aren't pulled all the way, or a blank wall's all noise
EASE = 0.3               # how fast it gets used to the light changing...
CUT = 50                 # ...unless it's this different, which is another scene
LEAST = 200              # dots: something smaller than that going round isn't a video
PLAYING = 4, 2.5         # so many changes in so many seconds is a video
STILL_S = 1.0            # and after this long without one, it isn't


def _grain():
    with Image.open(os.path.join(os.path.dirname(__file__), "grain.png")) as im:
        ranks = np.asarray(im, np.float32)
    return ranks + 0.5


_tiled = {}


def grain(shape):
    """What each dot has to be darker than to be ink, for a page of that shape."""
    if shape not in _tiled:
        g = _grain()
        _tiled.clear()
        _tiled[shape] = np.tile(g, (shape[0] // g.shape[0] + 1, shape[1] // g.shape[1] + 1))[:shape[0], :shape[1]]
    return _tiled[shape]


def _round(cells):
    """Each cell and the eight round it, on average. There's nothing over the edge."""
    p = np.pad(cells.astype(np.float32), 1)
    p = p[:-2] + p[1:-1] + p[2:]
    return (p[:, :-2] + p[:, 1:-1] + p[:, 2:]) / 9


def _cells(dots):
    """How much of each cell is so."""
    h, w = dots.shape
    rows, cols = np.arange(0, h, CELL), np.arange(0, w, CELL)
    many = np.add.reduceat(np.add.reduceat(dots.astype(np.uint16), rows, axis=0), cols, axis=1)
    return many / np.outer(np.diff(np.append(rows, h)), np.diff(np.append(cols, w)))


def pictures(gray, before=None):
    """Which cells of the page are picture. `before` is what they were last time: it takes more to change its mind."""
    g = gray.astype(np.int16)
    soft = np.zeros(gray.shape, bool)
    step = np.abs(np.diff(g, axis=1))
    soft[:, 1:] = (step > 0) & (step <= 10)
    much = _cells((g > 45) & (g < 210) | soft)
    all_round = _round(much)
    pic = all_round > 0.5
    if before is not None and before.shape == pic.shape:
        pic |= before & (all_round > 0.4)
    return pic | (_round(pic) > 0) & (much > 0.2)                      # and the edges of one


class Painter:
    """Turns one window's pictures into ink, one after another, and remembers enough to keep them steady."""

    def __init__(self):
        self.light = None                # the darkest, the middling and the lightest there's been lately
        self.where = None                # what's picture
        self.last = None
        self.changes = []

    def forget(self):
        """It's another size, or shape. Start again."""
        self.light = self.where = self.last = None

    @property
    def playing(self):
        """Is there a video on?"""
        now = time.monotonic()
        many, within = PLAYING
        recent = [t for t in self.changes if now - t < within]
        return len(recent) >= many and now - recent[-1] < STILL_S

    def _tone(self, gray, inside):
        """The greys, spread out and with their edges sharpened."""
        now = np.percentile(gray[inside][::7], (1, 50, 99))
        if self.light is not None and np.abs(now - self.light).max() < CUT:
            now = self.light + EASE * (now - self.light)
        self.light = now
        lo, mid, hi = now
        wide = max(NARROWEST, hi - lo)
        middle = min(0.95, max(0.02, (mid - lo) / wide))
        bend = min(BEND[1], max(BEND[0], np.log(MIDDLE) / np.log(middle)))       # a night scene gets its shadows lifted
        shades = 255 * np.clip((np.arange(256) - lo) / wide, 0, 1) ** bend
        g = shades.astype(np.float32)[gray]
        im = Image.fromarray(g.astype(np.uint8))
        out = g * (1 + LIFT + SHARPEN)
        out -= LIFT * np.asarray(im.filter(ImageFilter.BoxBlur(SURROUND)), np.float32)
        out -= SHARPEN * np.asarray(im.filter(ImageFilter.GaussianBlur(1.2)), np.float32)
        return (out - 10) * (255 / 235)                                # nearly white is white: no stray dots

    def paint(self, gray, at):
        """True for white. Letters are ink where they're darker than `at`."""
        if self.last is not None and self.last.shape != gray.shape:
            self.forget()
        self.where = pictures(gray, self.where)
        out = gray >= at
        if self.where.any():
            h, w = gray.shape
            inside = np.repeat(np.repeat(self.where, CELL, axis=0), CELL, axis=1)[:h, :w]
            out = np.where(inside, self._tone(gray, inside) > grain(gray.shape), out)
            if self.last is not None and (np.abs(gray.astype(np.int16) - self.last) > 6)[inside].sum() > max(LEAST, inside.sum() * 0.01):
                self.changes = self.changes[-9:] + [time.monotonic()]
        self.last = gray
        return out
