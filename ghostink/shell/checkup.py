"""Settings check: what's in ghostink.txt that doesn't make sense, line by line.

Nothing in there can stop the shell from starting any more, so this is where
it gets to say what it left out. An alert brings you here the first time there's
something to say, and F1, About after that.
"""

from . import deck, gfx
from .appbase import App
from .gfx import B, F12, F12B, Wt


class CheckupApp(App):
    title = "settings check"
    kind = "checkup"

    def __init__(self, shell):
        super().__init__(shell)
        self.first = 0
        self.fits = 1

    @property
    def problems(self):
        return list(getattr(self.shell.cfg, "problems", []))

    def hint(self):
        return "up/down: more  esc: back" if len(self.problems) > self.fits or self.first else "esc: back"

    def _step(self, n):
        was, self.first = self.first, max(0, min(self.first + n, len(self.problems) - 1))
        return self.first != was

    def key(self, ev):
        return ev.name in ("up", "down", "pageup", "pagedown") and self._step(
            {"up": -1, "down": 1, "pageup": -self.fits, "pagedown": self.fits}[ev.name])

    def wheel(self, steps, x, y):
        return self._step(-steps)

    def draw(self, img, d, box, focused):
        x0, y0, x1, y1 = box
        deck.heading(d, x0, y0, x1, "THESE WERE LEFT AS THEY WERE")
        y = y0 + 20
        if not self.problems:
            d.text((x0, y), "Every setting makes sense. Carry on.", font=F12, fill=B)
            return
        self.fits = 0
        foot = gfx.wrap("Put them right on any computer: ghostink.txt is on the part of the card that opens like a USB stick.", x1 - x0)
        floor = y1 - 14 * len(foot) - 8 if y1 - y0 > 170 else y1
        for p in self.problems[self.first:]:
            words = gfx.wrap(p.why, x1 - x0 - 12)
            if y + 14 * (1 + len(words)) > floor and self.fits:
                break
            at = f" {p.line} " if p.line else " ! "
            w = int(d.textlength(at, font=F12B))
            d.rectangle((x0, y, x0 + w, y + 13), fill=B)
            d.text((x0, y), at, font=F12B, fill=Wt)
            d.text((x0 + w + 6, y), gfx.fit_text(d, p.text, F12B, x1 - x0 - w - 8), font=F12B, fill=B)
            for t in words:
                y += 14
                d.text((x0 + 12, y), t, font=F12, fill=B)
            y += 19
            self.fits += 1
        if floor < y1:
            for i, t in enumerate(foot):
                d.text((x0, floor + 8 + 14 * i), t, font=F12, fill=B)
