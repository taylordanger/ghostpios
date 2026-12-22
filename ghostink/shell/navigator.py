"""Navigator: where you are, on a map that works with no signal. Nell knows the way.

  Map      you, your trail, the streets, and a line to where you're headed
  Stars    the satellites overhead, joined into a constellation
  Places   your marks and what's on the map, nearest first; Enter goes there
  Maps     fetch an area once over Wi-Fi, keep it on the card
  Plug in  which GPS to listen to

Keys on the map: arrows look around, + - zoom, space back to you, m mark this
spot, h heading up / north up, b back the way you came, x save the trail as
GPX, t trail on / off, w colour the trail by Wi-Fi strength, s stop.
"""

import json
import logging
import math
import os
import random
import time

from ..senses import gps as G
from . import deck, gfx, mapdata
from .airwaves import quick
from .appbase import App
from .gfx import B, F12, F12B, Wt
from .operators import TabbedApp, face, panel
from .widgets import Fetcher, LineInput

log = logging.getLogger("ghostink.navigator")

ZOOMS = (0.6, 1.2, 2.5, 5, 10, 20, 40, 80)               # metres per pixel
HERE_M = 18                                              # closer than this is "there"


def dist(m):
    return f"{m:.0f} m" if m < 995 else f"{m / 1000:.1f} km" if m < 99500 else f"{m / 1000:.0f} km"


def turn(course, want):
    """Which way to bear, given where you're heading and where you should."""
    off = (want - course + 180) % 360 - 180
    a = abs(off)
    side = "right" if off > 0 else "left"
    return ("straight on" if a < 20 else f"bear {side}" if a < 60 else f"turn {side}" if a < 130 else "turn around")


class Track:
    """Marks, the place you're headed for, and the trail behind you. One for the whole shell."""

    _one = None
    STEP_M, KEEP = 8, 6000

    @classmethod
    def shared(cls):
        if cls._one is None:
            cls._one = cls()
        return cls._one

    def __init__(self, path=None):
        self.path = path or os.path.expanduser("~/.local/share/ghostink/navigator.json")
        self.marks, self.trail, self.target, self.on = [], [], None, False
        self.walked = 0.0
        self.saved_at = 0.0
        try:
            with open(self.path, encoding="utf-8") as fh:
                d = json.load(fh)
            self.marks = [m for m in d.get("marks", []) if {"name", "lat", "lon"} <= set(m)]
            self.trail = [list(p) for p in d.get("trail", []) if len(p) == 5]
            self.target, self.on = d.get("target"), bool(d.get("on"))
            self.walked = float(d.get("walked", 0))
        except (OSError, ValueError, TypeError, AttributeError):
            pass

    def save(self):
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            fd = os.open(self.path + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump({"marks": self.marks, "trail": self.trail, "target": self.target, "on": self.on,
                           "walked": round(self.walked)}, fh)
            os.replace(self.path + ".tmp", self.path)
        except OSError as exc:
            log.info("couldn't save the trail: %s", exc)
        self.saved_at = time.monotonic()

    def poll(self, gps):
        """Called about once a second by the shell. True when the trail grew."""
        f = gps.fix
        if not self.on or gps.want == "demo" or not gps.fresh(4) or (f.hdop or 1) > 5:
            return False
        if self.trail:
            step = G.metres(self.trail[-1][:2], (f.lat, f.lon))
            if step < self.STEP_M:
                return False
            if time.time() - self.trail[-1][2] < 120:
                self.walked += step
        link = quick()
        self.trail = (self.trail + [[round(f.lat, 6), round(f.lon, 6), int(time.time()), f.alt,
                                     link["dbm"] if link else None]])[-self.KEEP:]
        if time.monotonic() - self.saved_at > 60:
            self.save()
        return True


class NavigatorApp(TabbedApp, App):
    title = "navigator"
    kind = "navigator"
    TABS = ("Map", "Stars", "Places", "Maps", "Plug in")
    dark = True

    def __init__(self, shell):
        super().__init__(shell)
        self.gps = shell.senses.gps
        self.demo = self.gps.want == "demo"
        self.track = Track.shared()
        if not self.track.trail and not self.demo:
            self.track.on = True
        self.fetch = Fetcher()
        self.maps = mapdata.saved()
        self.map = None
        self.zoom = 2
        self.pan = [0.0, 0.0]                 # metres east, north of you
        self.heading_up = False
        self.by_wifi = False
        self.sel = 0
        self.naming = None                    # (LineInput, what to do with it)
        self.busy = ""
        self.note = ""
        self.shown = None
        self.drawn = 0.0
        self.demo_target = None
        self.demo_marks = []
        if self.demo:
            self.zoom = 3
            m = mapdata.port_signal()
            p = m["places"][0]
            self.demo_target = {"name": p[1], "lat": p[2], "lon": p[3]}
        elif self.gps.state() == "looking":
            self.tab = 4

    # -- what's what -------------------------------------------------------------------------------------------
    @property
    def target(self):
        return self.demo_target if self.demo else self.track.target

    @target.setter
    def target(self, v):
        if self.demo:
            self.demo_target = v
        else:
            self.track.target = v
            self.track.save()

    @property
    def marks(self):
        return self.demo_marks if self.demo else self.track.marks

    def here(self):
        """(lat, lon) now, or the last known spot, or None."""
        f = self.gps.fix
        if f.lat or f.lon:
            return f.lat, f.lon
        if self.track.trail and not self.demo:
            return tuple(self.track.trail[-1][:2])
        return None

    def centre(self):
        here = self.here()
        if here is None:
            m = self._map(None)
            here = (m["lat"], m["lon"]) if m else None
        if here is None:
            return None
        return G.offset(self.pan[0], self.pan[1], here)

    def _map(self, at):
        if self.demo:
            if not (self.map and self.map.get("demo")):
                self.map = mapdata.port_signal()
            return self.map
        if at is None:
            self.map = self.map or (self.maps[0] if self.maps else None)
        else:
            self.map = mapdata.best_for(self.maps, at) or self.map
        return self.map

    def spots(self):
        """[(metres or None, name, kind, lat, lon, mark or None)] nearest first."""
        here = self.here()
        out = [(m["name"], "mark", m["lat"], m["lon"], m) for m in self.marks]
        m = self._map(here)
        if m:
            out += [(n, k, la, lo, None) for k, n, la, lo in m["places"] if n]
        rows = [(G.metres(here, (la, lo)) if here else None, n, k, la, lo, mk) for n, k, la, lo, mk in out]
        return sorted(rows, key=lambda r: (r[0] is None, r[0] or 0))[:60]

    def map_rows(self):
        """[(label, right-hand text, what to do)] for the Maps tab."""
        rows = []
        here = self.here() if self.gps.fresh(3600) and not self.demo else None
        from .tides import Service
        place = Service.shared(self.shell.cfg).place
        for at, name in ((here, "around you"), ((place["lat"], place["lon"]) if place else None,
                                                "around " + place["name"].split(",")[0] if place else "")):
            if at:
                rows += [(f"Get: {label}", name, ("get", name, at, r)) for r, label in mapdata.SIZES]
        rows += [(m["name"], f"{m['r'] / 1000:.1f} km", ("map", m)) for m in self.maps]
        return rows

    # -- time passing --------------------------------------------------------------------------------------------
    def tick(self, now):
        for key, res, exc in self.fetch.take():
            self.busy = ""
            if exc is not None:
                self.note = str(exc)[:90]
            else:
                self.maps = mapdata.saved()
                self.map = res
                self.note = f"Got it: {len(res['lines'])} streets and shores. It works offline from here on."
            return True
        f = self.gps.fix
        state = self.gps.state()
        if self.tab == 0:
            scale = ZOOMS[self.zoom]
            key = (state, round(f.lat * 111320 / (scale * 4)), round(f.lon * 80000 / (scale * 4)),
                   round((f.course or 0) / 20), self.busy)
            every = 1.5
        elif self.tab == 1:
            key, every = (state, tuple(sorted((k, v[2] // 4) for k, v in f.sats.items())), int(now // 60)), 4
        elif self.tab == 4:
            key, every = (state, self.gps.using, self.gps.error, len(f.sats), f.used), 1
        else:
            key, every = (state, self.busy), 3
        if key != self.shown and now - self.drawn >= every:
            self.shown, self.drawn = key, now
            return True
        return False

    @property
    def keeps_awake(self):
        return self.tab == 0 and self.gps.fresh()

    def close(self):
        if not self.demo:
            self.track.save()

    # -- input ----------------------------------------------------------------------------------------------------
    @property
    def esc_closes(self):
        return self.naming is None and self.tab == 0

    def hint(self):
        if self.naming:
            return "enter: keep  esc: no"
        return {0: "+- zoom  m: mark  tab: more", 1: "esc: map", 2: "enter: go there  d: forget",
                3: "enter: get / open  d: delete", 4: "enter: listen to it"}[self.tab]

    def set_tab(self, i):
        self.tab, self.sel, self.note, self.shown = i, 0, "", None
        if i == 4:
            self._sources = G.sources()

    def _count(self):
        return len(self.spots() if self.tab == 2 else self.map_rows() if self.tab == 3 else self._src())

    def _src(self):
        if not hasattr(self, "_sources"):
            self._sources = G.sources()
        return self._sources

    def key(self, ev):
        if self.naming:
            box, act = self.naming
            if ev.name == "esc":
                self.naming = None
            elif ev.name == "enter":
                self.naming = None
                act(box.text.strip())
            else:
                return box.key(ev)
            return True
        if self.tab_key(ev):
            return True
        if ev.name == "esc":
            self.set_tab(0)
            return True
        if self.tab == 0:
            return self._map_key(ev)
        if self.tab == 1:
            return False
        n = self._count()
        if ev.name in ("up", "down") and n:
            self.sel = (self.sel + (1 if ev.name == "down" else -1)) % n
        elif ev.name == "enter" and n:
            self._pick(min(self.sel, n - 1))
        elif ev.char == "d" and n:
            self._drop(min(self.sel, n - 1))
        elif ev.char == "m":
            self._mark()
        else:
            return False
        return True

    def _map_key(self, ev):
        step = 60 * ZOOMS[self.zoom]
        ways = {"left": (-step, 0), "right": (step, 0), "up": (0, step), "down": (0, -step)}
        c = ev.char or ""
        if ev.name in ways:
            self.pan = [self.pan[0] + ways[ev.name][0], self.pan[1] + ways[ev.name][1]]
        elif c and c in "+=":
            self.zoom = max(0, self.zoom - 1)
        elif c and c in "-_":
            self.zoom = min(len(ZOOMS) - 1, self.zoom + 1)
        elif ev.name in ("space", "enter"):
            self.pan = [0.0, 0.0]
        elif c == "m":
            self._mark()
        elif c == "h":
            self.heading_up = not self.heading_up
        elif c == "w":
            self.by_wifi = not self.by_wifi
        elif c == "t" and not self.demo:
            self.track.on = not self.track.on
            self.track.save()
            self.note = "Trail on. It's only kept on this card." if self.track.on else "Trail off."
        elif c == "b" and self.track.trail and not self.demo:
            p = self.track.trail[0]
            self.target = {"name": "where you started", "lat": p[0], "lon": p[1]}
        elif c == "s":
            self.target = None
        elif c == "x" and self.track.trail and not self.demo:
            self._export()
        else:
            return False
        return True

    def _mark(self):
        at = self.centre() if self.tab == 0 else self.here()
        if at is None:
            self.note = "I don't know where that is yet."
            return

        def keep(name):
            self.marks.append({"name": name or f"Mark {len(self.marks) + 1}", "lat": at[0], "lon": at[1],
                               "at": int(time.time())})
            if not self.demo:
                self.track.save()
        self.naming = (LineInput("MARK THIS SPOT", f"Mark {len(self.marks) + 1}"), keep)

    def _export(self):
        name = time.strftime("trail-%Y-%m-%d-%H%M")
        path = os.path.expanduser(f"~/trails/{name}.gpx")
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(mapdata.gpx(name, self.track.trail, self.track.marks))
            self.note = f"Saved in Files: trails/{name}.gpx"
        except OSError as exc:
            self.note = f"Couldn't save it: {exc}"

    def _pick(self, i):
        if self.tab == 2:
            _, name, _, la, lo, _ = self.spots()[i]
            self.target = {"name": name, "lat": la, "lon": lo}
            self.pan = [0.0, 0.0]
            self.set_tab(0)
        elif self.tab == 3:
            do = self.map_rows()[i][2]
            if do[0] == "map":
                self.map = do[1]
                here = self.here()
                if here:
                    k = math.cos(math.radians(here[0]))
                    self.pan = [(do[1]["lon"] - here[1]) * 111320 * k, (do[1]["lat"] - here[0]) * 111320]
                self.set_tab(0)
            elif not self.busy:
                _, name, at, r = do
                label = name.replace("around ", "").replace("you", "") or time.strftime("Around me %b %d")
                self.busy = "Asking OpenStreetMap. Big areas take a minute."
                self.note = ""
                self.fetch.run("map", mapdata.download, label, at[0], at[1], r)
        elif self.tab == 4:
            key = self._src()[i][0]
            self.demo = key == "demo"
            self.map = None
            self.gps.choose(key)
            G.save_choice(key)
            if self.demo:
                p = mapdata.port_signal()["places"][0]
                self.demo_target = {"name": p[1], "lat": p[2], "lon": p[3]}
                self.set_tab(0)

    def _drop(self, i):
        if self.tab == 2:
            mk = self.spots()[i][5]
            if mk:
                self.marks.remove(mk)
                if not self.demo:
                    self.track.save()
        elif self.tab == 3:
            do = self.map_rows()[i][2]
            if do[0] == "map":
                m = do[1]

                def gone():
                    try:
                        os.remove(m["path"])
                    except OSError:
                        pass
                    self.maps = mapdata.saved()
                    self.map = None
                self.shell.confirm = (f"Delete {m['name'][:18]}?", gone)

    def mouse(self, kind, x, y, button=""):
        if kind != "down":
            return False
        if self.tab_click(x, y):
            return True
        if self.tab >= 2:
            i = getattr(self, "_top", 0) + int((y + self._oy - self._list_y) // 14)
            if y + self._oy >= self._list_y and 0 <= i < self._count():
                if i == self.sel:
                    self._pick(i)
                else:
                    self.sel = i
                return True
        return False

    def wheel(self, steps, x, y):
        if self.tab == 0:
            self.zoom = max(0, min(len(ZOOMS) - 1, self.zoom - steps))
        elif self.tab >= 2 and self._count():
            self.sel = max(0, min(self._count() - 1, self.sel - steps))
        return True

    # -- drawing -----------------------------------------------------------------------------------------------------
    def draw(self, img, d, box, focused):
        x0, y0, x1, y1 = box
        small = y1 - y0 < 130
        if small:
            self._ox, self._oy, self.tab_boxes, y = x0, y0, [], y0
        else:
            y = self.draw_tabs(d, box, focused)
        area = (x0, y, x1, y1)
        if small and self.tab in (0, 1):
            self._needle(img, d, area)
        else:
            (self._draw_map, self._stars, self._places, self._maps, self._plug)[self.tab](img, d, area, small)
        if self.naming:
            self.naming[0].draw(d, (x0 + 12, y1 - 46, x1 - 12, 0), "enter: keep it")

    def guide(self):
        """Nell's line: where to go, or what's missing."""
        f, t, here = self.gps.fix, self.target, self.here()
        if self.note:
            return self.note
        state = self.gps.state()
        if state in ("off", "looking"):
            return "No GPS talking to me. Try the Plug in tab."
        if state == "talking":
            return (f"I hear it, but no position yet. {len(f.sats)} satellites in view. Give it open sky and a "
                    "minute or two.")
        if not t:
            return "Pick somewhere in Places and I'll take you there."
        m = G.metres(here, (t["lat"], t["lon"]))
        if m < HERE_M:
            return f"This is it: {t['name']}."
        want = G.bearing(here, (t["lat"], t["lon"]))
        if f.course is None:
            return f"{t['name']}: {dist(m)} {G.point(want)}. Start walking and I'll steer."
        mins = m / max(0.5, f.speed) / 60
        eta = f" About {mins:.0f} min." if 1 <= mins < 600 else ""
        return f"{t['name']}: {dist(m)} {G.point(want)}, {turn(f.course, want)}.{eta}"

    def _needle(self, img, d, box):
        """Small panels: an arrow and a distance, big enough to read at arm's length."""
        x0, y0, x1, y1 = box
        f, t, here = self.gps.fix, self.target, self.here()
        r = min(y1 - y0, 44) // 2 - 1
        cx, cy = x0 + r + 2, (y0 + y1) // 2
        d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=B, width=2)
        if t and here:
            want = G.bearing(here, (t["lat"], t["lon"]))
            self._arrow(d, cx, cy, r - 4, want - (f.course or 0))
        for i, ln in enumerate(gfx.wrap(self.guide(), x1 - x0 - 2 * r - 12)[: max(1, (y1 - y0) // 13)]):
            d.text((x0 + 2 * r + 12, y0 + i * 13), ln, font=F12B if i == 0 else F12, fill=B)

    @staticmethod
    def _arrow(d, cx, cy, r, deg, fill=B, edge=None):
        a = math.radians(deg)

        def at(k, off):
            return cx + k * math.sin(a + off), cy - k * math.cos(a + off)
        d.polygon([at(r, 0), at(r * 0.8, 2.5), at(r * 0.35, math.pi), at(r * 0.8, -2.5)], fill=fill, outline=edge)

    def _draw_map(self, img, d, box, small):
        x0, y0, x1, y1 = box
        strip = y1 - 40
        at = self.centre()
        here = self.here()
        if at is None:
            panel(img, d, box, "nell", [self.guide() + " Or take the demo walk, from there too."])
            return
        m = self._map(here)
        mx0, my0, mx1, my1 = x0, y0, x1, strip - 4
        sub_w, sub_h = mx1 - mx0 + 1, my1 - my0 + 1
        from PIL import Image, ImageDraw
        pic = Image.new("1", (sub_w, sub_h), Wt)
        pd = ImageDraw.Draw(pic)
        scale = ZOOMS[self.zoom]
        k = math.cos(math.radians(at[0]))
        rot = math.radians(self.gps.fix.course or 0) if self.heading_up else 0.0
        cs, sn = math.cos(rot), math.sin(rot)

        def xy(lat, lon):
            e, n = (lon - at[1]) * 111320 * k / scale, (lat - at[0]) * 111320 / scale
            return sub_w / 2 + e * cs - n * sn, sub_h / 2 - (e * sn + n * cs)
        if m:
            paint(pic, pd, m, xy, scale)
        else:
            for x in range(0, sub_w, 24):
                for y in range(0, sub_h, 24):
                    pd.point([(x, y), (x + 1, y), (x, y + 1)], fill=B)
        if not self.demo:
            self._draw_trail(pd, xy)
        t = self.target
        if t and here:
            a, b = xy(*here), xy(t["lat"], t["lon"])
            dashed(pd, a, b)
            self._flag(pd, b, t["name"], sub_w, sub_h)
        for mk in self.marks:
            x, y = xy(mk["lat"], mk["lon"])
            if 0 <= x < sub_w and 0 <= y < sub_h and not (t and t["name"] == mk["name"]):
                pd.polygon([(x, y - 6), (x + 5, y), (x, y + 6), (x - 5, y)], fill=B, outline=Wt)
                label(pd, x, y - 19, mk["name"])
        if here:
            x, y = xy(*here)
            if -10 < x < sub_w + 10 and -10 < y < sub_h + 10:
                pd.ellipse([x - 12, y - 12, x + 12, y + 12], fill=Wt, outline=B, width=2)
                if self.gps.fix.course is not None:
                    self._arrow(pd, x, y, 9, self.gps.fix.course - math.degrees(rot))
                else:
                    pd.ellipse([x - 4, y - 4, x + 4, y + 4], fill=B)
        if any(self.pan):
            pd.line([sub_w // 2 - 5, sub_h // 2, sub_w // 2 + 5, sub_h // 2], fill=B)
            pd.line([sub_w // 2, sub_h // 2 - 5, sub_w // 2, sub_h // 2 + 5], fill=B)
        # north, scale, and who drew it
        cx, cy = sub_w - 15, 16
        pd.ellipse([cx - 12, cy - 12, cx + 12, cy + 12], fill=B)
        self._arrow(pd, cx, cy, 10, -math.degrees(rot), fill=Wt)
        bar = next((b for b in (20, 50, 100, 200, 500, 1000, 2000, 5000) if b / scale >= 34), 5000)
        w = round(bar / scale)
        credit = m["credit"] if m else "No map here yet: see Maps"
        cw = len(credit) * 6
        pd.rectangle([0, sub_h - 13, cw + 5, sub_h], fill=Wt)
        pd.text((3, sub_h - 13), credit, font=F12, fill=B)
        pd.rectangle([sub_w - w - 9, sub_h - 17, sub_w, sub_h], fill=Wt)
        pd.line([(sub_w - w - 5, sub_h - 7), (sub_w - w - 5, sub_h - 3), (sub_w - 5, sub_h - 3),
                 (sub_w - 5, sub_h - 7)], fill=B)
        pd.text((sub_w - w // 2 - 5, sub_h - 16), dist(bar).replace(".0", ""), font=F12, fill=B, anchor="ma")
        img.paste(pic, (mx0, my0))
        d.rectangle([mx0, my0, mx1, my1], outline=B)
        # Nell's strip
        d.rectangle([x0, strip, x1, y1], fill=B)
        deck.keep((x0, strip, x1, y1))
        img.paste(face("nell", 38), (x0 + 1, strip + 1))
        f = self.gps.fix
        rec = "REC " if self.track.on and not self.demo else ""
        right = f"{rec}{f.speed * 3.6:.0f} km/h" if self.gps.fresh() else rec
        if f.alt is not None and self.gps.fresh():
            right = f"{f.alt:.0f} m up  " + right
        d.text((x1 - 4, strip + 1), right, font=F12, fill=Wt, anchor="ra")
        d.text((x0 + 45, strip + 1), "NELL" + ("  DEMO" if self.demo else ""), font=F12B, fill=Wt)
        for i, ln in enumerate(gfx.wrap(self.guide(), x1 - x0 - 50)[:2]):
            d.text((x0 + 45, strip + 14 + i * 12), ln, font=F12, fill=Wt)

    def _draw_trail(self, d, xy):
        last = None
        for p in self.track.trail:
            x, y = xy(p[0], p[1])
            if last and math.hypot(x - last[0], y - last[1]) < 5:
                continue
            last = (x, y)
            r = 2
            if self.by_wifi:
                r = 0 if p[4] is None else 1 + max(0, min(4, (p[4] + 88) // 9))
            d.ellipse([x - r, y - r, x + r, y + r], fill=B, outline=Wt if r > 1 else None)

    def _flag(self, d, at, name, w, h):
        x, y = at
        if 6 <= x < w - 6 and 20 <= y < h - 4:
            d.line([x, y, x, y - 18], fill=B, width=2)
            d.polygon([(x, y - 19), (x + 12, y - 14), (x, y - 9)], fill=B)
            d.ellipse([x - 3, y - 2, x + 3, y + 2], fill=B)
            label(d, x, y + 4, name)
            return
        cx, cy = w / 2, h / 2                               # off the edge: an arrow at the rim
        a = math.atan2(y - cy, x - cx)
        k = min((w / 2 - 14) / (abs(math.cos(a)) or 1e-6), (h / 2 - 14) / (abs(math.sin(a)) or 1e-6))
        px, py = cx + k * math.cos(a), cy + k * math.sin(a)
        d.ellipse([px - 11, py - 11, px + 11, py + 11], fill=Wt, outline=B)
        self._arrow(d, px, py, 9, math.degrees(a) + 90)

    def _stars(self, img, d, box, small):
        """The sky overhead: north at the top, straight up in the middle."""
        x0, y0, x1, y1 = box
        f = self.gps.fix
        r = min((y1 - y0) // 2 - 2, 96)
        cx, cy = x0 + r + 4, y0 + (y1 - y0) // 2
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=B)
        deck.keep((cx - r, cy - r, cx + r, cy + r), round=True)
        rnd = random.Random(2)
        for _ in range(70):
            a, q = rnd.random() * 6.283, rnd.random() ** 0.5 * (r - 5)
            d.point((cx + q * math.cos(a), cy + q * math.sin(a)), fill=Wt)
        for k in (1, 2):
            rr = r * k // 3
            for a in range(0, 360, 6):
                d.point((cx + rr * math.cos(math.radians(a)), cy + rr * math.sin(math.radians(a))), fill=Wt)
        for t, dx, dy in (("N", 0, -r + 2), ("S", 0, r - 14), ("E", r - 8, -6), ("W", -r + 8, -6)):
            d.text((cx + dx, cy + dy), t, font=F12B, fill=Wt, anchor="ma")
        stars = []
        for (talker, sid), (el, az, snr) in f.sats.items():
            q = (90 - max(0, el)) / 90 * (r - 16)
            stars.append((cx + q * math.sin(math.radians(az)), cy - q * math.cos(math.radians(az)), snr, sid))
        bright = sorted((s for s in stars if s[2] >= 25), key=lambda s: -s[2])
        if len(bright) > 1:                                  # join the ones you can hear, nearest to nearest
            joined, rest = [bright[0]], bright[1:]
            while rest:
                a, b = min(((p, s) for p in joined for s in rest),
                           key=lambda ps: math.hypot(ps[0][0] - ps[1][0], ps[0][1] - ps[1][1]))
                d.line([a[:2], b[:2]], fill=Wt)
                joined.append(b)
                rest.remove(b)
        for x, y, snr, sid in stars:
            s = 2 + max(0, snr - 15) // 7
            if snr >= 20:
                d.polygon([(x, y - s - 2), (x + s // 2, y - s // 2), (x + s + 2, y), (x + s // 2, y + s // 2),
                           (x, y + s + 2), (x - s // 2, y + s // 2), (x - s - 2, y), (x - s // 2, y - s // 2)],
                          fill=Wt, outline=B)
            else:
                d.ellipse([x - 2, y - 2, x + 2, y + 2], fill=B, outline=Wt)
        tx = x0 + 2 * r + 18
        gfx.big_text(img, (tx, y0), str(len(stars)), scale=2, anchor="la")
        d.text((tx + 38, y0 + 4), "overhead", font=F12B, fill=B)
        d.text((tx + 38, y0 + 17), f"{f.used} in use", font=F12, fill=B)
        y = y0 + 38
        rows = []
        if self.gps.fresh():
            rows = [f"{abs(f.lat):.5f} {'N' if f.lat >= 0 else 'S'}", f"{abs(f.lon):.5f} {'E' if f.lon >= 0 else 'W'}",
                    f"accuracy {self._accuracy(f)}"]
        if f.utc:
            rows.append(time.strftime("GPS time %H:%M UTC", time.gmtime(f.utc)))
        for t in rows:
            d.text((tx, y), t[: (x1 - tx) // 6], font=F12, fill=B)
            y += 13
        say = {"fix": "Each one's a clock, twenty thousand km up. Bigger star, clearer voice.",
               "talking": "Joining the dots. It needs four good ones.", "looking": "Clouds. Or nothing's plugged in.",
               "off": "GPS is off."}[self.gps.state()]
        if y1 - y > 56:
            panel(img, d, (tx, max(y + 6, y1 - 78), x1, y1), "nell", [say])

    @staticmethod
    def _accuracy(f):
        return f"about {max(3, round((f.hdop or 2) * 4))} m"

    def _list(self, d, box, rows, empty):
        x0, y0, x1, y1 = box
        self._list_y = y0
        if not rows:
            for i, t in enumerate(gfx.wrap(empty, x1 - x0)):
                d.text((x0, y0 + i * 13), t, font=F12, fill=B)
            return
        n = max(1, (y1 - y0) // 14)
        self.sel = min(self.sel, len(rows) - 1)
        self._top = max(0, min(self.sel - n + 1, len(rows) - n))
        y = y0
        for i, (a, b, mark) in enumerate(rows[self._top:self._top + n], self._top):
            on = i == self.sel
            if on:
                d.rectangle([x0, y, x1, y + 13], fill=B)
            ink = Wt if on else B
            if mark:
                d.polygon([(x0 + 7, y + 2), (x0 + 12, y + 7), (x0 + 7, y + 12), (x0 + 2, y + 7)], fill=ink)
            room = (x1 - x0 - 20) // 6 - len(b)
            d.text((x0 + 17, y + 1), a[:room], font=F12B if on or mark else F12, fill=ink)
            d.text((x1 - 4, y + 1), b, font=F12, fill=ink, anchor="ra")
            y += 14

    def _places(self, img, d, box, small):
        x0, y0, x1, y1 = box
        here = self.here()
        if not small:
            y0 = panel(img, d, box, "nell", [f"Headed for {self.target['name']}. s on the map stops."
                                             if self.target else "Where to? Diamonds are yours."]) + 4
        rows = [(n, (f"{dist(m)} {G.point(G.bearing(here, (la, lo)))}" if m is not None else k), mk)
                for m, n, k, la, lo, mk in self.spots()]
        self._list(d, (x0, y0, x1, y1), rows, "Nothing yet. Press m to mark where you are, or get a map.")

    def _maps(self, img, d, box, small):
        x0, y0, x1, y1 = box
        if not small:
            y0 = panel(img, d, box, "nell", [self.busy or self.note or
                                             "Get one while there's Wi-Fi. After that it needs nothing."]) + 4
        self._list(d, (x0, y0, x1, y1 - (0 if small else 14)),
                   [(a, b, do[0] == "map") for a, b, do in self.map_rows()],
                   "I need to know roughly where. Get a GPS fix, or set your town in Tides & weather.")
        if not small:
            d.text((x0, y1 - 12), mapdata.CREDIT + ", openstreetmap.org/copyright", font=F12, fill=B)

    def _plug(self, img, d, box, small):
        x0, y0, x1, y1 = box
        f = self.gps.fix
        state = self.gps.state()
        say = {"fix": f"Got you. {f.used} satellites, by {self.gps.using}.",
               "talking": f"It's talking ({self.gps.using}), no position yet. {len(f.sats)} satellites in view.",
               "off": "GPS is off.", "looking": "Listening..."}[state]
        if state == "looking":
            say = self.gps.error or ("GT-U7: its TX to pin 10, or its USB. Starlight Navigator: plug it in by USB and "
                                     "pick it here.")
        if not small:
            y0 = panel(img, d, box, "nell", [say]) + 4
        self._list(d, (x0, y0, x1, y1), [(a, b, k == self.gps.want) for k, a, b in self._src()], "")


# ============================================================================================================
def label(d, x, y, text):
    w = int(d.textlength(text, font=F12))
    d.rectangle([x - w // 2 - 2, y, x + w // 2 + 2, y + 12], fill=Wt)
    d.text((x, y), text, font=F12, fill=B, anchor="ma")


def dashed(d, a, b, on=6, off=5):
    n = math.hypot(b[0] - a[0], b[1] - a[1])
    if n < 1:
        return
    ux, uy = (b[0] - a[0]) / n, (b[1] - a[1]) / n
    s = 14.0
    while s < min(n, 1500):
        e = min(n, s + on)
        d.line([a[0] + ux * s, a[1] + uy * s, a[0] + ux * e, a[1] + uy * e], fill=B, width=2)
        s = e + off


def paint(img, d, m, xy, scale):
    """The map itself: water first, then streets from the smallest up, then names."""
    W, H = img.size
    drawn = []
    for kind, name, pts in m["lines"]:
        p = [xy(la, lo) for la, lo in pts]
        xs, ys = [q[0] for q in p], [q[1] for q in p]
        if max(xs) < -20 or min(xs) > W + 20 or max(ys) < -20 or min(ys) > H + 20:
            continue
        drawn.append((kind, name, p))
    px = img.load()
    for kind, _, p in drawn:
        if kind == "lake" and len(p) > 2:
            from PIL import Image, ImageDraw
            mask = Image.new("1", (W, H), 0)
            ImageDraw.Draw(mask).polygon(p, fill=1)
            mp = mask.load()
            a, b = max(0, int(min(q[1] for q in p))), min(H, int(max(q[1] for q in p)) + 1)
            c, e = max(0, int(min(q[0] for q in p))), min(W, int(max(q[0] for q in p)) + 1)
            for y in range(a, b):
                for x in range(c, e):
                    if mp[x, y] and y % 4 == 0 and (x + y) % 6 < 4:
                        px[x, y] = B
            d.line(p, fill=B)
    for kind, _, p in drawn:                                # the sea is on the right of a coastline
        if kind != "coast":
            continue
        d.line(p, fill=B, width=2)
        for gap, period in ((5, 3), (10, 5), (16, 8)):
            i = 0
            for (ax, ay), (bx, by) in zip(p, p[1:]):
                n = math.hypot(bx - ax, by - ay)
                if n < 0.5 or n > 4000:
                    continue
                nx, ny = -(by - ay) / n, (bx - ax) / n
                for s in range(int(n)):
                    i += 1
                    if i % period < (period + 1) // 2:
                        x, y = round(ax + (bx - ax) * s / n + nx * gap), round(ay + (by - ay) * s / n + ny * gap)
                        if 0 <= x < W and 0 <= y < H:
                            px[x, y] = B
    for kind, _, p in drawn:
        if kind in ("river", "stream"):
            d.line(p, fill=B, width=2 if kind == "river" else 1)
        elif kind == "path" and scale <= 5:
            s = 0.0
            for (ax, ay), (bx, by) in zip(p, p[1:]):
                n = math.hypot(bx - ax, by - ay)
                while s < n:
                    x, y = ax + (bx - ax) * s / n, ay + (by - ay) * s / n
                    d.point([(x, y), (x + 1, y)], fill=B)
                    s += 4
                s -= n
        elif kind == "rail":
            d.line(p, fill=B)
            s = 0.0
            for (ax, ay), (bx, by) in zip(p, p[1:]):
                n = math.hypot(bx - ax, by - ay)
                while s < n and n:
                    x, y = ax + (bx - ax) * s / n, ay + (by - ay) * s / n
                    nx, ny = -(by - ay) / n * 3, (bx - ax) / n * 3
                    d.line([x - nx, y - ny, x + nx, y + ny], fill=B)
                    s += 9
                s -= n
    near = scale <= 2.5
    width = {"small": 3 if near else 1, "mid": 5 if near else 3, "big": 7 if near else 5}
    core = {"small": 1 if near else 0, "mid": 3 if near else 1, "big": 1 if near else 1}
    order = ("small", "mid", "big") if scale <= 20 else ("mid", "big")
    for pass_ in (0, 1):                                    # all the edges, then all the middles
        for want in order:
            for kind, _, p in drawn:
                if kind == want:
                    w = width[kind] if pass_ == 0 else core[kind]
                    if w:
                        d.line(p, fill=B if pass_ == 0 else Wt, width=w, joint="curve")
    taken = []

    def free(x, y, w):
        b = (x - w / 2 - 2, y, x + w / 2 + 2, y + 12)
        if b[0] < 1 or b[2] > W - 30 or b[1] < 1 or b[3] > H - 16:
            return False
        if any(b[0] < t[2] and b[2] > t[0] and b[1] < t[3] and b[3] > t[1] for t in taken):
            return False
        taken.append(b)
        return True
    if scale <= 10:
        for kind, name, la, lo in m["places"]:
            x, y = xy(la, lo)
            if not (4 < x < W - 4 and 8 < y < H - 18):
                continue
            icon(d, kind, x, y)
            taken.append((x - 7, y - 7, x + 7, y + 7))
        for kind, name, la, lo in m["places"]:
            x, y = xy(la, lo)
            if not (4 < x < W - 4 and 8 < y < H - 18):
                continue
            if name and (kind in ("light", "star", "view", "peak", "camp") or near) and free(x, y + 7, len(name) * 6):
                label(d, x, y + 7, name)
    named = set()
    for want in ("big", "mid", "small") if near else ("big", "mid"):
        for kind, name, p in drawn:
            if kind != want or not name or name in named:
                continue
            best = max(zip(p, p[1:]), key=lambda s: math.hypot(s[1][0] - s[0][0], s[1][1] - s[0][1]))
            x, y = (best[0][0] + best[1][0]) / 2, (best[0][1] + best[1][1]) / 2
            if math.hypot(best[1][0] - best[0][0], best[1][1] - best[0][1]) > 40 and free(x, y - 6, len(name) * 6):
                named.add(name)
                label(d, x, y - 6, name)


def icon(d, kind, x, y):
    d.ellipse([x - 7, y - 7, x + 7, y + 7], fill=B, outline=Wt)
    if kind == "light":
        d.polygon([(x - 2, y + 4), (x + 2, y + 4), (x + 1, y - 2), (x - 1, y - 2)], fill=Wt)
        d.line([x - 5, y - 4, x + 5, y - 4], fill=Wt)
    elif kind == "star":
        d.line([x - 4, y, x + 4, y], fill=Wt)
        d.line([x, y - 4, x, y + 4], fill=Wt)
        d.point([(x - 1, y - 1), (x + 1, y - 1), (x - 1, y + 1), (x + 1, y + 1)], fill=Wt)
    elif kind in ("peak", "camp"):
        d.polygon([(x - 4, y + 3), (x, y - 4), (x + 4, y + 3)], fill=Wt)
    elif kind == "view":
        d.ellipse([x - 4, y - 2, x + 4, y + 3], outline=Wt)
        d.point((x, y), fill=Wt)
    elif kind == "book":
        d.rectangle([x - 4, y - 3, x - 1, y + 3], fill=Wt)
        d.rectangle([x + 1, y - 3, x + 4, y + 3], fill=Wt)
    else:
        d.text((x, y - 6), {"cafe": "c", "water": "w", "wc": "t", "park": "P", "fuel": "f", "info": "i"}.get(kind, "."),
               font=F12B, fill=Wt, anchor="ma")
