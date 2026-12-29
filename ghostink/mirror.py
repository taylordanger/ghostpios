"""Watch the hidden screen and decide when and how to redraw the panel.

The rules, in order:
  * nothing changed                -> do nothing
  * still changing (typing, a progress bar) -> wait until it settles for
    settle_ms, but never longer than max_latency_ms
  * first frame, panel waking up, a manual request, every `full_every`
    partials, or more than `full_threshold` of the pixels changed
                                   -> full refresh (flash, clean)
  * anything else                  -> partial refresh (fast, leaves a little ghosting)
  * quiet for idle_cleanup_s after at least cleanup_min_partials partials
                                   -> one full refresh to wipe ghosts (a lone
                                      clock tick doesn't earn a flash)
  * quiet for sleep_after_s        -> panel to sleep

The mouse has rules of its own, since a pointer that waits for things to settle
is no use to anyone. On a panel that can (see glide.py) everything above is set
aside while the mouse is in use, and for a few seconds after: the ink's pushed
along behind your hand instead. On the others whatever the mouse does is drawn
right away, a partial refresh at a time, and while it's only the pointer that's
moving, the every-so-often flash waits for it to stop.
"""

import logging
import os
import threading
import time

import numpy as np

from .panels.base import gray_to_mono, to_native

log = logging.getLogger("ghostink.mirror")

PANEL_TIMEOUT_S = 60
STARTUP_GRACE_S = 4  # wait this long for the session to draw before the first refresh
LINGER_S = 4.0       # gliding goes on this long after the mouse was last touched
HAND_S = 0.04        # let the hand get somewhere before drawing where
STROLL_S = 0.5       # the mouse is on the move if it did anything this recently
on_stuck = None      # called just before giving up on a panel that's stopped answering


def guarded(fn, *args, timeout=PANEL_TIMEOUT_S):
    """Panel calls can block forever if BUSY never releases (wrong panel, loose
    wire). Run them on a helper thread; if one hangs, exit with status 3 so
    systemd restarts us and the journal says why."""
    done, err = threading.Event(), []

    def target():
        try:
            fn(*args)
        except BaseException as exc:  # noqa: BLE001
            err.append(exc)
        finally:
            done.set()

    threading.Thread(target=target, daemon=True).start()
    if not done.wait(timeout):
        log.error("panel stopped responding for %ss (BUSY stuck?). Check the wiring and "
                  "the panel setting, then restart.", timeout)
        try:
            if on_stuck is not None:
                on_stuck()
        except Exception:  # noqa: BLE001
            log.exception("giving up on the panel")
        logging.shutdown()
        os._exit(3)
    if err:
        raise err[0]


def decide(changed_frac, partials_since_full, panel_awake, supports_partial, cfg, forced=False, moving=False, playing=False):
    if forced or not panel_awake or not supports_partial:
        return "full"
    if partials_since_full >= cfg.full_every * (3 if moving or playing else 1):      # not under the mouse, or every ten seconds of a film
        return "full"
    if changed_frac > cfg.full_threshold:
        return "full"
    return "partial"


class Mirror:
    def __init__(self, source, panel, rotate, cfg):
        self.source = source
        self.panel = panel
        self.rotate = rotate
        self.cfg = cfg
        self.full_request = threading.Event()
        self.sleep_request = threading.Event()
        self.dither = cfg.dither_mode()
        self.shown = None
        self.partials = 0
        self.stats = {"full": 0, "partial": 0}
        self.done = (None, None)        # (source frame tag, when) of the last refresh to finish
        self._rest_tag = None
        self._job = None                # somebody else's turn with the panel (see lend)
        self._wake = threading.Event()  # something's happened that shouldn't wait for the next poll
        self.glide = None               # a Glide, on a panel that can (see glide.py)
        self._glided = 0.0              # what the mouse had last done when we stopped
        self._wear = 0.0

    def poke(self):
        """There's something new to look at."""
        self._wake.set()

    def lend(self, fn):
        """Let fn(show, panel) have the panel to itself, on the mirror's own thread.
        `show(picture)` puts a PIL picture up with a full refresh. The shell's
        screen comes back, freshly drawn, when fn returns or fails."""
        self._job = fn
        self.poke()

    def _run_job(self):
        fn, self._job = self._job, None

        def show(img):
            mono = np.asarray(img.convert("1"), dtype=bool)
            self._guarded(self.panel.show_full, self.panel.encode(to_native(mono, self.rotate)))
        try:
            fn(show, self.panel)
        except Exception:  # noqa: BLE001  whatever went wrong, the panel comes back to the shell
            log.exception("the borrowed panel")
        self.shown = None
        self.full_request.set()

    def request_full(self):
        self.full_request.set()
        self.poke()

    def request_sleep(self):
        """Sleep the panel now; the next change wakes it with a full refresh."""
        self.sleep_request.set()
        self.poke()

    def rest_after(self, tag):
        """Sleep the panel as soon as it has finished showing the source's frame
        `tag` (or a later one). None cancels."""
        self._rest_tag = tag

    def _guarded(self, fn, *args):
        guarded(fn, *args)

    def _push(self, mono, kind):
        tag = getattr(self.source, "tag", None)
        buf = self.panel.encode(to_native(mono, self.rotate))
        t0 = time.monotonic()
        if kind == "full":
            self._guarded(self.panel.show_full, buf)
            self.partials = 0
            if self.glide is not None:
                self.glide.pushed_s = 0.0
        else:
            self._guarded(self.panel.show_partial, buf)
            self.partials += 1
        self.stats[kind] += 1
        self.shown = mono
        self.done = (tag, time.monotonic())
        log.debug("%s refresh in %.2fs", kind, time.monotonic() - t0)
        self._rest(tag)

    def _rest(self, tag):
        """To sleep, if this is the frame somebody wanted left up."""
        rest = self._rest_tag
        if rest is not None and tag is not None and tag >= rest:
            self._rest_tag = None
            self._guarded(self.panel.sleep)

    # -- while the mouse is in use --------------------------------------------------------------------------------
    def _moused(self):
        """When the mouse last did anything on this screen."""
        return getattr(self.source, "moused", 0.0)

    def _wanted(self):
        """Somebody else has plans for the panel."""
        return self._job is not None or self.full_request.is_set()

    def _left(self, at):
        """How much longer to keep at it, if the mouse last did something `at`."""
        plain = str(getattr(self.cfg, "pointer", "quick")).lower() == "plain"
        return 0.0 if plain else at + LINGER_S - time.monotonic()

    def _can_glide(self):
        g, at = self.glide, self._moused()
        if g is None or not g.able or self.shown is None or self._wanted() or self.sleep_request.is_set() or self._rest_tag is not None:
            return False
        return at > self._glided and self._left(at) > 0 and not np.array_equal(self.source.mono(), self.shown)

    def _glide(self, stop):
        """Push the ink along behind the mouse until it's been still for a while, or somebody else wants the panel.
        Whatever the shell draws in the meantime goes up the same way."""
        g, source, spent = self.glide, self.source, 0.0
        page, up = self.shown, False                          # what we're pushing towards, and whether it's there

        def black(mono):
            return ~to_native(mono, self.rotate)

        def arrived():
            if (page != self.shown).mean() > 0.02:            # not just the pointer: an ordinary partial's worth
                self._wear += 1
            self.shown, self.done = page, (tag, time.monotonic())
        try:
            g.begin(black(page))
            while not stop.is_set() and not self._wanted():
                g.soon()
                self._wake.clear()
                self._glided = self._moused()
                new, tag = source.mono(), source.tag
                if new is not page:
                    lots = (new != page).mean() > self.cfg.full_threshold
                    page, up = new, False
                    if lots:
                        g.turn(black(page))
                if g.step(black(page)):
                    up = False
                elif not up:
                    arrived()
                    up = True
                left = self._left(self._glided)
                if not up and left <= 0:                      # something else keeps changing. It can do that the ordinary way
                    g.settle(black(page))
                    arrived()
                    up = True
                if g.tired(up):
                    self.full_request.set()
                elif up:
                    if left <= 0 or self.sleep_request.is_set() or self._rest_tag is not None:
                        break
                    g.idle()
                    self._wake.wait(min(left, 0.25))
            carry_on = up and not stop.is_set() and not self._wanted()
            spent = g.end(self.panel.encode(to_native(page, self.rotate)) if carry_on else None)
            if not up:
                self.shown = None
        except Exception as exc:  # noqa: BLE001  whatever it was, a full refresh sorts the panel out
            log.debug("gliding", exc_info=True)
            g.missed(exc)
            self.shown, up = None, False
            self.full_request.set()
        self._wear += spent
        self.partials += int(self._wear)
        self._wear %= 1
        self.stats["glided"] = self.stats.get("glided", 0) + spent
        if up:
            self._rest(self.done[0])

    def _strolling(self, now):
        """Is the mouse on the move?"""
        return now - self._moused() < STROLL_S and self.shown is not None

    def _only_pointer(self):
        """Is the pointer all there is that's new?"""
        return getattr(self.source, "tag", None) == self.done[0]

    def run(self, stop):
        cfg = self.cfg
        poll = cfg.poll_ms / 1000
        settle = cfg.settle_ms / 1000
        max_latency = cfg.max_latency_ms / 1000
        started = time.monotonic()
        last_raw = self.source.raw()  # the empty screen: wait for the session to draw on it
        first_change = last_change = None
        last_push = started

        while not stop.is_set():
            self._wake.clear()
            if self._job is not None:
                self._run_job()
            if self._can_glide():
                self._glide(stop)
                last_raw = first_change = None
                last_push = time.monotonic()
                continue
            now = time.monotonic()
            # A sleep request follows the final frame. If it arrives during raw(),
            # wait for the next sample so the sleep message cannot wake the panel.
            sleep_requested = self.sleep_request.is_set()
            raw = self.source.raw()
            if last_raw is None or not np.array_equal(raw, last_raw):
                last_raw = raw
                last_change = now
                if first_change is None:
                    first_change = now

            forced = self.full_request.is_set()
            moving = first_change is not None and self._strolling(now)
            playing = first_change is not None and self.shown is not None and getattr(self.source, "playing", False)
            due = first_change is not None and (playing or now - last_change >= settle or now - first_change >= max_latency or
                                                moving and now - first_change >= HAND_S)
            if self.shown is None and first_change is None and (
                    now - started >= STARTUP_GRACE_S or getattr(self.source, "ready", False)):
                forced = True  # nothing new drawn (or the source is ready now): show what there is
            if sleep_requested and first_change is None and not forced:
                self.sleep_request.clear()
                if self.panel.awake:
                    self._guarded(self.panel.sleep)
            if due or forced:
                first_change = None
                self.full_request.clear()
                mono = gray_to_mono(self.source.gray(last_raw), cfg.threshold, self.dither)
                if self.shown is None or forced:
                    kind = "full"
                else:
                    diff = mono != self.shown
                    changed = int(diff.sum())
                    kind = None
                    if changed:
                        kind = decide(changed / diff.size, self.partials, self.panel.awake,
                                      self.panel.supports_partial, cfg, moving=moving and self._only_pointer(), playing=playing)
                if kind:
                    self._push(mono, kind)
                    last_push = time.monotonic()

            elif first_change is None and self.panel.awake and self.shown is not None:
                quiet = now - last_push
                if cfg.idle_cleanup_s and self.partials >= cfg.cleanup_min_partials and quiet >= cfg.idle_cleanup_s:
                    log.debug("idle: clearing ghosting")
                    self._push(self.shown, "full")
                    last_push = time.monotonic()
                elif cfg.sleep_after_s and quiet >= cfg.sleep_after_s:
                    log.debug("idle: panel to sleep")
                    self._guarded(self.panel.sleep)

            wait = poll
            if first_change is not None:                      # no later than it's due
                soon = min(last_change + settle, first_change + (HAND_S if moving else max_latency)) - time.monotonic()
                wait = min(wait, max(0.0, soon))
            self._wake.wait(wait)
