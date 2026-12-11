"""GhostPiOS After Hours: the boot reel and the idle scenes.

Boot reel: boot_00.png to boot_03.png ("TUNING . .. ...", "SIGNAL FOUND"),
once, when the shell starts on a panel. Each frame stays at least HOLD_S
after the panel has finished drawing it, then the next goes up; after the
last, the shell. Any key skips the rest.

Idle scenes: after `after_hours` minutes without a key, click or button,
the four scenes take turns, `after_hours_every` seconds each (90 to start
with). The panel sleeps between them. The first key or nudge brings back
whatever was on screen and goes no further.

The art is 400x300, one bit. Smaller panels get it scaled down to fit and
larger ones the biggest whole-number enlargement that fits, nearest-neighbour
both ways, centred on black.
"""

from pathlib import Path

from PIL import Image

ART_DIR = Path(__file__).resolve().parent.parent / "art" / "after_hours"
BOOT = ["boot_00", "boot_01", "boot_02", "boot_03"]
SCENES = ["first_contact", "midnight_matinee", "rain_check", "whale_frequency"]
HOLD_S = 0.75            # at least this long on each boot frame, once the panel has drawn it
MAX_WAIT_S = 20          # a panel that never says it's done doesn't hold the shell up longer than this

_art = {}
_fitted = {}


def picture(name):
    if name not in _art:
        with Image.open(ART_DIR / f"{name}.png") as im:
            _art[name] = im.convert("1")
    return _art[name]


def fit(name, size):
    """`name`'s picture on a black screen of `size`, scaled to fit, pixels kept square."""
    key = (name, tuple(size))
    if key not in _fitted:
        src = picture(name)
        W, H = size
        w, h = src.size
        if w <= W and h <= H:
            k = min(W // w, H // h)
            nw, nh = w * k, h * k
        else:
            s = min(W / w, H / h)
            nw, nh = max(1, round(w * s)), max(1, round(h * s))
        out = Image.new("1", (W, H), 0)
        out.paste(src if (nw, nh) == (w, h) else src.resize((nw, nh), Image.NEAREST), ((W - nw) // 2, (H - nh) // 2))
        _fitted[key] = out
    return _fitted[key]


class BootReel:
    """Which boot frame is up, and when to move on. `panel_done()` says when
    the panel last finished a refresh, and of which frame."""

    def __init__(self, size, panel_done=None, hold=HOLD_S, max_wait=MAX_WAIT_S):
        self.size = size
        self.panel_done = panel_done          # () -> (frame number it drew, when it finished), or None
        self.hold, self.max_wait = hold, max_wait
        self.step = 0
        self.frame_no = None                  # the shell frame this step was drawn in
        self.drawn_at = None                  # when the shell drew it
        self.done_at = None                   # when the panel finished showing it
        self.log = []                         # (step, done_at, moved_on_at), for checking

    @property
    def name(self):
        return BOOT[self.step]

    def image(self):
        return fit(self.name, self.size)

    def drawn(self, frame_no, now):
        if self.frame_no is None:
            self.frame_no, self.drawn_at = frame_no, now

    def tick(self, now):
        """True when the next boot frame (or the shell, after the last) should go up."""
        if self.frame_no is None:
            return False
        if self.done_at is None:
            seen = self.panel_done() if self.panel_done else (self.frame_no, self.drawn_at)
            if seen and seen[0] is not None and seen[0] >= self.frame_no:
                self.done_at = seen[1]
            elif now - self.drawn_at >= self.max_wait:
                self.done_at = now
        if self.done_at is not None and now - self.done_at >= self.hold:
            self.log.append((self.step, self.done_at, now))
            self.step += 1
            self.frame_no = self.drawn_at = self.done_at = None
            return True
        return False

    @property
    def finished(self):
        return self.step >= len(BOOT)


class Scenes:
    """The idle scenes: when they start, which one is up, when it changes."""

    def __init__(self, cfg, size):
        self.size = size
        try:
            self.after = max(0.0, float(getattr(cfg, "after_hours", 5) or 0)) * 60
        except (TypeError, ValueError):
            self.after = 300.0
        self.every = max(10, int(getattr(cfg, "after_hours_every", 90) or 90))
        self.showing = False
        self.i = -1                           # carries on where it left off next time
        self.since = 0.0

    def due(self, now, last_input):
        return bool(self.after) and not self.showing and now - last_input >= self.after

    def begin(self, now):
        self.showing = True
        self.next(now)

    def next(self, now):
        self.i = (self.i + 1) % len(SCENES)
        self.since = now

    def tick(self, now):
        """True when it's time for the next scene."""
        if self.showing and now - self.since >= self.every:
            self.next(now)
            return True
        return False

    def end(self):
        self.showing = False

    @property
    def name(self):
        return SCENES[self.i]

    def image(self):
        return fit(self.name, self.size)

