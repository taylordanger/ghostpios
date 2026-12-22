"""The Sixth Light, Dead Air's story campaign, played on the panel.

First the whole first route, through the real launcher and screens: making a
kid, waking on the beach, fleeing and then beating the Fare Gull, a reward
offer that survives a restart and pays exactly once, the island map, Keelhook
Flats and the small fry in front of its boss, a lost duel and its retry,
quitting between two duels and in the middle of one, the door that opens a
lamp at a time, Conductor Brack, and Nell coming back to camp. Then the rest:
four more rescues, the photo turned over, seven pieces of glass, the tower,
five states, the ending, rematches and binder contracts. A save from before
the rooms existed carries on. The sign always points somewhere you can go.
Every screen at six panel sizes, and the campaign's own checker.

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
from ghostink.shell import deadair as DA  # noqa: E402
from ghostink.shell import sixth_light as S  # noqa: E402
from ghostink.shell.sixth_light_map import MAT, IslandScreen, RoomScreen, entry  # noqa: E402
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


def drawn_card(a, cid):
    return ("cards", cid) in a.drawn


def drawn(a, rel):
    return ("sl", rel) in a.drawn


def stand_by(a, what):
    """Walk up to somebody (an event id, a friend) or something ("friends"), one arrow key at a time."""
    assert a.screen == "sl-room", a.screen
    r = a.top
    opt = next(o for o in r.options() if o[-1] == what)
    way = r.route(opt)
    assert way is not None, f"can't reach {what} from {r.pos}"
    for k in way:
        key(k)
    assert r.facing() == opt, (what, r.pos, r.face, r.facing())


def meet(a, eid):
    stand_by(a, eid)
    key("enter")


def notebook(a):
    key("n", "n")
    assert a.screen == "sl-menu", a.screen




def visit(a, mid):
    """Out to the island (or dream) map, and into a place."""
    if a.screen == "sl-room":
        key("esc")
    assert a.screen == "sl-island", a.screen
    if ("go", mid) not in a.top.options():
        choose(a, ("cross",))
    choose(a, ("go", mid))
    through_scenes(a)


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
    key("right")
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
check("the first button is Duel", a.top.options()[0] == "duel")
choose(a, "talk")
talk = through_scenes(a, "05-talk")
check("Talk: the gull, then Ghostie on how to play", talk[0]["who"] == "The Fare Gull"
      and "Strike" in talk[-1]["text"])
choose(a, "inspect")
snap("06-roster")
check("their cards, in the order they're played, and their habit",
      ("cards", 2) in a.drawn and ("cards", 4) in a.drawn and "HABIT" in " ".join(a.top.lines()))
key("enter")

# a flight pays nothing
choose(a, "duel")
s = a.top.session
check("Duel: the town's duel screen", a.screen == "duel" and s.foe_name() == "The Fare Gull")
snap("07-tutorial")
before = (s.me.hp[s.me.active], s.foe.hp[s.foe.active])
say = DA.forecast(s, {"kind": "strike"})
state = json.dumps(s.duel.state(), sort_keys=True)
a.top.do({"kind": "strike"})
after = (s.me.hp[s.me.active], s.foe.hp[s.foe.active])
check(f"the hint said what a strike would do ({say}), and that's what it did",
      say == ", ".join(f"{who} {x}>{y}" for who, x, y in (("them", before[1], after[1]), ("you", before[0], after[0]))
                       if x != y))
DA.forecast(s, {"kind": "strike"})
check("...and looking doesn't play the move", json.dumps(s.duel.state(), sort_keys=True) != state
      and s.duel.turn == 1)
key("esc")
check("Back asks: keep playing, save & leave, or flee", a.screen == "leave" and a.top.options()
      == ["keep", "save", "forfeit"])
snap("08-flee")
choose(a, "forfeit")
check("fleeing goes back to the beach with nothing paid", a.screen == "sl-room" and not camp.flags
      and camp.state("first_duel") == "open" and set(col.data["grants"]) == {"sl:starter:4", "sl:starter:5"}
      and camp.data["duel"] is None)
check("before the radio there's only the gull and your notebook: nothing to get lost in",
      a.top.options() == [("event", "first_duel"), ("menu",)] and a.top.title == "Wake Beach")
r = a.top
check("you're on the sand, and the gull's a walk away", r.walking and r.facing() is None and r.pos != r.spot(("event",
      "first_duel")))
was = r.pos
key("left")
check("an arrow takes you one step", r.pos == (was[0] - 1, was[1]) and r.face == "left")
for _ in range(20):
    key("left")
check("...and no further than the wall", r.pos[0] == 0)
key("enter")
check("Enter with nobody there does nothing", a.screen == "sl-room")
key("tab")
check("Tab walks you up to whoever has the !", r.facing() == ("event", "first_duel"))
before = r.pos
key(r.face)
check("...and you can't walk through them", r.pos == before)
check("the sign says so", "Fare Gull" in camp.next_goal()[2])
snap("09-beach")
key("enter")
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
through_scenes(a, "12-radio")
check("...and then the objective moves on", camp.objective() == "Sign your friends out: 0/5.")
check("no duel left over, nothing pending", camp.saved_duel() is None and camp.pending is None)
n_cards = len(col.cards)
camp.data["outbox"] = [{"key": "sl:first:first_duel", "cid": 2, "why": "replay"}]
camp.save()
camp.load()
check("a crash between the two saves replays harmlessly: the collection refuses a reward it already gave",
      len(COL.collection().cards) == n_cards and camp.data["outbox"] == [])

# --- out to the island ----------------------------------------------------------------------------------------------
check("at camp the ! is over the way out", a.screen == "sl-room" and a.top.goal() == ("island",))
check("the sign: go to Keelhook Flats, Nell's in there", camp.next_goal()[:1] == ("flats",)
      and camp.next_goal()[2] == "Go to Keelhook Flats. Nell's in there.")
snap("13-camp")
a.top.pos, a.top.face = MAT, "up"
key("down")
isl = a.top
check("the island: five districts and camp, no word of a dream", a.screen == "sl-island"
      and isl.options() == [("go", m) for m in ("flats", "row", "bluff", "hall", "bench", "camp")] + [("menu",)])
check("...with the one that's NEXT already picked", isl.options()[isl.sel] == ("go", "flats"))
check("...and a lamp for everyone in the way", isl.progress("flats") == (0, 5, ""))
snap("14-island")
key("enter")
check("first time in the Flats: who holds it, and what Nell's doing", a.screen == "scene"
      and "Nell" in a.top.pages[0]["text"])
through_scenes(a, "15-flats-intro")
row = [o[1] for o in a.top.options() if o[0] == "event"]
check("the room: three small fry, two lieutenants, then the boss", a.screen == "sl-room"
      and row == ["flats_c1", "flats_c2", "flats_c3", "flats_a", "flats_b", "flats_boss"])
check("...in order of trouble", [camp.rank(e) for e in row] == [1, 1, 1, 2, 2, 4])
check("...the ! is over the first, and you're on the mat", a.top.goal() == ("event", "flats_c1") and a.top.pos == MAT)
check("everybody can be walked up to except the boss, who has a lieutenant in the way",
      all(a.top.route(("event", e)) for e in row[:5]) and a.top.route(("event", "flats_boss")) )
snap("16-flats")
stand_by(a, "flats_boss")
snap("17-door-shut")
check("the boss's door is shut, and says how many to go", "5 to go" in a.top.describe(("event", "flats_boss")))
key("enter")
check("...Enter only tells you so", a.screen == "sl-room" and shell.toast)
shell.toast = None

# the first small fry: quick, and it pays its own card and some Signal
meet(a, "flats_c1")
snap("18-meet")
check("the Spoonbill Duelist, two cards, in its own art", a.screen == "sl-event" and drawn_card(a, 45)
      and len(a.top.ev["deck"]) == 2)
had, signal = copies(45), COL.collection().data["signal"]
choose(a, "duel")
win(a, 3)
check("beating it lights a lamp on the door", any("1 of 5" in t for t in a.top.lines()))
check("...and pays its card and 25 Signal", copies(45) == had + 1
      and COL.collection().data["signal"] == signal + 25)
snap("19-lamp")
key("enter")
check("no pick to make: straight back to the room, still where you stood, and the ! moves on", a.screen == "sl-room"
      and a.top.facing() == ("event", "flats_c1") and a.top.goal() == ("event", "flats_c2"))
camp.data["outbox"] = [{"key": "sl:signal:flats_c1", "signal": 25, "why": "replay"}]
camp.save()
camp.load()
check("the Signal can't be paid twice either", COL.collection().data["signal"] == signal + 25)
check("the island map counts it", IslandScreen(a).progress("flats") == (1, 5, ""))

# a loss costs nothing, and offers a retry
meet(a, "flats_a")
for u in camp.deck_uids()[:]:
    if COL.collection().get(u)["cid"] != 1:
        camp.toggle_deck(u)
check("down to Low Tide alone", [c for c, _ in camp.deck()] == [1])
grants = dict(COL.collection().data["grants"])
n_cards = len(COL.collection().cards)
choose(a, "duel")
play(a, strike_only=True)
check("Low Tide alone loses to the Roll-Call Gull", a.screen == "sl-after" and not a.top.s.won)
snap("20-lost")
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
snap("21-deck")
key("esc")
check("back to the retry", a.screen == "sl-after")
choose(a, "retry")
check("Retry starts the same duel over", a.screen == "duel" and a.top.session.eid == "flats_a")
win(a, 7)
key("enter")
pick_first(a)
check("Roll-Call Gull beaten", a.screen == "sl-room" and "flats_a" in camp.flags)

# quitting between duels, and in the middle of one
a = restart()
key("enter")
camp = a.camp
check("quit and come back: still in the Flats, the gull still beaten", a.screen == "sl-room"
      and camp.map == "flats" and camp.cleared("flats_a") and not camp.cleared("flats_b"))
meet(a, "flats_b")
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
for eid in ("flats_c2", "flats_c3"):
    check(f"the boss still won't see you before {eid}", camp.state("flats_boss") == "locked")
    meet(a, eid)
    choose(a, "duel")
    win(a, 13)
    last = a.top.lines()
    key("enter")
check("the last lamp: the door swings open", any("swings open" in t for t in last))
check("...and the ! is over it", a.top.goal() == ("event", "flats_boss")
      and camp.next_goal()[2] == "The door's open. Beat Conductor Brack.")
snap("22-door-open")
check("the warden's own art in the doorway", drawn(a, "art/warden_flats.png"))
key("tab")
key("enter")
snap("23-brack")
choose(a, "duel")
win(a, 5)
key("enter")
pick_first(a)
check("a rescue plays after the pick", a.screen == "scene" and a.top.seen == "after:flats_boss")
rescue = through_scenes(a, "24-rescue", limit=1)
check("...Brack, Nell's line, her note, the photo", [p.get("who") for p in rescue[:2]] == ["Conductor Brack", "Nell"]
      and len(rescue) == 4)
check("then: walk back to camp together?", a.screen == "sl-warp")
snap("25-warp")
key("enter")
check("Nell is back at camp with you", a.screen == "sl-room" and camp.loc == ("camp", "fire")
      and camp.friends() == ["nell"] and camp.objective() == "Sign your friends out: 1/5.")
snap("26-camp-friends")
check("Nell's standing by the fire", ("friend", "nell") in a.top.options())
stand_by(a, "friends")
key("enter")
check("at the fire: Nell's routes; the others still out", a.top.right("nell") == "Routes"
      and a.top.right("milo") == "not back yet")
key("esc")
stand_by(a, "nell")
key("enter")
check("talking to Nell opens her routes", a.screen == "sl-list")
routes = a.top.rows()
check("Nell's routes: open duels, none of them done", routes and all(camp.state(
    camp.story.event_at(r[2])) == "open" for r in routes))
key("esc")
notebook(a)
choose(a, "photo")
snap("27-photo")
check("the class photo: you and Nell", drawn(a, "art/player_3.png") and drawn(a, "art/friend_nell.png")
      and not drawn(a, "art/friend_milo.png"))
key("esc")
key("esc")

# rematch: one card, nothing else
visit(a, "flats")
flags = set(camp.flags)
prize = camp.rematch_card("flats_boss")
n = copies(prize)
meet(a, "flats_boss")
check("Brack again: a rematch", a.top.label("duel") == "Rematch")
choose(a, "duel")
win(a, 2)
check("a rematch pays one of their cards and nothing more", copies(prize) == n + 1 and camp.flags == flags
      and camp.pending is None)
key("enter")
check("...no pick, no second rescue", a.screen == "sl-room")
print("first route done")


# --- following the sign to the end ---------------------------------------------------------------------------------
def strengthen(camp):
    """What a player does with their winnings: the five sturdiest cards they own into the deck."""
    best = {}
    for c in COL.collection().cards:
        k = c["cid"]
        if k in C.registry():
            card = C.registry()[k]
            score = min(card.attack, 3) * 2 + card.health * 2 + (0 if card.ability or card.ordinance else 1)
            if k not in best or score > best[k][0]:
                best[k] = (score, c["uid"])
    top = sorted(best.values(), reverse=True)[:5]
    camp.data["deck"] = [u for _, u in top]
    camp.save()


def follow(a, name=None):
    """Do exactly what the NEXT sign says, and nothing else. Returns (event, scene pages)."""
    camp = a.camp
    mid, eid, words = camp.next_goal()
    if camp.map != mid:
        visit(a, mid)
        assert camp.map == mid, (words, camp.loc)
        if camp.next_goal()[0] != mid:
            raise AssertionError("the sign changed its mind: " + camp.next_goal()[2])
    if a.screen == "sl-room":
        assert a.top.goal() == ("event", eid), (words, a.top.goal())
        key("tab")
        assert a.top.facing() == ("event", eid), (words, a.top.facing(), a.top.pos)
        key("enter")
    assert a.screen == "sl-event" and a.top.eid == eid, (words, a.screen)
    if "deck" in camp.story.events[eid]:
        if camp.story.events[eid]["role"] != "small fry":
            strengthen(camp)
        choose(a, "duel")
        win(a, len(camp.data["cleared"]))
        key("enter")
        if a.screen == "sl-draft":
            pick_first(a)
    else:
        choose(a, "scene")
        if a.screen == "sl-ask":
            snap("35-send")
            key("enter")
    pages = through_scenes(a, name, limit=6)
    if a.screen == "sl-warp":
        choose(a, "stay" if len(camp.data["cleared"]) % 2 else "camp")
    return eid, pages


strengthen(camp)
story_order, scenes = [], {}
dream_early = False
while not camp.done and len(story_order) < 80:
    shots = {"bench_boss": "28-rescue-luz", "assemble_chart": "29-chart", "ignite": "30-ignite",
             "release_boss": "34-lesson", "ending": "36-ending"}
    if camp.next_goal()[1] == "ignite":
        notebook(a)
        choose(a, "lens")
        snap("29-lens")
        check("the lantern housing: all seven by name", len(a.top.hints()) == 0)
        key("esc")
        key("esc")
    if "beam" not in camp.flags:
        dream_early |= ("cross",) in IslandScreen(a).options()
    eid, pages = follow(a, shots.get(camp.next_goal()[1]))
    story_order.append(eid)
    scenes[eid] = pages
    if eid == "row_c1":
        snap("28-row")
    if eid == "ignite":
        S.to_map(a)
        a.push(IslandScreen(a))
        snap("31-cross")
        check("the tower's lit: the island map has a way through", a.top.options()[a.top.sel] == ("cross",))
        key("enter")
        check("...to five states, the last shut until the other four settle", a.top.title == "The dream"
              and not a.top.open("release") and all(a.top.open(m) for m in SL.STATES[:4])
              and "first" in a.top.describe(("go", "release"))[1])
        snap("32-dream")
        key("esc")
    if eid == "vigil_c1":
        snap("33-vigil")
check("following the sign, and only the sign, reaches the ending", camp.done and story_order[-1] == "ending")
check("no word of the dream on the map before the tower's lit", not dream_early)
check("every boss had everyone in their room beaten first", all(
    all(story_order.index(e) < story_order.index(m + "_boss") for e in camp.story.door(m) if e in story_order)
    for m in SL.DISTRICTS[1:] + SL.STATES))
f_by = {m + "_boss": camp.friend_of(m + "_boss") for m in SL.DISTRICTS}
check("every rescue played: warden, friend, note, photo", all(
    len(scenes[e]) >= 4 and scenes[e][1]["who"] == SL.FRIEND_NAME[f] for e, f in f_by.items() if e in scenes))
check("the fifth says to turn the photo over", "Roll Call Table" in scenes["bench_boss"][-1]["text"])
check("the last lens says so", any("All seven" in p[-1].get("text", "") for e, p in scenes.items()
                                  if e.endswith(("_vault", "_keeper"))))
check("the reveal draws the dream chart", scenes["ignite"][-1].get("draw") is not None)
check("each state settles by the friend who knows the answer", all(
    any(p.get("who") == SL.FRIEND_NAME[SL.LESSON[st][0]] for p in scenes[st + "_boss"]) for st in SL.STATES))
check("both signals sent: the stern cabin, the radio, a seventh mark",
      any(p.get("who") == "Here" for p in scenes["ending"]) and camp.data["finished"])
check("sending again changes nothing", not camp.confirm("ending") and camp.data["cleared"].count("ending") == 1)
check("the sign lets go", "Rematch anybody" in camp.next_goal()[2])
for st in SL.STATES:
    visit(a, st)
    meet(a, st + "_keepsake")
    choose(a, "scene")
    through_scenes(a)
check("every event cleared, every place reachable", set(camp.data["cleared"]) == set(camp.story.events)
      and camp.story.reachable(camp.flags) == {(m, n) for m, mm in camp.story.maps.items() for n in mm["nodes"]})
visit(a, "camp")
check("and home to camp", camp.loc == ("camp", "fire") and a.screen == "sl-room")

for m in SL.DISTRICTS + SL.STATES + ("camp",):
    visit(a, m)
    r = a.top
    unreachable = [o for o in r.options() if r.spot(o) and r.route(o) is None]
    if unreachable:
        break
check("nobody's ever walled in: everyone in every room can be walked up to", not unreachable)
stand_by(a, "first_duel")
r = a.top
i = r.options().index(("friend", "luz"))
r.sel = i
check("a click on somebody walks you over to them", r.facing() == ("friend", "luz"))

# --- after the credits ------------------------------------------------------------------------------------------------
stand_by(a, "friends")
key("enter")
check("the camp offers binder contracts now", "contract" in a.top.options())
choose(a, "contract")
choose(a, "card")
check("name a card: the whole binder, to pick from", a.screen == "binder")
owned = COL.collection().distinct()
want = next(c for c in C.registry().cards if c not in owned)
a.top.sel = C.registry().groups.index(C.registry()[want].group)
key("enter")
a.top.sel = a.top.options().index(want)
key("enter")
check("...then a boss", a.screen == "sl-contract" and a.top.cid == want)
snap("37-contract")
choose(a, "row_boss")
check("the contract's on Madame Splice", camp.data["contract"] == {"cid": want, "event": "row_boss"})
key("esc")
visit(a, "row")
meet(a, "row_boss")
strengthen(camp)
choose(a, "duel")
win(a, 9)
check("win it, and the named card is yours instead of the usual prize", copies(want) == 1
      and camp.data["contract"] is None)
key("enter")

# --- a save from v0.11, before there were rooms -------------------------------------------------------------------
new_home("old-save")
COL._shared = None
old = {"v": 1, "player": {"name": "Jo", "lead": "girl", "portrait": 5, "patch": 2}, "started": 1765000000,
       "loc": ["row", "seal"], "flags": ["radio", "flats_a", "flats_b", "friend_nell", "row_a"],
       "cleared": ["first_duel", "flats_a", "flats_b", "flats_boss", "row_a"],
       "seen": ["scene:intro", "intro:flats", "intro:row", "after:first_duel", "after:flats_boss"],
       "visited": [["camp", "beach"]], "deck": [], "pending": None, "outbox": [], "duel": None, "attempts": {},
       "rematches": {}, "contract": None, "step": 1, "finished": None}
os.makedirs(SL.save_path().parent, exist_ok=True)
SL.save_path().write_text(json.dumps(old))
c2 = SL.Campaign(COL.collection())
check("an old save: Nell stays rescued, the Flats' boss stays beaten", c2.friends() == ["nell"]
      and c2.state("flats_boss") == "cleared")
check("...you're still in Lantern Row, with one lamp of five lit", c2.map == "row" and c2.beaten("row") == (1, 5)
      and c2.state("row_boss") == "locked")
check("...and the sign knows what to do", c2.next_goal()[:2] == ("row", "row_c1"))
check("...the small fry in the Flats can still be fought for their cards", c2.state("flats_c1") == "open")

# glass in any order, by the engine alone
import random as _random  # noqa: E402


def force(c, eid):
    if "deck" in c.story.events[eid]:
        d = c.start_duel(eid)
        d.result = True
        out = c.finish_duel(d)
        if out["draft"]:
            c.pick(out["draft"][0])
    else:
        c.confirm(eid)


for seed in range(6):
    new_home(f"order-{seed}")
    COL._shared = None
    c3 = SL.Campaign(COL.collection())
    c3.start("Jo", "girl", 5, 2)
    rnd = _random.Random(seed)
    steps = 0
    ok_signs = True
    while not c3.done and steps < 90:
        todo = [e for e in c3.story.events if c3.state(e) == "open" and c3.story.at[e] in c3.story.reachable(c3.flags)]
        g = c3.next_goal()
        ok_signs &= g[1] in todo                              # the sign never points at a locked door
        e = rnd.choice(todo)
        c3.travel(c3.story.at[e])
        force(c3, e)
        steps += 1
    if not (c3.done and ok_signs):
        break
check("six random orders: always finishable, and the sign never points at a locked door", c3.done and ok_signs
      and seed == 5)

new_home("first")
COL._shared = None
a = restart()
key("enter")
through_scenes(a)


# --- every screen, every size -----------------------------------------------------------------------------------------
def every_screen(a, tag, sh):
    out = []
    camp = a.camp
    tops = []
    for m in ("flats", "hall", "camp", "vigil", "inner"):
        camp.travel(entry(m))
        r = RoomScreen(a)
        tops.append((m, r))
    tops += [(None, scr) for scr in (
        IslandScreen(a, "island"), IslandScreen(a, "dream"), S.EventScreen(a, "flats_boss"),
        S.EventScreen(a, "flats_c1"), S.EventScreen(a, "ignite"),
        S.RosterScreen(a, "release_boss"), S.MenuScreen(a), S.PhotoScreen(a), S.LensScreen(a),
        S.CampScreen(a), S.RoutesScreen(a), S.ReelScreen(a), S.RostersScreen(a),
        S.LuzScreen(a), S.ContractScreen(a), S.TitleScreen(a), S.CreateScreen(a), S.WarpScreen(a, "luz"),
        S.SceneScreen(a, S.ignite_pages(a)), S.SceneScreen(a, S.ending_pages(a)),
        S.SceneScreen(a, S.rescue_pages(a, "hall_boss")))]
    for m, scr in tops:
        if m:
            camp.travel(entry(m))
        a.push(scr)
        turns = len(getattr(scr, "pages", [])) or (len(scr.options()) if scr.kind in ("sl-room", "sl-island") else 1)
        for p in range(turns):
            if hasattr(scr, "page"):
                scr.page = p
            elif turns > 1:
                scr.sel = p
            try:
                sh.render()
                out.append(True)
            except Exception as exc:  # noqa: BLE001
                print("   ", tag, type(scr).__name__, m, p, repr(exc))
                out.append(False)
        if tag in ("640x384", "264x176"):
            sh.img.convert("L").save(f"{OUT}/40-{tag}-{type(scr).__name__}-{m or ''}.png")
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
    check(f"...and at {tag}", all(every_screen(b, tag, sh)))

sh = make_shell()
sh.cfg.buttons = "prev:5 next:6 select:13 back:19"
sh.open_app("sixthlight")
b = sh.apps[sh.active]
COL._shared = None
b.camp = None
S.camp_of(b).travel(entry("row"))
b.push(RoomScreen(b))
seen = set()
for _ in range(12):
    key("down", sh=sh)
    seen.add(b.top.options()[b.top.sel])
sh.render()
check("with only GPIO buttons, Next steps from person to person, and you walk along", not b.top.walking
      and seen == set(b.top.options()))

# --- an installed copy finds its maps, and the designer's own checker passes ---------------------------------------------
res = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "ghostink/art/dead_air/sixth_light/tools/check_campaign.py")],
                     capture_output=True, text=True)
check("check_campaign.py: 12 maps, 81 places, 38 duels, 80 orders", res.returncode == 0
      and "80 full progression orders passed" in res.stdout)
story = SL.Story.load()
check("every duel's cards exist, and every rival plays a habit the engine knows",
      all(all(c in C.registry() for c in ev["deck"]) and SL.tactic_key(ev.get("tactic")) in E.POLICIES
          for ev in story.events.values() if "deck" in ev))
crew = [e for e, ev in story.events.items() if ev["role"] == "small fry"]
check("25 small fry: three to a district, two to a state, nobody twice", len(crew) == 25
      and all(sum(story.at[e][0] == m for e in crew) == 3 for m in SL.DISTRICTS)
      and all(sum(story.at[e][0] == m for e in crew) == 2 for m in SL.STATES)
      and len({story.events[e]["face"] for e in crew}) == 25)
check("...each with a line to say, and a habit the hint text names right", all(
    story.events[e]["opening_line"] and SL.tactic_key(story.events[e]["tactic"]) != "announce" for e in crew))

print("frames in", OUT)
shutil.rmtree(homes, ignore_errors=True)
sys.exit(0 if ok else 1)
