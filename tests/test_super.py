"""Game Boo's other machine: the Super Nintendo, its cartridges, the page they're
drawn on, the folder on the card, and the app.

Lights On (extras/lights-on) does most of the work: a street four screens long,
hills that go by at half the speed, words laid over the top, fades, bats, and a
battery. A bot in here lights every lamp. Live play is on the pretend panel
controller. The console itself is bsnes, which has been through more tests than
could be thought of here, so it's only looked at where we've touched it.

    python3 tests/test_super.py              (half a minute of that is the compiler)
"""

import glob
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
HOME = tempfile.mkdtemp(prefix="ghostink-super-home")
os.environ["HOME"] = HOME
import fake_epdconfig  # noqa: E402
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

wire = fake_epdconfig.install(os.path.join(ROOT, "vendor"))

from ghostink import boo_engine as E  # noqa: E402
from ghostink import cartridges, engines  # noqa: E402
from ghostink import config as configmod  # noqa: E402
from ghostink import super_engine as S  # noqa: E402
from ghostink.mirror import Mirror  # noqa: E402
from ghostink.panels import waveshare as WS  # noqa: E402
from ghostink.shell import gameboo as G  # noqa: E402
from ghostink.shell import gfx, inbox, keys, web  # noqa: E402
from ghostink.shell.keys import KeyEvent  # noqa: E402
from ghostink.shell.ui import Shell, ShellSource  # noqa: E402

import sitting  # noqa: E402
from sitting import CODE, Sat, until  # noqa: E402

sitting.wire = wire
WS._ensure_rpi_gpio_importable()
OUT = os.path.join(tempfile.gettempdir(), "ghostink-super-test")
os.makedirs(OUT, exist_ok=True)
fails = 0


def check(name, ok, extra=""):
    global fails
    fails += not ok
    print("ok  " if ok else "FAIL", name, extra if not ok else "")


def trouble(f, *a, **k):
    try:
        f(*a, **k)
    except engines.Trouble as exc:
        return str(exc)
    return ""


# --- the machine gets built ----------------------------------------------------------------------------------------------
if not (engines.compiler() and engines.compiler_plus()):
    print("no compilers here, so nothing to test with")
    sys.exit(0)
strict = subprocess.run([engines.compiler(), "-std=gnu17", "-O1", "-Wall", "-Wextra", "-Werror", "-fsyntax-only", os.path.join(S.SOURCE, "ghost", "art.c")],
                        capture_output=True, text=True)
check("not a single warning in the artist", strict.returncode == 0, strict.stderr[:600])
steps = []
S.build(lambda a, b: steps.append((a, b)))
check("it builds, and says how it's getting on", S.built() and steps[0] == (0, len(S.FILES) + 1) and steps[-1] == (len(S.FILES) + 1, len(S.FILES) + 1))
check("everything it's made of is there to be made", all(os.path.exists(os.path.join(S.SOURCE, f)) for f in S.FILES))
with open(S.program(), "rb") as fh:
    program = fh.read()
for what, data in (("nothing in it", b""), ("nothing but noughts in it", bytes(len(program))), ("only half of it there", program[:len(program) // 2])):
    with open(S.program(), "wb") as fh:                               # what's left if the plug's pulled before it gets to the card
        fh.write(data)
    check(f"a machine with {what} doesn't count as built", not S.built())
with open(S.program(), "wb") as fh:
    fh.write(program)
check("...and a whole one does", S.built())
real, engines.compiler_plus = S.compiler_plus, None
S.compiler_plus = lambda: None
check("no C++ compiler: says what to get", "apt install g++" in trouble(S.build))
S.compiler_plus = engines.compiler_plus = real
check("never more at once than there's memory for", engines.hands(1 << 40) == 1 and engines.hands() >= 1)
for f in ("LICENSE.txt", "GPLv3.txt", "README.md"):
    check(f"it comes with its {f}", os.path.getsize(os.path.join(S.SOURCE, f)) > 500)

ROM = os.path.join(ROOT, "ghostink", "boo", "lights-on.sfc")
with open(ROM, "rb") as fh:
    rom = fh.read()
spec = importlib.util.spec_from_file_location("lights_on", os.path.join(ROOT, "extras", "lights-on", "build.py"))
lights = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lights)
if shutil.which("ca65"):
    check("the cartridge in the box is the one its source makes", lights.cartridge() == rom)
with open(os.path.join(ROOT, "extras", "lights-on", "lights-on.s"), encoding="utf-8") as fh:
    AT = {m[1]: int(m[2], 16) for m in re.finditer(r"^(\w+)\s*= \$([0-9a-f]+)\b", fh.read(), re.M)}
art = lights.art
village = art.Village()

# --- cartridges ------------------------------------------------------------------------------------------------------------
check("ours is on the shelf from the start", [c.name for c in S.carts()] == ["Lights On"])
os.makedirs(S.MINE)

# A very small one: it shows, as eight big bits, for how many pictures "right" has been held
TINY = bytes.fromhex("78 18 FB C2 10 E2 20 A2 FF 1F 9A A9 8F 8D 00 21 9C 00 42 A9 0F 8D 00 21 CB 80 FD".replace(" ", ""))


def label(at_rom, title=b"TINY", mode=0x20, kind=0, country=1, first=0x8000):
    """Thirty-two K with that in it, and a proper label."""
    bank = bytearray(at_rom.ljust(0x7FB0, b"\xff"))
    top = bytearray(0x50)
    top[0x10:0x25] = title.ljust(21)
    top[0x25], top[0x26], top[0x27], top[0x29] = mode, kind, 5, country
    top[0x2C:0x30] = b"\xff\xff\0\0"
    top[0x4C:0x4E] = first.to_bytes(2, "little")
    return bank + top


def put(name, data, where=S.MINE):
    os.makedirs(where, exist_ok=True)
    path = os.path.join(where, name)
    with open(path, "wb") as fh:
        fh.write(data)
    return path


mine = put("Some_Game (USA) (Rev 1) [!].sfc", rom[:-4] + b"mine")
put("Some_Game (World).smc", rom[:-4] + b"mine")                      # the same thing again, under another name
put("Copied.smc", bytes(512) + rom[:-1] + b"\0")                      # with a floppy disk copier's own label on the front
put("Wide, The.sfc", b"\xff" * 0x8000 + label(TINY, b"WIDE", 0x21))   # wired the other way, so the label's further in
put("Fifty.sfc", label(TINY, b"FIFTY", country=2))
put("adapter.sfc", label(TINY, b"ADAPTER", kind=0xE3))
put("not one.sfc", bytes(range(256)) * 512)
put("tiny.sfc", b"\0" * 20)
with zipfile.ZipFile(os.path.join(S.MINE, "wrapped.zip"), "w") as z:  # as a Mac makes them
    z.writestr("__MACOSX/._Wrapped Up.sfc", b"\0\5\x16\7" * 40)
    z.writestr("Wrapped Up.sfc", rom[:-2] + b"\1\1")
by = {c.name: c for c in S.carts()}
check("yours are found and named sensibly, and what isn't a cartridge isn't",
      sorted(by) == ["Copied", "Fifty", "Lights On", "Some Game", "The Wide", "Wrapped Up", "adapter"], sorted(by))
check("the same one twice is only there once", [c.name for c in S.carts()].count("Some Game") == 1)
put("Some_Game (Japan) [T+Eng].sfc", rom[:-4] + b"ours")
check("...but somebody's translation of it is another one, and the two are told apart", {"Some Game (USA) (Rev 1)", "Some Game (Japan) [T+Eng]"}
      <= {c.name for c in G.everything()}, [c.name for c in G.everything()])
os.unlink(os.path.join(S.MINE, "Some_Game (Japan) [T+Eng].sfc"))
check("...and when there's only the one, it goes by its short name again", [c.name for c in G.everything()].count("Some Game") == 1)
check("one in a zip gets unwrapped to play, and the Mac's shadow of it doesn't", os.path.getsize(by["Wrapped Up"].rom()) == len(rom))
check("saves go next to the cartridge, called what everybody calls them", by["Some Game"].sav() == mine[:-4] + ".srm")
check("...except for ours", by["Lights On"].sav().startswith(S.HOME))
check("a European one runs at fifty", by["Fifty"].a_second < 50.1 and by["Some Game"].a_second > 60)
check("an adapter's owned up to", by["adapter"].odd == "Super Game Boy" and not by["Some Game"].odd)
for name in ("Copied", "The Wide", "Fifty", "Wrapped Up"):
    e = S.Engine.live(by[name])
    e.run(3)
    check(f"{name}: it starts", not e.state.stuck and e.state.title.startswith({"Copied": "LIGHTS", "The Wide": "WIDE", "Fifty": "FIFTY", "Wrapped Up": "LIGHTS"}[name])
          and e.state.slow == (name == "Fifty"), e.state.title)
    e.close()

# Wired like the big ones in the shops were: three million bytes, the other way round, fast, with a battery. When it's switched on
# it does what they do. It says hello to the sound chip, sends that a program and waits to hear back (1, 2, 3), tries its battery
# (4), and then counts pictures
SHOP = bytes.fromhex(
    "7818fbc230a2ff1f9aa900005be220a98f8d00219c0042a9018d0d425c208080a9018f10007ead4021c9aad0f9ad4121c9bbd0f9a9028f10007ea200038e4221a9"
    "018d4121a9cc8d4021cd4021d0fba000008b4babb9d380ab8d4121988d4021cd4021d0fbc8c00500d0e7a200038e42219c4121981a8d4021cd4021d0fbad4121c9"
    "5ad0f9a9038f10007eaf0060301a8f0060308f11007ecf006030d006a9048f10007e9c2121a9ff8d2221a97f8d2221a90f8d0021a9818d0042cb80fdc23048e220"
    "ad1042af12007e1a8f12007ec23068408f5af52ffe")


def shop(kind=2, sram=3, mode=0x31):
    bank = label(SHOP, b"SHOP", mode, kind)
    bank[0x7FB0 + 0x28] = sram
    bank[0x7FB0 + 0x3A:0x7FB0 + 0x3C] = (0x80BE).to_bytes(2, "little")
    return bytes(range(256)) * 128 + bank + bytes(i * 7 & 255 for i in range(256)) * (0x2F0000 // 256)


big = shop()
shelf = os.path.join(HOME, "shop")
put("Big One (USA).sfc", big, shelf)
put("Big One (USA).smc", bytes(512) + big, shelf)
with zipfile.ZipFile(os.path.join(shelf, "Big One (USA).zip"), "w", zipfile.ZIP_DEFLATED) as z:
    z.writestr("Big One (USA).sfc", big)
for name in ("sfc", "smc", "zip"):
    e = S.Engine.live(S.Cart(os.path.join(shelf, f"Big One (USA).{name}")))
    for _ in range(40):
        e.play(3, 0, 0, 3)
    got, n = e.peek(0x10), e.peek(0x12)
    e.play(10, 0, 0, 0)
    check(f"one like the shops sold, as a .{name}: the sound chip answers, the battery's there, and it's away", got == 4 and e.peek(0x12) == (n + 10) & 255
          and e.state.title == "SHOP" and e.state.battery and not e.state.stuck, (got, n, e.peek(0x12), e.state.title))
    e.close()
z = S.Cart(os.path.join(shelf, "Big One (USA).zip"))
with open(os.path.join(z.folder, "cart.sfc"), "r+b") as fh:           # the plug came out while it was being unwrapped
    fh.write(bytes(4096))
with open(z.rom(), "rb") as fh:
    check("one that was only half unwrapped gets unwrapped again", fh.read() == big)

# A few had a chip for sums. bsnes knows the answers to most of those. This has one work out a half times 9320
SUMS = bytes.fromhex(
    "7818fbc210e220a2ff1f9aa98f8d00219c00422c007010fba9008d0060a20000bf3f80008d0060e8e00400d0f3ad00608510ad00608511a90f8d0021cb80fd0040"
    "6824")
sums = put("Sums.sfc", b"\xff" * 0x8000 + label(SUMS, b"SUMS", 0x21, 3), shelf)
e = S.Engine.live(S.Cart(sums))
e.run(30)
check("a chip that bsnes can stand in for: it does", e.peek(0x10) | e.peek(0x11) << 8 == 9320 // 2, (e.peek(0x10), e.peek(0x11)))
e.close()
odd = label(TINY, b"ODD", 0x20, 0xF5)
odd[0x7FB0 + 0x0F], odd[0x7FB0 + 0x28] = 2, 3
check("...and one that it can't: says so", "nobody's allowed" in trouble(S.Engine.live, S.Cart(put("Odd.sfc", odd, shelf))))
shutil.rmtree(shelf)

# --- the folder on the card --------------------------------------------------------------------------------------------------
card = os.path.join(HOME, "bootfs", "roms")
real_cards, cartridges.CARDS = cartridges.CARDS, [card]
check("no such folder: nothing said about it", cartridges.card() == "")
on = put("Game (USA).sfc", rom[:-3] + b"\1\2\3", os.path.join(card, "Super Nintendo", "good ones"))
put("._Game (USA).sfc", b"\0\5\x16\7" * 40, os.path.join(card, "Super Nintendo", "good ones"))
put("Too Deep.sfc", rom[:-3] + b"\3\2\1", os.path.join(card, "a", "b", "c"))
with open(os.path.join(E.SOURCE, "lights-out.gb"), "rb") as fh:
    boy = bytearray(fh.read())
boy[0x3FFF] ^= 1
boy[0x134:0x138] = b"CARD"
boy[0x14D] = (-sum(boy[0x134:0x14D]) - 25) & 255
put("Boy.gb", boy, card)
put("Boy.sav", b"\7" * 0x2000, card)
cart = next(c for c in S.carts() if c.name == "Game")
gb = next(c for c in E.carts() if c.name == "Boy")
check("what's in it is on the shelf, folders and all, whichever machine it's for", cartridges.card() == card and cart.path == on and gb.path.startswith(card))
check("...but not from the bottom of a well", "Too Deep" not in [c.name for c in S.carts()])
check("it's never written to: saves are kept at home", cart.sav().startswith(S.HOME) and gb.sav().startswith(E.HOME))
check("a save that's there already is where it starts from", os.path.getsize(gb.sav()) == 0x2000 and open(gb.sav(), "rb").read(1) == b"\7")
with open(gb.sav(), "wb") as fh:
    fh.write(b"\x08" * 0x2000)
check("...once. After that yours is yours", open(gb.sav(), "rb").read(1) == b"\x08")
before = {p: os.stat(p).st_mtime_ns for p in glob.glob(card + "/**", recursive=True)}
e = S.Engine.live(cart)
e.run(120)
e.keep(0, 10)
e.close()
check("playing one doesn't leave so much as a fingerprint", before == {p: os.stat(p).st_mtime_ns for p in glob.glob(card + "/**", recursive=True)})
started = time.monotonic()
for i in range(400):
    put(f"Another {i}.sfc", label(TINY, b"N%03d" % i, first=0x8000), os.path.join(card, "lots"))
many = len(S.carts())
took = time.monotonic() - started
started = time.monotonic()
again = len(S.carts())
check("four hundred of them, and it only reads each once", many == again and time.monotonic() - started < max(0.6, took), (many, again, took, time.monotonic() - started))
shutil.rmtree(os.path.dirname(card))
cartridges.CARDS = real_cards

# --- playing Lights On ------------------------------------------------------------------------------------------------------
ours = by["Lights On"]


def dots(e):
    return np.unpackbits(e.page, axis=1)[:, :e.width].astype(bool)


def two(e, name):
    return e.peek(AT[name]) | e.peek(AT[name] + 1) << 8


e = S.Engine.live(ours)
e.run(120)
check("it knows its name, and that it can save", e.state.title == "LIGHTS ON" and e.state.battery and not (e.state.missing or e.state.slow or e.state.stuck))
check("it's worked out what's what: the street, the hills behind it, and what's written on top", e.state.kinds == ["wwww", "ffff", "ssss"], e.state.kinds)
pages = []
e.run(4, S.START)
for _ in range(100):
    e.run(1)
    if two(e, "where") == 0 or two(e, "bright") < 13:
        pages.append(e.page.tobytes())
check("fades don't happen: nothing's drawn while the lights are down", two(e, "where") == 1 and len(set(pages[20:])) <= 2 and e.state.holds > 20, (len(set(pages[20:])), e.state.holds))
e.run(60)


def written(row, col, text, e=None, boxed=False):
    """Is that what it says there, in black on white (or white on black in a box), as it was drawn?"""
    ink = dots(e or globals()["e"])
    y, x = np.mgrid[:300, :400] * 3 // 4                              # which of the game's dots each of ink's is, and where the screen starts
    x -= 22
    good = total = 0
    for i, c in enumerate(text):
        if c == " " and not boxed:                                    # there's nothing there, so whatever's behind it shows
            continue
        g = lights.glyph(c)
        g = g | np.pad(g, ((0, 0), (1, 0)))[:, :5]
        want = np.zeros((8, 8), bool)
        want[0:7, 1:6] = g > 0
        here = (y >> 3 == row) & (x >> 3 == col + i) & (x >= 0)
        got = ink[here] == (want[y[here] & 7, x[here] & 7] != boxed)
        good, total = good + got.sum(), total + got.size
    return good / total


check("the box says what it says", written(8, 5, "SOMEBODY'S PUT OUT", boxed=True) == 1.0, written(8, 5, "SOMEBODY'S PUT OUT", boxed=True))
light = dots(e)[40:60, 340:380].mean() < 0.2 and dots(e)[205:215, 200:300].mean() < 0.3
e.save(6)
e.load(6)
e.run(10)
check("...and it's no darker outside for having it open, even if that's the first you've seen of it",
      light and dots(e)[40:60, 340:380].mean() < 0.2 and dots(e)[205:215, 200:300].mean() < 0.3, light)
e.run(4, S.B)
e.run(60)
check("the score's in black on white, dot for dot", written(2, 2, "LAMPS 0/9") == 1.0, written(2, 2, "LAMPS 0/9"))
e.save(6)
e.load(6)
e.run(4)
check("...before anything's moved to show that it doesn't", written(2, 2, "LAMPS 0/9") == 1.0, written(2, 2, "LAMPS 0/9"))

# every button gets there
WANT = {S.UP: 0x0800, S.DOWN: 0x0400, S.LEFT: 0x0200, S.RIGHT: 0x0100, S.B: 0x8000, S.A: 0x0080, S.Y: 0x4000, S.X: 0x0040, S.L: 0x0020, S.R: 0x0010,
        S.SELECT: 0x2000, S.START: 0x1000}
got = {}
for b in WANT:
    e.run(3, b)
    got[b] = two(e, "pad")
    e.run(2)
check("all twelve buttons get there, and only those", got == WANT and two(e, "pad") == 0, got)

called = {"A": S.A, "B": S.B, "X": S.X, "Y": S.Y, "L": S.L, "R": S.R}
check("the keys are the buttons it says they are down the side of the page, live and a move at a time", len(G.SUPER.letters) == 6 and all(
    G.SUPER.pad[CODE[k.lower()]] == G.SUPER.named[k.lower()] == called[b] for k, b in G.SUPER.letters))
check("...the arrows, Enter and Tab are what they always are", all(G.SUPER.pad[CODE[n]] == G.SUPER.named[n] == b for n, b in (
    ("up", S.UP), ("down", S.DOWN), ("left", S.LEFT), ("right", S.RIGHT), ("enter", S.START), ("tab", S.SELECT))))
check("...and a controller's are where they were on the real one", [G.SUPER.pad[c] for c in (keys.SOUTH, keys.EAST, keys.WEST, keys.NORTH, keys.SHOULDER_L, keys.SHOULDER_R)]
      == [S.B, S.A, S.Y, S.X, S.L, S.R] and not (set(G.SUPER.pad) & (G.SUPER.back | G.SUPER.hurry | set(G.OURS))))

# the page holds still while he walks, and what's on it is the real street
street, hills = np.asarray(village.im), np.asarray(art.hills())
e.save(2)


def stroll(camera):
    e.load(2)
    e.camera(camera)
    e.run(3)
    was, changed, turns = dots(e), 0, e.state.turns
    for held, n in ((S.RIGHT, 60), (S.LEFT, 40)):
        for _ in range(n):
            e.run(3, held)
            now = dots(e)
            changed += int((now != was).sum())
            was = now
    return changed, e.state.turns - turns


slid, held, stepped = stroll(S.FOLLOWS), stroll(S.PAGES), stroll(S.STEPS)
check("holding still costs a fraction of the ink", held[0] < slid[0] / 4 and held[1] < 8, (slid, held, stepped))
check("steps are in between", held[0] < stepped[0] < slid[0], (slid, held, stepped))
e.camera(S.PAGES)

# A sky that goes by on its own, as in a story or a fly-past, and faster while right's held. The page holds still for you, but
# not for the game: when it's moving its own camera, the page goes with it
FLY = bytes.fromhex(
    "7818fbc210e220a2ff1f9aa98f8d00219c00429c0521a9048d07219c0b21a9018d2c219c2121a20000bfb780008d2221e8e00800d0f3a9808d1521a200008e1621"
    "bfbf80008d1821e8bfbf80008d1921e8e04000d0eba200048e1621a00004a95d8500a5000a0a18650018691b85004a4a4a4a4a4a8d18219c192188d0e564106411"
    "a90f8d0021a9818d0042cb80fdad1042ad19422901f004a9028002a9011865108510a511690029038511a5108d0d21a5118d0d214084108c31d65aff7f00000000"
    "000000000000000000000000ff00ff00ff00ff00ff00ff00ff00ff0000ff00ff00ff00ff00ff00ff00ff00ffaaaa5555aaaa5555aaaa5555aaaa5555")
fly = label(FLY, b"FLY")
fly[0x7FEA:0x7FEC] = (0x808F).to_bytes(2, "little")                 # where to go every picture
f = S.Engine.live(S.Cart(put("Fly.sfc", bytes(fly), os.path.join(HOME, "fly"))))
f.camera(S.PAGES)


def fly_by(n, held=0):
    turns = f.state.turns
    for _ in range(n):
        f.run(3, held)
    return f.state.turns - turns


went = fly_by(80)
check("the game moving its own camera, with nobody at the controls: the page goes with it, and the screen's kept in the middle",
      f.state.watching and not f.state.wide and went > 40, went)
went = fly_by(40, S.RIGHT)
check("...till you go somewhere yourself, and then it holds still for you", not f.state.watching and f.state.wide and went < 12, went)
fly_by(80)
check("...and when you let go and it's off by itself again, it's followed again", f.state.watching and not f.state.wide)
f.camera(S.STEPS)
fly_by(40, S.RIGHT)
fly_by(80)
check("...whatever the camera's set to", f.state.watching and not f.state.wide)
f.close()

# --- looking ahead --------------------------------------------------------------------------------------------------------------
def everything(e):
    return bytes(e.peek(i) for i in range(0x10, 0x64))


e.load(2)
twin = S.Engine.live(by["Wrapped Up"])                                # the same game, near enough, on another machine
twin.run(120)
twin.run(4, S.START)
twin.run(160)
twin.run(4, S.B)
twin.run(60)
twin.save(2)
twin.load(2)
e.close()
shutil.copy(ours.slot(2), OUT)
e = S.Engine.live(by["Wrapped Up"])
e.load(2)
start = everything(e)
for held in (S.RIGHT, S.RIGHT | S.B, 0, S.LEFT):
    e.play(3, held, held, 5)
    twin.run(3, held)
check("looking ahead changes nothing: the game's just where it would have been", everything(e) == everything(twin) != start)
page = dots(e)
twin.run(5, S.LEFT)
check("...and what it drew is what was about to happen", (page == dots(twin)).mean() > 0.995, (page == dots(twin)).mean())
for _ in range(8):                                                    # it guessed he'd keep going, and he didn't
    e.play(3, S.RIGHT, S.RIGHT, 5)
    e.play(3, 0, 0, 5)
    twin.load(2)
e.run(40)
right = dots(e)
e.run(1)
check("a wrong guess puts itself right", (right == dots(e)).mean() > 0.999)
twin.close()

# --- somebody blinking ------------------------------------------------------------------------------------------------------------
e.load(2)
e.run(100, S.RIGHT)
e.run(8)
e.run(110, S.B)                                                       # up on a roof, where there's a bat goes by
until(lambda: e.run(1) and e.peek(AT["ouch"]), 30)
caught = art.people()[0][4]                                           # and what he looks like when it's got him
outline = [caught == 1, caught[:, ::-1] == 1]
e.run(4)
blinks, seen = [], []
for _ in range(24):
    e.run(1)
    blinks.append(e.peek(0x0201) == 0xE0)                             # gone, as far as the machine's concerned
    x, y = two(e, "hx") // 16 - two(e, "camx"), two(e, "hy") // 16 - two(e, "camy") - 1
    seen.append(max((e.picture()[y:y + 32, x:x + 32] == 3)[o].mean() for o in outline))
check("he blinks when a bat's had him, but on paper he's just there, and in the same place", 8 <= sum(blinks) <= 16 and min(seen) > 0.85,
      (sum(blinks), [round(float(v), 2) for v in seen]))

# --- the whole game --------------------------------------------------------------------------------------------------------------
e.load(2)


def win(e):
    """Every lamp there is, in order. True if he gets there."""
    up = False
    for i, (lx, ly) in enumerate(village.lamps):
        for _ in range(900):
            if two(e, "lit") > i:
                break
            dx, dy, k = lx + 8 - two(e, "hx") / 16 - 16, ly + 8 - two(e, "hy") / 16 - 16, 0
            k |= S.RIGHT if dx > 6 else S.LEFT if dx < -6 else 0
            if dy < -12:
                up = (up or two(e, "stood")) and not (up and not two(e, "puff") and not two(e, "stood"))
                k |= S.B if up else 0
            elif dy > 12:
                k |= S.DOWN
            e.run(2, k)
        else:
            return False
    return True


turns = e.state.turns
check("a bot can light every lamp", win(e) and two(e, "lit") == 9)
check("the page didn't fidget: a street four screens long in a dozen turns or so", e.state.turns - turns <= 14, e.state.turns - turns)
e.run(140)
took = f"{two(e, 'minute')}:{two(e, 'second'):02}"
check("the score kept up", written(2, 2, "LAMPS 9/9") == 1.0 and written(14, 5, f"TIME {took} BEST {took}", boxed=True) == 1.0, took)
e.run(60)
with open(by["Wrapped Up"].sav(), "rb") as fh:
    sav = fh.read()
check("the best time's in the cartridge's own save, the size any other emulator expects", len(sav) == 2048 and sav[:2] == b"GO" and f"{sav[2]}:{sav[3]:02}" == took, sav[:8])
e.close()
e = S.Engine.live(by["Wrapped Up"])
e.run(100)
check("switched off and on, it still remembers", f"{two(e, 'bestm')}:{two(e, 'bests'):02}" == took)

# --- keeping your place ------------------------------------------------------------------------------------------------------------
e.load(2)
w = by["Wrapped Up"]
check("your place is written down", e.keep(0, 90) and w.note()["seconds"] == 90 and w.last_picture().shape == (224, 256))
was = everything(e)
e.run(200, S.RIGHT)
check("...and gone back to", everything(e) != was and e.load(0) and two(e, "hx") >> 6 == (was[0x14] | was[0x15] << 8) >> 6)
check("there's nothing in a slot you haven't used", not e.load(7))
e.run(200, S.RIGHT)
far = two(e, "hx")
check("time goes back half a second at a time", e.state.behind >= 6 and e.back(3) and two(e, "hx") < far)
with open(w.slot(0), "rb") as fh:
    kept = fh.read()
for name, data in (("cut short", kept[:len(kept) // 2]), ("a byte short", kept[:-1]), ("empty", b""), ("nonsense", bytes(range(256)) * 40),
                   ("another game's", kept[:4] + b"abcd" + kept[8:]), ("lying about its size", kept[:20] + b"\xff\xff\xff\x7f" + kept[24:])):
    with open(w.slot(4), "wb") as fh:
        fh.write(data)
    at = everything(e)
    check(f"one that's {name} is turned down, and nothing changes", not e.load(4) and everything(e) == at)
e.shades(S.COMIC)
a = dots(e)
e.shades(S.WOODCUT)
check("the shades are different pictures of the same thing", (dots(e) != a).any())
e.close()

# --- pages of other sizes, for other panels -------------------------------------------------------------------------------------------
for size, zoom in (((380, 216), (7, 8)), ((384, 300), (4, 3)), ((784, 420), (5, 3)), ((1300, 980), (4, 1))):
    shutil.rmtree(ours.folder, ignore_errors=True)
    st = G.Still(G.Order(ours), size)
    im = st.picture()
    check(f"a move at a time in {size[0]} by {size[1]}: {zoom[0]} to {zoom[1]}", (st.eng.up, st.eng.down) == zoom and im.width <= size[0] and im.height <= size[1])
    st.key(KeyEvent(28, "enter", None))
    for _ in range(3):
        st.key(KeyEvent(33, "f", "f"))
    check("...and Enter starts the game", two(st.eng, "where") == 1)
    check("...every key's a button, or one of ours", all(st.key(KeyEvent(30, n, n if len(n) == 1 else None)) for n in
                                                        ("x", "z", "s", "a", "q", "w", "enter", "tab", "left", "right", "up", "down", "r", "v")))
    st.close()
check("too small a panel: says what it needs", "192 by 168" in trouble(G.Still, G.Order(ours), (180, 90)))

# --- live, on a pretend panel ----------------------------------------------------------------------------------------------------------
for flip in (False, True):
    shutil.rmtree(ours.folder, ignore_errors=True)
    sat = Sat(G.Order(ours), flip=flip)
    name = "upside down: " if flip else ""
    check(name + "it's playing, asking nothing", sat.playing() and sat.keys.empty())
    time.sleep(1.5)
    sat.tap("enter")
    check(name + "a tap's enough to start the game", until(lambda: dots(sat.live.eng)[95:105, 80:300].mean() > 0.75, 8))
    if not flip:
        Image.fromarray(((1 - np.clip(sat.chip.ink, 0, 1)) * 255).astype(np.uint8)).save(f"{OUT}/box.png")
    time.sleep(0.4)
    sat.tap("z")
    time.sleep(1.4)
    check(name + "...and to be rid of the box", dots(sat.live.eng)[95:105, 80:300].mean() < 0.3)
    check(name + "the ink settles on exactly what it should show", sat.right())
    sat.hold("right")
    time.sleep(0.8)
    sat.hold("z")
    time.sleep(0.8)
    sat.hold("z", False)
    time.sleep(1.8)
    sat.hold("right", False)
    if not flip:
        check("...and it keeps up", sat.live.fps > 5, sat.live.fps)
        sat.tap("c")
        check("C: how the page moves", sat.says("in steps"))
        sat.tap("v")
        check("V: the shades", sat.says("comic") and ours.note()["shades"] == S.COMIC)
        sat.hold("r")
        check("R: that didn't happen", sat.says("Taking it back"))
        sat.hold("r", False)
        time.sleep(0.6)
        sat.tap("p")
        photos = os.path.join(HOME, "Pictures", "gameboo", "Lights On*.png")
        check("P: a photograph, and a copy in Pictures", until(lambda: glob.glob(photos)) and Image.open(glob.glob(photos)[0]).size == (1024, 896))
        for _ in range(60):
            time.sleep(0.25)
            sat.keys.put("space")
            if "Pictures" in sat.live.words:
                break
        check("...any key, and you're back", sat.says("Pictures"))
    check(name + "leave, and the panel's put back on its own settings", sat.leave() and not sat.chip.sins and sat.live.why == "", (sat.chip.sins[:3], sat.live.why))
    check(name + "...having been fair to the ink", sat.chip.worst < 3000, sat.chip.worst)
sat = Sat(G.Order(ours))
check("carry on: right where you left it", sat.playing() and sat.says("Right where you left it"))
sat.live.eng.p.kill()
check("the engine falling over: the panel comes back, with a reason", sat.over() and "gave up" in sat.live.why, sat.live.why)
ink = type("T", (), {"takes": {}, "frames": 0, "rate": 0, "quick": 0})()       # one that takes 50 ms to be pushed
far = []
for each in (0.001, 0.008, 0.05):
    sat.live.each, sat.live.think = each, 0.015
    far.append(sat.live._ahead(ink, 3))
check("a slow Pi looks less far ahead, and never at the game's expense", far == [4, 2, 0], far)

# --- in the shell ---------------------------------------------------------------------------------------------------------------------------
def shell(size=(400, 300)):
    return Shell(configmod.Config(panel="mock", inbox="off", timezone="off", senses="off"), size)


def key(sh, *names):
    for n in names:
        sh.handle(KeyEvent(30, n, n if len(n) == 1 else None))
        sh.render()


sh = shell((800, 480))
app = sh.open_app("gameboo")
sh.render()
names = [r[1].name for r in app.rows if r[0] == "cart"]
check("both our own are on the shelf, and so are yours, for either machine", {"Lights On", "Lights Out", "Some Game", "Fifty"} <= set(names), names)
sh.img.convert("L").save(f"{OUT}/shelf.png")
app.sel = next(i for i, r in enumerate(app.rows) if r[0] == "cart" and r[1].name == "adapter")
key(sh, "enter")
check("an adapter: says so", "Super Game Boy" in app.why and app.still is None)
built, build = S.built, S.build
ready = []
S.built = lambda: bool(ready)
S.build = lambda say, stop: (say(3, 21), sh.render(), ready.append(1), time.sleep(0.3))
app.sel = next(i for i, r in enumerate(app.rows) if r[0] == "cart" and r[1].name == "Lights On")
key(sh, "enter")
check("the first time, there's a Game Boy to finish building first", app.still is None and app.wish and app.progress[0] == "Building the machine")
until(lambda: not app.job.is_alive(), 90)
app.tick(0)
check("...then it's built while you wait", app.still is None and "Building a Super Nintendo" in (app.progress or ("",))[0])
until(lambda: getattr(app, "fetched", None))
app.tick(0)
sh.render()
check("...and then you're straight in", app.still is not None and app.still.kind is G.SUPER and not app.why, app.why)
key(sh, "enter", "f")
sh.img.convert("L").save(f"{OUT}/still.png")
check("the keys are on the bottom line", "q w: L R" in app.hint())
key(sh, "esc")
check("Esc puts it away, and there's something on the stone", app.still is None and app.rows[0][1].name == "Lights On" and app._note(app.rows[0][1]).get("when"))
S.built, S.build = built, build

# a machine that's all there and still won't go
app.sel = next(i for i, r in enumerate(app.rows) if r[0] == "cart" and r[1].name == "Fifty")
program, S.program = S.program, lambda: os.path.join(S.HOME, "ghostsuper-dud")
with open(S.program(), "w") as fh:
    fh.write("#!/bin/sh\necho 'no can do' >&2\nexit 1\n")
os.chmod(S.program(), 0o755)
S.built = lambda: os.path.exists(S.program())
key(sh, "enter")
check("if it's the machine and not the cartridge, it says so, and it's thrown out so the next go builds another",
      "broken, not your game" in app.why and not S.built() and len(gfx.wrap(app.why, 200)) <= 3, app.why)
S.built, S.program = built, program
check("...but a working one's never blamed for a cartridge", app._blame(by["Fifty"], "it's got jam in it") == "it's got jam in it" and S.built())
check("what's in there and isn't a cartridge is owned up to", any("not one.sfc" in w for w in app.strange) and not any("Fifty" in w for w in app.strange), app.strange)
app.close()
sh.apps.clear()
check("sent from a phone, or downloaded, they go in a folder of their own", inbox.place_for("Tetroid.smc") == S.MINE and web.destination("x.SFC") == S.MINE)
inbox.open_item(sh, {"kind": "file", "path": mine})
check("...and opening one opens it here", sh.apps[-1].kind == "gameboo" and sh.apps[-1].picked()[1].name == "Some Game")
sh.stop()

# the first time, live, with somebody who can't wait
sitting.S.keep(sitting.KNOWN)
chip = sitting.fake_ssd1683.Chip(dead_ms=20, black_ms=30)
cfg = configmod.Config(inbox="off", timezone="off", senses="off", poll_ms=20, settle_ms=20)
sh = Shell(cfg, (400, 300))
sh.mirror = Mirror(ShellSource(sh), sitting.make_panel(chip), 0, cfg)
stop, lent, lend, ready, builds = threading.Event(), [], sh.mirror.lend, [], []
sh.mirror.lend = lambda f: (lent.append(f), lend(f))
threading.Thread(target=sh.mirror.run, args=(stop,), daemon=True).start()
S.built = lambda: bool(ready)
S.build = lambda say, stop: (builds.append(1), say(3, 21), time.sleep(1.2), ready.append(1))
app = sh.open_app("gameboo")
until(lambda: not app.job or not app.job.is_alive(), 60)


def turn(s):
    end = time.monotonic() + s
    while time.monotonic() < end:
        app.tick(time.monotonic())
        time.sleep(0.02)


def click(name):
    app.sel = next(i for i, r in enumerate(app.rows) if r[0] == "cart" and r[1].name == name)
    app.play()


for _ in range(4):
    click("Fifty")
    turn(0.2)
turn(2.5)
check("clicking again while it's being built doesn't start two of them", len(lent) == 1 and len(builds) == 1 and app.grabs and app.live.o.cart.name == "Fifty",
      (len(lent), len(builds)))
click("Lights On")
turn(0.3)
check("...nor does anything once it's going", len(lent) == 1 and app.live.o.cart.name == "Fifty")
sh.keyboard.watch(CODE["esc"], True)
sh.keyboard.watch(CODE["esc"], False)
time.sleep(0.6)
for n in ("up", "enter"):
    sh.handle(KeyEvent(30, n, None))
check("...and Esc gets you out of it", until(lambda: not app.grabs, 15) and app.why == "", app.why)
ready.clear()
click("Fifty")
turn(0.2)
click("Lights On")
turn(2.5)
check("changing your mind while you wait gets you the one you changed it to", len(lent) == 2 and app.live.o.cart.name == "Lights On", len(lent))
S.built, S.build = built, build
app.close()
until(lambda: not app.grabs, 15)
stop.set()
sh.stop()
small = G.thumb(np.zeros((224, 256), np.uint8) + 2)
check("a picture's the right size for a headstone, whichever machine it's from", small.shape == (144, 160) and (small == 2).all())

shutil.rmtree(HOME, ignore_errors=True)
print("\nALL PASSED" if not fails else f"\n{fails} FAILED")
sys.exit(1 if fails else 0)
