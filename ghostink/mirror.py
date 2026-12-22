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
        logging.shutdown()
        os._exit(3)
    if err:
        raise err[0]


def decide(changed_frac, partials_since_full, panel_awake, supports_partial, cfg, forced=False):
    if forced or not panel_awake or not supports_partial:
        return "full"
    if partials_since_full >= cfg.full_every:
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

    def lend(self, fn):
        """Let fn(show, panel) have the panel to itself, on the mirror's own thread.
        `show(picture)` puts a PIL picture up with a full refresh. The shell's
        screen comes back, freshly drawn, when fn returns or fails."""
        self._job = fn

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

    def request_sleep(self):
        """Sleep the panel now; the next change wakes it with a full refresh."""
        self.sleep_request.set()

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
        else:
            self._guarded(self.panel.show_partial, buf)
            self.partials += 1
        self.stats[kind] += 1
        self.shown = mono
        self.done = (tag, time.monotonic())
        log.debug("%s refresh in %.2fs", kind, time.monotonic() - t0)
        rest = self._rest_tag
        if rest is not None and tag is not None and tag >= rest:
            self._rest_tag = None
            self._guarded(self.panel.sleep)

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
            if self._job is not None:
                self._run_job()
            now = time.monotonic()
            # A sleep request follows the final frame. If it arrives during raw(),
            # wait for the next sample so the sleep message cannot wake the panel.
            sleep_requested = self.sleep_request.is_set()
            raw = self.source.raw()
            if not np.array_equal(raw, last_raw):
                last_raw = raw
                last_change = now
                if first_change is None:
                    first_change = now

            forced = self.full_request.is_set()
            due = first_change is not None and (now - last_change >= settle or now - first_change >= max_latency)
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
                                      self.panel.supports_partial, cfg)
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

            stop.wait(poll)
