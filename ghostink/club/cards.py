"""Every card, from every pack.

A pack is a folder with a cards.json ({"pack", "order", "cards": [...]}) and
the sheets it names. Each card: id, name, set, attack, health, echo, and
optionally department, ordinance, seals, flavor; its art is `rect`
[x, y, w, h] on `sheet`, 96x96, one bit, black on white.

Built-in packs live in ghostink/art/dead_air/packs. More can be dropped into
~/.local/share/ghostink/dead-air/packs/<name>/. A card whose id is already
taken keeps the first definition (built-in packs load first, in their
"order"); the newcomer is skipped and listed in `collisions`.
"""

import json
import logging
from pathlib import Path
from typing import NamedTuple, Optional

from PIL import Image

log = logging.getLogger("ghostink.club")

ART = Path(__file__).resolve().parent.parent / "art" / "dead_air"
BUILTIN = ART / "packs"
ECHOES = ("Spark", "Shield", "Mend", "Recall", "Peek")      # the order Misprint turns the dial in
ECHO_TEXT = {
    "Shield": "Guard: block the next hit.",
    "Recall": "Return the last fallen ally to reserve at full health.",
    "Mend": "Heal the incoming card by 2.",
    "Spark": "Deal 1 damage to the enemy.",
    "Peek": "See the rival's next reserve and earn an Appeal.",
}
ORDINANCES = {
    # law: (department, what it costs a seal to do, how an older card beats it)
    "Toll": ("Tollhouse", "Caps a Strike with printed attack 3+ at 1 damage.",
             "Strike with 2 attack, Spark around it, or Appeal. A Guard takes the hit first, free."),
    "Embargo": ("Quarantine", "Cancels Mend when the incoming card is wounded.",
                "Mend a card at full health, or Recall instead: it sails past the clinic."),
    "Redact": ("Redaction", "Erases an unguarded Spark.",
               "Strike for the damage instead. A Spark into a Guard keeps the ink in place."),
    "Latch": ("Foreclosure", "Denies Shield to an incoming card with 2+ printed attack.",
              "Shield a 1-attack card in: Ghostie keeps its guard and its thick glass."),
    "Probate": ("Probate", "Recall returns the fallen ally at 1 HP if its max HP is over 1.",
                "Recall a 1-HP card like Marquee Moth at full, or Mend the heir later."),
    "Precedent": ("Night Court", "Cancels a swap's Echo if it repeats your last declared Echo.",
                  "Vary the effect, not the card: Spark, Shield, Spark all resolve."),
}

ABILITIES = {
    # name: (key, what it does)
    "Check Out": ("checkout", "Leaving by choice, it may declare your last fallen ally's printed Echo instead."),
    "Claim Tag": ("claim", "Leaving by choice, it may move one reserve ally to the front of the queue."),
    "Surface": ("surface", "Instead of acting, heal it by 1 (while wounded)."),
    "Crosspatch": ("crosspatch", "Leaving by choice, it may declare the incoming ally's printed Echo instead."),
    "Apogee": ("apogee", "If a Strike or Spark fells it, you pick which reserve ally comes in."),
    "Proof": ("proof", "Instead of acting, rise: its next Strike deals 1 more."),
    "Tacet": ("tacet", "Leaving by choice, it may go silently (no Echo) and give the incoming ally Rest."),
    "Wake-up Call": ("wake", "Instead of acting, move an older fallen ally to the top of the fallen pile."),
    "Callout": ("callout", "Leaving by choice, it may tag an enemy reserve card Wanted: 1 damage when it steps in."),
    "Impress": ("impress", "Leaving by choice, it may stamp its printed Echo on the incoming ally, to declare later."),
    "Dawn Passage": ("passage", "Instead of acting, pay 1 HP to trade places with your first reserve ally."),
}
ABILITY_NAME = {v[0]: k for k, v in ABILITIES.items()}


class Card(NamedTuple):
    id: int
    name: str
    set: str
    attack: int
    health: int
    echo: str
    department: str = ""
    ordinance: str = ""
    seals: int = 0
    flavor: str = ""
    pack: str = ""
    sheet: str = ""            # absolute path
    rect: tuple = (0, 0, 96, 96)
    ability: str = ""          # "checkout", "claim", "surface", "crosspatch": once per duel per copy

    @property
    def group(self):
        """What the collection browser files it under: a set, or a court department."""
        return self.department or self.set


class Registry:
    def __init__(self, dirs=None):
        self.cards = {}
        self.packs = []            # (name, order, [ids])
        self.collisions = []       # (pack, id, name, kept name)
        self.problems = []
        dirs = dirs if dirs is not None else default_dirs()
        found = []
        for base, builtin in dirs:
            if not base.is_dir():
                continue
            for d in sorted(base.iterdir()):
                f = d / "cards.json"
                if f.is_file():
                    try:
                        meta = json.loads(f.read_text(encoding="utf-8"))
                    except (OSError, ValueError) as exc:
                        self.problems.append(f"{d.name}: {exc}")
                        continue
                    found.append((0 if builtin else 1, meta.get("order", 99), d.name, d, meta, builtin))
        for _, _, _, d, meta, builtin in sorted(found, key=lambda x: x[:3]):
            self._load(d, meta, builtin)
        self.groups = []                       # browse order: sets as they first appear
        for c in sorted(self.cards.values()):
            if c.group not in self.groups:
                self.groups.append(c.group)

    def _load(self, d, meta, builtin):
        name = meta.get("pack") or d.name
        ids = []
        for raw in meta.get("cards", []):
            try:
                cid = int(raw["id"])
                echo = raw["echo"] if raw["echo"] in ECHOES else None
                if echo is None:
                    raise ValueError(f"unknown Echo {raw['echo']!r}")
                ordinance = raw.get("ordinance") or ""
                if ordinance and ordinance not in ORDINANCES:
                    raise ValueError(f"unknown ordinance {ordinance!r}")
                ability = raw.get("ability") or ""
                if ability and ability not in ABILITIES:
                    raise ValueError(f"unknown ability {ability!r}")
                sheet = (d / raw["sheet"]).resolve()
                if not builtin and d.resolve() not in sheet.parents:
                    raise ValueError("sheet outside its pack")
                card = Card(cid, str(raw["name"]), str(raw.get("set") or name), int(raw["attack"]),
                            int(raw["health"]), echo, str(raw.get("department") or ""), ordinance,
                            int(raw.get("seals") or 0), str(raw.get("flavor") or ""), name, str(sheet),
                            tuple(int(v) for v in raw.get("rect", (0, 0, 96, 96))),
                            ABILITIES[ability][0] if ability else "")
                if not (0 <= card.attack <= 9 and 1 <= card.health <= 20 and card.seals >= 0):
                    raise ValueError("stats out of range")
            except (KeyError, TypeError, ValueError) as exc:
                self.problems.append(f"{name}: card {raw.get('id', '?')}: {exc}")
                continue
            if cid in self.cards:
                self.collisions.append((name, cid, card.name, self.cards[cid].name))
                log.warning("Dead Air: %s card %d (%s) skipped: %s already has that id",
                            name, cid, card.name, self.cards[cid].pack)
                continue
            self.cards[cid] = card
            ids.append(cid)
        self.packs.append((name, meta.get("order", 99), ids))

    def __getitem__(self, cid):
        return self.cards[cid]

    def __contains__(self, cid):
        return cid in self.cards

    def __len__(self):
        return len(self.cards)

    def ids(self):
        return sorted(self.cards)

    def in_group(self, group):
        return [c.id for c in sorted(self.cards.values()) if c.group == group]

    def by_name(self, name):
        for c in self.cards.values():
            if c.name.lower() == name.lower():
                return c
        return None

    def rules_table(self):
        """The numbers the rules need, for the online club and for saving
        alongside a duel: {id: [attack, health, echo, ordinance, seals]}."""
        return {c.id: [c.attack, c.health, c.echo, c.ordinance, c.seals, c.ability] for c in self.cards.values()}


def user_packs():
    return Path.home() / ".local/share/ghostink/dead-air/packs"


def default_dirs():
    return [(BUILTIN, True), (user_packs(), False)]


_registry = None


def registry():
    global _registry
    if _registry is None:
        _registry = Registry()
    return _registry


def reload():
    global _registry
    _registry = None
    _art.clear()
    return registry()


# -- art --------------------------------------------------------------------------------------------
_sheets = {}
_art = {}


def art(cid, size=96) -> Optional[Image.Image]:
    """The card's portrait, one bit, at `size` (nearest-neighbour)."""
    key = (cid, size)
    if key not in _art:
        c = registry().cards.get(cid)
        if c is None:
            return None
        if c.sheet not in _sheets:
            try:
                with Image.open(c.sheet) as im:
                    _sheets[c.sheet] = im.convert("1")
            except OSError:
                _sheets[c.sheet] = None
        sheet = _sheets[c.sheet]
        if sheet is None:
            tile = Image.new("1", (96, 96), 1)
        else:
            x, y, w, h = c.rect
            tile = sheet.crop((x, y, x + w, y + h))
            if tile.size != (96, 96):
                tile = tile.resize((96, 96), Image.NEAREST)
        _art[key] = tile if size == 96 else tile.resize((size, size), Image.NEAREST)
    return _art[key]
