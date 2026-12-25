"""Doom's engine, kept at arm's length.

The engine is C, in vendor/doom, and under the GPL (see the README there). The
Pi builds it the first time it's wanted, and it runs as a program of its own:
keys and time go in one end, a page of ink and the state of the game come out
of the other. Time only passes in there when it's told to.

No levels come with GhostPiOS. `fetch` gets Freedoom, which is free in every
sense, and any .wad of your own in ~/doom is found too.
"""

import glob
import logging
import os
import re
import shutil
import struct
import tempfile
import zipfile

import numpy as np

from . import engines
from .engines import Trouble, compiler, download

log = logging.getLogger("ghostink.doom")

SOURCE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "vendor", "doom")
HOME = os.path.expanduser("~/.local/share/ghostink/doom")
FLAGS = ["-std=gnu17", "-O2", "-w", "-fsigned-char", "-DNORMALUNIX", "-DLINUX", "-DSNDSERV", "-D_DEFAULT_SOURCE"]

FREEDOOM = "freedoom-0.13.0"
URL = f"https://github.com/freedoom/freedoom/releases/download/v0.13.0/{FREEDOOM}.zip"
SHA256 = "3f9b264f3e3ce503b4fb7f6bdcb1f419d93c7b546f4df3e874dd878db9688f59"
SIZE = 24_143_781
WANTED = ("freedoom1.wad", "freedoom2.wad", "COPYING.txt", "CREDITS.txt")

W, H = 320, 200                          # a page


# ============================================================================================================
# Building it
def stamp():
    return engines.stamp(SOURCE, FLAGS)


_stamp = None


def program():
    global _stamp
    _stamp = _stamp or stamp()
    return os.path.join(HOME, f"ghostdoom-{_stamp}")


def built():
    return os.access(program(), os.X_OK)


def build(say=lambda done, total: None, stop=lambda: False):
    """Compile it, with whatever this Pi has. `say(done, total)` as it goes; Trouble if it can't be done."""
    engines.build(SOURCE, FLAGS, program(), say, stop, compiler())


# ============================================================================================================
# Levels
def fetch(say=lambda done, total: None, stop=lambda: False, url=URL, sha=SHA256):
    """Freedoom, checked against the sum we know, into HOME."""
    os.makedirs(HOME, exist_ok=True)
    path = os.path.join(HOME, "freedoom.zip")
    if shutil.disk_usage(HOME).free < 120_000_000:
        raise Trouble("The card's nearly full. The levels need 85 MB while they unpack.")
    try:
        download(url, sha, path, say, stop, SIZE)
        folder = os.path.join(HOME, FREEDOOM)
        with zipfile.ZipFile(path) as z, tempfile.TemporaryDirectory(prefix="levels-", dir=HOME) as tmp:
            for name in WANTED:
                with z.open(f"{FREEDOOM}/{name}") as src, open(os.path.join(tmp, name), "wb") as dst:
                    shutil.copyfileobj(src, dst)
            os.chmod(tmp, 0o755)
            shutil.rmtree(folder, ignore_errors=True)
            shutil.copytree(tmp, folder)
    except (OSError, zipfile.BadZipFile, KeyError) as exc:
        log.warning("levels: %s", exc)
        raise Trouble(f"Couldn't fetch the levels: {getattr(exc, 'reason', exc)}"[:90]) from exc
    finally:
        if os.path.exists(path):
            os.unlink(path)


class Wad:
    """A game's data: which levels it has, and what they're called if it says."""

    def __init__(self, path):
        self.path, self.file = path, os.path.basename(path)
        self.levels, self.titles = [], {}
        with open(path, "rb") as fh:
            magic, n, at = struct.unpack("<4sii", fh.read(12))
            if magic != b"IWAD" or not 0 < n < 100_000:
                raise ValueError("not a game's own WAD")
            fh.seek(at)
            table = fh.read(16 * n)
            patch = None
            for i in range(len(table) // 16):
                pos, size, name = struct.unpack_from("<ii8s", table, i * 16)
                name = name.split(b"\0")[0].decode("latin1").upper()
                if re.fullmatch(r"E[1-9]M[1-9]|MAP\d\d", name):
                    self.levels.append(name)
                elif name == "DEHACKED":
                    patch = pos, size
            if patch and patch[1] < 1_000_000:                  # Freedoom names its levels in here
                fh.seek(patch[0])
                text = fh.read(patch[1]).decode("latin1")
                for key, title in re.findall(r"^HUSTR_(\w+)\s*=\s*(.+?)\s*$", text, re.M):
                    key = f"MAP{int(key):02d}" if key.isdigit() else key
                    self.titles[key] = title.split(":", 1)[-1].strip()
        if not self.levels:
            raise ValueError("no levels in it")
        self.levels = sorted(set(self.levels))
        self.episodes = sorted({int(m[1]) for m in self.levels if m[0] == "E"})        # none in the Doom II kind

    @property
    def name(self):
        known = {"freedoom1.wad": "Freedoom, phase 1", "freedoom2.wad": "Freedoom, phase 2", "freedm.wad": "FreeDM",
                 "doom.wad": "Doom", "doom1.wad": "Doom shareware", "doom2.wad": "Doom II",
                 "tnt.wad": "TNT: Evilution", "plutonia.wad": "Plutonia"}
        return known.get(self.file.lower(), self.file)

    @property
    def folder(self):
        """Where its saves live."""
        return os.path.join(HOME, "games", re.sub(r"[^\w.-]", "_", os.path.splitext(self.file)[0].lower()))

    def saved(self, slot):
        return os.path.join(self.folder, "saves", f"doomsav{slot}.dsg")

    def label(self, episode, number):
        return f"E{episode}M{number}" if self.episodes else f"MAP{number:02d}"

    def title(self, episode, number):
        return self.titles.get(self.label(episode, number), "")


def places():
    return [os.path.join(HOME, FREEDOOM), HOME, os.path.expanduser("~/doom"), "/usr/share/games/doom", "/usr/local/share/games/doom"]


def wads():
    """Every game on this Pi, Freedoom first."""
    found, seen = [], set()
    for place in places():
        for path in sorted(glob.glob(os.path.join(place, "*"))):
            if not path.lower().endswith(".wad") or os.path.basename(path).lower() in seen:
                continue
            try:
                found.append(Wad(path))
                seen.add(os.path.basename(path).lower())
            except (OSError, ValueError, struct.error) as exc:
                log.info("%s: %s", path, exc)
    return found


# ============================================================================================================
# Running it
KEYS = {"right": 0xAE, "left": 0xAC, "up": 0xAD, "down": 0xAF, "sleft": 0xA0, "sright": 0xA1, "use": 0xA2, "fire": 0xA3,
        "run": 0xB6, "map": 9}
PLAYING, TALLY, ENDING, NOWHERE = range(4)
QUIET, ITEM, SWITCH, DEATH, GROWL, LIFT, DOOR, TELEPORT, SHOT, BANG, WOKE = range(11)            # ghost.c's noises
AHEAD, RIGHT, BEHIND, LEFT = range(4)
WEAPONS = ("fists", "pistol", "shotgun", "chaingun", "rockets", "plasma", "BFG", "chainsaw", "super shotgun")

_HEAD = struct.Struct("<4s8B2hB2h4hBh5BH6hhB")
_FIELDS = ("magic state mode skill episode map dead automap weapon health armor armor_type ammo max_ammo bullets shells rockets "
           "cells keys weapons powers damage hit_from noise noise_from heard kills all_kills items all_items secrets all_secrets "
           "seconds locked").split()


class State:
    """Everything the engine says about the game after each step."""
    __slots__ = (*_FIELDS, "message")

    def __init__(self, data):
        for name, value in zip(_FIELDS, _HEAD.unpack_from(data)):
            setattr(self, name, value)
        if self.magic != b"INK1":
            raise Trouble("the engine said something odd")
        self.message = data[96:160].split(b"\0")[0].decode("latin1")


class Engine(engines.Piped):
    """A game in progress, or about to be. `state` and `page` are how things stand.

    The page is 200 rows of 40 bytes, a bit a dot, and 1 is black."""

    def __init__(self, wad, aim=3, exe=None):
        self.wad = wad
        self.state = self.page = None
        os.makedirs(os.path.join(wad.folder, "saves"), exist_ok=True)
        super().__init__([exe or program(), "-iwad", wad.path, "-nogui", "-mb", "32"], _ANSWER, wad.folder)
        self.start()
        try:
            self.aim(aim)
        except Trouble:
            self.close()
            raise

    def take(self, data):
        self.state = State(data)
        self.page = ~np.frombuffer(data[160:], np.uint8).reshape(H, W // 8)
        return self.state

    def step(self, tics, events=()):
        """Let `tics` 35ths of a second pass. `events`: (key, down), a key being a name in KEYS or a character."""
        pairs = [(1 if down else 0, KEYS[k] if k in KEYS else ord(k)) for k, down in events][-60:]
        return self.send(ord("T"), max(1, min(35, tics)), len(pairs), *[b for p in pairs for b in p])

    def new(self, skill, episode, number):
        return self.send(ord("N"), skill, episode, number)

    def save(self, slot):
        self.send(ord("S"), slot)
        return os.path.exists(self.saved(slot))

    def load(self, slot):
        if not os.path.exists(self.saved(slot)):
            raise Trouble("there's nothing saved there")
        return self.send(ord("L"), slot)

    def aim(self, steps):
        return self.send(ord("A"), steps)

    def lines(self, how):
        """The seams and cracks on walls and floors: 2 draws them all, 3 leaves them out while the picture's turning."""
        return self.send(ord("D"), how)

    def view(self, blocks):
        """How much of the page to draw on: 11 is all of it, 10 down to 3 smaller and smaller (see `window`)."""
        return self.send(ord("V"), blocks)

    def saved(self, slot):
        return self.wad.saved(slot)


_ANSWER = 160 + W * H // 8


def window(blocks):
    """(x, y, width, height) of the picture on the page at that size."""
    if blocks >= 11:
        return 0, 0, W, H
    w, h = blocks * 32, blocks * 168 // 10 & ~7
    return (W - w) // 2, (H - 32 - h) // 2, w, h
