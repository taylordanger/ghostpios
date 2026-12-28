"""Timer: countdowns, alarms and Pomodoro, kept by the shell so they go off
with the app closed (and survive a restart). When one's up, an alert panel
comes up and Ghostie makes a fuss; the bottom bar shows the next one.

Keys: p Pomodoro (25 work, 5 break; every 4th break is 15), n countdown,
a alarm at a time, d d remove, Esc back.
"""

import datetime as dt
import json
import logging
import os
import time

from ..textfile import read_json
from .appbase import App
from .gfx import B, F12, F12B, big_text
from . import deck
from .widgets import LineInput, ListView

log = logging.getLogger("ghostink.timer")

STATE_PATH = os.path.expanduser("~/.local/share/ghostink/timers.json")
WORK, BREAK, LONG = 25 * 60, 5 * 60, 15 * 60


def left_text(secs):
    secs = max(0, int(secs))
    if secs >= 3600:
        return f"{secs // 3600}h{(secs % 3600) // 60:02d}"
    return f"{(secs + 59) // 60}m"


class Timers:
    """What's ticking. One per shell."""

    def __init__(self, clock=time.time):
        self.clock = clock
        self.items = [t for t in read_json(STATE_PATH, []) if isinstance(t, dict) and isinstance(t.get("end"), (int, float))
                      and isinstance(t.get("name"), str) and isinstance(t.get("kind", ""), str)]

    def _save(self):
        try:
            os.makedirs(os.path.dirname(STATE_PATH), exist_ok=True)
            with open(STATE_PATH + ".tmp", "w", encoding="utf-8") as fh:
                json.dump(self.items, fh)
            os.replace(STATE_PATH + ".tmp", STATE_PATH)
        except OSError as exc:
            log.warning("couldn't save timers: %s", exc)

    def add(self, name, secs, kind="count", **extra):
        t = {"name": name, "end": self.clock() + secs, "kind": kind, **extra}
        self.items.append(t)
        self.items.sort(key=lambda x: x["end"])
        self._save()
        return t

    def alarm(self, hhmm):
        h, m = (int(x) for x in hhmm.strip().replace(".", ":").split(":"))
        now = dt.datetime.fromtimestamp(self.clock())
        at = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if at <= now:
            at += dt.timedelta(days=1)
        return self.add(f"alarm {h:02d}:{m:02d}", at.timestamp() - self.clock(), "alarm")

    def pomodoro(self):
        self.items = [t for t in self.items if t.get("kind") != "pomo"]
        return self.add("focus", WORK, "pomo", phase="work", round=1)

    def remove(self, t):
        if t in self.items:
            self.items.remove(t)
            self._save()

    def due(self):
        """Timers that just ran out (a Pomodoro moves on to its next part)."""
        now = self.clock()
        out = [t for t in self.items if t["end"] <= now]
        if not out:
            return []
        self.items = [t for t in self.items if t["end"] > now]
        for t in out:
            if t.get("kind") == "pomo":
                if t["phase"] == "work":
                    long = t["round"] % 4 == 0
                    self.add("long break" if long else "break", LONG if long else BREAK, "pomo",
                             phase="break", round=t["round"])
                else:
                    self.add("focus", WORK, "pomo", phase="work", round=t["round"] + 1)
        self._save()
        return out

    def next(self):
        return self.items[0] if self.items else None

    def footer(self):
        t = self.next()
        if not t:
            return ""
        label = {"alarm": "ALARM", "count": "TIMER"}.get(t.get("kind"), t["name"].upper())
        return f"{label} {left_text(t['end'] - self.clock()).upper()}"


def fire(shell, t):
    """What happens when a timer runs out."""
    if t.get("kind") == "pomo":
        if t["phase"] == "work":
            lines = ["Focus done. Up, stretch,", "haunt the kitchen.", "Break's on."]
            title = "Break time"
        else:
            lines = ["Break's over.", "Back to it, mortal.", ""]
            title = "Focus"
    elif t.get("kind") == "alarm":
        title, lines = "Alarm", [t["name"], "BOO. Time to go.", ""]
    else:
        title, lines = "Time's up", [t["name"], "Ghostie's been", "counting."]
    shell.alert("warning", title, [ln for ln in lines if ln], seconds=300)
    if t.get("kind") != "alarm" and not (t.get("kind") == "pomo" and t.get("phase") != "work"):
        from ..club import earn
        earn.event("timer")                          # Dead Air: Signal for a finished focus or countdown


class TimerApp(App):
    title = "timer"
    kind = "timer"
    host = "timer"
    dark = True

    def __init__(self, shell):
        super().__init__(shell)
        self.list = ListView()
        self.asking = None
        self.armed = None
        self._minute = None

    @property
    def timers(self):
        return self.shell.timers

    @property
    def esc_closes(self):
        return self.asking is None

    def hint(self):
        return "enter: start  esc: cancel" if self.asking else "p: pomodoro  n: countdown  a: alarm"

    def key(self, ev):
        if self.asking is not None:
            kind, box = self.asking
            if ev.name == "enter" and box.text.strip():
                try:
                    if kind == "count":
                        mins = float(box.text.strip().rstrip("m"))
                        self.timers.add(f"{mins:g} min timer", mins * 60)
                    else:
                        self.timers.alarm(box.text)
                    self.asking = None
                except ValueError:
                    self.shell.say(["That's not a time", "Ghostie knows."], 4)
            elif ev.name == "esc":
                self.asking = None
            else:
                return box.key(ev)
            return True
        items = self.timers.items
        if ev.char != "d":
            self.armed = None
        if self.list.key(ev.name, len(items)):
            return True
        if ev.char == "p":
            self.timers.pomodoro()
            self.shell.say(["25 minutes of focus.", "Ghostie will keep", "watch."], 5)
        elif ev.char == "n":
            self.asking = ("count", LineInput("MINUTES"))
        elif ev.char == "a":
            self.asking = ("alarm", LineInput("AT (HH:MM)"))
        elif ev.char == "d" and items:
            t = items[min(self.list.sel, len(items) - 1)]
            if self.armed is t:
                self.timers.remove(t)
                self.armed = None
            else:
                self.armed = t
                self.shell.say(["Press d again", "to stop it."], 4)
        else:
            return False
        return True

    def tick(self, now):
        m = int(time.time() // 60)
        if m != self._minute:
            self._minute = m
            return True
        return False

    def draw(self, img, d, box, focused):
        x0, y0, x1, y1 = box = deck.room(self, box, 200)
        t = self.timers.next()
        mid = (x0 + x1) // 2
        if t:
            left = t["end"] - self.timers.clock()
            big_text(img, (mid, y0 + 2), left_text(left).upper(), scale=4 if x1 - x0 > 240 else 3)
            d.text((mid, y0 + 76), t["name"].upper(), font=F12B, fill=B, anchor="ma")
            end = time.strftime("%H:%M", time.localtime(t["end"]))
            d.text((mid, y0 + 90), f"until {end}", font=F12, fill=B, anchor="ma")
        else:
            big_text(img, (mid, y0 + 2), "--", scale=4 if x1 - x0 > 240 else 3)
            d.text((mid, y0 + 76), "NOTHING TICKING", font=F12B, fill=B, anchor="ma")
        rows = [(x["name"], time.strftime("%H:%M", time.localtime(x["end"])), False) for x in self.timers.items]
        self.list.draw(img, d, (x0, y0 + 108, x1, y1), "TIMERS", rows, focused and not self.asking,
                       ["p: Pomodoro  n: countdown  a: alarm"])
        if self.asking is not None:
            self.asking[1].draw(d, (x0, y0, x1, 0), "minutes" if self.asking[0] == "count" else "24-hour, like 07:30")
