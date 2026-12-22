"""The Sixth Light's two maps, and nothing else to learn.

  the island   seen from above. Every place is a building with its name under
               it, a lamp for each person left to beat, and a NEXT flag on the
               one the story wants.
  a room       also from above, and you walk around in it. Everybody stands
               where they stand; go up to somebody and they talk in the box
               along the bottom. Whoever's next has a ! over them. The boss is
               through the door at the top, and a lamp over it lights for each
               of the others you beat. Walk off the mat at the bottom to leave.

The black sign under it all always says what to do next, in words. Tab walks
you straight to whoever that is. Small panels, and big ones with only GPIO
buttons, step from person to person instead.
"""

import math
import random

from ..club import sixth_light as SL
from . import gfx
from .deadair import Screen, card_art
from .gfx import B, CELL_W, F12, F12B, Wt, bold_text
from .sixth_light import (EventScreen, CampScreen, MenuScreen, arrive, camp_of, event_face, opening, story_art)
from .chibi import FRIEND_HAIR, draw_creature, draw_kid
from .town import b_navigator, beam, wall

ENTRY = {"camp": ("camp", "fire"), "inner": ("inner", "iris")}
SPOTS = {"bluff": (0.18, 0.30), "row": (0.47, 0.24), "hall": (0.80, 0.33), "flats": (0.15, 0.80), "camp": (0.50, 0.76),
         "bench": (0.82, 0.83)}                       # (across, down) to the foot of each building
DREAM_SPOTS = {"vigil": (0.17, 0.30), "shelter": (0.5, 0.27), "imitation": (0.83, 0.32), "grief": (0.17, 0.82),
               "inner": (0.5, 0.78), "release": (0.83, 0.83)}


def entry(mid):
    return ENTRY.get(mid, (mid, "entry"))


# ============================================================================================================
# The places, drawn white on black like the town at home
def p_flats(img, d, cx, y, c):
    """The ferry that never unloads."""
    d.polygon([(cx - 27, y - 12), (cx + 27, y - 12), (cx + 21, y), (cx - 21, y)], fill=Wt)
    wall(d, cx - 19, y - 24, cx + 17, y - 13)
    wall(d, cx - 8, y - 33, cx + 8, y - 25)
    for k in range(5):
        d.rectangle([cx - 16 + k * 7, y - 21, cx - 13 + k * 7, y - 17], fill=B)
    d.rectangle([cx - 5, y - 31, cx + 5, y - 28], fill=B)
    wall(d, cx + 10, y - 38, cx + 14, y - 25)
    d.line([cx - 24, y - 8, cx + 23, y - 8], fill=B)
    d.ellipse([cx + 14, y - 44, cx + 19, y - 39], outline=Wt)
    d.ellipse([cx + 19, y - 49, cx + 26, y - 43], outline=Wt)


def p_row(img, d, cx, y, c):
    """The cinema."""
    wall(d, cx - 22, y - 26, cx + 22, y)
    d.polygon([(cx - 14, y - 26), (cx - 14, y - 38), (cx, y - 46), (cx + 14, y - 38), (cx + 14, y - 26)], fill=Wt)
    d.rectangle([cx - 25, y - 27, cx + 25, y - 19], fill=Wt, outline=B)
    for k in range(12):
        d.point((cx - 22 + k * 4, y - 23), fill=B)
    d.ellipse([cx - 6, y - 41, cx + 6, y - 29], fill=B)
    d.polygon([(cx - 2, y - 38), (cx + 4, y - 35), (cx - 2, y - 32)], fill=Wt)
    for x in (cx - 17, cx - 4, cx + 9):
        d.rectangle([x, y - 13, x + 8, y], fill=B)


def p_bluff(img, d, cx, y, c):
    """The mast over the bluff."""
    top = y - 42
    d.polygon([(cx - 26, y), (cx - 14, y - 9), (cx + 16, y - 9), (cx + 26, y)], fill=Wt)
    d.line([cx - 9, y - 9, cx - 1, top], fill=Wt)
    d.line([cx + 9, y - 9, cx + 1, top], fill=Wt)
    for k in range(4):
        w = 8 - k * 2
        d.line([cx - w, y - 12 - k * 8, cx + w - 1, y - 19 - k * 8], fill=Wt)
        d.line([cx + w, y - 12 - k * 8, cx - w + 1, y - 19 - k * 8], fill=Wt)
    d.ellipse([cx - 2, top - 4, cx + 2, top], fill=Wt)
    for x in (-24, 24):
        d.line([cx, top + 4, cx + x, y - 8], fill=Wt)
    if not c.cleared("bluff_boss"):
        d.arc([cx - 11, top - 13, cx + 11, top + 9], 200, 250, fill=Wt)
        d.arc([cx - 11, top - 13, cx + 11, top + 9], 290, 340, fill=Wt)


def p_hall(img, d, cx, y, c):
    """The whale hall: ribs for a roof."""
    for k in range(6):
        x = cx - 22 + k * 8
        h = 40 - abs(k - 2) * 5
        d.arc([x - 9, y - h, x + 9, y + h - 12], 180, 290, fill=Wt, width=2)
    d.line([cx - 26, y - 18, cx + 24, y - 34], fill=Wt, width=2)
    d.polygon([(cx - 27, y - 6), (cx - 31, y - 18), (cx - 20, y - 26), (cx - 11, y - 16), (cx - 14, y - 4)], fill=Wt)
    d.ellipse([cx - 25, y - 18, cx - 20, y - 13], fill=B)
    d.line([cx - 27, y - 7, cx - 15, y - 9], fill=B)
    wall(d, cx - 6, y - 15, cx + 26, y)
    d.rectangle([cx + 6, y - 11, cx + 14, y], fill=B)


def p_bench(img, d, cx, y, c):
    """The courthouse, with its scales."""
    wall(d, cx - 23, y - 22, cx + 23, y)
    d.pieslice([cx - 11, y - 37, cx + 11, y - 13], 180, 360, fill=Wt)
    d.line([cx, y - 46, cx, y - 36], fill=Wt)
    d.line([cx - 10, y - 45, cx + 10, y - 42], fill=Wt)
    for x, yy in ((cx - 10, y - 45), (cx + 10, y - 42)):
        d.pieslice([x - 4, yy + 1, x + 4, yy + 9], 0, 180, fill=Wt)
    d.line([cx - 23, y - 22, cx + 23, y - 22], fill=B)
    for k in range(6):
        d.rectangle([cx - 20 + k * 7, y - 18, cx - 18 + k * 7, y - 4], fill=B)
    d.line([cx - 23, y - 3, cx + 23, y - 3], fill=B)


def p_camp(img, d, cx, y, c):
    """The tent, the fire, and the lighthouse nobody's lit yet."""
    b_navigator(img, d, cx + 24, y, {"fix": c.beam()})
    d.polygon([(cx - 32, y), (cx - 15, y - 25), (cx + 2, y)], fill=Wt)
    d.polygon([(cx - 21, y), (cx - 15, y - 19), (cx - 9, y)], fill=B)
    d.polygon([(cx + 5, y), (cx + 8, y - 9), (cx + 11, y)], fill=Wt)


def p_vigil(img, d, cx, y, c):
    m = y - 20
    d.polygon([(cx - 27, m), (cx - 12, m - 13), (cx + 12, m - 13), (cx + 27, m), (cx + 12, m + 13), (cx - 12, m + 13)],
              fill=Wt)
    d.ellipse([cx - 11, m - 11, cx + 11, m + 11], fill=B)
    d.ellipse([cx - 5, m - 7, cx + 1, m - 1], fill=Wt)
    for k in range(-2, 3):
        d.line([cx + k * 9, m - 16, cx + k * 12, m - 23], fill=Wt)


def p_shelter(img, d, cx, y, c):
    d.ellipse([cx - 10, y - 30, cx + 10, y - 10], fill=Wt)
    for k in range(4):
        r = 13 + k * 4
        d.arc([cx - r, y - 24 - r, cx + r, y - 16 + r - 4], 110 + k * 5, 250 - k * 5, fill=Wt, width=2)
        d.arc([cx - r, y - 24 - r, cx + r, y - 16 + r - 4], 290 + k * 5, 70 - k * 5, fill=Wt, width=2)


def p_imitation(img, d, cx, y, c):
    for x, up in ((cx - 13, 0), (cx + 13, 6)):
        t = y - 34 - up
        d.polygon([(x - 12, t), (x + 12, t), (x + 10, t + 20), (x, t + 31), (x - 10, t + 20)], fill=Wt, outline=B)
        d.ellipse([x - 8, t + 7, x - 3, t + 12], fill=B)
        d.ellipse([x + 3, t + 7, x + 8, t + 12], fill=B)
        d.arc([x - 6, t + 13, x + 6, t + 24], 0 if up else 200, 180 if up else 340, fill=B, width=2)


def p_grief(img, d, cx, y, c):
    d.ellipse([cx - 5, y - 46, cx + 5, y - 36], outline=Wt, width=2)
    d.rectangle([cx - 2, y - 36, cx + 2, y - 4], fill=Wt)
    d.rectangle([cx - 12, y - 31, cx + 12, y - 28], fill=Wt)
    d.arc([cx - 20, y - 34, cx + 20, y], 15, 165, fill=Wt, width=4)
    d.polygon([(cx - 23, y - 18), (cx - 13, y - 14), (cx - 21, y - 8)], fill=Wt)
    d.polygon([(cx + 23, y - 18), (cx + 13, y - 14), (cx + 21, y - 8)], fill=Wt)


def p_release(img, d, cx, y, c):
    d.polygon([(cx - 26, y - 18), (cx - 14, y - 31), (cx + 6, y - 31), (cx + 18, y - 18), (cx + 8, y - 8),
               (cx - 16, y - 8)], fill=Wt)
    d.polygon([(cx + 16, y - 19), (cx + 27, y - 34), (cx + 26, y - 21), (cx + 31, y - 12)], fill=Wt)
    d.ellipse([cx - 18, y - 24, cx - 14, y - 20], fill=B)
    d.line([cx - 24, y - 14, cx - 8, y - 14], fill=B)
    for x, yy in ((cx - 6, y - 26), (cx, y - 18), (cx + 8, y - 22), (cx + 2, y - 27)):
        d.point([(x, yy), (x + 1, yy), (x, yy + 1)], fill=B)
    for x, yy in ((cx - 22, y - 42), (cx + 2, y - 46), (cx + 16, y - 40)):
        d.line([x - 2, yy, x + 2, yy], fill=Wt)
        d.line([x, yy - 2, x, yy + 2], fill=Wt)


def p_inner(img, d, cx, y, c):
    """The Beam Cradle."""
    d.arc([cx - 22, y - 34, cx + 22, y], 0, 180, fill=Wt, width=3)
    d.polygon([(cx - 6, y - 20), (cx, y - 32), (cx + 6, y - 20), (cx, y - 8)], fill=Wt)
    for a in range(200, 341, 28):
        r = math.radians(a)
        d.line([cx + 16 * math.cos(r), y - 24 + 16 * math.sin(r), cx + 24 * math.cos(r), y - 24 + 24 * math.sin(r)],
               fill=Wt)
    d.line([cx, y - 1, cx, y], fill=Wt, width=5)


PLACE = {"flats": p_flats, "row": p_row, "bluff": p_bluff, "hall": p_hall, "bench": p_bench, "camp": p_camp,
         "vigil": p_vigil, "shelter": p_shelter, "imitation": p_imitation, "grief": p_grief, "release": p_release,
         "inner": p_inner}


def sticker(img, mid, cx, base, c):
    """A building cut out with a black edge, to stand on pale ground."""
    from PIL import Image, ImageDraw, ImageFilter
    w, h = 84, 66
    pic = Image.new("1", (w, h), B)
    PLACE[mid](pic, ImageDraw.Draw(pic), w // 2, h - 4, c)
    fat = pic.convert("L").filter(ImageFilter.MaxFilter(3))
    ImageDraw.floodfill(fat, (0, 0), 128)
    img.paste(pic, (cx - w // 2, base - h + 4), fat.point(lambda v: 0 if v == 128 else 255).convert("1"))


def tree(d, x, y, pine=False):
    """A small tree from above and to the south, with its shadow."""
    if pine:
        d.polygon([(x - 4, y), (x, y - 11), (x + 4, y)], fill=B)
        d.line([x, y + 1, x, y + 2], fill=B)
        d.point((x - 1, y - 6), fill=Wt)
        return
    d.ellipse([x - 4, y - 9, x + 4, y - 1], fill=B)
    d.point([(x - 2, y - 6), (x - 1, y - 7), (x - 2, y - 5)], fill=Wt)
    d.line([x - 1, y, x + 1, y], fill=B)
    d.line([x, y, x, y + 2], fill=B)


def stars(d, x, y, n, fill=Wt):
    """n little stars from x."""
    for k in range(n):
        cx = x + 3 + k * 9
        d.polygon([(cx, y), (cx + 1, y + 2), (cx + 4, y + 3), (cx + 1, y + 4), (cx, y + 7), (cx - 1, y + 4), (cx - 4, y + 3),
                   (cx - 1, y + 2)], fill=fill)


def lamps(d, x, y, lit, n, ink=Wt, off=B, step=8):
    for k in range(n):
        d.ellipse([x + k * step, y, x + 5 + k * step, y + 5], fill=ink if k < lit else off, outline=ink)
    return n * step


def goal_sign(d, box, c):
    """NEXT, in words. Always there."""
    x0, _, x1, y1 = box
    y = y1 - 14
    d.rectangle([x0, y, x1, y1], fill=B)
    d.rectangle([x0 + 2, y + 2, x0 + 31, y1 - 2], fill=Wt)
    d.text((x0 + 5, y + 1), "NEXT", font=F12B, fill=B)
    d.text((x0 + 38, y + 1), c.next_goal()[2][: (x1 - x0 - 42) // CELL_W], font=F12B, fill=Wt)
    return y


# ============================================================================================================
class IslandScreen(Screen):
    """Where to go: six places, and the way through the eyelid once it's open."""

    kind = "sl-island"

    def __init__(self, app, realm=None):
        super().__init__(app)
        c = camp_of(app)
        self.realm = realm or c.story.realm(c.map)
        self.sel = self._first()

    @property
    def title(self):
        return "The dream" if self.realm == "dream" else "The island"

    def spots(self):
        return DREAM_SPOTS if self.realm == "dream" else SPOTS

    def _first(self):
        c = camp_of(self.app)
        goal = c.next_goal()[0]
        opts = self.options()
        for i, o in enumerate(opts):
            if o == ("go", goal):
                return i
        if c.beam() and c.story.realm(goal) != self.realm:
            return opts.index(("cross",))
        return 0

    def options(self):
        order = ("flats", "row", "bluff", "hall", "bench", "camp") if self.realm != "dream" else SL.STATES + ("inner",)
        return [("go", m) for m in order] + ([("cross",)] if camp_of(self.app).beam() else []) + [("menu",)]

    def open(self, mid):
        c = camp_of(self.app)
        return c.map == mid or c.story.path(c.loc, entry(mid), c.flags) is not None

    def progress(self, mid):
        """(lit, total, words) for the row under a place's name."""
        c = camp_of(self.app)
        if mid in ("camp", "inner"):
            return 0, 0, "home" if mid == "camp" else ("done" if c.done else "")
        if c.cleared(mid + "_boss"):
            v = mid + "_vault"
            if v in c.story.events and not c.cleared(v) and "chart" in c.flags:
                return 0, 0, "glass here"
            f = c.friend_of(mid + "_boss")
            return 0, 0, (SL.FRIEND_NAME[f] + "'s out") if mid in SL.DISTRICTS else "settled"
        n, of = c.beaten(mid)
        return n, of, ""

    def describe(self, opt):
        c = camp_of(self.app)
        if opt[0] == "cross":
            return ("Through the eyelid", "Into Sounder's dream." if self.realm != "dream" else "Back to the island.")
        if opt[0] == "menu":
            return "Notebook", "The class photo, your deck, the lens, saving."
        mid = opt[1]
        m = c.story.maps[mid]
        if not self.open(mid):
            missing = [s for s in SL.STATES[:4] if "lesson_" + s not in c.flags] if mid == "release" else []
            return m["title"], ("Settle " + ", ".join(s.title() for s in missing) + " first.") if missing else \
                "No way there yet."
        if mid == "camp":
            return "Lunch Tin Camp", "The fire, your friends, the photo and the tower."
        if mid == "inner":
            return "Beam Cradle", ("Send both signals from here." if len(c.lessons()) == 5 else
                                   f"Quiet, until all five states are settled: {len(c.lessons())} so far.")
        boss = c.story.events[mid + "_boss"]["name"]
        if c.cleared(mid + "_boss"):
            v = c.story.events.get(mid + "_vault")
            if v and not c.cleared(mid + "_vault") and "chart" in c.flags:
                return m["title"], f"{v['name']} has a piece of the lens in here."
            return m["title"], f"{boss} is beaten. Rematches pay a card."
        n, of = c.beaten(mid)
        who = SL.FRIEND_NAME[c.friend_of(mid + "_boss")]
        inside = f"{who}'s inside. " if mid in SL.DISTRICTS else ""
        return m["title"], inside + (f"{n} of {of} beaten, then {boss}." if n < of else f"Only {boss} left.")

    def select(self, opt):
        a = self.app
        c = camp_of(a)
        if opt[0] == "menu":
            return a.push(MenuScreen(a))
        if opt[0] == "cross":
            self.realm = "island" if self.realm == "dream" else "dream"
            self.sel = self._first()
            return
        mid = opt[1]
        if not self.open(mid):
            a.shell.say(gfx.wrap(self.describe(opt)[1], 190)[:3], 6)
            return
        a.pop()
        if c.map != mid:
            c.travel(entry(mid))
        room = a.top
        if isinstance(room, RoomScreen):
            room.focus_goal()
        arrive(a)

    def back(self):
        self.app.pop()
        return True

    def hint(self):
        return "enter: go there  esc: back"

    def draw(self, img, d, box, focused, wide):
        a = self.app
        c = camp_of(a)
        x0, y0, x1, y1 = box
        w = x1 - x0
        opts = self.options()
        sel = min(self.sel, len(opts) - 1)
        sign = goal_sign(d, box, c)
        foot = sign - 31
        dream = self.realm == "dream"
        self._ground(img, d, (x0, y0, x1, foot - 3), dream)
        goal = c.next_goal()[0]
        spots = self.spots()
        ink = Wt if dream else B

        def at(mid):
            fx, fy = spots[mid]
            return x0 + round(w * fx), y0 + 14 + round((foot - y0 - 30) * fy)
        hub = at("inner" if dream else "camp")
        if c.beam() and not dream:
            beam(img, hub[0] + 24, hub[1])
        for mid in spots:                                    # trails from camp to everywhere
            px, py = at(mid)
            n = max(1, int(math.hypot(px - hub[0], py - hub[1]) // 7))
            for k in range(2, n - 1):
                t = k / n
                bend = 9 * math.sin(t * math.pi) * (1 if px > hub[0] else -1)
                xx, yy = hub[0] + (px - hub[0]) * t, hub[1] - 4 + (py - hub[1]) * t + bend
                if not dream:
                    d.ellipse([xx - 2, yy - 2, xx + 3, yy + 3], fill=Wt)
                d.rectangle([xx, yy, xx + 1, yy + 1], fill=ink)
        for i, o in enumerate(opts):
            if o[0] != "go":
                continue
            mid = o[1]
            cx, base = at(mid)
            on = i == sel
            title = "Camp" if mid == "camp" else "Beam Cradle" if mid == "inner" else c.story.maps[mid]["title"]
            is_open = self.open(mid)
            if dream:
                d.rectangle([cx - 30, base - 44, cx + 30, base], fill=B)
                PLACE[mid](img, d, cx, base, c)
            else:
                sticker(img, mid, cx, base, c)
            if not is_open:
                gfx.checker(img, (cx - 34, base - 50, cx + 35, base + 1))
            tw = int(d.textlength(title, font=F12B if on else F12))
            tx = max(x0 + tw // 2 + 3, min(x1 - tw // 2 - 4, cx))
            paper = B if dream else Wt
            d.rectangle([tx - tw // 2 - 3, base + 2, tx + tw // 2 + 3, base + 14], fill=ink if on else paper)
            d.text((tx, base + 2), title, font=F12B if on else F12, fill=paper if on else ink, anchor="ma")
            lit, total, words = self.progress(mid)
            if total:
                d.rectangle([cx - total * 4 - 2, base + 15, cx + total * 4 + 1, base + 23], fill=paper)
                lamps(d, cx - total * 4 + 1, base + 16, lit, total, ink=ink, off=paper)
            elif words:
                pw = len(words) * 6
                d.rectangle([cx - pw // 2 - 2, base + 14, cx + pw // 2 + 2, base + 25], fill=paper)
                d.text((cx, base + 14), words, font=F12, fill=ink, anchor="ma")
            a.hit((cx - 34, base - 46, cx + 34, base + 26), i)
        for mid in spots:                                    # on top of everything: you, and the flag
            cx, base = at(mid)
            paper = B if dream else Wt
            if mid == goal and not c.done:                      # the flag nobody can miss
                fx, fy = cx + 22, max(y0 + 2, base - 54)
                d.rectangle([fx, fy, fx + 30, fy + 12], fill=paper, outline=ink)
                d.polygon([(fx + 4, fy + 12), (fx + 12, fy + 12), (fx + 2, fy + 19)], fill=ink)
                d.rectangle([fx + 2, fy + 2, fx + 28, fy + 10], fill=ink)
                d.text((fx + 4, fy), "NEXT", font=F12B, fill=paper)
            if mid == c.map:
                draw_kid(img, cx - 36 if cx - 50 > x0 else cx + 38, base + 2,
                         "long" if c.data["player"].get("lead") == "girl" else "short", "down", False, 2)
        name, line = self.describe(opts[sel])
        bold_text(d, (x0, foot), name)
        d.text((x0, foot + 14), line[: w // CELL_W], font=F12, fill=B)
        bx = x1
        for i in range(len(opts) - 1, -1, -1):
            if opts[i][0] == "go":
                break
            t = "Notebook" if opts[i][0] == "menu" else ("The island" if dream else "The dream")
            bw = int(d.textlength(t, font=F12B)) + 12
            a.button(d, (bx - bw, foot - 1, bx, foot + 13), t, i == sel, focused, i)
            bx -= bw + 5

    def _ground(self, img, d, box, dream):
        """An island in a night sea, from above: or the dark behind an eyelid."""
        x0, y0, x1, y1 = box
        rnd = random.Random(9 if dream else 3)
        d.rectangle(box, fill=B)
        if dream:
            for _ in range((x1 - x0) * (y1 - y0) // 260):
                d.point((rnd.randrange(x0, x1), rnd.randrange(y0, y1)), fill=Wt)
            return
        for _ in range((x1 - x0) * (y1 - y0) // 330):         # wavelets
            x, y = rnd.randrange(x0, x1 - 5), rnd.randrange(y0 + 1, y1 - 2)
            d.line([(x, y + 1), (x + 1, y), (x + 3, y), (x + 4, y + 1)], fill=Wt)
        w, h = x1 - x0, y1 - y0
        coast = [(.03, .10), (.12, .03), (.27, .05), (.36, .01), (.55, .02), (.66, .08), (.80, .03), (.95, .08),
                 (.99, .24), (.96, .42), (.985, .56), (.97, .74), (.99, .90), (.90, .985), (.72, .96), (.64, .90),
                 (.56, .985), (.42, .975), (.36, .90), (.27, .975), (.10, .985), (.015, .92), (.03, .72), (.012, .55),
                 (.05, .40), (.02, .25)]
        pts = []
        for k in range(len(coast)):                             # rounded off, then roughened a little
            p0, p1, p2, p3 = (coast[(k + i) % len(coast)] for i in (-1, 0, 1, 2))
            for q in range(6):
                t = q / 6
                pts.append(tuple(0.5 * ((2 * p1[i]) + (p2[i] - p0[i]) * t + (2 * p0[i] - 5 * p1[i] + 4 * p2[i] - p3[i])
                                        * t * t + (3 * p1[i] - p0[i] - 3 * p2[i] + p3[i]) * t ** 3) for i in (0, 1)))
        land = [(x0 + px * w + rnd.uniform(-1, 1), y0 + py * (h - 5) + rnd.uniform(-1, 1)) for px, py in pts]
        d.polygon([(x, y + 5) for x, y in land], fill=Wt, outline=B)     # the cliff, seen from the south
        cliff = [(x, y + 5) for x, y in land]
        for (xa, ya), (xb, yb) in zip(cliff, cliff[1:] + cliff[:1]):
            for x in range(int(min(xa, xb)), int(max(xa, xb)) + 1, 3):
                y = ya + (yb - ya) * (x - xa) / ((xb - xa) or 1)
                d.line([x, y - 5, x, y], fill=B)
        d.polygon(land, fill=Wt, outline=B)
        d.line(land + land[:1], fill=B, width=2)
        taken = [(x0 + fx * w, y0 + 14 + (h - 27) * fy - 14) for fx, fy in SPOTS.values()]

        def clear(x, y, rx=46, ry=40):
            return all(abs(x - tx) > rx or abs(y - ty) > ry for tx, ty in taken)
        for _ in range(170):                                       # grass
            x, y = rnd.randrange(x0 + 14, x1 - 14), rnd.randrange(y0 + 8, y1 - 14)
            d.point([(x, y), (x + 2, y), (x + 1, y + 1)], fill=B)
        stood = []
        most = w * h // 1900
        for _ in range(most * 7):
            x, y = rnd.randrange(x0 + 18, x1 - 18), rnd.randrange(y0 + 18, y1 - 14)
            if len(stood) < most and clear(x, y) and all(abs(x - tx) > 9 or abs(y - ty) > 7 for tx, ty in stood):
                stood.append((x, y))
        for k, (x, y) in enumerate(sorted(stood, key=lambda t: t[1])):       # back to front
            tree(d, x, y, k % 4 == 0)

    def compact(self):
        c = camp_of(self.app)
        opts = self.options()
        o = opts[min(self.sel, len(opts) - 1)]
        name, line = self.describe(o)
        here = " (NEXT)" if o == ("go", c.next_goal()[0]) else ""
        return None, [f"< {name} >{here} {self.sel + 1}/{len(opts)}", line, "Next: " + c.next_goal()[2]]


# ============================================================================================================
# Rooms: 15 by 5 tiles of floor under a wall, with the door in the middle of it
COLS, ROWS = 15, 5
MAT, DOOR = (7, 4), (7, -1)
TABLES = ((3, 1), (10, 1))                       # each one fills two tiles by two
DIRS = {"left": (-1, 0), "right": (1, 0), "up": (0, -1), "down": (0, 1)}
PLACES = {"c1": (2, 1), "c2": (5, 3), "c3": (9, 3), "a": (12, 2), "b": (7, 1), "vault": (13, 0)}
CAMP = {"fire": (7, 1), "beach": (13, 3), "chart": (2, 3), "pier": (1, 0), "well": (13, 0), "tower": DOOR}
SEATS = {"nell": (5, 1), "milo": (9, 1), "inez": (4, 3), "dev": (10, 3), "luz": (11, 1)}


class RoomScreen(Screen):
    """A place you can walk around in, and everybody who's there."""

    kind = "sl-room"

    def __init__(self, app):
        self.app = app
        self._sel = 0
        self.pos, self.face = MAT, "up"
        self.stepped = False
        self.where = None
        self.focus_goal()

    @property
    def camp(self):
        return camp_of(self.app)

    @property
    def title(self):
        c = self.camp
        if c.map == "camp":
            return "Lunch Tin Camp" if "radio" in c.flags else "Wake Beach"
        return "Beam Cradle" if c.map == "inner" else c.story.maps[c.map]["title"]

    # -- who's here, and where they stand -----------------------------------------------------------------------
    def people(self):
        """The events worth showing now: nothing you couldn't make sense of yet."""
        c = self.camp
        out = []
        for e in c.story.room(c.map):
            needs = c.story.events[e]["requires"]
            if c.state(e) == "locked" and ("chart" in needs or e.endswith("_keepsake")):
                continue
            if e == "assemble_chart" and "radio" not in c.flags:
                continue
            out.append(e)
        return out

    def options(self):
        c = self.camp
        opts = [("event", e) for e in self.people()]
        if c.map == "camp" and "radio" in c.flags:
            opts += [("friends",)] + [("friend", f) for f in c.friends()]
        if "radio" in c.flags:
            opts.append(("island",))
        return opts + [("menu",)]

    def spot(self, opt):
        """The tile somebody's on, or None for the ways out."""
        c = self.camp
        if opt[0] == "friends":
            return CAMP["fire"]
        if opt[0] == "friend":
            return SEATS[opt[1]]
        if opt[0] != "event":
            return None
        eid = opt[1]
        node = c.story.at[eid][1]
        if c.map == "camp":
            return (7, 1) if node == "beach" and "radio" not in c.flags else CAMP[node]
        if c.map == "inner":
            return 7, 1
        if node == "boss":
            return DOOR if c.state(eid) == "locked" else (7, 0)      # open: they've stepped through it
        if node == "b" and c.cleared(eid):
            return 9, 0                                     # beaten: they step away from the door
        if eid.endswith("_keepsake"):
            return 13, 3
        return PLACES[node]

    def solid(self):
        """{tile: who or what is on it}"""
        c = self.camp
        out = {self.spot(o): o for o in self.options() if self.spot(o)}
        if c.map in SL.DISTRICTS + SL.STATES:
            for tx, ty in TABLES:
                for k in range(4):
                    out[(tx + k % 2, ty + k // 2)] = None
        return out

    def facing(self):
        """Who you're standing in front of, looking at, or None."""
        dx, dy = DIRS[self.face]
        return self.solid().get((self.pos[0] + dx, self.pos[1] + dy))

    # -- walking ---------------------------------------------------------------------------------------------------
    @property
    def walking(self):
        """On foot, or stepping from name to name (small panels; or no keyboard, just buttons)?"""
        sh = self.app.shell
        w, h = sh.content_size()
        buttons_only = bool(getattr(sh.cfg, "buttons", "")) and not any("keyboard" in v for v in sh.inputs.values())
        return w >= 300 and h >= 180 and not buttons_only

    def step(self, way):
        """One arrow: turn to face it, and go there if there's floor. True if you left by the mat."""
        self.face = way
        dx, dy = DIRS[way]
        to = self.pos[0] + dx, self.pos[1] + dy
        if self.pos == MAT and way == "down" and ("island",) in self.options():
            return True
        if 0 <= to[0] < COLS and 0 <= to[1] < ROWS and to not in self.solid():
            self.pos = to
            self.stepped = not self.stepped
        return False

    def route(self, opt):
        """The arrows that take you to somebody and turn you to face them; None if they can't be reached."""
        goal = self.spot(opt)
        solid = self.solid()
        seen, todo = {self.pos: []}, [self.pos]
        while todo:
            at = todo.pop(0)
            for way, (dx, dy) in DIRS.items():
                to = at[0] + dx, at[1] + dy
                if to == goal:
                    return seen[at] + [way]
                if 0 <= to[0] < COLS and 0 <= to[1] < ROWS and to not in solid and to not in seen:
                    seen[to] = seen[at] + [way]
                    todo.append(to)
        return None

    def walk_to(self, opt):
        for way in self.route(opt) or []:
            self.step(way)

    @property
    def sel(self):
        if self._sel is not None:
            return self._sel
        who = self.facing()
        opts = self.options()
        return opts.index(who) if who in opts else -1

    @sel.setter
    def sel(self, i):
        """Picking somebody (a click, or a GPIO button) walks you over to them."""
        opts = self.options()
        i = max(0, min(i, len(opts) - 1))
        self._sel = i
        if self.spot(opts[i]):
            self.walk_to(opts[i])
            if self.facing() == opts[i] and self.walking:
                self._sel = None

    def goal(self):
        """The option that's NEXT: somebody here, or the way out."""
        c = self.camp
        mid, eid, _ = c.next_goal()
        opts = self.options()
        if mid == c.map and ("event", eid) in opts:
            return ("event", eid)
        return ("island",) if mid != c.map and ("island",) in opts else None

    def focus_goal(self):
        """Arriving somewhere new puts you on the mat; otherwise you're still where you were."""
        c = self.camp
        if self.where != (c.map, "radio" in c.flags):
            self.where = (c.map, "radio" in c.flags)
            self.pos, self.face = MAT, "up"
        if self.pos in self.solid():
            self.pos = MAT
        self._sel = None
        if not self.walking:
            g = self.goal()
            self.sel = self.options().index(g) if g else 0

    def key(self, ev):
        if not self.walking:
            return False
        if ev.name in DIRS:
            self._sel = None
            if self.step(ev.name):
                self.select(("island",))
            return True
        if ev.name == "tab":
            g = self.goal()
            if g and self.spot(g):
                self._sel = None
                self.walk_to(g)
            elif g:
                self.select(g)
            return True
        if ev.name in ("enter", "space"):
            opts = self.options()
            who = opts[self._sel] if self._sel is not None else self.facing()
            if who:
                self.select(who)
            return True
        if ev.char == "n":
            self.select(("menu",))
            return True
        return False

    def hint(self):
        if self.walking:
            return "arrows: walk  enter: talk  tab: go to !"
        return "enter: go up  esc: island"

    # -- words --------------------------------------------------------------------------------------------------------
    def label(self, opt):
        c = self.camp
        return {"event": lambda: c.story.events[opt[1]]["name"], "friends": lambda: "The fire",
                "friend": lambda: SL.FRIEND_NAME[opt[1]],
                "island": lambda: "Dream map" if c.story.realm(c.map) == "dream" else "Island map",
                "menu": lambda: "Notebook"}[opt[0]]()

    FRIEND_SAYS = {"nell": "I know the way to anywhere that's still got somebody in it. Want to go?",
                   "milo": "I got all of it on film. Want to see a bit again?",
                   "inez": "I can hear who's still out there, and what they'll play.",
                   "dev": "Seven pieces of glass. I've drawn where I think each one is.",
                   "luz": "Lay your deck out. Let's see what you've got to swap."}

    def describe(self, opt):
        """What they say, or what you notice."""
        c = self.camp
        if opt[0] == "friends":
            got = c.friends()
            return "Warm. " + (f"{len(got)} of you around it now." if got else
                               "Nobody round it but you. Friends you bring back sit here.")
        if opt[0] == "friend":
            return self.FRIEND_SAYS[opt[1]]
        if opt[0] == "island":
            return "Step outside and pick where to go."
        if opt[0] == "menu":
            return "The class photo, your deck, the lens, saving."
        eid = opt[1]
        ev, st = c.story.events[eid], c.state(eid)
        if st == "locked":
            if eid.endswith("_boss"):
                n, of = c.beaten(c.map)
                return f"Locked. A lamp lights over it for everyone you beat in here: {of - n} to go."
            if eid == "assemble_chart":
                return f"The class photo, face down. It needs all five friends: {len(c.friends())} back so far."
            return "Not yet: " + ", ".join(c.story.flag_name(f) for f in c.missing(eid)) + "."
        if "deck" not in ev:
            return {"assemble_chart": "The class photo. All five notes are in: turn it over.",
                    "ignite": "Seven seats of glass, all full. Light it.",
                    "ending": "One signal for the teacher, one for the pod."}.get(eid, "Something left here for you.") \
                if st == "open" else "Done. Look again if you like."
        if st == "cleared":
            return "(Beaten.) Again? A rematch pays you one of my cards." if c.rank(eid) < 4 else \
                "(Beaten.) A rematch pays one of their cards."
        said = opening(c, eid)
        return said or {3: "It holds something bright behind its back, and shuffles.",
                        4: "It doesn't talk. It waits for you to deal."}.get(c.rank(eid), "It deals.")

    def rank_line(self, eid):
        c = self.camp
        ev = c.story.events[eid]
        if "deck" not in ev or c.state(eid) != "open":
            return ""
        heat = c.heat(eid)
        kind = {1: "small fry", 2: "lieutenant", 3: "lens keeper", 4: "boss"}[c.rank(eid)]
        return f"{kind}, {len(ev['deck'])} cards" + (f", +{heat} HP" if heat else "")

    def select(self, opt):
        a = self.app
        c = self.camp
        if opt[0] == "friends":
            a.push(CampScreen(a))
        elif opt[0] == "friend":
            a.push(service(a, opt[1]))
        elif opt[0] == "island":
            self._sel = None
            a.push(IslandScreen(a))
        elif opt[0] == "menu":
            self._sel = None
            a.push(MenuScreen(a))
        else:
            eid = opt[1]
            if c.state(eid) == "locked":
                return a.shell.say(gfx.wrap(self.describe(opt), 190)[:3], 6)
            at = c.story.at[eid]
            if c.loc != at and c.story.path(c.loc, at, c.flags) is not None:
                c.travel(at)
            a.push(EventScreen(a, eid))

    def back(self):
        c = self.camp
        self.app.push(IslandScreen(self.app) if "radio" in c.flags else MenuScreen(self.app))
        return True

    # -- drawing ---------------------------------------------------------------------------------------------------
    def draw(self, img, d, box, focused, wide):
        a = self.app
        c = self.camp
        x0, y0, x1, y1 = box
        sign = goal_sign(d, box, c)
        talk = sign - 49
        T = min((x1 - x0) // COLS, (talk - 3 - y0) * 100 // (ROWS * 100 + 108))
        wall_h = T + 3
        ox = x0 + (x1 - x0 + 1 - T * COLS) // 2
        oy = y0 + wall_h
        dark = c.story.realm(c.map) == "dream"
        self._T, self._o = T, (ox, oy)
        size = round(T * 1.6)
        scale = max(2, round(T / 12.5))
        d.rectangle([x0, y0, x1, talk - 3], fill=B)
        self._floor(img, d, ox, oy, T, c.map, dark)
        self._wall(img, d, (ox, y0, ox + T * COLS - 1, oy - 1), c.map)

        def mid(tile):
            return ox + tile[0] * T + T // 2, oy + (tile[1] + 1) * T - 2
        # the mat, and the tables
        if ("island",) in self.options():
            mx, my = ox + MAT[0] * T, oy + MAT[1] * T
            d.rectangle([mx + 1, my + T - 9, mx + T - 2, my + T - 1], fill=B if not dark else Wt)
            for k in range(3):
                d.line([mx + 4 + k, my + T - 6 + k, mx + T - 5 - k, my + T - 6 + k], fill=Wt if not dark else B)
        if c.map in SL.DISTRICTS + SL.STATES:
            for tx, ty in TABLES:
                duel_table(d, ox + tx * T + 2, oy + ty * T, 2 * T - 5, 2 * T - 4)
        goal = self.goal()
        opts = self.options()
        cast = [(self.spot(o)[1], o) for o in opts if self.spot(o)] + [(self.pos[1], "you")]
        marks = []
        for _, o in sorted(cast, key=lambda t: (t[0], t[1] == "you")):       # nearer the front covers what's behind
            if o == "you":
                cx, foot = mid(self.pos)
                draw_kid(img, cx, foot, "long" if c.data["player"].get("lead") == "girl" else "short", self.face,
                         self.stepped, scale)
                continue
            tile = self.spot(o)
            cx, foot = mid(tile)
            top = foot - size
            if o[0] == "event" and (tile == DOOR or o[1].endswith("_boss")):
                top = self._door(img, d, cx, y0, oy, T, o[1])
            elif o[0] == "friend":
                top = draw_kid(img, cx, foot, FRIEND_HAIR[o[1]], "down", False, scale)[1]
            elif o[0] == "friends":
                top = campfire(d, cx, foot, T)
            else:
                face = event_face(c, o[1])
                if face and face[0] == "cards":
                    top = draw_creature(img, cx, foot, face[1], size, faded=c.cleared(o[1]))[1]
                    a.drawn.append(face)
                else:
                    top = thing(img, d, cx, foot, T, o[1])
                if c.cleared(o[1]):
                    d.ellipse([cx + 6, foot - 13, cx + 19, foot], fill=B, outline=Wt)
                    d.line([(cx + 9, foot - 7), (cx + 12, foot - 4), (cx + 16, foot - 10)], fill=Wt, width=2)
            a.hit((cx - T // 2 - 3, top, cx + T // 2 + 3, foot + 2), opts.index(o))
            if o == goal:
                marks.append((cx + (33 if o[1].endswith("_boss") else 0), top))
        if goal == ("island",):
            marks.append((mid(MAT)[0] + T, oy + ROWS * T - 24))
        for cx, top in marks:                                   # whoever's next
            y = max(y0 + 1, top - 15)
            d.ellipse([cx - 8, y, cx + 8, y + 15], fill=Wt, outline=B)
            d.polygon([(cx - 3, y + 14), (cx + 3, y + 14), (cx, y + 19)], fill=Wt)
            d.rectangle([cx - 1, y + 3, cx + 1, y + 9], fill=B)
            d.rectangle([cx - 1, y + 11, cx + 1, y + 12], fill=B)
        self._talk(d, (x0, talk, x1, sign - 3), focused)

    def _talk(self, d, box, focused):
        """The box along the bottom: whoever you're facing, or the room itself."""
        a = self.app
        c = self.camp
        x0, y0, x1, y1 = box
        opts = self.options()
        who = opts[self._sel] if self._sel is not None and self._sel < len(opts) else self.facing()
        d.rectangle([x0, y0 + 5, x1, y1], fill=Wt, outline=B, width=2)
        d.rectangle([x0 + 3, y0 + 8, x1 - 3, y1 - 3], outline=B)
        side = 74
        if who:
            name, text = self.label(who), self.describe(who)
            extra = self.rank_line(who[1]) if who[0] == "event" else ""
        else:
            name = self.title
            n, of = c.beaten(c.map)
            extra = ""
            if of and not c.cleared(c.map + "_boss"):
                boss = c.story.events[c.map + "_boss"]["name"]
                text = f"{of - n} still to beat before {boss} opens the door." if n < of else \
                    f"The door's open. {boss} is waiting."
            elif c.map == "inner":
                text = "A cradle for a beam of light, humming." if len(c.lessons()) == 5 else \
                    "A cradle for a beam of light. It's dark until the five states settle."
            elif c.map == "camp" and "radio" not in c.flags:
                text = "Wet sand, a dry deck, and something with feathers in the way."
            else:
                text = "All quiet. Walk off the mat to leave." if of else "Your friends sit round the fire." \
                    if c.friends() else "A fire, a table, and the way out over the mat."
        w = int(d.textlength(name, font=F12B)) + 9
        d.rectangle([x0 + 8, y0, x0 + 8 + w, y0 + 13], fill=B)
        d.text((x0 + 13, y0 + 1), name, font=F12B, fill=Wt)
        nx = x0 + 14 + w
        if who and who[0] == "event" and c.rank(who[1]):
            d.rectangle([nx - 2, y0 + 2, nx + c.rank(who[1]) * 9 + 1, y0 + 12], fill=Wt)
            stars(d, nx, y0 + 4, c.rank(who[1]), fill=B)
            nx += c.rank(who[1]) * 9 + 4
        if extra:
            ew = int(d.textlength(extra, font=F12))
            d.rectangle([nx, y0 + 1, nx + ew + 3, y0 + 12], fill=Wt)
            d.text((nx + 2, y0 + 1), extra, font=F12, fill=B)
        for k, t in enumerate(gfx.wrap(text, x1 - x0 - side - 18)[:2]):
            d.text((x0 + 9, y0 + 15 + k * 13), t, font=F12, fill=B)
        for i, o in enumerate(opts):
            if o[0] in ("island", "menu"):
                yy = y0 + (11 if o[0] == "island" else 26)
                b = (x1 - side - 6, yy, x1 - 7, yy + 14)
                d.rectangle(b, fill=B if self._sel == i else Wt, outline=B)
                d.text(((b[0] + b[2]) // 2, yy + 1), "Go outside" if o[0] == "island" else "Notebook", font=F12,
                       fill=Wt if self._sel == i else B, anchor="ma")
                a.hit(b, i)

    def _floor(self, img, d, ox, oy, T, mid, dark):
        w, h = T * COLS, T * ROWS
        d.rectangle([ox, oy, ox + w - 1, oy + h - 1], fill=B if dark else Wt)
        ink = Wt if dark else B
        px = img.load()
        rnd = random.Random(mid)
        if mid in ("bluff", "camp"):                         # out of doors: tufts of grass, or sand
            for _ in range(46):
                x, y = rnd.randrange(ox + 4, ox + w - 8), rnd.randrange(oy + 4, oy + h - 6)
                if mid == "bluff":
                    d.line([x, y + 3, x - 2, y], fill=ink)
                    d.line([x + 1, y + 3, x + 1, y - 1], fill=ink)
                    d.line([x + 2, y + 3, x + 4, y], fill=ink)
                else:
                    d.point([(x, y), (x + 3, y + 1), (x + 1, y + 3)], fill=ink)
            return
        if mid == "flats":                                     # planks
            for r in range(ROWS * 2):
                y = oy + r * T // 2
                for x in range(ox, ox + w, 2):
                    px[x, y] = ink
                for k in range(4):
                    x = ox + (k * 4 * T + (r % 3) * T + 9) % w
                    for yy in range(y, min(y + T // 2, oy + h), 2):
                        px[x, yy] = ink
            return
        for r in range(ROWS):
            for k in range(COLS):
                x, y = ox + k * T, oy + r * T
                for i in range(0, T, 4 if mid != "bench" else 3):
                    px[x + i, y] = ink
                    px[x, y + i] = ink
                if mid == "bench" and (r + k) % 2:              # marble
                    for yy in range(y + 2, y + T, 4):
                        for xx in range(x + 2 + yy // 4 % 2 * 3, x + T, 6):
                            px[xx, yy] = ink
                elif mid == "row" and (r + k) % 2:                # cinema carpet
                    cx, cy = x + T // 2, y + T // 2
                    d.polygon([(cx, cy - 3), (cx + 3, cy), (cx, cy + 3), (cx - 3, cy)], outline=ink)
                elif mid == "hall" and (r * 5 + k * 3) % 11 == 0:   # a bone or two under the glass
                    d.line([x + 7, y + 16, x + 16, y + 8], fill=ink)
                    for bx, by in ((x + 5, y + 15), (x + 7, y + 17), (x + 15, y + 6), (x + 17, y + 8)):
                        d.rectangle([bx, by, bx + 1, by + 1], fill=ink)
                elif dark and rnd.random() < 0.25:
                    sx, sy = x + rnd.randrange(4, T - 4), y + rnd.randrange(4, T - 4)
                    d.line([sx - 1, sy, sx + 1, sy], fill=ink)
                    d.line([sx, sy - 1, sx, sy + 1], fill=ink)

    def _wall(self, img, d, box, mid):
        """Enough of a wall to know which room you're in."""
        x0, y0, x1, y1 = box
        rnd = random.Random(mid)
        d.rectangle(box, fill=B)
        h = y1 - y0
        if mid == "flats":                                    # portholes over the sea
            for x in range(x0 + 20, x1, 44):
                d.ellipse([x - 8, y0 + 5, x + 8, y0 + 21], fill=Wt)
                d.arc([x - 6, y0 + 13, x, y0 + 17], 180, 360, fill=B)
                d.arc([x, y0 + 13, x + 6, y0 + 17], 180, 360, fill=B)
        elif mid == "row":                                     # film, end to end
            for x in range(x0 + 3, x1 - 4, 9):
                d.rectangle([x, y0 + 2, x + 4, y0 + 4], fill=Wt)
                d.rectangle([x, y1 - 6, x + 4, y1 - 4], fill=Wt)
            for x in range(x0 + 6, x1 - 24, 32):
                d.rectangle([x, y0 + 7, x + 26, y1 - 9], outline=Wt)
        elif mid == "bluff":                                    # the drop, and the wires over it
            for k in range(3):
                d.line([(x, y0 + 4 + k * 5 + round(4 * math.sin((x - x0) / 60))) for x in range(x0, x1, 6)], fill=Wt)
            for x in range(x0 + 30, x1, 90):
                d.line([x, y0, x, y1], fill=Wt, width=2)
        elif mid == "hall":                                      # ribs
            for x in range(x0 - 8, x1, 26):
                d.arc([x, y0 + 2, x + 34, y0 + 60], 180, 270, fill=Wt, width=2)
        elif mid == "bench":                                       # pilasters
            for x in range(x0 + 8, x1, 40):
                d.rectangle([x, y0 + 3, x + 10, y0 + 6], fill=Wt)
                d.rectangle([x + 2, y0 + 7, x + 8, y1 - 3], fill=Wt)
                d.line([x + 5, y0 + 8, x + 5, y1 - 4], fill=B)
        elif mid == "camp":                                         # the sea at night
            for _ in range(26):
                x, y = rnd.randrange(x0, x1 - 8), rnd.randrange(y0 + h // 2, y1 - 3)
                d.arc([x, y, x + 7, y + 4], 180, 360, fill=Wt)
            for _ in range(24):
                d.point((rnd.randrange(x0, x1), rnd.randrange(y0, y0 + h // 2)), fill=Wt)
        else:                                                        # eyes, or stars, watching
            for x in range(x0 + 14, x1 - 10, 46):
                y = y0 + 6 + rnd.randrange(8)
                d.arc([x, y, x + 16, y + 11], 200, 340, fill=Wt)
                d.arc([x, y - 4, x + 16, y + 7], 20, 160, fill=Wt)
                d.ellipse([x + 6, y, x + 10, y + 4], fill=Wt)
        d.rectangle([x0, y1 - 2, x1, y1], fill=Wt)
        d.line([x0, y1 - 1, x1, y1 - 1], fill=B)

    def _door(self, img, d, cx, y0, oy, T, eid):
        """The way through at the top: shut under its lamps, or open with somebody in it."""
        c = self.camp
        w = T * 2 + 6
        x = cx - w // 2
        if eid == "ignite":                                         # the foot of the lighthouse
            d.polygon([(x + 6, oy - 1), (x + w - 6, oy - 1), (x + w - 11, y0), (x + 11, y0)], fill=Wt)
            d.rectangle([x + 9, y0 + 5, x + w - 9, y0 + 11], fill=B)
            d.rectangle([cx - 6, oy - 14, cx + 6, oy - 1], fill=B)
            return y0
        shut = c.state(eid) == "locked"
        n, of = c.beaten(c.map)
        d.rectangle([x, y0, x + w, oy - 1], fill=Wt)
        lit = of if c.cleared(eid) else n
        for k in range(of):
            lx = cx - of * 10 // 2 + k * 10
            d.ellipse([lx + 1, y0 + 1, lx + 7, y0 + 7], fill=B if k < lit else Wt, outline=B)
            if k < lit:
                d.point([(lx + 3, y0 + 3), (lx + 4, y0 + 3)], fill=Wt)
        d.rectangle([x + 4, y0 + 10, x + w - 4, oy - 1], fill=B)
        if shut:
            for k in range(1, 6):
                xx = x + 4 + k * (w - 8) // 6
                d.line([xx, y0 + 11, xx, oy - 1], fill=Wt)
            d.rectangle([cx - 6, y0 + 15, cx + 6, oy - 4], fill=Wt, outline=B)
            d.arc([cx - 4, y0 + 10, cx + 4, y0 + 20], 180, 360, fill=Wt, width=2)
            d.rectangle([cx - 1, y0 + 18, cx + 1, y0 + 21], fill=B)
            return y0 + 4
        face = event_face(c, eid)                                   # leaning out to see who's knocking
        size = 42 if T < 36 else 64
        from PIL import Image
        tile = story_art(face[1], 144).crop((20, 4, 124, 108)) if face[0] == "sl" else card_art(face[1], 96)
        tile = tile.convert("L").resize((size, size), Image.BOX).point(lambda v: 255 if v >= 112 else 0).convert("1")
        top = y0 + 10
        d.rectangle([cx - size // 2 - 2, top - 2, cx + size // 2 + 1, top + size + 1], fill=Wt, outline=B)
        img.paste(tile, (cx - size // 2, top))
        self.app.drawn.append(face)
        if c.cleared(eid):
            d.rectangle([cx - 21, y0 - 1, cx + 21, y0 + 11], fill=Wt, outline=B)
            d.text((cx, y0 - 1), "BEATEN", font=F12B, fill=B, anchor="ma")
        return top + 13 if not c.cleared(eid) else top

    def compact(self):
        c = self.camp
        opts = self.options()
        i = max(0, min(self._sel or 0, len(opts) - 1))
        o = opts[i]
        pic = event_face(c, o[1]) if o[0] == "event" else ("sl", f"art/friend_{o[1]}.png") if o[0] == "friend" else None
        goal = " (NEXT)" if o == self.goal() else ""
        rank = "*" * c.rank(o[1]) + " " if o[0] == "event" else ""
        return pic, [f"< {rank}{self.label(o)} >{goal} {i + 1}/{len(opts)}", self.describe(o),
                     f"{self.title}. Next: {c.next_goal()[2]}"]


def service(app, friend):
    """What a friend does for you at camp."""
    from . import sixth_light as S
    return {"nell": S.RoutesScreen, "milo": S.ReelScreen, "inez": S.RostersScreen, "dev": S.LensScreen,
            "luz": S.LuzScreen}[friend](app)


def duel_table(d, x, y, w, h):
    """A table laid for Dead Air, seen from above."""
    d.rectangle([x, y, x + w, y + h], fill=Wt, outline=B, width=2)
    d.rectangle([x + 4, y + 4, x + w - 4, y + h - 4], outline=B)
    d.line([x + 6, y + h // 2, x + w - 6, y + h // 2], fill=B)
    for yy, n in ((y + 8, 3), (y + h - 15, 3)):
        for k in range(n):
            xx = x + w // 2 - 14 + k * 11
            d.rectangle([xx, yy, xx + 6, yy + 8], fill=B if k == 1 else Wt, outline=B)
    d.line([x + 2, y + h + 1, x + w, y + h + 1], fill=B)


def campfire(d, cx, foot, T):
    for a, b in ((-11, 11), (11, -11)):
        d.line([cx + a, foot - 1, cx + b, foot - 6], fill=B, width=3)
    d.polygon([(cx - 9, foot - 6), (cx - 6, foot - 19), (cx - 2, foot - 13), (cx + 1, foot - 28), (cx + 6, foot - 15),
               (cx + 9, foot - 18), (cx + 9, foot - 6)], fill=Wt, outline=B)
    d.polygon([(cx - 3, foot - 7), (cx, foot - 16), (cx + 4, foot - 7)], fill=B)
    return foot - 28


def thing(img, d, cx, foot, T, eid):
    """Something on the floor or a table that isn't a person."""
    if eid == "assemble_chart":                                     # the photo on a camp table
        d.rectangle([cx - 15, foot - 19, cx + 15, foot - 3], fill=Wt, outline=B, width=2)
        d.rectangle([cx - 8, foot - 16, cx + 7, foot - 7], fill=B)
        d.rectangle([cx - 6, foot - 14, cx + 5, foot - 9], fill=Wt)
        return foot - 20
    if eid == "ending":                                              # the cradle
        d.arc([cx - 20, foot - 34, cx + 20, foot], 0, 180, fill=Wt, width=4)
        d.polygon([(cx - 8, foot - 22), (cx, foot - 38), (cx + 8, foot - 22), (cx, foot - 6)], fill=Wt)
        return foot - 40
    d.rectangle([cx - 11, foot - 15, cx + 11, foot - 1], fill=Wt, outline=B)      # a postcard
    d.line([cx, foot - 13, cx, foot - 3], fill=B)
    d.rectangle([cx + 6, foot - 13, cx + 9, foot - 9], fill=B)
    return foot - 16
