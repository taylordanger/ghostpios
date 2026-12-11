"""Dead Air Trading Club: the rules shared by the terminal game and the
illustrated one, the art (every portrait and sprite), the duel screens at
400x300 and on small panels, and June's trade in separate home folders."""

import os
import pty
import random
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
os.environ["HOME"] = os.path.join(homes, "first")
os.makedirs(os.environ["HOME"])

from PIL import Image  # noqa: E402

from ghostink import config as configmod  # noqa: E402
from ghostink import dead_air as rules  # noqa: E402
from ghostink.shell import deadair as game  # noqa: E402
from ghostink.shell.keys import KeyEvent  # noqa: E402
from ghostink.shell.ui import Shell  # noqa: E402

OUT = "/tmp/ghostink-deadair-test"
os.makedirs(OUT, exist_ok=True)
ok = True


def check(label, cond):
    global ok
    print(("ok  " if cond else "FAIL"), label)
    ok = ok and cond


class Dice:
    """A rival that never swaps (or always does), counting its rolls."""

    def __init__(self, swap=False):
        self.swap, self.rolls = swap, 0

    def randrange(self, n):
        self.rolls += 1
        return 0 if self.swap else 1


# --- the art ---------------------------------------------------------------------------------------------
atlas = game.Art.atlas()
check("card ids 0-11 are the sheet's order", atlas["cards"]["names"] == [c.name for c in rules.CARDS])
sheet = Image.open(os.path.join(ROOT, "ghostink/art/dead_air/cards.png")).convert("1")
contact = Image.new("1", (12 * 100, 100 + 4 * 52), 1)
blank_free = True
for i in range(12):
    t = game.card_art(i)
    col, row = i % 4, i // 4
    same = t.tobytes() == sheet.crop((col * 96, row * 96, col * 96 + 96, row * 96 + 96)).tobytes()
    ink = 96 * 96 - sum(bin(b).count("1") for b in t.tobytes())
    blank_free = blank_free and same and t.size == (96, 96) and 200 < ink < 96 * 96 - 200
    contact.paste(t, (i * 100, 0))
for i, name in enumerate(atlas["port_signal"]["names"]):
    t = game.town_art(name)
    ink = 48 * 48 - sum(bin(b).count("1") for b in t.tobytes())
    blank_free = blank_free and t.size == (48, 48) and 50 < ink < 48 * 48 - 50
    contact.paste(t, ((i % 16) * 52 + 4 * (i // 16), 104 + (i // 16) * 52))
contact.convert("L").save(f"{OUT}/00-every-picture.png")
check("every portrait and sprite is cut where atlas.json says, none blank", blank_free)
check("tiles are cached", game.card_art(3) is game.card_art(3) and game.card_art(3, 48).size == (48, 48))

# Read from wherever ghostink is installed, not from where it's run.
prefix = tempfile.mkdtemp(prefix="opt-ghostink-")
shutil.copytree(os.path.join(ROOT, "ghostink"), os.path.join(prefix, "ghostink"),
                ignore=shutil.ignore_patterns("__pycache__"))
r = subprocess.run([sys.executable, "-c", "from ghostink.shell.deadair import Art, card_art; "
                    "print(card_art(11).size, Art.tile('port_signal', 15).size)"],
                   cwd="/", env=dict(os.environ, PYTHONPATH=prefix), capture_output=True, text=True, timeout=60)
check("an installed copy finds its art (run from /)", r.returncode == 0 and "(96, 96) (48, 48)" in r.stdout)
inst = open(os.path.join(ROOT, "install.sh")).read() + open(os.path.join(ROOT, "image/build-ghostpios.sh")).read()
check("install.sh and the image builder copy all of ghostink/ (art included)",
      inst.count('cp -r "$SRC/ghostink"') == 2)

# --- the rules -------------------------------------------------------------------------------------------
check("decks: June trades Marquee Moth for your Low Tide",
      rules.decks(0, False) == ([0, 1, 2, 3], [5, 4, 6]) and rules.decks(0, True) == ([0, 4, 2, 3], [5, 1, 6]))


def policy(duel_or_sides, turn):
    """Swap in the first reserve card every third turn, otherwise strike."""
    return "swap" if turn % 3 == 2 and duel_or_sides.reserve else "strike"


def terminal_duel(rival, seed):
    """The curses game's duel(), with its menus answered by the policy."""
    random.seed(seed)
    turn = [0]
    seen = {}
    state = {}

    def fake_choose(win, title, info, options):
        if title.startswith(("You won", "Rival wins")):
            seen["end"] = (title, info[0])
            return 0
        if options and options[0] == "Strike":
            state["reserve"] = len(options) - 1
            move = policy(type("S", (), {"reserve": options[1:]}), turn[0])
            turn[0] += 1
            return 1 if move == "swap" else 0
        return 0                                     # "Play card"
    real = rules.choose
    rules.choose = fake_choose
    try:
        won = rules.duel(None, rival, False)
    finally:
        rules.choose = real
    return won, seen["end"][1]


def shell_rules_duel(rival, seed):
    random.seed(seed)
    d = rules.Duel(rival, False)
    turn = 0
    while not d.over:
        if policy(d.player, turn) == "swap":
            d.play(d.player.reserve[0])
        else:
            d.strike()
        turn += 1
    return d.result, d.last


same = all(terminal_duel(r, s) == shell_rules_duel(r, s) for r in range(3) for s in range(25))
check("the terminal game and the panel game play the same duels (75 seeded)", same)

# --- the game on the panel, 400x300 ---------------------------------------------------------------------------
shell = Shell(configmod.Config(panel="mock", inbox="off", timezone="off"), (400, 300))


def key(name):
    shell.handle(KeyEvent(30, name, None))


def snap(name):
    shell.render()
    shell.img.convert("L").save(f"{OUT}/{name}.png")


shell.open_app("apps")
apps = shell.apps[shell.active]
rows = [r[0] for r in apps.rows]
check("Apps has a Games heading with Dead Air in it, once", rows.count("Dead Air Trading Club") == 1
      and rows.index("GAMES") < rows.index("Dead Air Trading Club") < rows.index("PROGRAMS"))
row = rows.index("Dead Air Trading Club")
for _ in range(apps.pickable.index(row)):
    key("down")                                     # the Next button
key("enter")                                        # the Select button
app = shell.apps[shell.active]
check("...and Down, Down... Enter there opens the illustrated game", app.kind == "deadair")
check("...once", sum(1 for x in shell.apps if x.kind == "deadair") == 1)
if apps in shell.apps:
    shell._remove(apps)
app.rng = dice = Dice()
snap("01-town")
town = {n for s, n in app.drawn if s == "port_signal"}
names = atlas["port_signal"]["names"]
check("the town shows June at the cinema, Kit at the bait shop, Wren at the radio station",
      {names.index(n) for n in ("Cinema", "June", "Bait Shop", "Kit", "Radio Station", "Wren")} <= town)
drawn_cards = set()


def content():
    return shell.hits["panes"][0]["content"]


def portrait_on_screen(card, x, y, size=96):
    cx0, cy0 = content()[:2]
    crop = shell.img.crop((cx0 + x, cy0 + y, cx0 + x + size, cy0 + y + size)).convert("1")
    return crop.tobytes() == game.card_art(card, size).tobytes()


key("enter")                                       # June
snap("02-duel")
duel = app.duel
check("Enter on a rival starts a duel", app.screen == "duel" and duel.rival == 0)
check("both active portraits are on the duel screen", portrait_on_screen(duel.player.active, 1, 1)
      and portrait_on_screen(duel.enemy.active, content()[2] - content()[0] - 97, 1))
drawn_cards |= {n for s, n in app.drawn if s == "cards"}
before = (duel.turn, dict(duel.player.hp), dict(duel.enemy.hp), duel.player.active, list(duel.player.reserve),
          duel.last, duel.intent, dice.rolls)
for k in range(1, 4):
    app.sel = k
    key("enter")
    snap(f"03-inspect-{k}")
    out = duel.player.active
    check(f"inspect {rules.CARDS[app.card].name}: its portrait, and the outgoing card's too",
          app.screen == "inspect" and ("cards", app.card) in app.drawn and ("cards", out) in app.drawn)
    drawn_cards |= {n for s, n in app.drawn if s == "cards"}
    check(f"...the portrait is really there ({rules.CARDS[app.card].name})", portrait_on_screen(app.card, 1, 1))
    key("esc")
after = (duel.turn, dict(duel.player.hp), dict(duel.enemy.hp), duel.player.active, list(duel.player.reserve),
         duel.last, duel.intent, dice.rolls)
check("inspect and back cost no turn, and the rival's intent stays put", before == after and app.screen == "duel")
check("Back from inspect leaves that card picked", app.sel == 3)
app.sel = 1                                         # Low Tide in, Ghostie Under Glass out: Shield
key("enter")
key("enter")
check("a swap sets off the outgoing card's Echo (Shield)", "Ghostie Under Glass echoes Shield." in duel.last)
check("a shielded hit is blocked", "Rival hits: Blocked." in duel.last and not duel.player.shield)
snap("04-shield")
fell = False
for _ in range(20):
    app.sel = 0
    key("enter")
    if "falls." in duel.last.split(" Rival")[0]:
        fell = True
        break
snap("05-knockout")
check("strikes knock a rival card out and the next comes in", fell and len(duel.enemy.fallen) == 1)
drawn_cards |= {n for s, n in app.drawn if s == "cards"}
key("esc")
check("Esc in a duel asks first", app.screen == "leave")
snap("06-leave")
key("esc")
check("...and Esc again keeps playing", app.screen == "duel" and not duel.over)
key("esc")
key("down")
key("enter")
check("Forfeit ends the duel, lost, back in town", app.screen == "town" and duel.result is False and duel.forfeited)

# A rival that swaps: its intent says so, and it does.
app.rng = Dice(swap=True)
app.sel = 2
key("enter")                                       # Wren
check("a rival about to swap shows it", app.duel.intent == "Swap")
snap("07-intent-swap")
app.sel = 0
key("enter")
check("...and swaps", app.duel.enemy.active != 10 and "Rival hits" not in app.duel.last)
drawn_cards |= {n for s, n in app.drawn if s == "cards"}
app.duel.forfeit()
app.screen = "town"

# The mouse: one click picks Kit's bait shop, a second starts the duel.
shell.render()
cx0, cy0 = content()[:2]
box = next(b for b, i in app._hits if i == 1)
shell._click(cx0 + (box[0] + box[2]) // 2, cy0 + (box[1] + box[3]) // 2, "left")
check("a click picks Kit", app.sel == 1 and app.screen == "town")
shell._click(cx0 + (box[0] + box[2]) // 2, cy0 + (box[1] + box[3]) // 2, "left")
check("a second click starts that duel", app.screen == "duel" and app.duel.rival == 1)
app.duel.forfeit()
app.screen = "town"

# Victory against Kit and Wren; then June, and her trade.
for rival in (1, 2, 0):
    app.rng = Dice()
    app.sel = rival
    key("enter")
    for _ in range(60):
        if app.screen != "duel":
            break
        shell.render()
        drawn_cards |= {n for s, n in app.drawn if s == "cards"}
        app.sel = 0
        key("enter")
    check(f"beating {rules.RIVALS[rival].split(',')[0]} by striking", app.screen == "result" and app.duel.result)
    snap(f"08-won-{rival}")
    key("enter")
    if rival != 0:
        check("...and back to town", app.screen == "town")
check("June offers her trade after you beat her", app.screen == "trade")
snap("09-trade")
key("enter")                                        # Accept
trade = os.path.join(os.environ["HOME"], ".local/share/ghostink/dead-air-trade")
check("accepting saves it at ~/.local/share/ghostink/dead-air-trade", os.path.exists(trade) and app.screen == "town")

# Reopen: the decks have swapped.
shell._remove(app)
shell.open_app("deadair")
app = shell.apps[shell.active]
app.rng = Dice()
snap("10-town-traded")
key("enter")
check("reopened: you have Marquee Moth, June has Low Tide",
      [app.duel.player.active] + app.duel.player.reserve == [0, 4, 2, 3]
      and [app.duel.enemy.active] + app.duel.enemy.reserve == [5, 1, 6])
for k in range(1, 4):
    app.sel = k
    key("enter")
    shell.render()
    drawn_cards |= {n for s, n in app.drawn if s == "cards"}
    key("esc")
for _ in range(60):
    if app.screen != "duel":
        break
    shell.render()
    drawn_cards |= {n for s, n in app.drawn if s == "cards"}
    app.sel = 0
    key("enter")
key("enter")
check("June uses Low Tide in the rematch, and doesn't offer again", app.screen == "town")
check("every card's portrait shows up somewhere in play", drawn_cards == set(range(12)))

# Declining, in another home.
os.environ["HOME"] = os.path.join(homes, "second")
os.makedirs(os.environ["HOME"])
shell._remove(app)
shell.open_app("deadair")
app = shell.apps[shell.active]
app.rng = Dice()
key("enter")
for _ in range(60):
    if app.screen != "duel":
        break
    app.sel = 0
    key("enter")
key("enter")
key("down")
key("enter")                                        # Keep Low Tide
check("declining saves nothing", app.screen == "town" and not rules.traded())
shell._remove(app)
shell.open_app("deadair")
app = shell.apps[shell.active]
app.rng = Dice()
key("enter")
check("reopened: decks unchanged", [app.duel.player.active] + app.duel.player.reserve == [0, 1, 2, 3]
      and [app.duel.enemy.active] + app.duel.enemy.reserve == [5, 4, 6])
check("the first home's trade is untouched", os.path.exists(trade))
shell._remove(app)

# --- small panels: one portrait, the one you've picked ---------------------------------------------------------
for size in ((296, 128), (250, 122), (264, 176), (800, 480)):
    small = Shell(configmod.Config(panel="mock", inbox="off", timezone="off"), size)
    small.open_app("deadair")
    a = small.apps[small.active]
    a.rng = Dice()

    def k2(name):
        small.handle(KeyEvent(30, name, None))
    tag = f"{size[0]}x{size[1]}"
    small.render()
    small.img.convert("L").save(f"{OUT}/20-{tag}-town.png")
    k2("enter")
    small.render()
    one = [n for s, n in a.drawn if s == "cards"]
    k2("down")
    small.render()
    picked = [n for s, n in a.drawn if s == "cards"]
    small.img.convert("L").save(f"{OUT}/21-{tag}-duel.png")
    k2("enter")
    small.render()
    small.img.convert("L").save(f"{OUT}/22-{tag}-inspect.png")
    insp = [n for s, n in a.drawn if s == "cards"]
    k2("esc")
    k2("esc")
    small.render()
    k2("esc")
    for _ in range(60):
        if a.screen != "duel":
            break
        a.sel = 0
        k2("enter")
        small.render()
    small.img.convert("L").save(f"{OUT}/23-{tag}-result.png")
    if size[1] < 180:
        check(f"{tag}: one portrait at a time, the picked card's", one == [0] and picked == [1] and insp == [1])
    else:
        check(f"{tag}: the full duel screen", len(one) >= 2)
    check(f"{tag}: plays to the end", a.screen == "result")

print("\nALL PASSED" if ok else "\nFAILURES")

# --- the terminal game still runs on its own ----------------------------------------------------------------------
pid, fd = pty.fork()
if pid == 0:
    os.environ["TERM"] = "xterm"
    os.execv(sys.executable, [sys.executable, os.path.join(prefix, "ghostink", "dead_air.py")])
buf = b""
end = time.time() + 15
while time.time() < end and b"TRADING CLUB" not in buf:
    r, _, _ = select.select([fd], [], [], 0.5)
    if r:
        try:
            buf += os.read(fd, 4096)
        except OSError:
            break
os.write(fd, b"q")
_, status = os.waitpid(pid, 0)
term_ok = b"TRADING CLUB" in buf and os.WEXITSTATUS(status) == 0
print(("ok  " if term_ok else "FAIL"), "the terminal version starts from an installed copy and quits with q")
ok = ok and term_ok
print("\nALL PASSED" if ok else "\nFAILURES")
sys.exit(0 if ok else 1)
