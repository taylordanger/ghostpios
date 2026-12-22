"""The Sixth Light: Dead Air's story campaign.

Six kids fall asleep on a ferry and wake inside the dream of something huge
and lost. The design lives in ghostink/art/dead_air/sixth_light/ (STORY.md,
START_HERE.md, data/campaign.json, the maps and the art); this is the part
that runs it: the map graph and its gates, the events, saving, the duels
(the same engine.RivalDuel the town plays) and the rewards.

Progress is ~/.local/share/ghostink/dead-air/sixth-light.json. Cards won here
go into the one collection everybody shares (collection.json), through
Collection.grant, keyed, so each one arrives exactly once even if the
program dies between writing the two files. Starting a new campaign resets
the story, never the cards.
"""

import json
import os
import random
import time
import zlib
from pathlib import Path

from .. import dead_air as classic
from . import cards as C
from . import collection as COL
from . import engine as E

DIR = Path(classic.__file__).resolve().parent / "art" / "dead_air" / "sixth_light"
SAVE_VERSION = 1

TACTICS = (("Teach Strike", "lesson"), ("Announce Strike", "announce"), ("If an ally has fallen", "recall"),
           ("Spend a shielded", "shield"), ("Favor outgoing Spark", "spark"), ("Favor Mend", "mend"),
           ("Favor Peek", "peek"))
FRIENDS = ("nell", "milo", "inez", "dev", "luz")
FRIEND_NAME = {f: f.title() for f in FRIENDS}
SERVICE = {"nell": "Routes", "milo": "Reel", "inez": "Rosters", "dev": "Lens", "luz": "Deck & trades"}
LENSES = (("floodmark", "Floodmark"), ("silverback", "Silverback"), ("carrier", "Carrier"),
          ("calcite", "Calcite"), ("writglass", "Writ Glass"), ("keel", "Keel Prism"), ("wick", "Wick Prism"))
LENS_NAME = dict(LENSES)
DISTRICTS = ("flats", "row", "bluff", "hall", "bench")
STATES = ("vigil", "shelter", "imitation", "grief", "release")
# Playtest knobs. Heat: extra HP on every rival card, by role (the town's Heat, the
# same rule). Stall: a duel nobody can win (two Ghosties shrugging off 1-attack
# hits, say) ends after this many of your moves, and more HP standing wins.
HEAT = {"tutorial": 0, "lieutenant": 0, "warden": 1, "lens keeper": 1, "dream state": 2}
DREAM_LIEUTENANT_HEAT = 1
STALL = 100

# Who comes in when the district opens: the false job, from STORY.md
INTRO = {
    "flats": "Nell is checking names on a ferry that never unloads. Every name, every time. Nobody gets off.",
    "row": "Milo runs the same film over and over. The class is always blinking in the last frame.",
    "bluff": "Inez keeps calling the shore. She has to, until a grown-up answers. The line never goes quiet.",
    "hall": "Dev catalogs exhibits. Whenever he closes the ledger, they vanish, so he never closes it.",
    "bench": "Luz has to prove every passenger bought a return ticket. Nobody can leave until she does.",
    "inner": "The beam opens the inner chart. Five states hold five parts of one long dream.",
    "vigil": "Glass reeds turn to follow every footstep. One enormous pupil will not close.",
    "shelter": "A rib cage wraps an artificial moon and tightens every time the moon moves.",
    "imitation": "Masks rehearse six versions of the same school photograph.",
    "grief": "An empty berth drifts between hands that keep reaching too late.",
    "release": "A young star-whale has to uncoil inside a shell of its own constellations.",
}
# What settles each state: the friend who knows the answer
LESSON = {
    "vigil": ("inez", "Inez plays the teacher's tapping once, then leaves a silence for an answer."),
    "shelter": ("nell", "Nell opens a route and lets somebody choose whether to take it."),
    "imitation": ("milo", "Milo hangs the blurred original. Sounder can remember the group without "
                          "pretending to be it."),
    "grief": ("dev", "Dev leaves one exhibit label blank, so the lost pod can still be looked for."),
    "release": ("luz", "Luz punches a seventh return ticket. Sounder gets a destination too."),
}
# Who guides you on each lens route and calls the keeper's habit
GUIDE = {"flats_vault": "nell", "row_vault": "milo", "bluff_vault": "inez", "hall_vault": "dev",
         "bench_vault": "luz", "keel_keeper": "luz", "wick_keeper": "milo"}


def tactic_key(text):
    for prefix, key in TACTICS:
        if (text or "").startswith(prefix):
            return key
    return "announce"


def save_path():
    return COL.home() / "sixth-light.json"


# ============================================================================================================
class Story:
    """campaign.json, read once: maps, nodes, gates, events."""

    _shared = None

    def __init__(self, root=None):
        self.root = Path(root or DIR)
        data = json.loads((self.root / "data" / "campaign.json").read_text(encoding="utf-8"))
        self.title = data["title"]
        self.maps = data["maps"]
        self.events = data["events"]
        extra = json.loads((self.root / "data" / "crew.json").read_text(encoding="utf-8"))
        self._add_crew(extra["crew"])
        for eid, cid in extra["faces"].items():
            self.events[eid]["face"] = cid
        self.spawn = tuple(data["spawn"])
        self.starter = list(data["starter_cards"])
        self.avatar = data["avatar"]
        self.links = []                                   # ((map, node), (map, node), frozenset(flags))
        for k, m in self.maps.items():
            for e in m["edges"]:
                self.links.append(((k, e["a"]), (k, e["b"]), frozenset(e["requires"])))
        for t in data["transfers"]:
            self.links.append((tuple(t["a"]), tuple(t["b"]), frozenset(t["requires"])))
        self.at = {}                                      # event -> (map, node)
        for k, m in self.maps.items():
            for n, v in m["nodes"].items():
                if "event" in v:
                    self.at[v["event"]] = (k, n)
        self.granted_by = {}                              # flag -> the event that grants it
        for eid, ev in self.events.items():
            for f in ev["grants"]:
                self.granted_by.setdefault(f, eid)

    def _add_crew(self, crew):
        """The small fry: each stands in a boss's room, and the boss's door counts them too."""
        for c in crew:
            m, eid = self.maps[c["map"]], c["id"]
            m["nodes"][c["node"]] = {"label": c["label"], "event": eid, "xy": m["nodes"]["fork"]["xy"]}
            m["edges"].append({"a": "fork", "b": c["node"], "requires": []})
            self.events[eid] = {"name": c["name"], "role": "small fry", "requires": self.events[c["map"] + "_a"][
                "requires"], "grants": [eid], "text": c["text"], "deck": c["deck"], "first_win_card": c["face"],
                "tactic": c["tactic"], "opening_line": c["opening_line"], "signal": c["signal"], "face": c["face"]}
            boss = self.events[c["map"] + "_boss"]
            boss["requires"] = boss["requires"] + [eid]
            for e in m["edges"]:
                if {e["a"], e["b"]} == {"seal", "boss"}:
                    e["requires"] = e["requires"] + [eid]

    def room(self, mid):
        """Everybody (and everything) in a place, in the order they stand."""
        here = {n: v["event"] for n, v in self.maps[mid]["nodes"].items() if "event" in v}
        order = ["beach", "chart", "pier", "well", "tower", "c1", "c2", "c3", "a", "b", "boss", "vault", "home"]
        return [here[n] for n in order if n in here]

    def door(self, mid):
        """Who has to be beaten before this place's boss will see you."""
        return [e for e in self.room(mid) if self.events[e]["role"] in ("small fry", "lieutenant")]

    @classmethod
    def load(cls):
        if cls._shared is None:
            cls._shared = cls()
        return cls._shared

    def node(self, loc):
        return self.maps[loc[0]]["nodes"][loc[1]]

    def label(self, loc):
        return self.node(loc)["label"]

    def number(self, loc):
        """The node's number on its map (and in the map's legend)."""
        return list(self.maps[loc[0]]["nodes"]).index(loc[1]) + 1

    def event_at(self, loc):
        return self.node(loc).get("event")

    def realm(self, mid):
        return self.maps[mid]["realm"]

    def links_from(self, loc):
        """[(destination, frozenset(flags it needs))], local edges then transfers."""
        out = []
        for a, b, req in self.links:
            if a == loc:
                out.append((b, req))
            elif b == loc:
                out.append((a, req))
        return out

    def reachable(self, flags, start=None):
        seen = {tuple(start or self.spawn)}
        todo = list(seen)
        while todo:
            here = todo.pop()
            for there, req in self.links_from(here):
                if there not in seen and req <= flags:
                    seen.add(there)
                    todo.append(there)
        return seen

    def path(self, src, dst, flags):
        """Open route from src to dst (a list of locations after src), or None."""
        src, dst = tuple(src), tuple(dst)
        prev = {src: None}
        todo = [src]
        while todo:
            here = todo.pop(0)
            if here == dst:
                out = []
                while here != src:
                    out.append(here)
                    here = prev[here]
                return out[::-1]
            for there, req in self.links_from(here):
                if there not in prev and req <= flags:
                    prev[there] = here
                    todo.append(there)
        return None

    def duels(self):
        return [e for e, ev in self.events.items() if "deck" in ev]

    def flag_name(self, flag):
        """A missing gate in words: what to do, not the internal flag."""
        if flag.startswith("friend_"):
            return "rescue " + flag[7:].title()
        if flag.startswith("lens_"):
            return LENS_NAME.get(flag[5:], flag[5:]) + " glass"
        if flag.startswith("lesson_"):
            return "settle " + flag[7:].title()
        if flag == "radio":
            return "the attendance radio"
        if flag == "chart":
            return "the class photo, turned over"
        if flag == "beam":
            return "the lit tower"
        eid = self.granted_by.get(flag)
        return "beat " + self.events[eid]["name"] if eid else flag


# ============================================================================================================
def _fresh(player, started):
    return {"v": SAVE_VERSION, "player": player, "started": started, "loc": [], "flags": [], "cleared": [],
            "seen": [], "visited": [], "deck": [], "pending": None, "outbox": [], "duel": None,
            "attempts": {}, "rematches": {}, "contract": None, "step": 0, "finished": None}


class Campaign:
    """One save of The Sixth Light, wired to the shared collection."""

    def __init__(self, col=None, path=None, story=None):
        self.story = story or Story.load()
        self.col = col or COL.collection()
        self.path = Path(path) if path else save_path()
        self.data = None
        self.load()

    # -- keeping it -------------------------------------------------------------------------------------------
    @classmethod
    def exists(cls, path=None):
        return Path(path or save_path()).exists()

    def load(self):
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = None
        if not isinstance(data, dict) or "player" not in data:
            self.data = None
            return
        fresh = _fresh(data["player"], data.get("started", 0))
        fresh.update(data)
        self.data = fresh
        self.deliver()
        self._repair_deck()

    @property
    def ready(self):
        return self.data is not None

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(self.data, separators=(",", ":")))
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, self.path)

    def start(self, name, lead, portrait, patch):
        """A new campaign (the collection stays as it is). The five starters go
        into this campaign's own deck: copies you own, or one each if you don't."""
        player = {"name": name.strip()[:16] or "Kid", "lead": lead, "portrait": int(portrait), "patch": int(patch)}
        self.data = _fresh(player, int(time.time()))
        self.data["loc"] = list(self.story.spawn)
        self.data["visited"] = [list(self.story.spawn)]
        self.data["step"] = self.step_for(set())
        taken = set()
        for cid in self.story.starter:
            have = sorted(self.col.owned(cid), key=lambda c: (c["pr"] != "clear", c["t"]))
            have = [c for c in have if c["uid"] not in taken]
            if have:
                self.data["deck"].append(have[0]["uid"])
                taken.add(have[0]["uid"])
            else:
                self.data["outbox"].append({"key": f"sl:starter:{cid}", "cid": cid, "why": "starter", "deck": True})
        self.save()
        self.deliver()
        order = {cid: i for i, cid in enumerate(self.story.starter)}
        self.data["deck"].sort(key=lambda u: order.get((self.col.get(u) or {}).get("cid"), 99))
        self.save()

    # -- cards out of the save and into the collection, exactly once -------------------------------------------
    def deliver(self):
        """Hand everything in the outbox to the collection. Each item has a key;
        the collection refuses a key it has seen, so a replay is harmless."""
        out = self.data["outbox"] if self.data else []
        if not out:
            return []
        got = []
        for item in out:
            if "signal" in item:
                self.col.grant_signal(item["key"], item["signal"])
                continue
            uid, new = self.col.grant(item["key"], item["cid"], item.get("pr", "clear"),
                                      "The Sixth Light: " + item.get("why", ""))
            if item.get("deck") and uid not in self.data["deck"] and len(self.data["deck"]) < E.DECK_MAX:
                self.data["deck"].append(uid)
            got.append((item, uid, new))
        self.data["outbox"] = []
        self.save()
        return got

    # -- the deck: your own cards, five distinct, separate from the club deck ------------------------------------
    def _repair_deck(self):
        """Cards traded away leave the deck; an empty deck gets whatever you own."""
        reg = C.registry()
        deck, seen = [], set()
        for u in self.data["deck"]:
            c = self.col.get(u)
            if c and c["cid"] in reg and c["cid"] not in seen:
                deck.append(u)
                seen.add(c["cid"])
        if not deck and not self.data["outbox"]:
            for cid in self.story.starter + sorted(self.col.distinct()):
                if len(deck) >= E.DECK_MAX:
                    break
                have = self.col.owned(cid)
                if have and cid not in seen and cid in reg:
                    deck.append(have[0]["uid"])
                    seen.add(cid)
        changed = deck != self.data["deck"]
        self.data["deck"] = deck[:E.DECK_MAX]
        if changed:
            self.save()

    def deck_uids(self):
        return list(self.data["deck"])

    def deck(self):
        out = []
        for u in self.data["deck"]:
            c = self.col.get(u)
            if c and c["cid"] in C.registry():
                out.append([c["cid"], c["pr"]])
        return out

    def can_add(self, uid):
        c = self.col.get(uid)
        d = self.data["deck"]
        if c is None or uid in d or len(d) >= E.DECK_MAX:
            return False
        return all((x := self.col.get(u)) is None or x["cid"] != c["cid"] for u in d)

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

    # -- where you are --------------------------------------------------------------------------------------------
    @property
    def flags(self):
        return set(self.data["flags"])

    @property
    def loc(self):
        return tuple(self.data["loc"])

    @property
    def map(self):
        return self.data["loc"][0]

    def cleared(self, eid):
        return eid in self.data["cleared"]

    def seen(self, key):
        return key in self.data["seen"]

    def see(self, key):
        if key not in self.data["seen"]:
            self.data["seen"].append(key)
            self.save()

    def beam(self):
        return "beam" in self.flags

    def shown(self, loc):
        """Is this place on the player's map list? Nothing of the dream before the tower is lit."""
        return self.beam() or self.story.realm(loc[0]) != "dream"

    def exits(self):
        """[(destination, missing flags)] from here; missing is empty when the way is open.
        Dream destinations stay off the list until the beam."""
        flags = self.flags
        out = []
        for there, req in self.story.links_from(self.loc):
            if not self.shown(there):
                continue
            out.append((there, sorted(req - flags)))
        return out

    def go(self, dest):
        """One step along an open route. Returns the event waiting there (or None)."""
        dest = tuple(dest)
        for there, req in self.story.links_from(self.loc):
            if there == dest and req <= self.flags:
                self.data["loc"] = list(dest)
                if list(dest) not in self.data["visited"]:
                    self.data["visited"].append(list(dest))
                self.save()
                return self.waiting()
        raise ValueError("That way isn't open.")

    def travel(self, dest):
        """Straight to anywhere reachable along open routes (Nell's routes, the warp to camp)."""
        route = self.story.path(self.loc, dest, self.flags)
        if route is None:
            raise ValueError("No open route there.")
        for step in route:
            if list(step) not in self.data["visited"]:
                self.data["visited"].append(list(step))
        self.data["loc"] = list(dest)
        self.save()
        return self.waiting()

    CAMP = ("camp", "fire")

    def can_warp(self):
        return self.loc != self.CAMP and "radio" in self.flags and self.story.path(self.loc, self.CAMP,
                                                                                 self.flags) is not None

    def waiting(self):
        """The event here, if it's open and not yet done."""
        eid = self.story.event_at(self.loc)
        if eid and self.state(eid) == "open":
            return eid
        return None

    def state(self, eid):
        if eid in self.data["cleared"]:
            return "cleared"
        if set(self.story.events[eid]["requires"]) <= self.flags:
            return "open"
        return "locked"

    def missing(self, eid):
        return sorted(set(self.story.events[eid]["requires"]) - self.flags)

    # -- the story so far -----------------------------------------------------------------------------------------
    def friends(self):
        return [f for f in FRIENDS if "friend_" + f in self.flags]

    def lenses(self):
        return [k for k, _ in LENSES if "lens_" + k in self.flags]

    def lessons(self):
        return [s for s in STATES if "lesson_" + s in self.flags]

    def step_for(self, flags):
        if "home" in flags:
            return 7
        if "beam" in flags:
            return 6 if all("lesson_" + s in flags for s in STATES) else 5
        if "chart" in flags:
            return 4 if all("lens_" + k in flags for k, _ in LENSES) else 3
        if "radio" in flags:
            return 2 if all("friend_" + f in flags for f in FRIENDS) else 1
        return 0

    def objective(self):
        f = self.flags
        step = self.step_for(f)
        return {0: "Find somebody who remembers the boat.",
                1: f"Sign your friends out: {len(self.friends())}/5.",
                2: "Turn the photo over at the Roll Call Table.",
                3: f"Recover the lens glass: {len(self.lenses())}/7.",
                4: "Light the tower. Flash your patch.",
                5: f"Settle the states: {len(self.lessons())}/5.",
                6: "Send both signals from the Beam Cradle.",
                7: "Free travel. The radio takes requests."}[step]

    def beaten(self, mid):
        """(how many of the boss's people are beaten, how many there are)."""
        door = self.story.door(mid)
        return sum(self.cleared(e) for e in door), len(door)

    def _next_in(self, mid):
        """Who to see next in a boss's room: the smallest fry still standing, then the boss."""
        for e in self.story.door(mid) + [mid + "_boss"]:
            if self.state(e) == "open":
                return e
        return None

    def next_goal(self):
        """(map, event or None, what to do) for the sign that's always on screen."""
        f, ev = self.flags, self.story.events
        step = self.step_for(f)
        if step == 0:
            return "camp", "first_duel", "Beat the Fare Gull. It's only got two cards."
        if step in (1, 5):
            names = DISTRICTS if step == 1 else STATES
            left = [m for m in names if not self.cleared(m + "_boss") and (m != "release" or self._next_in(m))]
            m = self.map if self.map in left else max(left, key=lambda k: (self.beaten(k)[0], -names.index(k)))
            e = self._next_in(m)
            place = self.story.maps[m]["title"]
            if self.map != m:
                n, of = self.beaten(m)
                who = FRIEND_NAME[self.friend_of(m + "_boss")]
                return m, e, (f"Go to {place}. {who}'s in there." if step == 1 else f"Go to {place}.") if not n else \
                    f"Go back to {place}: {of - n} left before the boss."
            if e == m + "_boss":
                return m, e, f"The door's open. Beat {ev[e]['name']}."
            return m, e, f"Beat {ev[e]['name']}."
        if step == 2:
            return "camp", "assemble_chart", "All five are home. Turn the photo over at camp."
        if step == 3:
            keepers = [e for e in ev if any(g.startswith("lens_") for g in ev[e]["grants"]) and not self.cleared(e)]
            e = min(keepers, key=lambda k: self.story.at[k][0] != self.map)
            m = self.story.at[e][0]
            return m, e, (f"Win the glass off {ev[e]['name']}." if m == self.map else
                          f"Go to {self.story.maps[m]['title'] if m != 'camp' else 'camp'}: glass, held by "
                          f"{ev[e]['name']}.")
        if step == 4:
            return "camp", "ignite", "All seven pieces. Light the tower at camp."
        if step == 6:
            return "inner", "ending", "Every state's settled. Go to the Beam Cradle."
        return self.map, None, "It's over, and it's all still here. Rematch anybody."

    def rank(self, eid):
        """Stars over somebody's head: 1 small fry, 2 lieutenants, 3 keepers, 4 bosses."""
        return {"tutorial": 1, "small fry": 1, "lieutenant": 2, "lens keeper": 3, "warden": 4,
                "dream state": 4}.get(self.story.events[eid]["role"], 0)

    @property
    def done(self):
        return "home" in self.flags

    # -- scenes ---------------------------------------------------------------------------------------------------
    def confirm(self, eid):
        """A scene, confirmed on purpose. Grants once; a second confirmation is only a memory."""
        ev = self.story.events[eid]
        if "deck" in ev or self.state(eid) != "open":
            return False
        self._grant(eid)
        if eid == "ending":
            self.data["finished"] = int(time.time())
        self.save()
        return True

    def _grant(self, eid):
        ev = self.story.events[eid]
        flags = self.data["flags"]
        for f in ev["grants"]:
            if f not in flags:
                flags.append(f)
        self.data["cleared"].append(eid)
        self.data["step"] = self.step_for(set(flags))

    # -- duels ----------------------------------------------------------------------------------------------------
    def rival_deck(self, eid):
        return [[cid, "clear"] for cid in self.story.events[eid]["deck"]]

    def boss(self, eid):
        return self.story.events[eid]["role"] in ("warden", "dream state")

    def start_duel(self, eid, mode=None):
        """A duel at this event: the first clear, a rematch, or (after the ending) a binder contract."""
        ev = self.story.events[eid]
        if "deck" not in ev:
            raise ValueError("No duel here.")
        st = self.state(eid)
        if st == "locked":
            raise ValueError("Not yet.")
        mode = mode or ("first" if st == "open" else "rematch")
        n = self.data["attempts"].get(eid, 0) + 1
        self.data["attempts"][eid] = n
        seed = zlib.crc32(f"{self.data['started']}:{eid}:{n}".encode())
        duel = E.RivalDuel(self.deck() or [[0, "clear"]], self.rival_deck(eid), E.table_from_registry(C.registry()),
                           seed=seed, policy=tactic_key(ev.get("tactic")), bonus=self.heat(eid))
        self.data["duel"] = {"event": eid, "mode": mode, "state": duel.state()}
        self.save()
        return duel

    def heat(self, eid):
        ev = self.story.events[eid]
        if ev["role"] == "small fry":            # the third one in is the tough one; three friends out and word gets round
            dream = self.story.realm(self.story.at[eid][0]) == "dream"
            return 1 if dream else (len(ev["deck"]) > 2) + (len(self.friends()) >= 3)
        if ev["role"] == "lieutenant" and self.story.realm(self.story.at[eid][0]) == "dream":
            return DREAM_LIEUTENANT_HEAT
        return HEAT.get(ev["role"], 0)

    @staticmethod
    def stall(duel):
        """End a duel that's gone on too long: more HP standing wins; a tie goes to the rival."""
        if duel.over or duel.turn < STALL:
            return False

        def standing(side):
            return sum(max(0, side.hp[i]) for i in ([side.active] if side.active is not None else []) + side.reserve)
        duel.result = standing(duel.player) > standing(duel.enemy)
        duel.last = f"{STALL} moves and nobody falls. The tide decides: more HP standing wins."
        return True

    def saved_duel(self):
        """(event, mode, RivalDuel) for a duel left mid-way, or None."""
        d = self.data and self.data.get("duel")
        if not d:
            return None
        try:
            duel = E.RivalDuel(None, None, E.table_from_registry(C.registry()), state=d["state"])
        except (KeyError, IndexError, TypeError, ValueError):
            self.data["duel"] = None
            self.save()
            return None
        return d["event"], d["mode"], duel

    def keep_duel(self, duel):
        if self.data.get("duel"):
            self.data["duel"]["state"] = duel.state()
            self.save()

    def finish_duel(self, duel):
        """The duel is over: pay out (once) and say what happened.
        {"won", "event", "mode", "card": (cid, uid) or None, "draft": [cids] or None}.
        A loss or a flight costs nothing and pays nothing. Called twice, the
        second call finds no duel and returns None."""
        d = self.data.get("duel")
        if not d or not duel.over:
            return None
        eid, mode = d["event"], d["mode"]
        ev = self.story.events[eid]
        out = {"won": bool(duel.result), "event": eid, "mode": mode, "card": None, "draft": None, "flags": []}
        self.data["duel"] = None
        if not duel.result:
            self.save()
            return out
        if mode == "first" and eid not in self.data["cleared"]:
            before = self.flags
            self._grant(eid)
            out["flags"] = sorted(self.flags - before)
            key = f"sl:first:{eid}"
            self.data["outbox"].append({"key": key, "cid": ev["first_win_card"], "why": ev["name"]})
            if ev.get("signal"):                 # small fry pay in Signal and their own card, no pick
                self.data["outbox"].append({"key": f"sl:signal:{eid}", "signal": ev["signal"], "why": ev["name"]})
                out["signal"] = ev["signal"]
            else:
                self.data["pending"] = {"event": eid, "cids": self.draft(eid), "key": f"sl:pick:{eid}"}
                out["draft"] = self.data["pending"]["cids"]
            card = ev["first_win_card"]
        else:
            n = self.data["rematches"].get(eid, 0) + 1
            self.data["rematches"][eid] = n
            con = self.data.get("contract")
            if con and con.get("event") == eid:
                card = con["cid"]
                key = f"sl:contract:{eid}:{n}"
                self.data["contract"] = None
                out["mode"] = "contract"
            else:
                card = self.rematch_card(eid)
                key = f"sl:rematch:{eid}:{n}"
            self.data["outbox"].append({"key": key, "cid": card, "why": "rematch, " + ev["name"]})
        self.save()                         # flags, cleared, step, the prize and the draft: one write
        got = self.deliver()
        uid = next((u for item, u, _ in got if item["key"] == key), None)
        out["card"] = (card, uid)
        return out

    def rematch_card(self, eid):
        """One of the rival's cards: the one you have fewest copies of."""
        deck = self.story.events[eid]["deck"]
        return min(deck, key=lambda c: (len(self.col.owned(c)), deck.index(c)))

    # -- rewards --------------------------------------------------------------------------------------------------
    def draft(self, eid):
        """Up to three unowned installed cards from the event's band; when the
        band is spent, unowned cards from anywhere; when you own everything, a
        spare of one of the rival's cards."""
        reg = C.registry()
        owned = self.col.distinct()
        lo, hi = self.story.events[eid].get("choice_band", [0, -1])
        rng = random.Random(f"{self.data['started']}:{eid}")
        band = [c for c in reg.cards if lo <= c <= hi and c not in owned]
        pick = rng.sample(band, min(3, len(band)))
        if len(pick) < 3:
            rest = [c for c in reg.cards if c not in owned and c not in pick]
            pick += rng.sample(rest, min(3 - len(pick), len(rest)))
        if not pick:
            pick = [self.rematch_card(eid)]
        return pick

    @property
    def pending(self):
        return self.data.get("pending") if self.data else None

    def pick(self, cid):
        """Take one card from the waiting draft. Returns its uid, or None if it wasn't on offer."""
        p = self.pending
        if not p or cid not in p["cids"]:
            return None
        ev = self.story.events[p["event"]]
        self.data["outbox"].append({"key": p["key"], "cid": cid, "why": "pick, " + ev["name"]})
        self.data["pending"] = None
        self.save()
        got = self.deliver()
        return next((u for item, u, _ in got if item["key"] == p["key"]), None)

    # -- after the ending -----------------------------------------------------------------------------------------
    def bosses(self):
        return [e for e in self.story.duels() if self.boss(e)]

    def set_contract(self, cid, eid):
        if not self.done or eid not in self.bosses() or not self.cleared(eid) or cid not in C.registry():
            return False
        self.data["contract"] = {"cid": int(cid), "event": eid}
        self.save()
        return True

    # -- what's left to watch -------------------------------------------------------------------------------------
    def unseen_aftermath(self):
        """Cleared events whose aftermath (a rescue, a lens, a lesson, the radio) hasn't played yet."""
        out = []
        for eid in self.data["cleared"]:
            if self.aftermath(eid) and not self.seen("after:" + eid):
                out.append(eid)
        return out

    def aftermath(self, eid):
        g = self.story.events[eid]["grants"]
        for f in g:
            if f == "radio":
                return "radio"
            if f.startswith("friend_"):
                return "rescue"
            if f.startswith("lens_"):
                return "lens"
            if f.startswith("lesson_"):
                return "lesson"
        return None

    def friend_of(self, eid):
        for f in self.story.events[eid]["grants"]:
            if f.startswith("friend_"):
                return f[7:]
            if f.startswith("lesson_"):
                return LESSON[f[7:]][0]
        return GUIDE.get(eid)

    def district_of(self, friend):
        for eid, ev in self.story.events.items():
            if "friend_" + friend in ev["grants"]:
                return self.story.at[eid][0]
        return None

    def guide(self, eid):
        """The friend who calls this rival's habit, if they're with you."""
        m = self.story.at[eid][0]
        f = GUIDE.get(eid) or (LESSON[m][0] if m in LESSON else None)
        if f is None:
            f = next((x for x in FRIENDS if self.district_of(x) == m), None)
        return f if f and "friend_" + f in self.flags else None

    def lens_where(self, key):
        """(map, node) of the keeper who holds this glass."""
        for eid, ev in self.story.events.items():
            if "lens_" + key in ev["grants"]:
                return self.story.at[eid]
        return None
