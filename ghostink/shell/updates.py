"""Update ghostpios: what you have, what there is, and the way back.

Fetching and installing happen in a terminal window (`ghostink update`), where
you can watch, and where it can ask for your password if your Pi wants one.
This is the part with the buttons on.
"""

import os
import time

from .. import alive, update
from . import deck, gfx
from .clicks import Clicky
from .gfx import B, F12, F12B, Wt
from .widgets import Fetcher

COMMAND = "/usr/local/bin/ghostink"
LOOK_AGAIN_S = 1800


class UpdatesApp(Clicky):
    title = "updates"
    kind = "updates"
    dark = "native"
    _last = {}                      # channel: (when, Offer), so opening it again doesn't ask again

    def __init__(self, shell):
        super().__init__(shell)
        self.fetch = Fetcher()
        self.offer = None
        self.error = ""
        self.have = alive.came_from()
        self.before = alive.previous() if alive.listening() else None
        self.look()

    @property
    def channel(self):
        return "main" if str(getattr(self.shell.cfg, "updates", "releases")).lower() == "main" else "releases"

    @property
    def installed(self):
        """Is this copy one that can be updated? (Not if somebody's running it out of a folder.)"""
        return bool(alive.build()) and os.path.exists(COMMAND)

    def hint(self):
        return "r: look again  esc: back"

    # -- looking ----------------------------------------------------------------------------------------------------
    def look(self, again=False):
        when, offer = self._last.get(self.channel, (0, None))
        self.error = ""
        if offer is not None and not again and time.monotonic() - when < LOOK_AGAIN_S:
            self.offer = offer
            return
        self.offer = None
        self.fetch.run(self.channel, update.look, self.channel)

    def tick(self, now):
        news = False
        for channel, offer, exc in self.fetch.take():
            if channel != self.channel:
                continue                                              # you've changed your mind since
            news = True
            if exc is None:
                self.offer = offer
                self._last[channel] = time.monotonic(), offer
            else:
                said = str(exc).rstrip(".") if isinstance(exc, update.Trouble) else update.reason(exc)
                self.error = said[:1].upper() + said[1:] + "."
        return news

    # -- doing things --------------------------------------------------------------------------------------------
    def key(self, ev):
        if ev.char == "r":
            self.look(again=True)
            return True
        return self.pick(ev)

    def _update(self):
        argv = [COMMAND, "update"] + (["--main"] if self.channel == "main" else [])
        if update.standing(self.offer, self.have, self.shell.version or update.__version__) != "new":
            argv.append("--again")
        self.shell.open_command("Update ghostpios", argv, "update-ghostpios")

    def _back(self):
        def do():
            if alive.next_time("back"):
                self.shell.start_again()
            else:
                self.shell.alert("error", "It isn't listening", ["Whatever starts the shell", "didn't leave a way to ask."])
        self.shell.confirm = (f"Go back to {self.before}?", do, ["YES: the screen starts again.", "Your files and saves stay.", "You can come forward again."])
        self.shell.dirty()

    def _choose(self, channel):
        if channel != self.channel:
            self.shell.cfg.updates = channel
            self.shell._keep(updates=channel)
            self.look()

    # -- drawing -------------------------------------------------------------------------------------------------
    def draw(self, img, d, box, focused):
        self._begin(box, focused)
        x0, y0, x1, y1 = box
        small = y1 - y0 < 200 or x1 - x0 < 340
        version = self.shell.version or update.__version__
        how = update.standing(self.offer, self.have, version) if self.offer else ""
        y = y0
        if not small:
            y = self._plates(img, d, x0, y + 8, x1, version, how)
        else:
            says = {"new": f"{self.offer.version} IS OUT" if self.offer else "", "same": "THE NEWEST", "ahead": "AHEAD OF GITHUB"}.get(how, "LOOKING...")
            if self.offer and how == "new" and self.offer.version == version:
                says = "THERE'S MORE"
            y = self._tag(d, x0, y, f"{version}  {'OFFLINE' if self.error else says}") - 3
        foot = y1 - (22 if small else 44)
        self._news(d, x0, y, x1, foot - 6, how)
        things = []
        if self.installed and self.offer:
            put = {"new": "UPDATE", "ahead": f"USE {self.offer.version}" + ("" if small else " INSTEAD")}.get(how, "AGAIN" if small else "PUT IT IN AGAIN")
            things.append((put, "update", self._update))
        elif self.error:
            things.append(("LOOK AGAIN", "again", lambda: self.look(again=True)))
        if self.before:
            things.append((f"GO BACK TO {self.before}" if not small else f"BACK: {self.before}", "back", self._back))
        if things:
            self._buttons(d, x0, x1, foot, 18 if small else 22, things)
        if not small:
            y, x = y1 - 14, x0
            for channel, label in (("releases", "RELEASES"), ("main", "EVERYTHING, AS IT LANDS")):
                w = 18 + int(d.textlength(label, font=F12))
                at = (x, y - 1, x + w + 4, y + 13)
                lit = self._lit(at, channel)
                if lit:
                    d.rectangle(at, fill=Wt)
                ink, paper = (B, Wt) if lit else (Wt, B)
                d.ellipse((x + 3, y + 1, x + 13, y + 11), fill=paper, outline=ink)
                if channel == self.channel:
                    d.ellipse((x + 6, y + 4, x + 10, y + 8), fill=ink)
                d.text((x + 18, y), label, font=F12, fill=ink)
                self._thing(at, channel, lambda c=channel: self._choose(c))
                x += w + 18
        self._was_on = self._on(*self._at) if self._at else []

    def _plates(self, img, d, x0, y, x1, version, how):
        """What you have, an arrow, and what there is."""
        wide, tall = (x1 - x0 - 44) // 2, 62
        day = lambda t: time.strftime("%d %b", time.localtime(t)).lstrip("0").upper() if t else ""             # noqa: E731
        sha = (self.have.get("commit") or "")[:7]
        left = (x0, y, x0 + wide, y + tall)
        right = (x1 - wide, y, x1, y + tall)
        deck.bezel(d, left, title="YOU HAVE")
        deck.bezel(d, right, title="THERE IS")
        gfx.big_text(img, ((left[0] + left[2]) // 2, y + 13), version, scale=2 if len(version) < 9 else 1, invert=True)
        d.text(((left[0] + left[2]) // 2, y + tall - 15), sha or day(self.have.get("when")) or " ", font=F12, fill=Wt, anchor="ma")
        mid, o = (right[0] + right[2]) // 2, self.offer
        if o is None:
            text = "?" if self.error else "..."
            gfx.big_text(img, (mid, y + 13), text, scale=2, invert=True)
            under = "NOBODY HOME" if self.error else "LOOKING"
        else:
            gfx.big_text(img, (mid, y + 13), o.version, scale=2 if len(o.version) < 9 else 1, invert=True)
            under = f"{day(o.when)}  {o.commit[:7]}" if o.kind == "main" else f"RELEASED {day(o.when)}"
        d.text((mid, y + tall - 15), under, font=F12, fill=Wt, anchor="ma")
        cx, cy = (left[2] + right[0]) // 2, y + tall // 2
        if how in ("new", "ahead"):                                    # this way (or, if yours is newer, that way)
            for i in range(3):
                x, dx = cx - 13 + i * 9, 7 if how == "new" else -7
                x += 7 if how == "ahead" else 0
                d.line([(x, cy - 7), (x + dx, cy), (x, cy + 7)], fill=Wt, width=2)
        elif how:
            for dy in (-4, 3):
                d.rectangle((cx - 9, cy + dy, cx + 9, cy + dy + 2), fill=Wt)
        return y + tall + 8

    def _news(self, d, x0, y, x1, foot, how):
        o, news = self.offer, []
        if self.error:
            head, lines = "COULDN'T REACH GITHUB", [self.error, "Is the Pi online? Nothing's been changed."]
        elif o is None:
            head, lines = "ONE MOMENT", ["Asking GitHub what's new."]
        elif how == "new":
            head, lines, news = "WHAT'S NEW", [] if o.notes else ["It doesn't say."], o.notes
        elif how == "ahead":
            head, lines = "YOU'RE AHEAD", [f"This is newer than {'the newest release' if o.kind == 'release' else 'what is on GitHub'}. Leave it be."]
        else:
            head, lines, news = "NOTHING NEWER", ["You've got the lot."] + (["What came last:"] if o.notes else []), o.notes
        if self.channel == "releases" and o is not None and o.kind == "main":
            lines.insert(1, "There hasn't been a release yet, so this is everything as it lands.")
        if not self.installed:
            lines = ["This copy's being run out of a folder, so it can't update itself."]
        d.text((x0, y), head, font=F12B, fill=Wt)
        d.line((x0 + int(d.textlength(head, font=F12B)) + 6, y + 7, x1, y + 7), fill=Wt)
        y += 16
        for ln, bullet in [(ln, False) for ln in lines] + [(ln, True) for ln in news]:
            for j, t in enumerate(gfx.wrap(ln, x1 - x0 - (12 if bullet else 0))):
                if y + 12 > foot:
                    return
                if bullet and j == 0:
                    d.rectangle((x0 + 1, y + 5, x0 + 4, y + 8), fill=Wt)
                d.text((x0 + (12 if bullet else 0), y), t, font=F12, fill=Wt)
                y += 13
            y += 2
