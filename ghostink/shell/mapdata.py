"""Offline maps: an area of OpenStreetMap, fetched once and kept on the card.

A map is a small JSON file: lines (coast, water, rivers, roads by size, paths,
rails) and places (lighthouses, viewpoints, cafes...), thinned to what a 1-bit
panel can show. Map data (c) OpenStreetMap contributors, ODbL.
"""

import gzip
import json
import math
import os
import re
import time
import urllib.parse
import urllib.request

from ..senses.gps import DEMO_AT, DEMO_WALK, metres, offset
from .widgets import UA

SERVERS = ["https://overpass-api.de/api/interpreter", "https://overpass.private.coffee/api/interpreter"]
CREDIT = "Map (c) OpenStreetMap contributors"
SIZES = [(1500, "A neighbourhood, 1.5 km around"), (4000, "A town, 4 km around"), (10000, "The country, 10 km around")]

ROADS = {"motorway": "big", "trunk": "big", "primary": "big", "secondary": "mid", "tertiary": "mid",
         "motorway_link": "mid", "trunk_link": "mid", "primary_link": "mid", "secondary_link": "small",
         "tertiary_link": "small", "unclassified": "small", "residential": "small", "living_street": "small",
         "service": "small", "pedestrian": "path", "footway": "path", "path": "path", "track": "path",
         "cycleway": "path", "steps": "path", "bridleway": "path"}
PLACES = {"lighthouse": "light", "viewpoint": "view", "cafe": "cafe", "library": "book", "drinking_water": "water",
          "toilets": "wc", "parking": "park", "fuel": "fuel", "museum": "star", "attraction": "star",
          "information": "info", "peak": "peak", "camp_site": "camp"}


def folder():
    return os.path.expanduser("~/.local/share/ghostink/maps")


def query(lat, lon, r):
    """Smaller areas get the footpaths and cafes; bigger ones keep to roads and water."""
    dy = r / 111320
    dx = dy / max(0.05, math.cos(math.radians(lat)))
    box = f"{lat - dy:.5f},{lon - dx:.5f},{lat + dy:.5f},{lon + dx:.5f}"
    roads = [k for k, v in ROADS.items() if (r <= 1600 or k != "service") and (r <= 4500 or v not in ("path",))]
    if r > 4500:
        roads = [k for k in roads if k != "residential"]
    parts = [f'way["highway"~"^({"|".join(roads)})$"]({box});', f'way["natural"="coastline"]({box});',
             f'way["natural"="water"]({box});', f'way["waterway"~"^(river|stream|canal)$"]({box});',
             f'way["railway"="rail"]({box});', f'nwr["man_made"="lighthouse"]({box});',
             f'node["tourism"~"^(viewpoint|museum|attraction|camp_site)$"]({box});', f'node["natural"="peak"]({box});']
    if r <= 4500:
        parts.append(f'node["amenity"~"^(cafe|library|drinking_water|toilets|fuel)$"]({box});')
    return f"[out:json][timeout:60];({''.join(parts)});out geom;"


def simplify(pts, tol):
    """Douglas-Peucker, in metres on a flat patch."""
    if len(pts) < 3:
        return pts
    k = math.cos(math.radians(pts[0][0]))
    xy = [(p[1] * 111320 * k, p[0] * 111320) for p in pts]
    keep = {0, len(pts) - 1}
    stack = [(0, len(pts) - 1)]
    while stack:
        a, b = stack.pop()
        (ax, ay), (bx, by) = xy[a], xy[b]
        dx, dy = bx - ax, by - ay
        n = math.hypot(dx, dy)
        worst, at = tol, None
        for i in range(a + 1, b):
            px, py = xy[i][0] - ax, xy[i][1] - ay
            far = abs(px * dy - py * dx) / n if n else math.hypot(px, py)
            if far > worst:
                worst, at = far, i
        if at is not None:
            keep.add(at)
            stack += [(a, at), (at, b)]
    return [pts[i] for i in sorted(keep)]


def convert(data, name, lat, lon, r):
    """An Overpass answer -> our map."""
    lines, places = [], []
    tol = 2 if r <= 1600 else 5 if r <= 4500 else 12
    for el in data.get("elements", []):
        t = el.get("tags") or {}
        kind = None
        if "highway" in t:
            kind = ROADS.get(t["highway"])
        elif t.get("natural") == "coastline":
            kind = "coast"
        elif t.get("natural") == "water":
            kind = "lake"
        elif "waterway" in t:
            kind = "river" if t["waterway"] != "stream" else "stream"
        elif t.get("railway") == "rail":
            kind = "rail"
        if el.get("type") == "way" and kind and el.get("geometry"):
            pts = [(g["lat"], g["lon"]) for g in el["geometry"] if g]
            if len(pts) > 1:
                lines.append([kind, t.get("name", ""),
                              [[round(a, 5), round(b, 5)] for a, b in simplify(pts, tol)]])
            continue
        what = t.get("man_made") or t.get("tourism") or t.get("amenity") or t.get("natural")
        if what in PLACES:
            at = el if "lat" in el else el.get("center") or (el.get("bounds") and {
                "lat": (el["bounds"]["minlat"] + el["bounds"]["maxlat"]) / 2,
                "lon": (el["bounds"]["minlon"] + el["bounds"]["maxlon"]) / 2})
            if at:
                places.append([PLACES[what], t.get("name", ""), round(at["lat"], 5), round(at["lon"], 5)])
    return {"v": 1, "name": name, "lat": lat, "lon": lon, "r": r, "at": int(time.time()), "lines": lines,
            "places": places, "credit": CREDIT}


def download(name, lat, lon, r):
    """Fetch an area and keep it. Returns the map."""
    body = urllib.parse.urlencode({"data": query(lat, lon, r)}).encode()
    trouble = None
    for url in SERVERS:
        try:
            req = urllib.request.Request(url, data=body, headers={"User-Agent": UA, "Accept-Encoding": "gzip"})
            with urllib.request.urlopen(req, timeout=90) as resp:
                raw = resp.read(80_000_000)
                if resp.headers.get("Content-Encoding") == "gzip":
                    raw = gzip.decompress(raw)
            m = convert(json.loads(raw.decode("utf-8")), name, lat, lon, r)
            if not m["lines"]:
                raise RuntimeError("nothing mapped around there")
            save(m)
            return m
        except Exception as exc:  # noqa: BLE001  busy server, bad answer: try the next one
            trouble = exc
    raise RuntimeError(f"no map: {trouble}")


def _slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "map"


def save(m):
    os.makedirs(folder(), exist_ok=True)
    path = os.path.join(folder(), f"{_slug(m['name'])}-{m['r'] // 100}.json")
    with open(path + ".tmp", "w", encoding="utf-8") as fh:
        json.dump(m, fh, separators=(",", ":"))
    os.replace(path + ".tmp", path)
    m["path"] = path
    return path


def saved():
    """Every kept map, newest first (whole: they're small)."""
    out = []
    try:
        names = os.listdir(folder())
    except OSError:
        return out
    for n in names:
        if n.endswith(".json"):
            try:
                with open(os.path.join(folder(), n), encoding="utf-8") as fh:
                    m = json.load(fh)
                m["path"] = os.path.join(folder(), n)
                if m.get("v") == 1 and m["lines"] is not None:
                    out.append(m)
            except (OSError, ValueError, KeyError):
                continue
    return sorted(out, key=lambda m: -m.get("at", 0))


def best_for(maps, at):
    """The most detailed map that covers this spot."""
    fits = [m for m in maps if metres((m["lat"], m["lon"]), at) < m["r"] * 1.3]
    return min(fits, key=lambda m: m["r"]) if fits else None


def port_signal():
    """The demo map: a town that isn't there, for trying things out."""
    def ll(*pts):
        return [[round(v, 6) for v in offset(e, n)] for e, n in pts]
    coast = [(-420, -420), (-330, -300), (-360, -180), (-250, -90), (-120, -60), (-60, -20), (60, -30), (170, -90),
             (300, -70), (380, -10), (520, 10), (590, 110), (560, 230), (640, 350), (610, 500), (680, 640), (640, 820)]
    walk = [("big", "Harbor Road", [(-420, 60), (-200, 90), (0, 180), (160, 220), (330, 210), (470, 170)]),
            ("mid", "Lantern Row", [(330, 210), (430, 330), (380, 520), (420, 720)]),
            ("mid", "Pier Street", [(0, 0), (0, 180), (0, 330), (60, 470), (40, 640), (-60, 800)]),
            ("small", "Splice Lane", [(200, 560), (380, 520)]), ("small", "Bilge Alley", [(60, 470), (200, 560)]),
            ("small", "Usher Way", [(160, 220), (150, 400), (200, 560)]),
            ("small", "Toll Street", [(0, 330), (150, 400), (300, 380), (430, 330)]),
            ("small", "Salt Terrace", [(-200, 90), (-220, 260), (-170, 420), (0, 330)]),
            ("small", "Crow Hill", [(-170, 420), (-140, 600), (40, 640)]),
            ("path", "Bluff path", [(470, 170), (540, 180), (520, 330), (560, 470), (420, 720)]),
            ("path", "Wire Ladder", [(-140, 600), (-260, 700), (-380, 690)]),
            ("rail", "", [(-420, 330), (-220, 300), (-60, 250), (150, 300), (300, 460), (300, 820)]),
            ("stream", "Cold Drain", [(-90, 820), (-120, 660), (-300, 500), (-420, 480)])]
    lines = [["coast", "", ll(*coast)], ["lake", "Unblinking Pool",
                                         ll((-330, 180), (-280, 210), (-260, 170), (-300, 130), (-350, 145), (-330, 180))]]
    lines += [[k, n, ll(*p)] for k, n, p in walk]
    spots = [("light", "The Sixth Light", 575, 175), ("star", "The arcade", 160, 235), ("cafe", "Net cafe", 20, 200),
             ("book", "Library", -210, 180), ("view", "Aerial Crown", -375, 690), ("camp", "Lunch Tin Camp", 120, -45)]
    places = [[k, n, *[round(v, 6) for v in offset(e, y)]] for k, n, e, y in spots]
    return {"v": 1, "name": "Port Signal", "lat": DEMO_AT[0], "lon": DEMO_AT[1], "r": 900, "at": 0, "lines": lines,
            "places": places, "credit": "Port Signal isn't on any map", "demo": True, "walk": DEMO_WALK}


# ============================================================================================================
def gpx(name, trail, marks):
    """A trail and its waypoints as GPX, which every map program reads."""
    from xml.sax.saxutils import escape
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<gpx version="1.1" creator="GhostPiOS Navigator" xmlns="http://www.topografix.com/GPX/1/1">']
    for m in marks:
        out.append(f'<wpt lat="{m["lat"]:.6f}" lon="{m["lon"]:.6f}"><name>{escape(m["name"])}</name></wpt>')
    out.append(f"<trk><name>{escape(name)}</name><trkseg>")
    for p in trail:
        t = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(p[2]))
        ele = f"<ele>{p[3]:.1f}</ele>" if p[3] is not None else ""
        out.append(f'<trkpt lat="{p[0]:.6f}" lon="{p[1]:.6f}">{ele}<time>{t}</time></trkpt>')
    out.append("</trkseg></trk></gpx>")
    return "\n".join(out) + "\n"
