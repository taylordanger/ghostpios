"""Dead Air Trading Club, on the panel.

A hub, then: duels in town (Port Signal, Strange Signal and Midnight Court
rivals), the story (The Sixth Light, in sixth_light.py), your cards (by set and department, every print), your deck, packs to
tune in, the online club, a log, and the rules. The rules themselves are in
ghostink/club/engine.py; the classic terminal game is ghostink/dead_air.py.

Prev / Next (arrows, or GPIO buttons), Select (Enter), Back (Esc). At
400x300 and up the screens are laid out with big portraits; smaller panels get
one picture and a few lines per screen, with longer text on a second page.
"""

import copy
import json
import random
import textwrap
from pathlib import Path

from PIL import Image

from .. import dead_air as classic
from ..club import cards as C
from ..club import collection as COL
from ..club import engine as E
from ..club import prints as P
from ..club import rivals as R
from . import deck, gfx
from .appbase import App
from .gfx import B, CELL_W, F12, F12B, Wt, bold_text
from .widgets import Fetcher

ART_DIR = Path(classic.__file__).resolve().parent / "art" / "dead_air"
LINE = 13


# -- Port Signal's sprites (the town's June, Kit, Wren and their buildings) ------------------------------------
class Art:
    _atlas = None
    _sheets = {}
    _tiles = {}

    @classmethod
    def atlas(cls):
        if cls._atlas is None:
            cls._atlas = json.loads((ART_DIR / "atlas.json").read_text(encoding="utf-8"))
        return cls._atlas

    @classmethod
    def sheet(cls, name):
        if name not in cls._sheets:
            with Image.open(ART_DIR / f"{name}.png") as im:
                cls._sheets[name] = im.convert("1")
        return cls._sheets[name]

    @classmethod
    def index(cls, sheet, name):
        return cls.atlas()[sheet]["names"].index(name)

    @classmethod
    def tile(cls, sheet, index, size=None):
        info = cls.atlas()[sheet]
        cell, cols = info["cell"], info["columns"]
        size = size or cell
        key = (sheet, index, size)
        if key not in cls._tiles:
            col, row = index % cols, index // cols
            t = cls.sheet(sheet).crop((col * cell, row * cell, col * cell + cell, row * cell + cell))
            if size != cell:
                t = t.resize((size, size), Image.NEAREST)
            cls._tiles[key] = t
        return cls._tiles[key]


def card_art(card, size=96, pr="clear"):
    return P.render(card, pr, size)


def town_art(name, size=48):
    return Art.tile("port_signal", Art.index("port_signal", name), size)


def _wrap(text, cols):
    return textwrap.wrap(text, max(4, cols)) or [""]


def _fit(room, steps=(96, 48, 32, 24)):
    for s in steps:
        if s <= room:
            return s
    return steps[-1]


def save_path():
    return COL.home() / "duel.json"


# ============================================================================================================
class Screen:
    """One screen of the game. Options are what Prev/Next move between."""

    title = ""

    def __init__(self, app):
        self.app = app
        self.sel = 0

    def options(self):
        return ["back"]

    def select(self, opt):
        if opt == "back":
            self.app.pop()

    def back(self):
        self.app.pop()
        return True

    def key(self, ev):
        return False

    def hint(self):
        return "enter: pick  esc: back"

    def tick(self, now):
        return False

    def draw(self, img, d, box, focused, wide):
        pass

    def compact(self):
        """For small panels: (picture or None, [lines]) about the selected option."""
        return None, [self.title]


class DeadAirApp(App):
    title = "dead air"
    kind = "deadair"
    named = True
    dark = True

    def __init__(self, shell, rng=None):
        super().__init__(shell)
        self.rng = rng                      # tests pass one; otherwise each duel gets a fresh seed
        self.col = COL.collection()
        self.stack = [HubScreen(self)]
        self._hits = []
        self._origin = (0, 0)
        self.drawn = []                     # ("cards", id) / ("port_signal", i) of every picture last frame
        self.wide = True
        self.fetcher = Fetcher()            # the club's calls, off the shell's thread
        self._callbacks = {}
        self._n = 0

    # -- the online club ------------------------------------------------------------------------------------------
    def club(self):
        """A Club client for the configured club and your card, or None if there's no club set."""
        from ..club import online
        url = online.club_url(getattr(self.shell, "cfg", None))
        if not url:
            return None
        card = self.col.data.get("club") or {}
        token = card.get("token") if card.get("url") == url else None
        return online.Club(url, token)

    def bg(self, fn, done, *args):
        """Run fn(*args) in the background; done(result, error) back on the shell's thread."""
        self._n += 1
        self._callbacks[self._n] = done
        self.fetcher.run(self._n, fn, *args)

    # -- the stack ---------------------------------------------------------------------------------------------
    @property
    def top(self):
        return self.stack[-1]

    @property
    def screen(self):
        return getattr(self.top, "kind", type(self.top).__name__)

    def push(self, scr):
        self.stack.append(scr)

    def pop(self):
        if len(self.stack) > 1:
            self.stack.pop()
        else:
            self.finished = True

    def replace(self, scr):
        self.stack[-1] = scr

    def home(self):
        del self.stack[1:]

    def name(self):
        return self.top.title or "Dead Air"

    @property
    def esc_closes(self):
        return len(self.stack) == 1

    def hint(self):
        return self.top.hint()

    # -- input --------------------------------------------------------------------------------------------------
    @property
    def sel(self):
        return self.top.sel

    @sel.setter
    def sel(self, v):
        self.top.sel = v

    def options(self):
        return self.top.options()

    def select(self):
        opts = self.options()
        if opts:
            self.top.sel = min(self.top.sel, len(opts) - 1)
            self.top.select(opts[self.top.sel])

    def key(self, ev):
        if self.top.key(ev):
            return True
        n = max(1, len(self.options()))
        if ev.name in ("up", "left"):
            self.top.sel = (self.top.sel - 1) % n
        elif ev.name in ("down", "right", "tab"):
            self.top.sel = (self.top.sel + 1) % n
        elif ev.name in ("enter", "space"):
            self.select()
        elif ev.name in ("esc", "backspace"):
            if len(self.stack) == 1:
                return False
            return self.top.back()
        else:
            return False
        return True

    def mouse(self, kind, x, y, button=""):
        if kind != "down" or button != "left":
            return False
        for (bx0, by0, bx1, by1), i in self._hits:
            if bx0 <= x <= bx1 and by0 <= y <= by1:
                if i == self.top.sel:
                    self.select()
                else:
                    self.top.sel = i
                return True
        return False

    def tick(self, now):
        changed = False
        for key, res, exc in self.fetcher.take():
            done = self._callbacks.pop(key, None)
            if done is not None:
                done(res, exc)
                changed = True
        return self.top.tick(now) or changed

    @property
    def busy(self):
        return bool(self._callbacks)

    def close(self):
        scr = next((s for s in self.stack if isinstance(s, DuelScreen)), None)
        if scr is not None and not scr.session.online:
            scr.session.save()

    # -- drawing ---------------------------------------------------------------------------------------------------
    def draw(self, img, d, box, focused):
        x0, y0, x1, y1 = box
        self._hits = []
        self.drawn = []
        self._origin = (x0, y0)
        self.wide = (x1 - x0) >= 300 and (y1 - y0) >= 180
        if self.wide:
            self.top.draw(img, d, box, focused, True)
        else:
            self._draw_compact(img, d, box, focused)

    def _draw_compact(self, img, d, box, focused):
        x0, y0, x1, y1 = box
        h = y1 - y0
        pic, lines = self.top.compact()
        tx = x0
        if pic is not None:
            size = _fit(min(h - 2, (x1 - x0) // 3))
            tile = self.picture(pic, size)
            if tile is not None:
                self.pic(img, d, tile, x0 + 1, y0 + 1, pic, frame=pic[0] != "port_signal")
                if pic[0] == "unknown":
                    d.text((x0 + 1 + size // 2, y0 + 1 + size // 2 - 6), "?", font=F12B, fill=B, anchor="ma")
                tx = x0 + size + 6
        cols = max(4, (x1 - tx) // CELL_W)
        out = []
        for k, ln in enumerate(lines):
            if k == 0:
                out.append((ln, F12B))
            else:
                out += [(w, F12) for w in _wrap(ln, cols)]
        for k, (text, font) in enumerate(out[: max(1, h // LINE)]):
            d.text((tx, y0 + k * LINE), text[:cols], font=font, fill=B)
        self.hit((x0, y0, x1, y1), self.top.sel)

    def picture(self, pic, size):
        kind = pic[0]
        if kind == "cards":
            return card_art(pic[1], size, pic[2] if len(pic) > 2 else "clear")
        if kind == "port_signal":
            return town_art(pic[1], size) if isinstance(pic[1], str) else Art.tile("port_signal", pic[1], size)
        if kind == "unknown":
            return silhouette(pic[1], size)
        if kind == "sl":
            from .sixth_light import story_art
            return story_art(pic[1], size)
        return None

    def pic(self, img, d, tile, x, y, what=None, frame=True):
        img.paste(tile, (x, y))
        deck.keep((x, y, x + tile.width - 1, y + tile.height - 1))
        if frame:
            d.rectangle([x - 1, y - 1, x + tile.width, y + tile.height], outline=B)
        if what is not None:
            kind, ref = what[0], what[1]
            if kind == "port_signal" and isinstance(ref, str):
                ref = Art.index("port_signal", ref)
            self.drawn.append(("cards" if kind in ("cards", "unknown") else kind, ref))

    def hit(self, box, i):
        ox, oy = self._origin
        self._hits.append(((box[0] - ox, box[1] - oy, box[2] - ox, box[3] - oy), i))

    def button(self, d, box, label, sel, focused, i=None):
        x0, y0, x1, y1 = box
        mid = (x0 + x1) // 2
        ty = y0 + (y1 - y0 - 12) // 2
        if sel and focused:
            d.rectangle(box, fill=B)
            d.text((mid, ty), label, font=F12B, fill=Wt, anchor="ma")
        else:
            gfx.bevel(d, box)
            if sel:
                d.rectangle([x0 + 2, y0 + 2, x1 - 3, y1 - 3], outline=B)
            d.text((mid, ty), label, font=F12B if sel else F12, fill=B, anchor="ma")
        if i is not None:
            self.hit(box, i)

    def buttons(self, d, x0, y, x1, items, focused, h=16):
        """items: [(label, option index)]; laid out centred in a row."""
        n = len(items)
        if not n:
            return
        bw = min(130, (x1 - x0 - 6 * (n - 1)) // n)
        x = x0 + (x1 - x0 - (bw * n + 6 * (n - 1))) // 2
        for label, i in items:
            self.button(d, (x, y, x + bw - 1, y + h), label, self.top.sel == i, focused, i)
            x += bw + 6

    def menu(self, d, x0, y0, x1, items, focused, row=17):
        """A vertical list of (label, right-hand text, option index)."""
        y = y0
        for label, right, i in items:
            sel = self.top.sel == i
            box = (x0, y, x1, y + row - 2)
            if sel:
                d.rectangle(box, fill=B if focused else Wt, outline=B)
            fill = Wt if (sel and focused) else B
            d.text((x0 + 6, y + 2), label, font=F12B if sel else F12, fill=fill)
            if right:
                d.text((x1 - 5, y + 2), right, font=F12, fill=fill, anchor="ra")
            self.hit(box, i)
            y += row
        return y


_silhouettes = {}


def silhouette(cid, size):
    """A card you haven't found: its shape, in dither, with no detail."""
    key = (cid, size)
    if key not in _silhouettes:
        base = card_art(cid, 96)
        if base is None:
            return None
        out = Image.new("1", (96, 96), 1)
        src, px = base.load(), out.load()
        for yy in range(96):
            for xx in range(96):
                if not src[xx, yy] and (xx + yy) % 3 == 0:
                    px[xx, yy] = 0
        _silhouettes[key] = out if size == 96 else out.resize((size, size), Image.NEAREST)
    return _silhouettes[key]


def _flags(side, i):
    """GUARD, RISEN, REST: what's on the active card right now."""
    out = ""
    if side.guard:
        out += "  GUARD"
    if side.risen == i:
        out += "  RISEN"
    if side.rest == i:
        out += "  REST"
    return out


def marks_row(d, x, y, side, i, cols, right=False, prefer=None):
    """The active card's ordinance and seals, its ability's use, its impression
    and (for you) where Apogee points; laid out from x (or back from x)."""
    parts = []
    c = side.card(i)
    if c["o"]:
        parts.append(("law", c["o"].upper(), (side.ink[i], max(side.ink[i], c["s"]))))
    if side.ability(i):
        parts.append(("ab", C.ABILITY_NAME[side.ability(i)].upper(), side.used[i]))
    if side.impress[i]:
        parts.append(("txt", f"IMP:{side.impress[i]}", None))
    if prefer is not None and side.ability(i) == "apogee" and not side.used[i] and prefer in side.reserve:
        parts.append(("txt", f">{side.name(prefer)[:10]}", None))
    if not parts and side.pr(i) != "clear":
        parts.append(("txt", P.NAME[side.pr(i)] + " print", None))

    def width(p):
        kind, text, extra = p
        return len(text) * CELL_W + (4 + extra[1] * 7 if kind == "law" else 12 if kind == "ab" else 0) + 8
    while parts and sum(width(p) for p in parts) - 8 > cols * CELL_W:
        parts.pop()
    total = sum(width(p) for p in parts) - 8
    cx = x - total if right else x
    for p in parts:
        kind, text, extra = p
        d.text((cx, y), text, font=F12B if kind != "txt" else F12, fill=B)
        tx = cx + len(text) * CELL_W
        if kind == "law":
            seals(d, tx + 4, y, extra[0], extra[1])
        elif kind == "ab":
            mark(d, tx + 4, y + 2, extra)
        cx += width(p)


def mark(d, x, y, used, ring=False):
    """A Night Ferry use: a hollow circle, filled once it's spent."""
    if ring:
        d.ellipse([x - 1, y - 1, x + 8, y + 8], fill=Wt)
    d.ellipse([x, y, x + 7, y + 7], outline=B, fill=B if used else Wt)


def seals(d, x, y, left, total, invert=False):
    """Little boxes: filled for seals left, hollow for spent."""
    ink, paper = (Wt, B) if invert else (B, Wt)
    for i in range(total):
        bx = x + i * 7
        d.rectangle([bx, y + 2, bx + 5, y + 8], fill=ink if i < left else paper, outline=ink)
    return total * 7


# ============================================================================================================
class HubScreen(Screen):
    title = "Dead Air"
    kind = "hub"

    def options(self):
        opts = ["resume"] if save_path().exists() else []
        return opts + ["town", "story", "binder", "deck", "packs", "club", "log", "rules", "leave"]

    LABELS = {"resume": "Resume duel", "town": "Duel in town", "story": "The Sixth Light", "binder": "Your cards",
              "deck": "Your deck",
              "packs": "Tune in a pack", "club": "The Club (online)", "log": "Signal & finds",
              "rules": "How to play", "leave": "Leave"}

    def right(self, opt):
        col = self.app.col
        reg = C.registry()
        if opt == "resume":
            return Session.saved_label()
        if opt == "story":
            from .sixth_light import progress_label
            return progress_label()
        if opt == "binder":
            return f"{len(col.distinct() & set(reg.cards))}/{len(reg)}"
        if opt == "deck":
            return f"{len(col.deck())}/{E.DECK_MAX}"
        if opt == "packs":
            return f"{col.signal} SIGNAL"
        if opt == "club":
            club = col.data.get("club") or {}
            return club.get("name", "") or "not joined"
        return ""

    def select(self, opt):
        a = self.app
        if opt == "resume":
            s = Session.load(a)
            if s is not None:
                a.push(DuelScreen(a, s))
            else:
                try:
                    save_path().unlink()
                except OSError:
                    pass
        elif opt == "town":
            a.push(TownScreen(a))
        elif opt == "story":
            from .sixth_light import TitleScreen
            a.push(TitleScreen(a))
        elif opt == "binder":
            a.push(GroupsScreen(a))
        elif opt == "deck":
            a.push(DeckScreen(a))
        elif opt == "packs":
            a.push(PacksScreen(a))
        elif opt == "club":
            from .deadair_club import ClubScreen
            a.push(ClubScreen(a))
        elif opt == "log":
            a.push(LogScreen(a))
        elif opt == "rules":
            a.push(RulesScreen(a))
        else:
            a.finished = True

    def hint(self):
        return "enter: pick  esc: leave"

    def draw(self, img, d, box, focused, wide):
        a = self.app
        x0, y0, x1, y1 = box
        bold_text(d, (x0, y0), "DEAD AIR TRADING CLUB")
        d.text((x1, y0), f"{a.col.signal} Signal", font=F12B, fill=B, anchor="ra")
        a.pic(img, d, town_art("Lighthouse", 96), x1 - 97, y1 - 98, ("port_signal", "Lighthouse"), frame=False)
        reg = C.registry()
        owned = a.col.prints_owned()
        d.text((x0, y0 + 15), f"{len(a.col.distinct() & set(reg.cards))} of {len(reg)} cards, "
               f"{len(owned)} of {len(reg) * len(P.KEYS):,} prints.", font=F12, fill=B)
        items = [(self.LABELS[o], self.right(o), i) for i, o in enumerate(self.options())]
        a.menu(d, x0, y0 + 34, x0 + 260, items, focused)

    def compact(self):
        opt = self.options()[self.sel]
        return ("port_signal", "Lighthouse"), [f"< {self.LABELS[opt]} >", self.right(opt) or "Dead Air Trading Club",
                                               f"{self.app.col.signal} Signal"]


# ============================================================================================================
class Session:
    """An offline duel against a rival, saved after every move."""

    online = False

    def __init__(self, app, rival, duel, level):
        self.app, self.rival, self.duel, self.level = app, rival, duel, level
        self.objective_done = False
        self._finished = None

    @classmethod
    def start(cls, app, rival):
        col = app.col
        level = R.heat(rival, col.wins(rival))
        deck = col.deck() or [[0, "clear"]]
        duel = E.RivalDuel(deck, R.deck(rival, level=level), E.table_from_registry(C.registry()),
                           seed=random.randrange(1 << 32), policy=rival.policy, rng=app.rng,
                           bonus=R.bonus(rival, level))
        s = cls(app, rival, duel, level)
        s.save()
        return s

    @classmethod
    def load(cls, app):
        try:
            data = json.loads(save_path().read_text(encoding="utf-8"))
            rival = R.BY_KEY[data["rival"]]
            duel = E.RivalDuel(None, None, E.table_from_registry(C.registry()), state=data["state"])
        except (OSError, ValueError, KeyError, IndexError, TypeError):
            return None
        if duel.over:
            return None
        return cls(app, rival, duel, data.get("level", 0))

    @staticmethod
    def saved_label():
        try:
            data = json.loads(save_path().read_text(encoding="utf-8"))
            return "vs " + R.BY_KEY[data["rival"]].name
        except (OSError, ValueError, KeyError):
            return ""

    def save(self):
        p = save_path()
        if self.duel.over:
            try:
                p.unlink()
            except OSError:
                pass
            return
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps({"rival": self.rival.key, "level": self.level, "state": self.duel.state()}),
                       encoding="utf-8")
        tmp.replace(p)

    # what the duel screen asks for
    @property
    def me(self):
        return self.duel.player

    @property
    def foe(self):
        return self.duel.enemy

    @property
    def last(self):
        return self.duel.last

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
        return self.duel.intent_text()

    def foe_name(self):
        return self.rival.name

    @property
    def prefer(self):
        return self.duel.player.prefer

    def set_prefer(self, p):
        self.duel.player.set_prefer(p)
        self.save()

    def act(self, action):
        self.duel.act(action)
        if self.rival.objective and not self.objective_done and R.objective_met(self.rival, self.duel):
            if self.app.col.objective(self.rival):
                self.objective_done = True
                self.app.shell.say(["Objective met!", f"Halftone {C.registry()[self.rival.face[1]].name}",
                                    "is yours, +100 Signal."], 10)
        self.save()

    def forfeit(self):
        self.duel.forfeit()
        self.save()

    def finish(self):
        """After the last move: the rewards (once)."""
        if self._finished is None:
            self._finished = self.app.col.won(self.rival, self.level) if self.duel.result else ()
        return self._finished or None


# ============================================================================================================
class TownScreen(Screen):
    title = "Port Signal"
    kind = "town"

    def options(self):
        return list(range(len(R.ALL))) + ["back"]

    def select(self, opt):
        if opt == "back":
            return self.app.pop()
        rival = R.ALL[opt]
        if not self.app.col.unlocked_rival(rival):
            self.app.shell.say(["The Night Ferry sails", "once you've beaten a", "Midnight Court rival."], 7)
            return
        if not self.app.col.deck():
            self.app.shell.say(["Put some cards", "in your deck first."], 6)
            return
        s = Session.start(self.app, rival)
        self.app.push(DuelScreen(self.app, s))

    def hint(self):
        return "enter: duel  esc: back"

    def page(self):
        return min(self.sel, len(R.ALL) - 1) // 3

    def draw(self, img, d, box, focused, wide):
        a = self.app
        x0, y0, x1, y1 = box
        pages = (len(R.ALL) + 2) // 3
        pg = self.page()
        first = R.ALL[pg * 3]
        bold_text(d, (x0, y0), first.league.upper())
        a.button(d, (x1 - 44, y0 - 1, x1, y0 + 13), "Back", self.sel == len(R.ALL), focused, len(R.ALL))
        d.text((x1 - 50, y0), f"< {pg + 1}/{pages} >", font=F12, fill=B, anchor="ra")
        cw = (x1 - x0 - 12) // 3
        top = y0 + 17
        for k in range(3):
            i = pg * 3 + k
            if i >= len(R.ALL):
                break
            r = R.ALL[i]
            cx = x0 + k * (cw + 6)
            cbox = (cx, top, cx + cw - 1, top + 145)
            sel = self.sel == i
            if sel:
                d.rectangle(cbox, outline=B, width=2)
            else:
                gfx.checker(img, (cbox[0], cbox[1], cbox[2] + 1, cbox[1] + 1))
            mid = cx + cw // 2
            if r.face[0] == "sprite":
                place = R.PLACES[r.key]
                a.pic(img, d, town_art(place), mid - 50, top + 26, ("port_signal", place), frame=False)
                a.pic(img, d, town_art(r.face[1]), mid + 2, top + 26, ("port_signal", r.face[1]), frame=False)
            else:
                a.pic(img, d, card_art(r.face[1], 96), mid - 48, top + 4, ("cards", r.face[1]))
            name = r.name.upper() if len(r.name) * CELL_W < cw - 4 else r.name.split()[-1].upper()
            if sel and focused:
                tw = int(d.textlength(name, font=F12B)) + 8
                d.rectangle([mid - tw // 2, top + 103, mid + tw // 2, top + 116], fill=B)
                d.text((mid, top + 103), name, font=F12B, fill=Wt, anchor="ma")
            else:
                d.text((mid, top + 103), name, font=F12B, fill=B, anchor="ma")
            d.text((mid, top + 118), r.role[: cw // CELL_W], font=F12, fill=B, anchor="ma")
            wins = a.col.wins(r)
            lvl = R.heat(r, wins)
            sub = f"beaten {wins}" if r.league == "Port Signal" else (f"HEAT {'*' * lvl} +{lvl} HP" if lvl
                                                                        else "fresh")
            if not a.col.unlocked_rival(r):
                sub = "not sailing yet"
            d.text((mid, top + 131), sub, font=F12, fill=B, anchor="ma")
            a.hit(cbox, i)
        # the selected rival, in more detail
        y = top + 150
        if self.sel < len(R.ALL):
            r = R.ALL[self.sel]
            lvl = R.heat(r, a.col.wins(r))
            x = x0
            for cid, pr in R.deck(r, level=lvl):
                a.pic(img, d, card_art(cid, 24, pr), x + 1, y + 1, ("cards", cid))
                x += 28
            cols = (x1 - x - 6) // CELL_W
            lines = []
            if r.objective:
                done = " (done)" if r.key in a.col.data["objectives"] else ""
                lines.append("Bonus: " + r.objective + done)
            first_today = a.col.data["today"].get("win:" + r.key) is None
            lines.append(f"Win: +{R.reward(r, lvl) * (2 if first_today else 1)} Signal"
                         + (" and a card" if first_today else ""))
            if r.unlocks and not a.col.unlocked(r.unlocks):
                lines.append(f"Beat them to tune {r.unlocks} packs.")
            yy = y
            for text in lines:
                for ln in _wrap(text, cols)[:3]:
                    if yy > y1 - LINE:
                        break
                    d.text((x + 6, yy), ln, font=F12, fill=B)
                    yy += LINE

    def compact(self):
        if self.sel >= len(R.ALL):
            return None, ["< Back >", "Back to the hub"]
        r = R.ALL[self.sel]
        lvl = R.heat(r, self.app.col.wins(r))
        pic = ("port_signal", r.face[1]) if r.face[0] == "sprite" else ("cards", r.face[1])
        lines = [f"< {r.name} >", f"{r.league}: {r.role}", f"Heat {lvl}, win +{R.reward(r, lvl)} Signal"]
        if r.objective:
            lines.append("Bonus: " + r.objective)
        return pic, lines


# ============================================================================================================
def _stat_line(side, i):
    c = side.card(i)
    return f"{c['a']} ATK  {max(0, side.hp[i])}/{side.max_hp(i)} HP"


def vitals(d, x, y, side, i, x1, right=False):
    """ATK as a number, health as pips you can count."""
    hp, top = max(0, side.hp[i]), side.max_hp(i)
    atk = f"ATK {side.card(i)['a']}"
    step = 7 if top <= 8 else 5
    width = 36 + top * step + 4 + 18
    flags = _flags(side, i).strip()
    if right:
        x = x1 - width
        if flags:
            d.text((x - 5, y), flags, font=F12B, fill=B, anchor="ra")
    d.text((x, y), atk, font=F12B, fill=B)
    for k in range(top):
        bx = x + 37 + k * step
        d.rectangle([bx, y + 2, bx + step - 3, y + 9], fill=B if k < hp else Wt, outline=B)
    d.text((x + 38 + top * step, y), str(hp), font=F12B, fill=B)
    if flags and not right:
        d.text((x + width - 2, y), flags, font=F12B, fill=B)


def forecast(session, action):
    """What a move does, worked out by playing it on a copy: 'them 3>2, you 4>2'.
    '' when it can't be known (a live opponent)."""
    duel = getattr(session, "duel", None)
    if duel is None or getattr(session, "online", False) or duel.over:
        return ""
    try:
        after = E.RivalDuel(None, None, duel.T, state=copy.deepcopy(duel.state()))
        after.act(action)
    except Exception:  # noqa: BLE001  a hint is never worth a crash
        return ""
    out = []
    for side, new, who in ((duel.enemy, after.enemy, "them"), (duel.player, after.player, "you")):
        for i in range(len(side.hp)):
            a, b = max(0, side.hp[i]), max(0, new.hp[i])
            if a != b and (i == side.active or i in side.reserve):
                out.append((who if i == side.active else side.name(i)) + f" {a}>{b}" + (" (falls)" if b == 0 else ""))
    if not out:
        return "nobody's hurt this turn"
    return ", ".join(out[:3])


class DuelScreen(Screen):
    kind = "duel"

    def __init__(self, app, session):
        super().__init__(app)
        self.session = session
        self.title = session.foe_name()

    def options(self):
        s = self.session
        me, foe = s.me, s.foe
        if me.active is None or foe.active is None:
            return ["strike"]
        return ["strike"] + (["more"] if MovesScreen.available(s) else []) + list(me.reserve)

    def hint(self):
        return "enter: do it  esc: leave"

    def back(self):
        self.app.push(LeaveScreen(self.app, self.session))
        return True

    def select(self, opt):
        s = self.session
        if not s.my_turn or s.busy:
            return
        if opt == "strike":
            law = s.foe.law()
            night = s.me.pr(s.me.active) == "night"
            if law and (s.me.appeal or (law == "Toll" and s.me.card(s.me.active)["a"] >= 3 and not night)):
                self.app.push(ConfirmScreen(self.app, s, {"kind": "strike"}))
            else:
                self.do({"kind": "strike"})
        elif opt == "more":
            self.app.push(MovesScreen(self.app, s))
        else:
            self.app.push(ConfirmScreen(self.app, s, {"kind": "swap", "slot": opt}))

    def do(self, action):
        s = self.session
        try:
            s.act(action)
        except E.Illegal as exc:
            self.app.shell.say([str(exc)], 5)
            return
        self.sel = 0
        self.after()

    def after(self):
        s = self.session
        if s.over and isinstance(self.app.top, DuelScreen):
            if hasattr(s, "after_duel"):            # The Sixth Light has its own aftermath
                return s.after_duel(self)
            self.app.home()
            self.app.push(ResultScreen(self.app, s))

    def tick(self, now):
        s = self.session
        changed = bool(getattr(s, "poll", lambda now: False)(now))
        if s.over and self.app.top is self:
            self.after()
            return True
        return changed

    def draw(self, img, d, box, focused, wide):
        a = self.app
        s = self.session
        me, foe = s.me, s.foe
        x0, y0, x1, y1 = box
        if me.active is None or foe.active is None:
            d.text((x0, y0), s.last[: (x1 - x0) // CELL_W], font=F12, fill=B)
            return
        live = a.top is self
        dsel = self.sel if live else -1
        PSZ = 192 if (x1 - x0 >= 620 and y1 - y0 >= 380) else 96
        pi, fi = me.active, foe.active
        a.pic(img, d, card_art(me.cid(pi), PSZ, me.pr(pi)), x0 + 1, y0 + 1, ("cards", me.cid(pi)))
        a.pic(img, d, card_art(foe.cid(fi), PSZ, foe.pr(fi)), x1 - PSZ - 1, y0 + 1, ("cards", foe.cid(fi)))
        mx0, mx1 = x0 + PSZ + 10, x1 - PSZ - 10
        cols = (mx1 - mx0) // CELL_W
        # you
        d.text((mx0, y0), "YOU", font=F12B, fill=B)
        if me.appeal:
            gfx.tag(d, (mx0 + 30, y0), "APPEAL", F12B, anchor="la", inverse=True)
        bold_text(d, (mx0, y0 + 13), me.name(pi)[:cols])
        vitals(d, mx0, y0 + 27, me, pi, mx1)
        law = me.card(pi)["o"]
        marks_row(d, mx0, y0 + 39, me, pi, cols, prefer=getattr(s, "prefer", None))
        # them
        who = s.foe_name().upper()
        wanted = sum(1 for r in foe.reserve if foe.wanted[r])
        head = f"{who[:max(4, cols - 9)]} · {len(foe.reserve)} LEFT" + (f" · {wanted}W" if wanted else "")
        d.text((mx1, y0 + 52), head[-cols:], font=F12B, fill=B, anchor="ra")
        name = foe.name(fi)[:cols]
        bold_text(d, (mx1 - len(name) * CELL_W - 1, y0 + 65), name)
        vitals(d, mx0, y0 + 79, foe, fi, mx1, right=True)
        flaw = foe.card(fi)["o"]
        if foe.appeal:
            gfx.tag(d, (mx0 + 2, y0 + 91), "APPEAL", F12B, anchor="la", inverse=True)
        marks_row(d, mx1, y0 + 91, foe, fi, cols - (9 if foe.appeal else 0), right=True)
        # what just happened, and what's coming
        ty = y0 + PSZ + 5
        intent = s.intent()
        if intent:
            tag = f" THEY'LL {intent.upper()} "
        else:
            tag = " YOUR MOVE " if s.my_turn else " THEIR MOVE "
        tw = int(d.textlength(tag, font=F12B))
        d.rectangle([x1 - tw, ty, x1, ty + 12], fill=B)
        d.text((x1, ty), tag, font=F12B, fill=Wt, anchor="ra")
        full = (x1 - x0) // CELL_W
        first = (x1 - x0 - tw - 6) // CELL_W
        words = _wrap(s.last, first)
        rest = _wrap(" ".join(s.last.split()[len(" ".join(words[:1]).split()):]), full) if len(words) > 1 else []
        for k, ln in enumerate((words[:1] + rest)[:2]):
            d.text((x0, ty + k * LINE), ln, font=F12, fill=B)
        # Strike / Contest / Surface / reserve
        ry = ty + 31
        opts = self.options()
        moves = [o for o in opts if o in ("strike", "more")]
        bh = (49 - 4 * (len(moves) - 1)) // len(moves)
        for k, o in enumerate(moves):
            by = ry + k * (bh + 4)
            a.button(d, (x0, by, x0 + 72, by + bh), o.upper(), dsel == k, focused, k)
        rx = x0 + 84
        base = len(moves)
        for k, slot in enumerate(me.reserve):
            idx = base + k
            cid, pr = me.cid(slot), me.pr(slot)
            a.pic(img, d, card_art(cid, 48, pr), rx, ry + 1, ("cards", cid))
            if me.ability(slot):
                mark(d, rx + 39, ry + 3, me.used[slot], ring=True)
            if me.wanted[slot]:
                gfx.tag(d, (rx + 3, ry + 36), "W", F12B, anchor="la", inverse=True)
            if dsel == idx:
                d.rectangle([rx - 4, ry - 3, rx + 51, ry + 52], outline=B, width=2 if focused else 1)
            d.text((rx + 24, ry + 52), f"{me.card(slot)['a']}A {max(0, me.hp[slot])}HP", font=F12, fill=B, anchor="ma")
            a.hit((rx - 4, ry - 3, rx + 51, ry + 64), idx)
            rx += 62
        if 0 <= dsel < len(opts):
            o = opts[dsel]
            if o == "strike":
                label = "Strike: " + (forecast(s, {"kind": "strike"}) or f"hit for {me.card(pi)['a']}")
            elif o == "more":
                label = "More: " + ", ".join(MovesScreen.names(s))
            else:
                echo = me.echo(pi)
                then = forecast(s, {"kind": "swap", "slot": o, "appeal": False})
                label = f"Swap in {me.name(o)}, {echo} goes off" + (" (Wanted)" if me.wanted[o] else "") + \
                    (f": {then}" if then else "")
            d.text((x0, y1 - 12), ("> " + label)[: (x1 - x0) // CELL_W], font=F12B, fill=B)
        if "Precedent" in (law, flaw) and s.my_turn and not s.busy:
            d.text((x1, y1 - 12), f"memory: you {me.last_echo or '-'}, them {foe.last_echo or '-'}", font=F12,
                   fill=B, anchor="ra")
        if not s.my_turn or s.busy:
            d.text((x1, y1 - 12), "on the air..." if s.busy else "waiting for them...", font=F12, fill=B,
                   anchor="ra")

    def compact(self):
        s = self.session
        me, foe = s.me, s.foe
        if me.active is None or foe.active is None:
            return None, [s.last]
        opts = self.options()
        o = opts[min(self.sel, len(opts) - 1)]
        if o == "strike":
            pic, pick = ("cards", me.cid(me.active), me.pr(me.active)), "STRIKE"
        elif o == "more":
            pic, pick = ("cards", me.cid(me.active), me.pr(me.active)), "MORE"
        else:
            pic, pick = ("cards", me.cid(o), me.pr(o)), me.name(o)
        nxt = s.intent() or ("your move" if s.my_turn else "their move")
        pi, fi = me.active, foe.active
        flaw = foe.law()
        then = "" if o == "more" else forecast(s, {"kind": "strike"} if o == "strike" else
                                               {"kind": "swap", "slot": o, "appeal": False})
        then = then and "Does: " + then
        lines = [f"> {pick} {opts.index(o) + 1}/{len(opts)} | {nxt}",
                 f"You {me.card(pi)['a']}A {max(0, me.hp[pi])}HP{' G' if me.guard else ''}{' AP' if me.appeal else ''}"
                 f" | Them {foe.card(fi)['a']}A {max(0, foe.hp[fi])}HP{' G' if foe.guard else ''}"
                 + (f" {flaw} x{foe.ink[fi]}" if flaw else ""),
                 *([then] if then else []), f"{me.name(pi)} v {foe.name(fi)}", s.last]
        return pic, lines


class ConfirmScreen(Screen):
    """Before a swap (or a strike an ordinance would stamp): every way to make
    the move (plain, on Appeal, with the outgoing card's Night Ferry ability),
    what each would declare, and what could stop it. Looking costs nothing."""

    kind = "inspect"

    def __init__(self, app, session, action):
        super().__init__(app)
        self.session = session
        self.action = action
        self.page = 0
        self.title = session.foe_name()

    @property
    def card(self):
        """The reserve card being inspected (its id), for a swap."""
        if self.action["kind"] == "swap":
            return self.session.me.cid(self.action["slot"])
        return None

    def moves(self):
        s = self.session
        k = self.action["kind"]
        out = [m for m in E.legal(s.me, s.foe) if m["kind"] == k
               and (k != "swap" or m["slot"] == self.action["slot"])]
        out.sort(key=lambda m: (bool(m.get("ability")), bool(m.get("appeal"))))
        return out

    def options(self):
        opts = list(range(len(self.moves())))
        if self.session.foe.law() and not self.app.wide:
            opts.append("rule")
        return opts + ["back"]

    def back(self):
        self.app.pop()
        return True

    def select(self, opt):
        if opt == "back":
            return self.back()
        if opt == "rule":
            self.page = 1 - self.page
            return
        move = self.moves()[opt]
        duel_screen = self.app.stack[-2]
        self.app.pop()
        duel_screen.do(move)

    def hint(self):
        return "enter: choose  esc: back"

    def label(self, m):
        s = self.session
        me = s.me
        if m["kind"] == "strike":
            base = "Strike"
        else:
            ab = m.get("ability")
            if ab == "claim":
                base = f"Claim Tag: {me.name(m['claim'])} next"
            elif ab == "tacet":
                base = "Tacet: leave silently"
            elif ab == "callout":
                base = f"Callout: {s.foe.name(m['target'])}"
            elif ab == "impress":
                base = f"Impress: stamp {me.T[me.cid(me.active)]['e']}"
            elif ab:
                base = f"{C.ABILITY_NAME[ab]}: {E.declared(me, m['slot'], ab)}"
            else:
                base = "Play card"
            if m.get("stamp"):
                base += f" + Impression ({me.impress[me.active]})"
        return base + (" + Appeal" if m.get("appeal") else "")

    def chosen(self):
        moves = self.moves()
        return moves[self.sel] if isinstance(self.sel, int) and self.sel < len(moves) else (moves[0] if moves else
                                                                                           self.action)

    def preview(self, m=None):
        """(what goes off, what could stop it, seals left on their active card)."""
        m = m or self.chosen()
        s = self.session
        me, foe = s.me, s.foe
        law = foe.law()
        fi = foe.active
        ink = foe.ink[fi] if law else 0
        sl = f"{ink} seal{'s' if ink != 1 else ''}"
        if m.get("appeal"):
            law = None
        if m["kind"] == "strike":
            atk = me.card(me.active)["a"]
            if m.get("appeal"):
                return f"Strike for {atk}.", f"On Appeal: their {foe.law()} is set aside.", ink
            if me.pr(me.active) == "night":
                return f"Strike for {atk}.", "Contempt: your Night Print ignores their ordinance.", ink
            if law == "Toll" and atk >= 3:
                if foe.guard:
                    return f"Strike for {atk}.", "Their Guard takes it first; Toll won't spend ink.", ink
                return f"Strike for {atk}.", f"Their Toll caps it at 1 ({sl} left).", ink
            return f"Strike for {atk}.", f"Their {law} doesn't touch strikes." if law else "Nothing stops it.", ink
        slot = m["slot"]
        out = me.active
        ab = m.get("ability")
        e = E.declared(me, slot, ab, bool(m.get("stamp")))
        if e is None:
            what = f"{me.name(out)} leaves in silence: no Echo. {me.name(slot)} rests: its next Strike taken is 1 less."
            return what + (" It's Wanted: 1 damage as it steps in." if me.wanted[slot] else ""), \
                "Nothing to stop: no Echo is declared.", ink
        src = me.name(out)
        if ab == "checkout":
            src = f"Checked out from {me.name(me.fallen[-1])}"
        elif ab == "crosspatch":
            src = f"Crosspatched from {me.name(slot)}"
        elif m.get("stamp"):
            src = "The impression"
        what = f"{src}: {e}. {C.ECHO_TEXT[e]}"
        if ab == "claim":
            what = f"{me.name(m['claim'])} moves to the front of your reserve. Then {me.name(out)}: {e}."
        elif ab == "callout":
            what = f"{foe.name(m['target'])} is Wanted (1 damage when it steps in by choice). Then {src}: {e}."
        elif ab == "impress":
            what = f"{me.name(slot)} is stamped with {me.T[me.cid(out)]['e']} to declare later. Then {src}: {e}."
        if me.wanted[slot]:
            what += " It's Wanted: 1 damage as it steps in."
        stop = "Nothing stops it."
        if m.get("appeal"):
            stop = f"On Appeal: their {foe.law()} is set aside."
        elif law:
            if E._would_cancel(me, foe, slot, law, e):
                stop = f"Their {law} would cancel it ({sl} left)."
            elif law == "Probate" and e == "Recall" and me.fallen and me.max_hp(me.fallen[-1]) > 1:
                stop = f"Their Probate returns {me.name(me.fallen[-1])} at 1 HP ({sl} left)."
            else:
                stop = f"Their {law} lets it through."
        return what, stop, ink

    def draw(self, img, d, box, focused, wide):
        a = self.app
        s = self.session
        me, foe = s.me, s.foe
        x0, y0, x1, y1 = box
        m = self.chosen()
        what, stop, ink = self.preview(m)
        if self.action["kind"] == "swap":
            slot = self.action["slot"]
            cid, pr = me.cid(slot), me.pr(slot)
            head = me.name(slot)
            stats = _stat_line(me, slot) + f"  {me.echo(slot)}"
            twist = P.TWIST.get(pr, "")
        else:
            cid, pr = me.cid(me.active), me.pr(me.active)
            head, stats, twist = "STRIKE", _stat_line(me, me.active), ""
        a.pic(img, d, card_art(cid, 96, pr), x0 + 1, y0 + 1, ("cards", cid))
        tx = x0 + 108
        cols = (x1 - tx) // CELL_W
        bold_text(d, (tx, y0), head[:cols])
        d.text((tx, y0 + 14), stats[:cols], font=F12, fill=B)
        y = y0 + 30
        if self.action["kind"] == "swap":
            out = me.active
            a.pic(img, d, card_art(me.cid(out), 32, me.pr(out)), tx + 1, y + 1, ("cards", me.cid(out)))
            d.text((tx + 40, y + 2), "SWAPPING IN, OUT GOES", font=F12B, fill=B)
            d.text((tx + 40, y + 16), f"{me.name(out)}: {me.echo(out)}"[: cols - 7], font=F12, fill=B)
            y += 38
        body = _wrap(what, cols) + _wrap(stop, cols)
        if twist:
            body += _wrap(twist, cols)
        for ln in body:
            if y > y0 + 100:
                break
            d.text((tx, y), ln, font=F12, fill=B)
            y += LINE
        # the ways to make the move, and the law that's watching
        moves = self.moves()
        my = y0 + 106
        mw = min(220, (x1 - x0) // 2 + 20)
        items = [(self.label(mv), "", i) for i, mv in enumerate(moves)] + [("Back", "", len(moves))]
        a.menu(d, x0, my, x0 + mw, items[: max(1, (y1 - my) // 16)], focused, row=16)
        law = foe.law()
        rx = x0 + mw + 8
        rcols = (x1 - rx) // CELL_W
        yy = my
        if law:
            dept, rule, counter = C.ORDINANCES[law]
            d.text((rx, yy), f"{law.upper()}, {ink} left"[:rcols], font=F12B, fill=B)
            yy += LINE
            for ln in _wrap(rule, rcols) + _wrap("Beat it: " + counter, rcols):
                if yy > y1 - LINE:
                    break
                d.text((rx, yy), ln, font=F12, fill=B)
                yy += LINE
        elif me.appeal:
            d.text((rx, yy), "Appeal held for later.", font=F12, fill=B)

    def compact(self):
        s = self.session
        opts = self.options()
        o = opts[min(self.sel, len(opts) - 1)]
        if self.action["kind"] == "swap":
            slot = self.action["slot"]
            pic = ("cards", s.me.cid(slot), s.me.pr(slot))
        else:
            pic = ("cards", s.me.cid(s.me.active), s.me.pr(s.me.active))
        law = s.foe.law()
        if self.page and law:
            dept, rule, counter = C.ORDINANCES[law]
            return pic, [f"> RULE: {law} (2/2)", rule, "Beat it: " + counter]
        if o == "back":
            return pic, ["> BACK", self.preview()[0]]
        if o == "rule":
            return pic, [f"> RULE: {law} (1/2)", "Enter: what it does and how to beat it"]
        m = self.moves()[o]
        what, stop, _ = self.preview(m)
        return pic, [f"> {self.label(m)}", what, stop]


class MovesScreen(Screen):
    """Moves that take the whole turn (Contest, Surface, Proof, Wake-up Call,
    Dawn Passage), and where Apogee sends a replacement, which takes no turn."""

    kind = "moves"
    LABELS = {"contest": "Contest", "surface": "Surface", "proof": "Proof", "wake": "Wake-up Call",
              "passage": "Dawn Passage"}

    def __init__(self, app, session):
        super().__init__(app)
        self.session = session
        self.title = session.foe_name()

    @staticmethod
    def actions(s):
        return [m for m in E.legal(s.me, s.foe) if m["kind"] not in ("strike", "swap")]

    @staticmethod
    def apogee(s):
        me = s.me
        a = me.active
        if a is None or me.ability(a) != "apogee" or me.used[a] or len(me.reserve) < 2:
            return []
        return [None] + list(me.reserve)

    @classmethod
    def available(cls, s):
        return bool(cls.actions(s) or cls.apogee(s))

    @classmethod
    def names(cls, s):
        out = []
        for m in cls.actions(s):
            if cls.LABELS[m["kind"]] not in out:
                out.append(cls.LABELS[m["kind"]])
        if cls.apogee(s):
            out.append("Apogee")
        return out

    def options(self):
        s = self.session
        return [("act", m) for m in self.actions(s)] + [("prefer", p) for p in self.apogee(s)] + ["back"]

    def label(self, o):
        s = self.session
        me, foe = s.me, s.foe
        if o == "back":
            return "Back"
        kind, v = o
        if kind == "prefer":
            on = " (set)" if s.prefer == v else ""
            return ("Apogee: the usual next card" if v is None else f"Apogee: {me.name(v)} comes in") + on
        k = v["kind"]
        if k == "contest":
            return f"Contest: a seal off their {foe.law()}"
        if k == "surface":
            return f"Surface: {me.name(me.active)} +1 HP"
        if k == "proof":
            return f"Proof: {me.name(me.active)} rises"
        if k == "wake":
            return f"Wake-up Call: {me.name(v['target'])} to the top"
        return f"Dawn Passage: trade places with {me.name(me.reserve[0])}"

    def explain(self, o):
        s = self.session
        me, foe = s.me, s.foe
        if o == "back":
            return "Back to the duel."
        kind, v = o
        if kind == "prefer":
            return ("If a Strike or Spark fells your active card, the card you pick here comes in instead of the "
                    "first in line. Picking takes no turn, and picking the first in line spends nothing.")
        k = v["kind"]
        if k == "contest":
            ink = foe.ink[foe.active]
            return f"Spend your turn taking one seal off their {foe.law()} ({ink} left). They still get their move."
        if k == "surface":
            return "Spend your turn healing the active card by 1, once this duel. No Echo, no protection."
        if k == "proof":
            return ("Spend your turn rising: the next Strike deals 1 more, even through Toll if the printed attack "
                    "is under 3. Swapping out or falling loses it. A Guard soaks the whole risen hit.")
        if k == "wake":
            return (f"Spend your turn moving {me.name(v['target'])} to the top of your fallen pile: the next Recall "
                    "or Check Out reads it. It stays fallen.")
        n = me.reserve[0]
        return (f"Pay 1 HP to put {me.name(n)} in and {me.name(me.active)} at the back of reserve. No Echo, "
                "Guard goes, and a Wanted entrant shrugs the tag off.")

    def select(self, opt):
        s = self.session
        if opt == "back":
            return self.app.pop()
        kind, v = opt
        if kind == "prefer":
            s.set_prefer(v)
            return
        duel_screen = self.app.stack[-2]
        self.app.pop()
        duel_screen.do(v)

    def draw(self, img, d, box, focused, wide):
        a = self.app
        s = self.session
        x0, y0, x1, y1 = box
        me = s.me
        a.pic(img, d, card_art(me.cid(me.active), 96, me.pr(me.active)), x0 + 1, y0 + 1,
              ("cards", me.cid(me.active)))
        tx = x0 + 108
        cols = (x1 - tx) // CELL_W
        bold_text(d, (tx, y0), "MORE MOVES")
        opts = self.options()
        o = opts[min(self.sel, len(opts) - 1)]
        y = y0 + 16
        for ln in _wrap(self.explain(o), cols)[:6]:
            d.text((tx, y), ln, font=F12, fill=B)
            y += LINE
        items = [(self.label(op), "", i) for i, op in enumerate(opts)]
        my = y0 + 106
        rows = max(1, (y1 - my) // 16)
        start = max(0, min(self.sel, len(items) - 1) - rows + 1)
        a.menu(d, x0, my, x1, items[start:start + rows], focused, row=16)

    def compact(self):
        s = self.session
        o = self.options()[self.sel]
        return ("cards", s.me.cid(s.me.active), s.me.pr(s.me.active)), [f"> {self.label(o)}", self.explain(o)]


class LeaveScreen(Screen):
    kind = "leave"

    def __init__(self, app, session):
        super().__init__(app)
        self.session = session
        self.title = session.foe_name()

    def options(self):
        return ["keep", "forfeit"] if self.session.online else ["keep", "save", "forfeit"]

    def select(self, opt):
        a = self.app
        if opt != "keep" and hasattr(self.session, "leave"):
            return self.session.leave(opt)
        if opt == "keep":
            a.pop()
        elif opt == "save":
            self.session.save()
            a.home()
        elif self.session.online:
            self.session.forfeit()               # the duel screen moves on when the club answers
            a.pop()
        else:
            self.session.forfeit()
            a.home()

    def draw(self, img, d, box, focused, wide):
        a = self.app
        a.stack[-2].draw(img, d, box, False, wide)
        a._hits = []
        x0, y0, x1, y1 = box
        bw, bh = min(x1 - x0 - 8, 320), 62
        bx0 = (x0 + x1 - bw) // 2
        by0 = y0 + (y1 - y0 - bh) // 2
        d.rectangle([bx0 + 3, by0 + 3, bx0 + bw + 3, by0 + bh + 3], fill=B)
        d.rectangle([bx0, by0, bx0 + bw, by0 + bh], fill=Wt, outline=B, width=2)
        deck.let_go((bx0, by0, bx0 + bw + 3, by0 + bh + 3))
        d.text(((2 * bx0 + bw) // 2, by0 + 6), "Leave the duel?", font=F12B, fill=B, anchor="ma")
        labels = {"keep": "Keep playing", "save": "Save & leave", "forfeit": getattr(self.session, "flee", "Forfeit")}
        a.buttons(d, bx0 + 8, by0 + bh - 26, bx0 + bw - 8, [(labels[o], i) for i, o in enumerate(self.options())],
                  focused)

    def compact(self):
        labels = {"keep": "Keep playing", "save": "Save & leave", "forfeit": getattr(self.session, "flee", "Forfeit")}
        return None, ["Leave the duel?", "> " + labels[self.options()[self.sel]]]


class ResultScreen(Screen):
    kind = "result"

    def __init__(self, app, session):
        super().__init__(app)
        self.session = session
        self.title = session.foe_name()
        self.rewards = session.finish()           # (signal, prize, unlocked) or None

    def options(self):
        return ["ok"]

    def select(self, opt):
        a = self.app
        s = self.session
        if not s.online and s.won and s.rival.key == "june" and a.col.june_can_trade():
            a.replace(TradeScreen(a))
        else:
            a.pop()

    def back(self):
        self.select("ok")
        return True

    def lines(self):
        s = self.session
        out = [s.last]
        if self.rewards:
            sig, prize, unlocked = self.rewards
            if sig:
                out.append(f"+{sig} Signal.")
            if prize:
                uid, cid, pr = prize
                out.append(f"Prize: {C.registry()[cid].name}" + ("" if pr == "clear" else f" ({P.NAME[pr]})") + ".")
            if unlocked:
                out.append(f"{s.rival.unlocks} packs are on the air.")
        if s.objective_done:
            out.append("Objective met: Halftone " + C.registry()[s.rival.face[1]].name + ".")
        extra = getattr(s, "result_note", "")
        if extra:
            out.append(extra)
        return out

    def draw(self, img, d, box, focused, wide):
        a = self.app
        s = self.session
        x0, y0, x1, y1 = box
        gfx.big_text(img, ((x0 + x1) // 2, y0 + 4), "YOU WON!" if s.won else ("THEY WON" if s.online
                                                                                else "RIVAL WINS"), scale=2)
        mid = (x0 + x1) // 2
        if self.rewards and self.rewards[1]:
            uid, cid, pr = self.rewards[1]
            a.pic(img, d, card_art(cid, 96, pr), mid - 48, y0 + 44, ("cards", cid))
            y = y0 + 146
        else:
            side = s.foe if s.won else s.me
            fi = side.fallen[-1] if side.fallen else 0
            cid = side.cid(fi)
            a.pic(img, d, card_art(cid, 48, side.pr(fi)), mid - 24, y0 + 44, ("cards", cid))
            y = y0 + 98
        cols = (x1 - x0) // CELL_W
        for ln in [w for t in self.lines() for w in _wrap(t, cols)][: max(1, (y1 - 20 - y) // LINE)]:
            d.text((x0, y), ln, font=F12, fill=B)
            y += LINE
        a.buttons(d, x0, y1 - 18, x1, [("OK", 0)], focused)

    def compact(self):
        s = self.session
        pic = None
        if self.rewards and self.rewards[1]:
            pic = ("cards", self.rewards[1][1], self.rewards[1][2])
        return pic, ["You won!" if s.won else ("They won" if s.online else "Rival wins")] + self.lines()


class TradeScreen(Screen):
    kind = "trade"
    title = "June"

    def options(self):
        return ["accept", "keep"]

    def select(self, opt):
        a = self.app
        if opt == "accept":
            try:
                a.col.accept_june()
                a.shell.say(["June has your Low Tide.", "Marquee Moth is yours."], 8)
            except OSError as exc:
                a.replace(MessageScreen(a, "Trade could not be saved", str(exc)))
                return
        a.pop()

    def back(self):
        self.app.pop()
        return True

    def draw(self, img, d, box, focused, wide):
        a = self.app
        x0, y0, x1, y1 = box
        bold_text(d, (x0, y0), "JUNE OFFERS A TRADE")
        a.pic(img, d, town_art("June"), x1 - 48, y0, ("port_signal", "June"), frame=False)
        mid = (x0 + x1) // 2
        a.pic(img, d, card_art(4, 96), mid - 112, y0 + 26, ("cards", 4))
        a.pic(img, d, card_art(1, 96), mid + 16, y0 + 26, ("cards", 1))
        d.text((mid, y0 + 66), "<->", font=F12B, fill=B, anchor="ma")
        d.text((mid - 64, y0 + 124), "Marquee Moth", font=F12, fill=B, anchor="ma")
        d.text((mid + 64, y0 + 124), "your Low Tide", font=F12, fill=B, anchor="ma")
        cols = (x1 - x0) // CELL_W
        d.text((x0, y0 + 144), "My Marquee Moth for your Low Tide?"[:cols], font=F12, fill=B)
        d.text((x0, y0 + 157), "We'll both keep the swap for future duels."[:cols], font=F12, fill=B)
        a.buttons(d, x0, y1 - 18, x1, [("Accept", 0), ("Keep Low Tide", 1)], focused)

    def compact(self):
        show = 4 if self.sel == 0 else 1
        return ("cards", show), ["June: my Marquee Moth", "for your Low Tide?",
                                 "> ACCEPT" if self.sel == 0 else "> KEEP LOW TIDE"]


class MessageScreen(Screen):
    kind = "error"

    def __init__(self, app, title, text):
        super().__init__(app)
        self.title, self.text = title, text

    def options(self):
        return ["ok"]

    def select(self, opt):
        self.app.pop()

    def draw(self, img, d, box, focused, wide):
        x0, y0, x1, y1 = box
        d.text((x0, y0), self.title, font=F12B, fill=B)
        y = y0 + LINE + 4
        for ln in _wrap(self.text, (x1 - x0) // CELL_W)[:12]:
            d.text((x0, y), ln, font=F12, fill=B)
            y += LINE
        self.app.buttons(d, x0, y1 - 18, x1, [("OK", 0)], focused)

    def compact(self):
        return None, [self.title, self.text]


# ============================================================================================================
class GroupsScreen(Screen):
    title = "Your cards"
    kind = "binder"

    def __init__(self, app, pick=None):
        super().__init__(app)
        self.pick = pick                    # choosing a card for something (a trade's want): pick(card id)
        if pick:
            self.title = "Pick a card"

    def options(self):
        return list(C.registry().groups) + ["back"]

    def select(self, opt):
        if opt == "back":
            return self.app.pop()
        self.app.push(GridScreen(self.app, opt, pick=self.pick))

    def progress(self, g):
        ids = C.registry().in_group(g)
        mine = self.app.col.distinct()
        return sum(1 for i in ids if i in mine), len(ids)

    def draw(self, img, d, box, focused, wide):
        a = self.app
        x0, y0, x1, y1 = box
        bold_text(d, (x0, y0), "YOUR CARDS")
        reg = C.registry()
        items = []
        for i, g in enumerate(reg.groups):
            have, n = self.progress(g)
            lock = "" if a.col.unlocked(g) else " (no packs yet)"
            items.append((g + lock, f"{have}/{n}", i))
        rows = max(1, (y1 - y0 - 40) // 17)
        start = max(0, min(self.sel, len(items) - 1) - rows + 1)
        a.menu(d, x0, y0 + 18, x0 + 270, items[start:start + rows], focused)
        g = self.options()[min(self.sel, len(items) - 1)]
        ids = reg.in_group(g)
        mine = a.col.distinct()
        show = [i for i in ids if i in mine][:2] or ids[:1]
        y = y0 + 18
        for cid in show:
            tile = card_art(cid, 96) if cid in mine else silhouette(cid, 96)
            a.pic(img, d, tile, x1 - 97, y + 1, ("cards", cid))
            y += 104
            if y + 96 > y1:
                break
        a.button(d, (x0, y1 - 17, x0 + 60, y1 - 1), "Back", self.sel == len(items), focused, len(items))

    def compact(self):
        g = self.options()[self.sel]
        if g == "back":
            return None, ["< Back >"]
        have, n = self.progress(g)
        first = C.registry().in_group(g)[0]
        return ("cards", first), [f"< {g} >", f"{have} of {n} found",
                                  "Packs: yes" if self.app.col.unlocked(g) else "Packs: not yet"]


class GridScreen(Screen):
    kind = "grid"

    def __init__(self, app, group, pick=None):
        super().__init__(app)
        self.group = group
        self.title = group
        self.ids = C.registry().in_group(group)
        self.pick = pick

    def options(self):
        return list(self.ids)

    def select(self, opt):
        if self.pick:
            self.app.pop()                  # the grid
            self.app.pop()                  # the groups
            self.pick(opt)
            return
        self.app.push(CardScreen(self.app, opt))

    def key(self, ev):
        if ev.name in ("pagedown", "pageup"):
            per = getattr(self, "_per", 21)
            self.sel = max(0, min(len(self.ids) - 1, self.sel + (per if ev.name == "pagedown" else -per)))
            return True
        return False

    def draw(self, img, d, box, focused, wide):
        a = self.app
        x0, y0, x1, y1 = box
        mine = a.col.distinct()
        have = sum(1 for i in self.ids if i in mine)
        cols = max(1, (x1 - x0 + 4) // 56)
        rows = max(1, (y1 - y0 - 46) // 53)
        per = self._per = cols * rows
        pg = self.sel // per
        pages = (len(self.ids) + per - 1) // per
        bold_text(d, (x0, y0), self.group.upper())
        d.text((x1, y0), f"{have}/{len(self.ids)}  page {pg + 1}/{pages}", font=F12, fill=B, anchor="ra")
        for k, cid in enumerate(self.ids[pg * per:(pg + 1) * per]):
            i = pg * per + k
            x = x0 + 4 + (k % cols) * 56
            y = y0 + 19 + (k // cols) * 53
            owned = a.col.owned(cid)
            if owned:
                best = max(owned, key=lambda c: P.KEYS.index(c["pr"]))["pr"]
                a.pic(img, d, card_art(cid, 48, best), x, y, ("cards", cid))
                if len(owned) > 1:
                    gfx.tag(d, (x + 46, y + 36), f"x{len(owned)}", F12B, anchor="ra", inverse=True)
            else:
                a.pic(img, d, silhouette(cid, 48), x, y, ("cards", cid))
            if self.sel == i:
                d.rectangle([x - 4, y - 4, x + 51, y + 51], outline=B, width=2 if focused else 1)
            a.hit((x - 4, y - 4, x + 51, y + 51), i)
        cid = self.ids[min(self.sel, len(self.ids) - 1)]
        c = C.registry()[cid]
        owned = a.col.owned(cid)
        name = c.name if owned else "?" * min(12, len(c.name))
        line = f"#{cid:03d} {name}"
        if owned:
            prs = sorted({o["pr"] for o in owned}, key=P.KEYS.index)
            line += f"  {c.attack}/{c.health} {c.echo}  " + ", ".join(P.NAME[p] for p in prs)
        if not self.pick:
            d.text((x0, y1 - 26), line[: (x1 - x0) // CELL_W], font=F12B if owned else F12, fill=B)
        if self.pick:
            d.text((x0, y1 - 26), f"#{cid:03d} {c.name}  {c.attack}/{c.health} {c.echo}"[: (x1 - x0) // CELL_W],
                   font=F12B, fill=B)
            d.text((x0, y1 - 13), "Enter: ask for this card", font=F12, fill=B)
            return
        d.text((x0, y1 - 13), ("Enter: look closer" if owned else f"Not found yet: tune {self.group} packs")
               [: (x1 - x0) // CELL_W], font=F12, fill=B)

    def compact(self):
        cid = self.ids[self.sel]
        c = C.registry()[cid]
        owned = self.app.col.owned(cid)
        if owned:
            return ("cards", cid, owned[0]["pr"]), [f"< {c.name} >", f"{c.attack} ATK {c.health} HP {c.echo}",
                                                    f"{len(owned)} owned. {self.sel + 1}/{len(self.ids)}"]
        return ("unknown", cid), [f"< #{cid:03d} ??? >", "Not found yet.", f"{self.sel + 1}/{len(self.ids)}"]


class CardScreen(Screen):
    kind = "card"

    def __init__(self, app, cid):
        super().__init__(app)
        self.cid = cid
        self.view = 0               # which owned copy
        self.title = C.registry()[cid].name

    def copies(self):
        return sorted(self.app.col.owned(self.cid), key=lambda c: (P.KEYS.index(c["pr"]), c["uid"]))

    def copy(self):
        cs = self.copies()
        return cs[self.view % len(cs)] if cs else None

    def options(self):
        cs = self.copies()
        if not cs:
            return ["back"]
        opts = ["print"] if len(cs) > 1 else []
        cp = self.copy()
        if cp["uid"] in self.app.col.deck_uids() or self.app.col.can_add(cp["uid"]):
            opts.append("deck")
        club = self.app.col.data.get("club") or {}
        if club.get("token"):
            opts.append("offer")
        return opts + ["back"]

    def select(self, opt):
        a = self.app
        if opt == "back":
            return a.pop()
        if opt == "print":
            self.view += 1
        elif opt == "deck":
            cp = self.copy()
            if not a.col.toggle_deck(cp["uid"]):
                a.shell.say(["Your deck is full,", "or already has this card."], 6)
        elif opt == "offer":
            from .deadair_club import OfferScreen
            a.push(OfferScreen(a, self.copy()))

    def label(self, opt):
        cp = self.copy()
        if opt == "deck":
            return "Take out of deck" if cp and cp["uid"] in self.app.col.deck_uids() else "Put in deck"
        return {"print": "Next copy", "offer": "Offer in trade", "back": "Back"}[opt]

    def draw(self, img, d, box, focused, wide):
        a = self.app
        x0, y0, x1, y1 = box
        c = C.registry()[self.cid]
        cp = self.copy()
        pr = cp["pr"] if cp else "clear"
        tile = card_art(self.cid, 96, pr) if cp else silhouette(self.cid, 96)
        a.pic(img, d, tile, x0 + 1, y0 + 1, ("cards", self.cid))
        tx = x0 + 108
        cols = (x1 - tx) // CELL_W
        bold_text(d, (tx, y0), (c.name if cp else "???")[:cols])
        d.text((tx, y0 + 14), f"#{c.id:03d} {c.group}"[:cols], font=F12, fill=B)
        y = y0 + 30
        if cp:
            e = P.echo(c, pr)
            lines = [f"{c.attack} ATK  {P.max_hp(c, pr)} HP  Echo: {e}", C.ECHO_TEXT[e]]
            if c.ordinance:
                lines.append(f"{c.ordinance}, {c.seals} seal{'s' if c.seals != 1 else ''}: "
                             + C.ORDINANCES[c.ordinance][1])
            if pr != "clear":
                lines.append(f"{P.NAME[pr]} ({P.RARITY[pr]}). {P.TWIST[pr]}")
            if c.flavor:
                lines.append(f"\"{c.flavor}\"")
        else:
            lines = ["Not found yet.", f"Tune {c.group} packs, or keep an eye out around GhostPiOS."]
        for t in lines:
            for ln in _wrap(t, cols):
                if y > y0 + 98:
                    break
                d.text((tx, y), ln, font=F12, fill=B)
                y += LINE
        # every print, owned or not
        y = y0 + 108
        owned = {o["pr"] for o in self.copies()}
        x = x0 + 1
        for k in P.KEYS:
            if x + 44 > x1:
                break
            t = card_art(self.cid, 40, k) if k in owned else silhouette(self.cid, 40)
            a.pic(img, d, t, x + 1, y + 1, None)
            if cp and k == pr:
                d.rectangle([x - 2, y - 2, x + 43, y + 43], outline=B, width=2)
            x += 47
        n = sum(1 for o in self.copies() if o["pr"] == pr)
        d.text((x0, y + 48), ((f"{P.NAME[pr]}: {n} owned" if cp else "")
                              + (", in your deck" if cp and cp["uid"] in a.col.deck_uids() else ""))
               [: (x1 - x0) // CELL_W], font=F12, fill=B)
        a.buttons(d, x0, y1 - 18, x1, [(self.label(o), i) for i, o in enumerate(self.options())], focused)

    def compact(self):
        c = C.registry()[self.cid]
        cp = self.copy()
        opt = self.options()[self.sel]
        if not cp:
            return ("unknown", self.cid), ["< Back >", "Not found yet."]
        pr = cp["pr"]
        return ("cards", self.cid, pr), [f"< {self.label(opt)} >", f"{c.name}, {P.NAME[pr]}",
                                          f"{c.attack} ATK {P.max_hp(c, pr)} HP {P.echo(c, pr)}",
                                          P.TWIST[pr] or c.flavor]


# ============================================================================================================
class DeckScreen(Screen):
    title = "Your deck"
    kind = "deck"

    def __init__(self, app, holder=None):
        super().__init__(app)
        self.holder = holder or app.col     # who keeps the deck: the club, or The Sixth Light

    def options(self):
        uids = self.holder.deck_uids()
        return uids + (["add"] if len(uids) < E.DECK_MAX else []) + ["back"]

    def select(self, opt):
        a = self.app
        if opt == "back":
            return a.pop()
        if opt == "add":
            a.push(PickScreen(a, self.holder))
        else:
            a.push(SlotScreen(a, opt, self.holder))

    def draw(self, img, d, box, focused, wide):
        a = self.app
        x0, y0, x1, y1 = box
        bold_text(d, (x0, y0), "YOUR DECK")
        d.text((x1, y0), "the first card leads", font=F12, fill=B, anchor="ra")
        y = y0 + 18
        uids = self.holder.deck_uids()
        rowh = 52 if (y1 - y0 - 44) >= 52 * len(uids) else 32
        size = 48 if rowh >= 52 else 24
        for i, opt in enumerate(self.options()):
            sel = self.sel == i
            if opt in ("add", "back"):
                a.button(d, (x0, y, x0 + 150, y + 16), "Add a card" if opt == "add" else "Back", sel, focused, i)
                y += 22
                continue
            cp = a.col.get(opt)
            c = C.registry()[cp["cid"]]
            box_ = (x0, y, x1, y + rowh - 4)
            a.pic(img, d, card_art(c.id, size, cp["pr"]), x0 + 4, y + 1, ("cards", c.id))
            if sel:
                d.rectangle(box_, outline=B, width=2 if focused else 1)
            tx = x0 + size + 14
            bold_text(d, (tx, y + 1), f"{i + 1}. {c.name}")
            d.text((tx, y + 14), (f"{c.attack} ATK  {P.max_hp(c, cp['pr'])} HP  {P.echo(c, cp['pr'])}"
                                  + (f"  {c.ordinance} x{c.seals}" if c.ordinance else "")
                                  + ("" if cp["pr"] == "clear" else f"  {P.NAME[cp['pr']]}"))
                   [: (x1 - tx) // CELL_W], font=F12, fill=B)
            a.hit(box_, i)
            y += rowh

    def compact(self):
        opt = self.options()[self.sel]
        if opt in ("add", "back"):
            return None, ["< Add a card >" if opt == "add" else "< Back >", f"{len(self.holder.deck())} in your deck"]
        cp = self.app.col.get(opt)
        c = C.registry()[cp["cid"]]
        return ("cards", c.id, cp["pr"]), [f"< {self.sel + 1}. {c.name} >", f"{c.attack} ATK {c.health} HP {c.echo}"]


class SlotScreen(Screen):
    kind = "slot"

    def __init__(self, app, uid, holder=None):
        super().__init__(app)
        self.uid = uid
        self.holder = holder or app.col
        cp = app.col.get(uid)
        self.title = C.registry()[cp["cid"]].name

    LABELS = {"up": "Move up", "down": "Move down", "out": "Take out", "back": "Back"}

    def options(self):
        return ["up", "down", "out", "back"]

    def select(self, opt):
        a = self.app
        if opt == "up":
            self.holder.move_in_deck(self.uid, -1)
        elif opt == "down":
            self.holder.move_in_deck(self.uid, 1)
        elif opt == "out":
            if len(self.holder.deck_uids()) <= 1:
                a.shell.say(["A deck needs", "at least one card."], 5)
            else:
                self.holder.toggle_deck(self.uid)
                a.pop()
        else:
            a.pop()

    def draw(self, img, d, box, focused, wide):
        a = self.app
        x0, y0, x1, y1 = box
        cp = a.col.get(self.uid)
        a.pic(img, d, card_art(cp["cid"], 96, cp["pr"]), x0 + 1, y0 + 1, ("cards", cp["cid"]))
        uids = self.holder.deck_uids()
        pos = uids.index(self.uid) + 1 if self.uid in uids else 0
        bold_text(d, (x0 + 108, y0), self.title)
        d.text((x0 + 108, y0 + 16), f"Number {pos} of {len(uids)} in your deck.", font=F12, fill=B)
        a.menu(d, x0 + 108, y0 + 36, x1, [(self.LABELS[o], "", i) for i, o in enumerate(self.options())], focused)

    def compact(self):
        cp = self.app.col.get(self.uid)
        return ("cards", cp["cid"], cp["pr"]), [f"< {self.LABELS[self.options()[self.sel]]} >", self.title]


class PickScreen(Screen):
    title = "Add a card"
    kind = "pick"

    def __init__(self, app, holder=None):
        super().__init__(app)
        self.holder = holder or app.col

    def options(self):
        col = self.app.col
        reg = C.registry()
        best = {}
        for c in col.cards:                        # one row per card: its rarest print
            if c["cid"] not in reg or not self.holder.can_add(c["uid"]):
                continue
            k = c["cid"]
            if k not in best or P.KEYS.index(c["pr"]) > P.KEYS.index(best[k]["pr"]):
                best[k] = c
        rows = sorted(best.values(), key=lambda c: (reg.groups.index(reg[c["cid"]].group), c["cid"]))
        return [c["uid"] for c in rows] + ["back"]

    def select(self, opt):
        a = self.app
        if opt != "back":
            self.holder.toggle_deck(opt)
        a.pop()

    def draw(self, img, d, box, focused, wide):
        a = self.app
        x0, y0, x1, y1 = box
        opts = self.options()
        bold_text(d, (x0, y0), "ADD A CARD")
        d.text((x1, y0), f"{len(opts) - 1} to choose from", font=F12, fill=B, anchor="ra")
        rows = max(1, (y1 - y0 - 22) // 28)
        start = max(0, min(self.sel, len(opts) - 1) - rows + 1)
        y = y0 + 18
        for i in range(start, min(len(opts), start + rows)):
            opt = opts[i]
            sel = self.sel == i
            if opt == "back":
                a.button(d, (x0, y + 2, x0 + 60, y + 18), "Back", sel, focused, i)
                break
            box_ = (x0, y, x1, y + 26)
            cp = a.col.get(opt)
            c = C.registry()[cp["cid"]]
            a.pic(img, d, card_art(c.id, 24, cp["pr"]), x0 + 2, y + 1, ("cards", c.id))
            if sel:
                d.rectangle(box_, outline=B, width=2 if focused else 1)
            d.text((x0 + 32, y + 6), (f"{c.name}  {c.attack}/{P.max_hp(c, cp['pr'])} {P.echo(c, cp['pr'])}"
                                      + ("" if cp["pr"] == "clear" else f"  {P.NAME[cp['pr']]}"))
                   [: (x1 - x0 - 150) // CELL_W], font=F12B if sel else F12, fill=B)
            d.text((x1 - 4, y + 6), c.group[:18], font=F12, fill=B, anchor="ra")
            a.hit(box_, i)
            y += 28

    def compact(self):
        opt = self.options()[self.sel]
        if opt == "back":
            return None, ["< Back >"]
        cp = self.app.col.get(opt)
        c = C.registry()[cp["cid"]]
        return ("cards", c.id, cp["pr"]), [f"< {c.name} >", f"{c.attack} ATK {c.health} HP {P.echo(c, cp['pr'])}"]


# ============================================================================================================
class PacksScreen(Screen):
    title = "Tune in"
    kind = "packs"

    def options(self):
        return list(C.registry().groups) + ["back"]

    def select(self, opt):
        a = self.app
        if opt == "back":
            return a.pop()
        if not a.col.unlocked(opt):
            who = next((r.name for r in R.COURT if r.unlocks == opt), "its rival")
            a.shell.say([f"{opt} isn't on the air.", f"Beat {who} first."], 6)
            return
        got = a.col.open_pack(opt)
        if got is None:
            a.shell.say([f"A pack is {COL.PACK_COST} Signal.", "Read, write, duel,", "and look around."], 8)
            return
        a.push(OpenedScreen(a, opt, got))

    def draw(self, img, d, box, focused, wide):
        a = self.app
        x0, y0, x1, y1 = box
        bold_text(d, (x0, y0), "TUNE IN A PACK")
        d.text((x1, y0), f"{a.col.signal} Signal · {COL.PACK_COST} a pack", font=F12B, fill=B, anchor="ra")
        items = []
        for i, g in enumerate(C.registry().groups):
            n = len(C.registry().in_group(g))
            items.append((g, f"{n} cards" if a.col.unlocked(g) else "locked", i))
        rows = max(1, (y1 - y0 - 58) // 17)
        start = max(0, min(self.sel, len(items) - 1) - rows + 1)
        a.menu(d, x0, y0 + 18, x0 + 250, items[start:start + rows], focused)
        if self.sel < len(items):
            ids = C.registry().in_group(items[self.sel][0])
            show = ids[len(ids) // 2]
            tile = card_art(show, 96) if a.col.unlocked(items[self.sel][0]) else silhouette(show, 96)
            a.pic(img, d, tile, x1 - 97, y0 + 19, ("cards", show))
        tip = "Five cards, the fifth never Clear. Earn Signal by reading, writing, finishing timers, " \
              "checking the tides, feeding Ghostie and winning."
        y = y1 - 30
        for ln in _wrap(tip, (x1 - x0 - 70) // CELL_W)[:2]:
            d.text((x0 + 70, y), ln, font=F12, fill=B)
            y += LINE
        a.button(d, (x0, y1 - 17, x0 + 60, y1 - 1), "Back", self.sel == len(items), focused, len(items))

    def compact(self):
        opt = self.options()[self.sel]
        if opt == "back":
            return None, ["< Back >"]
        ids = C.registry().in_group(opt)
        return ("cards", ids[0]), [f"< {opt} >", f"{self.app.col.signal} Signal, {COL.PACK_COST} a pack",
                                   "on the air" if self.app.col.unlocked(opt) else "locked"]


class OpenedScreen(Screen):
    kind = "opened"

    def __init__(self, app, group, got):
        super().__init__(app)
        self.group, self.got = group, got
        self.title = group

    def options(self):
        return list(range(len(self.got))) + ["again", "back"]

    def select(self, opt):
        a = self.app
        if opt == "back":
            return a.pop()
        if opt == "again":
            got = a.col.open_pack(self.group)
            if got is None:
                a.shell.say([f"A pack is {COL.PACK_COST} Signal."], 5)
                return
            self.got, self.sel = got, 0
            return
        a.push(CardScreen(a, self.got[opt][1]))

    def draw(self, img, d, box, focused, wide):
        a = self.app
        x0, y0, x1, y1 = box
        bold_text(d, (x0, y0), f"{self.group.upper()} PACK")
        d.text((x1, y0), f"{a.col.signal} Signal left", font=F12, fill=B, anchor="ra")
        x = x0 + 4
        for i, (uid, cid, pr, new) in enumerate(self.got):
            a.pic(img, d, card_art(cid, 48, pr), x, y0 + 20, ("cards", cid))
            if new:
                deck.let_go(gfx.tag(d, (x + 24, y0 + 62), "NEW", F12B, inverse=True))
            if self.sel == i:
                d.rectangle([x - 4, y0 + 16, x + 51, y0 + 71], outline=B, width=2 if focused else 1)
            a.hit((x - 4, y0 + 16, x + 51, y0 + 79), i)
            x += 62
        i = min(self.sel, len(self.got) - 1)
        uid, cid, pr, new = self.got[i]
        c = C.registry()[cid]
        a.pic(img, d, card_art(cid, 96, pr), x0 + 1, y0 + 84, ("cards", cid))
        tx = x0 + 108
        cols = (x1 - tx) // CELL_W
        y = y0 + 84
        bold_text(d, (tx, y), c.name[:cols])
        y += 15
        for t in [f"{P.NAME[pr]} print, {P.RARITY[pr]}" + (", new!" if new else ""),
                  f"{c.attack} ATK  {P.max_hp(c, pr)} HP  Echo: {P.echo(c, pr)}",
                  P.TWIST[pr] or C.ECHO_TEXT[P.echo(c, pr)], c.flavor]:
            for ln in _wrap(t, cols)[:2]:
                if y > y1 - 34:
                    break
                d.text((tx, y), ln, font=F12, fill=B)
                y += LINE
        n = len(self.got)
        a.buttons(d, x0, y1 - 18, x1, [("Another pack", n), ("Back", n + 1)], focused)

    def compact(self):
        opt = self.options()[self.sel]
        if opt == "again":
            return None, ["< Another pack >", f"{self.app.col.signal} Signal"]
        if opt == "back":
            return None, ["< Back >"]
        uid, cid, pr, new = self.got[opt]
        c = C.registry()[cid]
        return ("cards", cid, pr), [f"< {c.name} >", f"{P.NAME[pr]}" + (" NEW" if new else ""),
                                    f"{c.attack} ATK {P.max_hp(c, pr)} HP {P.echo(c, pr)}"]


# ============================================================================================================
class LogScreen(Screen):
    title = "Signal & finds"
    kind = "log"

    LABELS = {"reader": "Pages read", "writer": "Words written (per 25)", "timer": "Timers finished",
              "tides": "Tides checked", "ghostie": "Ghostie looked after", "web": "Web pages read",
              "feeds": "Posts read", "duel": "Duels won", "club": "Club wins"}

    def options(self):
        return ["back"]

    def lines(self):
        col = self.app.col
        out = [f"{col.signal} Signal. Earned today:"]
        for k, (per, cap) in COL.EARN.items():
            out.append(f"  {self.LABELS[k]}: {col.data['today'].get(k, 0)}/{cap}")
        out.append(f"Cards found today: {len(col.data['found'])} of {len(COL.HIDE_PLACES)} hiding places.")
        if col.data["log"]:
            out.append("Lately:")
            out += ["  " + t for _, t in reversed(col.data["log"][-12:])]
        return out

    def draw(self, img, d, box, focused, wide):
        x0, y0, x1, y1 = box
        bold_text(d, (x0, y0), "SIGNAL & FINDS")
        y = y0 + 16
        cols = (x1 - x0) // CELL_W
        for ln in [w for t in self.lines() for w in _wrap(t, cols)]:
            if y > y1 - 32:
                break
            d.text((x0, y), ln, font=F12, fill=B)
            y += LINE
        self.app.button(d, (x0, y1 - 17, x0 + 60, y1 - 1), "Back", True, focused, 0)

    def compact(self):
        return None, ["Signal & finds"] + self.lines()


RULES = [
    ("THE BASICS", "Each turn you Strike with your active card, or swap in a card from reserve. Knock out "
     "every card the rival has and you win. The rival shows its next move before you choose: Strike, Swap or "
     "Contest, sometimes on Appeal. If the card that announced it falls first, its move is lost. Ghostie "
     "Under Glass takes 1 less damage per hit."),
    ("ECHOS", "The card going OUT sets off its Echo. Spark: 1 damage to the enemy. Shield: Guard, which "
     "blocks the next hit. Mend: heal the incoming card by 2. Recall: the last fallen ally comes back to "
     "reserve. Peek: see their next reserve and earn an Appeal."),
    ("MIDNIGHT COURT", "Court cards carry an ordinance and seals. While one is active with ink it enforces "
     "its law on the other side, spending a seal each time. Toll caps 3+ attack strikes at 1. Embargo "
     "cancels Mend on a wounded card. Redact erases an unguarded Spark. Latch denies Shield to a 2+ attack "
     "card. Probate brings Recalls back at 1 HP. Precedent cancels a swap Echo that repeats your last one."),
    ("CONTEST & APPEAL", "Contest spends your move taking one seal off their active card; they still get "
     "theirs. A resolved Peek earns an Appeal (hold one). Spend it with a Strike or a swap to ignore their "
     "ordinance for that move. A needless Appeal is still spent."),
    ("PRINTS", "Every card comes in eight prints. Clear is the card as drawn. Static: the first damage it "
     "takes each duel is 1 less. Broadcast: +1 max HP. Misprint: its Echo is the next one on the dial "
     "(Spark, Shield, Mend, Recall, Peek). Halftone: its first Strike deals 1 more. Negative: when it falls "
     "its Echo goes off anyway. Ghost: when it falls the enemy takes 1. Night Print: its Strikes ignore "
     "ordinances. Twists that fire on a fall don't fire for your last card."),
    ("SIGNAL", "Tune in a pack for 100 Signal: five cards from one set, the fifth never Clear. Signal comes "
     "from using GhostPiOS: reading in Reader and on the Web, writing in Writer, finishing timers, checking "
     "the tides, feeding Ghostie, and winning. Cards also hide around the OS: between book pages, in web "
     "pages and posts, behind pictures, on the shelf, in your drafts."),
    ("HEAT & THE COURT", "Every win against a Strange Signal or Midnight Court rival heats the rematch up: "
     "they play rarer prints and pay more. Beat a court rival to put their department's packs on the air. "
     "Each has a bonus objective; meet it once for their signature card in Halftone."),
    ("SET ABILITIES", "Night Ferry, After the Last Showing and Three Suns cards each have one use of their "
     "set's ability per duel (a hollow circle, filled once spent). " + " ".join(
         f"{name}: {text}" for name, (key, text) in C.ABILITIES.items())),
    ("THE CLUB", "Online, through the Club: a ladder of everyone's ratings, ghost decks (yours fights "
     "challengers while you're away), live duels taking turns, and trades."),
]


class RulesScreen(Screen):
    title = "How to play"
    kind = "rules"

    def options(self):
        return list(range(len(RULES))) + ["back"]

    def select(self, opt):
        if opt == "back":
            self.app.pop()
        else:
            self.sel = (opt + 1) % len(RULES)

    def draw(self, img, d, box, focused, wide):
        a = self.app
        x0, y0, x1, y1 = box
        i = min(self.sel, len(RULES) - 1)
        head, body = RULES[i]
        bold_text(d, (x0, y0), head)
        d.text((x1, y0), f"{i + 1}/{len(RULES)}", font=F12, fill=B, anchor="ra")
        y = y0 + 18
        for ln in _wrap(body, (x1 - x0) // CELL_W):
            if y > y1 - 32:
                break
            d.text((x0, y), ln, font=F12, fill=B)
            y += LINE
        a.buttons(d, x0, y1 - 18, x1, [("Next", i), ("Back", len(RULES))], focused)

    def compact(self):
        if self.sel >= len(RULES):
            return None, ["< Back >"]
        return None, [f"< {RULES[self.sel][0]} {self.sel + 1}/{len(RULES)} >", RULES[self.sel][1]]
