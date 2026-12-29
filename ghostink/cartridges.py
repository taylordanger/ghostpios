"""What cartridges have in common, whichever machine they go in (boo_engine.py
for a Game Boy's, super_engine.py for a Super Nintendo's).

A cartridge is a file, or one in a .zip. Yours can be in a few folders at home,
or on the SD card where any computer can get at it: `roms`, next to
ghostink.txt. That part of the card only ever gets read, because it's the part
the Pi starts from. Whatever's worth keeping about a cartridge from there (its
saves, your place) is kept at home.
"""

import copy
import json
import logging
import os
import re
import shutil
import time
import zipfile
import zlib

import numpy as np

from . import config, engines
from .engines import Trouble

log = logging.getLogger("ghostink.cartridges")

CARDS = [os.path.join(os.path.dirname(p), "roms") for p in config.BOOT_PATHS]
DOWNLOADS = os.path.expanduser("~/Downloads")
DEEP = 2                                 # folders in folders
MOST_FILES = 3000


def card():
    """The folder on the card that yours can go in, or "" if this isn't that sort of card."""
    return next((p for p in CARDS if os.path.isdir(p)), "")


def places(*mine):
    """Where yours might be. The first is where they ought to be."""
    return [*mine, *CARDS, os.path.expanduser("~/roms"), DOWNLOADS]


def on_card(path):
    return any(os.path.abspath(path).startswith(p + os.sep) for p in CARDS)


def tidy(name):
    """'Some_Game (USA, Europe) (Rev 1) [!]' is called Some Game."""
    out = re.split(r"\s*[(\[]", name.replace("_", " "), maxsplit=1)[0].strip()
    if out.endswith(", The"):
        out = "The " + out[:-5]
    return out or name


def longer(cart):
    """...unless there's another Some Game, and then this one's called Some Game (USA, Europe) (Rev 1)."""
    out = copy.copy(cart)
    if not cart.free:
        out.name = re.sub(r"\s*\[!\]", "", os.path.splitext(os.path.basename(cart.inside or cart.path))[0].replace("_", " "))
    return out


class Cart:
    """A file that's a cartridge. Trouble if it isn't one."""

    ROMS = ()                            # how its files end
    SAV = ".sav"                         # and the save next to it
    HOME = ""                            # where what's kept about them is
    BIGGEST = 1 << 24
    W = H = 0                            # what the machine shows
    a_second = 60.0                      # and how many of those

    def __init__(self, path, free=None):
        self.path, self.free, self.inside, self.sum = path, free, None, None
        try:
            if path.lower().endswith(".zip"):
                with zipfile.ZipFile(path) as z:
                    # a Mac puts a shadow of everything in there as well, with a dot at the front
                    found = [i for i in z.infolist() if i.filename.lower().endswith(self.ROMS) and i.file_size <= self.BIGGEST
                             and not os.path.basename(i.filename).startswith(".")]
                    if not found:
                        raise Trouble(f"There's no cartridge in {os.path.basename(path)}.")
                    self.inside, self.size, self.sum = found[0].filename, found[0].file_size, found[0].CRC
                    with z.open(found[0]) as fh:
                        self.key = self.label(fh)
            else:
                self.size = os.path.getsize(path)
                with open(path, "rb") as fh:
                    self.key = self.label(fh)
        except (OSError, zipfile.BadZipFile, NotImplementedError, RuntimeError) as exc:
            if isinstance(exc, Trouble):
                raise
            raise Trouble(f"Couldn't read {os.path.basename(path)}.") from exc
        self.name = free[1] if free else tidy(os.path.splitext(os.path.basename(self.inside or path))[0])
        self.folder = os.path.join(self.HOME, "carts", self.key)

    def label(self, fh):
        """Read what it says about itself. Something to know this one by, or Trouble if it's not a cartridge."""
        raise NotImplementedError

    @property
    def odd(self):
        """What's in it that we can't do, if there's anything."""
        return ""

    def rom(self):
        """A plain file to play it from."""
        if not self.inside:
            return self.path
        out = os.path.join(self.folder, "cart" + self.ROMS[0])
        try:
            with open(out, "rb") as fh:
                there = zlib.crc32(fh.read()) == self.sum         # (it's got the right name, but was it ever finished?)
        except OSError:
            there = False
        if not there:
            os.makedirs(self.folder, exist_ok=True)
            try:
                with zipfile.ZipFile(self.path) as z, z.open(self.inside) as src, open(out + ".part", "wb") as dst:
                    shutil.copyfileobj(src, dst)
            except (zipfile.BadZipFile, zlib.error, EOFError) as exc:
                raise Trouble(f"{os.path.basename(self.path)} is damaged. Try copying it over again.") from exc
            os.replace(out + ".part", out)
        return out

    def sav(self):
        """Next to it, where another emulator would look, unless that's somewhere we shouldn't write. If there's one there
        all the same, that's where it starts from."""
        beside, ours = os.path.splitext(self.path)[0] + self.SAV, os.path.join(self.folder, "cart" + self.SAV)
        writable = os.access(beside, os.W_OK) if os.path.exists(beside) else os.access(os.path.dirname(self.path) or ".", os.W_OK)
        if not self.free and writable and not on_card(self.path):
            return beside
        if not self.free and os.path.exists(beside) and not os.path.exists(ours):
            try:
                os.makedirs(self.folder, exist_ok=True)
                shutil.copyfile(beside, ours + ".part")
                os.replace(ours + ".part", ours)
            except OSError as exc:
                log.warning("%s: %s", beside, exc)
        return ours

    # -- where you'd got to -----------------------------------------------------------------------------------------
    def slot(self, n):
        return os.path.join(self.folder, f"slot{n}.state")

    def note(self):
        """{"when", "seconds", ...}, how it was left, or {}."""
        try:
            with open(os.path.join(self.folder, "note.json"), encoding="utf-8") as fh:
                out = json.load(fh)
            return out if isinstance(out, dict) else {}
        except (OSError, ValueError):
            return {}

    def write_note(self, **kw):
        out = dict(self.note(), **kw)
        os.makedirs(self.folder, exist_ok=True)
        path = os.path.join(self.folder, "note.json")
        with open(path + ".part", "w", encoding="utf-8") as fh:
            json.dump(out, fh, indent=1)
        os.replace(path + ".part", path)

    def last_picture(self):
        """The shades it was showing when you left it, or None."""
        try:
            got = np.fromfile(os.path.join(self.folder, "last.shades"), np.uint8)
            return got.reshape(self.H, self.W) & 3
        except (OSError, ValueError):
            return None

    def keep_picture(self, shades):
        os.makedirs(self.folder, exist_ok=True)
        path = os.path.join(self.folder, "last.shades")
        with open(path + ".part", "wb") as fh:
            fh.write(shades.tobytes())
        os.replace(path + ".part", path)


# ============================================================================================================
def files(folders, ends):
    """What's in there that might be one, and in the folders in there. Not in anybody's Downloads, though, which is full of
    folders that are nothing of the sort, and zips."""
    out = []
    for top in folders:
        deep = 0 if top == DOWNLOADS else DEEP
        wanted = ends if top == DOWNLOADS else (*ends, ".zip")
        for here, inside, names in os.walk(top):
            level = here[len(top):].count(os.sep)
            inside[:] = sorted((d for d in inside if not d.startswith((".", "__"))), key=str.lower) if level < deep else []
            out += [os.path.join(here, n) for n in sorted(names, key=str.lower) if n.lower().endswith(wanted) and not n.startswith(".")]
            if len(out) > MOST_FILES:
                log.warning("that's a lot of files. The rest of %s can wait", top)
                return out[:MOST_FILES]
    return out


_read = {}                               # what each file turned out to be, so a shelf of hundreds is only read once
_not = {}                                # and why, for the ones that turned out not to be anything


def turned_down():
    """Why, for each file you put somewhere on purpose that no machine will have. Not in Downloads, where there could be anything."""
    out = []
    for path in sorted({what[1] for what in _not}, key=str.lower):
        try:
            s = os.stat(path)
        except OSError:
            continue
        said = [(_read[what], _not.get(what)) for what in _read if what[1:] == (path, s.st_size, s.st_mtime_ns)]
        if said and not any(c for c, _ in said) and not path.startswith(DOWNLOADS + os.sep):
            out.append(next(why for _, why in said if why))
    return out


def shelf(make, paths):
    """`paths` is [(path, free)]. A Cart (`make`) for each that's really one. If there are two the same, by the same name, that's
    one."""
    out, seen = [], set()
    for path, free in paths:
        try:
            s = os.stat(path)
            what = make, path, s.st_size, s.st_mtime_ns
            if what not in _read:
                try:
                    _read[what] = make(path, free)
                except Trouble as exc:
                    log.info("%s", exc)
                    _read[what], _not[what] = None, str(exc)
        except OSError:
            continue
        c = _read[what]
        if c is not None and (c.key, c.name.lower()) not in seen:
            seen.add((c.key, c.name.lower()))
            out.append(c)
    return out


# ============================================================================================================
class Machine(engines.Piped):
    """A cartridge in its machine, switched on. `state` is how it's getting on, and `page` what it looks like: `height` rows
    of `stride` packed bytes, 1 for black, `width` dots of them any use."""

    W = H = 0
    TWO = False                          # do the buttons need two bytes?
    REPLY = None                         # what an answer starts with: a class with a SIZE, made out of the bytes

    def __init__(self, cart, width, height, argv):
        self.cart, self.width, self.height = cart, width, height
        self.stride = (width + 7) // 8
        self.state = self.page = None
        os.makedirs(cart.folder, exist_ok=True)
        super().__init__(argv, self.REPLY.SIZE + self.stride * height, cart.folder)
        self.start()

    def take(self, data):
        self.state = self.REPLY(data)
        self.page = np.frombuffer(data[self.REPLY.SIZE:], np.uint8).reshape(self.height, self.stride)
        return self.state

    def _held(self, keys):
        return (keys & 255, keys >> 8) if self.TWO else (keys,)

    def run(self, pictures, keys=0):
        return self.send(ord("T"), min(255, pictures), *self._held(keys))

    def play(self, pictures, keys, after, ahead):
        """`run`, but the page is of `ahead` pictures from now, supposing `after` are the keys that stay held."""
        return self.send(ord("G"), min(255, pictures), *self._held(keys), *self._held(after), ahead)

    def move(self, keys, hold=6, most=9):
        """Press these, let go, and carry on until the page settles: `most` tens of pictures at the outside."""
        return self.send(ord("U"), hold, *self._held(keys), most)

    def camera(self, how):
        return self.send(ord("O"), 0, how)

    def shades(self, how):
        return self.send(ord("O"), 1, how)

    def save(self, slot):
        return bool(self.send(ord("S"), slot).ok)

    def load(self, slot):
        return bool(self.send(ord("L"), slot).ok)

    def back(self, halves):
        """Go back this many half seconds. False if that's as far as it remembers."""
        return bool(self.send(ord("R"), halves).ok)

    def restart(self):
        return self.send(ord("X"))

    def flush(self):
        return self.send(ord("B"))

    def peek(self, at):
        """A byte of its memory. For the tests."""
        return self.send(ord("M"), *((at >> 8 * i) & 255 for i in range(3 if self.TWO else 2))).byte

    def picture(self):
        """The game's own picture: H rows of W shades, 0 for white to 3 for black."""
        self.say(ord("P"))
        data = self.answer(self.REPLY.SIZE + self.W * self.H)
        self.state = self.REPLY(data)
        return np.frombuffer(data[self.REPLY.SIZE:], np.uint8).reshape(self.H, self.W)

    def keep(self, slot=0, seconds=0.0):
        """Your place: the machine, its picture, and when."""
        if not self.save(slot):
            return False
        if slot == 0:
            self.cart.keep_picture(self.picture())
            self.cart.write_note(when=time.strftime("%Y-%m-%d %H:%M:%S"), seconds=round(self.cart.note().get("seconds", 0) + seconds))
        return True
