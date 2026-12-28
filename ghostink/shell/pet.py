"""Ghostie, the pet who lives in the shell.

Two needs, kept in ~/.local/share/ghostink/ghostie.json so they carry on across
reboots and over time the Pi spends switched off:
  hunger  0 full .. 100 starving; climbs about 4 an hour (feed twice a day)
  joy     0 gloomy .. 100 delighted; fades when you're away, grows while you
          use the Pi, and with petting, play and snacks

Moods, most pressing first: glitched then spooked (just exorcised), mischievous
(won at hide and seek), hungry, sleepy (late at night), sad (joy low), happy
(joy high), content. The shell adds worried (battery low) and hiding (mid-game).

Art: the Ghostie OS frames ship in sprites/ghostie. Your own go in
~/.local/share/ghostink/sprites/ghostie (or point pet_sprites at a folder):
PNGs named <mood>_<n>.png, all the same size, Ghostie standing at the bottom
middle with about a fifth of the height free above its head. Any colours; dark
lines turn black, mid tones a checker, light fill white, with an outline round
the shape. Missing moods borrow the nearest one; pet_sprites = builtin brings
back the 16x20 pixel ghost.
"""

import glob
import json
import logging
import math
import os
import random
import re
import time
from dataclasses import asdict, dataclass, field

from PIL import Image, ImageChops, ImageFilter

from ..textfile import read_json
from . import gfx

log = logging.getLogger("ghostink.pet")

STATE_PATH = os.path.expanduser("~/.local/share/ghostink/ghostie.json")
SPRITE_DIRS = [os.path.expanduser("~/.local/share/ghostink/sprites/ghostie"),
               os.path.join(os.path.dirname(os.path.abspath(__file__)), "sprites", "ghostie")]

HUNGER_PER_H = 4.0
JOY_FADE_PER_H = 2.0
JOY_USE_PER_MIN = 0.3
ABSENT_AFTER_H = 12
MOODS = ("glitched", "spooked", "mischievous", "worried", "hungry", "sleepy", "sad", "happy", "content",
         "eating", "hiding")
ALIASES = {"idle": "happy", "blink": "content", "surprised": "spooked", "back": "hiding", "turn": "hiding",
           "sweat": "worried"}
FALLBACK = {"content": "happy", "eating": "hungry", "sad": "sleepy", "spooked": "happy", "hungry": "sad",
            "glitched": "spooked", "mischievous": "happy", "worried": "sad", "hiding": "content"}
BUILTIN = {"glitched": "spooked", "worried": "sad", "mischievous": "happy", "hiding": "sleepy", "content": "happy"}
FRAME_TO_BODY = 1.2           # a frame is Ghostie plus a fifth of headroom

SNACKS = [
    # name, hunger, joy, what Ghostie says, its icon (gfx.OS_ICONS)
    ("Ghost cookie", -35, 10, ["*crumbs everywhere*", "Ghost cookies are", "the best cookies."], "cookie"),
    ("Ectoplasm", -45, 4, ["Mm. Gloopy.", "Tastes like", "a cold spot."], "ghost"),
    ("Candle wax", -30, 8, ["Vanilla! The", "good candles!", "*crunch*"], "candle"),
    ("Battery can", -15, 18, ["*ZAP*", "Ooh, tingly. Tastes", "like a 9-volt."], "bolt"),
    ("Moonbeam", -10, 22, ["A moonbeam!", "I feel so", "translucent."], "moon"),
]
HIDING_SPOTS = ["curtain", "wardrobe", "mirror"]


@dataclass
class PetState:
    name: str = "Ghostie"
    hunger: float = 30.0
    joy: float = 60.0
    born: float = 0.0
    updated: float = 0.0
    last_fed: float = 0.0
    last_pet: float = 0.0
    last_exorcised: float = 0.0
    feeds: int = 0
    pets: int = 0
    exorcisms: int = 0
    games: int = 0
    wins: int = 0
    extra: dict = field(default_factory=dict)


class Pet:
    def __init__(self, path=None, clock=time.time, hour=None):
        self.path = path or STATE_PATH
        self.clock = clock
        self.hour = hour or (lambda: time.localtime(self.clock()).tm_hour)
        self.state = self._load()
        self.saved = 0.0
        self.hidden = None              # where Ghostie hid, during hide and seek
        self.mischief_until = 0.0       # after a BOO

    # -- keeping ---------------------------------------------------------------------
    def _load(self):
        now = self.clock()
        data = read_json(self.path, {})
        self.known = bool(data)         # we've met
        st = PetState()
        for k, f in PetState.__dataclass_fields__.items():     # whatever's still the right sort of thing
            v, usual = data.get(k), getattr(st, k)
            if isinstance(usual, (int, float)) and isinstance(v, (int, float)) and math.isfinite(v):
                setattr(st, k, type(usual)(v))
            elif not isinstance(usual, (int, float)) and isinstance(v, type(usual)):
                setattr(st, k, v)
        if not isinstance(st.extra.get("fed", {}), dict):
            st.extra.pop("fed")
        st.name = st.name.strip()[:24] or "Ghostie"
        st.hunger, st.joy = min(100.0, max(0.0, st.hunger)), min(100.0, max(0.0, st.joy))
        if not 0 < st.born <= now:
            st.born = now
        if not 0 < st.updated:
            st.updated = now
        return st

    def save(self, force=False):
        now = self.clock()
        if not force and now - self.saved < 600:
            return
        self.saved = now
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(asdict(self.state), fh)
            os.replace(tmp, self.path)
        except OSError as exc:
            log.warning("couldn't save Ghostie: %s", exc)

    # -- time --------------------------------------------------------------------------
    def wake(self):
        """At start-up: catch up on the time the Pi was off. Returns what Ghostie
        has to say about it, or None."""
        st = self.state
        gap_h = max(0.0, (self.clock() - st.updated) / 3600)
        self.advance(active_minutes=0)
        if gap_h < ABSENT_AFTER_H:
            return None
        st.joy = max(0.0, st.joy - min(30.0, gap_h))
        self.save(force=True)
        if gap_h >= 48:
            days = int(gap_h // 24)
            return ["You were gone", f"{days} days.", "I counted the dust."]
        return ["You were gone", f"{int(gap_h)} hours.", "It got so quiet."]

    def advance(self, active_minutes=0.0):
        """Let time pass since the last update; active_minutes of it you were here."""
        st = self.state
        now = self.clock()
        dt_h = max(0.0, (now - st.updated) / 3600)
        st.updated = now
        st.hunger = min(100.0, st.hunger + HUNGER_PER_H * dt_h)
        st.joy = max(0.0, min(100.0, st.joy - JOY_FADE_PER_H * dt_h + JOY_USE_PER_MIN * active_minutes))
        self.save()

    # -- how Ghostie feels ----------------------------------------------------------------
    def mood(self):
        st = self.state
        now = self.clock()
        if now - st.last_exorcised < 15:
            return "glitched"
        if now - st.last_exorcised < 120:
            return "spooked"
        if now < self.mischief_until:
            return "mischievous"
        if now - st.last_fed < 8:
            return "eating"
        if st.hunger >= 70:
            return "hungry"
        h = self.hour()
        if h >= 23 or h < 6:
            return "sleepy"
        if st.joy < 25:
            return "sad"
        if st.joy >= 60:
            return "happy"
        return "content"

    def fed_count(self, name):
        return self.state.extra.get("fed", {}).get(name, 0)

    def age_days(self):
        return int((self.clock() - self.state.born) // 86400)

    def lines(self):
        """What Ghostie says on the home screen when it has something on its mind."""
        st = self.state
        m = self.mood()
        pick = int(self.clock() // 3600)          # same words all hour: no flicker
        if m == "hungry":
            return _pick(pick, [["I'm starving.", "Feed me in the", "Ghostie app?"],
                                  ["*stomach growls*", "...ectoplasm?", "Please?"]])
        if m == "sad":
            return ["It's been so", "lonely in here.", "Pet me sometime?"]
        if m in ("spooked", "glitched"):
            return ["HEY. I live here.", "You can't just", "exorcise me."]
        if m == "eating":
            return ["*nom nom nom*", "", "(don't watch)"]
        if st.hunger >= 50:
            return ["Getting peckish.", "Candle wax would", "hit the spot."]
        return None

    # -- things you do ----------------------------------------------------------------------
    def feed(self, i):
        name, dh, dj, says, _ = SNACKS[i]
        st = self.state
        self.advance()
        if st.hunger < 8:
            st.joy = max(0.0, st.joy - 3)
            self.save(force=True)
            return ["I couldn't.", "Not one more", "bite. Ugh."]
        st.hunger = max(0.0, st.hunger + dh)
        st.joy = min(100.0, st.joy + dj)
        st.last_fed = self.clock()
        st.feeds += 1
        fed = st.extra.setdefault("fed", {})
        fed[name] = fed.get(name, 0) + 1
        self.save(force=True)
        from ..club import earn
        earn.event("ghostie")                        # Dead Air: Signal for looking after Ghostie
        return says

    def pet(self):
        st = self.state
        self.advance()
        now = self.clock()
        if now - st.last_pet < 20:
            return ["Okay, okay.", "I'm petted.", "Very petted."]
        st.last_pet = now
        st.pets += 1
        st.joy = min(100.0, st.joy + 12)
        self.save(force=True)
        from ..club import earn
        earn.event("ghostie")
        return random.choice([["*purrs*", "Ghosts don't", "purr. And yet."], ["Ooh, chilly hands.", "Again!", ""],
                              ["You're my favourite", "mortal.", ""]])

    def exorcised(self):
        st = self.state
        self.advance()
        st.last_exorcised = self.clock()
        st.exorcisms += 1
        st.joy = max(0.0, st.joy - 8)
        self.save(force=True)
        return random.choice([["HEY. I live here.", "", "Rude."], ["The light! THE", "LIGHT! ...oh, it's", "just a refresh."],
                              [f"Exorcism #{st.exorcisms}.", "Still here.", "Still haunting."]])

    def hide(self):
        self.hidden = random.randrange(len(HIDING_SPOTS))
        return ["Close your eyes!", "Count to ten...", "Now find me!"]

    def seek(self, i):
        st = self.state
        self.advance()
        st.games += 1
        found = i == self.hidden
        self.hidden = None
        if found:
            st.wins += 1
            st.joy = min(100.0, st.joy + 15)
            self.save(force=True)
            return True, ["You found me!", "Again? Again!", ""]
        st.joy = min(100.0, st.joy + 6)
        self.mischief_until = self.clock() + 30
        self.save(force=True)
        return False, ["BOO!", "Got you. I was", "behind you."]


def _pick(n, options):
    return options[n % len(options)]


# --- art ---------------------------------------------------------------------------------
_checkers = {}


def _checker(size):
    """Black on every other pixel: how mid tones come out."""
    if size not in _checkers:
        w, h = size
        _checkers[size] = Image.frombytes("L", size, bytes(0 if (x + y) % 2 == 0 else 255
                                                            for y in range(h) for x in range(w)))
    return _checkers[size]


def to_mono(src, w, h):
    """A colour frame as 1-bit art: (picture, mask). Dark lines black, mid tones a
    checker, light fill white, and a black outline round the shape so it reads on
    any background."""
    bg = Image.new("RGBA", src.size, (255, 255, 255, 255))
    bg.alpha_composite(src)
    gray = bg.convert("L").filter(ImageFilter.MinFilter(3)).resize((w, h), Image.LANCZOS)
    dark = gray.point(lambda v: 0 if v < 115 else 255)
    mid = ImageChops.lighter(gray.point(lambda v: 0 if 115 <= v < 175 else 255), _checker((w, h)))
    mask = src.getchannel("A").resize((w, h), Image.BOX).point(lambda a: 255 if a > 110 else 0)
    edge = ImageChops.invert(ImageChops.subtract(mask, mask.filter(ImageFilter.MinFilter(3))))
    mono = ImageChops.darker(ImageChops.darker(dark, mid), edge)
    return mono.point(lambda v: 255 if v > 127 else 0).convert("1"), mask.convert("1")


class Sprites:
    """Frames per mood from a folder of PNGs, made 1-bit at the size asked for."""

    def __init__(self, folder=None):
        self.frames = {}
        self.cache = {}
        self.folder = None
        if str(folder or "").lower() in ("builtin", "none", "off", "no"):
            return
        dirs = [folder] if folder else SPRITE_DIRS
        for d in dirs:
            if d and os.path.isdir(d):
                self._load(d)
                if self.frames:
                    self.folder = d
                    break

    def _load(self, d):
        for path in sorted(glob.glob(os.path.join(d, "*.png")), key=_natural):
            m = re.fullmatch(r"([a-z]+)[_-]?(\d*)\.png", os.path.basename(path).lower())
            if not m:
                continue
            mood = ALIASES.get(m.group(1), m.group(1))
            if mood in MOODS:
                try:
                    self.frames.setdefault(mood, []).append(Image.open(path).convert("RGBA"))
                except OSError:
                    continue

    def __bool__(self):
        return bool(self.frames)

    def frame(self, mood, n=0):
        seen = set()
        while mood not in self.frames and mood in FALLBACK and mood not in seen:
            seen.add(mood)
            mood = FALLBACK[mood]
        frames = self.frames.get(mood) or self.frames.get("happy") or next(iter(self.frames.values()))
        return frames[n % len(frames)]

    def draw(self, img, mood, cx, bottom, h, n=0, invert=False):
        """Ghostie `h` pixels tall, standing on `bottom`, centred on `cx`. Returns the
        frame's width."""
        src = self.frame(mood, n)
        key = (id(src), h)
        if key not in self.cache:
            fh = round(h * FRAME_TO_BODY)
            fw = max(1, round(src.width * fh / src.height))
            self.cache[key] = to_mono(src, fw, fh)
        mono, mask = self.cache[key]
        if invert:
            mono = ImageChops.invert(mono.convert("L")).convert("1")
        img.paste(mono, (round(cx - mono.width / 2), bottom - mono.height), mask)
        return mono.width


def _natural(path):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", os.path.basename(path).lower())]


def draw_ghost(img, sprites, mood, x, y, scale=2, n=0, invert=False):
    """Ghostie in the 16x20-pixel box at (x, y), times scale: your sprite pack if
    there is one, else the built-in ghost."""
    if sprites:
        return sprites.draw(img, mood, x + 8 * scale, y + 20 * scale, 20 * scale, n, invert)
    gfx.sprite(img, gfx.ghost_pose(BUILTIN.get(mood, mood)), x, y, scale=scale, invert=invert)
    return 16 * scale
