"""Your cards: what you own (each a physical copy: card id + print), your
deck, your Signal, what's unlocked, what you've won and found.

Kept in ~/.local/share/ghostink/dead-air/collection.json, apart from the card
definitions (those come from the packs) and from any duel in progress
(duel.json next to it). June's trade stays where the classic game keeps it
(~/.local/share/ghostink/dead-air-trade) and is mirrored here.
"""

import json
import os
import random
import secrets
import time
from pathlib import Path

from .. import dead_air as classic
from . import cards, engine, prints

STARTER = [0, 1, 2, 3]
WELCOME_SIGNAL = 300                 # three packs to start
PACK_COST = 100
PACK_SIZE = 5
OPEN_FROM_START = ["Port Signal", "Graveyard Shift", "Brine Banquet", "Rental Static", "Lunar Laundromat",
                   "Museum of Teeth", "Weather After Midnight"]

# Signal for using GhostPiOS: (per event, daily cap)
EARN = {
    "reader": (1, 40),       # a page read
    "writer": (1, 40),       # 25 words written
    "timer": (15, 45),       # a timer or focus session finished
    "tides": (5, 5),         # checking the tides
    "ghostie": (5, 20),      # feeding or petting Ghostie
    "web": (1, 15),          # a page read on the web
    "feeds": (1, 15),        # a post read
    "duel": (0, 200),        # wins (the amount comes with the win)
    "club": (0, 300),        # online wins
}
# Where cards hide: one chance in HIDE_ODDS per look, one find per place per day
HIDE_PLACES = {"reader": "between the pages", "web": "in this page", "feeds": "in this post",
               "gallery": "behind this picture", "shelf": "on the shelf", "writer": "in your draft"}
HIDE_ODDS = 25


def home():
    return Path.home() / ".local/share/ghostink/dead-air"


def today():
    return time.strftime("%Y-%m-%d")


class Collection:
    def __init__(self, path=None, rng=None):
        self.path = Path(path) if path else home() / "collection.json"
        self.rng = rng or random.Random()
        self.data = None
        self._mtime = None
        self.load()

    # -- keeping it --------------------------------------------------------------------------------------
    def load(self):
        try:
            self.data = json.loads(self.path.read_text(encoding="utf-8"))
            self._mtime = self.path.stat().st_mtime
        except (OSError, ValueError):
            self.data = None
        if not isinstance(self.data, dict) or "cards" not in self.data:
            self._fresh()
        self._migrate()

    def _fresh(self):
        traded = classic.traded()
        self.data = {"v": 1, "signal": WELCOME_SIGNAL, "cards": [], "deck": [], "unlocked": list(OPEN_FROM_START),
                     "wins": {}, "objectives": [], "day": today(), "today": {}, "found": [], "log": [],
                     "june_traded": traded, "club": {}}
        for cid in STARTER:
            self.add(4 if (cid == 1 and traded) else cid, "clear", "starter", save=False)
        self.data["deck"] = [c["uid"] for c in self.data["cards"]]
        self.note("Welcome to the club. 300 Signal to start: tune in a few packs.")
        self.save()

    def _migrate(self):
        d = self.data
        for k, v in (("unlocked", list(OPEN_FROM_START)), ("wins", {}), ("objectives", []), ("today", {}),
                     ("found", []), ("log", []), ("club", {}), ("deck", []), ("signal", 0), ("grants", {})):
            d.setdefault(k, v)
        # June's trade, accepted in the terminal game (or before this collection existed)
        if classic.traded() and not d.get("june_traded"):
            self._swap_for_moth()
        # cards whose pack has gone missing stay owned, but can't be played
        reg = cards.registry()
        d["deck"] = [u for u in d["deck"] if (c := self.get(u)) is not None and c["cid"] in reg][:engine.DECK_MAX]
        if d.get("day") != today():
            d["day"], d["today"], d["found"] = today(), {}, []

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)   # it holds your club card
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(self.data, separators=(",", ":")))
        os.chmod(tmp, 0o600)
        os.replace(tmp, self.path)
        self._mtime = self.path.stat().st_mtime

    def refresh(self):
        """Pick up changes another program made (the online club's helper, say)."""
        try:
            if self.path.stat().st_mtime != self._mtime:
                self.load()
        except OSError:
            pass
        if self.data.get("day") != today():
            self._migrate()

    def note(self, text):
        self.data["log"] = (self.data["log"] + [[int(time.time()), text]])[-60:]

    # -- cards --------------------------------------------------------------------------------------------
    @property
    def cards(self):
        return self.data["cards"]

    def get(self, uid):
        for c in self.data["cards"]:
            if c["uid"] == uid:
                return c
        return None

    def add(self, cid, pr="clear", source="", save=True):
        uid = secrets.token_hex(4)
        while self.get(uid):
            uid = secrets.token_hex(4)
        self.data["cards"].append({"uid": uid, "cid": int(cid), "pr": pr, "t": int(time.time()), "from": source})
        if save:
            self.save()
        return uid

    def remove(self, uid, save=True):
        c = self.get(uid)
        if c is None:
            return None
        self.data["cards"].remove(c)
        if uid in self.data["deck"]:
            self.data["deck"].remove(uid)
        if save:
            self.save()
        return c

    def grant(self, key, cid, pr="clear", source=""):
        """A card given once and only once, however often it's asked for: The
        Sixth Light's rewards go through here, keyed, so a save interrupted
        between two files can be replayed safely. Returns (uid, new)."""
        self.refresh()
        given = self.data["grants"]
        if key in given:
            return given[key], False
        uid = self.add(cid, pr, source, save=False)
        given[key] = uid
        self.save()
        return uid, True

    def grant_signal(self, key, amount):
        """Signal paid once per key, like grant(). Returns what was paid (0 the second time)."""
        self.refresh()
        given = self.data["grants"]
        if key in given:
            return 0
        given[key] = f"signal:{amount}"
        self.data["signal"] += amount
        self.save()
        return amount

    def owned(self, cid, pr=None):
        return [c for c in self.data["cards"] if c["cid"] == cid and (pr is None or c["pr"] == pr)]

    def distinct(self):
        return {c["cid"] for c in self.data["cards"]}

    def prints_owned(self):
        return {(c["cid"], c["pr"]) for c in self.data["cards"]}

    def is_new(self, cid, pr):
        return sum(1 for c in self.data["cards"] if c["cid"] == cid and c["pr"] == pr) == 1

    # -- the deck ------------------------------------------------------------------------------------------
    def deck(self):
        """Your deck as [id, print] for the rules, in draw order."""
        out = []
        for u in self.data["deck"]:
            c = self.get(u)
            if c and c["cid"] in cards.registry():
                out.append([c["cid"], c["pr"]])
        return out

    def deck_uids(self):
        return list(self.data["deck"])

    def can_add(self, uid):
        c = self.get(uid)
        if c is None or uid in self.data["deck"] or len(self.data["deck"]) >= engine.DECK_MAX:
            return False
        return all(self.get(u)["cid"] != c["cid"] for u in self.data["deck"] if self.get(u))

    def toggle_deck(self, uid):
        d = self.data["deck"]
        if uid in d:
            if len(d) > 1:
                d.remove(uid)
        elif self.can_add(uid):
            d.append(uid)
        else:
            return False
        self.save()
        return True

    def move_in_deck(self, uid, delta):
        d = self.data["deck"]
        if uid in d:
            i = d.index(uid)
            j = max(0, min(len(d) - 1, i + delta))
            d[i], d[j] = d[j], d[i]
            self.save()

    # -- June's trade ------------------------------------------------------------------------------------------
    def june_can_trade(self):
        return not self.data.get("june_traded") and bool(self.owned(1))

    def accept_june(self):
        classic.accept_trade()
        self._swap_for_moth()
        self.save()

    def _swap_for_moth(self):
        tide = sorted(self.owned(1), key=lambda c: (c["pr"] != "clear", c["uid"] not in self.data["deck"]))
        new = self.add(4, "clear", "June's trade", save=False)
        if tide:
            old = tide[0]["uid"]
            if old in self.data["deck"]:
                self.data["deck"][self.data["deck"].index(old)] = new
            self.remove(old, save=False)
        self.data["june_traded"] = True
        self.note("June took your Low Tide. Marquee Moth is yours.")

    # -- Signal, packs, rewards --------------------------------------------------------------------------------
    @property
    def signal(self):
        return self.data["signal"]

    def earn(self, source, amount=None):
        """Signal for doing something, up to that thing's daily cap. Returns what was given."""
        self.refresh()
        per, cap = EARN.get(source, (0, 0))
        amount = per if amount is None else amount
        got = self.data["today"].get(source, 0)
        give = max(0, min(amount, cap - got))
        if give:
            self.data["today"][source] = got + give
            self.data["signal"] += give
        return give

    def spend(self, n):
        if self.data["signal"] < n:
            return False
        self.data["signal"] -= n
        return True

    def unlocked(self, group):
        return group in self.data["unlocked"]

    def unlocked_rival(self, rival):
        """A league sails once you've beaten any rival of the league before it
        (the Night Ferry after Midnight Court, and so on)."""
        from . import rivals as R
        need = R.NEEDS.get(rival.league)
        return need is None or any(self.data["wins"].get(r.key) for r in R.ALL if r.league == need)

    def unlock(self, group):
        if group not in self.data["unlocked"]:
            self.data["unlocked"].append(group)
            self.note(f"{group} cards now come in packs.")
            return True
        return False

    def open_pack(self, group):
        """Five cards from `group` (the last one never a Clear print). [(uid, id, print, new)]"""
        if not self.unlocked(group) or not self.spend(PACK_COST):
            return None
        pool = cards.registry().in_group(group)
        out = []
        for n in range(PACK_SIZE):
            cid = self.rng.choice(pool)
            pr = prints.roll(self.rng, floor=(n == PACK_SIZE - 1))
            uid = self.add(cid, pr, f"pack: {group}", save=False)
            out.append((uid, cid, pr, self.is_new(cid, pr)))
        self.note(f"Tuned in a {group} pack.")
        self.save()
        return out

    def gift(self, group=None, source="", pr=None):
        """One card: from `group`, or from anything unlocked."""
        reg = cards.registry()
        pool = reg.in_group(group) if group else [i for g in self.data["unlocked"] for i in reg.in_group(g)]
        if not pool:
            return None
        cid = self.rng.choice(pool)
        pr = pr or prints.roll(self.rng)
        uid = self.add(cid, pr, source, save=False)
        return uid, cid, pr

    def hunt(self, place):
        """A look somewhere a card might be hiding. Returns (id, print) if one was."""
        self.refresh()
        if place not in HIDE_PLACES or place in self.data["found"]:
            return None
        if self.rng.randrange(HIDE_ODDS):
            return None
        got = self.gift(source=f"found {HIDE_PLACES[place]}")
        if got is None:
            return None
        self.data["found"].append(place)
        uid, cid, pr = got
        self.note(f"Found {cards.registry()[cid].name} ({prints.NAME[pr]}) {HIDE_PLACES[place]}.")
        self.save()
        return cid, pr

    def wins(self, rival):
        return self.data["wins"].get(rival.key, 0)

    def won(self, rival, level=0):
        """A win against an offline rival: Signal (more at higher heat, double for the
        first win of the day), the first win of the day a card, and unlocks."""
        from . import rivals as R
        wins = self.data["wins"]
        first_today = self.data["today"].get("win:" + rival.key, 0) == 0
        wins[rival.key] = wins.get(rival.key, 0) + 1
        self.data["today"]["win:" + rival.key] = 1
        sig = self.earn("duel", R.reward(rival, level) * (2 if first_today else 1))
        prize = self.gift(rival.group, f"beat {rival.name}") if first_today else None
        unlocked = self.unlock(rival.unlocks) if rival.unlocks else False
        self.note(f"Beat {rival.name}." + (f" +{sig} Signal." if sig else ""))
        self.save()
        return sig, prize, unlocked

    def objective(self, rival):
        """First time meeting a court rival's bonus objective: their signature card in Halftone."""
        if rival.key in self.data["objectives"]:
            return None
        self.data["objectives"].append(rival.key)
        cid = rival.face[1]
        uid = self.add(cid, "halftone", f"objective: {rival.name}", save=False)
        self.data["signal"] += 100
        self.note(f"Objective met against {rival.name}: Halftone {cards.registry()[cid].name}, +100 Signal.")
        self.save()
        return uid, cid


_shared = None


def collection():
    """The one collection for this program."""
    global _shared
    if _shared is None or _shared.path != home() / "collection.json":
        _shared = Collection()
    else:
        _shared.refresh()
    return _shared
