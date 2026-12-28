"""A pointer that keeps up with your hand.

An ordinary quick refresh takes e-paper the best part of half a second, so a
pointer drawn that way hops: here, and then half a screen over there. The 4.2" V2
can do better. The games keep its drive switched on and push the ink a little at
a time (panels/turbo.py), and so does this for as long as the mouse is in use.
Where the pointer is gets looked up afresh before every push, twenty-odd times a
second, and only the dots it's leaving or arriving at are pushed.

Whatever else changes in the meantime goes up the same way, so a click shows at
once too. A few seconds after you let go of the mouse the panel gets its own
settings back, and its memories set right, and carries on from what's there: no
flash.

How the chip behaves comes from the panel speed test, or Doom, or Game Boo, if
one of them has been to see. If not, it goes by the panel this was written on.
Either way the first push of every outing is timed. A chip that isn't doing what
it was told gets a full refresh and is asked again, more carefully. After that
it's left alone.

When to glide, and what to show, is mirror.py's business. This is the how.
"""

import logging
import time

from .mirror import guarded
from .panels import turbo as T

log = logging.getLogger("ghostink.glide")

PUSH_MS = 32                      # short enough to look like movement, long enough to see it
SLOW_PUSH_MS = 48                 # for a chip that has to be switched on again for every one
TURN_MS = 96                      # when most of the page changes: see Turbo.flash
TIRED_S = 600                     # of pushing since the last proper refresh
CHANCES = 2
TYPICAL = {"dead_ms": 14.0, "was_ms": 95.0, "quick": True, "frame_ms": {2: 20.2, 3: 13.4, 4: 10.1, 5: 8.05}}


class OutOfStep(RuntimeError):
    """The chip took far too long over a push, or no time at all."""


def fit(panel):
    """A Glide for this panel, or None if it's not one that can."""
    return Glide(panel) if T.supported(panel) else None


class Glide:
    def __init__(self, panel):
        self.panel = panel
        self.turbo = None
        self.misses = 0                                       # in a row
        self.guessing = False                                 # nobody's measured this chip,
        self.nimble = True                                    # but it'll push without being switched on again, for all we know,
        self.slips = True                                     # and can be taken over without a reset
        self.pushed_s = 0.0                                   # since the last proper refresh: the mirror says when that is
        self.think, self.began = 0.004, 0.0                   # seconds to work out the next picture, lately
        self.first, self.expect, self.frame_ms, self._was = False, 0.0, 0.0, 0.0

    @property
    def able(self):
        return self.misses < CHANCES

    def _know(self):
        """(what the chip does, which way is black, how fast to talk to it)"""
        from .shell import speedtest as S
        old = S.kept()
        m = S.Sitting.known(old) if old.get("panel", self.panel.name) == self.panel.name else None
        black = old.get("black")
        if m is None or black not in (0, 1):
            return TYPICAL, 1, 10_000_000
        return m, black, 20_000_000 if (old.get("wire_20mhz") or {}).get("clean") else 10_000_000

    def begin(self, black):
        """Take the panel, which is showing `black`."""
        from .shell.speedtest import frames_for
        m, polarity, hz = self._know()
        if self.turbo is None:
            self.turbo = T.open_turbo(self.panel)
        t = self.turbo
        self.guessing = m is TYPICAL
        t.quick, t.black = m["quick"] and self.nimble, polarity
        if self.panel.awake and self.slips:
            t.slip_in(hz)
        else:
            guarded(t.enter, hz)
            self.panel.woken()
        rate = max(m["frame_ms"])
        self.frame_ms = m["frame_ms"][rate]
        frames = frames_for(m, rate, PUSH_MS if t.quick else SLOW_PUSH_MS)
        self.expect = (m["dead_ms" if t.quick else "was_ms"] + frames * self.frame_ms) / 1000
        self.first, self._was = True, t.driven_s
        t.start(frames, rate, T.finish(frames * self.frame_ms), shown=black)
        t.prime()

    def soon(self):
        """Hang on until there's only just time to work out the next picture before the ink's ready for it. Wherever the
        mouse has got to by then is where the pointer goes."""
        self.turbo.nearly(self.think + 0.0015)
        self.began = time.perf_counter()

    def step(self, black):
        """One push towards a picture. Returns how many dots were pushed, 0 when it's all there."""
        self.think += (min(0.05, time.perf_counter() - self.began) - self.think) / 8
        moved = self.turbo.step(black)
        if moved and self.first:
            self.first = False
            self._check(self.turbo.done())
        return moved

    def _check(self, took):
        """Is it doing what we told it? The Pi might just have been busy elsewhere, so ask twice more before blaming anyone."""
        for _ in range(2):
            if self.expect / 2 < took < self.expect * 3:
                return
            took = self.turbo.blank()
        if not self.expect / 2 < took < self.expect * 3:
            raise OutOfStep(f"a push takes it {took * 1000:.0f} ms, not {self.expect * 1000:.0f}")

    def turn(self, black):
        """Most of the page is new: there and back in two long pushes, which leaves nothing of the old one behind."""
        self.turbo.flash(black, TURN_MS, self.frame_ms)

    def settle(self, black):
        self.turbo.settle(black)

    def idle(self):
        """Nothing to push just now. If that goes on, the drive has a rest."""
        self.turbo.idle()

    def tired(self, still):
        """Is the ink due a proper refresh? It can wait for you to stop, but not forever."""
        return self.pushed_s + self.turbo.driven_s - self._was > (TIRED_S if still else TIRED_S * 1.2)

    def end(self, buf=None):
        """Drive off. With `buf`, the page as the panel's own driver wants it, the panel's ready for ordinary refreshes
        of all kinds. Without, it had better get a full one. Returns how many seconds of pushing that was."""
        t = self.turbo
        t.leave()
        if buf is not None:
            guarded(self.panel.take_back, buf)
        spent, self._was = t.driven_s - self._was, t.driven_s
        self.pushed_s += spent
        if not self.first:
            self.misses = 0
        return spent

    def missed(self, why):
        self.misses += 1
        self.slips = False
        if self.guessing:
            self.nimble = False
        log.warning("%s. %s", why, "Once more from the top" if self.able else "Ordinary refreshes from here on")
        if self.turbo is not None:
            self.turbo.pushing = False
            try:
                self.turbo.leave()
            except Exception as exc:  # noqa: BLE001  the full refresh that's coming resets it
                log.info("leaving: %s", exc)
