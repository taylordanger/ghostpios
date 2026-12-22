"""The sensor room: the air, the level and the seismograph. Dev keeps the instruments.

  Air      humidity and temperature now, and the last day or week
  Level    a bubble level; lay the panel on anything
  Seismo   a drum of every knock and wobble
  Wiring   which pins are free on your Pi, and where each sensor goes

Keys: Tab or 1-4 views, w day / week, t C / F, c calibrate the level, r look
again for sensors, p pretend (made-up readings, to see how it all looks).
"""

import math
import time

from . import deck, gfx
from .appbase import App
from .gfx import B, F12, F12B, Wt
from .operators import TabbedApp, panel

# Header pins in order, 1-40: what's printed on the diagram
HEADER = ["3V3", "5V", 2, "5V", 3, "GND", 4, 14, "GND", 15, 17, 18, 27, "GND", 22, 23, "3V3", 24, 10, "GND", 9, 25, 11,
          8, "GND", 7, 0, 1, 5, "GND", 6, 12, 13, "GND", 19, 16, 26, 20, "GND", 21]


def comfort(t, h, dew):
    """What the air means, in a sentence."""
    if h >= 80:
        return "Wet enough to curl a page. Paper, camera bags and speaker cones won't like it."
    if h >= 65:
        return "Damp. Salt and electronics are a bad pair at this. Crack a window or run a fan."
    if h < 25:
        return "Bone dry. Touch something grounded before you touch a bare board."
    if h < 35:
        return "Dry air. Static weather, so ground yourself first."
    if dew > 16:
        return "Fine on paper, sticky on skin: there's a lot of water in that warm air."
    return "Good air. Paper lies flat, filament stays dry enough, nobody complains."


class SensorsApp(TabbedApp, App):
    title = "sensors"
    kind = "sensors"
    TABS = ("Air", "Level", "Seismo", "Wiring")
    dark = True

    def __init__(self, shell):
        super().__init__(shell)
        self.senses = shell.senses
        self.week = False
        self.fahrenheit = False
        self.teach = None                    # None, or ("flat", None) / ("stand", flat reading)
        self.note = ""
        self.last = None
        self.drawn = 0.0
        if not self.senses.air.fresh and not self.senses.motion_label:
            self.tab = 3
        elif not self.senses.air.fresh:
            self.tab = 1

    @property
    def esc_closes(self):
        return self.teach is None

    @property
    def keeps_awake(self):
        return self.tab == 2 and bool(self.senses.motion_label)

    def hint(self):
        if self.teach:
            return "enter: that's it  esc: never mind"
        return {0: "w: day/week  t: C/F", 1: "c: teach it which way is up", 2: "z: zero the peak",
                3: "r: look again  p: pretend"}[self.tab]

    def key(self, ev):
        m = self.senses.motion
        if self.teach:
            if ev.name == "esc":
                self.teach = None
            elif ev.name == "enter" and m.g is not None:
                if self.teach[0] == "flat":
                    self.teach = ("stand", m.g)
                else:
                    from ..senses.motion import Frame
                    try:
                        m.frame = Frame.taught(self.teach[1], m.g)
                        m.frame.save()
                        self.note = "Got it. I know which way is up."
                    except ValueError:
                        self.note = "Those two poses felt the same. Try again: flat first, then stood up."
                    except OSError:
                        self.note = "Learned, but I couldn't save it."
                    self.teach = None
            return True
        if self.tab_key(ev):
            self.note = ""
            return True
        if ev.char == "w":
            self.week = not self.week
        elif ev.char == "t":
            self.fahrenheit = not self.fahrenheit
        elif ev.char == "c" and self.senses.motion_label:
            self.tab, self.teach, self.note = 1, ("flat", None), ""
        elif ev.char == "z":
            m.peak = 0.0
        elif ev.char == "p":
            self.senses.pretend(not self.senses.demo)
            self.note = "Pretending. Press p again to stop." if self.senses.demo else "Back to the real thing."
        elif ev.char == "r":
            self.senses.rescan()
            self.note = "Looking along the bus again..."
        else:
            return False
        return True

    def mouse(self, kind, x, y, button=""):
        return kind == "down" and self.tab_click(x, y)

    def motion(self, name):
        return self.tab in (1, 2) and name != "facedown"        # they're readings here, not commands

    def tick(self, now):
        s = self.senses
        if self.tab == 1:
            a = s.motion.level()
            state = tuple(round(v * 2) for v in a[:2])
            every = 0.6
        elif self.tab == 2:
            state, every = round(now), 1.0
        else:
            state, every = (s.air.at, tuple(s.found().values())), 1.0
        if state != self.last and now - self.drawn >= every:
            self.last, self.drawn = state, now
            return True
        return False

    def _temp(self, c, digits=1):
        return f"{c * 9 / 5 + 32:.0f}F" if self.fahrenheit else f"{c:.{digits}f}C"

    # -- drawing ---------------------------------------------------------------------------------------------------
    def draw(self, img, d, box, focused):
        x0, y0, x1, y1 = box
        small = y1 - y0 < 150
        if small:
            self._ox, self._oy, self.tab_boxes, y = x0, y0, [], y0
        else:
            y = self.draw_tabs(d, box, focused)
        (self._air, self._level, self._seismo, self._wiring)[self.tab](img, d, (x0, y, x1, y1), small)

    def _none(self, img, d, box, what):
        panel(img, d, box, "dev", [f"No {what} yet. The Wiring tab shows where one goes. Press p to pretend you "
                                   "have one, and see how it looks."])

    def _air(self, img, d, box, small):
        x0, y0, x1, y1 = box
        a = self.senses.air
        if not a.fresh:
            return self._none(img, d, box, "humidity sensor")
        if small:
            d.text((x0, y0), f"{a.h:.0f}% humidity  {self._temp(a.t)}", font=F12B, fill=B)
            d.text((x0, y0 + 13), comfort(a.t, a.h, a.dew)[: (x1 - x0) // 6], font=F12, fill=B)
            return
        # a jar, as full as the air is
        jx, jw, jh = x0 + 4, 46, 62
        d.rounded_rectangle([jx, y0 + 6, jx + jw, y0 + 6 + jh], 7, fill=Wt, outline=B, width=2)
        d.rectangle([jx + 8, y0, jx + jw - 8, y0 + 7], fill=B)
        level = y0 + 4 + jh - round((jh - 8) * a.h / 100)
        for yy in range(level, y0 + 3 + jh):
            for xx in range(jx + 3, jx + jw - 2):
                wave = level + round(1.5 * math.sin(xx / 4))
                if yy >= wave and (yy < wave + 2 or (xx + yy) % 2 == 0):
                    d.point((xx, yy), fill=B)
        tx = jx + jw + 12
        w, _ = gfx.big_text(img, (tx, y0 - 2), f"{a.h:.0f}%", scale=3, anchor="la")
        d.text((tx, y0 + 47), "humidity", font=F12B, fill=B)
        trend = a.trend()
        if trend is not None and abs(trend) >= 2:
            d.text((tx + 54, y0 + 47), f"{'up' if trend > 0 else 'down'} {abs(trend):.0f} in 3 h", font=F12, fill=B)
        rx = max(tx + w + 14, x0 + (x1 - x0) * 52 // 100)
        for i, (k, v) in enumerate((("air", self._temp(a.t)), ("dew point", self._temp(a.dew)),
                                    ("sensor", a.label))):
            d.text((rx, y0 + 2 + i * 15), k, font=F12, fill=B)
            d.text((rx + 62, y0 + 2 + i * 15), v[: max(4, (x1 - rx - 62) // 6)], font=F12B, fill=B)
        bottom = y1 - 56
        self._graph(img, d, (x0, y0 + 74, x1, bottom), a)
        panel(img, d, (x0, y1 - 51, x1, y1), "dev", [comfort(a.t, a.h, a.dew)])

    def _graph(self, img, d, box, a):
        x0, y0, x1, y1 = box
        if y1 - y0 < 24:
            return
        span = 7 * 86400 if self.week else 86400
        now = a.at
        pts = [p for p in a.points if now - p[0] <= span]
        d.rectangle([x0, y0, x1, y1], outline=B)
        d.rectangle([x0, y0, x0 + 70, y0 + 11], fill=B)
        d.text((x0 + 3, y0 - 1), "LAST WEEK" if self.week else "LAST DAY", font=F12, fill=Wt)
        lo, hi = 20, 90
        for v in (40, 60, 80):
            y = y1 - 2 - (v - lo) * (y1 - y0 - 4) // (hi - lo)
            for x in range(x0 + 2, x1 - 20, 4):
                d.point((x, y), fill=B)
            d.text((x1 - 3, y - 6), str(v), font=F12, fill=B, anchor="ra")
        if len(pts) < 2:
            d.text(((x0 + x1) // 2, (y0 + y1) // 2 - 6), "The line starts in ten minutes.", font=F12, fill=B,
                   anchor="ma")
            return
        line = []
        for t, _, h in pts:
            x = x1 - 22 - (now - t) / span * (x1 - x0 - 26)
            line.append((round(x), round(y1 - 2 - (max(lo, min(hi, h)) - lo) * (y1 - y0 - 4) / (hi - lo))))
        px = img.load()
        for (xa, ya), (xb, yb) in zip(line, line[1:]):
            for x in range(xa, xb + 1):
                y = ya + (yb - ya) * (x - xa) // max(1, xb - xa)
                for yy in range(y + 3, y1 - 1):
                    if (x * 2 + yy * 3) % 7 == 0:
                        px[x, yy] = B
        d.line(line, fill=B, width=2)

    def _level(self, img, d, box, small):
        x0, y0, x1, y1 = box
        m = self.senses.motion
        if not self.senses.motion_label:
            return self._none(img, d, box, "accelerometer")
        lr, fb, stood = m.level()
        off = math.hypot(lr, fb) if stood < 60 else abs(lr)
        ok = off < 1.0
        if small:
            d.text((x0, y0), f"{abs(lr):.1f} {'right' if lr < 0 else 'left'}, {abs(fb):.1f} {'back' if fb < 0 else 'front'}"
                   " side low", font=F12B, fill=B)
            d.text((x0, y0 + 13), "Level." if ok else "Not level.", font=F12, fill=B)
            return
        r = min((y1 - y0) // 2 - 4, 84)
        cx, cy = x0 + r + 6, y0 + (y1 - y0) // 2
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=B)
        deck.keep((cx - r, cy - r, cx + r, cy + r), round=True)
        for k in (1, 2, 3):
            rr = r * k // 3 - 2
            d.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], outline=Wt)
        d.line([cx - r + 4, cy, cx + r - 4, cy], fill=Wt)
        d.line([cx, cy - r + 4, cx, cy + r - 4], fill=Wt)
        scale = r / 15                                      # the rim is 15 degrees
        bx, by = lr * scale, -(fb if stood < 60 else 0) * scale        # a bubble floats to the high side
        far = math.hypot(bx, by)
        if far > r - 12:
            bx, by = bx * (r - 12) / far, by * (r - 12) / far
        bx, by = cx + bx, cy + by
        d.ellipse([bx - 11, by - 11, bx + 11, by + 11], fill=Wt, outline=B, width=2)
        d.arc([bx - 7, by - 7, bx + 7, by + 7], 190, 260, fill=B, width=2)
        tx = x0 + 2 * r + 24
        gfx.big_text(img, (tx, y0), "LEVEL" if ok else f"{off:.1f}°", scale=2, anchor="la")
        d.text((tx, y0 + 36), f"{abs(lr):4.1f}° {'right' if lr < 0 else 'left'} side low", font=F12, fill=B)
        if stood < 60:
            d.text((tx, y0 + 50), f"{abs(fb):4.1f}° {'top' if fb < 0 else 'bottom'} edge low", font=F12, fill=B)
        if self.teach:
            say = ["1 of 2: lay it flat, screen to the ceiling. Then Enter." if self.teach[0] == "flat"
                   else "2 of 2: stand it up the way you read it. Then Enter."]
        else:
            say = [self.note or ("Flat as a pond." if ok else "Shim the low side.") if self.note or
                   self._taught() else "Press c first, so I know which way the sensor's glued on."]
        panel(img, d, (tx, y0 + 74, x1, y1), "dev", say)

    def _taught(self):
        from ..senses.motion import Frame
        return Frame.exists() or self.senses.demo

    def _seismo(self, img, d, box, small):
        x0, y0, x1, y1 = box
        m = self.senses.motion
        if not self.senses.motion_label:
            return self._none(img, d, box, "accelerometer")
        trace = list(m.trace)
        if small:
            d.text((x0, y0), f"Now {m.jolt:.2f} g", font=F12B, fill=B)
            d.text((x0, y0 + 13), f"Biggest {m.peak:.2f} g", font=F12, fill=B)
            return
        bottom = y1 - 58
        d.rectangle([x0, y0, x1, bottom], fill=B)
        deck.keep((x0, y0, x1, bottom))
        mid = (y0 + bottom) // 2
        for x in range(x0 + 4, x1 - 3, 8):
            d.point([(x, y0 + 6), (x, bottom - 6)], fill=Wt)
        now = time.monotonic()
        half = (bottom - y0) // 2 - 10
        last = None
        n = 0
        for t, j in trace:
            x = x1 - 6 - (now - t) / 30 * (x1 - x0 - 12)
            if x < x0 + 6:
                continue
            n += 1
            h = min(1.0, math.sqrt(j / 1.5)) * half if j > 0.012 else 0
            p = (round(x), round(mid + (h if n % 2 else -h)))
            if last:
                d.line([last, p], fill=Wt)
            last = p
        d.text((x0 + 6, bottom - 18), "30 s ago", font=F12, fill=Wt)
        d.text((x1 - 6, bottom - 18), "now", font=F12, fill=Wt, anchor="ra")
        size = ("Nothing. Not even footsteps." if m.peak < 0.03 else "Footsteps, or a door." if m.peak < 0.12
                else "Somebody bumped the table." if m.peak < 0.5 else "That was a real thump.")
        panel(img, d, (x0, bottom + 7, x1, y1), "dev", [f"Biggest: {m.peak:.2f} g. {size}",
                                                        "It hears the table, not the tectonics."])

    # -- wiring ------------------------------------------------------------------------------------------------------
    def taken(self):
        """{GPIO: who has it}"""
        cfg = self.shell.cfg
        pins = {p: "panel" for p in self.shell._panel_pins(cfg) if p not in (2, 3)}
        from .pocket import parse_buttons
        try:
            for _, pin, _ in parse_buttons(str(getattr(cfg, "buttons", "") or "")):
                pins[pin] = "button"
        except (ValueError, TypeError):
            pass
        return pins

    def _wiring(self, img, d, box, small):
        x0, y0, x1, y1 = box
        found = self.senses.found()
        if small:
            d.text((x0, y0), "I2C: SDA 3, SCL 5, 3V3 1, GND 9", font=F12B, fill=B)
            d.text((x0, y0 + 13), "GPS TX: pin 10, 5V 4, GND 6", font=F12B, fill=B)
            return
        taken = self.taken()
        dht = int(getattr(self.shell.cfg, "dht_pin", -1))
        dht = dht if dht >= 0 else 4
        want = {2: "SDA", 3: "SCL", 15: "GPS", dht: "DHT"}
        pitch = min(9, (y1 - y0 - 14) // 20)
        hx, hy = x0 + 40, y0 + 13
        d.text((hx + 11, y0 - 1), "Pi header", font=F12, fill=B, anchor="ma")
        d.rectangle([hx - 3, hy - 2, hx + 25, hy + 20 * pitch + 1], fill=B)
        for i, what in enumerate(HEADER):
            row, col = divmod(i, 2)
            x, y = hx + 2 + col * 12, hy + row * pitch + 1
            use = taken.get(what) if isinstance(what, int) else None
            d.rectangle([x, y, x + 6, y + 6], fill=B if use else Wt, outline=Wt)
            if use:
                d.line([x + 2, y + 2, x + 4, y + 4], fill=Wt)
                d.line([x + 4, y + 2, x + 2, y + 4], fill=Wt)
            tagtext = want.get(what) or {1: "3V3", 4: "5V", 6: "GND", 9: "GND"}.get(i + 1)
            if tagtext and not use:
                d.rectangle([x + 2, y + 2, x + 4, y + 4], fill=B)
                if col:
                    d.text((hx + 29, y - 4), tagtext, font=F12B, fill=B)
                else:
                    d.text((hx - 6, y - 4), tagtext, font=F12B, fill=B, anchor="ra")
        d.text((x0, hy + 12 * pitch), "x is", font=F12, fill=B)
        d.text((x0, hy + 12 * pitch + 12), "taken", font=F12, fill=B)
        tx = hx + 66
        y = y0
        rows = [("Accelerometer + humidity (I2C)", found["motion"] or found["air"],
                 "SDA pin 3, SCL pin 5, 3V3 pin 1, GND pin 9. They share the wires."),
                ("GPS, like the GT-U7", found["gps"],
                 "Its TX to pin 10, VCC to 5V pin 4, GND to pin 6. Or just use its USB."),
                ("DHT11 or DHT22", self.senses.air.label == "DHT" and "DHT",
                 f"Data to pin {HEADER.index(dht) + 1}, 3V3, GND. Then dht_pin = {dht} in ghostink.txt.")]
        for name, have, how in rows:
            d.rectangle([tx, y + 3, tx + 6, y + 9], fill=B if have else Wt, outline=B)
            d.text((tx + 11, y), name[: (x1 - tx - 11) // 6], font=F12B, fill=B)
            y += 13
            for t in gfx.wrap(f"Found: {have}." if have else how, x1 - tx - 11):
                d.text((tx + 11, y), t, font=F12, fill=B)
                y += 12
            y += 4
        if y1 - y > 50:
            panel(img, d, (tx, y1 - 51, x1, y1), "dev", [self.note or "Power off before you touch the pins. "
                                                                      "I find I2C parts on my own."])
        elif self.note:
            d.text((tx, y1 - 12), self.note, font=F12B, fill=B)
