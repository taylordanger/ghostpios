"""Ghostie the pet: needs over time (fake clock), moods, feeding, petting, hide
and seek, exorcisms, long absences, saving, sprite packs, and the shell."""

import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
home = tempfile.mkdtemp(prefix="ghosthome-")
os.environ["HOME"] = home

from PIL import Image, ImageDraw  # noqa: E402

from ghostink import config as configmod  # noqa: E402
from ghostink.shell import pet as petmod  # noqa: E402

ok = True


def check(label, cond):
    global ok
    print(("ok  " if cond else "FAIL"), label)
    ok = ok and cond


class Clock:
    def __init__(self):
        self.t = 1_800_000_000.0

    def __call__(self):
        return self.t

    def hours(self, h):
        self.t += h * 3600


clock = Clock()
hour = [14]
path = os.path.join(home, "ghostie.json")
p = petmod.Pet(path, clock=clock, hour=lambda: hour[0])
p.state.hunger, p.state.joy = 10, 70
check("a fed, cheerful ghost is happy", p.mood() == "happy")
clock.hours(10)
p.advance()
check("hunger climbs about 4 an hour", abs(p.state.hunger - 50) < 0.01)
check("joy fades while you're away", abs(p.state.joy - 50) < 0.01)
check("peckish: Ghostie mentions it", p.lines() and "peckish" in p.lines()[0].lower())
clock.hours(5)
p.advance()
said = " ".join(p.lines())
check("70+ hunger: hungry, and says so", p.mood() == "hungry" and ("starving" in said or "growls" in said))
p.advance(active_minutes=60)
check("using the Pi cheers Ghostie up", p.state.joy > 40)
said = p.feed(0)
check("feeding: less hungry, and eating for a moment", p.state.hunger < 40 and p.mood() == "eating" and said)
clock.t += 10
check("...then back to normal", p.mood() in ("happy", "content", "sad"))
p.state.hunger = 3
check("too full to eat more", "bite" in " ".join(p.feed(1)))
joy = p.state.joy
p.pet()
check("petting brings joy", abs(p.state.joy - min(100, joy + 12)) < 0.01)
again = p.pet()
check("...but not every second", "petted" in " ".join(again).lower())
said = p.exorcised()
check("an exorcism glitches Ghostie", p.mood() == "glitched" and p.state.exorcisms == 1 and said)
clock.t += 20
check("...then it's just spooked", p.mood() == "spooked")
clock.t += 110
hour[0] = 2
check("late at night: sleepy", p.mood() == "sleepy")
hour[0] = 14
p.state.joy = 10
check("low joy: sad", p.mood() == "sad" and "lonely" in " ".join(p.lines()))
p.state.joy = 45
check("in between: content", p.mood() == "content")

p.hide()
spot = p.hidden
found, _ = p.seek(spot)
p.hide()
miss, said = p.seek((p.hidden + 1) % 3)
check("hide and seek: find Ghostie, or get BOO'd", found and not miss and "BOO" in said[0] and p.state.wins == 1)
check("...and it's smug about it", p.mood() == "mischievous")
clock.t += 31
check("...for half a minute", p.mood() != "mischievous")

p.save(force=True)
clock.hours(72)
p2 = petmod.Pet(path, clock=clock, hour=lambda: 14)
missed = p2.wake()
check("three days off: Ghostie noticed", missed and "3 days" in " ".join(missed))
check("...and got hungry meanwhile", p2.state.hunger >= 99)
check("the pet is kept on disk", p2.state.exorcisms == 1 and p2.state.wins == 1)
clock.hours(2)
check("a short break says nothing", petmod.Pet(path, clock=clock).wake() is None)

# Sprite packs: any PNGs named <mood>_<n>.png.
pack = os.path.join(home, "pack")
os.makedirs(pack)
for mood, shade in (("happy", (250, 200, 210, 255)), ("hungry", (40, 40, 40, 255))):
    im = Image.new("RGBA", (120, 150), (0, 0, 0, 0))
    ImageDraw.Draw(im).ellipse((10, 10, 110, 140), fill=shade, outline=(0, 0, 0, 255), width=6)
    im.save(os.path.join(pack, f"{mood}_1.png"))
sp = petmod.Sprites(pack)
check("a sprite pack loads", bool(sp) and set(sp.frames) == {"happy", "hungry"})
check("missing moods fall back", sp.frame("content") is sp.frames["happy"][0])
img = Image.new("1", (100, 100), 1)
w = sp.draw(img, "hungry", 50, 95, 60)
dark = sum(1 for x in range(100) for y in range(100) if img.getpixel((x, y)) == 0)
check("frames are scaled to 1-bit, standing on the line", w == 58 and dark > 1500 and img.getpixel((2, 2))
      and img.getpixel((50, 88)) == 0 and img.getpixel((50, 92)) and img.getpixel((50, 97)))
img = Image.new("1", (100, 100), 1)
sp.draw(img, "happy", 50, 95, 60)
column = [img.getpixel((50, y)) != 0 for y in range(20, 100)]
check("light fill stays white inside a black outline",
      column[:8] == [True] * 8 and not any(column[8:11]) and all(column[12:65]) and not column[68])
check("no pack: the built-in ghost", not petmod.Sprites(os.path.join(home, "none")))
alias = os.path.join(home, "alias")
os.makedirs(alias)
Image.open(os.path.join(pack, "happy_1.png")).save(os.path.join(alias, "blink_1.png"))
Image.open(os.path.join(pack, "happy_1.png")).save(os.path.join(alias, "surprised-2.png"))
check("sheet names work too (blink, surprised)", set(petmod.Sprites(alias).frames) == {"content", "spooked"})
check("pet_sprites = builtin: the pixel ghost", not petmod.Sprites("builtin"))

shipped = petmod.Sprites()
check("Ghostie OS frames ship with ghostink", shipped and set(shipped.frames) == set(petmod.MOODS)
      and len(shipped.frames["happy"]) == 5 and shipped.folder.endswith(os.path.join("sprites", "ghostie")))
sizes = {f.size for fr in shipped.frames.values() for f in fr}
check("...all one size, so frames don't jump", len(sizes) == 1)
img = Image.new("1", (400, 120), 1)
for i, m in enumerate(petmod.MOODS):
    petmod.draw_ghost(img, shipped, m, 4 + i * 36, 40, scale=2)
img.convert("L").save("/tmp/pet-moods.png")

# In the shell.
petmod.STATE_PATH = os.path.join(home, "shell-ghostie.json")
from ghostink.shell import keys as K  # noqa: E402
from ghostink.shell.keys import KeyEvent  # noqa: E402
from ghostink.shell.ui import Shell  # noqa: E402

s = Shell(configmod.Config(panel="mock", pet_sprites=pack), (400, 300))
check("the shell uses pet_sprites", bool(s.sprites))
s.pet.state.hunger = 90
s.render()
check("home: a hungry Ghostie says so", "starving" in " ".join(s._home_lines()) or "growls" in " ".join(s._home_lines()))
check("home: and looks it", s._ghost_mood() == "hungry")
s.img.convert("L").save("/tmp/pet-home.png")
s.open_app("ghostie")
g = s.apps[s.active]


def press(name):
    g_ = s.apps[s.active] if s.apps else None
    s.handle(KeyEvent({"enter": K.ENTER, "down": K.DOWN, "esc": K.ESC}[name], name, None))
    return g_


press("enter")                                   # Feed
check("Ghostie app: Feed opens the snacks", g.menu == "feed")
press("enter")                                   # Ectoplasm
check("...and a snack feeds", s.pet.state.hunger < 60 and g.menu == "main" and g.said)
s.render()
s.img.convert("L").save("/tmp/pet-app.png")
press("down")                                    # Play: under Feed, two by two
press("enter")
check("Play starts hide and seek", g.menu == "seek")
press("esc")
check("Esc backs out of the game first", g.menu == "main" and g in s.apps)
press("esc")
check("...then closes the app", g not in s.apps)
s.exorcise()
s.exorcise_until = time.monotonic() - 1
s._tick()
check("after an exorcism Ghostie complains", s.toast and s.pet.mood() == "glitched")
s.pet.state.last_exorcised = s.pet.state.last_fed = 0
s.pet.state.hunger = 10
s.battery.warned.add(20)
check("low battery: Ghostie sweats", s._ghost_mood() == "worried")
s.battery.warned.clear()
s.open_app("ghostie")
g = s.apps[s.active]
g.sel = 2
press("enter")
check("while it hides, you see its back", g._face() == "hiding")
frame = s.ghost_frame
press("enter")
check("playing moves the animation on", s.ghost_frame > frame)

# The Ghostie OS look: alerts, the top bar's buttons, a window's [_].
s.run_action("about")
s.render()
check("About comes up as an info alert", s.notice and s.notice[0] == "info" and "notice" in s.hits)
press("down")
check("...and any key puts it away", s.notice is None)
s.go_home()
s.render()
mb = s.hits["menu_btn"]
s._click(mb[0] + 4, 5, "left")
check("the top bar's menu button opens the ghost menu", s.menu)
s.menu = False
s.render()
hx = s.hits["hearts"]
s._click(hx[0] + 4, 5, "left")
check("clicking Ghostie's hearts opens the Ghostie app", s.apps and s.apps[s.active].kind == "ghostie")
s.render()
mini = s.hits["panes"][0]["min"]
s._click(mini[0] + 3, mini[1] + 3, "left")
check("[_] tucks the window away and goes home", s.view == "home" and s.apps)
s._power = lambda what: None
s.run_action("poweroff")
s.render()
yes = s.hits["confirm"]
check("Shut down asks in a warning alert with a YES button", s.confirm and yes[2] - yes[0] < 60)
s._click(5, 150, "left")
check("...a click elsewhere says no", s.confirm is None)

print("\nALL PASSED" if ok else "\nFAILURES")
sys.exit(0 if ok else 1)
