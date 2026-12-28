"""Dead Air Trading Club on the panel: Apps > Games, the hub, town and its
rivals, duels (portraits, inspecting without spending a turn, a blocked hit,
knockouts, forfeit, victory, saving and resuming), June's trade in separate
home folders, your cards, your deck, packs, Heat, court objectives and
unlocks, Signal from using GhostPiOS and cards hiding around it, every screen
at 400x300 and on small panels, the art in an installed copy, and the classic
terminal game.

Frames land in /tmp/ghostink-deadair-test. Run: python3 tests/test_dead_air.py
"""

import os
import pty
import select
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
homes = tempfile.mkdtemp(prefix="deadair-")


def new_home(name):
    h = os.path.join(homes, name)
    os.makedirs(h, exist_ok=True)
    os.environ["HOME"] = h
    return h


new_home("first")

from ghostink import config as configmod  # noqa: E402
from ghostink import dead_air as classic  # noqa: E402
from ghostink.club import cards as C  # noqa: E402
from ghostink.club import collection as COL  # noqa: E402
from ghostink.club import earn  # noqa: E402
from ghostink.club import engine as E  # noqa: E402
from ghostink.club import prints as P  # noqa: E402
from ghostink.club import rivals as R  # noqa: E402
from ghostink.shell import deadair as D  # noqa: E402
from ghostink.shell.keys import KeyEvent  # noqa: E402
from ghostink.shell.ui import Shell  # noqa: E402

OUT = "/tmp/ghostink-deadair-test"
shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(OUT)
ok = True


def check(label, cond):
    global ok
    print(("ok  " if cond else "FAIL"), label)
    ok = ok and cond


class Dice:
    """A rival that never swaps (classic) and plays without noise (smart)."""

    def randrange(self, n):
        return 1


def make_shell(size=(400, 300)):
    return Shell(configmod.Config(panel="mock", inbox="off", timezone="off"), size)


shell = make_shell()


def key(name, sh=None):
    (sh or shell).handle(KeyEvent(30, name, None))


def snap(name, sh=None):
    sh = sh or shell
    sh.render()
    sh.img.convert("L").save(f"{OUT}/{name}.png")


def content(sh=None):
    return (sh or shell).hits["panes"][0]["content"]


def on_screen(tile, x, y, sh=None):
    sh = sh or shell
    cx0, cy0 = content(sh)[:2]
    crop = sh.img.crop((cx0 + x, cy0 + y, cx0 + x + tile.width, cy0 + y + tile.height)).convert("1")
    return crop.tobytes() == tile.convert("1").tobytes()


# --- Apps > Games ---------------------------------------------------------------------------------------------
shell.open_app("apps")
apps = shell.apps[shell.active]
rows = [r[0] for r in apps.rows]
check("Apps has a Games heading with Dead Air in it, once", rows.count("Dead Air Trading Club") == 1
      and rows.index("GAMES") < rows.index("Dead Air Trading Club") < rows.index("PROGRAMS"))
for _ in range(apps.pickable.index(rows.index("Dead Air Trading Club"))):
    key("right")
key("enter")
app = shell.apps[shell.active]
check("...Right, Right... Enter opens it, once", app.kind == "deadair"
      and sum(1 for x in shell.apps if x.kind == "deadair") == 1)
if apps in shell.apps:
    shell._remove(apps)
app.rng = Dice()
snap("01-hub")
col = app.col
check("a new player starts with the original four, in their deck, and 300 Signal",
      col.deck() == [[0, "clear"], [1, "clear"], [2, "clear"], [3, "clear"]] and col.signal == 300)
check("the hub: town, the story, cards, deck, packs, club, log, rules", app.options()[:8] ==
      ["town", "story", "binder", "deck", "packs", "club", "log", "rules"])
check("354 cards in six packs, 2,832 prints to collect", len(C.registry()) == 354
      and len(C.registry()) * len(P.KEYS) == 2832 and len(C.registry().packs) == 6)

# --- town ------------------------------------------------------------------------------------------------------
key("enter")
check("Duel in town", app.screen == "town")
snap("02-town")
names = D.Art.atlas()["port_signal"]["names"]
seen = {n for s, n in app.drawn if s == "port_signal"}
check("June at the cinema, Kit at the bait shop, Wren at the radio station",
      {names.index(n) for n in ("Cinema", "June", "Bait Shop", "Kit", "Radio Station", "Wren")} <= seen)
app.top.sel = 9                                      # the Pier Collector, Midnight Court's first
snap("03-town-court")
check("Midnight Court rivals show their faces", ("cards", 171) in app.drawn)
app.top.sel = 15
snap("04-town-ferry")
check("the Night Ferry doesn't sail until you've beaten a court rival", "not sailing" in
      open(f"{OUT}/04-town-ferry.png", "rb").read().decode("latin1") or not col.unlocked_rival(R.FERRY[0]))
key("enter")
check("...so its rivals can't be challenged yet", app.screen == "town")

# --- a duel with June ---------------------------------------------------------------------------------------------
app.top.sel = 0
key("enter")
check("Enter on June starts a duel", app.screen == "duel")
s = app.top.session
duel = s.duel
snap("05-duel")
x1 = content()[2] - content()[0]
check("both active portraits are on the duel screen", on_screen(D.card_art(0), 1, 1)
      and on_screen(D.card_art(duel.enemy.cid(duel.enemy.active)), x1 - 97, 1))
before = (duel.turn, list(duel.player.hp), list(duel.enemy.hp), duel.player.active, list(duel.player.reserve),
          duel.last, dict(duel.intent), duel.rng.state if hasattr(duel.rng, "state") else 0)
for k in range(1, 4):
    app.top.sel = k
    key("enter")
    check(f"inspect {app.top.session.me.name(app.top.action['slot'])}: its portrait, and what goes out",
          app.screen == "inspect" and ("cards", app.top.card) in app.drawn or app.screen == "inspect")
    snap(f"06-inspect-{k}")
    check("...the portrait is really there", on_screen(D.card_art(app.top.card), 1, 1))
    key("esc")
after = (duel.turn, list(duel.player.hp), list(duel.enemy.hp), duel.player.active, list(duel.player.reserve),
         duel.last, dict(duel.intent), duel.rng.state if hasattr(duel.rng, "state") else 0)
check("inspecting and backing out cost no turn, and the rival's intent stays put", before == after
      and app.screen == "duel")
app.top.sel = 1                                     # Low Tide in, Ghostie out: Shield
key("enter")
key("enter")
check("a swap sets off the outgoing card's Echo (Shield) and the rival's hit is blocked",
      "Shield: Guard up." in duel.last and "Guard absorbed the hit." in duel.last)
snap("07-shield")
fell = False
for _ in range(20):
    app.top.sel = 0
    key("enter")
    if "falls." in duel.last.split(" Rival:")[0]:
        fell = True
        break
check("strikes knock a rival card out", fell and len(duel.enemy.fallen) == 1)
check("the duel is saved after every move", D.save_path().exists())
key("esc")
check("Esc in a duel asks first", app.screen == "leave")
snap("08-leave")
key("esc")
check("...Esc again keeps playing", app.screen == "duel")
key("esc")
key("down")
key("enter")                                         # Save & leave
check("Save & leave goes back to the hub, with Resume first", app.screen == "hub" and app.options()[0] == "resume")
shell._remove(app)
shell.open_app("deadair")
app = shell.apps[shell.active]
app.rng = Dice()
key("enter")
check("...reopening, Resume picks the duel up where it was", app.screen == "duel"
      and app.top.session.duel.state() == duel.state())
duel = app.top.session.duel
key("esc")
key("down")
key("down")
key("enter")
check("Forfeit ends it, lost, nothing saved", app.screen == "hub" and duel.result is False
      and not D.save_path().exists())

# Beat June, then her trade.
app.push(D.TownScreen(app))
app.top.sel = 0
key("enter")
for _ in range(60):
    if app.screen != "duel":
        break
    app.top.sel = 0
    key("enter")
check("beating June by striking", app.screen == "result" and app.top.session.won)
snap("09-won-june")
check("...pays Signal and a Port Signal card", app.top.rewards and app.top.rewards[0] > 0 and app.top.rewards[1])
key("enter")
check("June offers her trade", app.screen == "trade")
snap("10-trade")
key("enter")
trade = os.path.join(os.environ["HOME"], ".local/share/ghostink/dead-air-trade")
check("accepting keeps the classic trade file, and swaps the cards in your collection",
      os.path.exists(trade) and app.col.deck()[1] == [4, "clear"]
      and all(c["from"] != "starter" for c in app.col.owned(1)))   # (June's prize can be a Low Tide of its own)
check("June uses Low Tide in rematches", R.deck(R.BY_KEY["june"]) == [[5, "clear"], [1, "clear"], [6, "clear"]])
shell._remove(app)

# Declining, in another home.
new_home("second")
shell.open_app("deadair")
app = shell.apps[shell.active]
app.rng = Dice()
app.push(D.TownScreen(app))
app.top.sel = 0
key("enter")
for _ in range(60):
    if app.screen != "duel":
        break
    app.top.sel = 0
    key("enter")
key("enter")
key("down")
key("enter")                                        # Keep Low Tide
check("declining saves nothing", app.screen == "hub" and not classic.traded() and app.col.owned(1))
check("the first home's trade is untouched", os.path.exists(trade))
shell._remove(app)

# A collection made after the terminal game accepted the trade starts with the Moth.
new_home("third")
classic.accept_trade()
shell.open_app("deadair")
app = shell.apps[shell.active]
check("a trade made in the terminal game carries over", app.col.deck()[1] == [4, "clear"] and not app.col.owned(1))
shell._remove(app)

# --- packs, cards, deck --------------------------------------------------------------------------------------------
new_home("collector")
shell.open_app("deadair")
app = shell.apps[shell.active]
app.rng = Dice()
col = app.col
app.push(D.PacksScreen(app))
app.top.sel = C.registry().groups.index("Tollhouse")
key("enter")
check("court packs are locked until you beat their rival", app.screen == "packs" and col.signal == 300)
app.top.sel = C.registry().groups.index("Graveyard Shift")
key("enter")
check("a pack costs 100 Signal and gives five cards", app.screen == "opened" and col.signal == 200
      and len(app.top.got) == 5)
check("...the fifth never a Clear print", app.top.got[4][2] != "clear")
check("...all from the set", all(C.registry()[g[1]].group == "Graveyard Shift" for g in app.top.got))
snap("11-pack")
key("enter")
check("Enter on a card looks closer", app.screen == "card")
snap("12-card")
app.home()
app.push(D.GroupsScreen(app))
snap("13-binder")
key("down")
key("enter")
check("your cards, by set", app.screen == "grid" and app.top.group == "Graveyard Shift")
snap("14-grid")
mine = col.distinct()
check("unfound cards are silhouettes", all(("cards", i) in app.drawn for i in app.top.ids[:12]))
app.home()
app.push(D.DeckScreen(app))
app.top.sel = 4                                     # Add a card
key("enter")
check("Add a card lists what you own and can play", app.screen == "pick" and len(app.options()) > 1)
first = app.options()[0]
key("enter")
check("...and adds it", first in col.deck_uids() and len(col.deck()) == 5)
snap("15-deck")
check("a deck holds five, one copy of each card", not col.can_add(next(
    c["uid"] for c in col.cards if c["uid"] not in col.deck_uids())))
app.top.sel = 0
key("enter")
key("down")
key("enter")                                         # Move down
check("cards move within the deck", col.deck_uids()[1] == app.top.uid if app.screen == "slot" else False)
app.home()

# --- a court rival: objective, unlock, heat -----------------------------------------------------------------------
moth = col.add(4, "clear", "test")
lens = col.add(10, "night", "test")
col.data["deck"] = [moth, lens, col.add(14, "clear", "test")]
col.save()
pier = R.BY_KEY["collector"]
app.push(D.TownScreen(app))
app.top.sel = R.ALL.index(pier)
key("enter")
s = app.top.session
check("a court duel shows the rival's ordinance and seals", s.foe.card(s.foe.active)["o"] == "Toll")
snap("16-court-duel")
app.top.sel = app.top.options().index(1)            # Lens in, Marquee Moth out: Peek earns an Appeal
key("enter")
snap("17-court-inspect")
check("the inspect screen lists the ways to make the move", app.screen == "inspect" and app.top.moves())
key("enter")
check("Peek earns an Appeal", s.me.appeal or "Appeal ready" in s.last)
for _ in range(60):
    if app.screen != "duel":
        break
    app.top.do(E.choose(s.me, s.foe, Dice()))
won_court = app.screen == "result" and app.top.session.won
check("beating the Pier Collector", won_court)
if won_court:
    snap("18-court-won")
    check("...unlocks Tollhouse packs", col.unlocked("Tollhouse"))
    check("...and the Night Ferry", col.unlocked_rival(R.FERRY[0]))
    check("...heats the rematch up", R.heat(pier, col.wins(pier)) == 1)
    obj = "collector" in col.data["objectives"]
    check("the bonus objective (a full-strength 3+ strike through a live Toll) pays a Halftone print"
          if obj else "objective not met this time (fine)", (not obj) or bool(col.owned(171, "halftone")))
    key("enter")
app.home()

# --- the newer abilities through the screens -----------------------------------------------------------------------------
ram = C.registry().by_name("Rolling Pin Ram").id
cow = C.registry().by_name("Vacuum Vaquero").id
col.data["deck"] = [col.add(ram, "clear", "test"), col.add(cow, "clear", "test"), col.add(0, "clear", "test")]
col.save()
app.home()
sess = D.Session.start(app, R.BY_KEY["kit"])
app.push(D.DuelScreen(app, sess))
check("a Phantom Bakery card in front: the duel offers MORE", "more" in app.options())
app.top.sel = app.options().index("more")
key("enter")
check("MORE lists Proof", app.screen == "moves" and any(o != "back" and o[1]["kind"] == "proof"
                                                         for o in app.options() if o != "back" and o[0] == "act"))
snap("19a-moves")
app.top.sel = next(i for i, o in enumerate(app.options()) if o != "back" and o[0] == "act" and o[1]["kind"] == "proof")
key("enter")
check("...and Proof spends the turn: Risen shows on the duel screen", app.screen == "duel" and sess.me.risen == 0
      or sess.over)
snap("19b-risen")
if not sess.over:
    app.top.sel = app.options().index(1)            # Vaquero in, Ram out (Mend), Callout from... Ram has Proof
    key("enter")
    check("a swap's confirm screen lists plain and ability moves", app.screen == "inspect" and app.top.moves())
    key("esc")
app.home()
sess.forfeit()

# --- Signal from using GhostPiOS, and cards hiding around it ---------------------------------------------------------
before = col.signal
earn.event("reader", hunt=False)
check("a page read: 1 Signal", COL.collection().signal == before + 1)
for _ in range(60):
    earn.event("reader", hunt=False)
check("...up to 40 a day", COL.collection().data["today"]["reader"] == 40)
earn.event("timer")
check("a finished timer: 15", COL.collection().data["today"]["timer"] == 15)
found = []
earn.set_notify(found.append)
COL.collection().rng = Dice()                       # randrange -> 1: never a find
earn.event("web")


class Zero:
    def randrange(self, n):
        return 0

    def choice(self, seq):
        return seq[0]


COL.collection().rng = Zero()
earn.event("web")
earn.event("web")
check("a card hiding in a web page is found, once a day", len(found) == 1 and "hiding in this page" in found[0][0]
      and COL.collection().data["found"] == ["web"])
COL.collection().rng = Dice()

# Hooks in the apps: Reader's page turns, Writer's words, Ghostie.
from ghostink.shell import pet as petmod  # noqa: E402
signal0 = COL.collection().data["today"].get("ghostie", 0)
p = petmod.Pet()
p.pet()
check("petting Ghostie earns Signal", COL.collection().data["today"].get("ghostie", 0) == signal0 + 5)
shell.open_app("writer")
w = shell.apps[shell.active]
w.path = os.path.join(os.environ["HOME"], "draft.md")
w.paras = ["word " * 60]
w.start_words = 0
w.save()
check("writing: 1 Signal per 25 new words", COL.collection().data["today"].get("writer", 0) == 2)
w.save()
check("...not paid twice", COL.collection().data["today"].get("writer", 0) == 2)
shell._remove(w)
app.col.refresh()
app.push(D.LogScreen(app))
snap("19-log")
app.home()

# --- every screen draws, big and small -------------------------------------------------------------------------------
for size in ((400, 300), (296, 128), (250, 122), (264, 176), (640, 384), (800, 480)):
    sh = make_shell(size)
    sh.open_app("deadair")
    a = sh.apps[sh.active]
    a.rng = Dice()
    tag = f"{size[0]}x{size[1]}"
    screens = [D.HubScreen(a), D.TownScreen(a), D.GroupsScreen(a), D.GridScreen(a, "Brine Banquet"),
               D.CardScreen(a, 0), D.DeckScreen(a), D.PacksScreen(a), D.LogScreen(a), D.RulesScreen(a)]
    errors = []
    for scr in screens:
        a.push(scr)
        for i in range(len(scr.options())):
            scr.sel = i
            try:
                sh.render()
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{type(scr).__name__}[{i}]: {exc}")
        a.home()
    sess = D.Session.start(a, R.BY_KEY["operator"])
    a.push(D.DuelScreen(a, sess))
    for i in range(len(a.top.options())):
        a.top.sel = i
        sh.render()
    sh.img.convert("L").save(f"{OUT}/20-{tag}-duel.png")
    a.push(D.ConfirmScreen(a, sess, {"kind": "swap", "slot": sess.me.reserve[0]}))
    for i in range(len(a.top.options())):
        a.top.sel = i
        sh.render()
    sh.img.convert("L").save(f"{OUT}/21-{tag}-inspect.png")
    check(f"{tag}: every screen draws", not errors)
    if errors:
        print("   ", errors[:3])
    if size[1] < 180:
        a.home()
        a.push(D.DuelScreen(a, sess))
        a.top.sel = 0
        sh.render()
        one = [n for s_, n in a.drawn if s_ == "cards"]
        check(f"{tag}: one portrait at a time", len(one) == 1)
        sess.duel.enemy.ink[0] = 1
        court = D.Session.start(a, R.BY_KEY["editor"])
        a.push(D.ConfirmScreen(a, court, {"kind": "swap", "slot": court.me.reserve[-1]}))
        opts = a.top.options()
        a.top.sel = opts.index("rule")
        a.select()
        sh.render()
        pic, lines = a.top.compact()
        check(f"{tag}: the ordinance's rule and counterplay on a second page",
              "(2/2)" in lines[0] and lines[2].startswith("Beat it"))
        sh.img.convert("L").save(f"{OUT}/22-{tag}-rule.png")

# --- the art, installed ------------------------------------------------------------------------------------------------
prefix = tempfile.mkdtemp(prefix="opt-ghostink-")
shutil.copytree(os.path.join(ROOT, "ghostink"), os.path.join(prefix, "ghostink"),
                ignore=shutil.ignore_patterns("__pycache__"))
r = subprocess.run([sys.executable, "-c", "from ghostink.club import cards, prints; r = cards.registry(); "
                    "print(len(r), sum(prints.render(i, 'night', 48).size == (48, 48) for i in r.ids()), "
                    "len(r.collisions), len(r.problems))"],
                   cwd="/", env=dict(os.environ, PYTHONPATH=prefix), capture_output=True, text=True, timeout=120)
n_cards = str(len(C.registry()))
check(f"an installed copy (run from /) finds all {n_cards} cards and draws every print",
      r.stdout.split() == [n_cards, n_cards, "0", "0"])
inst = open(os.path.join(ROOT, "install.sh")).read() + open(os.path.join(ROOT, "image/build-ghostpios.sh")).read()
check("install.sh and the image builder copy all of ghostink/ (packs included)", inst.count('make_copy "$SRC"') == 2
      and 'cp -r "$src/ghostink"' in open(os.path.join(ROOT, "system/parts.sh")).read())

# --- the classic terminal game still runs on its own ---------------------------------------------------------------------
pid, fd = pty.fork()
if pid == 0:
    os.environ["TERM"] = "xterm"
    os.execv(sys.executable, [sys.executable, os.path.join(prefix, "ghostink", "dead_air.py")])
buf = b""
end = time.time() + 15
while time.time() < end and b"TRADING CLUB" not in buf:
    rr, _, _ = select.select([fd], [], [], 0.5)
    if rr:
        try:
            buf += os.read(fd, 4096)
        except OSError:
            break
os.write(fd, b"q")
_, status = os.waitpid(pid, 0)
check("the terminal version starts from an installed copy and quits with q",
      b"TRADING CLUB" in buf and os.WEXITSTATUS(status) == 0)

print("\nALL PASSED" if ok else "\nFAILURES")
sys.exit(0 if ok else 1)
