"""Keeping the shell's clock right.

Raspberry Pi OS starts out on UTC/London time, and nothing on a freshly
flashed GhostPiOS asks where you are. So, unless timezone in ghostink.txt
names one, the shell works the time zone out once it's online: from the place
Tides & weather knows (the Weather Service says which zone it's in), or else
from your network's public address (ipapi.co, then ip-api.com). It sets the Pi's
own zone too (timedatectl), so the terminal agrees. The minutes
themselves come from the internet's clocks (systemd-timesyncd) and the Pi
5's own real-time clock.

Apps > Time & date shows what's what, picks a zone by hand, and switches
between the 24- and 12-hour clock. The choice lives in
~/.local/share/ghostink/clock.json.
"""

import json
import logging
import os
import subprocess
import threading
import time

from .. import rights
from ..config import Problem
from .appbase import App
from .gfx import B, CELL_W, F12, F12B, big_text
from . import deck
from .widgets import LineInput, ListView, get_json

log = logging.getLogger("ghostink.clock")

STATE_PATH = os.path.expanduser("~/.local/share/ghostink/clock.json")
PLACE_PATH = os.path.expanduser("~/.local/share/ghostink/place.json")
ZONEINFO = "/usr/share/zoneinfo"
LOOKUPS = [("https://ipapi.co/json/", "timezone"), ("http://ip-api.com/json/?fields=timezone", "timezone")]
RETRY_S = 300
_hours = [24]


def all_zones():
    try:
        import zoneinfo
        names = zoneinfo.available_timezones()
    except Exception:  # noqa: BLE001
        names = set()
    skip = ("posix/", "right/", "SystemV/", "Etc/")
    return sorted(z for z in names if "/" in z and not z.startswith(skip)) + ["UTC"]


def valid(zone):
    zone = (zone or "").strip()
    if not zone or ".." in zone or zone.startswith("/"):
        return False
    return zone == "UTC" or os.path.isfile(os.path.join(ZONEINFO, zone))


def system_zone():
    try:
        out = subprocess.run(["timedatectl", "show", "-p", "Timezone", "--value"], capture_output=True, text=True,
                             timeout=5).stdout.strip()
        if out:
            return out
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        real = os.path.realpath("/etc/localtime")
        if "zoneinfo/" in real:
            return real.split("zoneinfo/", 1)[1]
    except OSError:
        pass
    return "UTC"


def synced():
    """True/False: is the clock set from the internet? None if we can't tell."""
    try:
        out = subprocess.run(["timedatectl", "show", "-p", "NTPSynchronized", "--value"], capture_output=True,
                             text=True, timeout=5).stdout.strip()
        return {"yes": True, "no": False}.get(out)
    except (OSError, subprocess.SubprocessError):
        return None


def shown_zone():
    return os.environ.get("TZ") or system_zone()


def apply(zone, system=True):
    """Use zone now (this process and what it starts) and, if we may, for the
    whole Pi. Returns True if the Pi's own setting changed too."""
    if not valid(zone):
        raise ValueError(f"no such time zone: {zone}")
    os.environ["TZ"] = zone
    time.tzset()
    if not system or system_zone() == zone:
        return False
    return rights.ask("timezone", zone, plain=("timedatectl", "set-timezone", zone), timeout=15) is not None


def detect():
    """The zone you're probably in: from Tides & weather's place, or your network."""
    try:
        with open(PLACE_PATH, encoding="utf-8") as fh:
            tz = json.load(fh).get("tz")
        if valid(tz):
            return tz, "your place in Tides & weather"
    except (OSError, ValueError, AttributeError):
        pass
    for url, field in LOOKUPS:
        try:
            tz = get_json(url, timeout=10).get(field)
            if valid(tz):
                return tz, "your network"
        except Exception as exc:  # noqa: BLE001
            log.info("time zone lookup %s: %s", url, exc)
    return None, None


def hhmm(t=None):
    """The time as the clock shows it: 20:54, or 8:54 on the 12-hour clock."""
    lt = time.localtime(t)
    if _hours[0] == 12:
        return f"{(lt.tm_hour % 12) or 12}:{lt.tm_min:02d}"
    return time.strftime("%H:%M", lt)


def ampm(t=None):
    return ("AM" if time.localtime(t).tm_hour < 12 else "PM") if _hours[0] == 12 else ""


def zone_label(zone=None):
    zone = zone or shown_zone()
    off = -time.timezone if not time.localtime().tm_isdst else -time.altzone
    sign = "+" if off >= 0 else "-"
    off = abs(off)
    return f"{zone} ({time.strftime('%Z')}, UTC{sign}{off // 3600}{':%02d' % (off % 3600 // 60) if off % 3600 else ''})"


class Clock:
    """The shell's clock keeper: applies the chosen zone at start, works one out
    when nobody has chosen, and remembers 12/24-hour."""

    def __init__(self, cfg=None, say=None):
        self.cfg = cfg
        self.say = say
        self.state = self._load()
        _hours[0] = 12 if self.state.get("hours") == 12 else 24
        self.found = None
        self.tried = None                # when we last looked (None: not yet)
        self.busy = False

    def _load(self):
        try:
            with open(STATE_PATH, encoding="utf-8") as fh:
                data = json.load(fh)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save(self):
        try:
            os.makedirs(os.path.dirname(STATE_PATH), exist_ok=True)
            with open(STATE_PATH + ".tmp", "w", encoding="utf-8") as fh:
                json.dump(self.state, fh)
            os.replace(STATE_PATH + ".tmp", STATE_PATH)
        except OSError as exc:
            log.warning("couldn't save the clock: %s", exc)

    @property
    def setting(self):
        return str(getattr(self.cfg, "timezone", "auto") or "auto").strip()

    def start(self):
        want = self.setting
        if want.lower() not in ("auto", "off", ""):
            try:
                apply(want)
                self.state.update(zone=want, how="ghostink.txt")
                self._save()
            except ValueError:
                log.warning("timezone = %s isn't a time zone", want)
                if hasattr(self.cfg, "problems"):
                    self.cfg.problems.append(Problem("ghostink.txt", 0, f"timezone = {want}", "no such time zone. Say it like America/New_York"))
        elif self.state.get("zone") and valid(self.state["zone"]):
            apply(self.state["zone"], system=self.state.get("how") != "off")
        self.poll()

    def wants_detecting(self):
        return self.setting.lower() in ("auto", "") and not self.state.get("zone")

    def poll(self):
        """Every minute: pick up a finished lookup, or start one if it's time."""
        if self.found is not None:
            zone, source = self.found
            self.found = None
            if zone:
                self.choose(zone, how="auto")
                if self.say:
                    self.say([f"Clock set to {zone.split('/')[-1].replace('_', ' ')}", f"time ({source}).",
                              "Apps > Time & date"], 20)
                return True
        if self.wants_detecting() and not self.busy and (self.tried is None or time.monotonic() - self.tried > RETRY_S):
            self.detect_now()
        return False

    def detect_now(self):
        self.busy, self.tried = True, time.monotonic()

        def work():
            try:
                self.found = detect()
            finally:
                self.busy = False
        threading.Thread(target=work, daemon=True).start()

    def choose(self, zone, how="chosen"):
        changed = apply(zone)
        self.state.update(zone=zone, how=how)
        self._save()
        return changed

    def toggle_hours(self):
        _hours[0] = 12 if _hours[0] == 24 else 24
        self.state["hours"] = _hours[0]
        self._save()
        return _hours[0]


class ClockApp(App):
    """Time & date: the time, the zone, whether the clock is synced; pick a zone."""
    title = "time & date"
    kind = "clock"
    host = "clock"
    dark = True

    def __init__(self, shell):
        super().__init__(shell)
        self.picking = None
        self.list = ListView()
        self.zones = all_zones()
        self._minute = None
        self._synced = synced()

    @property
    def clock(self):
        return self.shell.clock

    @property
    def esc_closes(self):
        return self.picking is None

    def hint(self):
        return "enter: use it  esc: cancel" if self.picking else "z: zone  a: auto  h: 12/24h"

    def _matches(self):
        q = (self.picking.text if self.picking else "").strip().lower().replace(" ", "_")
        return [z for z in self.zones if q in z.lower()] if q else self.zones

    def key(self, ev):
        if self.picking is not None:
            found = self._matches()
            if ev.name == "esc":
                self.picking = None
            elif ev.name == "enter" and found:
                zone = found[min(self.list.sel, len(found) - 1)]
                self.clock.choose(zone)
                self.picking = None
                self.shell.say([f"Clock on {zone}."], 6)
            elif self.list.key(ev.name, len(found)):
                pass
            elif self.picking.key(ev):
                self.list.sel = 0
            else:
                return False
            return True
        if ev.char == "z" or ev.name == "enter":
            self.picking = LineInput("TIME ZONE")
            here = shown_zone()
            self.list.sel = self.zones.index(here) if here in self.zones else 0
        elif ev.char == "a":
            self.clock.state.pop("zone", None)
            self.clock.detect_now()
            self.shell.say(["Working out where", "you are..."], 5)
        elif ev.char == "h":
            self.shell.say([f"{self.clock.toggle_hours()}-hour clock."], 4)
        else:
            return False
        return True

    def tick(self, now):
        m = int(time.time() // 60)
        if m != self._minute:
            self._minute = m
            self._synced = synced()
            return True
        return False

    def draw(self, img, d, box, focused):
        x0, y0, x1, y1 = box = deck.room(self, box, 200)
        mid = (x0 + x1) // 2
        if self.picking is not None:
            found = self._matches()
            rows = [(z.replace("_", " "), "", z == shown_zone()) for z in found]
            self.list.draw(img, d, (x0, y0 + 40, x1, y1), f"{len(found)} ZONES", rows, focused,
                           ["No zone matches that."])
            self.picking.draw(d, (x0, y0, x1, 0), "type a city: los angeles")
            return
        big_text(img, (mid, y0 + 2), hhmm() + (" " + ampm() if ampm() else ""), scale=4 if x1 - x0 > 260 else 3)
        d.text((mid, y0 + 74), time.strftime("%A %d %B %Y").upper(), font=F12B, fill=B, anchor="ma")
        y = y0 + 96
        lines = [("ZONE", zone_label())]
        how = self.clock.state.get("how")
        lines.append(("SET BY", {"auto": "worked out automatically", "chosen": "you",
                                 "ghostink.txt": "timezone in ghostink.txt"}.get(how, "the Pi's default")))
        s = self._synced
        lines.append(("SYNCED", "yes, with internet time" if s else "not yet (needs the network)" if s is False
                      else "can't tell"))
        lines.append(("CLOCK", f"{24 if ampm() == '' else 12}-hour"))
        for label, value in lines:
            d.text((x0, y), label, font=F12B, fill=B)
            d.text((x0 + 60, y), value[: (x1 - x0 - 60) // CELL_W], font=F12, fill=B)
            y += 15
        if self.clock.busy:
            d.text((x0, y + 4), "working out your time zone...", font=F12, fill=B)
