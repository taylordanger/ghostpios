"""The Sixth Light, Dead Air's story campaign, played on the panel.

First the whole first route, through the real launcher and screens: making a
kid, waking on the beach, fleeing and then beating the Fare Gull, a reward
offer that survives a restart and pays exactly once, the walk to Keelhook
Flats, a lost duel and its retry, quitting and resuming between the two
lieutenants (and in the middle of a duel), Conductor Brack, and Nell coming
back to camp. Then the rest of it: four more rescues, the photo turned over,
seven pieces of glass (in two different orders), the tower lit and the dream
revealed, five states settled, both signals sent, the save locked as
finished, the way home from the dream, rematches and binder contracts. Every
screen at 400x300, at 640x384 and on small panels, and the campaign's own
checker.

Frames land in /tmp/ghostink-sixthlight-test. Run: python3 tests/test_sixth_light.py
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
homes = tempfile.mkdtemp(prefix="sixthlight-")


def new_home(name):
    h = os.path.join(homes, name)
    os.makedirs(h, exist_ok=True)
    os.environ["HOME"] = h
    return h


new_home("first")

from ghostink import config as configmod  # noqa: E402
from ghostink.club import cards as C  # noqa: E402
from ghostink.club import collection as COL  # noqa: E402
from ghostink.club import engine as E  # noqa: E402
from ghostink.club import sixth_light as SL  # noqa: E402
from ghostink.shell import sixth_light as S  # noqa: E402
from ghostink.shell.keys import KeyEvent  # noqa: E402
from ghostink.shell.ui import Shell  # noqa: E402

OUT = "/tmp/ghostink-sixthlight-test"
shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(OUT)
ok = True


def check(label, cond):
    global ok
    print(("ok  " if cond else "FAIL"), label)
    ok = ok and cond


def make_shell(size=(400, 300)):
    return Shell(configmod.Config(panel="mock", inbox="off", timezone="off"), size)


shell = make_shell()


def key(name, ch=None, sh=None):
    (sh or shell).handle(KeyEvent(30, name, ch))


def snap(name, sh=None):
    sh = sh or shell
    sh.render()
    sh.img.convert("L").save(f"{OUT}/{name}.png")


def app():
    return shell.apps[shell.active]


def restart():
    """What quitting looks like: the app closes (saving), and next time the
    collection and the story are read back from disk."""
    a = app()
    shell._remove(a)
    COL._shared = None
    shell.open_app("sixthlight")
    return app()


def choose(a, opt):
    a.top.sel = a.top.options().index(opt)
    key("enter")


def play(a, seed=0, strike_only=False):
    s = a.top.session
    rng = E.Rng(seed)
    while not s.over:
        a.top.do({"kind": "strike"} if strike_only else E.choose(s.me, s.foe, rng))
    return s


def win(a, seed=0):
    """Play the duel on screen until it's won: the engine's own chooser makes
    each move, and a loss is retried from the screen after it. Returns the tries."""
    for tries in range(1, 40):
        s = play(a, seed + tries * 101)
        if s.won:
            return tries
        choose(a, "retry")
    raise AssertionError("couldn't win " + s.eid)


def through_scenes(a, name=None, limit=20):
    """Turn every page of every scene that comes up; returns the pages seen."""
    seen = []
    for n in range(limit):
        if a.screen != "scene":
            break
        top = a.top
        for p in range(len(top.pages)):
            if name and n == 0:
                snap(f"{name}-{p}")
            seen.append(top.pages[top.page])
            key("enter")
    return seen


def drawn(a, rel):
    return ("sl", rel) in a.drawn


def go(a, label):
    """Pick the way to `label` (a node on this map, or another map's title) on the map screen."""
    m = a.top
    assert a.screen == "sl-map", a.screen
    for i, o in enumerate(m.options()):
        if o[0] == "go" and m.chip(o) == label:
            m.sel = i
            key("enter")
            return True
    raise AssertionError(f"no way to {label} from {a.camp.loc}: {[m.chip(o) for o in m.options()]}")


def pick_first(a):
    assert a.screen == "sl-draft", a.screen
    cid = a.top.options()[0]
    key("enter")
    return cid


def copies(cid):
    return len(COL.collection().owned(cid))


# --- Apps > Games ---------------------------------------------------------------------------------------------
shell.open_app("apps")
apps = shell.apps[shell.active]
rows = [r[0] for r in apps.rows]
check("Apps > Games lists The Sixth Light under Dead Air, once",
      rows.count("The Sixth Light") == 1 and rows.index("Dead Air Trading Club") < rows.index("The Sixth Light")
      < rows.index("PROGRAMS"))
for _ in range(apps.pickable.index(rows.index("The Sixth Light"))):
    key("down")
key("enter")
a = app()
check("...and Enter opens it on its title", a.kind == "sixthlight" and a.screen == "sl-title")
shell._remove(apps)
snap("01-title")
col = COL.collection()
club_deck = col.deck()
check("a new story: New, What is this?, Back", a.options() == ["new", "about", "back"])
shell._dirty.clear()
key("down")
check("the screen asks to be redrawn when a key changes it", shell._dirty.is_set())
key("up")

# --- making a kid -------------------------------------------------------------------------------------------------
key("enter")
check("New story asks who you are", a.screen == "sl-create")
key("enter")                                           # lead: girl -> boy
key("down")
key("enter")
key("enter")                                           # face 3
key("down")
for ch in "Rae":
    key(ch, ch)
key("backspace")
key("e", "e")
key("down")
key("enter")                                           # patch: star
snap("02-create")
check("the portrait you picked, with your patch on its frame", drawn(a, "art/player_3.png"))
key("down")
key("enter")                                           # wake up
saved = json.loads(SL.save_path().read_text())
check("name, lead, face and patch are saved", saved["player"] == {"name": "Rae", "lead": "boy", "portrait": 3,
                                                                   "patch": 1})
camp = a.camp
check("the five starters, in order, make the story deck", [c for c, _ in camp.deck()] == [0, 3, 4, 5, 1])
check("starters you didn't own arrive once each (Ticket Phantom, Marquee Moth)",
      set(col.data["grants"]) == {"sl:starter:4", "sl:starter:5"} and copies(4) == 1 and copies(5) == 1)
check("the club's own deck is left alone", col.deck() == club_deck)

# --- waking up ----------------------------------------------------------------------------------------------------
check("the opening plays", a.screen == "scene" and len(a.top.pages) == 7)
pages = through_scenes(a, "03-opening")
check("...the teacher, your face, 3:17 in the dark, the photo and Ghostie",
      any(p.get("dark") for p in pages) and any("3:17" in p.get("text", "") for p in pages))
check("then the beach, and the Fare Gull wants your fare", a.screen == "sl-event" and a.top.eid == "first_duel"
      and camp.loc == ("camp", "beach"))
snap("04-fare-gull")
choose(a, "talk")
talk = through_scenes(a, "05-talk")
check("Talk: the gull, then Ghostie on how to play", talk[0]["who"] == "The Fare Gull"
      and "Strike" in talk[-1]["text"])
choose(a, "inspect")
snap("06-roster")
check("Inspect: the gull's two cards, in the order it plays them, and its habit",
      ("cards", 2) in a.drawn and ("cards", 4) in a.drawn and "HABIT" in " ".join(a.top.lines()))
key("enter")

# a flight pays nothing
choose(a, "duel")
check("Duel: the town's duel screen", a.screen == "duel" and a.top.session.foe_name() == "The Fare Gull")
snap("07-tutorial")
check("the tutorial coaches the first move", "STRIKE" in a.top.session.last)
key("esc")
check("Back asks: keep playing, save & leave, or flee", a.screen == "leave" and a.top.options()
      == ["keep", "save", "forfeit"])
snap("08-flee")
choose(a, "forfeit")
check("fleeing goes back to the beach with nothing paid", a.screen == "sl-map" and not camp.flags
      and camp.state("first_duel") == "open" and set(col.data["grants"]) == {"sl:starter:4", "sl:starter:5"}
      and camp.data["duel"] is None)
m = a.top
check("before the radio the only way off the beach is gated",
      [o[0] for o in m.options()] == ["event", "go", "menu"] and m.options()[1][2] == ("radio",))
snap("09-beach")
key("enter")                                            # the waiting duel comes first
bells = copies(2)
choose(a, "duel")
win(a)
check("the Fare Gull goes down", a.screen == "sl-after" and a.top.s.won)
snap("10-won")
key("enter")
check("then a pick of three", a.screen == "sl-draft" and len(a.top.options()) == 3)
offer = list(a.top.options())
check("...unowned cards from the gull's band, 12 to 36", all(12 <= c <= 36 and not col.owned(c) for c in offer))
check("the gull's own Bell Buoy was paid already, once", col.data["grants"].get("sl:first:first_duel")
      and copies(2) == bells + 1)
snap("11-draft")

# --- the offer survives a restart ---------------------------------------------------------------------------------
a = restart()
check("after a restart: Continue", a.options()[0] == "continue")
key("enter")
check("...goes straight back to the same three cards", a.screen == "sl-draft" and a.top.options() == offer)
before = copies(offer[1])
key("down")
key("enter")
col = COL.collection()
check("the pick arrives exactly once", copies(offer[1]) == before + 1 and "sl:pick:first_duel" in col.data["grants"])
check("asking for it again pays nothing", a.camp.pick(offer[1]) is None and a.camp.pick(offer[0]) is None)
camp = a.camp
check("the radio plays: five friends, five addresses", a.screen == "scene")
radio = through_scenes(a, "12-radio")
check("...and then the objective moves on", camp.objective() == "Sign your friends out: 0/5.")
d = camp.saved_duel()
check("no duel left over, nothing pending", d is None and camp.pending is None)
n_cards = len(col.cards)
camp.data["outbox"] = [{"key": "sl:first:first_duel", "cid": 2, "why": "replay"}]
camp.save()
camp.load()
check("a crash between the two saves replays harmlessly: the collection refuses a reward it already gave", len(COL.collection().cards) == n_cards
      and camp.data["outbox"] == [])

# --- to Keelhook Flats ----------------------------------------------------------------------------------------------
check("the map, with the beach done", a.screen == "sl-map" and camp.cleared("first_duel"))
snap("13-beach-done")
go(a, "Lunch Tin Camp")
check("the camp fire, with friends to visit (none yet)", ("friends",) in a.top.options())
snap("14-camp")
go(a, "Field Station")
chips = [a.top.chip(o) for o in a.top.options()]
check("the Field Station: five districts, no dream", all(t in chips for t in (
    "Keelhook Flats", "Lantern Row", "Hushwire Bluff", "Saltbone Hall", "The Tidal Bench"))
      and "The Seventh Signal" not in chips)
snap("15-field-station")
go(a, "Keelhook Flats")
check("first time in the Flats: who holds it, and what Nell's doing", a.screen == "scene"
      and "Nell" in a.top.pages[0]["text"])
through_scenes(a, "16-flats-intro")
check("...then the Trailhead", a.screen == "sl-map" and camp.loc == ("flats", "entry"))
snap("17-trailhead")
go(a, "Crossing")
go(a, "Fare Gate")
check("the Fare Gate: Roll-Call Gull waits", a.screen == "sl-event" and a.top.eid == "flats_a")

# a loss costs nothing, and offers a retry
for u in camp.deck_uids()[:]:
    if col.get(u)["cid"] != 1:
        camp.toggle_deck(u)
check("down to Low Tide alone", [c for c, _ in camp.deck()] == [1])
grants = dict(COL.collection().data["grants"])
n_cards = len(COL.collection().cards)
choose(a, "duel")
play(a, strike_only=True)
check("Low Tide alone loses to the Roll-Call Gull", a.screen == "sl-after" and not a.top.s.won)
snap("18-lost")
check("after a loss: retry, deck, camp or stay", a.top.options() == ["retry", "deck", "camp", "stay"])
check("...and nothing changed: no flags, no cards, the gull still waiting",
      "flats_a" not in camp.flags and COL.collection().data["grants"] == grants
      and len(COL.collection().cards) == n_cards and camp.state("flats_a") == "open")
choose(a, "deck")
check("Deck opens the story deck", a.screen == "deck" and a.top.holder is camp)
for _ in range(4):
    a.top.sel = a.top.options().index("add")
    key("enter")
    key("enter")
check("...where the cards go back in", len(camp.deck()) == 5)
snap("19-deck")
key("esc")
check("back to the retry", a.screen == "sl-after")
choose(a, "retry")
check("Retry starts the same duel over", a.screen == "duel" and a.top.session.eid == "flats_a")
win(a, 7)
key("enter")
pick_first(a)
check("Roll-Call Gull beaten: back at the Fare Gate", a.screen == "sl-map" and camp.loc == ("flats", "a")
      and "flats_a" in camp.flags)

# quitting between the two lieutenants
go(a, "Ward gate")
locked = [o for o in a.top.options() if o[0] == "go" and o[1] == ("flats", "boss")][0]
check("the Passenger Ledger is gated, and says by what", locked[2] == ("flats_b",)
      and "beat Bilge Piper" in a.top.describe(locked))
snap("20-ward-gate")
a = restart()
key("enter")
camp = a.camp
check("quit and come back: still at the Ward gate, the gull still beaten", a.screen == "sl-map"
      and camp.loc == ("flats", "seal") and camp.cleared("flats_a") and not camp.cleared("flats_b"))
go(a, "Bell Rope")
choose(a, "duel")
s = a.top.session
rng = E.Rng(3)
for _ in range(3):
    a.top.do(E.choose(s.me, s.foe, rng))
mid = (s.duel.turn, list(s.me.hp), list(s.foe.hp))
a = restart()
check("quit mid-duel: Continue", a.options()[0] == "continue")
key("enter")
s = a.top.session
check("...puts you back in the same duel, same move, same HP", a.screen == "duel" and s.eid == "flats_b"
      and (s.duel.turn, list(s.me.hp), list(s.foe.hp)) == mid)
camp = a.camp
win(a, 11)
key("enter")
pick_first(a)
go(a, "Ward gate")
go(a, "Passenger Ledger")
check("both halves of the ward broken: Conductor Brack", a.screen == "sl-event" and a.top.eid == "flats_boss")
snap("21-brack")
check("the warden's own art", drawn(a, "art/warden_flats.png"))
choose(a, "duel")
win(a, 5)
key("enter")
before = len(COL.collection().cards)
pick_first(a)
check("a rescue plays after the pick", a.screen == "scene" and a.top.seen == "after:flats_boss")
rescue = through_scenes(a, "22-rescue", limit=1)
check("...Brack, Nell's line, her note, the photo", [p.get("who") for p in rescue[:2]] == ["Conductor Brack", "Nell"]
      and len(rescue) == 4)
check("then: walk back to camp together?", a.screen == "sl-warp")
snap("23-warp")
key("enter")
check("Nell is back at camp with you", a.screen == "sl-map" and camp.loc == ("camp", "fire")
      and camp.friends() == ["nell"] and camp.objective() == "Sign your friends out: 1/5.")
choose(a, ("friends",))
check("at the fire: Nell's routes; the others still out", a.top.right("nell") == "Routes"
      and a.top.right("milo") == "not back yet")
snap("24-camp-friends")
key("enter")
routes = a.top.rows()
check("Nell's routes: the open duels, none of them done", routes and all(camp.state(
    camp.story.event_at(r[2])) == "open" for r in routes) and all(r[2][0] != "flats" or r[2][1] != "boss"
                                                                for r in routes))
key("esc")
key("esc")
choose(a, ("menu",))
choose(a, "photo")
snap("25-photo")
check("the class photo: you and Nell", drawn(a, "art/player_3.png") and drawn(a, "art/friend_nell.png")
      and not drawn(a, "art/friend_milo.png"))
key("esc")
key("esc")

# rematch: one card, nothing else
camp.travel(("flats", "boss"))
S.to_map(a)
flags = set(camp.flags)
prize = camp.rematch_card("flats_boss")
n = copies(prize)
m = a.top
m.sel = [o[0] for o in m.options()].index("event")
key("enter")
check("Brack again: a rematch", a.top.label("duel") == "Rematch")
choose(a, "duel")
win(a, 2)
check("a rematch pays one of their cards and nothing more", copies(prize) == n + 1 and camp.flags == flags
      and camp.pending is None)
key("enter")
check("...no pick, no second rescue", a.screen == "sl-map")
print("first route done")

# --- the other four districts -------------------------------------------------------------------------------------
def strengthen(camp):
    """What a player does with their winnings: the five best cards they own into the deck."""
    best = {}
    for c in COL.collection().cards:
        k = c["cid"]
        if k in C.registry():
            card = C.registry()[k]
            score = card.attack * 2 + card.health * 2 + (1 if not card.ability else 0)
            if k not in best or score > best[k][0]:
                best[k] = (score, c["uid"])
    top = sorted(best.values(), reverse=True)[:5]
    camp.data["deck"] = [u for _, u in top]
    camp.save()


def clear(a, eid, seed=0, name=None):
    """Walk (Nell's way) to an event and see it through: the duel, the pick, whatever plays after."""
    camp = a.camp
    camp.travel(camp.story.at[eid])
    S.to_map(a)
    through_scenes(a)
    if a.screen != "sl-event":
        m = a.top
        m.sel = [o[:2] for o in m.options()].index(("event", eid))
        key("enter")
    ev = camp.story.events[eid]
    if "deck" in ev:
        choose(a, "duel")
        win(a, seed)
        key("enter")
        pick_first(a)
    else:
        choose(a, "scene")
    return through_scenes(a, name, limit=6)


strengthen(camp)
rescues = {"flats_boss": rescue}
for district in ("row", "bluff", "hall", "bench"):
    clear(a, f"{district}_a", 1)
    clear(a, f"{district}_b", 2)
    seen = clear(a, f"{district}_boss", 3, name=f"26-rescue-{district}")
    rescues[f"{district}_boss"] = seen
    if a.screen == "sl-warp":
        choose(a, "stay")
f_by = {e: camp.friend_of(e) for e in rescues}
check("all five rescues play: warden, friend, note, photo",
      all(len(p) >= 4 and p[1]["who"] == SL.FRIEND_NAME[f_by[e]] for e, p in rescues.items()))
check("...and the fifth says to turn the photo over", "Roll Call Table" in rescues["bench_boss"][-1]["text"])
check("five friends home", camp.friends() == list(SL.FRIENDS) and camp.objective()
      == "Turn the photo over at the Roll Call Table.")
check("no lens yet: the vaults stay shut until the photo's turned",
      camp.state("flats_vault") == "locked" and camp.state("keel_keeper") == "locked")
chart = clear(a, "assemble_chart", name="27-chart")
check("the photo turned: five field notes, seven seats", "chart" in camp.flags and len(chart) == 2
      and camp.objective() == "Recover the lens glass: 0/7.")

# --- seven pieces of glass ----------------------------------------------------------------------------------------
order = ["wick_keeper", "hall_vault", "bluff_vault", "keel_keeper", "row_vault", "bench_vault", "flats_vault"]
strengthen(camp)
for k, eid in enumerate(order):
    seen = clear(a, eid, 4 + k, name="28-lens" if k == 6 else None)
    if k == 5:
        check("six of seven: the tower's still dark", camp.state("ignite") == "locked")
check("the last piece says so", "All seven" in seen[-1]["text"] and len(camp.lenses()) == 7)
check("back on the map after the last piece", a.screen == "sl-map")
choose(a, ("menu",))
choose(a, "lens")
snap("29-lens")
check("the lantern housing: all seven by name", len(a.top.hints()) == 0)
key("esc")
key("esc")

# the same seven in another order, in another home
new_home("other-order")
COL._shared = None
c2 = SL.Campaign(COL.collection())
c2.start("Jo", "girl", 5, 2)
order2 = list(reversed(order))
progress = []


def force(c, eid):
    if "deck" in c.story.events[eid]:
        d = c.start_duel(eid)
        d.result = True
        out = c.finish_duel(d)
        c.pick(out["draft"][0])
    else:
        c.confirm(eid)


for eid in ["first_duel"] + [f"{x}_{y}" for x in ("flats", "row", "bluff", "hall", "bench")
                             for y in ("a", "b", "boss")] + ["assemble_chart"]:
    force(c2, eid)
for eid in order2:
    progress.append(c2.state("ignite"))
    force(c2, eid)
check("glass in reverse order works too: the tower opens on the seventh, not before",
      progress == ["locked"] * 7 and c2.state("ignite") == "open")
new_home("first")
COL._shared = None
a = restart()
key("enter")
through_scenes(a)
camp = a.camp

# --- the tower, and what's behind the eyelid ---------------------------------------------------------------------------
camp.travel(("camp", "tower"))
S.to_map(a)
through_scenes(a)
check("before the light: no road from the Lantern Room into the dream",
      all(o[1][0] != "inner" for o in a.top.options() if o[0] == "go"))
check("...nor on Nell's routes, nor in Inez's rosters",
      all(r[2][0] in ("camp", "flats", "row", "bluff", "hall", "bench") for r in S.RoutesScreen(a).rows())
      and all(camp.story.realm(camp.story.at[r[2]][0]) == "island" for r in S.RostersScreen(a).rows()))
ignite = clear(a, "ignite", name="30-ignite")
check("the patch flashes, the eye opens, the chart turns over", "beam" in camp.flags
      and any("Inez" == p.get("who") for p in ignite) and ignite[-1]["draw"] is not None)
check("...the reveal draws the dream chart", camp.objective() == "Settle the states: 0/5.")
S.to_map(a)
check("now the Lantern Room opens onto the Lens Gate",
      any(o[0] == "go" and o[1] == ("inner", "iris") and not o[2] for o in a.top.options()))
go(a, "The Seventh Signal")
through_scenes(a, "31-inner-intro")
check("into the dream", camp.map == "inner" and camp.story.realm(camp.map) == "dream")
snap("32-inner")
go(a, "Seventh Voice")
go(a, "Nerve Junction")
chips = [a.top.chip(o) for o in a.top.options()]
release = [o for o in a.top.options() if o[0] == "go" and o[1][0] == "release"][0]
check("four states open; the Uncoiling Sky waits on the other four", release[2] and all(
    any(o[0] == "go" and o[1][0] == st and not o[2] for o in a.top.options()) for st in SL.STATES[:4]))
snap("33-junction")

# the way home from the dream
choose(a, ("camp",))
check("from the dream, Camp walks you back through the eyelid", camp.loc == ("camp", "fire"))

# --- five states ----------------------------------------------------------------------------------------------------
strengthen(camp)
for k, st in enumerate(SL.STATES):
    clear(a, f"{st}_a", 20 + k)
    clear(a, f"{st}_b", 30 + k)
    seen = clear(a, f"{st}_boss", 40 + k, name="34-lesson" if st == "release" else None)
    check(f"{st.title()} settles: {SL.LESSON[st][0].title()} knows the answer",
          any(p.get("who") == SL.FRIEND_NAME[SL.LESSON[st][0]] for p in seen))
    clear(a, f"{st}_keepsake")
check("five states settled: send both signals", camp.objective() == "Send both signals from the Beam Cradle.")

# --- the ending --------------------------------------------------------------------------------------------------------
camp.travel(("inner", "home"))
S.to_map(a)
S.arrive(a)
check("at the Beam Cradle the ending waits for you to choose it", a.screen == "sl-event"
      and a.top.label("scene") == "Send")
choose(a, "scene")
check("...and asks first", a.screen == "sl-ask")
snap("35-send")
key("enter")
ending = through_scenes(a, "36-ending")
check("both signals sent: the stern cabin, the radio, a seventh mark", "home" in camp.flags and camp.done
      and any(p.get("who") == "Here" for p in ending) and camp.data["finished"])
check("the save stays, finished; the objective is free travel", camp.objective()
      == "Free travel. The radio takes requests.")
check("sending again changes nothing", not camp.confirm("ending") and camp.data["cleared"].count("ending") == 1)
check("every event cleared, every place reachable", set(camp.data["cleared"]) == set(camp.story.events)
      and camp.story.reachable(camp.flags) == {(m, n) for m, mm in camp.story.maps.items() for n in mm["nodes"]})
camp.travel(("inner", "home"))
S.to_map(a)
choose(a, ("camp",))
check("and from the end of the dream, home to camp", camp.loc == ("camp", "fire"))

# --- after the credits ------------------------------------------------------------------------------------------------
choose(a, ("friends",))
check("the camp offers binder contracts now", "contract" in a.top.options())
choose(a, "contract")
choose(a, "card")
check("name a card: the whole binder, to pick from", a.screen == "binder")
owned = COL.collection().distinct()
want = next(c for c in C.registry().cards if c not in owned)
grp = C.registry().groups.index(C.registry()[want].group)
a.top.sel = grp
key("enter")
a.top.sel = a.top.options().index(want)
key("enter")
check("...then a boss", a.screen == "sl-contract" and a.top.cid == want)
snap("37-contract")
choose(a, "row_boss")
check("the contract's on Madame Splice", camp.data["contract"] == {"cid": want, "event": "row_boss"})
key("esc")
key("esc")
camp.travel(("row", "boss"))
S.to_map(a)
m = a.top
m.sel = [o[0] for o in m.options()].index("event")
key("enter")
choose(a, "duel")
win(a, 9)
check("win it, and the named card is yours instead of the usual prize", copies(want) == 1
      and camp.data["contract"] is None)
key("enter")

# --- every screen, every size -----------------------------------------------------------------------------------------
def every_screen(a, tag, sh):
    out = []
    camp = a.camp
    camp.travel(("flats", "seal"))
    S.to_map(a)
    tops = [S.MapScreen(a), S.EventScreen(a, "flats_boss"), S.EventScreen(a, "ignite"),
            S.RosterScreen(a, "release_boss"), S.MenuScreen(a), S.PhotoScreen(a), S.LensScreen(a),
            S.ChartScreen(a), S.CampScreen(a), S.RoutesScreen(a), S.ReelScreen(a), S.RostersScreen(a),
            S.LuzScreen(a), S.ContractScreen(a), S.TitleScreen(a), S.CreateScreen(a), S.WarpScreen(a, "luz"),
            S.SceneScreen(a, S.ignite_pages(a)), S.SceneScreen(a, S.ending_pages(a)),
            S.SceneScreen(a, S.rescue_pages(a, "hall_boss"))]
    for scr in tops:
        a.push(scr)
        for p in range(len(getattr(scr, "pages", [0]))):
            if hasattr(scr, "page"):
                scr.page = p
            try:
                sh.render()
                out.append(True)
            except Exception as exc:  # noqa: BLE001
                print("   ", tag, type(scr).__name__, p, repr(exc))
                out.append(False)
        if tag in ("640x384", "264x176"):
            sh.img.convert("L").save(f"{OUT}/40-{tag}-{type(scr).__name__}.png")
        a.stack.remove(scr)
    return out


check("every campaign screen draws at 400x300", all(every_screen(a, "400x300", shell)))
for size in ((640, 384), (800, 480), (264, 176), (296, 128), (250, 122)):
    sh = make_shell(size)
    sh.open_app("sixthlight")
    b = sh.apps[sh.active]
    b.camp = None
    COL._shared = None
    S.camp_of(b)
    tag = f"{size[0]}x{size[1]}"
    res = every_screen(b, tag, sh)
    check(f"...and at {tag}", all(res))
    if size == (640, 384):
        b.camp.travel(("flats", "seal"))
        S.to_map(b)
        snap("41-map-640", sh)
        check("a roomy panel lists every way on beside the map", ("go", ("flats", "boss"), ()) in b.top.options())

# small panels: the same choices, one at a time
sh = make_shell((264, 176))
sh.open_app("sixthlight")
b = sh.apps[sh.active]
b.camp = None
COL._shared = None
S.camp_of(b).travel(("camp", "junction"))
S.to_map(b)
pic, lines = b.top.compact()
check("a small panel's map: the same neighbours, as a list", len(b.top.options()) >= 7
      and lines[0].startswith("< ") and "Here: Field Station" in lines[2])
snap("42-small-map", sh)

# --- an installed copy finds its maps, and the designer's own checker passes ---------------------------------------------
res = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "ghostink/art/dead_air/sixth_light/tools/check_campaign.py")],
                     capture_output=True, text=True)
check("check_campaign.py: 12 maps, 81 places, 38 duels, 80 orders", res.returncode == 0
      and "80 full progression orders passed" in res.stdout)
check("every duel deals from the original twelve; every rival plays a habit the engine knows",
      all(all(0 <= c <= 11 for c in ev["deck"]) and SL.tactic_key(ev.get("tactic")) in E.POLICIES
          for ev in SL.Story.load().events.values() if "deck" in ev))

print("frames in", OUT)
shutil.rmtree(homes, ignore_errors=True)
sys.exit(0 if ok else 1)
