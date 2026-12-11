"""Dead Air Trading Club, illustrated: the same duels as ghostink/dead_air.py
(which still runs on its own in a terminal), drawn on the panel with the card
portraits and the Port Signal sprites from ghostink/art/dead_air.

Prev / Next (arrows, or GPIO buttons), Select (Enter), Back (Esc). On a
400x300 panel the duel shows both portraits; on small windows it shows one,
the one you've selected, with the numbers beside it.
"""

import json
import random
import textwrap
from pathlib import Path

from PIL import Image

from .. import dead_air as rules
from ..dead_air import CARDS, ECHO, RIVALS
from . import gfx
from .appbase import App
from .gfx import B, CELL_W, F12, F12B, Wt, bold_text

ART_DIR = Path(rules.__file__).resolve().parent / "art" / "dead_air"
TOWN = [("Cinema", "June"), ("Bait Shop", "Kit"), ("Radio Station", "Wren")]   # rival -> (place, person)
LINE = 13


class Art:
    """The two sheets, cut by atlas.json and kept once cut."""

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
    def cell(cls, sheet):
        return cls.atlas()[sheet]["cell"]

    @classmethod
    def index(cls, sheet, name):
        return cls.atlas()[sheet]["names"].index(name)

    @classmethod
    def tile(cls, sheet, index, size=None):
        """Tile `index` (row-major) of a sheet, at `size` pixels square
        (nearest-neighbour, so the pixels stay pixels)."""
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


def card_art(card, size=96):
    return Art.tile("cards", card, size)


def town_art(name, size=48):
    return Art.tile("port_signal", Art.index("port_signal", name), size)


def _fit(room, steps):
    """The biggest of `steps` (whole fractions of the art) that fits in room."""
    for s in steps:
        if s <= room:
            return s
    return steps[-1]


def _wrap(text, cols):
    return textwrap.wrap(text, max(4, cols)) or [""]


class DeadAirApp(App):
    title = "dead air"
    kind = "deadair"
    named = True

    def __init__(self, shell, rng=None):
        super().__init__(shell)
        self.rng = rng or random
        self.screen = "town"            # town rules duel inspect leave result trade error
        self.sel = 0                    # the highlighted choice on the current screen
        self.duel = None
        self.rival = 0
        self.traded_at_start = False
        self.card = None                # the reserve card being inspected
        self.error = ""
        self._hits = []
        self.drawn = []                 # (sheet, index) of every picture in the last frame, for checking

    # -- what's on screen ---------------------------------------------------------------------
    def name(self):
        if self.screen in ("town", "rules"):
            return "Port Signal"
        return RIVALS[self.rival].split(",")[0]

    @property
    def esc_closes(self):
        return self.screen == "town"

    def hint(self):
        return {"town": "enter: duel  esc: leave", "duel": "enter: strike/inspect  esc: leave",
                "inspect": "enter: play/back  esc: back"}.get(self.screen, "enter: ok  esc: back")

    def options(self):
        if self.screen == "town":
            return [0, 1, 2, "rules", "leave"]
        if self.screen == "duel":
            return ["strike"] + list(self.duel.player.reserve)
        if self.screen == "inspect":
            return ["play", "back"]
        if self.screen == "leave":
            return ["keep", "forfeit"]
        if self.screen == "trade":
            return ["accept", "keep"]
        return ["ok"]

    # -- doing -------------------------------------------------------------------------------------
    def _start(self, rival):
        self.rival = rival
        self.traded_at_start = rules.traded()
        self.duel = rules.Duel(rival, self.traded_at_start, self.rng)
        self.screen, self.sel = "duel", 0

    def _after_move(self):
        self.screen, self.sel = ("result", 0) if self.duel.over else ("duel", 0)

    def select(self):
        opts = self.options()
        what = opts[min(self.sel, len(opts) - 1)]
        if self.screen == "town":
            if what == "rules":
                self.screen, self.sel = "rules", 0
            elif what == "leave":
                self.finished = True
            else:
                self._start(what)
        elif self.screen == "rules":
            self.screen, self.sel = "town", 3
        elif self.screen == "duel":
            if what == "strike":
                self.duel.strike()
                self._after_move()
            else:
                self.card, self.screen, self.sel = what, "inspect", 0
        elif self.screen == "inspect":
            if what == "play":
                self.duel.play(self.card)
                self._after_move()
            else:
                self.back()
        elif self.screen == "leave":
            if what == "forfeit":
                self.duel.forfeit()
                self.screen, self.sel = "town", self.rival
            else:
                self.screen, self.sel = "duel", 0
        elif self.screen == "result":
            if rules.trade_offered(self.rival, self.duel.result, self.traded_at_start):
                self.screen, self.sel = "trade", 0
            else:
                self.screen, self.sel = "town", self.rival
        elif self.screen == "trade":
            if what == "accept":
                try:
                    rules.accept_trade()
                    self.shell.say(["June has your Low Tide.", "Marquee Moth is yours."], 8)
                except OSError as exc:
                    self.error, self.screen, self.sel = str(exc), "error", 0
                    return
            self.screen, self.sel = "town", 0
        else:
            self.screen, self.sel = "town", 0

    def back(self):
        if self.screen == "inspect":
            # Looking costs nothing: same turn, same rival intent.
            opts = ["strike"] + list(self.duel.player.reserve)
            self.screen, self.sel = "duel", opts.index(self.card) if self.card in opts else 0
        elif self.screen == "duel":
            self.screen, self.sel = "leave", 0
        elif self.screen == "leave":
            self.screen, self.sel = "duel", 0
        elif self.screen == "trade":
            self.screen, self.sel = "town", 0          # the same as keeping Low Tide
        elif self.screen == "result":
            self.select()                                 # Return to town (June may still offer her trade)
        elif self.screen in ("rules", "error"):
            self.screen, self.sel = "town", 0
        else:
            return False
        return True

    def key(self, ev):
        n = len(self.options())
        if ev.name in ("up", "left"):
            self.sel = (self.sel - 1) % n
        elif ev.name in ("down", "right", "tab"):
            self.sel = (self.sel + 1) % n
        elif ev.name in ("enter", "space"):
            self.select()
        elif ev.name in ("esc", "backspace"):
            return self.back()
        else:
            return False
        return True

    def mouse(self, kind, x, y, button=""):
        if kind != "down" or button != "left":
            return False
        for (bx0, by0, bx1, by1), i in self._hits:
            if bx0 <= x <= bx1 and by0 <= y <= by1:
                if i == self.sel:
                    self.select()
                else:
                    self.sel = i
                return True
        return False

    # -- drawing helpers -----------------------------------------------------------------------------
    def _pic(self, img, d, tile, x, y, sheet_index=None, frame=True):
        img.paste(tile, (x, y))
        if frame:
            d.rectangle([x - 1, y - 1, x + tile.width, y + tile.height], outline=B)
        if sheet_index is not None:
            self.drawn.append(sheet_index)

    def _hit(self, box, i, origin):
        ox, oy = origin
        self._hits.append(((box[0] - ox, box[1] - oy, box[2] - ox, box[3] - oy), i))

    def _button(self, d, box, label, sel, focused):
        x0, y0, x1, y1 = box
        if sel and focused:
            d.rectangle(box, fill=B)
            d.text(((x0 + x1) // 2, y0 + (y1 - y0 - 12) // 2), label, font=F12B, fill=Wt, anchor="ma")
        else:
            gfx.bevel(d, box)
            if sel:
                d.rectangle([x0 + 2, y0 + 2, x1 - 3, y1 - 3], outline=B)
            d.text(((x0 + x1) // 2, y0 + (y1 - y0 - 12) // 2), label, font=F12B if sel else F12, fill=B,
                   anchor="ma")

    def _buttons(self, d, x0, y, x1, labels, focused, origin, h=16):
        n = len(labels)
        bw = min(140, (x1 - x0 - 6 * (n - 1)) // n)
        x = x0 + (x1 - x0 - (bw * n + 6 * (n - 1))) // 2
        for i, label in enumerate(labels):
            box = (x, y, x + bw - 1, y + h)
            self._button(d, box, label, i == self.sel, focused)
            self._hit(box, i, origin)
            x += bw + 6

    @staticmethod
    def _stats(side, card):
        hp = side.hp.get(card, CARDS[card].health)
        return f"{CARDS[card].attack} ATK  {max(0, hp)}/{CARDS[card].health} HP"

    # -- drawing -----------------------------------------------------------------------------------------
    def draw(self, img, d, box, focused):
        x0, y0, x1, y1 = box
        self._hits = []
        self.drawn = []
        w, h = x1 - x0, y1 - y0
        wide = w >= 300 and h >= 180
        getattr(self, f"_draw_{self.screen}")(img, d, box, focused, wide)

    def _draw_town(self, img, d, box, focused, wide):
        x0, y0, x1, y1 = box
        origin = (x0, y0)
        if not wide:
            return self._town_small(img, d, box, focused)
        bold_text(d, (x0, y0), "DEAD AIR TRADING CLUB")
        d.text((x1, y0), "Port Signal, after midnight.", font=F12, fill=B, anchor="ra")
        self._pic(img, d, town_art("Lighthouse", 48), x1 - 48, y1 - 66, ("port_signal", 3), frame=False)
        cw = (x1 - x0 - 12) // 3
        top = y0 + 20
        for i, (place, person) in enumerate(TOWN):
            cx = x0 + i * (cw + 6)
            cbox = (cx, top, cx + cw - 1, top + 112)
            sel = self.sel == i
            if sel:
                d.rectangle(cbox, outline=B, width=2)
            else:
                gfx.checker(img, (cbox[0], cbox[1], cbox[2] + 1, cbox[1] + 1))
                gfx.checker(img, (cbox[0], cbox[3], cbox[2] + 1, cbox[3] + 1))
            mid = cx + cw // 2
            self._pic(img, d, town_art(place), mid - 50, top + 6, ("port_signal", Art.index("port_signal", place)),
                      frame=False)
            self._pic(img, d, town_art(person), mid + 2, top + 6, ("port_signal", Art.index("port_signal", person)),
                      frame=False)
            who, role = RIVALS[i].split(", ")
            if sel and focused:
                tw = int(d.textlength(who.upper(), font=F12B)) + 8
                d.rectangle([mid - tw // 2, top + 60, mid + tw // 2, top + 73], fill=B)
                d.text((mid, top + 60), who.upper(), font=F12B, fill=Wt, anchor="ma")
            else:
                d.text((mid, top + 60), who.upper(), font=F12B, fill=B, anchor="ma")
            d.text((mid, top + 76), role[: cw // CELL_W], font=F12, fill=B, anchor="ma")
            deck = rules.decks(i, rules.traded())[1]
            d.text((mid, top + 92), f"{len(deck)} cards", font=F12, fill=B, anchor="ma")
            self._hit(cbox, i, origin)
        by = top + 122
        for k, label in enumerate(("How to play", "Leave town")):
            bx = x0 + k * 112
            b = (bx, by, bx + 104, by + 16)
            self._button(d, b, label, self.sel == 3 + k, focused)
            self._hit(b, 3 + k, origin)
        note = ("Traded with June: Marquee Moth is yours." if rules.traded()
                else "Beat June and she might want to trade.")
        d.text((x0, y1 - 12), note[: (x1 - x0 - 54) // CELL_W], font=F12, fill=B)

    def _town_small(self, img, d, box, focused):
        x0, y0, x1, y1 = box
        h = y1 - y0
        opt = self.options()[self.sel]
        size = 48 if h >= 50 else 24
        if isinstance(opt, int):
            place, person = TOWN[opt]
            self._pic(img, d, town_art(person, size), x0, y0 + 1, ("port_signal", Art.index("port_signal", person)),
                      frame=False)
            if x1 - x0 > 3 * size + 40:
                self._pic(img, d, town_art(place, size), x0 + size + 4, y0 + 1,
                          ("port_signal", Art.index("port_signal", place)), frame=False)
                tx = x0 + 2 * size + 12
            else:
                tx = x0 + size + 6
            lines = [("< " + RIVALS[opt] + " >", F12B), ("enter: duel", F12)]
        else:
            tx = x0
            lines = [("DEAD AIR TRADING CLUB", F12B),
                     ("< " + ("How to play" if opt == "rules" else "Leave town") + " >", F12B)]
        cols = (x1 - tx) // CELL_W
        for k, (text, font) in enumerate(lines[: max(1, h // LINE)]):
            d.text((tx, y0 + k * LINE), text[:cols], font=font, fill=B)

    def _draw_rules(self, img, d, box, focused, wide):
        x0, y0, x1, y1 = box
        cols = (x1 - x0) // CELL_W
        lines = ["CLUB RULES", ""] + _wrap("Up/down to browse. Enter to pick. Esc for back.", cols) + [""] + \
            _wrap("Strike or swap each turn. A swap triggers the outgoing card's Echo. Defeat the rival's whole "
                  "deck. Ghostie Under Glass takes 1 less damage per hit.", cols) + [""] + \
            [f"{k}: {v}"[:cols] for k, v in ECHO.items()]
        for k, ln in enumerate(lines[: max(1, (y1 - y0 - 18) // LINE)]):
            (bold_text(d, (x0, y0 + k * LINE), ln) if k == 0 else
             d.text((x0, y0 + k * LINE), ln, font=F12, fill=B))
        if y1 - y0 >= 60:
            self._buttons(d, x0, y1 - 17, x1, ["Back"], focused, (x0, y0))

    def _draw_duel(self, img, d, box, focused, wide):
        x0, y0, x1, y1 = box
        duel = self.duel
        p, e = duel.player, duel.enemy
        origin = (x0, y0)
        if not wide:
            return self._duel_small(img, d, box, focused)
        dsel = self.sel if self.screen == "duel" else -1          # (under the Leave? box nothing is picked)
        P = 192 if (x1 - x0 >= 620 and y1 - y0 >= 380) else 96
        self._pic(img, d, card_art(p.active, P), x0 + 1, y0 + 1, ("cards", p.active))
        self._pic(img, d, card_art(e.active, P), x1 - P - 1, y0 + 1, ("cards", e.active))
        mx0, mx1 = x0 + P + 10, x1 - P - 10
        cols = (mx1 - mx0) // CELL_W
        d.text((mx0, y0), "YOU", font=F12B, fill=B)
        bold_text(d, (mx0, y0 + 13), CARDS[p.active].name[:cols])
        d.text((mx0, y0 + 26), self._stats(p, p.active) + ("  GUARD" if p.shield else ""), font=F12, fill=B)
        who = RIVALS[self.rival].split(",")[0].upper()
        d.text((mx1, y0 + 44), f"{who} · {len(e.reserve)} in reserve"[:cols], font=F12B, fill=B, anchor="ra")
        name = CARDS[e.active].name[:cols]
        bold_text(d, (mx1 - len(name) * CELL_W - 1, y0 + 57), name)
        d.text((mx1, y0 + 70), self._stats(e, e.active) + ("  GUARD" if e.shield else ""), font=F12, fill=B,
               anchor="ra")
        intent = f" INTENT: {duel.intent.upper()} "
        iw = int(d.textlength(intent, font=F12B))
        d.rectangle([mx1 - iw, y0 + 84, mx1, y0 + 97], fill=B)
        d.text((mx1, y0 + 85), intent, font=F12B, fill=Wt, anchor="ra")
        # what just happened
        ty = y0 + P + 6
        for k, ln in enumerate(_wrap(duel.last, (x1 - x0) // CELL_W)[:2]):
            d.text((x0, ty + k * LINE), ln, font=F12, fill=B)
        # Strike, or one of the reserve
        ry = ty + 30
        sbox = (x0, ry, x0 + 72, ry + 49)
        self._button(d, sbox, "STRIKE", dsel == 0, focused)
        self._hit(sbox, 0, origin)
        rx = x0 + 84
        for k, card in enumerate(p.reserve, start=1):
            tile = card_art(card, 48)
            self._pic(img, d, tile, rx, ry + 1, ("cards", card))
            if dsel == k:
                d.rectangle([rx - 4, ry - 3, rx + 51, ry + 52], outline=B, width=2 if focused else 1)
            d.text((rx + 24, ry + 52), f"{max(0, p.hp[card])} HP", font=F12, fill=B, anchor="ma")
            self._hit((rx - 4, ry - 3, rx + 51, ry + 64), k, origin)
            rx += 62
        opts = ["strike"] + list(p.reserve)
        sel = opts[dsel] if 0 <= dsel < len(opts) else None
        if sel is not None:
            label = ("Strike: hit for " + str(CARDS[p.active].attack)) if sel == "strike" else \
                f"Inspect {CARDS[sel].name}"
            d.text((x0, y1 - 12), ("> " + label)[: (x1 - x0) // CELL_W], font=F12B, fill=B)

    def _duel_small(self, img, d, box, focused):
        x0, y0, x1, y1 = box
        duel = self.duel
        p, e = duel.player, duel.enemy
        h = y1 - y0
        opts = ["strike"] + list(p.reserve)
        sel = opts[self.sel] if self.screen == "duel" and self.sel < len(opts) else "strike"
        shown = p.active if sel == "strike" else sel
        size = _fit(min(h - 2, (x1 - x0) // 3), [96, 48, 32, 24])
        self._pic(img, d, card_art(shown, size), x0 + 1, y0 + 1, ("cards", shown))
        tx = x0 + size + 6
        cols = (x1 - tx) // CELL_W
        # The rival's next move stays in the top line, where even a 2-line window shows it.
        tag = f" NEXT: {duel.intent.upper()} "
        tw = int(d.textlength(tag, font=F12B))
        d.rectangle([x1 - tw, y0, x1, y0 + 12], fill=B)
        d.text((x1, y0), tag, font=F12B, fill=Wt, anchor="ra")
        pick = ("> STRIKE" if sel == "strike" else f"> {CARDS[sel].name}") + f" {opts.index(sel) + 1}/{len(opts)}"
        d.text((tx, y0), pick[: max(1, (x1 - tw - tx) // CELL_W - 1)], font=F12B, fill=B)
        php, ehp = max(0, p.hp[p.active]), max(0, e.hp[e.active])
        lines = [
            f"You {CARDS[p.active].attack}A {php}HP{' G' if p.shield else ''}"
            f" | Rival {CARDS[e.active].attack}A {ehp}HP{' G' if e.shield else ''}",
            f"{CARDS[p.active].name} v {CARDS[e.active].name}",
        ] + _wrap(duel.last, cols)
        for k, text in enumerate(lines[: max(0, h // LINE - 1)], start=1):
            d.text((tx, y0 + k * LINE), text[:cols], font=F12, fill=B)

    def _draw_inspect(self, img, d, box, focused, wide):
        x0, y0, x1, y1 = box
        duel, card = self.duel, self.card
        p = duel.player
        out = p.active
        if not wide:
            size = _fit(min(y1 - y0 - 2, (x1 - x0) // 3), [96, 48, 32, 24])
            self._pic(img, d, card_art(card, size), x0 + 1, y0 + 1, ("cards", card))
            tx = x0 + size + 6
            cols = (x1 - tx) // CELL_W
            lines = [(f"{CARDS[card].name}  {self._stats(p, card)}", F12B),
                     (f"In: {CARDS[out].name} echoes {CARDS[out].echo}", F12),
                     (f"Out later: {CARDS[card].echo}", F12),
                     ("> PLAY CARD" if self.sel == 0 else "> BACK", F12B),
                     (ECHO[CARDS[out].echo], F12)]
            for k, (text, font) in enumerate(lines[: max(1, (y1 - y0) // LINE)]):
                d.text((tx, y0 + k * LINE), text[:cols], font=font, fill=B)
            return
        P = 96
        self._pic(img, d, card_art(card, P), x0 + 1, y0 + 1, ("cards", card))
        tx = x0 + P + 12
        cols = (x1 - tx) // CELL_W
        bold_text(d, (tx, y0), CARDS[card].name[:cols])
        d.text((tx, y0 + 14), self._stats(p, card), font=F12, fill=B)
        d.text((tx, y0 + 27), f"Rival still means to {duel.intent.lower()}.", font=F12, fill=B)
        y = y0 + 44
        self._pic(img, d, card_art(out, 32), tx + 1, y + 1, ("cards", out))
        d.text((tx + 40, y + 2), "SWAPPING IN, OUT GOES", font=F12B, fill=B)
        d.text((tx + 40, y + 16), f"{CARDS[out].name}: {CARDS[out].echo}"[: cols - 7], font=F12, fill=B)
        y += 36
        for ln in _wrap(ECHO[CARDS[out].echo], cols)[:2]:
            d.text((tx, y), ln, font=F12, fill=B)
            y += LINE
        y += 4
        self._pic(img, d, card_art(card, 32), tx + 1, y + 1, ("cards", card))
        d.text((tx + 40, y + 2), "WHEN IT LEAVES LATER", font=F12B, fill=B)
        d.text((tx + 40, y + 16), f"{CARDS[card].name}: {CARDS[card].echo}"[: cols - 7], font=F12, fill=B)
        y += 36
        for ln in _wrap(ECHO[CARDS[card].echo], cols)[:2]:
            d.text((tx, y), ln, font=F12, fill=B)
            y += LINE
        self._buttons(d, x0, y1 - 18, x1, ["Play card", "Back"], focused, (x0, y0))

    def _draw_leave(self, img, d, box, focused, wide):
        self._draw_duel(img, d, box, False, wide)
        x0, y0, x1, y1 = box
        self._hits = []
        bw = min(x1 - x0 - 8, 240)
        bh = 58 if (y1 - y0) >= 70 else y1 - y0 - 2
        bx0 = (x0 + x1 - bw) // 2
        by0 = y0 + max(0, (y1 - y0 - bh) // 2)
        d.rectangle([bx0 + 3, by0 + 3, bx0 + bw + 3, by0 + bh + 3], fill=B)
        d.rectangle([bx0, by0, bx0 + bw, by0 + bh], fill=Wt, outline=B, width=2)
        d.text(((2 * bx0 + bw) // 2, by0 + 6), "Leave duel?", font=F12B, fill=B, anchor="ma")
        if bh >= 50:
            self._buttons(d, bx0 + 8, by0 + bh - 24, bx0 + bw - 8, ["Keep playing", "Forfeit"], focused, (x0, y0))
        else:
            d.text(((2 * bx0 + bw) // 2, by0 + 20), "> " + ("Keep playing" if self.sel == 0 else "Forfeit"),
                   font=F12B, fill=B, anchor="ma")

    def _draw_result(self, img, d, box, focused, wide):
        x0, y0, x1, y1 = box
        won = self.duel.result
        place, person = TOWN[self.rival]
        cols = (x1 - x0) // CELL_W
        if wide:
            gfx.big_text(img, ((x0 + x1) // 2, y0 + 4), "YOU WON!" if won else "RIVAL WINS", scale=2)
            mid = (x0 + x1) // 2
            self._pic(img, d, town_art(place), mid - 52, y0 + 46, ("port_signal", Art.index("port_signal", place)),
                      frame=False)
            self._pic(img, d, town_art(person), mid + 4, y0 + 46, ("port_signal", Art.index("port_signal", person)),
                      frame=False)
            y = y0 + 104
            for ln in _wrap(self.duel.last, cols)[:4]:
                d.text((x0, y), ln, font=F12, fill=B)
                y += LINE
            self._buttons(d, x0, y1 - 18, x1, ["Return to town"], focused, (x0, y0))
        else:
            lines = [("You won!" if won else "Rival wins", F12B)] + [(ln, F12) for ln in _wrap(self.duel.last, cols)]
            for k, (text, font) in enumerate(lines[: max(1, (y1 - y0) // LINE)]):
                d.text((x0, y0 + k * LINE), text[:cols], font=font, fill=B)

    def _draw_trade(self, img, d, box, focused, wide):
        x0, y0, x1, y1 = box
        cols = (x1 - x0) // CELL_W
        if wide:
            bold_text(d, (x0, y0), "JUNE OFFERS A TRADE")
            self._pic(img, d, town_art("June"), x1 - 48, y0, ("port_signal", Art.index("port_signal", "June")),
                      frame=False)
            mid = (x0 + x1) // 2
            self._pic(img, d, card_art(4, 96), mid - 112, y0 + 26, ("cards", 4))
            self._pic(img, d, card_art(1, 96), mid + 16, y0 + 26, ("cards", 1))
            d.text((mid, y0 + 66), "<->", font=F12B, fill=B, anchor="ma")
            d.text((mid - 64, y0 + 124), "Marquee Moth", font=F12, fill=B, anchor="ma")
            d.text((mid + 64, y0 + 124), "your Low Tide", font=F12, fill=B, anchor="ma")
            d.text((x0, y0 + 144), "My Marquee Moth for your Low Tide?"[:cols], font=F12, fill=B)
            d.text((x0, y0 + 157), "We'll both keep the swap for future duels."[:cols], font=F12, fill=B)
            self._buttons(d, x0, y1 - 18, x1, ["Accept", "Keep Low Tide"], focused, (x0, y0))
        else:
            size = _fit(min(y1 - y0 - 2, (x1 - x0) // 3), [96, 48, 32, 24])
            show = 4 if self.sel == 0 else 1
            self._pic(img, d, card_art(show, size), x0 + 1, y0 + 1, ("cards", show))
            tx = x0 + size + 6
            c2 = (x1 - tx) // CELL_W
            lines = [("June: my Marquee Moth", F12B), ("for your Low Tide?", F12B),
                     ("> ACCEPT" if self.sel == 0 else "> KEEP LOW TIDE", F12B)]
            for k, (text, font) in enumerate(lines[: max(1, (y1 - y0) // LINE)]):
                d.text((tx, y0 + k * LINE), text[:c2], font=font, fill=B)

    def _draw_error(self, img, d, box, focused, wide):
        x0, y0, x1, y1 = box
        d.text((x0, y0), "Trade could not be saved", font=F12B, fill=B)
        d.text((x0, y0 + LINE), self.error[: (x1 - x0) // CELL_W], font=F12, fill=B)
