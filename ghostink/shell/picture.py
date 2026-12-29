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
SMALLEST = 5             # cells across: a picture smaller than that isn't treated as one
PAPER = 0.35             # a cell with this much white in it's paper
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


def _black(some):
    """The lightest dark grey there's a great flat lot of: a bar, a floor, the background of a dark page. That's as black as it
    gets, and it's not to be lifted along with the shadows. 0 if there's no such thing."""
    many = np.bincount(some, minlength=256)[:48].astype(np.float32)
    round_it = np.pad(many, 2)
    round_it = (round_it[:-4] + round_it[1:-3] + round_it[3:-1] + round_it[4:]) / 4
    flat = np.nonzero((many > 0.12 * some.size) & (many > 3 * round_it))[0]
    return int(flat[-1]) if flat.size else 0


def _spread(cells, onto):
    """From those cells to every one of `onto` that touches, and on from there."""
    while True:
        p = np.pad(cells, 1)
        more = (cells | p[:-2, 1:-1] | p[2:, 1:-1] | p[1:-1, :-2] | p[1:-1, 2:]) & (onto | cells)
        if (more == cells).all():
            return cells
        cells = more


def _worthwhile(cells):
    """Not the ones in little groups: that's an icon, or a logo, and those want to be crisp."""
    left, out = cells.copy(), np.zeros_like(cells)
    while left.any():
        one = np.zeros_like(cells)
        one.flat[left.argmax()] = True
        one = _spread(one, left)
        ys, xs = np.nonzero(one)
        if min(np.ptp(ys), np.ptp(xs)) + 1 >= SMALLEST:
            out |= one
        left &= ~one
    return out


def likely(gray, before=None):
    """Which cells of the page look like picture. `before` is what they were last time: it takes more to change its mind."""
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


def whole(cells, gray):
    """...and which are, once you've stood back. A video has flat black corners and a white sky, and those are as much part of it
    as the rest: so on from what looks like picture to anything next to it that isn't paper, and whatever's in the middle. (On a
    dark page that can be the lot, which does no harm: see _black.)"""
    seeds = _worthwhile(cells)
    if not seeds.any():
        return seeds
    pic = _spread(seeds, _cells(gray >= 210) < PAPER)
    around = np.pad(~pic, 1, constant_values=True)
    outside = np.zeros_like(around)
    outside[0] = outside[-1] = outside[:, 0] = outside[:, -1] = True
    return ~_spread(outside, around)[1:-1, 1:-1]


class Painter:
    """Turns one window's pictures into ink, one after another, and remembers enough to keep them steady."""

    def __init__(self):
        self.light = None                # the darkest, the middling and the lightest there's been lately
        self.where = None                # what looked like picture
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
        some = gray[inside][::7]
        black = _black(some)
        if black and (some > black).sum() > 200:                       # how light the rest is shouldn't depend on how much of that there is
            some = some[some > black]
        now = np.percentile(some, (1, 50, 99))
        now[0] = black or now[0]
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
        self.where = likely(gray, self.where)
        pic = whole(self.where, gray)
        out = gray >= at
        if pic.any():
            h, w = gray.shape
            inside = np.repeat(np.repeat(pic, CELL, axis=0), CELL, axis=1)[:h, :w]
            out = np.where(inside, self._tone(gray, inside) > grain(gray.shape), out)
            if self.last is not None and (np.abs(gray.astype(np.int16) - self.last) > 6)[inside].sum() > max(LEAST, inside.sum() * 0.01):
                self.changes = self.changes[-9:] + [time.monotonic()]
        self.last = gray
        return out
