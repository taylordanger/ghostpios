"""Tides & Weather: today's tide curve from NOAA, the forecast and any alerts
from the National Weather Service. Both are free and need no key; both cover
the United States only.

Where you are is asked for once (a town, a ZIP code, or "lat,lon"), looked up
on OpenStreetMap's Nominatim, and kept on the Pi in
~/.local/share/ghostink/place.json, along with the nearest NOAA tide
prediction station. Tides are fetched once a day, the forecast every half
hour, in the background, so the status screen can show the next tide too.

Keys: p change place, r refresh now.
"""

import datetime as dt
import json
import logging
import math
import os
import threading
import time
import urllib.parse

from .appbase import App
from .gfx import B, CELL_W, F12, F12B, Wt, bold_text, sprite
from .widgets import LineInput, get_json, wrap

log = logging.getLogger("ghostink.tides")

DATA = os.path.expanduser("~/.local/share/ghostink")
PLACE_PATH = os.path.join(DATA, "place.json")
CACHE_PATH = os.path.join(DATA, "tides-weather.json")
STATIONS_PATH = os.path.join(DATA, "tide-stations.json")

NOMINATIM = "https://nominatim.openstreetmap.org/search?format=json&limit=1&countrycodes=us&q={}"
STATIONS = "https://api.tidesandcurrents.noaa.gov/mdapi/prod/webapi/stations.json?type=tidepredictions"
TIDES = ("https://api.tidesandcurrents.noaa.gov/api/prod/datagetter?product=predictions&application=ghostpios"
         "&begin_date={day}&range={hours}&datum=MLLW&station={station}&time_zone=lst_ldt&units=english"
         "&interval={interval}&format=json")
POINTS = "https://api.weather.gov/points/{lat:.4f},{lon:.4f}"
ALERTS = "https://api.weather.gov/alerts/active?point={lat:.4f},{lon:.4f}"
WEATHER_EVERY_S = 30 * 60
TIDES_EVERY_S = 12 * 3600

# 11x11 weather pictures: X ink, space nothing.
ICONS = {
    "sun": ["     X     ", "  X  X  X  ", "   XXXXX   ", "  XX   XX  ", " XX     XX ", "XXX     XXX",
            " XX     XX ", "  XX   XX  ", "   XXXXX   ", "  X  X  X  ", "     X     "],
    "moon": ["   XXXX    ", "  XXX      ", " XXX       ", " XX        ", "XXX        ", "XXX        ",
             "XXX        ", " XXX     X ", " XXXX  XX  ", "  XXXXXX   ", "    XX     "],
    "cloud": ["           ", "           ", "    XXX    ", "   X   X   ", " XXX    XX ", "X         X",
              "X         X", " XXXXXXXXX ", "           ", "           ", "           "],
    "rain": ["    XXX    ", "   X   X   ", " XXX    XX ", "X         X", " XXXXXXXXX ", "           ",
             "  X  X  X  ", " X  X  X   ", "           ", "  X  X  X  ", " X  X  X   "],
    "snow": ["    XXX    ", "   X   X   ", " XXX    XX ", "X         X", " XXXXXXXXX ", "           ",
             " X   X   X ", "           ", "   X   X   ", "           ", " X   X   X "],
    "storm": ["    XXX    ", "   X   X   ", " XXX    XX ", "X         X", " XXXXXXXXX ", "     XX    ",
              "    XX     ", "   XXXX    ", "     XX    ", "    XX     ", "    X      "],
    "fog": ["           ", "XXXXXXXXXX ", "           ", " XXXXXXXXXX", "           ", "XXXXXXXXXX ",
            "           ", " XXXXXXXXXX", "           ", "XXXXXXXXXX ", "           "],
    "wind": ["           ", "XXXXXXX    ", "       X   ", "XXXXXXXX   ", "           ", "XXXXXXXXXX ",
             "          X", "   XXXXXXX ", "           ", "XXXXX      ", "     X     "],
}


def icon_for(text, day=True):
    t = (text or "").lower()
    for words, name in ((("thunder", "storm"), "storm"), (("snow", "sleet", "ice", "flurr"), "snow"),
                        (("rain", "shower", "drizzle"), "rain"), (("fog", "haze", "smoke", "mist"), "fog"),
                        (("wind", "breez", "gust"), "wind"), (("cloud", "overcast"), "cloud")):
        if any(w in t for w in words):
            return name
    return "sun" if day else "moon"


def _load(path, default):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def _sound(c):
    """What came back from the weather people, or off the card, with anything that isn't what it should be left out.
    The home screen reads this too, and it would rather say nothing than fall over."""
    def number(v):
        try:
            return abs(float(v)) < 1000
        except (TypeError, ValueError):
            return False

    def rows(name, good):
        got = c.get(name)
        c[name] = [r for r in got if isinstance(r, dict) and good(r)] if isinstance(got, list) else []
    c = dict(c) if isinstance(c, dict) else {}
    rows("hilo", lambda r: isinstance(r.get("t"), str) and number(r.get("v")))
    rows("curve", lambda r: isinstance(r.get("t"), str) and number(r.get("v")))
    rows("periods", lambda r: True)
    for p in c["periods"]:
        for k in ("name", "shortForecast", "windSpeed", "windDirection", "temperatureUnit"):
            p[k] = p[k] if isinstance(p.get(k), str) else ""
    c["alerts"] = [a for a in c["alerts"] if isinstance(a, str) and a][:3] if isinstance(c.get("alerts"), list) else []
    for k in ("tides_at", "weather_at", "failed_at"):
        if not isinstance(c.get(k, 0), (int, float)):
            del c[k]
    return c


def _somewhere(p):
    """A place with a name and a position, or None."""
    if isinstance(p, dict) and isinstance(p.get("name"), str) and all(isinstance(p.get(k), (int, float)) and abs(p[k]) <= 180 for k in ("lat", "lon")):
        return p
    return None


def _save(path, data):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + ".tmp", "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        os.replace(path + ".tmp", path)
    except OSError as exc:
        log.warning("couldn't save %s: %s", path, exc)


def miles(lat1, lon1, lat2, lon2):
    p = math.pi / 180
    a = (math.sin((lat2 - lat1) * p / 2) ** 2 +
         math.cos(lat1 * p) * math.cos(lat2 * p) * math.sin((lon2 - lon1) * p / 2) ** 2)
    return 7918 * math.asin(math.sqrt(a))


def nearest_station(lat, lon, stations):
    best = None
    for s in stations:
        try:
            d = miles(lat, lon, float(s["lat"]), float(s["lng"]))
        except (KeyError, TypeError, ValueError):
            continue
        if best is None or d < best[0]:
            best = (d, s)
    return best


def _hhmm(t):
    """'2026-12-10 16:12' -> '4:12p'."""
    try:
        h, m = int(t[11:13]), t[14:16]
    except (ValueError, IndexError):
        return t
    return f"{(h % 12) or 12}:{m}{'a' if h < 12 else 'p'}"


class Service:
    """Fetches and keeps the tides and the forecast for the saved place. One
    for the whole shell: the app and the status screen both read it."""

    _one = None

    @classmethod
    def shared(cls, cfg=None):
        if cls._one is None:
            cls._one = cls(cfg)
        return cls._one

    def __init__(self, cfg=None, clock=time.time):
        self.cfg = cfg
        self.clock = clock
        self.place = _somewhere(_load(PLACE_PATH, None))
        self.cache = _sound(_load(CACHE_PATH, {}))
        self.lock = threading.Lock()
        self.busy = False
        self.error = None
        self.changed = 0.0
        if self.place is None and cfg is not None and str(getattr(cfg, "place", "") or "").strip():
            self.set_place(str(cfg.place))

    # -- where ---------------------------------------------------------------------------
    def set_place(self, text, background=True):
        """A town, ZIP or 'lat,lon' -> saved place with its nearest tide station."""
        def work():
            try:
                self._set_place(text)
                self._refresh(force=True)
            except Exception as exc:  # noqa: BLE001
                log.info("place lookup failed: %s", exc)
                self.error = f"couldn't find that: {str(exc)[:40]}"
            finally:
                self.busy = False
                self.changed = self.clock()
        self.busy, self.error = True, None
        if background:
            threading.Thread(target=work, daemon=True).start()
        else:
            work()

    def _set_place(self, text):
        t = text.strip()
        try:
            lat, lon = (float(x) for x in t.split(","))
            name = f"{lat:.3f}, {lon:.3f}"
        except ValueError:
            hits = get_json(NOMINATIM.format(urllib.parse.quote(t)))
            if not hits:
                raise LookupError("no such place") from None
            lat, lon = float(hits[0]["lat"]), float(hits[0]["lon"])
            name = ", ".join(hits[0].get("display_name", t).split(", ")[:2])
        stations = _load(STATIONS_PATH, None)
        if not stations:
            stations = get_json(STATIONS).get("stations", [])
            _save(STATIONS_PATH, [{"id": s.get("id"), "name": s.get("name"), "state": s.get("state"),
                                   "lat": s.get("lat"), "lng": s.get("lng")} for s in stations])
            stations = _load(STATIONS_PATH, [])
        place = {"name": name, "lat": lat, "lon": lon}
        override = str(getattr(self.cfg, "tide_station", "") or "").strip() if self.cfg else ""
        found = nearest_station(lat, lon, stations)
        if override:
            place.update(station=override, station_name=f"station {override}", station_miles=None)
        elif found and found[0] < 60:
            s = found[1]
            place.update(station=s["id"], station_name=f"{s['name']}, {s.get('state') or ''}".strip(", "),
                         station_miles=round(found[0], 1))
        with self.lock:
            self.place = place
            self.cache = {}
        _save(PLACE_PATH, place)
        _save(CACHE_PATH, {})

    # -- fetching -------------------------------------------------------------------------
    def maybe_refresh(self):
        """Called every minute by the shell: fetch whatever's gone stale."""
        if self.place and not self.busy and self._stale():
            self.busy = True
            threading.Thread(target=self._refresh_bg, daemon=True).start()

    def refresh_now(self):
        if self.place and not self.busy:
            self.busy = True
            threading.Thread(target=self._refresh_bg, args=(True,), daemon=True).start()

    def _stale(self):
        now = self.clock()
        c = self.cache
        tide_old = self.place.get("station") and (now - c.get("tides_at", 0) > TIDES_EVERY_S
                                                  or c.get("tides_day") != self._today())
        weather_old = now - c.get("weather_at", 0) > WEATHER_EVERY_S
        failed_recently = now - c.get("failed_at", 0) < 300
        return (tide_old or weather_old) and not failed_recently

    def _today(self):
        return dt.datetime.fromtimestamp(self.clock()).strftime("%Y%m%d")

    def _refresh_bg(self, force=False):
        try:
            self._refresh(force)
        finally:
            self.busy = False
            self.changed = self.clock()

    def _refresh(self, force=False):
        place = self.place
        if not place:
            return
        c = dict(self.cache)
        now = self.clock()
        self.error = None
        try:
            if place.get("station") and (force or now - c.get("tides_at", 0) > TIDES_EVERY_S
                                         or c.get("tides_day") != self._today()):
                day = self._today()
                hilo = get_json(TIDES.format(day=day, hours=48, station=place["station"], interval="hilo"))
                curve = get_json(TIDES.format(day=day, hours=24, station=place["station"], interval="30"))
                if "error" in hilo:
                    raise RuntimeError(hilo["error"].get("message", "NOAA said no"))
                c["hilo"] = hilo.get("predictions", [])
                c["curve"] = curve.get("predictions", [])
                c["tides_day"], c["tides_at"] = day, now
            if force or now - c.get("weather_at", 0) > WEATHER_EVERY_S:
                pts = get_json(POINTS.format(lat=place["lat"], lon=place["lon"]))["properties"]
                if pts.get("timeZone") and place.get("tz") != pts["timeZone"]:
                    place["tz"] = pts["timeZone"]                 # the clock uses this too
                    _save(PLACE_PATH, place)
                fc = get_json(pts["forecast"])["properties"]["periods"]
                c["periods"] = [{k: p.get(k) for k in ("name", "temperature", "temperatureUnit", "shortForecast",
                                                        "windSpeed", "windDirection", "isDaytime")} for p in fc[:6]]
                try:
                    al = get_json(ALERTS.format(lat=place["lat"], lon=place["lon"]))
                    c["alerts"] = [f["properties"].get("event", "") for f in al.get("features", [])][:3]
                except Exception:  # noqa: BLE001  alerts are a bonus
                    c.setdefault("alerts", [])
                c["weather_at"] = now
        except Exception as exc:  # noqa: BLE001
            log.info("tides/weather fetch failed: %s", exc)
            self.error = str(exc)[:60]
            c["failed_at"] = now
        c = _sound(c)
        with self.lock:
            self.cache = c
        _save(CACHE_PATH, c)

    # -- reading ---------------------------------------------------------------------------
    def next_tides(self, n=2):
        now = dt.datetime.fromtimestamp(self.clock()).strftime("%Y-%m-%d %H:%M")
        return [p for p in self.cache.get("hilo", []) if p.get("t", "") >= now][:n]

    def summary(self):
        """One short line for the status screen, or ''."""
        parts = []
        nxt = self.next_tides(1)
        if nxt:
            p = nxt[0]
            parts.append(f"{'high' if p.get('type') == 'H' else 'low'} {_hhmm(p['t'])} {float(p['v']):.1f}ft")
        per = self.cache.get("periods") or []
        if per:
            parts.append(f"{per[0].get('temperature')}° {(per[0].get('shortForecast') or '').lower()}")
        if self.cache.get("alerts"):
            parts.insert(0, self.cache["alerts"][0].upper())
        return "  ·  ".join(parts)


class TidesApp(App):
    title = "tides"
    kind = "tides"
    dark = True

    def __init__(self, shell):
        super().__init__(shell)
        self.svc = Service.shared(getattr(shell, "cfg", None))
        self.asking = None if self.svc.place else LineInput("WHERE ARE YOU?")
        self._seen = 0.0
        self.svc.maybe_refresh()
        from ..club import earn
        earn.event("tides")                          # Dead Air: Signal for checking the tides

    @property
    def esc_closes(self):
        return self.asking is None

    def hint(self):
        return "enter: look up  esc: cancel" if self.asking else "p: place  r: refresh"

    def key(self, ev):
        if self.asking is not None:
            if ev.name == "enter" and self.asking.text.strip():
                self.svc.set_place(self.asking.text)
                self.asking = None
            elif ev.name == "esc":
                if self.svc.place:
                    self.asking = None
                else:
                    self.finished = True          # never set up: Esc just closes
            else:
                return self.asking.key(ev)
            return True
        if ev.char == "p":
            self.asking = LineInput("WHERE ARE YOU?")
        elif ev.char == "r":
            self.svc.refresh_now()
        else:
            return False
        return True

    def tick(self, now):
        if self.svc.changed != self._seen:
            self._seen = self.svc.changed
            return True
        return False

    # -- drawing ------------------------------------------------------------------------------
    def draw(self, img, d, box, focused):
        x0, y0, x1, y1 = box
        svc = self.svc
        place = svc.place
        if self.asking is not None or not place:
            d.text((x0, y0 + 44), "Tides from NOAA, the forecast from the National", font=F12, fill=B)
            d.text((x0, y0 + 58), "Weather Service. US places only.", font=F12, fill=B)
            d.text((x0, y0 + 80), "Type a town (Newport, OR), a ZIP code,", font=F12, fill=B)
            d.text((x0, y0 + 94), "or lat,lon, then Enter.", font=F12, fill=B)
            if svc.busy:
                d.text((x0, y0 + 116), "looking...", font=F12B, fill=B)
            elif svc.error:
                d.text((x0, y0 + 116), svc.error[: (x1 - x0) // CELL_W], font=F12B, fill=B)
            d.text((x0, y1 - 12), "place names: (c) OpenStreetMap contributors", font=F12, fill=B)
            (self.asking or LineInput("WHERE ARE YOU?")).draw(d, (x0, y0, x1, 0), "kept on this Pi only")
            return
        c = svc.cache
        bold_text(d, (x0, y0), place["name"][: (x1 - x0) // CELL_W - 2])
        y = y0 + 16
        alerts = c.get("alerts") or []
        if alerts:
            d.rectangle([x0 - 2, y - 1, x1 + 2, y + 12], fill=B)
            d.text((x0 + 2, y), ("! " + "  ·  ".join(alerts))[: (x1 - x0) // CELL_W - 1], font=F12B, fill=Wt)
            y += 16
        if place.get("station"):
            chart_h = max(50, min(100, (y1 - y) // 2 - 20))
            self._chart(img, d, (x0, y, x1, y + chart_h), c)
            y += chart_h + 4
            sm = place.get("station_miles")
            d.text((x0, y), f"tides: {place.get('station_name', '')}" + (f" ({sm} mi)" if sm is not None else ""),
                   font=F12, fill=B)
            y += 16
        else:
            d.text((x0, y), "No NOAA tide station within 60 miles.", font=F12, fill=B)
            y += 18
        per = c.get("periods") or []
        cols = (x1 - x0 - 16) // CELL_W
        for p in per[:4]:
            if y + 13 > y1 - 14:
                break
            sprite(img, ICONS[icon_for(p.get("shortForecast"), p.get("isDaytime", True))], x0, y + 1, scale=1)
            line = f"{p.get('name', '')}: {p.get('temperature')}°  {p.get('shortForecast', '')}"
            lines = wrap(line, cols)
            for ln in lines[:2]:
                d.text((x0 + 16, y), ln, font=F12, fill=B)
                y += 13
            y += 2
        if not per and not svc.busy:
            d.text((x0, y), "No forecast yet." + (f" ({svc.error})" if svc.error else ""), font=F12, fill=B)
        at = c.get("weather_at")
        foot = ("fetching..." if svc.busy else
                f"updated {time.strftime('%-I:%M%p', time.localtime(at)).lower()}" if at else "")
        if svc.error and at:
            foot += "  (last try failed)"
        d.text((x0, y1 - 12), foot, font=F12, fill=B)

    def _chart(self, img, d, box, c):
        x0, y0, x1, y1 = box
        pts = c.get("curve") or []
        if len(pts) < 4:
            d.rectangle(box, outline=B)
            d.text(((x0 + x1) // 2, (y0 + y1) // 2 - 6), "no tide curve yet", font=F12, fill=B, anchor="ma")
            return
        vals = [float(p["v"]) for p in pts]
        lo, hi = min(vals) - 0.5, max(vals) + 0.5
        top, bot = y0 + 12, y1 - 12
        w = x1 - x0

        def xy(i, v):
            return x0 + round(i * w / (len(vals) - 1)), bot - round((v - lo) * (bot - top) / (hi - lo))
        line = [xy(i, v) for i, v in enumerate(vals)]
        poly = [(x0, bot)] + line + [(x1, bot)]
        d.polygon(poly, fill=Wt)
        for x, y in line:                       # the water, lightly shaded under the curve
            for yy in range(y + 2, bot, 3):
                if (x + yy) % 4 == 0:
                    d.point((x, yy), fill=B)
        d.line(line, fill=B, width=2)
        d.line([x0, bot, x1, bot], fill=B)
        for h, label in ((0, "12a"), (6, "6a"), (12, "noon"), (18, "6p"), (24, "12a")):
            x = x0 + round(h * w / 24)
            d.line([x, bot, x, bot + 2], fill=B)
            d.text((min(max(x, x0 + 9), x1 - 14), bot + 1), label, font=F12, fill=B, anchor="ma")
        now = dt.datetime.fromtimestamp(self.svc.clock())
        nx = x0 + round((now.hour + now.minute / 60) * w / 24)
        for yy in range(top - 2, bot, 2):
            d.point((nx, yy), fill=B)
        day = now.strftime("%Y-%m-%d")
        for k, p in enumerate(q for q in c.get("hilo", []) if q.get("t", "").startswith(day)):
            t = p["t"]
            hrs = int(t[11:13]) + int(t[14:16]) / 60
            i = hrs * (len(vals) - 1) / 24
            x, y = xy(i, float(p["v"]))
            d.rectangle([x - 2, y - 2, x + 2, y + 2], fill=B)
            label = f"{_hhmm(t)} {float(p['v']):.1f}"
            ly = y - 14 if p.get("type") == "H" else y + 4
            ly = max(y0, min(bot - 12, ly))
            lx = min(max(x, x0 + len(label) * 3), x1 - len(label) * 3)
            tw = len(label) * CELL_W
            d.rectangle([lx - tw // 2 - 1, ly, lx + tw // 2, ly + 11], fill=Wt)
            d.text((lx, ly), label, font=F12, fill=B, anchor="ma")
