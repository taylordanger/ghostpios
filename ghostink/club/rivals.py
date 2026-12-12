"""Who you can duel offline, what they play, and what beating them earns.

Port Signal: June, Kit and Wren, as they always were (classic decks, classic
play). Midnight Court: the six encounter recipes from the rulebook, each with
its bonus objective. Strange Signal: a boss for each of the six sets.
"""

from typing import NamedTuple

from .. import dead_air as classic


class Rival(NamedTuple):
    key: str
    name: str
    role: str
    league: str            # "Port Signal", "Midnight Court", "Strange Signal"
    group: str             # the set/department their reward cards come from
    face: tuple            # ("sprite", name) Port Signal sprite, or ("card", id)
    deck: tuple            # card ids, in draw order (June's depends on the trade)
    policy: str = "smart"
    objective: str = ""
    signal: int = 25       # for a win
    unlocks: str = ""      # a pack you can tune once you've beaten them
    line: str = ""         # what they say


PORT = [
    Rival("june", "June", "cinema usher", "Port Signal", "Port Signal", ("sprite", "June"), (), "classic",
          signal=15),
    Rival("kit", "Kit", "bait shop owner", "Port Signal", "Port Signal", ("sprite", "Kit"), (), "classic",
          signal=15),
    Rival("wren", "Wren", "radio operator", "Port Signal", "Port Signal", ("sprite", "Wren"), (), "classic",
          signal=15),
]
PLACES = {"june": "Cinema", "kit": "Bait Shop", "wren": "Radio Station"}

COURT = [
    Rival("collector", "The Pier Collector", "Tollhouse", "Midnight Court", "Tollhouse", ("card", 171),
          (162, 164, 166, 168, 171), objective="Land a full-strength 3+ Strike through a live Toll.",
          signal=30, unlocks="Tollhouse"),
    Rival("nurse", "The Visiting Nurse", "Quarantine", "Midnight Court", "Quarantine", ("card", 181),
          (172, 174, 176, 178, 181), objective="Return a fallen multi-HP ally at full HP while Embargo is active.",
          signal=30, unlocks="Quarantine"),
    Rival("editor", "The Missing Editor", "Redaction", "Midnight Court", "Redaction", ("card", 191),
          (182, 184, 186, 188, 191), objective="Knock out a Redact holder with a printed Spark card's ordinary Strike.",
          signal=30, unlocks="Redaction"),
    Rival("landlord", "The Last Landlord", "Foreclosure", "Midnight Court", "Foreclosure", ("card", 201),
          (192, 194, 196, 198, 201), objective="Resolve Shield into a 1-attack ally while Latch is live.",
          signal=30, unlocks="Foreclosure"),
    Rival("executor", "The Executor", "Probate", "Midnight Court", "Probate", ("card", 211),
          (202, 204, 206, 208, 211), objective="Recall Marquee Moth through Probate without spending Appeal.",
          signal=30, unlocks="Probate"),
    Rival("magistrate", "The Night Magistrate", "Night Court", "Midnight Court", "Night Court", ("card", 221),
          (212, 214, 216, 218, 221),
          objective="Resolve three swap Echos in a row against Precedent without spending Appeal.",
          signal=30, unlocks="Night Court"),
]

STRANGE = [
    Rival("manager", "The Night Manager", "Graveyard Shift", "Strange Signal", "Graveyard Shift", ("card", 36),
          (36, 14, 21, 28, 31)),
    Rival("maitre", "The Maître d' Below", "Brine Banquet", "Strange Signal", "Brine Banquet", ("card", 49),
          (49, 37, 43, 55, 61)),
    Rival("latefee", "The Late Fee", "Rental Static", "Strange Signal", "Rental Static", ("card", 65),
          (65, 62, 70, 78, 86)),
    Rival("attendant", "The Attendant", "Lunar Laundromat", "Strange Signal", "Lunar Laundromat", ("card", 91),
          (91, 89, 99, 104, 110)),
    Rival("curator", "The Curator", "Museum of Teeth", "Strange Signal", "Museum of Teeth", ("card", 113),
          (113, 116, 122, 130, 135)),
    Rival("forecaster", "The Forecaster", "Weather After Midnight", "Strange Signal", "Weather After Midnight",
          ("card", 161), (161, 138, 145, 153, 157)),
]

FERRY = [
    Rival("librarian", "The Returns Librarian", "Borrowed Bones", "The Night Ferry", "Borrowed Bones", ("card", 233),
          (222, 224, 226, 229, 233), signal=30, unlocks="Borrowed Bones"),
    Rival("porter", "The Platform Porter", "Lost Property", "The Night Ferry", "Lost Property", ("card", 245),
          (234, 236, 238, 241, 245), signal=30, unlocks="Lost Property"),
    Rival("technician", "The Sleep Technician", "Dream Aquarium", "The Night Ferry", "Dream Aquarium",
          ("card", 257), (246, 248, 250, 253, 257), signal=30, unlocks="Dream Aquarium"),
    Rival("operator", "The Third-Shift Operator", "Switchboard Saints", "The Night Ferry", "Switchboard Saints",
          ("card", 269), (258, 260, 262, 265, 269), signal=30, unlocks="Switchboard Saints"),
]

SHOWING = [
    Rival("projectionist", "The Projectionist", "Municipal Planetarium", "After the Last Showing",
          "The Municipal Planetarium", ("card", 281), (270, 272, 274, 277, 281), signal=35,
          unlocks="The Municipal Planetarium"),
    Rival("flourghost", "The Flour Ghost", "Phantom Bakery", "After the Last Showing", "The Phantom Bakery",
          ("card", 293), (282, 284, 286, 289, 293), signal=35, unlocks="The Phantom Bakery"),
    Rival("maestro", "The Drowned Maestro", "Submerged Orchestra", "After the Last Showing",
          "The Submerged Orchestra", ("card", 305), (294, 296, 298, 301, 305), signal=35,
          unlocks="The Submerged Orchestra"),
    Rival("auditor", "The Night Auditor", "Motel of Unrung Bells", "After the Last Showing",
          "The Motel of Unrung Bells", ("card", 317), (306, 308, 310, 313, 317), signal=35,
          unlocks="The Motel of Unrung Bells"),
]

SUNS = [
    Rival("marshal", "Marshal Vale", "of the Last Spur", "Three Suns", "Last Spur Line", ("card", 329),
          (318, 321, 323, 326, 329), signal=40, unlocks="Last Spur Line",
          line="The train can lose a wheel. It cannot lose tomorrow."),
    Rival("keeper", "Keeper of the West Canal", "The Clay Archive", "Three Suns", "The Clay Archive", ("card", 341),
          (330, 333, 335, 338, 341), signal=40, unlocks="The Clay Archive",
          line="Break the seal if you like. First tell me whose thumb made it."),
    Rival("pilot", "Pilot of the Seventh Dawn", "Tomorrow's Necropolis", "Three Suns", "Tomorrow's Necropolis",
          ("card", 353), (342, 345, 347, 350, 353), signal=40, unlocks="Tomorrow's Necropolis",
          line="We flew backward for nine centuries. Please tell me the freight office is open."),
]

ALL = PORT + STRANGE + COURT + FERRY + SHOWING + SUNS
# A league sails once you've beaten any rival of the one before it.
NEEDS = {"The Night Ferry": "Midnight Court", "After the Last Showing": "The Night Ferry",
         "Three Suns": "After the Last Showing"}
BY_KEY = {r.key: r for r in ALL}
LEAGUES = ["Port Signal", "Strange Signal", "Midnight Court", "The Night Ferry", "After the Last Showing",
           "Three Suns"]


MAX_HEAT = 3
# Heat: every win makes the rematch harder. Each level gives every rival card
# +1 max HP; from Heat 2 they bring extra cards from their set.
BASE_PRINT = {"Strange Signal": "broadcast"}


def heat(rival, wins):
    """0 to MAX_HEAT. Port Signal's classic rivals never heat up."""
    return 0 if rival.league == "Port Signal" else min(MAX_HEAT, wins)


def extras(rival, level):
    from . import cards
    pool = [i for i in cards.registry().in_group(rival.group) if i not in rival.deck]
    out = []
    for k in range(max(0, level - 1)):
        if pool:
            c = pool[(k * 7 + 3) % len(pool)]
            if c not in out:
                out.append(c)
    return out


def deck(rival, traded=None, level=0):
    """The rival's cards in draw order, as [id, print], at heat `level`."""
    if rival.league == "Port Signal":
        traded = classic.traded() if traded is None else traded
        ids = classic.decks(["june", "kit", "wren"].index(rival.key), traded)[1]
        return [[i, "clear"] for i in ids]
    pr = BASE_PRINT.get(rival.league, "clear")
    return [[i, pr] for i in list(rival.deck) + extras(rival, level)]


def bonus(rival, level):
    """Extra max HP on each of the rival's cards at this heat."""
    return 0 if rival.league == "Port Signal" else max(0, min(MAX_HEAT, level))


def reward(rival, level):
    """Signal for a win at this heat."""
    return rival.signal + rival.signal * level // 2


# -- the bonus objectives, checked against what each action did ---------------------------------------------
def objective_met(rival, duel):
    """Did your last action (duel.mine) meet this rival's bonus objective?"""
    k = rival.key
    if k == "magistrate":
        return duel.streak >= 3
    for e in duel.mine:
        if k == "collector" and e["k"] == "strike" and e["attack"] >= 3 and e["live"] == "Toll" \
                and not e["capped"] and not e["guarded"]:
            return True
        if k == "nurse" and e["k"] == "echo" and e["resolved"] and e.get("recalled") is not None \
                and e.get("full") and e.get("multi") and e["live"] == "Embargo":
            return True
        if k == "editor" and e["k"] == "strike" and e["ko"] and e["printed_echo"] == "Spark" \
                and e["target_o"] == "Redact":
            return True
        if k == "landlord" and e["k"] == "echo" and e["resolved"] and e["echo"] == "Shield" \
                and e["incoming_attack"] == 1 and e["live"] == "Latch":
            return True
        if k == "executor" and e["k"] == "echo" and e["resolved"] and e.get("recalled") == 4 \
                and e.get("full") and e["live"] == "Probate" and not e["appeal"]:
            return True
    return False
