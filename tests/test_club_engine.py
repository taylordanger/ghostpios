"""Dead Air's rules: Midnight Court's own tests and smoke baseline, the
Night Ferry puzzles, the Signal variants, saving mid-duel, and the online
club's JavaScript port playing thousands of duels exactly as Python does.

Run: python3 tests/test_club_engine.py   (needs node for the port check)
"""

import json
import os
import random
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.environ["HOME"] = tempfile.mkdtemp(prefix="club-engine-")

from ghostink import dead_air as classic  # noqa: E402
from ghostink.club import cards, engine as E, prints, rivals as R  # noqa: E402

ok = True


def check(label, cond):
    global ok
    print(("ok  " if cond else "FAIL"), label)
    ok = ok and cond


reg = cards.registry()
T = E.table_from_registry(reg)


def side(ids, prs=None):
    return E.Side([[c, (prs or {}).get(c, "clear")] for c in ids], T)


def by_slot(s, cid):
    return next(i for i, d in enumerate(s.deck) if d[0] == cid)


# --- the catalog --------------------------------------------------------------------------------------------
check("354 cards: Port Signal 0-11, Strange Signal 12-161, Midnight Court 162-221, Night Ferry 222-269, "
      "After the Last Showing 270-317, Three Suns 318-353",
      reg.ids() == list(range(354)) and not reg.collisions and not reg.problems)
check("names are all different", len({c.name for c in reg.cards.values()}) == 354)
check("every card's art is on its sheet, none blank",
      all(cards.art(i).size == (96, 96) and cards.art(i).getbbox() is not None
          and 300 < cards.art(i).tobytes().count(0) * 0 + sum(bin(b).count("0") - 1 for b in cards.art(i).tobytes())
          for i in reg.ids()))
check("8 prints of each: 2,832 to collect", len(reg) * len(prints.KEYS) == 2832)

# A pack dropped in with a colliding id keeps the original.
drop = tempfile.mkdtemp()
os.makedirs(os.path.join(drop, "bootleg", "sheets"))
shutil.copy(os.path.join(cards.BUILTIN, "port_signal", "..", "..", "cards.png"), os.path.join(drop, "bootleg", "sheets"))
with open(os.path.join(drop, "bootleg", "cards.json"), "w") as fh:
    json.dump({"pack": "Bootleg", "cards": [
        {"id": 4, "name": "Fake Moth", "attack": 9, "health": 9, "echo": "Spark", "sheet": "sheets/cards.png"},
        {"id": 900, "name": "Basement Tape", "set": "Bootleg", "attack": 2, "health": 3, "echo": "Peek",
         "sheet": "sheets/cards.png", "rect": [0, 0, 96, 96]},
        {"id": 901, "name": "Escape", "attack": 1, "health": 1, "echo": "Peek", "sheet": "../../../../etc/passwd"}]},
        fh)
r2 = cards.Registry(dirs=[(cards.BUILTIN, True), (__import__("pathlib").Path(drop), False)])
check("a dropped-in pack's colliding id is skipped, the original kept",
      r2[4].name == "Marquee Moth" and r2.collisions and r2.collisions[0][1] == 4)
check("...its new cards come in", 900 in r2 and r2[900].set == "Bootleg")
check("...and a sheet outside its folder is refused", 901 not in r2 and any("901" in p for p in r2.problems))

# --- Midnight Court's own tests, on this engine --------------------------------------------------------------
a, b = side([4, 10, 2]), side([162, 163])
E.act(a, b, {"kind": "swap", "slot": 1})
check("Toll & Appeal: Peek earns an Appeal", a.appeal)
E.act(a, b, {"kind": "strike", "appeal": True})
check("...spent on Lens's strike: 4 lands, the seal stays",
      (b.hp[0], b.ink[0], a.appeal) == (1, 2, False))
E.act(a, b, {"kind": "strike"})
check("...then Toll caps a strike that still finishes it", (b.cid(b.active), b.ink[0]) == (163, 1))

a, b = side([2, 0, 1, 4]), side([172])
a.hp[1] = 2
E.act(a, b, {"kind": "swap", "slot": 1})
check("Embargo cancels Mend on a wounded card", (a.hp[1], b.ink[0]) == (2, 1))
E.act(a, b, {"kind": "swap", "slot": 2})
a.reserve.remove(3)
a.fallen.append(3)
E.act(a, b, {"kind": "swap", "slot": 0})
check("...Recall sails past it", 3 in a.reserve and b.ink[0] == 1)

a, b = side([3, 6]), side([182])
b.guard = True
E.act(a, b, {"kind": "swap", "slot": 1})
check("Redact: a Spark into a Guard keeps the ink", (b.guard, b.ink[0]) == (False, 2))
E.act(a, b, {"kind": "swap", "slot": 0})
check("...an unguarded one is erased", (b.hp[0], b.ink[0]) == (5, 1))
E.act(a, b, {"kind": "strike"})
check("...a strike still lands", b.hp[0] == 3)

a, b = side([5, 0, 4]), side([192])
E.act(a, b, {"kind": "swap", "slot": 1})
check("Latch lets Shield into a 1-attack card", (a.guard, b.ink[0]) == (True, 2))
E.act(a, b, {"kind": "swap", "slot": 2})
check("...and denies it to a 3-attack one", (a.guard, b.ink[0]) == (False, 1))

for fallen, ink in ((4, 2), (10, 1)):
    a, b = side([1, 0, fallen]), side([202])
    a.reserve.remove(2)
    a.fallen.append(2)
    E.act(a, b, {"kind": "swap", "slot": 1})
    check(f"Probate: {T[fallen]['n']} returns at 1 HP, seals {ink}", (a.hp[2], b.ink[0]) == (1, ink) and 2 in a.reserve)

a, b = side([3, 6, 5]), side([212])
E.act(a, b, {"kind": "swap", "slot": 1})
E.act(a, b, {"kind": "strike"})
E.act(a, b, {"kind": "swap", "slot": 2})
check("Precedent: a strike between doesn't clear the memory", (b.hp[0], b.ink[0]) == (3, 1))
E.act(a, b, {"kind": "swap", "slot": 0})
E.act(a, b, {"kind": "swap", "slot": 1})
check("...varying the Echo gets through", (b.hp[0], b.ink[0]) == (2, 1))

a, b = side([1]), side([162, 163])
E.act(a, b, {"kind": "contest"})
E.act(b, a, {"kind": "swap", "slot": 1})
E.act(b, a, {"kind": "swap", "slot": 0})
check("seals don't refresh on the bench", b.ink[0] == 1)
E.act(a, b, {"kind": "contest"})
check("...and at zero the law goes dark", b.law() is None)

a, b = side([4, 9]), side([162])
E.act(a, b, {"kind": "swap", "slot": 1})
E.act(a, b, {"kind": "swap", "slot": 0})
try:
    E.act(a, b, {"kind": "swap", "slot": 99, "appeal": True})
    bad = False
except E.Illegal:
    bad = True
check("an illegal move is refused and spends nothing", bad and a.appeal)

rng = random.Random(1762)
wins = losses = timeouts = 0
for match in range(1200):
    start = 162 + (match % 6) * 10
    old = side(rng.sample(range(162), 5))
    court = side(rng.sample(range(start, start + 10), 5))
    actor, enemy = (old, court) if (match // 6) % 2 else (court, old)
    for turn in range(400):
        move = {"kind": "strike"} if rng.random() < 0.70 or not actor.reserve else \
            {"kind": "swap", "slot": rng.choice(actor.reserve)}
        move["appeal"] = bool(actor.appeal and enemy.law() and rng.random() < 0.6)
        E.act(actor, enemy, move)
        if enemy.active is None:
            wins += actor is court
            losses += actor is old
            break
        actor, enemy = enemy, actor
    else:
        timeouts += 1
check(f"Midnight Court's smoke baseline: Court {wins}, legacy {losses}, draws {timeouts} (907/293/0)",
      (wins, losses, timeouts) == (907, 293, 0))

# --- The Night Ferry -------------------------------------------------------------------------------------------
me, foe = side([223, 4, 3, 10]), side([212, 213])
me.last_echo = "Spark"
me.reserve.remove(1)
me.fallen.append(1)
text = E.act(me, foe, {"kind": "swap", "slot": 2, "ability": "checkout"})
check("Check Out: Femur Flutist borrows the fallen Moth's Peek and earns an Appeal",
      "declares Peek" in text and me.appeal and me.used[0])
me2, foe2 = side([222, 4, 3]), side([212])
me2.reserve.remove(1)
me2.fallen.append(1)
me2.last_echo = "Peek"
text = E.act(me2, foe2, {"kind": "swap", "slot": 2, "ability": "checkout"})
check("...the Magistrate still stops two declared Peeks in a row", "Precedent canceled" in text and foe2.ink[0] == 1
      and me2.used[0])
try:
    E.act(me2, foe2, {"kind": "swap", "slot": 0, "ability": "checkout"})
    again = True
except E.Illegal:
    again = False
check("...and the use is spent even though it was canceled", not again)

me, foe = side([234, 4, 2, 10]), side([8])
text = E.act(me, foe, {"kind": "swap", "slot": 1, "ability": "claim", "claim": 3})
E.act(foe, me, {"kind": "strike"})
check("Claim Tag: Lens moves up; the rival's lethal strike brings Lens in for free",
      "Lighthouse Lens is next" in text and me.cid(me.active) == 10)
me, foe = side([234, 4, 2, 10]), side([8])
E.act(me, foe, {"kind": "swap", "slot": 1, "ability": "claim", "claim": 2})
check("...a claim that changes nothing keeps the use", me.used[0] is False)

aq = next(c for c in reg.in_group("Dream Aquarium") if T[c]["h"] == 4)
me, foe = side([aq, 1]), side([172])
me.hp[0] = 2
text = E.act(me, foe, {"kind": "surface"})
check("Surface heals 1 through Embargo, once", me.hp[0] == 3 and foe.ink[0] == 2 and me.used[0])
E.act(foe, me, {"kind": "strike"})
check("...and a strike for 1 is 1 (Surface protects nothing)", me.hp[0] == 2)
check("...no second Surface", not any(x["kind"] == "surface" for x in E.legal(me, foe)))
check("every Dream Aquarium card has at least 2 HP", all(T[c]["h"] >= 2 for c in reg.in_group("Dream Aquarium")))

sa, sa2 = reg.in_group("Switchboard Saints")[:2]
me, foe = side([sa, 0, 5]), side([192])
text = E.act(me, foe, {"kind": "swap", "slot": 1, "ability": "crosspatch"})
check("Crosspatch: a Saint into Ghostie declares Ghostie's Shield, past Latch", me.guard and foe.ink[0] == 2)
me, foe = side([sa, 0, sa2, 5]), side([212])
E.act(me, foe, {"kind": "swap", "slot": 1, "ability": "crosspatch"})
text = E.act(me, foe, {"kind": "swap", "slot": 2})
check("...and Precedent cancels a repeated Shield", "Precedent canceled the repeated Shield" in text)
check("forced entry never triggers an ability", not any(me.used[i] for i in range(4) if i != 0))

# --- prints ------------------------------------------------------------------------------------------------------
a, b = side([10]), side([13, 14], {13: "static"})
E.act(a, b, {"kind": "strike"})
check("Static: the first damage is 1 less", b.hp[0] == T[13]["h"] - 3)
check("Broadcast: +1 max HP", side([13], {13: "broadcast"}).hp[0] == T[13]["h"] + 1)
check("Misprint: the next Echo on the dial", side([3], {3: "misprint"}).echo(0) == "Shield")
a, b = side([2], {2: "halftone"}), side([1])
E.act(a, b, {"kind": "strike"})
E.act(a, b, {"kind": "strike"})
check("Halftone: the first strike deals 1 more", b.hp[0] == 5 - 3 - 2)
a, b = side([10]), side([4, 1, 2], {4: "negative"})
E.act(a, b, {"kind": "strike"})
check("Negative: Afterimage fires the fallen card's Echo (Peek: an Appeal)", b.appeal)
a, b = side([10, 1]), side([4, 1], {4: "ghost"})
E.act(a, b, {"kind": "strike"})
check("Ghost: Haunt hits back for 1", a.hp[0] == 4)
a, b = side([4], {4: "ghost"}), side([10])
E.act(b, a, {"kind": "strike"})
check("...but not when it was the last card", b.hp[0] == 5 and a.active is None)
a, b = side([10], {10: "night"}), side([162])
E.act(a, b, {"kind": "strike"})
check("Night Print: Contempt walks through Toll", b.hp[0] == 1 and b.ink[0] == 2)

# --- After the Last Showing ---------------------------------------------------------------------------------------------
def first(group, **want):
    return next(c for c in reg.in_group(group) if all(T[c][k] == v for k, v in want.items()))


apo = first("The Municipal Planetarium", h=1) if any(T[c]["h"] == 1 for c in reg.in_group("The Municipal Planetarium")) \
    else first("The Municipal Planetarium")
me, foe = side([apo, 4, 2, 10]), side([10])
me.hp[0] = 1
me.set_prefer(3)
text = E.act(foe, me, {"kind": "strike"})
check("Apogee: felled by a Strike, Lighthouse Lens comes in from the back, not the frail Moth",
      me.cid(me.active) == 10 and me.used[0] and "Apogee" in text and me.reserve == [1, 2])
me, foe = side([apo, 4, 10]), side([10])
me.hp[0] = 1
me.set_prefer(1)
E.act(foe, me, {"kind": "strike"})
check("...choosing the usual first ally spends nothing", me.cid(me.active) == 4 and not me.used[0])
me, foe = side([apo, 4, 10]), side([212])
try:
    me.set_prefer(0)
    refused = False
except E.Illegal:
    refused = True
check("...and pointing Apogee at a card that isn't in reserve (the active one) is refused", refused)

ram = reg.by_name("Rolling Pin Ram").id
me, foe = side([ram, 1]), side([162])                  # a Toll clerk
text = E.act(me, foe, {"kind": "proof"})
check("Proof: Rolling Pin Ram rises", me.risen == 0 and me.used[0])
E.act(me, foe, {"kind": "strike"})
check("...and its printed 2 hits for 3 through Toll, no seal spent", foe.hp[0] == 5 - 3 and foe.ink[0] == 2)
me, foe = side([ram, 1]), side([5])
E.act(me, foe, {"kind": "proof"})
foe.guard = True
E.act(me, foe, {"kind": "strike"})
check("...a Guard absorbs the whole risen hit, and Risen is spent", foe.hp[0] == 3 and me.risen is None)
me, foe = side([ram, 1]), side([5])
E.act(me, foe, {"kind": "proof"})
E.act(me, foe, {"kind": "swap", "slot": 1})
check("...swapping out discards Risen", me.risen is None)

mus = first("The Submerged Orchestra", e="Spark")
me, foe = side([mus, 0]), side([182, 5])                # a Redact clerk
text = E.act(me, foe, {"kind": "swap", "slot": 1, "ability": "tacet"})
check("Tacet: the Spark musician leaves in silence; Redact keeps its seal", foe.ink[0] == 2 and me.rest == 1
      and me.last_echo is None and "Tacet" in text)
E.act(foe, me, {"kind": "strike"})
check("...a strike for 2: Rest takes one, Ghostie's glass the other", me.hp[1] == 4 and me.rest is None)
me, foe = side([mus, 0]), side([182, 5])
try:
    me.appeal = True
    E.act(me, foe, {"kind": "swap", "slot": 1, "ability": "tacet", "appeal": True})
    both = True
except E.Illegal:
    both = False
check("...Tacet and an Appeal can't go together", not both)
me, foe = side([mus, 2]), side([3])
me.last_echo = "Spark"
E.act(me, foe, {"kind": "swap", "slot": 1, "ability": "tacet"})
E.act(foe, me, {"kind": "swap", "slot": 0}) if foe.reserve else None
check("...silence leaves the Echo memory alone", me.last_echo == "Spark")

bell = first("The Motel of Unrung Bells")
me, foe = side([bell, 10, 4, 1]), side([202])            # Probate
me.reserve = [3]
me.fallen = [1, 2]                                       # Lens fell before Moth
text = E.act(me, foe, {"kind": "wake", "target": 1})
check("Wake-up Call: Lens moves to the top of the fallen pile", me.fallen == [2, 1] and me.used[0])
check("...only one card down? no call", not any(x["kind"] == "wake" for x in E.legal(side([bell, 1]), foe)))

# --- Three Suns ------------------------------------------------------------------------------------------------------------
cow = first("Last Spur Line")
me, foe = side([0, 4]), side([cow, 2])
E.act(foe, me, {"kind": "swap", "slot": 1, "ability": "callout", "target": 1})
check("Callout tags Marquee Moth Wanted", me.wanted[1] and foe.used[0])
text = E.act(me, foe, {"kind": "swap", "slot": 1})       # Ghostie out: Shield, then Moth steps in Wanted
check("check 1: a Wanted Moth enters on Ghostie's Shield and stays at 1 HP; Wanted and Guard are gone",
      me.hp[1] == 1 and not me.wanted[1] and not me.guard and "Wanted! Guard absorbed" in text)
me, foe = side([3, 4, 2]), side([cow, 2])
E.act(foe, me, {"kind": "swap", "slot": 1, "ability": "callout", "target": 1})
text = E.act(me, foe, {"kind": "swap", "slot": 1})       # Fog Hound out: Spark first, then the Wanted hit
check("...without a Guard it falls, and the next card comes in once, no second Echo",
      me.hp[1] == 0 and me.cid(me.active) == 2 and text.count("Spark") == 1)
me, foe = side([0, 4]), side([cow, 2])
E.act(foe, me, {"kind": "swap", "slot": 1, "ability": "callout", "target": 1})
me.hp[0] = 1
E.act(foe, me, {"kind": "strike"})
check("...a Wanted card promoted by a knockout shrugs the tag off harmlessly", me.cid(me.active) == 4
      and me.hp[1] == 1 and not me.wanted[1])

fox = reg.by_name("Reed Stylus Fox").id
for use_appeal in (False, True):
    me, foe = side([fox, 2, 1]), side([212])            # the Magistrate: Precedent
    me.last_echo = "Spark"
    text = E.act(me, foe, {"kind": "swap", "slot": 1, "ability": "impress"})
    first_ok = "Peek: Appeal ready" in text and me.appeal and me.impress[1] == "Peek"
    text = E.act(me, foe, {"kind": "swap", "slot": 2, "stamp": True, "appeal": use_appeal})
    if use_appeal:
        check("check 2: ...with the Appeal, the stamped Peek resolves; the impression is erased", first_ok
              and "Peek: Appeal ready" in text and me.impress[1] is None)
    else:
        check("check 2: Reed Stylus Fox stamps a Peek that resolves; declaring the stamped Peek next is a repeat, "
              "canceled", first_ok and "Precedent canceled the repeated Peek" in text and me.impress[1] is None)
me, foe = side([fox, 2, 1]), side([5])
me.impress[1] = "Spark"                                  # Bell Buoy already carries an impression
try:
    E.act(me, foe, {"kind": "swap", "slot": 1, "ability": "impress"})
    twice = True
except E.Illegal:
    twice = False
check("...no stamping a card that already carries an impression", not twice and not me.used[0])

tug = reg.by_name("Scarab Star Tug").id
me, foe = side([tug, 4]), side([cow, 2])
E.act(foe, me, {"kind": "swap", "slot": 1, "ability": "callout", "target": 1})
me.hp[0] = 2
me.guard = True
ink0 = list(foe.ink)
text = E.act(me, foe, {"kind": "passage"})
check("check 3: Dawn Passage leaves the Tug in reserve at 1 HP without Guard; Moth enters unharmed, Wanted clears",
      me.reserve == [0] and me.hp[0] == 1 and not me.guard and me.cid(me.active) == 4 and me.hp[1] == 1
      and not me.wanted[1] and foe.ink == ink0)
me, foe = side([tug, 4]), side([5])
me.hp[0] = 1
before = json.dumps(me.state())
try:
    E.act(me, foe, {"kind": "passage"})
    allowed = True
except E.Illegal:
    allowed = False
check("...retried at 1 HP: unavailable, nothing changed", not allowed and json.dumps(me.state()) == before)

# --- rivals, heat, saving ------------------------------------------------------------------------------------------
check("Heat: +1 HP per level, extra cards from Heat 2",
      E.Side(R.deck(R.BY_KEY["curator"], level=3), T, bonus=R.bonus(R.BY_KEY["curator"], 3)).hp[0]
      == T[113]["h"] + 1 + 3 and len(R.deck(R.BY_KEY["curator"], level=3)) == 7)
d = E.RivalDuel([[0, "clear"], [10, "static"], [222, "clear"]], R.deck(R.BY_KEY["magistrate"], level=2), T, seed=9,
                bonus=2)
for _ in range(3):
    d.act(E.legal(d.player, d.enemy)[0])
saved = json.loads(json.dumps(d.state()))
back = E.RivalDuel(None, None, T, state=saved)
check("a duel saves mid-way and comes back the same", back.state() == d.state() and back.intent == d.intent)
for _ in range(5):
    if d.over:
        break
    mv = E.legal(d.player, d.enemy)[-1]
    t1, t2 = d.act(mv), back.act(mv)
    if t1 != t2:
        break
check("...and plays on the same", d.state() == back.state())
old_save = json.loads(json.dumps(d.state()))
for s in (old_save["player"], old_save["enemy"]):
    s.pop("used")
    s.pop("bonus")
check("an older save without the newer fields still loads", E.RivalDuel(None, None, T, state=old_save).player.used
      == [False] * 3)

# The classic three play as they always have.
classic_ok = True
for rival in range(3):
    for traded in (False, True):
        for seed in range(30):
            r1 = random.Random(seed)
            cd = classic.Duel(rival, traded, r1)
            r2_ = random.Random(seed)
            pd, rd = classic.decks(rival, traded)
            nd = E.RivalDuel([[c, "clear"] for c in pd], [[c, "clear"] for c in rd], T, policy="classic", rng=r2_)
            pick = random.Random(seed * 3)
            while not cd.over:
                if cd.player.reserve and pick.random() < 0.3:
                    k = pick.randrange(len(cd.player.reserve))
                    cd.play(cd.player.reserve[k])
                    nd.act({"kind": "swap", "slot": nd.player.reserve[k]})
                else:
                    cd.strike()
                    nd.act({"kind": "strike"})
            same_play = (cd.result == nd.result and [max(0, cd.player.hp[c]) for c in pd] == nd.player.hp
                         and [max(0, cd.enemy.hp[c]) for c in rd] == nd.enemy.hp and cd.turn == nd.turn)
            classic_ok = classic_ok and same_play
check("June, Kit and Wren play exactly as in the classic game (180 duels)", classic_ok)

# --- the JavaScript port -----------------------------------------------------------------------------------------
node = shutil.which("node")
cards_json = os.path.join(ROOT, "server", "src", "cards.json")
subprocess.run([sys.executable, os.path.join(ROOT, "server", "build_cards.py")], check=True, capture_output=True)
with open(cards_json) as fh:
    check("server/src/cards.json matches the packs", {int(k): v for k, v in json.load(fh).items()} == T)


def canon(v):
    return json.loads(json.dumps(v, sort_keys=True))


def with_prefer(action, side, pick):
    """Now and then the mover also names who Apogee should bring in."""
    if (pick >> 8) % 4 == 0 and side.reserve:
        return dict(action, prefer=side.reserve[(pick >> 10) % len(side.reserve)])
    return action


if not node:
    print("skip the JavaScript port (no node)")
else:
    rng = random.Random(2026)
    ids = reg.ids()
    vectors, expected = [], []
    for n in range(3000):
        def deck():
            return [[c, rng.choice(prints.KEYS) if rng.random() < 0.4 else "clear"]
                    for c in rng.sample(ids, rng.randint(1, 5))]
        mode = "rival" if n % 2 else "match"
        picks = [rng.randrange(1 << 16) for _ in range(230 if n % 50 == 0 else 120)]
        vec = {"mode": mode, "decks": [deck(), deck()], "seed": rng.randrange(1 << 32),
               "policy": "classic" if n % 10 == 1 else "smart", "bonus": rng.randint(0, 3), "first": n % 2,
               "picks": picks}
        steps = []
        if mode == "rival":
            dd = E.RivalDuel(vec["decks"][0], vec["decks"][1], T, seed=vec["seed"], policy=vec["policy"],
                             bonus=vec["bonus"])
            steps.append({"text": dd.last, "state": canon(dd.state()), "intent": dd.intent_text()})
            for p in picks:
                if dd.over:
                    break
                opts = E.legal(dd.player, dd.enemy)
                text = dd.act(with_prefer(opts[p % len(opts)], dd.player, p))
                steps.append({"text": text, "state": canon(dd.state()), "intent": "" if dd.over else dd.intent_text()})
        else:
            m = E.Match(vec["decks"][0], vec["decks"][1], T, first=vec["first"])
            steps.append({"text": m.last, "state": canon(m.state())})
            for p in picks:
                if m.result is not None:
                    break
                sd = m.to_move
                opts = E.legal(m.sides[sd], m.sides[1 - sd])
                text = m.act(sd, with_prefer(opts[p % len(opts)], m.sides[sd], p))
                steps.append({"text": text, "state": canon(m.state())})
        vectors.append(vec)
        expected.append(steps)
    vf = tempfile.mktemp(suffix=".json")
    with open(vf, "w") as fh:
        json.dump(vectors, fh)
    out = subprocess.run([node, os.path.join(ROOT, "server", "test", "replay.mjs"), vf], capture_output=True,
                         text=True, timeout=300)
    got = json.loads(out.stdout) if out.returncode == 0 and out.stdout else None
    total = sum(len(s) for s in expected)
    first_diff = None
    if got:
        for n, (a_, b_) in enumerate(zip(expected, got)):
            if a_ != b_:
                k = next((i for i, (x, y) in enumerate(zip(a_, b_)) if x != y), min(len(a_), len(b_)))
                first_diff = (n, k, a_[k] if k < len(a_) else None, b_[k] if k < len(b_) else None)
                break
    if first_diff:
        n, k, x, y = first_diff
        print("   first difference: duel", n, "step", k)
        print("   python:", json.dumps(x)[:600])
        print("   js:    ", json.dumps(y)[:600])
    check(f"engine.js plays 3,000 random duels ({total:,} steps) exactly as engine.py",
          got is not None and len(got) == len(expected) and first_diff is None)
    if out.returncode:
        print(out.stderr[-2000:])

print("\nALL PASSED" if ok else "\nFAILURES")
sys.exit(0 if ok else 1)
