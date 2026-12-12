"""The Sixth Light on the panel: Dead Air's story campaign.

Make a kid, wake on the beach, pay the Fare Gull, then sign five friends out
of five districts, find seven pieces of lens glass, light the tower and go
through the eyelid. The rules are the town's (engine.RivalDuel, the same
DuelScreen); the story, maps and saving are ghostink/club/sixth_light.py.

Opens from the Dead Air hub, or on its own from Apps > Games. Prev / Next
move along the choices, Select picks, Back opens the notebook. The maps are
drawn at their own size at 400x300 and up; small panels get the same choices
as a list, one at a time.
"""

from PIL import Image

from ..club import cards as C
from ..club import sixth_light as SL
from . import gfx
from .deadair import (LINE, DeadAirApp, DeckScreen, DuelScreen, GroupsScreen, Screen, TradeScreen, _fit, _wrap,
                      card_art)
from .gfx import B, CELL_W, F12, F12B, Wt, bold_text

NAMES = ("Rae", "Sam", "Jo", "Ash", "Robin", "Quinn", "Ari", "Morgan")
CROP = (18, 46, 382, 220)            # a map's board, without its title bar and legend


def clean(text):
    return (text or "").replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')


# -- pictures ---------------------------------------------------------------------------------------------------
_art = {}


def story_art(rel, size=144):
    """A picture from the campaign folder at `size` px (144 is its own size)."""
    key = (rel, size)
    t = _art.get(key)
    if t is None:
        with Image.open(SL.DIR / rel) as im:
            g = im.convert("L")
        if g.size != (size, size):            # line art shrinks cleanest averaged, then cut at a dark grey
            g = g.resize((size, size), Image.BOX).point(lambda v: 255 if v >= 110 else 0)
        t = g.convert("1")
        _art[key] = t
    return t


def story_face(rel, size):
    """Just the face from a 144 px portrait, for the class photo's little frames."""
    key = ("face", rel, size)
    t = _art.get(key)
    if t is None:
        with Image.open(SL.DIR / rel) as im:
            g = im.convert("L").crop((24, 6, 120, 102))
        if size != 96:
            g = g.resize((size, size), Image.BOX).point(lambda v: 255 if v >= 110 else 0)
        t = _art[key] = g.convert("1")
    return t


def map_image(name):
    key = ("map", name)
    if key not in _art:
        with Image.open(SL.DIR / "maps" / f"{name}.png") as im:
            _art[key] = im.convert("1")
    return _art[key]


def fit_image(im, w, h):
    """Shrink a line drawing to fit w x h, keeping lines crisp."""
    s = min(1.0, w / im.width, h / im.height)
    if s >= 1.0:
        return im
    g = im.convert("L").resize((max(1, int(im.width * s)), max(1, int(im.height * s))), Image.LANCZOS)
    return g.point(lambda v: 255 if v > 170 else 0).convert("1")


def patch_tile(i, scale=1):
    key = ("patch", i, scale)
    if key not in _art:
        with Image.open(SL.DIR / "art" / "patches.png") as im:
            cell = im.convert("1").crop((16 * i, 0, 16 * i + 16, 16))
        _art[key] = cell.resize((16 * scale, 16 * scale), Image.NEAREST) if scale != 1 else cell
    return _art[key]


def portrait(player):
    return f"art/player_{player.get('portrait', 1)}.png"


def para(d, x, y, x1, y1, text, font=F12, fill=B, step=LINE):
    """Wrapped text from (x, y), stopping above y1. Returns where it stopped."""
    for ln in _wrap(clean(text), (x1 - x) // CELL_W):
        if y + step > y1 + 1:
            break
        d.text((x, y), ln, font=font, fill=fill)
        y += step
    return y


def camp_of(app):
    if getattr(app, "camp", None) is None:
        app.camp = SL.Campaign(app.col)
    return app.camp


def progress_label():
    """For the hub's menu: where the story stands, without loading it."""
    import json
    try:
        data = json.loads(SL.save_path().read_text(encoding="utf-8"))
        flags = set(data["flags"])
    except (OSError, ValueError, KeyError, TypeError):
        return "new story"
    if "home" in flags:
        return "home"
    if "beam" in flags:
        return f"states {sum(1 for s in SL.STATES if 'lesson_' + s in flags)}/5"
    if "chart" in flags:
        return f"glass {sum(1 for k, _ in SL.LENSES if 'lens_' + k in flags)}/7"
    return f"friends {sum(1 for f in SL.FRIENDS if 'friend_' + f in flags)}/5"


def to_map(app):
    """Back down the stack to the map (or put one up), then whatever's owed."""
    for i in range(len(app.stack) - 1, -1, -1):
        if isinstance(app.stack[i], MapScreen):
            del app.stack[i + 1:]
            break
    else:
        while len(app.stack) > 1 and not isinstance(app.top, TitleScreen):
            app.stack.pop()
        app.push(MapScreen(app))
    flow(app)


def flow(app):
    """What the story still owes you, in order: a reward to pick, then any
    rescue, lens or lesson that hasn't played yet."""
    c = camp_of(app)
    if c.pending:
        app.push(DraftScreen(app))
        return True
    after = c.unseen_aftermath()
    if after:
        eid = after[0]
        app.push(SceneScreen(app, aftermath_pages(app, eid), seen="after:" + eid,
                             done=lambda: _after_aftermath(app, eid)))
        return True
    return False


def _after_aftermath(app, eid):
    c = camp_of(app)
    if c.aftermath(eid) == "rescue" and c.can_warp():
        app.push(WarpScreen(app, c.friend_of(eid)))
    else:
        flow(app)


def arrive(app):
    """You've just stepped somewhere: a first look at a new region, then whatever's waiting."""
    c = camp_of(app)
    eid = c.waiting()
    key = "intro:" + c.map
    if c.map in SL.INTRO and not c.seen(key):
        app.push(SceneScreen(app, intro_pages(app, c.map), seen=key,
                             done=(lambda: app.push(EventScreen(app, eid))) if eid else None))
    elif eid:
        app.push(EventScreen(app, eid))


# ============================================================================================================
# The class photo: you, your patch, and five corners that fill in
def draw_photo(app, img, d, box, c, seventh=None):
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    d.rectangle([x0, y0, x1, y1], fill=Wt, outline=B, width=2)
    d.rectangle([x0 + 4, y0 + 4, x1 - 4, y1 - 4], outline=B)
    cw, ch = (w - 12) // 3, (h - 12) // 2
    size = _fit(min(cw - 6, ch - 16), (96, 48, 32, 24))
    who = [("you", portrait(c.data["player"]), c.data["player"]["name"])]
    for f in SL.FRIENDS:
        who.append((f, f"art/friend_{f}.png", SL.FRIEND_NAME[f]))
    have = set(c.friends())
    for k, (key, rel, name) in enumerate(who):
        cx = x0 + 6 + (k % 3) * cw + (cw - size) // 2
        cy = y0 + 6 + (k // 3) * ch + max(0, (ch - size - 13) // 2)
        if key == "you" or key in have:
            app.pic(img, d, story_face(rel, size), cx, cy, ("sl", rel))
            if key == "you":
                pt = patch_tile(c.data["player"]["patch"])
                d.rectangle([cx + size - 18, cy + size - 18, cx + size, cy + size], fill=Wt, outline=B)
                img.paste(pt, (cx + size - 17, cy + size - 17))
            label = name
        else:                                       # an empty corner, four little brackets
            for (px, py, sx, sy) in ((cx, cy, 1, 1), (cx + size, cy, -1, 1), (cx, cy + size, 1, -1),
                                     (cx + size, cy + size, -1, -1)):
                d.line([px, py, px + 8 * sx, py], fill=B)
                d.line([px, py, px, py + 8 * sy], fill=B)
            label = "-"
        d.text((cx + size // 2, cy + size + 1), label[: max(3, cw // CELL_W)], font=F12, fill=B, anchor="ma")
    if seventh if seventh is not None else c.done:   # Sounder's mark, in the border
        mx, my = x1 - 12, y0 + 12
        d.ellipse([mx - 6, my - 6, mx + 6, my + 6], fill=B)
        d.ellipse([mx - 3, my - 3, mx + 3, my + 3], fill=Wt)


def draw_lens(d, box, c):
    """The lantern housing: seven seats, by name."""
    x0, y0, x1, y1 = box
    have = set(c.lenses())
    cols = 4 if x1 - x0 >= 300 else 2
    cw = (x1 - x0) // cols
    for k, (key, name) in enumerate(SL.LENSES):
        x = x0 + (k % cols) * cw
        y = y0 + (k // cols) * 30
        cx, cy = x + 12, y + 10
        pts = [(cx, cy - 9), (cx + 8, cy - 4), (cx + 8, cy + 5), (cx, cy + 10), (cx - 8, cy + 5), (cx - 8, cy - 4)]
        if key in have:
            d.polygon(pts, fill=B)
            d.line([cx - 3, cy - 4, cx + 2, cy + 3], fill=Wt)
        else:
            d.polygon(pts, outline=B)
        d.text((x + 24, y + 4), name[: (cw - 26) // CELL_W], font=F12B if key in have else F12, fill=B)


# ============================================================================================================
class SceneScreen(Screen):
    """Pages of story: a picture, who's talking, what happens. Enter turns the
    page; Back skips to the end."""

    kind = "scene"

    def __init__(self, app, pages, done=None, seen=None, title="The Sixth Light"):
        super().__init__(app)
        self.pages = pages
        self.page = 0
        self.done = done
        self.seen = seen
        self.title = title

    def options(self):
        return ["next"]

    def select(self, opt):
        if self.page < len(self.pages) - 1:
            self.page += 1
        else:
            self.finish()

    def back(self):
        self.finish()
        return True

    def finish(self):
        if self.app.top is self:
            self.app.pop()
        if self.seen:
            camp_of(self.app).see(self.seen)
        if self.done:
            self.done()

    def hint(self):
        return "enter: next  esc: skip"

    def draw(self, img, d, box, focused, wide):
        a = self.app
        p = self.pages[self.page]
        x0, y0, x1, y1 = box
        dark = p.get("dark")
        if dark:
            d.rectangle(box, fill=B)
        ink = Wt if dark else B
        tx = x0
        if p.get("draw"):
            ty = p["draw"](a, img, d, box)
        else:
            ty = y0
            pic = p.get("pic")
            if pic is not None:
                size = 144 if (y1 - y0 >= 170 and x1 - x0 >= 340) else 96
                tile = a.picture(pic, size)
                if tile is not None:
                    a.pic(img, d, tile, x0 + 1, y0 + 1, pic)
                    tx = x0 + size + 10
        if p.get("who"):
            bold_text(d, (tx, ty), p["who"].upper(), fill=ink)
            ty += 16
        para(d, tx, ty, x1, y1 - 20, p.get("text", ""), fill=ink)
        n = len(self.pages)
        d.text((x0, y1 - 13), f"{self.page + 1}/{n}", font=F12, fill=ink)
        if dark:
            d.text((x1, y1 - 13), "[ next ]" if self.page < n - 1 else "[ done ]", font=F12B, fill=Wt, anchor="ra")
            a.hit((x1 - 60, y1 - 16, x1, y1), 0)
        else:
            a.button(d, (x1 - 70, y1 - 17, x1, y1 - 1), "Next" if self.page < n - 1 else "Done", True, focused, 0)

    def compact(self):
        p = self.pages[self.page]
        return p.get("pic"), [f"{p.get('who') or self.title} {self.page + 1}/{len(self.pages)}",
                              clean(p.get("text", ""))]


# -- the pages ----------------------------------------------------------------------------------------------------
def intro_pages(app, mid):
    c = camp_of(app)
    m = c.story.maps[mid]
    land = m.get("landmark")
    if mid in SL.STATES:
        land = f"art/state_{mid}.png"
    pic = ("sl", land) if land else None
    held = f" ({m['controller']} holds it.)" if m["realm"] == "island" else ""
    return [{"pic": pic, "who": m["title"], "text": SL.INTRO[mid] + held}]


def opening_pages(app):
    c = camp_of(app)
    pl = c.data["player"]
    patch = c.story.avatar["patch"][pl["patch"]]

    def worksheet(a, img, d, box):
        x0, y0, x1, y1 = box
        d.rectangle([x0 + 1, y0 + 1, x0 + 98, y0 + 98], outline=B)
        img.paste(patch_tile(pl["patch"], 5), (x0 + 10, y0 + 10))
        return y0 + 106

    def photo(a, img, d, box):
        x0, y0, x1, y1 = box
        h = min(y1 - y0 - 60, 150)
        draw_photo(a, img, d, (x0, y0, min(x1, x0 + 260), y0 + h), c)
        return y0 + h + 6

    return [
        {"pic": ("sl", "art/teacher.png"), "who": "Field trip",
         "text": "The class from Port Signal takes the ferry out to survey the island light station. Every group "
                 "gets a tide chart, a grease pencil and one question."},
        {"pic": ("sl", "art/teacher.png"), "who": "The teacher",
         "text": "\"If you could only flash one message, how would I know it was you?\""},
        {"draw": worksheet, "text": f"{pl['name']} draws an answer on the worksheet: "
                                    f"{'an' if patch[0] in 'aeiou' else 'a'} {patch}. The same one is stitched "
                                    "on the jacket."},
        {"pic": ("sl", portrait(pl)), "who": pl["name"],
         "text": "On the way back six of you play Dead Air in the stern cabin. A white light moves under the "
                 "ferry. The teacher starts counting heads."},
        {"dark": True, "who": "3:17",
         "text": "You wake alone on a beach. Wet shoes. A dry deck. A clock ticks as far as 3:17, coughs, and "
                 "starts the minute again."},
        {"draw": photo, "text": "Five empty corners on the class photo. On the back, in your own writing: "
                                "Find somebody who remembers the boat."},
        {"pic": ("sl", "art/ghostie.png"), "who": "Ghostie",
         "text": "A tiny Ghostie card slides out of its sleeve and points at a lunch tin full of cards. Something "
                 "with paper wings is coming up the sand."},
    ]


def radio_pages(app):
    c = camp_of(app)

    def radio(a, img, d, box):
        x0, y0, x1, y1 = box
        bold_text(d, (x0, y0), "THE ATTENDANCE RADIO")
        y = y0 + 18
        for f in SL.FRIENDS:
            m = c.district_of(f)
            d.text((x0 + 8, y), f"{SL.FRIEND_NAME[f]}: \"Here.\"", font=F12B, fill=B)
            d.text((x1, y), "from " + c.story.maps[m]["title"], font=F12, fill=B, anchor="ra")
            y += 15
        return y + 4

    return [
        {"pic": ("sl", "art/ghostie.png"), "who": "The Fare Gull",
         "text": clean(c.story.events["first_duel"]["text"])},
        {"draw": radio, "text": "Five friends. Five impossible addresses. The routes run from the Field Station "
                                "past camp."},
    ]


def rescue_pages(app, eid):
    c = camp_of(app)
    ev = c.story.events[eid]
    f = c.friend_of(eid)
    name = SL.FRIEND_NAME[f]

    def note(a, img, d, box):
        x0, y0, x1, y1 = box
        nx1 = min(x1, x0 + 300)
        d.rectangle([x0 + 2, y0 + 2, nx1, y0 + 92], fill=Wt, outline=B)
        for k in range(1, 6):
            d.line([x0 + 8, y0 + 4 + k * 15, nx1 - 6, y0 + 4 + k * 15], fill=B)
        d.line([x0 + 22, y0 + 4, x0 + 22, y0 + 90], fill=B)
        yy = y0 + 7
        for k, ln in enumerate(_wrap(clean(ev.get("notebook", "")), (nx1 - x0 - 34) // CELL_W)[:5]):
            d.text((x0 + 28 + (k % 2), yy), ln, font=F12, fill=B)
            yy += 15
        d.text((nx1 - 6, y0 + 78), "- " + name, font=F12B, fill=B, anchor="ra")
        return y0 + 100

    def photo(a, img, d, box):
        x0, y0, x1, y1 = box
        h = min(y1 - y0 - 46, 150)
        draw_photo(a, img, d, (x0, y0, min(x1, x0 + 260), y0 + h), c)
        return y0 + h + 6

    pages = [{"pic": ("sl", ev["art"]), "who": ev["name"], "text": clean(ev["text"])},
             {"pic": ("sl", ev["friend_portrait"]), "who": name, "text": '"' + clean(ev["rescue_line"]) + '"'},
             {"draw": note, "text": f"{name}'s field note. {name} walks home with you."},
             {"draw": photo, "text": f"{name}'s corner of the photo fills in. "
                                     f"At camp: {SL.SERVICE[f].lower()}. Friends signed out: {len(c.friends())}/5."}]
    if len(c.friends()) == 5:
        pages.append({"pic": ("sl", portrait(c.data['player'])), "who": "All five",
                      "text": "Everybody's out. Lay the field notes around the photo at the Roll Call Table."})
    return pages


def lens_pages(app, eid):
    c = camp_of(app)
    ev = c.story.events[eid]
    key = next(f[5:] for f in ev["grants"] if f.startswith("lens_"))
    f = SL.GUIDE.get(eid)

    def housing(a, img, d, box):
        x0, y0, x1, y1 = box
        bold_text(d, (x0, y0), f"{SL.LENS_NAME[key].upper()} GLASS  {len(c.lenses())}/7")
        draw_lens(d, (x0, y0 + 20, x1, y0 + 140), c)
        return y0 + 20 + 30 * ((7 + 3) // 4) + 6

    pic = ("sl", f"art/friend_{f}.png") if f else ("cards", ev["first_win_card"])
    out = [{"pic": pic, "who": SL.FRIEND_NAME.get(f, ev["name"]), "text": clean(ev["text"])},
           {"draw": housing, "text": "Seated in the lantern housing." + (" All seven. Light the tower."
                                                                         if len(c.lenses()) == 7 else "")}]
    return out


def lesson_pages(app, eid):
    c = camp_of(app)
    ev = c.story.events[eid]
    state = next(f[7:] for f in ev["grants"] if f.startswith("lesson_"))
    friend, line = SL.LESSON[state]
    n = len(c.lessons())
    more = ""
    if n == 4 and "lesson_release" not in c.flags:
        more = " Four lessons. The way to the Uncoiling Sky opens."
    elif n == 5:
        more = " The dream goes quiet. Go to the Beam Cradle."
    return [{"pic": ("sl", ev["art"]), "who": ev["name"], "text": clean(ev["text"])},
            {"pic": ("sl", f"art/friend_{friend}.png"), "who": SL.FRIEND_NAME[friend],
             "text": line + f" States settled: {n}/5." + more}]


def aftermath_pages(app, eid):
    kind = camp_of(app).aftermath(eid)
    if kind == "radio":
        return radio_pages(app)
    return {"rescue": rescue_pages, "lens": lens_pages, "lesson": lesson_pages}[kind](app, eid)


def chart_pages(app):
    c = camp_of(app)

    def notes(a, img, d, box):
        x0, y0, x1, y1 = box
        bold_text(d, (x0, y0), "FIVE FIELD NOTES")
        y = y0 + 16
        for eid, ev in c.story.events.items():
            if ev.get("notebook"):
                f = c.friend_of(eid)
                y = para(d, x0 + 6, y, x1, y + 26, f"{SL.FRIEND_NAME[f]}: {ev['notebook']}") + 1
        return y + 2

    return [{"draw": notes, "text": ""},
            {"pic": ("sl", portrait(c.data["player"])), "who": "The reverse sides",
             "text": clean(c.story.events["assemble_chart"]["text"]) + " Together the notes make a service "
                     "drawing of the lighthouse lens. Fix the light, and maybe it shows the ferry home."}]


def ignite_pages(app):
    c = camp_of(app)
    pl = c.data["player"]

    def flare(a, img, d, box):
        x0, y0, x1, y1 = box
        d.rectangle(box, fill=B)
        t = patch_tile(pl["patch"], 6)
        inv = t.point(lambda v: 255 - v)
        img.paste(inv, ((x0 + x1 - t.width) // 2, y0 + 6))
        return y0 + t.height + 14

    return [
        {"pic": ("sl", "art/place_tower.png"), "who": "The Lantern Room",
         "text": "Dev seats the glass. Nell calls the tide. Milo holds the negative. Inez tunes the carrier. "
                 "Luz steers the beam mirror from the skiff."},
        {"draw": flare, "dark": True, "text": f"{pl['name']} flashes the patch from the worksheet. "
                                              "Something enormous blinks."},
        {"pic": ("sl", "art/teacher.png"), "who": "Through the eyelid",
         "text": "The cone of light stops at an eyelid. Through it: the teacher in the real cabin, tapping the "
                 "glass, counting to six."},
        {"pic": ("sl", "art/friend_inez.png"), "who": "Inez", "text": "\"That tapping was never a clock.\""},
        {"pic": ("sl", "art/friend_nell.png"), "who": "Nell",
         "text": "\"Then who keeps putting us back at the dock?\""},
        {"dark": True, "who": "The radio", "text": "A seventh voice, made of all six of yours: \"If I let the "
                                                   "picture go, how will I find my people?\""},
        {"draw": lambda a, img, d, box: _overview(a, img, d, box, "overview_dream"),
         "text": "The beam opens the inner chart. The thing under the ferry is a lost young star-whale. "
                 "The kids call it Sounder."},
    ]


def ending_pages(app):
    c = camp_of(app)

    def photo(a, img, d, box):
        x0, y0, x1, y1 = box
        h = min(y1 - y0 - 46, 150)
        draw_photo(a, img, d, (x0, y0, min(x1, x0 + 260), y0 + h), c, seventh=True)
        return y0 + h + 6

    return [
        {"pic": ("sl", "art/ending.png"), "who": "Send both signals",
         "text": "Six short flashes give the teacher a heading. One long note gives Sounder's pod a call "
                 "to follow."},
        {"pic": ("sl", "art/teacher.png"), "who": "The stern cabin",
         "text": "Six kids wake as the boat clears the rocks. The teacher finishes the count."},
        {"dark": True, "who": "Here", "text": "From under the seat comes one last \"Here.\" It's the radio, "
                                              "taking a reply from very far away."},
        {"draw": photo, "text": "The class photo has a seventh mark in its border."},
        {"pic": ("sl", "art/ghostie.png"), "who": "The Sixth Light",
         "text": "The radio reopens the dream by invitation: rematches, binder contracts, every card still out "
                 "there. Nobody is trapped again."},
    ]


def keepsake_pages(app, eid):
    c = camp_of(app)
    ev = c.story.events[eid]

    def card(a, img, d, box):
        x0, y0, x1, y1 = box
        px1 = min(x1, x0 + 240)
        d.rectangle([x0 + 2, y0 + 2, px1, y0 + 100], fill=Wt, outline=B, width=2)
        d.line([(x0 + px1) // 2, y0 + 10, (x0 + px1) // 2, y0 + 92], fill=B)
        d.rectangle([px1 - 28, y0 + 8, px1 - 8, y0 + 32], outline=B)
        para(d, x0 + 10, y0 + 10, (x0 + px1) // 2 - 4, y0 + 96, clean(ev["text"]))
        para(d, (x0 + px1) // 2 + 6, y0 + 40, px1 - 6, y0 + 96, "Wish you were here. - S.")
        return y0 + 108

    return [{"draw": card, "text": ev["name"] + ". Kept in the notebook."}]


def scene_pages(app, eid):
    if eid == "assemble_chart":
        return chart_pages(app)
    if eid == "ignite":
        return ignite_pages(app)
    if eid == "ending":
        return ending_pages(app)
    return keepsake_pages(app, eid)


def _overview(a, img, d, box, name):
    x0, y0, x1, y1 = box
    im = fit_image(map_image(name).crop((0, 46, 400, 300)), x1 - x0, max(40, y1 - y0 - 48))
    img.paste(im, (x0 + (x1 - x0 - im.width) // 2, y0))
    return y0 + im.height + 4


# ============================================================================================================
class TitleScreen(Screen):
    title = "The Sixth Light"
    kind = "sl-title"

    def options(self):
        c = camp_of(self.app)
        return (["continue", "new"] if c.ready else ["new"]) + ["about", "back"]

    LABELS = {"continue": "Continue", "new": "New story", "about": "What is this?", "back": "Back"}

    def select(self, opt):
        a = self.app
        c = camp_of(a)
        if opt == "continue":
            resume(a)
        elif opt == "new":
            if c.ready:
                a.push(AskScreen(a, "Start over?", "The story starts again from the beach. Your cards stay "
                                                   "yours.", "Start over", lambda: a.push(CreateScreen(a))))
            else:
                a.push(CreateScreen(a))
        elif opt == "about":
            a.push(SceneScreen(a, [{"pic": ("sl", "art/ghostie.png"), "who": "The Sixth Light",
                                    "text": "A story for Dead Air. Your class fell asleep on the ferry home. "
                                            "Wake up, win duels, sign your friends out. Cards you win here go "
                                            "into your binder. Losing costs nothing."}]))
        else:
            a.pop()

    def back(self):
        self.app.pop()
        return True

    def hint(self):
        return "enter: pick  esc: back"

    def draw(self, img, d, box, focused, wide):
        a = self.app
        c = camp_of(a)
        x0, y0, x1, y1 = box
        gfx.big_text(img, (x0, y0 + 2), "THE SIXTH", anchor="la")
        gfx.big_text(img, (x0, y0 + 36), "LIGHT", anchor="la")
        d.text((x0, y0 + 72), "a Dead Air story", font=F12, fill=B)
        rel = portrait(c.data["player"]) if c.ready else "art/ghostie.png"
        size = 144 if y1 - y0 >= 200 else 96
        a.pic(img, d, story_art(rel, size), x1 - size - 1, y0 + 1, ("sl", rel))
        if c.ready:
            pl = c.data["player"]
            d.text((x1 - size - 8, y0 + size - 12), pl["name"], font=F12B, fill=B, anchor="ra")
            para(d, x0, y0 + 90, x1 - size - 12, y0 + 118, c.objective())
        items = [(self.LABELS[o], "", i) for i, o in enumerate(self.options())]
        a.menu(d, x0, y1 - 17 * len(items) - 2, x0 + min(220, x1 - x0 - size - 16), items, focused)

    def compact(self):
        c = camp_of(self.app)
        o = self.options()[self.sel]
        return ("sl", "art/ghostie.png"), [f"< {self.LABELS[o]} >", "The Sixth Light",
                                           c.objective() if c.ready else "A Dead Air story"]


def resume(app):
    """Back into the story where it was left: a duel mid-way, a reward, a scene, or the map."""
    c = camp_of(app)
    c.load()
    if not c.ready:
        return
    app.push(MapScreen(app))
    saved = c.saved_duel()
    if saved:
        eid, mode, duel = saved
        s = CampaignSession(app, eid, mode, duel)
        app.push(DuelScreen(app, s))
        if duel.over:
            s.after_duel(app.top)
        return
    if not flow(app):
        arrive(app)


class AskScreen(Screen):
    kind = "sl-ask"

    def __init__(self, app, title, text, yes, then):
        super().__init__(app)
        self.title, self.text, self.yes, self.then = title, text, yes, then

    def options(self):
        return ["yes", "no"]

    def select(self, opt):
        self.app.pop()
        if opt == "yes":
            self.then()

    def draw(self, img, d, box, focused, wide):
        x0, y0, x1, y1 = box
        bold_text(d, (x0, y0), self.title.upper())
        para(d, x0, y0 + 18, x1, y1 - 24, self.text)
        self.app.buttons(d, x0, y1 - 18, x1, [(self.yes, 0), ("Not yet", 1)], focused)

    def compact(self):
        return None, [self.title, "> " + (self.yes if self.sel == 0 else "Not yet"), self.text]


# ============================================================================================================
class CreateScreen(Screen):
    """Who you are: boy or girl, a face, a name, a patch. None of it changes a duel."""

    title = "Who are you?"
    kind = "sl-create"
    ROWS = ["lead", "face", "name", "patch", "begin"]

    def __init__(self, app):
        super().__init__(app)
        self.lead = "girl"
        self.face = 1
        self.name = ""
        self.suggest = -1
        self.patch = 0

    def options(self):
        return list(self.ROWS)

    def key(self, ev):
        if self.ROWS[self.sel] != "name":
            return False
        if ev.name == "backspace":
            self.name = self.name[:-1]
            return True
        if ev.ctrl and ev.name == "u":
            self.name = ""
            return True
        if ev.char is not None and len(ev.char) == 1 and ev.char.isprintable() and not ev.ctrl and not ev.alt \
                and ev.name not in ("enter", "tab", "esc", "space") and len(self.name) < 16:
            self.name += ev.char
            return True
        if ev.name == "space" and self.name and len(self.name) < 16:
            self.name += " "
            return True
        return False

    def select(self, opt):
        if opt == "lead":
            self.lead = "boy" if self.lead == "girl" else "girl"
        elif opt == "face":
            self.face = self.face % 6 + 1
        elif opt == "name":                          # no keyboard? Enter offers names
            self.suggest = (self.suggest + 1) % len(NAMES)
            self.name = NAMES[self.suggest]
        elif opt == "patch":
            self.patch = (self.patch + 1) % 3
        else:
            self.begin()

    def begin(self):
        a = self.app
        c = camp_of(a)
        c.start(self.name.strip() or NAMES[0], self.lead, self.face, self.patch)
        title = next((k for k, scr in enumerate(a.stack) if isinstance(scr, TitleScreen)), len(a.stack) - 2)
        del a.stack[title + 1:]
        a.push(MapScreen(a))
        a.push(SceneScreen(a, opening_pages(a), seen="scene:intro", done=lambda: arrive(a)))

    def label(self, opt):
        patch = SL.Story.load().avatar["patch"][self.patch]
        return {"lead": ("Lead", self.lead.title()), "face": ("Face", f"{self.face} of 6"),
                "name": ("Name", (self.name or "type, or Enter") + ("_" if self.sel == 2 else "")),
                "patch": ("Patch", patch), "begin": ("Wake up", "")}[opt]

    def hint(self):
        return "enter: change  type a name  esc: back"

    def draw(self, img, d, box, focused, wide):
        a = self.app
        x0, y0, x1, y1 = box
        size = 144 if y1 - y0 >= 180 else 96
        rel = f"art/player_{self.face}.png"
        a.pic(img, d, story_art(rel, size), x0 + 1, y0 + 1, ("sl", rel))
        d.rectangle([x0 + size - 18, y0 + size - 18, x0 + size, y0 + size], fill=Wt, outline=B)
        img.paste(patch_tile(self.patch), (x0 + size - 17, y0 + size - 17))
        tx = x0 + size + 12
        bold_text(d, (tx, y0), "WHO ARE YOU?")
        y = y0 + 20
        for i, opt in enumerate(self.ROWS):
            k, v = self.label(opt)
            sel = self.sel == i
            rbox = (tx, y, x1, y + 17)
            if opt == "begin":
                a.button(d, (tx, y + 4, tx + 120, y + 21), "Wake up", sel, focused, i)
                break
            if sel:
                d.rectangle(rbox, fill=B if focused else Wt, outline=B)
            fill = Wt if (sel and focused) else B
            d.text((tx + 4, y + 2), k, font=F12B, fill=fill)
            if opt == "patch":
                pt = patch_tile(self.patch)
                img.paste(pt if not (sel and focused) else pt.point(lambda v: 255 - v), (tx + 52, y + 1))
                d.text((tx + 72, y + 2), v, font=F12, fill=fill)
            else:
                d.text((tx + 52, y + 2), v[: (x1 - tx - 56) // CELL_W], font=F12, fill=fill)
            a.hit(rbox, i)
            y += 21
        para(d, x0, y0 + size + 8, x1, y1, "Same friends, same lines, same deck either way. Your name and "
                                           "patch go on the class photo.")

    def compact(self):
        opt = self.ROWS[self.sel]
        k, v = self.label(opt)
        return ("sl", f"art/player_{self.face}.png"), [f"< {k}: {v} >", "Who are you?",
                                                        "Enter changes it. Type a name."]


# ============================================================================================================
class MapScreen(Screen):
    """Where you are: the board, the way on, what's here."""

    kind = "sl-map"

    @property
    def camp(self):
        return camp_of(self.app)

    @property
    def title(self):
        return self.camp.story.maps[self.camp.map]["title"]

    def options(self):
        c = self.camp
        opts = []
        eid = c.story.event_at(c.loc)
        if eid and c.state(eid) == "open":             # what's waiting comes first; what's done, after the roads
            opts.append(("event", eid))
        if c.loc == SL.Campaign.CAMP and "radio" in c.flags:
            opts.append(("friends",))
        for there, miss in c.exits():
            opts.append(("go", there, tuple(miss)))
        if eid and c.state(eid) != "open":
            opts.append(("event", eid))
        if c.can_warp():
            opts.append(("camp",))
        opts.append(("menu",))
        return opts

    def chip(self, opt):
        c = self.camp
        k = opt[0]
        if k == "event":
            ev = c.story.events[opt[1]]
            st = c.state(opt[1])
            duel = "deck" in ev
            return {"open": "DUEL" if duel else "LOOK", "cleared": "REMATCH" if duel else "AGAIN",
                    "locked": "WAIT"}[st]
        if k == "go":
            there = opt[1]
            if there[0] != c.map:
                return c.story.maps[there[0]]["title"]
            return c.story.label(there)
        return {"friends": "FRIENDS", "camp": "CAMP", "menu": "MENU"}[k]

    def describe(self, opt):
        c = self.camp
        st = c.story
        k = opt[0]
        if k == "event":
            eid = opt[1]
            ev = st.events[eid]
            s = c.state(eid)
            if s == "locked":
                return f"{ev['name']}. Not yet: " + ", ".join(st.flag_name(f) for f in c.missing(eid)) + "."
            if "deck" in ev:
                if s == "cleared":
                    return f"{ev['name']} again. Win a card off them."
                return f"{ev['name']}, {ev['role']}. Talk, look them over, or deal."
            return ev["name"] + ("." if s == "open" else " (again).")
        if k == "go":
            there, miss = opt[1], opt[2]
            name = st.label(there) if there[0] == c.map else st.maps[there[0]]["title"]
            if miss:
                return f"{name}: " + ", ".join(st.flag_name(f) for f in miss) + " first."
            if there[0] != c.map:
                m = st.maps[there[0]]
                return f"Take the path to {m['title']}" + (f", {m['controller']}'s ground." if there[0] in
                                                            SL.INTRO else ".")
            eid = st.event_at(there)
            out = f"Go to {name}"
            if eid:
                s = c.state(eid)
                out += {"open": f": {st.events[eid]['name']} waits.", "cleared": " (done).",
                        "locked": "."}[s]
            return out + ("" if eid else ".")
        if k == "friends":
            got = c.friends()
            return ("At the fire: " + ", ".join(SL.FRIEND_NAME[f] for f in got) + ".") if got else \
                "The fire's yours alone, for now."
        if k == "camp":
            return "Walk back to the Lunch Tin Camp."
        return "Notebook, photo, deck, lens, save."

    def select(self, opt):
        a = self.app
        c = self.camp
        k = opt[0]
        if k == "event":
            a.push(EventScreen(a, opt[1]))
        elif k == "friends":
            a.push(CampScreen(a))
        elif k == "go":
            if opt[2]:
                a.shell.say(_wrap("Not yet: " + ", ".join(c.story.flag_name(f) for f in opt[2]), 22)[:3], 6)
                return
            c.go(opt[1])
            self.sel = 0
            arrive(a)
        elif k == "camp":
            c.travel(SL.Campaign.CAMP)
            self.sel = 0
            arrive(a)
        else:
            a.push(MenuScreen(a))

    def back(self):
        self.app.push(MenuScreen(self.app))
        return True

    def hint(self):
        return "enter: go  esc: notebook"

    def draw(self, img, d, box, focused, wide):
        a = self.app
        c = self.camp
        x0, y0, x1, y1 = box
        w, h = x1 - x0, y1 - y0
        opts = self.options()
        sel = min(self.sel, len(opts) - 1)
        roomy = w >= 600 and h >= 280
        crop = (0, 0, 400, 300) if (roomy and h >= 300) else CROP
        im = map_image(c.map).crop(crop)
        mx = x0 if roomy else x0 + max(0, (w - im.width) // 2)
        my = y0
        img.paste(im, (mx, my))
        ox, oy = mx - crop[0], my - crop[1]
        nodes = c.story.maps[c.map]["nodes"]
        for n, v in nodes.items():                     # a tick by everything done here
            e = v.get("event")
            if e and c.cleared(e):
                tx, ty = ox + v["xy"][0] + 9, oy + v["xy"][1] - 15
                d.line([tx, ty + 3, tx + 2, ty + 5, tx + 6, ty], fill=B, width=2)
        hx, hy = nodes[c.loc[1]]["xy"]
        hx, hy = hx + ox, hy + oy
        d.ellipse([hx - 13, hy - 13, hx + 13, hy + 13], outline=B, width=2)
        d.ellipse([hx - 16, hy - 16, hx + 16, hy + 16], outline=B)
        for i, opt in enumerate(opts):
            if opt[0] == "go" and opt[1][0] == c.map:
                nx, ny = nodes[opt[1][1]]["xy"]
                nx, ny = nx + ox, ny + oy
                a.hit((nx - 11, ny - 11, nx + 11, ny + 11), i)
                if i == sel and focused:
                    d.ellipse([nx - 10, ny - 10, nx + 10, ny + 10], fill=B)
                    d.text((nx, ny - 6), str(c.story.number(opt[1])), font=F12B, fill=Wt, anchor="ma")
                    ly = ny - 28 if ny - 28 > my + 2 else ny + 13
                    gfx.tag(d, (max(mx + 40, min(mx + im.width - 40, nx)), ly), c.story.label(opt[1]), F12B,
                            inverse=True)
        here = f"HERE: {c.story.label(c.loc)}"
        if roomy:
            lx = mx + im.width + 8
            bold_text(d, (lx, y0), here[: (x1 - lx) // CELL_W])
            items = [(self.chip(o), "x" if (o[0] == "go" and o[2]) else "", i) for i, o in enumerate(opts)]
            rows = max(1, (y1 - y0 - 40) // 16)
            start = max(0, sel - rows + 1)
            a.menu(d, lx, y0 + 18, x1, items[start:start + rows], focused, row=16)
            ty = my + im.height + 4
            ty = para(d, x0, ty, mx + im.width, y1 - 14, "> " + self.describe(opts[sel]), font=F12B)
            d.text((x0, y1 - 13), c.objective()[: w // CELL_W], font=F12, fill=B)
            return
        # the narrow layout: chips under the board, then what the chosen one does, then the objective
        cy = my + im.height + 1
        chips = []
        for i, o in enumerate(opts):
            t = self.chip(o)
            chips.append((t, int(d.textlength(t, font=F12B)) + 10, i))
        total = sum(cw + 4 for _, cw, _ in chips)
        start = 0
        if total > w:                                 # slide along to keep the chosen one in view
            acc = sum(cw + 4 for _, cw, i in chips if i < sel)
            start = max(0, min(acc - w // 3, total - w))
        x = x0 - start
        for t, cw, i in chips:
            cbox = (x, cy, x + cw, cy + 13)
            if x + cw >= x0 and x <= x1:
                o = opts[i]
                locked = o[0] == "go" and o[2]
                if i == sel:
                    d.rectangle(cbox, fill=B if focused else Wt, outline=B)
                    d.text((x + 5, cy), t, font=F12B, fill=Wt if focused else B)
                else:
                    d.rectangle(cbox, outline=B)
                    if locked:
                        gfx.checker(img, (x + 1, cy + 11, x + cw, cy + 13))
                    d.text((x + 5, cy), t, font=F12, fill=B)
                a.hit((max(x0, cbox[0]), cbox[1], min(x1, cbox[2]), cbox[3]), i)
            x += cw + 4
        d.text((x0, cy + 14), ("> " + self.describe(opts[sel]))[: w // CELL_W], font=F12B, fill=B)
        d.text((x0, cy + 27), (here + "  |  " + c.objective())[: w // CELL_W], font=F12, fill=B)

    def compact(self):
        c = self.camp
        opts = self.options()
        o = opts[min(self.sel, len(opts) - 1)]
        pic = None
        if o[0] == "event":
            pic = event_face(c, o[1])
        return pic, [f"< {self.chip(o)} > {self.sel + 1}/{len(opts)}", self.describe(o),
                     f"Here: {c.story.label(c.loc)}, {self.title}", c.objective()]


def event_face(c, eid):
    ev = c.story.events[eid]
    if ev.get("art"):
        if ev["art"] == "art/ending.png" and not c.cleared("ending"):
            return ("sl", "art/place_tower.png")
        return ("sl", ev["art"])
    if "deck" in ev:
        return ("cards", ev["deck"][0])
    if eid == "assemble_chart":
        return ("sl", portrait(c.data["player"]))
    return None


# ============================================================================================================
class EventScreen(Screen):
    """Somebody (or something) here: talk, look them over, deal. Or a scene to confirm."""

    kind = "sl-event"

    def __init__(self, app, eid):
        super().__init__(app)
        self.eid = eid

    @property
    def camp(self):
        return camp_of(self.app)

    @property
    def ev(self):
        return self.camp.story.events[self.eid]

    @property
    def title(self):
        return self.ev["name"]

    def options(self):
        c = self.camp
        st = c.state(self.eid)
        if "deck" not in self.ev:
            return (["scene"] if st != "locked" else []) + ["leave"]
        if st == "locked":
            return ["talk", "inspect", "leave"]
        saved = c.data.get("duel")
        return ["talk", "inspect", "resume" if saved and saved.get("event") == self.eid else "duel", "leave"]

    def label(self, opt):
        st = self.camp.state(self.eid)
        if opt == "scene":
            if self.eid == "ending" and st == "open":
                return "Send"
            return {"open": "Do it", "cleared": "Again"}.get(st, "Look")
        if opt == "duel":
            return "Rematch" if st == "cleared" else "Duel"
        return {"talk": "Talk", "inspect": "Inspect", "leave": "Leave", "resume": "Resume"}[opt]

    def select(self, opt):
        a = self.app
        c = self.camp
        if opt == "leave":
            return a.pop()
        if opt == "talk":
            a.push(SceneScreen(a, self.talk_pages(), seen="talk:" + self.eid))
        elif opt == "inspect":
            a.push(RosterScreen(a, self.eid))
        elif opt == "resume":
            saved = c.saved_duel()
            if saved:
                eid, mode, duel = saved
                s = CampaignSession(a, eid, mode, duel)
                a.push(DuelScreen(a, s))
                if duel.over:
                    s.after_duel(a.top)
        elif opt == "duel":
            mode = None
            con = c.data.get("contract")
            if c.state(self.eid) == "cleared" and con and con.get("event") == self.eid:
                mode = "contract"
            duel = c.start_duel(self.eid, mode)
            a.push(DuelScreen(a, CampaignSession(a, self.eid, c.data["duel"]["mode"], duel)))
        elif opt == "scene":
            if self.eid == "ending" and c.state("ending") == "open":
                a.push(AskScreen(a, "Send both signals?", "Six short flashes for the teacher. One long note for "
                                                         "Sounder's pod. There's no taking it back.",
                                 "Send them", lambda: self.confirm()))
            else:
                self.confirm()

    def confirm(self):
        a = self.app
        c = self.camp
        first = c.confirm(self.eid)
        a.pop()
        a.push(SceneScreen(a, scene_pages(a, self.eid), seen="scene:" + self.eid if first else None,
                           done=lambda: flow(a)))

    def talk_pages(self):
        c = self.camp
        ev = self.ev
        face = event_face(c, self.eid)
        line = ev.get("opening_line")
        if self.eid == "first_duel":
            line = "Fare. One passenger, one fare. You're wet, so you're a passenger. Pay in cards."
        pages = [{"pic": face, "who": ev["name"], "text": ('"' + clean(line) + '"') if line else
                  "It doesn't talk. It waits for you to deal."}]
        g = c.guide(self.eid)
        if g and "tactic" in ev:
            pages.append({"pic": ("sl", f"art/friend_{g}.png"), "who": SL.FRIEND_NAME[g],
                          "text": "Watch it: " + clean(ev["tactic"])})
        if self.eid == "first_duel":
            pages.append({"pic": ("sl", "art/ghostie.png"), "who": "Ghostie",
                          "text": "Five cards in the tin. Strike hits for your card's attack. Swapping a card out "
                                  "fires its Echo. The gull's next move shows before you pick yours. Lose, and "
                                  "you just try again."})
        return pages

    def hint(self):
        return "enter: pick  esc: leave"

    def draw(self, img, d, box, focused, wide):
        a = self.app
        c = self.camp
        ev = self.ev
        x0, y0, x1, y1 = box
        face = event_face(c, self.eid)
        size = 144 if y1 - y0 >= 190 else 96
        tx = x0
        if face is not None:
            tile = story_art(face[1], size) if face[0] == "sl" else card_art(face[1], 96)
            a.pic(img, d, tile, x0 + 1, y0 + 1, face)
            tx = x0 + tile.width + 10
        bold_text(d, (tx, y0), ev["name"].upper()[: (x1 - tx) // 7])
        role = ev["role"]
        m = c.story.at[self.eid][0]
        heat = c.heat(self.eid) if "deck" in ev else 0
        d.text((tx, y0 + 15), (f"{role} - {c.story.maps[m]['title']}" + (f" - +{heat} HP" if heat else ""))
               [: (x1 - tx) // CELL_W], font=F12, fill=B)
        st = c.state(self.eid)
        y = y0 + 33
        if st == "locked":
            y = para(d, tx, y, x1, y1 - 24, "Not yet: " + ", ".join(c.story.flag_name(f) for f in c.missing(
                self.eid)) + ".", font=F12B)
        if "deck" in ev:
            line = ev.get("opening_line") or ""
            if line and c.seen("talk:" + self.eid):
                y = para(d, tx, y, x1, y + 3 * LINE, '"' + clean(line) + '"') + 3
            if st == "open":
                reg = C.registry()
                y = para(d, tx, y, x1, y1 - 24, f"First win: {reg[ev['first_win_card']].name}, plus a card "
                                                f"of your choice.") + 3
            elif st == "cleared":
                con = c.data.get("contract")
                if con and con.get("event") == self.eid:
                    prize = C.registry()[con["cid"]].name
                    y = para(d, tx, y, x1, y1 - 24, f"Binder contract: win to claim {prize}.", font=F12B) + 3
                else:
                    prize = C.registry()[c.rematch_card(self.eid)].name
                    y = para(d, tx, y, x1, y1 - 24, f"Cleared. A rematch pays one of their cards: {prize}.") + 3
            x = tx
            for cid in ev["deck"]:
                if x + 26 > x1 or y + 26 > y1 - 22:
                    break
                a.pic(img, d, card_art(cid, 24), x + 1, y + 1, ("cards", cid))
                x += 28
        else:
            para(d, tx, y, x1, y1 - 24, clean(ev["text"]) if st == "cleared" else self.scene_tease())
        a.buttons(d, x0, y1 - 18, x1, [(self.label(o), i) for i, o in enumerate(self.options())], focused)

    def scene_tease(self):
        return {"assemble_chart": "The class photo, face down on the table. Five field notes beside it.",
                "ignite": "Seven seats of glass in the lantern housing. Your patch on your jacket.",
                "ending": "The beam cradle. Two signals: one for the teacher, one for the pod."}.get(
            self.eid, "Something left here for you, face down.")

    def compact(self):
        c = self.camp
        ev = self.ev
        o = self.options()[self.sel]
        return event_face(c, self.eid), [f"< {self.label(o)} > {ev['name']}", f"{ev['role']}",
                                          clean(ev.get("opening_line") or ev["text"])]


class RosterScreen(Screen):
    """A rival looked over: the cards they'll play in order, their habit, what they pay."""

    kind = "sl-roster"

    def __init__(self, app, eid):
        super().__init__(app)
        self.eid = eid
        self.title = camp_of(app).story.events[eid]["name"]

    def options(self):
        return ["back"]

    def lines(self):
        c = camp_of(self.app)
        ev = c.story.events[self.eid]
        reg = C.registry()
        g = c.guide(self.eid)
        out = []
        if "tactic" in ev:
            out.append((SL.FRIEND_NAME[g].upper() + ": " if g else "HABIT: ") + clean(ev["tactic"]))
        lo, hi = ev.get("choice_band", [0, -1])
        groups = []
        for cid in range(lo, hi + 1):
            if cid in reg and reg[cid].group not in groups:
                groups.append(reg[cid].group)
        heat = c.heat(self.eid)
        if heat:
            out.append(f"HEAT: every card of theirs has +{heat} HP.")
        out.append(f"First win: {reg[ev['first_win_card']].name}, and a pick from " + " / ".join(groups[:2]) + ".")
        out.append("Rematches pay one of their cards. A loss costs nothing.")
        return out

    def draw(self, img, d, box, focused, wide):
        a = self.app
        c = camp_of(a)
        ev = c.story.events[self.eid]
        x0, y0, x1, y1 = box
        bold_text(d, (x0, y0), ev["name"].upper() + "'S HAND")
        reg = C.registry()
        n = len(ev["deck"])
        size = 48 if (x1 - x0) >= n * 74 else 32
        cw = max(size + 8, (x1 - x0) // max(1, n))
        for k, cid in enumerate(ev["deck"]):
            cx = x0 + k * cw
            a.pic(img, d, card_art(cid, size), cx + 1, y0 + 19, ("cards", cid))
            c_ = reg[cid]
            d.text((cx, y0 + 22 + size), c_.name[: cw // CELL_W], font=F12, fill=B)
            d.text((cx, y0 + 35 + size), f"{c_.attack}/{c_.health + c.heat(self.eid)} {c_.echo}"[: cw // CELL_W],
                   font=F12, fill=B)
            if k == 0:
                gfx.tag(d, (cx + 2, y0 + 20), "LEADS", F12B, anchor="la", inverse=True)
        y = y0 + 52 + size
        for t in self.lines():
            y = para(d, x0, y, x1, y1 - 20, t) + 2
        a.buttons(d, x0, y1 - 18, x1, [("Back", 0)], focused)

    def compact(self):
        c = camp_of(self.app)
        ev = c.story.events[self.eid]
        reg = C.registry()
        return ("cards", ev["deck"][0]), [ev["name"], " > ".join(reg[x].name for x in ev["deck"])] + self.lines()


# ============================================================================================================
class CampaignSession:
    """A campaign duel, as the town's DuelScreen wants it, saved into the story's save after every move."""

    online = False
    flee = "Flee"

    def __init__(self, app, eid, mode, duel):
        self.app = app
        self.camp = camp_of(app)
        self.eid, self.mode, self.duel = eid, mode, duel
        self.ev = self.camp.story.events[eid]
        self.objective_done = False
        self.outcome = None

    @property
    def me(self):
        return self.duel.player

    @property
    def foe(self):
        return self.duel.enemy

    @property
    def last(self):
        d = self.duel
        if self.duel.policy == "lesson" and not d.over:
            if d.turn == 0:
                return "Ghostie: STRIKE hits for your card's ATK. A swap fires the leaving card's Echo."
            if d.intent.get("kind") == "swap":
                e = d.enemy.echo(d.enemy.active)
                return f"{d.last} Ghostie: the gull's swapping. Its {e} goes off as it leaves."
        return d.last

    @property
    def over(self):
        return self.duel.over

    @property
    def won(self):
        return bool(self.duel.result)

    @property
    def my_turn(self):
        return not self.duel.over

    @property
    def busy(self):
        return False

    def intent(self):
        m = self.duel.intent
        if m.get("kind") == "swap" and m.get("slot") in self.foe.reserve:
            return "Swap to " + self.foe.name(m["slot"])
        return self.duel.intent_text()

    def foe_name(self):
        return self.ev["name"]

    @property
    def prefer(self):
        return self.duel.player.prefer

    def set_prefer(self, p):
        self.duel.player.set_prefer(p)
        self.save()

    def act(self, action):
        self.duel.act(action)
        self.camp.stall(self.duel)
        self.save()

    def forfeit(self):
        self.duel.forfeit()
        self.save()

    def save(self):
        self.camp.keep_duel(self.duel)

    def finish(self):
        if self.outcome is None:
            self.outcome = self.camp.finish_duel(self.duel) or {"won": self.won, "event": self.eid,
                                                                 "mode": self.mode, "card": None, "draft": None}
        return self.outcome

    def after_duel(self, duel_screen):
        a = self.app
        self.finish()
        if a.top is duel_screen:
            a.pop()
        a.push(AfterDuelScreen(a, self))

    def leave(self, opt):
        a = self.app
        if opt == "save":
            self.save()
        else:                                        # flee: no payout, nothing lost
            self.duel.forfeit()
            self.save()
            self.finish()
        to_map(a)


class AfterDuelScreen(Screen):
    kind = "sl-after"

    def __init__(self, app, session):
        super().__init__(app)
        self.s = session
        self.title = session.ev["name"]

    def options(self):
        if self.s.won:
            return ["ok"]
        return ["retry", "deck", "camp", "stay"]

    LABELS = {"ok": "Continue", "retry": "Retry", "deck": "Deck", "camp": "Camp", "stay": "Stay"}

    def select(self, opt):
        a = self.app
        c = camp_of(a)
        if opt == "ok":
            to_map(a)
        elif opt == "retry":
            duel = c.start_duel(self.s.eid, self.s.mode if self.s.mode != "first" else None)
            a.pop()
            a.push(DuelScreen(a, CampaignSession(a, self.s.eid, c.data["duel"]["mode"], duel)))
        elif opt == "deck":
            a.push(story_deck(a))
        elif opt == "camp":
            if c.can_warp():
                c.travel(SL.Campaign.CAMP)
            to_map(a)
        else:
            to_map(a)

    def back(self):
        self.select("ok" if self.s.won else "stay")
        return True

    def lines(self):
        o = self.s.outcome or {}
        c = camp_of(self.app)
        reg = C.registry()
        ev = self.s.ev
        if not self.s.won:
            if self.s.duel.forfeited:
                return ["You got away. Nothing gained, nothing lost."]
            return [self.s.duel.last, "Nothing lost: friends, cards and progress are safe. Try again, change "
                                      "the deck, or walk away."]
        out = [self.s.duel.last]
        card = o.get("card")
        if o.get("mode") == "first":
            out.append(clean(ev["text"]))
            if card:
                spare = len(c.col.owned(card[0])) > 1
                out.append(f"They surrender {reg[card[0]].name}" + (" (a spare to trade)." if spare else "."))
        elif card:
            what = "Contract kept" if o.get("mode") == "contract" else "Rematch prize"
            out.append(f"{what}: {reg[card[0]].name}.")
        return out

    def draw(self, img, d, box, focused, wide):
        a = self.app
        x0, y0, x1, y1 = box
        mid = (x0 + x1) // 2
        head = "YOU WON!" if self.s.won else ("YOU FLED" if self.s.duel.forfeited else "THEY WIN")
        gfx.big_text(img, (mid, y0 + 2), head, scale=2)
        o = self.s.outcome or {}
        y = y0 + 40
        if self.s.won and o.get("card"):
            cid = o["card"][0]
            a.pic(img, d, card_art(cid, 96), mid - 48, y + 1, ("cards", cid))
            y += 102
        cols = (x1 - x0) // CELL_W
        for ln in [w for t in self.lines() for w in _wrap(t, cols)][: max(1, (y1 - 22 - y) // LINE)]:
            d.text((x0, y), ln, font=F12, fill=B)
            y += LINE
        a.buttons(d, x0, y1 - 18, x1, [(self.LABELS[o_], i) for i, o_ in enumerate(self.options())], focused)

    def compact(self):
        o = self.s.outcome or {}
        pic = ("cards", o["card"][0]) if (self.s.won and o.get("card")) else None
        head = "You won!" if self.s.won else "They win"
        return pic, [f"{head} > {self.LABELS[self.options()[self.sel]]}"] + self.lines()


class DraftScreen(Screen):
    """Pick one card for the binder. The offer is saved before it's shown, so
    it's the same three after a restart."""

    kind = "sl-draft"
    title = "Pick a card"

    def options(self):
        p = camp_of(self.app).pending
        return list(p["cids"]) if p else ["ok"]

    def select(self, opt):
        a = self.app
        c = camp_of(a)
        if opt == "ok":
            a.pop()
            return flow(a)
        c.pick(opt)
        a.pop()
        flow(a)

    def back(self):
        return True                         # a pick is owed; it stays on the table

    def hint(self):
        return "enter: take it"

    def draw(self, img, d, box, focused, wide):
        a = self.app
        c = camp_of(a)
        p = c.pending
        x0, y0, x1, y1 = box
        if not p:
            a.buttons(d, x0, y1 - 18, x1, [("OK", 0)], focused)
            return
        ev = c.story.events[p["event"]]
        bold_text(d, (x0, y0), "PICK ONE FOR THE BINDER")
        d.text((x1, y0), ev["name"], font=F12, fill=B, anchor="ra")
        reg = C.registry()
        n = len(p["cids"])
        size = 96 if (x1 - x0) >= n * 110 and (y1 - y0) >= 170 else 48
        cw = (x1 - x0) // max(1, n)
        sel = min(self.sel, n - 1)
        for k, cid in enumerate(p["cids"]):
            cx = x0 + k * cw + (cw - size) // 2
            a.pic(img, d, card_art(cid, size), cx, y0 + 20, ("cards", cid))
            if k == sel:
                d.rectangle([cx - 4, y0 + 16, cx + size + 3, y0 + 23 + size], outline=B, width=2 if focused else 1)
            a.hit((cx - 4, y0 + 16, cx + size + 3, y0 + 23 + size), k)
            name = reg[cid].name
            d.text((x0 + k * cw + cw // 2, y0 + 26 + size), name[: cw // CELL_W], font=F12B if k == sel else F12,
                   fill=B, anchor="ma")
        c_ = reg[p["cids"][sel]]
        y = y0 + 42 + size
        ab = f"  {C.ABILITY_NAME.get(c_.ability, '')}" if c_.ability else ""
        law = f"  {c_.ordinance} x{c_.seals}" if c_.ordinance else ""
        d.text((x0, y), f"{c_.attack} ATK  {c_.health} HP  {c_.echo}{law}{ab}"[: (x1 - x0) // CELL_W], font=F12B,
               fill=B)
        d.text((x0, y + LINE), (c_.group + ("  (new to you)" if not c.col.owned(c_.id) else ""))[
                               : (x1 - x0) // CELL_W], font=F12, fill=B)

    def compact(self):
        c = camp_of(self.app)
        p = c.pending
        if not p:
            return None, ["Nothing to pick."]
        cid = p["cids"][min(self.sel, len(p["cids"]) - 1)]
        c_ = C.registry()[cid]
        return ("cards", cid), [f"< {c_.name} > {self.sel + 1}/{len(p['cids'])}", "Pick one for the binder",
                                f"{c_.attack} ATK {c_.health} HP {c_.echo}", c_.group]


class WarpScreen(Screen):
    """After a rescue: walk back to camp together, or stay out here."""

    kind = "sl-warp"

    def __init__(self, app, friend):
        super().__init__(app)
        self.friend = friend
        self.title = SL.FRIEND_NAME.get(friend, "Camp")

    def options(self):
        return ["camp", "stay"]

    def select(self, opt):
        a = self.app
        c = camp_of(a)
        a.pop()
        if opt == "camp" and c.can_warp():
            c.travel(SL.Campaign.CAMP)
        to_map(a)

    def back(self):
        self.select("stay")
        return True

    def draw(self, img, d, box, focused, wide):
        a = self.app
        x0, y0, x1, y1 = box
        rel = f"art/friend_{self.friend}.png"
        a.pic(img, d, story_art(rel, 96), x0 + 1, y0 + 1, ("sl", rel))
        para(d, x0 + 108, y0, x1, y0 + 90, "\"Camp's that way. Want to walk back together?\"")
        a.buttons(d, x0, y1 - 18, x1, [("Back to camp", 0), ("Stay here", 1)], focused)

    def compact(self):
        return ("sl", f"art/friend_{self.friend}.png"), [
            "> " + ("Back to camp" if self.sel == 0 else "Stay here"), f"{self.title}: walk back together?"]


# ============================================================================================================
def story_deck(app):
    scr = DeckScreen(app, holder=camp_of(app))
    scr.title = "Story deck"
    return scr


class MenuScreen(Screen):
    title = "Notebook"
    kind = "sl-menu"

    def options(self):
        c = camp_of(self.app)
        opts = ["photo", "deck", "chart"]
        if "chart" in c.flags:
            opts.append("lens")
        if c.loc == SL.Campaign.CAMP and "radio" in c.flags:
            opts.append("friends")
        return opts + ["rules", "quit", "back"]

    LABELS = {"photo": "Class photo", "deck": "Story deck", "chart": "Island chart", "lens": "Lantern housing",
              "friends": "Friends at camp", "rules": "How to play", "quit": "Save & quit", "back": "Back"}

    def right(self, opt):
        c = camp_of(self.app)
        if opt == "photo":
            return f"{len(c.friends())}/5"
        if opt == "deck":
            return f"{len(c.deck())}/5"
        if opt == "lens":
            return f"{len(c.lenses())}/7"
        return ""

    def select(self, opt):
        a = self.app
        if opt == "photo":
            a.push(PhotoScreen(a))
        elif opt == "deck":
            a.push(story_deck(a))
        elif opt == "chart":
            a.push(ChartScreen(a))
        elif opt == "lens":
            a.push(LensScreen(a))
        elif opt == "friends":
            a.push(CampScreen(a))
        elif opt == "rules":
            from .deadair import RulesScreen
            a.push(RulesScreen(a))
        elif opt == "quit":
            camp_of(a).save()
            while len(a.stack) > 1 and not isinstance(a.top, TitleScreen):
                a.stack.pop()
            if not isinstance(a.top, TitleScreen):
                a.push(TitleScreen(a))
        else:
            a.pop()

    def draw(self, img, d, box, focused, wide):
        a = self.app
        c = camp_of(a)
        x0, y0, x1, y1 = box
        bold_text(d, (x0, y0), "NOTEBOOK")
        y = para(d, x0, y0 + 16, x1, y0 + 44, c.objective(), font=F12B)
        items = [(self.LABELS[o], self.right(o), i) for i, o in enumerate(self.options())]
        size = 96 if x1 - x0 >= 340 else 0
        a.menu(d, x0, y + 4, x1 - size - 10, items, focused, row=min(17, (y1 - y - 4) // max(1, len(items))))
        if size:
            rel = portrait(c.data["player"])
            a.pic(img, d, story_art(rel, size), x1 - size - 1, y + 5, ("sl", rel))

    def compact(self):
        c = camp_of(self.app)
        o = self.options()[self.sel]
        return None, [f"< {self.LABELS[o]} > {self.right(o)}", c.objective()]


class PhotoScreen(Screen):
    title = "Class photo"
    kind = "sl-photo"

    def draw(self, img, d, box, focused, wide):
        a = self.app
        c = camp_of(a)
        x0, y0, x1, y1 = box
        draw_photo(a, img, d, (x0, y0, x1, y1 - 30), c)
        d.text((x0, y1 - 26), f"Signed out: {len(c.friends())}/5", font=F12B, fill=B)
        a.buttons(d, x1 - 80, y1 - 18, x1, [("Back", 0)], focused)

    def compact(self):
        c = camp_of(self.app)
        return ("sl", portrait(c.data["player"])), [
            "Class photo", c.data["player"]["name"] + ", and: " + (", ".join(SL.FRIEND_NAME[f] for f in c.friends())
                                                                   or "five empty corners")]


class LensScreen(Screen):
    title = "Lantern housing"
    kind = "sl-lens"

    def draw(self, img, d, box, focused, wide):
        a = self.app
        c = camp_of(a)
        x0, y0, x1, y1 = box
        bold_text(d, (x0, y0), f"SEVEN SEATS  {len(c.lenses())}/7")
        draw_lens(d, (x0, y0 + 20, x1, y0 + 140), c)
        y = y0 + 20 + 30 * ((7 + 3) // 4 if x1 - x0 >= 300 else 4) + 4
        for t in self.hints()[:4]:
            y = para(d, x0, y, x1, y1 - 20, t)
        a.buttons(d, x1 - 80, y1 - 18, x1, [("Back", 0)], focused)

    def hints(self):
        c = camp_of(self.app)
        have = set(c.lenses())
        out = []
        dev = "dev" in c.friends()
        for k, name in SL.LENSES:
            if k in have:
                continue
            where = c.lens_where(k)
            if dev and where:
                out.append(f"{name}: {c.story.maps[where[0]]['title']}, {c.story.label(where)}.")
            else:
                out.append(f"{name}: somewhere on the island.")
        return out

    def compact(self):
        c = camp_of(self.app)
        return None, [f"Lantern housing {len(c.lenses())}/7"] + self.hints()


class ChartScreen(Screen):
    """The overview: the island from camp; after the beam, the dream too."""

    title = "Chart"
    kind = "sl-chart"

    def __init__(self, app):
        super().__init__(app)
        self.which = "overview_dream" if (camp_of(app).beam() and camp_of(app).story.realm(
            camp_of(app).map) == "dream") else "overview_island"

    def options(self):
        return ["flip", "back"] if camp_of(self.app).beam() else ["back"]

    def select(self, opt):
        if opt == "flip":
            self.which = "overview_island" if self.which == "overview_dream" else "overview_dream"
        else:
            self.app.pop()

    def draw(self, img, d, box, focused, wide):
        a = self.app
        x0, y0, x1, y1 = box
        im = fit_image(map_image(self.which), x1 - x0, y1 - y0 - 20)
        img.paste(im, (x0 + (x1 - x0 - im.width) // 2, y0))
        labels = [("Other chart", i) if o == "flip" else ("Back", i) for i, o in enumerate(self.options())]
        a.buttons(d, x0, y1 - 18, x1, labels, focused)

    def compact(self):
        c = camp_of(self.app)
        return None, ["Chart", "Camp: Attendance Cove. Districts: " + ", ".join(
            c.story.maps[m]["title"] for m in ("flats", "row", "bluff", "hall", "bench"))]


# ============================================================================================================
class CampScreen(Screen):
    """The friends you've signed out, each with something to offer at the fire."""

    title = "Lunch Tin Camp"
    kind = "sl-camp"

    def options(self):
        c = camp_of(self.app)
        return list(SL.FRIENDS) + (["contract"] if c.done else []) + ["back"]

    def right(self, opt):
        c = camp_of(self.app)
        if opt in SL.FRIENDS:
            return SL.SERVICE[opt] if opt in c.friends() else "not back yet"
        if opt == "contract":
            con = c.data.get("contract")
            return C.registry()[con["cid"]].name if con else "open"
        return ""

    def select(self, opt):
        a = self.app
        c = camp_of(a)
        if opt == "back":
            return a.pop()
        if opt == "contract":
            return a.push(ContractScreen(a))
        if opt not in c.friends():
            m = c.district_of(opt)
            a.shell.say([f"{SL.FRIEND_NAME[opt]}'s still out", f"at {c.story.maps[m]['title']}."], 6)
            return
        a.push({"nell": RoutesScreen, "milo": ReelScreen, "inez": RostersScreen, "dev": LensScreen,
                "luz": LuzScreen}[opt](a))

    def draw(self, img, d, box, focused, wide):
        a = self.app
        c = camp_of(a)
        x0, y0, x1, y1 = box
        bold_text(d, (x0, y0), "AT THE FIRE")
        items = []
        for i, o in enumerate(self.options()):
            label = SL.FRIEND_NAME.get(o, {"contract": "Binder contract", "back": "Back"}.get(o, o))
            items.append((label, self.right(o), i))
        a.menu(d, x0, y0 + 18, x0 + min(250, x1 - x0 - 110), items, focused)
        o = self.options()[min(self.sel, len(self.options()) - 1)]
        if o in SL.FRIENDS and o in c.friends():
            rel = f"art/friend_{o}.png"
            a.pic(img, d, story_art(rel, 96), x1 - 97, y0 + 18, ("sl", rel))

    def compact(self):
        o = self.options()[self.sel]
        pic = ("sl", f"art/friend_{o}.png") if o in camp_of(self.app).friends() else None
        return pic, [f"< {SL.FRIEND_NAME.get(o, o.title())} >", self.right(o)]


class ListScreen(Screen):
    """A plain list: (label, right-hand text, value) rows and what to do with a pick."""

    kind = "sl-list"
    empty = "Nothing yet."

    def rows(self):
        return []

    def options(self):
        return list(range(len(self.rows()))) + ["back"]

    def pick(self, value):
        pass

    def select(self, opt):
        if opt == "back":
            return self.app.pop()
        self.pick(self.rows()[opt][2])

    def draw(self, img, d, box, focused, wide):
        a = self.app
        x0, y0, x1, y1 = box
        bold_text(d, (x0, y0), self.title.upper())
        rows = self.rows()
        items = [(lb, rt, i) for i, (lb, rt, _) in enumerate(rows)] + [("Back", "", len(rows))]
        if not rows:
            d.text((x0, y0 + 18), self.empty, font=F12, fill=B)
        per = max(1, (y1 - y0 - 22) // 16)
        start = max(0, min(self.sel, len(items) - 1) - per + 1)
        a.menu(d, x0, y0 + (34 if not rows else 18), x1, items[start:start + per], focused, row=16)

    def compact(self):
        rows = self.rows()
        if self.sel >= len(rows):
            return None, ["< Back >", self.title]
        lb, rt, _ = rows[self.sel]
        return None, [f"< {lb} > {self.sel + 1}/{len(rows)}", rt, self.title]


class RoutesScreen(ListScreen):
    """Nell: every open route with something still waiting at the end of it."""

    title = "Nell's routes"
    empty = "Nell: \"Nothing out there's waiting on us.\""

    def rows(self):
        c = camp_of(self.app)
        out = []
        for loc in sorted(c.story.reachable(c.flags)):
            eid = c.story.event_at(loc)
            if eid and c.state(eid) == "open" and c.shown(loc) and loc != c.loc:
                out.append((c.story.events[eid]["name"], c.story.maps[loc[0]]["title"], loc))
        return out

    def pick(self, loc):
        a = self.app
        camp_of(a).travel(loc)
        to_map(a)
        arrive(a)


class ReelScreen(ListScreen):
    """Milo: the scenes you've seen, again."""

    title = "Milo's reel"
    empty = "Milo: \"Nothing on the reel yet.\""

    def rows(self):
        c = camp_of(self.app)
        out = []
        for key in c.data["seen"]:
            if key == "scene:intro":
                out.append(("Waking up", "the beach", key))
            elif key.startswith("after:") or key.startswith("scene:"):
                eid = key.split(":", 1)[1]
                if eid in c.story.events:
                    out.append((c.story.events[eid]["name"], key.split(":")[0], key))
        return out

    def pick(self, key):
        a = self.app
        if key == "scene:intro":
            pages = opening_pages(a)
        elif key.startswith("after:"):
            pages = aftermath_pages(a, key[6:])
        else:
            pages = scene_pages(a, key[6:])
        a.push(SceneScreen(a, pages))


class RostersScreen(ListScreen):
    """Inez: who's out there, on routes you can reach."""

    title = "Inez's rosters"

    def rows(self):
        c = camp_of(self.app)
        out = []
        reach = c.story.reachable(c.flags)
        for eid in c.story.duels():
            loc = c.story.at[eid]
            if loc in reach and c.shown(loc):
                st = c.state(eid)
                out.append((c.story.events[eid]["name"], {"open": "waiting", "cleared": "beaten",
                                                           "locked": "not yet"}[st], eid))
        return out

    def pick(self, eid):
        self.app.push(RosterScreen(self.app, eid))


class LuzScreen(ListScreen):
    """Luz: the deck, June's trade, the club's trades."""

    title = "Luz: deck & trades"

    def rows(self):
        a = self.app
        out = [("Story deck", f"{len(camp_of(a).deck())}/5", "deck")]
        if a.col.june_can_trade():
            out.append(("June's trade", "Moth for Low Tide", "june"))
        if a.club() is not None and (a.col.data.get("club") or {}).get("token"):
            out.append(("Club trades", "online", "club"))
        return out

    def pick(self, what):
        a = self.app
        if what == "deck":
            a.push(story_deck(a))
        elif what == "june":
            a.push(TradeScreen(a))
        else:
            from .deadair_club import TradesScreen
            a.push(TradesScreen(a))


class ContractScreen(Screen):
    """After the ending: name a card, name a boss, beat them for it."""

    title = "Binder contract"
    kind = "sl-contract"

    def __init__(self, app):
        super().__init__(app)
        self.cid = None

    def options(self):
        c = camp_of(self.app)
        if self.cid is None:
            return ["card", "back"]
        return [e for e in c.bosses() if c.cleared(e)] + ["card", "back"]

    def select(self, opt):
        a = self.app
        c = camp_of(a)
        if opt == "back":
            return a.pop()
        if opt == "card":
            return a.push(GroupsScreen(a, pick=self.named))
        if c.set_contract(self.cid, opt):
            a.shell.say([f"Beat {c.story.events[opt]['name']}", f"for {C.registry()[self.cid].name}."], 8)
            a.pop()

    def named(self, cid):
        if self.app.col.owned(cid):
            self.app.shell.say(["You've got that one.", "Name one you don't."], 6)
            return
        self.cid = cid
        self.sel = 0

    def draw(self, img, d, box, focused, wide):
        a = self.app
        c = camp_of(a)
        x0, y0, x1, y1 = box
        bold_text(d, (x0, y0), "BINDER CONTRACT")
        y = para(d, x0, y0 + 16, x1 - 60, y0 + 60, "Name any card you don't have. Beat a boss of your choosing in "
                                                  "a rematch, and they pay that card instead.")
        if self.cid is not None:
            a.pic(img, d, card_art(self.cid, 48), x1 - 49, y0 + 1, ("cards", self.cid))
        items = []
        for i, o in enumerate(self.options()):
            if o == "card":
                items.append(("Name a card" if self.cid is None else "Name another card",
                              C.registry()[self.cid].name if self.cid is not None else "", i))
            elif o == "back":
                items.append(("Back", "", i))
            else:
                items.append(("Beat " + c.story.events[o]["name"], c.story.events[o]["role"], i))
        per = max(1, (y1 - y - 6) // 16)
        start = max(0, min(self.sel, len(items) - 1) - per + 1)
        a.menu(d, x0, y + 4, x1, items[start:start + per], focused, row=16)

    def compact(self):
        c = camp_of(self.app)
        o = self.options()[self.sel]
        if o in ("card", "back"):
            return None, [f"< {'Name a card' if o == 'card' else 'Back'} >", "Binder contract"]
        return None, [f"< Beat {c.story.events[o]['name']} >", "for " + C.registry()[self.cid].name]


# ============================================================================================================
class SixthLightApp(DeadAirApp):
    """The campaign on its own, from Apps > Games."""

    title = "the sixth light"
    kind = "sixthlight"

    def __init__(self, shell, rng=None):
        super().__init__(shell, rng)
        self.camp = None
        self.stack = [TitleScreen(self)]

    def name(self):
        return self.top.title or "The Sixth Light"

