"""Game Boo: the machine, its cartridges, the page they're drawn on, and the app.

Lights Out (extras/lights-out) does most of the work: it scrolls, has a panel
over the scenery, fades, blinks, saves and prints, and a bot in here plays it
to the end. Live play is on the pretend panel controller.

    python3 tests/test_boo.py
    BOO_ROMS=/folder/with/game-boy-test-roms python3 tests/test_boo.py

The second also puts the machine through the community's hardware tests, from
https://github.com/c-sp/game-boy-test-roms.
"""

import glob
import hashlib
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from collections import deque

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
HOME = tempfile.mkdtemp(prefix="ghostink-boo-home")
os.environ["HOME"] = HOME
import fake_epdconfig  # noqa: E402
import fake_ssd1683  # noqa: E402
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

wire = fake_epdconfig.install(os.path.join(ROOT, "vendor"))

from ghostink import boo_engine as E  # noqa: E402
from ghostink import config as configmod  # noqa: E402
from ghostink import engines  # noqa: E402
from ghostink.mirror import Mirror  # noqa: E402
from ghostink.panels import turbo as T  # noqa: E402
from ghostink.panels import waveshare as WS  # noqa: E402
from ghostink.shell import gameboo as G  # noqa: E402
from ghostink.shell import gfx, inbox, keys, web  # noqa: E402
from ghostink.shell import speedtest as S  # noqa: E402
from ghostink.shell.keys import Keyboard, KeyEvent  # noqa: E402
from ghostink.shell.ui import Shell, ShellSource  # noqa: E402

import sitting  # noqa: E402
from sitting import CODE, KNOWN, Sat, make_panel, until  # noqa: E402

sitting.wire = wire
WS._ensure_rpi_gpio_importable()
OUT = os.path.join(tempfile.gettempdir(), "ghostink-boo-test")
os.makedirs(OUT, exist_ok=True)
fails = 0


def check(name, ok, extra=""):
    global fails
    fails += not ok
    print("ok  " if ok else "FAIL", name, extra if not ok else "")


def trouble(f, *a, **k):
    try:
        f(*a, **k)
    except E.Trouble as exc:
        return str(exc)
    return ""


# --- the machine gets built ----------------------------------------------------------------------------------------------
if not E.compiler():
    print("no C compiler here, so nothing to test with")
    sys.exit(0)
strict = subprocess.run([E.compiler(), "-std=gnu17", "-O1", "-Wall", "-Wextra", "-Werror", "-fsyntax-only", *engines.sources(E.SOURCE)],
                        capture_output=True, text=True)
check("not a single warning", strict.returncode == 0, strict.stderr[:600])
E.build()
check("it builds", E.built())
spec = importlib.util.spec_from_file_location("lights", os.path.join(ROOT, "extras", "lights-out", "build.py"))
lights = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lights)
with open(os.path.join(E.SOURCE, "lights-out.gb"), "rb") as fh:
    rom = fh.read()
check("the cartridge in the box is the one its source makes", lights.cartridge() == rom)

# --- cartridges ------------------------------------------------------------------------------------------------------------
check("the one that came with it is on the shelf from the start", [c.name for c in E.carts()] == ["Lights Out"])
os.makedirs(E.MINE)


def cart(name, change=None, where=E.MINE):
    data = bytearray(rom)
    data[0x134:0x143] = name[:15].upper().encode().ljust(15, b"\0")
    for at, v in (change or {}).items():
        data[at] = v
    data[0x14D] = (-sum(data[0x134:0x14D]) - 25) & 255
    os.makedirs(where, exist_ok=True)
    path = os.path.join(where, name)
    with open(path, "wb") as fh:
        fh.write(data)
    return path


mine = cart("Some_Game (USA, Europe) (Rev 1) [!].gb")
cart("Zebra, The (World).gbc", {0x143: 0xC0})
odd = cart("tilting.gb", {0x147: 0x22})
with zipfile.ZipFile(os.path.join(E.MINE, "wrapped.zip"), "w") as z:
    z.writestr("read me.txt", "hello")
    z.writestr("folder/Wrapped Up.gb", bytes(rom[:0x134]) + b"WRAPPED" + bytes(rom[0x13B:]))
with open(os.path.join(E.MINE, "not one.gb"), "wb") as fh:
    fh.write(b"\x07" * 0x9000)
with open(os.path.join(E.MINE, "tiny.gb"), "wb") as fh:
    fh.write(b"\0" * 20)
with zipfile.ZipFile(os.path.join(E.MINE, "holiday.zip"), "w") as z:
    z.writestr("beach.jpg", "sand")
names = [c.name for c in E.carts()]
check("yours are found and named sensibly, and what isn't a cartridge isn't", names == ["Lights Out", "Some Game", "The Zebra", "tilting", "Wrapped Up"], names)
by = {c.name: c for c in E.carts()}
check("one in a zip gets unwrapped to play", os.path.getsize(by["Wrapped Up"].rom()) == len(rom) and by["Wrapped Up"].battery)
check("saves go next to the cartridge, where anything else would look", by["Some Game"].sav() == mine[:-3] + ".sav")
check("...except for the ones that aren't yours", by["Lights Out"].sav().startswith(E.HOME))
check("a chip we don't know is owned up to", by["tilting"].odd == "MBC7" and not by["Some Game"].odd and by["The Zebra"].colour)
for what, name in ((E.free_path(E.FREE[0]), "free"),):
    src = cart("elephant.gb", where=os.path.join(HOME, "elsewhere"))
    with open(src, "rb") as fh:
        good = hashlib.sha256(fh.read()).hexdigest()
    game = (*E.FREE[0][:6], good)
    seen = []
    got = E.fetch(game, lambda a, b: seen.append((a, b)), url=f"file://{src}")
    check("a free one is fetched, checked, and called what it's called", got.name == "Big2Small" and seen[-1][0] == len(rom) and os.path.exists(what))
    os.unlink(what)
    check("one that isn't what it should be is thrown away", "wasn't what" in trouble(E.fetch, E.FREE[0], url=f"file://{src}")
          and os.listdir(os.path.dirname(what)) == [])
    check("no network: says so", "Couldn't fetch" in trouble(E.fetch, E.FREE[0], url=f"file://{src}.nope"))
check("every free one has its author, its licence and a sum", all(len(g) == 7 and g[2] and g[3] and len(g[6]) == 64 for g in E.FREE))


# --- playing Lights Out ------------------------------------------------------------------------------------------------------
def dots(e):
    return np.unpackbits(e.page, axis=1)[:, :e.width].astype(bool)


class Bot:
    """Plays it, a picture at a time, and never gets caught."""
    LEFT, X, Y, CX, CY = 0xFF91, 0xFF8D, 0xFF8E, 0xFF8F, 0xFF90

    def __init__(self, e, watch=None):
        self.e, self.watch = e, watch or (lambda e: None)

    def press(self, n, held=0):
        for _ in range(n):
            self.e.run(1, held)
            self.watch(self.e)

    def step(self):
        """A block nearer the nearest light."""
        e = self.e
        m = [e.peek(0xC100 + i) for i in range(256)]
        here = round(e.peek(self.Y) / 16), round(e.peek(self.X) / 16)
        came, q, goal = {here: None}, deque([here]), None
        while q and goal is None:
            c = q.popleft()
            if m[c[0] * 16 + c[1]] == 3:
                goal = c
            for dy, dx in ((0, 1), (0, -1), (1, 0), (-1, 0)):
                n = c[0] + dy, c[1] + dx
                if n not in came and m[n[0] * 16 + n[1]] < 5:
                    came[n] = c
                    q.append(n)
        path = [goal]
        while came[path[-1]] is not None:
            path.append(came[path[-1]])
        to = path[-2] if len(path) > 1 else goal
        for row, at, way in ((6, 0xFF95, 0xFF96), (12, 0xFF97, 0xFF98)):
            while to[0] == row != here[0]:                            # let him go by
                gap = (e.peek(at) - to[1] * 16) * (1 if e.peek(way) < 128 else -1)
                if not -70 < gap < 30:
                    break
                self.press(1)
        for _ in range(40):
            x, y = e.peek(self.X) - to[1] * 16, e.peek(self.Y) - to[0] * 16
            if not (x or y) or abs(x) > 40 or abs(y) > 40:
                return
            self.press(1, (E.RIGHT if x < 0 else E.LEFT if x else 0) | (E.DOWN if y < 0 else E.UP if y else 0))

    def win(self):
        for _ in range(300):
            if not e.peek(self.LEFT):
                return True
            self.step()
        return False


ours = by["Lights Out"]
e = E.Engine(ours)
e.camera(E.PAGES)
bot, pages = Bot(e), []
bot.press(100)
bot.watch = lambda e: pages.append(e.page.tobytes()) if not e.peek(0xFF92) else None        # until the night begins
bot.press(4, E.START)
bot.press(110)
check("fades don't happen: it's the front page, and then it's the graveyard", len(set(pages)) <= 3 and e.peek(0xFF92) and e.state.holds > 30,
      (len(set(pages)), e.state.holds))
check("it knows its name, and that it can save", e.state.title == "LIGHTS OUT" and e.state.battery and not e.state.odd)

# the page holds still while you walk, and what's on it is the real graveyard, past the edges of the screen
art = lights.art()
shade = {" ": 0, ".": 1, "o": 1, "+": 2, "#": 3}
kind = {".": "grass", ",": "tuft", "=": "path", "c": "lit", "T": "tree", "S": "stone", "H": "hedge", "X": "crypt", "f": "fence"}
world = np.vstack([np.hstack([np.array([[shade[c] for c in r] for r in art[kind[k]]], np.uint8) for k in row]) for row in art["world"]])
whole = ~np.asarray(G.inked(world, 2))


def fits(e):
    """How much of the page is just what the map says is there, wherever on the map it best matches."""
    page = dots(e)[:252]                                              # above the score
    best = 0
    for oy in range(-80, 340, 2):
        for ox in range(-80, 240, 2):
            y0, y1, x0, x1 = max(0, -oy), min(252, 512 - oy), max(0, -ox), min(400, 512 - ox)
            if y1 - y0 < 130 or x1 - x0 < 300:
                continue
            if (page[y0:y1:23, x0:x1:7] == whole[y0 + oy:y1 + oy:23, x0 + ox:x1 + ox:7]).mean() > max(0.8, best - 0.08):
                best = max(best, (page[y0:y1, x0:x1] == whole[y0 + oy:y1 + oy, x0 + ox:x1 + ox]).mean())
    return best


bot.watch = lambda e: None
for _ in range(12):
    bot.step()
check("the scenery's put together right, wherever the page has got to", fits(e) > 0.9, fits(e))


def stroll(camera):
    """Dots of ink changed by the same walk, and how often the page moved."""
    e.load(2)
    e.camera(camera)
    e.run(3)
    was, changed, turns = dots(e), 0, e.state.turns
    for held, n in ((E.RIGHT, 16), (E.DOWN, 14), (E.LEFT, 16), (E.UP, 14)):
        for _ in range(n):
            e.run(4, held)
            now = dots(e)
            changed += int((now != was).sum())
            was = now
    return changed, e.state.turns - turns


e.save(2)
slid, held, stepped = stroll(E.FOLLOWS), stroll(E.PAGES), stroll(E.STEPS)
check("holding still costs a fraction of the ink", held[0] < slid[0] / 2 and held[1] < 8 < slid[1], (slid, held, stepped))
check("steps are in between", held[0] < stepped[0] * 1.1 and stepped[0] < slid[0], (slid, held, stepped))
e.camera(E.PAGES)

# A sky that goes by on its own, as in a story or a fly-past, and faster while right's held. The page holds still for you, but
# not for the game: when it's moving its own camera, the page goes with it
FLY = """
org $100
  nop
  jp start
org $150
start:
  di
  ld sp,$fffe
off:
  ldh a,($44)
  cp 144
  jr nz,off
  xor a
  ldh ($40),a
  ld hl,$8000
  ld de,tiles
  ld b,64
copy:
  ld a,(de)
  ld (hl+),a
  inc de
  dec b
  jr nz,copy
  ld hl,$9800                  ; a sky of four shades, any old how
  ld bc,1024
  ld e,$5d
fill:
  ld a,e
  add a,a
  add a,a
  add a,e
  add a,$1b
  ld e,a
  swap a
  srl a
  srl a
  and 3
  ld (hl+),a
  dec bc
  ld a,b
  or c
  jr nz,fill
  ld a,%11100100
  ldh ($47),a
  xor a
  ldh ($43),a
  ld a,$91
  ldh ($40),a
loop:
  ldh a,($44)
  cp 144
  jr nz,loop
  ld a,$20                     ; the arrows
  ldh ($00),a
  ldh a,($00)
  ldh a,($00)
  ld c,1
  bit 0,a
  jr nz,slow
  ld c,2
slow:
  ldh a,($43)
  add a,c
  ldh ($43),a
gone:
  ldh a,($44)
  cp 144
  jr z,gone
  jr loop
tiles:
  db 0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0
  db $ff,0,$ff,0,$ff,0,$ff,0,$ff,0,$ff,0,$ff,0,$ff,0
  db 0,$ff,0,$ff,0,$ff,0,$ff,0,$ff,0,$ff,0,$ff,0,$ff
  db $aa,$aa,$55,$55,$aa,$aa,$55,$55,$aa,$aa,$55,$55,$aa,$aa,$55,$55
"""
sys.path.insert(0, os.path.join(ROOT, "extras", "lights-out"))
import asm  # noqa: E402
rom_fly = bytearray(asm.assemble(FLY)[0])
rom_fly[0x134:0x143] = b"FLY".ljust(15, b"\0")
rom_fly[0x14D] = (-sum(rom_fly[0x134:0x14D]) - 25) & 255
os.makedirs(os.path.join(HOME, "fly"), exist_ok=True)
with open(os.path.join(HOME, "fly", "Fly.gb"), "wb") as fh:
    fh.write(rom_fly)
f = E.Engine.live(E.Cart(os.path.join(HOME, "fly", "Fly.gb")))
f.camera(E.PAGES)


def fly_by(n, held=0):
    turns = f.state.turns
    for _ in range(n):
        f.run(3, held)
    return f.state.turns - turns


went = fly_by(80)
check("the game moving its own camera, with nobody at the controls: the page goes with it, and the screen's kept in the middle",
      f.state.watching and not f.state.wide and went > 40, went)
went = fly_by(40, E.RIGHT)
check("...till you go somewhere yourself, and then it holds still for you", not f.state.watching and f.state.wide and went < 14, went)
fly_by(80)
check("...and when you let go and it's off by itself again, it's followed again", f.state.watching and not f.state.wide)
f.camera(E.STEPS)
fly_by(40, E.RIGHT)
fly_by(80)
check("...whatever the camera's set to", f.state.watching and not f.state.wide)
f.close()

# he's drawn every other picture, but he's always there
e.load(2)
e.camera(E.FOLLOWS)
e.run(3)
x, y = (e.peek(Bot.X) - e.peek(Bot.CX) + 20) * 2, (e.peek(Bot.Y) - e.peek(Bot.CY) + 3) * 2
seen = []
for _ in range(10):
    e.run(1)
    seen.append(dots(e)[y:y + 32, x:x + 32])
check("someone drawn every other picture is just there", all((a == seen[0]).all() for a in seen) and seen[0][8:20, 8:24].sum() > 40)
e.camera(E.PAGES)
for how, most in ((E.COMIC, 1.0), (E.WOODCUT, 1.0)):
    before = dots(e)
    e.shades(how)
    check(f"shades: {dict(G.SHADES)[how]} is a different picture of the same thing", (dots(e) != before).any())
e.shades(E.FOUR)

# --- keeping your place --------------------------------------------------------------------------------------------------------
left = e.peek(Bot.LEFT)
check("your place is written down", e.keep(0, 90) and ours.note()["seconds"] == 90 and ours.last_picture().shape == (144, 160))
page = e.page.copy()
bot.step()
check("...and gone back to", e.load(0) and e.peek(Bot.LEFT) == left)
check("there's nothing in a slot you haven't used", not e.load(7))
x = e.peek(Bot.X), e.peek(Bot.Y)
for _ in range(6):
    bot.step()
e.save(5)
shutil.copy(os.path.join(E.SOURCE, "lights-out.gb"), os.path.join(HOME, "elsewhere", "Twin.gb"))
twin = E.Engine(E.Cart(os.path.join(HOME, "elsewhere", "Twin.gb")))
both = [m.camera(E.FOLLOWS) and m.load(5) for m in (e, twin)]             # (the way that doesn't depend on where the page had got to)
memory = [0xFF80 + i for i in range(0x20)] + [0xC000 + i for i in range(0x220)]
for held in (E.RIGHT, 0, E.LEFT, E.DOWN):
    e.play(3, held, held, 5)                                          # the one looks ahead, and the other only gets on with it
    twin.run(3, held)
check("looking ahead changes nothing: the game's just where it would have been", all(both) and [e.peek(a) for a in memory] == [twin.peek(a) for a in memory])
page = dots(e)
twin.run(5, E.DOWN)
check("...and what it drew is what was about to happen", (page == dots(twin)).mean() > 0.995, (page == dots(twin)).mean())
e.play(3, E.DOWN, E.DOWN, 5)                                          # it guessed he'd keep going, and he didn't
e.run(12)
right = dots(e)
e.run(1)
check("...or if it isn't, it's soon put right", (right == dots(e)).mean() > 0.995, (right == dots(e)).mean())
twin.close()
e.camera(E.PAGES)
e.load(5)
check("time goes back half a second at a time", e.state.behind >= 3 and e.back(3) and not e.back(99) or e.state.behind == 0)
with open(ours.slot(0), "rb") as fh:
    kept = fh.read()
with open(ours.slot(3), "wb") as fh:                                  # a save from before `wline` was invented, and with something since forgotten
    fh.write(kept.replace(b"\x05wline", b"\x05wlimb"))
check("a save from an older version still opens", e.load(3) and e.peek(Bot.LEFT) == left)
for name, data in (("cut short", kept[:len(kept) // 2]), ("empty", b""), ("nonsense", bytes(range(256)) * 40), ("another game's", kept.replace(b"LIGHTS OUT", b"NIGHTS OUT"))):
    with open(ours.slot(4), "wb") as fh:
        fh.write(data)
    at = e.peek(Bot.LEFT)
    check(f"one that's {name} is turned down, and nothing changes", not e.load(4) and e.peek(Bot.LEFT) == at)
e.load(0)
check("a bot can win it", bot.win())
bot.press(130)
with open(ours.sav(), "rb") as fh:
    sav = fh.read()
check("the best time's in the cartridge's own save, the size any other emulator expects", len(sav) == 0x2000 and sav[0] == 0xB0)
bot.press(5, E.SELECT)
bot.press(330)
with Image.open(os.path.join(ours.folder, "print.pgm")) as im:
    cert = np.asarray(im)
check("and the certificate comes out of the printer", e.state.prints == 1 and cert.shape == (64, 160) and (cert[1:4] < 128).any() and (cert[8:14] > 200).all())
e.close()
e = E.Engine(ours)
Bot(e).press(110)
best = dots(e)
e.restart()
Bot(e).press(110)
check("switched off and on, it still remembers", (dots(e) == best).mean() > 0.995)
e.close()

# a cartridge with a clock in it, and one that goes wrong
clock = E.Cart(cart("clock.gb", {0x147: 0x10}))
e = E.Engine(clock)
e.run(200, 0)
e.close()
check("a cartridge with a clock keeps the time after its memory, as others do", not os.path.exists(clock.sav()) or os.path.getsize(clock.sav()) == 0x2000 + 48)
bad = E.Cart(cart("bad.gb", {0x150: 0xD3}))
e = E.Engine(bad)
e.run(5)
check("one that falls over says so, and doesn't take anything with it", e.state.stuck)
e.close()
check("a file that's gone: in words", "couldn't read" in trouble(E.Engine, type("C", (), {"folder": OUT, "rom": lambda s: "/nowhere", "sav": lambda s: "/n"})()))

# --- pages of other sizes, for other panels -------------------------------------------------------------------------------------------
for size, scale in (((396, 230), 1), ((790, 440), 3), ((330, 300), 2)):
    st = G.Still(G.Order(ours), size)
    check(f"a move at a time in {size[0]} by {size[1]}: {scale} to 1", st.eng.scale == scale and st.picture().size == (160 * scale, 144 * scale))
    a = st.picture().tobytes()
    st.key(KeyEvent(28, "enter", None))
    for _ in range(3):
        st.key(KeyEvent(33, "f", "f"))
    check("...and Enter starts the game", st.picture().tobytes() != a and st.eng.peek(Bot.LEFT) > 0)
    st.key(KeyEvent(105, "left", None))
    check("...you can take it back", st.key(KeyEvent(19, "r", "r")) and "back" in st.words)
    st.close()
    shutil.rmtree(ours.folder)
check("too small a panel: says what it needs", "160 by 144" in trouble(G.Still, G.Order(ours), (250, 90)))

# --- live, on a pretend panel ----------------------------------------------------------------------------------------------------------
for flip in (False, True):
    shutil.rmtree(ours.folder, ignore_errors=True)
    sat = Sat(G.Order(ours), flip=flip, plus_black=not flip, known=dict(KNOWN, black=0 if flip else 1))
    name = "upside down: " if flip else ""
    check(name + "it's playing, asking nothing", sat.playing() and sat.keys.empty())
    check(name + "the ink settles on exactly what it should show", sat.right())
    Image.fromarray(((1 - np.clip(sat.chip.ink, 0, 1)) * 255).astype(np.uint8)).save(f"{OUT}/title{flip}.png")
    time.sleep(1.2)
    sat.tap("enter")
    check(name + "a tap's enough to start the game", until(lambda: np.unpackbits(sat.live._page(), axis=1)[267, 40:360].all(), 6))
    time.sleep(2)
    sat.held.put((CODE["left"], True))
    time.sleep(1.2)
    sat.held.put((CODE["left"], False))
    fps = sat.live.fps
    if not flip:
        check("...and it keeps up", fps > 5, fps)
        sat.tap("c")
        check("C: how the page moves", sat.says("in steps") and sat.live.o.camera == E.STEPS)
        sat.tap("v")
        check("V: the shades", sat.says("comic") and ours.note()["shades"] == E.COMIC)
        sat.tap("-")
        check("- and =: the ink", sat.says("32 ms") and G.settings()["push"] == 32)
        sat.tap("=")
        check("...and back", sat.says("40 ms"))
        sat.held.put((CODE["r"], True))
        check("R: that didn't happen", sat.says("Taking it back"))
        sat.held.put((CODE["r"], False))
        time.sleep(1)
        before = sat.live.seconds
        sat.held.put((CODE["f"], True))
        time.sleep(1.2)
        sat.held.put((CODE["f"], False))
        check("F: get on with it", sat.live.seconds - before > 2.5, sat.live.seconds - before)
        sat.tap("p")
        photos = os.path.join(HOME, "Pictures", "gameboo", "Lights Out*.png")
        check("P: a photograph, and a copy in Pictures", until(lambda: glob.glob(photos)) and Image.open(glob.glob(photos)[0]).size == (640, 576))
        for _ in range(60):
            time.sleep(0.25)
            sat.keys.put("space")
            if "Pictures" in sat.live.words:
                break
        check("...any key, and you're back", sat.says("Pictures"))
    check(name + "the ink's right after all that", sat.right())
    sat.tap("esc")
    time.sleep(0.6)
    paused = sat.live.eng.state.pictures
    time.sleep(0.4)
    check(name + "paused is paused", sat.live.eng.state.pictures == paused and os.path.exists(ours.slot(0)))
    sat.keys.put("esc")
    check(name + "Esc again: back in", until(lambda: sat.live.eng.state.pictures > paused))
    check(name + "leave, and the panel's put back on its own settings", sat.leave() and not sat.chip.sins and sat.live.why == "", sat.chip.sins[:3])
    check(name + "...having been fair to the ink", sat.chip.worst < 3000, sat.chip.worst)

order = G.Order(ours)
check("what suits a cartridge is remembered with it", order.camera == E.PAGES if ours.note().get("camera") is None else order.camera == ours.note()["camera"])
sat = Sat(order)
check("carry on: right where you left it", sat.playing() and sat.says("Right where you left it"))
sat.live.eng.p.kill()
check("the engine falling over: the panel comes back, with a reason", sat.over() and "gave up" in sat.live.why, sat.live.why)

# the photograph: ours, worked out all at once, against Waveshare's own, a dot at a time
chip = fake_ssd1683.Chip()
panel = make_panel(chip)
picture = np.random.default_rng(3).integers(0, 4, (300, 400)).astype(np.uint8)
sent = []


def listen(epd):
    sent.clear()
    epd.send_data2 = lambda data, real=type(epd).send_data2: (sent.append(bytes(data)), real(epd, data))


epd = panel._epd
listen(epd)
T.Turbo(epd).develop(picture)
got = [s for s in sent if len(s) == 15000]
listen(epd)
epd.display_4Gray(epd.getbuffer_4Gray(Image.fromarray(np.array([0xFF, 0xC0, 0x80, 0x00], np.uint8)[picture], "L")))
check("a photograph goes to the panel just as Waveshare's driver would send it", got == [s for s in sent if len(s) == 15000] and len(got) == 2)


# --- a controller ------------------------------------------------------------------------------------------------------------------------
class Ev:
    def __init__(self, type, code, value):
        self.type, self.code, self.value = type, code, value


codes = type("ecodes", (), {"EV_KEY": 1, "EV_REL": 2, "EV_ABS": 3, "EV_SYN": 0})
kb, got = Keyboard(), []
kb.watch = lambda *a: got.append(a)
kb.pad("pad", {0: (0, 255), 1: (0, 255), 16: (-1, 1), 17: (-1, 1), 5: (0, 255)})
for ev in (Ev(3, 16, -1), Ev(3, 16, 0), Ev(3, 0, 255), Ev(3, 0, 200), Ev(3, 0, 128), Ev(3, 5, 200), Ev(1, 305, 1), Ev(1, 305, 0), Ev(1, 544, 1),
           Ev(1, 544, 0), Ev(1, 290, 1), Ev(1, 290, 0)):
    kb._feed("pad", ev, codes)
check("a controller: pad and stick are the arrows, buttons are themselves", got == [
    (105, True), (105, False), (106, True), (106, False), (305, True), (305, False), (103, True), (103, False), (304, True), (304, False)], got)
said = []
while not kb.events.empty():
    said.append(kb.events.get().name)
check("...and to the rest of the shell they're arrows, Enter and Esc", said == ["left", "right", "esc", "up", "enter"], said)
check("in a game they're A, B, Start and Select, the way round they were", (G.PAD[keys.EAST], G.PAD[keys.SOUTH], G.PAD[keys.START], G.PAD[keys.SELECT]) == (E.A, E.B, E.START, E.SELECT))


check("the pause page has room for everything it says", all(len(gfx.wrap(t, G.Pause.WIDE - 18)) <= 2 for t in [
    *G.SAYS.values(), "Your place is kept. 16 pictures a second, 17 at best."]))


# --- in the shell ---------------------------------------------------------------------------------------------------------------------------
def shell(size=(400, 300)):
    return Shell(configmod.Config(panel="mock", inbox="off", timezone="off", senses="off"), size)


def key(sh, *names):
    for n in names:
        sh.handle(KeyEvent(30, n, n if len(n) == 1 else None))
        sh.render()


sh = shell()
sh.on_device(keys.DeviceEvent("added", "controller", "Some Pad"))
sh.render()
check("plugging a controller in gets a hello", sh.toast and sh.toast[0].startswith("Controller"))
sh.stop()
shutil.rmtree(ours.folder, ignore_errors=True)
for size in ((400, 300), (264, 176), (250, 122), (296, 128), (200, 200), (800, 480), (640, 384)):
    sh = shell(size)
    app = sh.open_app("gameboo")
    sh.render()
    a = sh.img.tobytes()
    key(sh, "down", "down")
    check(f"{size[0]} by {size[1]}: the shelf draws, and you can walk along it", app.sel == 2 and sh.img.tobytes() != a)
    sh.img.convert("L").save(f"{OUT}/shelf-{size[0]}x{size[1]}.png")
    app.sel = next(i for i, r in enumerate(app.rows) if r[0] == "cart" and r[1].name == "Lights Out")
    key(sh, "enter")
    room = app._room()
    if room[0] >= 160 and room[1] >= 144:
        check("...play a move at a time, and Esc puts it away", app.still is not None and (key(sh, "enter", "f", "left"), sh.img.convert("L").save(
            f"{OUT}/still-{size[0]}x{size[1]}.png"), key(sh, "esc"))[2] is None and app.still is None and app.rows[0][1].name == "Lights Out")
    else:
        check("...and it says why it can't", app.still is None and "160 by 144" in app.why, app.why)
    app.close()

sh = shell()
app = sh.open_app("gameboo")
free = next(i for i, r in enumerate(app.rows) if r[0] == "free")
app.sel = free
real, E.fetch = E.fetch, lambda game, say, stop: real(game[:6] + (good,), say, stop, url=f"file://{src}")
key(sh, "enter")
until(lambda: getattr(app, "fetched", None))
app.tick(0)
sh.render()
check("Enter on a free one: fetched, and straight into it", app.still is not None and app.still.o.cart.name == "Big2Small")
key(sh, "esc")
E.fetch = lambda *a: (_ for _ in ()).throw(E.Trouble("Couldn't fetch it: no route to host"))
app.sel = next(i for i, r in enumerate(app.rows) if r[0] == "free")
key(sh, "enter")
check("...or it says why not", until(lambda: "no route" in app.why))
E.fetch = real
app.sel = next(i for i, r in enumerate(app.rows) if r[0] == "cart" and r[1].name == "tilting")
key(sh, "enter")
check("a chip it doesn't know: says which", "MBC7" in app.why and app.still is None)
check("cartridges sent from a phone, or downloaded, go in the folder", inbox.place_for("Tetroid.gb") == E.MINE and web.destination("x.GBC") == E.MINE)
sh.apps.clear()
inbox.open_item(sh, {"kind": "file", "path": mine})
check("...and opening one opens it here", sh.apps[-1].kind == "gameboo" and sh.apps[-1].picked()[1].name == "Some Game")

# the whole way through: the shell lends its panel, and gets it back. This panel was told which way is black by
# an older version, which asked in a way that got the wrong answer
S.keep({**{k: v for k, v in KNOWN.items() if k != "black"}, "box": 3, "proven": True})
shutil.rmtree(ours.folder, ignore_errors=True)
chip = fake_ssd1683.Chip(dead_ms=20, black_ms=30)
panel = make_panel(chip)
cfg = configmod.Config(inbox="off", timezone="off", senses="off", poll_ms=20, settle_ms=20)
sh = Shell(cfg, (400, 300))
sh.mirror = Mirror(ShellSource(sh), panel, 0, cfg)
stop = threading.Event()
threading.Thread(target=sh.mirror.run, args=(stop,), daemon=True).start()
app = sh.open_app("gameboo")
app.sel = next(i for i, r in enumerate(app.rows) if r[0] == "cart" and r[1].name == "Lights Out")
sh.render()
check("on the 4.2\" V2 it's live", app.quick())
key(sh, "enter")
check("Enter: it asks which way is black, since what it was told can't be trusted", until(lambda: chip.ink[150:206, 110:170].mean() > 0.95, 15)
      and chip.ink[150:206, 230:290].mean() < 0.05 and app.grabs and not app.live.flashed)
time.sleep(0.2)
key(sh, "left")
check("...and then the panel's borrowed, and the keyboard's listened to directly", until(lambda: app.grabs and app.live.flashed, 15) and sh.keyboard.watch is not None)
time.sleep(2.5)
sh.keyboard.raw(28, 1)
time.sleep(0.05)
sh.keyboard.raw(28, 0)
check("...and the game hears it", until(lambda: np.unpackbits(app.live._page(), axis=1)[267, 40:360].all()))
check("...and black's black and white's white", until(lambda: ((chip.ink > 0.5) == np.unpackbits(app.live._page(), axis=1)).all(), 6)
      and S.kept()["black"] == 1 and "box" not in S.kept())
sh.keyboard.raw(1, 1)
sh.keyboard.raw(1, 0)
time.sleep(0.6)
for n in ("up", "enter"):
    sh.handle(KeyEvent(30, n, None))
check("leaving: the shell's screen is back", until(lambda: not app.grabs, 15) and sh.keyboard.watch is None and until(
    lambda: chip.lut is None and not chip.powered and ((chip.ink <= 0.5) == np.asarray(sh.img.convert("1"), dtype=bool)).mean() > 0.97 or sh.render()))
sh.render()
check("...with the last thing you saw on the stone, and nothing broken", app.rows[0][1].name == "Lights Out" and app._note(app.rows[0][1]).get("when")
      and app.seen[ours.key][1].any() and chip.sins == [] and app.why == "", chip.sins[:3])
stop.set()
sh.stop()
sh = shell()
row = [r for r in __import__("ghostink.shell.apps", fromlist=["x"]).AppsApp(sh).rows if r[2] == "gameboo"]
check("it's in the parts bay, with the games", len(row) == 1 and row[0][0] == "Game Boo")
sh.stop()

# --- against the real thing --------------------------------------------------------------------------------------------------------------------
roms = os.environ.get("BOO_ROMS")
if roms:
    exe = os.path.join(OUT, "boo_check")
    core = [os.path.join(E.SOURCE, f) for f in ("gb.c", "ppu.c", "apu.c")]
    subprocess.run([E.compiler(), "-std=gnu17", "-O2", f"-I{E.SOURCE}", os.path.join(ROOT, "tests", "boo_check.c"), *core, "-o", exe], check=True)

    def run(path, how, n, *more):
        return subprocess.run([exe, os.path.join(roms, path), how, str(n), *more], capture_output=True, text=True, timeout=120).stdout.strip()
    todo = []
    for part in ("acceptance", "emulator-only"):
        for path in sorted(glob.glob(os.path.join(roms, "mooneye-test-suite", part, "**", "*.gb"), recursive=True)):
            for_us = os.path.basename(path)[:-3].partition("-")[2]
            if not for_us or "dmgABC" in for_us or "G" in for_us:     # some are about other models
                todo.append(path)
    bad = [os.path.basename(p) for p in todo if run(p, "mooneye", 1200) != "pass"]
    check(f"mooneye: {len(todo)} tests of what the chips do and when", len(todo) > 80 and not bad, bad)
    bad = [p for p in ("cpu_instrs/cpu_instrs.gb", "instr_timing/instr_timing.gb", "mem_timing/mem_timing.gb", "mem_timing-2/mem_timing.gb",
                       "dmg_sound/dmg_sound.gb", "cgb_sound/cgb_sound.gb") if run("blargg/" + p, "blargg", 5000) != "pass"]
    check("blargg: the processor, the timing and both machines' sound", not bad, bad)
    for path, ref, n, press in (("dmg-acid2/dmg-acid2.gb", "dmg-acid2/dmg-acid2-dmg.png", 60, ""), ("cgb-acid2/cgb-acid2.gbc", "cgb-acid2/cgb-acid2.png", 60, ""),
                                ("mbc3-tester/mbc3-tester.gb", "mbc3-tester/mbc3-tester-dmg.png", 200, ""),
                                ("rtc3test/rtc3test.gb", "rtc3test/rtc3test-basic-tests-dmg.png", 1000, "60:16"),
                                ("rtc3test/rtc3test.gb", "rtc3test/rtc3test-range-tests-dmg.png", 900, "60:8,80:16"),
                                ("rtc3test/rtc3test.gb", "rtc3test/rtc3test-sub-second-writes-dmg.png", 1900, "60:8,80:8,100:16")):
        shot = os.path.join(OUT, "shot.pgm")
        run(path, "picture", n, press, shot)
        a, b = (np.asarray(Image.open(p).convert("RGB")).astype(int) for p in (shot, os.path.join(roms, ref)))
        check(f"{os.path.basename(ref)[:-4]}: the same picture as the real thing, dot for dot", (abs(a - b) < 9).all())

shutil.rmtree(HOME, ignore_errors=True)
print("ALL PASSED" if not fails else f"{fails} FAILURES")
sys.exit(bool(fails))
