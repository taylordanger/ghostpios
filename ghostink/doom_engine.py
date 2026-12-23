"""Doom's engine, kept at arm's length.

The engine is C, in vendor/doom, and under the GPL (see the README there). The
Pi builds it the first time it's wanted, and it runs as a program of its own:
keys and time go in one end, a page of ink and the state of the game come out
of the other. Time only passes in there when it's told to.

No levels come with GhostPiOS. `fetch` gets Freedoom, which is free in every
sense, and any .wad of your own in ~/doom is found too.
"""

import concurrent.futures
import glob
import hashlib
import logging
import os
import re
import select
import shutil
import struct
import subprocess
import tempfile
import time
import urllib.request
import zipfile

import numpy as np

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
ANSWER_S = 15                            # it has never needed a hundredth of this


class Trouble(RuntimeError):
    """Something went wrong, in words fit for the screen."""


# ============================================================================================================
# Building it
def _sources():
    return sorted(glob.glob(os.path.join(SOURCE, "*.c")))


def stamp():
    """Changes when the engine's source does, so an update to it gets built."""
    h = hashlib.sha256(" ".join(FLAGS).encode())
    for path in _sources() + sorted(glob.glob(os.path.join(SOURCE, "*.h"))):
        with open(path, "rb") as fh:
            h.update(fh.read())
    return h.hexdigest()[:12]


_stamp = None


def program():
    global _stamp
    _stamp = _stamp or stamp()
    return os.path.join(HOME, f"ghostdoom-{_stamp}")


def built():
    return os.access(program(), os.X_OK)


def compiler():
    return shutil.which("gcc") or shutil.which("cc") or shutil.which("clang")


def build(say=lambda done, total: None, stop=lambda: False):
    """Compile it, with whatever this Pi has. `say(done, total)` as it goes; Trouble if it can't be done."""
    cc = compiler()
    if not cc:
        raise Trouble("There's no C compiler here. sudo apt install gcc libc6-dev")
    sources = _sources()
    if not sources:
        raise Trouble("The engine's source is missing. Run Update ghostpios.")
    os.makedirs(HOME, exist_ok=True)
    nice = ["nice", "-n", "10"] if shutil.which("nice") else []
    with tempfile.TemporaryDirectory(prefix="build-", dir=HOME) as tmp:
        def one(path):
            if stop():
                return None
            obj = os.path.join(tmp, os.path.basename(path)[:-2] + ".o")
            r = subprocess.run([*nice, cc, *FLAGS, "-c", path, "-o", obj], capture_output=True, text=True, cwd=tmp)
            if r.returncode:
                log.error("%s: %s", path, r.stderr)
                raise Trouble(f"{os.path.basename(path)} wouldn't compile")
            return obj
        done = 0
        say(0, len(sources) + 1)
        with concurrent.futures.ThreadPoolExecutor(max(1, os.cpu_count() or 1)) as pool:
            jobs = [pool.submit(one, s) for s in sources]
            try:
                for job in concurrent.futures.as_completed(jobs):
                    job.result()
                    done += 1
                    say(done, len(sources) + 1)
            except Trouble:
                for job in jobs:
                    job.cancel()
                raise
        if stop():
            raise Trouble("stopped")
        out = os.path.join(tmp, "ghostdoom")
        r = subprocess.run([cc, *sorted(glob.glob(os.path.join(tmp, "*.o"))), "-o", out, "-lm"], capture_output=True, text=True, cwd=tmp)
        if r.returncode:
            log.error("linking: %s", r.stderr)
            raise Trouble("it wouldn't link")
        for old in glob.glob(os.path.join(HOME, "ghostdoom-*")):
            os.unlink(old)
        os.replace(out, program())
    say(len(sources) + 1, len(sources) + 1)


# ============================================================================================================
# Levels
def fetch(say=lambda done, total: None, stop=lambda: False, url=URL, sha=SHA256):
    """Freedoom, checked against the sum we know, into HOME."""
    os.makedirs(HOME, exist_ok=True)
    part = os.path.join(HOME, "freedoom.zip.part")
    if shutil.disk_usage(HOME).free < 120_000_000:
        raise Trouble("The card's nearly full. The levels need 85 MB while they unpack.")
    h, done = hashlib.sha256(), 0
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "ghostpios"})
        with urllib.request.urlopen(req, timeout=30) as src, open(part, "wb") as dst:
            total = int(src.headers.get("Content-Length") or SIZE)
            while chunk := src.read(1 << 17):
                if stop():
                    raise Trouble("stopped")
                h.update(chunk)
                dst.write(chunk)
                done += len(chunk)
                say(done, total)
        if h.hexdigest() != sha:
            raise Trouble("That download wasn't what it should have been. Nothing was kept.")
        folder = os.path.join(HOME, FREEDOOM)
        with zipfile.ZipFile(part) as z, tempfile.TemporaryDirectory(prefix="levels-", dir=HOME) as tmp:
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
        if os.path.exists(part):
            os.unlink(part)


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


class Engine:
    """A game in progress, or about to be. `state` and `page` are how things stand.

    The page is 200 rows of 40 bytes, a bit a dot, and 1 is black."""

    def __init__(self, wad, aim=3, exe=None):
        self.wad = wad
        self.folder = wad.folder
        os.makedirs(os.path.join(self.folder, "saves"), exist_ok=True)
        self.log = os.path.join(self.folder, "log.txt")
        with open(self.log, "wb") as err:
            self.p = subprocess.Popen([exe or program(), "-iwad", wad.path, "-nogui", "-mb", "32"], stdin=subprocess.PIPE,
                                      stdout=subprocess.PIPE, stderr=err, cwd=self.folder, bufsize=0)
        self.size = _ANSWER
        self.state = self.page = None
        try:
            self._answer()
            self.aim(aim)
        except Trouble:
            self.close()
            raise

    def _answer(self):
        buf, fd, end = bytearray(), self.p.stdout.fileno(), time.monotonic() + ANSWER_S
        while len(buf) < self.size:
            if not select.select([fd], [], [], max(0, end - time.monotonic()))[0]:
                raise Trouble("the engine stopped answering")
            got = os.read(fd, self.size - len(buf))
            if not got:
                raise Trouble(self._last_words())
            buf += got
        self.state = State(buf)
        self.page = ~np.frombuffer(bytes(buf[160:]), np.uint8).reshape(H, W // 8)
        return self.state

    def _last_words(self):
        try:
            self.p.wait(1)
            with open(self.log, "rb") as fh:
                lines = [ln.strip() for ln in fh.read()[-2000:].decode("latin1").splitlines() if ln.strip()]
            return f"the engine gave up: {lines[-1]}"[:100] if lines else "the engine gave up"
        except (OSError, subprocess.TimeoutExpired):
            return "the engine gave up"

    def _send(self, *data):
        try:
            self.p.stdin.write(bytes(data))
        except (OSError, ValueError) as exc:
            raise Trouble(self._last_words()) from exc
        return self._answer()

    def step(self, tics, events=()):
        """Let `tics` 35ths of a second pass. `events`: (key, down), a key being a name in KEYS or a character."""
        pairs = [(1 if down else 0, KEYS[k] if k in KEYS else ord(k)) for k, down in events][-60:]
        return self._send(ord("T"), max(1, min(35, tics)), len(pairs), *[b for p in pairs for b in p])

    def new(self, skill, episode, number):
        return self._send(ord("N"), skill, episode, number)

    def save(self, slot):
        self._send(ord("S"), slot)
        return os.path.exists(self.saved(slot))

    def load(self, slot):
        if not os.path.exists(self.saved(slot)):
            raise Trouble("there's nothing saved there")
        return self._send(ord("L"), slot)

    def aim(self, steps):
        return self._send(ord("A"), steps)

    def lines(self, how):
        """The seams and cracks on walls and floors: 2 draws them all, 3 leaves them out while the picture's turning."""
        return self._send(ord("D"), how)

    def view(self, blocks):
        """How much of the page to draw on: 11 is all of it, 10 down to 3 smaller and smaller (see `window`)."""
        return self._send(ord("V"), blocks)

    def saved(self, slot):
        return self.wad.saved(slot)

    def close(self):
        try:
            self.p.stdin.write(b"Q")
            self.p.stdin.close()
        except (OSError, ValueError):
            pass
        try:
            self.p.wait(1)
        except subprocess.TimeoutExpired:
            self.p.kill()
            self.p.wait()
        self.p.stdout.close()


_ANSWER = 160 + W * H // 8


def window(blocks):
    """(x, y, width, height) of the picture on the page at that size."""
    if blocks >= 11:
        return 0, 0, W, H
    w, h = blocks * 32, blocks * 168 // 10 & ~7
    return (W - w) // 2, (H - 32 - h) // 2, w, h
