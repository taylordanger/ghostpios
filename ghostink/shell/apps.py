"""The shell's apps. Each one draws itself into a content box and takes keys.

  draw(img, d, box, focused)  paint inside box (x0, y0, x1, y1)
  key(ev) -> bool             handle a KeyEvent; True if it was used
  mouse(kind, x, y, button)   down/up/move at (x, y) inside the box; True to redraw
  wheel(steps, x, y)          scroll wheel (+ up, - down); True to redraw
  tick(now) -> bool           periodic work; True if it needs a redraw
  close()                     clean up
  finished                    set True and the shell closes the window
"""

import configparser
import fcntl
import glob
import logging
import os
import pty
import shlex
import shutil
import signal
import struct
import subprocess
import termios
import threading
import time

from PIL import ImageFilter

from .. import alive
from ..textfile import read_text
from . import deck, gfx
from .gfx import B, CELL_H, CELL_W, F12, F12B, F14B, Wt, segments, sprite
from .sysinfo import human

log = logging.getLogger("ghostink.apps")

NOTES_PATH = os.path.expanduser("~/.local/share/ghostink/notes.txt")
BOOKS_DIR = os.path.expanduser("~/books")


from .appbase import App  # noqa: E402  (kept here: other modules import it from apps)
from .widgets import ListView  # noqa: E402
from .reader import ReaderApp  # noqa: E402,F401
from .web import WebApp  # noqa: E402
from .adventures import AdventuresApp  # noqa: E402
from .bench import BenchApp  # noqa: E402
from .feeds import FeedsApp  # noqa: E402
from .gallery import GalleryApp  # noqa: E402
from .inbox import InboxApp  # noqa: E402
from .shelf import ShelfApp  # noqa: E402
from .tides import TidesApp  # noqa: E402
from .timer import TimerApp  # noqa: E402
from .writer import WriterApp  # noqa: E402
from .clock import ClockApp  # noqa: E402
from .deadair import DeadAirApp  # noqa: E402
from .sixth_light import SixthLightApp  # noqa: E402
from .airwaves import AirwavesApp  # noqa: E402
from .navigator import NavigatorApp  # noqa: E402
from .sensors import SensorsApp  # noqa: E402
from .speedtest import SpeedTestApp  # noqa: E402
from .doom import DoomApp  # noqa: E402
from .gameboo import GameBooApp  # noqa: E402
from .bluetooth import BluetoothApp  # noqa: E402
from .checkup import CheckupApp  # noqa: E402
from .updates import UpdatesApp  # noqa: E402


# --- terminal -----------------------------------------------------------------
# Programs that ignore the mono terminal type mark things with colour; any dark
# background colour is drawn inverted so the highlight still shows.
LIGHT_BG = {"default", "white", "brightwhite", "ffffff"}


def _term_name():
    for base in ("/usr/share/terminfo", "/lib/terminfo", "/etc/terminfo"):
        if os.path.exists(os.path.join(base, "x", "xterm-mono")):
            return "xterm-mono"
    return "xterm"


class TerminalApp(App):
    """A real login shell in a pseudo-terminal, drawn from pyte's screen.
    With `command`, it runs that instead (raspi-config, nmtui, htop...) and
    the window closes when it exits cleanly."""
    title = "terminal"
    kind = "terminal"

    @property
    def dark(self):
        return str(getattr(self.shell.cfg, "terminal", "dark")).lower() != "paper"

    esc_closes = False

    def __init__(self, shell, cols=62, rows=17, command=None, title=None, kind=None):
        super().__init__(shell)
        import pyte
        self.pyte = pyte
        self.command = command
        if title:
            self.title = title
        if kind:
            self.kind = kind
        self.cols, self.rows = cols, rows
        self.screen = pyte.Screen(cols, rows)
        self.stream = pyte.ByteStream(self.screen)
        self.lock = threading.Lock()
        self.closed = False
        self.exit_status = None
        self.pid = self.fd = None
        self.gone = threading.Event()               # whatever was running in here has stopped, and been cleared away
        self._spawn()

    def _spawn(self):
        env = alive.outside(TERM=_term_name(), COLUMNS=str(self.cols), LINES=str(self.rows))
        env.pop("DISPLAY", None)
        shell = os.environ.get("SHELL") or "/bin/bash"
        argv = list(self.command) if self.command else [shell, "-l"]
        pid, fd = pty.fork()
        if pid == 0:
            try:
                os.chdir(os.path.expanduser("~"))
                os.execvpe(argv[0], argv, env)
            except OSError as exc:
                os.write(2, f"can't run {argv[0]}: {exc.strerror}\r\n".encode())
            finally:
                os._exit(127)
        self.pid, self.fd = pid, fd
        self._winsize()
        threading.Thread(target=self._reader, name="pty", daemon=True).start()

    def _winsize(self):
        try:
            fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", self.rows, self.cols, 0, 0))
        except OSError:
            pass

    def _reader(self):
        fd = self.fd
        while True:
            try:
                data = os.read(fd, 4096)
            except OSError:
                break
            if not data:
                break
            with self.lock:
                self.stream.feed(data)
            self.shell.dirty()
        status = 0
        try:
            status = os.waitstatus_to_exitcode(os.waitpid(self.pid, 0)[1])
        except ChildProcessError:
            pass
        self.gone.set()
        try:
            os.close(fd)
        except OSError:
            pass
        if self.command:             # a program, not a shell: close when it's done
            if status == 0 or self.closed:
                self.finished = True
            else:                    # keep the window so the error can be read
                self.exit_status = status
                with self.lock:
                    self.stream.feed(f"\r\n[exited with status {status}: any key closes]".encode())
            self.shell.dirty()
            return
        if not self.closed:          # `exit` gives you a fresh shell, like a console
            with self.lock:
                self.screen.reset()
            time.sleep(0.3)
            self._spawn()
            self.shell.dirty()

    def _fit(self, box):
        cols = max(20, (box[2] - box[0]) // CELL_W)
        rows = max(5, (box[3] - box[1]) // CELL_H)
        if (cols, rows) != (self.cols, self.rows):
            self.cols, self.rows = cols, rows
            with self.lock:
                self.screen.resize(rows, cols)
            self._winsize()
            if self.pid:
                try:
                    os.kill(self.pid, signal.SIGWINCH)
                except ProcessLookupError:
                    pass

    def key(self, ev):
        if self.exit_status is not None:
            self.finished = True
            return True
        data = ev.terminal_bytes()
        if data and self.fd is not None:
            try:
                os.write(self.fd, data)
            except OSError:
                pass
        return True

    def draw(self, img, d, box, focused):
        self._fit(box)
        x0, y0 = box[0], box[1]
        with self.lock:
            buf = self.screen.buffer
            for y in range(self.rows):
                line = buf[y]
                run, attrs, start = "", None, 0
                for x in range(self.cols + 1):
                    ch = line[x] if x < self.cols else None
                    a = (ch.bold, ch.reverse != (ch.bg not in LIGHT_BG)) if ch is not None else None
                    if a != attrs or ch is None:
                        if run.strip() or (attrs and attrs[1]):
                            px = x0 + start * CELL_W
                            if attrs[1]:
                                d.rectangle([px, y0 + y * CELL_H, px + len(run) * CELL_W - 1,
                                             y0 + y * CELL_H + CELL_H - 1], fill=B)
                            d.text((px, y0 + y * CELL_H), run, font=F12B if attrs[0] else F12,
                                   fill=Wt if attrs[1] else B)
                        run, attrs, start = "", a, x
                    if ch is not None:
                        run += ch.data or " "
            cur = self.screen.cursor
            if focused and not cur.hidden and cur.y < self.rows and cur.x < self.cols:
                cx, cy = x0 + cur.x * CELL_W, y0 + cur.y * CELL_H
                px = img.load()
                for yy in range(cy, min(img.size[1], cy + CELL_H - 1)):
                    for xx in range(cx, min(img.size[0], cx + CELL_W)):
                        px[xx, yy] = Wt if px[xx, yy] == B else B

    def close(self):
        self.closed = True
        if self.pid:
            for sig in (signal.SIGHUP, signal.SIGTERM):
                try:
                    os.kill(self.pid, sig)
                except ProcessLookupError:
                    break
            threading.Thread(target=self._make_sure, name="pty", daemon=True).start()

    def _make_sure(self):
        """Bash won't be told while it's in the middle of asking you something ("Display all 2294 possibilities?")."""
        if not self.gone.wait(1.5):                 # until it's been cleared away, nothing else can have its number
            try:
                os.kill(self.pid, signal.SIGKILL)
            except OSError:
                pass


# --- notes ----------------------------------------------------------------
class NotesApp(App):
    """A small text editor that saves as you type. Lines starting with
    [ ] or [x] draw as checkboxes; alt+x toggles one."""
    title = "notes"
    kind = "notes"

    def __init__(self, shell):
        super().__init__(shell)
        try:
            self.lines = read_text(NOTES_PATH).split("\n")
        except OSError:
            self.lines = ["SHELL TO-DO", "[ ] write my first note", ""]
        self.row, self.col = len(self.lines) - 1, len(self.lines[-1])
        self.top = 0

    @staticmethod
    def open_todos():
        return len(NotesApp.todo_list())

    @staticmethod
    def todo_list():
        """Open to-dos, in order, without their checkboxes."""
        try:
            return [ln[4:] for ln in read_text(NOTES_PATH).split("\n") if ln.startswith("[ ] ")]
        except OSError:
            return []

    def _save(self):
        try:
            os.makedirs(os.path.dirname(NOTES_PATH), exist_ok=True)
            tmp = NOTES_PATH + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                fh.write("\n".join(self.lines))
            os.replace(tmp, NOTES_PATH)
        except OSError as exc:
            log.warning("couldn't save notes: %s", exc)
            self.shell.say(["Notes aren't saving!", (exc.strerror or str(exc))[:24], "Is the card full?"], 15)

    def key(self, ev):
        ln = self.lines[self.row]
        changed = True
        if ev.alt and ev.name == "x":
            if ln.startswith("[ ] "):
                self.lines[self.row] = "[x] " + ln[4:]
            elif ln.startswith("[x] "):
                self.lines[self.row] = "[ ] " + ln[4:]
            else:
                self.lines[self.row] = "[ ] " + ln
                self.col += 4
        elif ev.char is not None and not ev.ctrl and not ev.alt:
            self.lines[self.row] = ln[:self.col] + ev.char + ln[self.col:]
            self.col += 1
        elif ev.name == "enter":
            self.lines[self.row:self.row + 1] = [ln[:self.col], ln[self.col:]]
            self.row, self.col = self.row + 1, 0
        elif ev.name == "backspace":
            if self.col > 0:
                self.lines[self.row] = ln[:self.col - 1] + ln[self.col:]
                self.col -= 1
            elif self.row > 0:
                prev = self.lines[self.row - 1]
                self.lines[self.row - 1:self.row + 1] = [prev + ln]
                self.row, self.col = self.row - 1, len(prev)
        elif ev.name == "delete":
            if self.col < len(ln):
                self.lines[self.row] = ln[:self.col] + ln[self.col + 1:]
            elif self.row + 1 < len(self.lines):
                self.lines[self.row:self.row + 2] = [ln + self.lines[self.row + 1]]
        else:
            changed = False
            moves = {"up": (-1, 0), "down": (1, 0), "left": (0, -1), "right": (0, 1)}
            if ev.name in moves:
                dr, dc = moves[ev.name]
                if dc:
                    self.col = max(0, min(len(ln), self.col + dc))
                else:
                    self.row = max(0, min(len(self.lines) - 1, self.row + dr))
                    self.col = min(self.col, len(self.lines[self.row]))
            elif ev.name == "home":
                self.col = 0
            elif ev.name == "end":
                self.col = len(ln)
            else:
                return False
        if changed:
            self._save()
        return True

    def mouse(self, kind, x, y, button=""):
        if kind != "down" or button != "left":
            return False
        r = min(len(self.lines) - 1, self.top + max(0, y) // 15)
        ln = self.lines[r]
        box = ln.startswith(("[ ] ", "[x] "))
        if box and x < 11:
            self.lines[r] = ("[x] " if ln[1] == " " else "[ ] ") + ln[4:]
            self._save()
        off = 4 if box else 0
        self.row = r
        self.col = max(0, min(len(ln), off + (x - (13 if box else 0) + 3) // CELL_W))
        return True

    def wheel(self, steps, x, y):
        self.row = max(0, min(len(self.lines) - 1, self.row - steps * 3))
        self.col = min(self.col, len(self.lines[self.row]))
        return True

    def draw(self, img, d, box, focused):
        x0, y0, x1, y1 = box
        rows = max(1, (y1 - y0) // 15)
        if self.row < self.top:
            self.top = self.row
        elif self.row >= self.top + rows:
            self.top = self.row - rows + 1
        cols = (x1 - x0 - 14) // CELL_W
        for i, ln in enumerate(self.lines[self.top:self.top + rows]):
            y = y0 + i * 15
            r = self.top + i
            tx = x0
            if ln.startswith(("[ ] ", "[x] ")):
                d.rectangle([x0, y + 2, x0 + 8, y + 10], outline=B)
                if ln[1] == "x":
                    d.rectangle([x0 + 2, y + 4, x0 + 6, y + 8], fill=B)
                text, tx, off = ln[4:], x0 + 13, 4
            else:
                text, off = ln, 0
            heading = r == 0 and text and text == text.upper() and not ln.startswith("[")
            d.text((tx, y), text[:cols], font=F14B if heading else F12, fill=B)
            if focused and r == self.row:
                cx = tx + max(0, self.col - off) * (8 if heading else CELL_W)
                d.rectangle([cx, y + 1, cx + 1, y + 12], fill=B)


# --- stats ----------------------------------------------------------------
class StatsApp(App):
    title = "stats"
    kind = "stats"

    @property
    def dark(self):
        return "native" if self.shell.roomy(self) else True

    def __init__(self, shell):
        super().__init__(shell)
        self.last = 0

    def tick(self, now):
        if now - self.last >= 10:
            self.last = now
            return True
        return False

    def draw(self, img, d, box, focused):
        if self.dark == "native":
            return self._cockpit(img, d, box)
        x0, y0, x1, y1 = box
        info = self.shell.info
        used, total = info.mem
        dused, dtotal = info.disk
        temp = info.temp
        rows = [("CPU", f"{info.cpu * 100:.0f}%", info.cpu),
                ("MEM", f"{human(used)}/{human(total)}", used / total),
                ("TEMP", f"{temp:.0f}°C" if temp is not None else "n/a", (temp or 0) / 85),
                ("DISK", f"{human(dused)}/{human(dtotal)}", dused / dtotal)]
        m = self.shell.mirror
        facts = [("REFRESHES", f"{m.stats['partial']} / {m.stats['full']}" if m else "-"),
                 ("UP", info.uptime()), ("IP", info.ip or "offline")]
        big = y1 - y0 >= 200
        pitch = min(46, (y1 - y0 - 16 * len(facts) - 8) // 4) if big else max(14, min(28, (y1 - y0) // 5))
        two = pitch < 26                                    # short panels: the gauge beside its name
        y = y0
        for name, val, frac in rows:
            f = gfx.F14B if big else F12B
            d.text((x0, y), name, font=f, fill=B)
            d.text((x1, y), val, font=gfx.F14 if big else F12, fill=B, anchor="ra")
            gx = x0 + 34 if two else x0
            gy, gh = (y + 3, 7) if two else (y + (17 if big else 14), max(7, pitch - 28))
            gw = (x1 - 84 if two else x1) - gx
            n = max(4, gw // 7)
            segments(d, gx, gy, n, max(1, round(min(1, frac) * n)), w=6, h=gh)
            y += pitch
        y += 4
        for name, val in facts:
            if y + 13 > y1:
                break
            d.text((x0, y), name, font=F12B, fill=B)
            d.text((x1, y), val, font=F12, fill=B, anchor="ra")
            y += 16 if big else 14


    def _cockpit(self, img, d, box):
        """Ghostie on the scanner, with the Pi's four vital signs wired into it."""
        x0, y0, x1, y1 = box
        sh, info = self.shell, self.shell.info
        used, total = info.mem
        dused, dtotal = info.disk
        temp = info.temp
        k = max(1, min((x1 - x0) // 380, (y1 - y0) // 250))
        foot = y1 - 30
        side = 92 * k
        scan = (x0 + side + 8, y0 + 8, x1 - side - 8, foot - 8)
        deck.grid(d, (scan[0] + 6, scan[1] + 6, scan[2] - 6, scan[3] - 6), 14 * k)
        deck.bezel(d, scan, title="GHOST UNIT")
        cx, h = (x0 + x1) // 2, int(min((scan[3] - scan[1]) * 0.80, (scan[2] - scan[0]) * 0.95))
        top = (scan[1] + scan[3] - h) // 2 - 2
        yaw = (0.0, 0.35, 0.7, 0.35, 0.0, -0.35, -0.7, -0.35)[sh.ghost_frame % 8]
        deck.wire_ghost(d, cx, top, h, yaw, mood=sh._ghost_mood())
        t = "n/a" if temp is None else f"{temp:.0f}C"
        r = 25 * k
        # name, big value, small print, fraction, where the wire goes in (fractions of the ghost)
        parts = (("CPU", f"{info.cpu * 100:.0f}%", "", info.cpu, (-0.22, 0.16)),
                 ("MEM", f"{100 * used / total:.0f}%", f"{human(used)}/{human(total)}", used / total, (-0.36, 0.78)),
                 ("HEAT", t, "" if temp is None else "easy" if temp < 60 else "warm" if temp < 75 else "too hot",
                  (temp or 0) / 85, (0.22, 0.16)),
                 ("DISK", f"{100 * dused / dtotal:.0f}%", f"{human(dtotal - dused)} free", dused / dtotal, (0.36, 0.78)))
        for i, (name, big, small, frac, (u, v)) in enumerate(parts):
            left, low = i < 2, i % 2
            px = x0 + r + 14 if left else x1 - r - 14
            py = (foot - 24 - r) if low else (y0 + 21 + r)
            deck.dial(d, px, py, r, frac)
            d.text((px, py), big, font=F12B, fill=Wt, anchor="mm")
            d.text((px, py - r - 20), name, font=F14B, fill=Wt, anchor="ma")
            d.text((px, py + r + 6), small, font=F12, fill=Wt, anchor="ma")
            s = 1 if left else -1
            at = (cx + int(u * h), top + int(v * h))
            deck.callout(d, at, (scan[0] + 14 if left else scan[2] - 14, at[1]), (px + s * (r + 8), py))
        m = sh.mirror
        d.line((x0 + 10, foot, x1 - 10, foot), fill=Wt)
        facts = [("UP", info.uptime()), ("IP", info.ip or "offline"),
                 ("REFRESHES", f"{m.stats['partial']}/{m.stats['full']}" if m else "-")]
        x = x0 + 10
        for name, val in facts:
            d.text((x, foot + 8), name, font=F12B, fill=Wt)
            x += int(d.textlength(name, font=F12B)) + 6
            d.text((x, foot + 8), val, font=F12, fill=Wt)
            x += int(d.textlength(val, font=F12)) + 22


# --- files and reader ---------------------------------------------------------
class FilesApp(App):
    title = "files"
    kind = "files"
    host = "files"
    dark = True

    def __init__(self, shell):
        super().__init__(shell)
        self.cwd = os.path.expanduser("~")
        self.sel = 0
        self.top = 0
        self.lv = ListView(self)
        self._load()

    def _load(self):
        try:
            names = os.listdir(self.cwd)
        except OSError:
            names = []
        names = [n for n in names if not n.startswith(".")]
        dirs = sorted(n for n in names if os.path.isdir(os.path.join(self.cwd, n)))
        files = sorted(n for n in names if not os.path.isdir(os.path.join(self.cwd, n)))
        self.entries = [".."] + [n + "/" for n in dirs] + files
        self.sizes = {}
        self.sel = min(self.sel, len(self.entries) - 1)

    def key(self, ev):
        if ev.name in ("up", "down"):
            self.sel = max(0, min(len(self.entries) - 1, self.sel + (1 if ev.name == "down" else -1)))
        elif ev.name in ("pageup", "pagedown"):
            self.sel = max(0, min(len(self.entries) - 1, self.sel + (12 if ev.name == "pagedown" else -12)))
        elif ev.name == "backspace":
            self._go("..")
        elif ev.name == "enter":
            self._go(self.entries[self.sel])
        else:
            return False
        return True

    def mouse(self, kind, x, y, button=""):
        if kind != "down" or button != "left":
            return False
        idx = self.lv.click(y)
        if idx is None or idx >= len(self.entries):
            return False
        if idx == self.sel:          # click the highlighted one again to open it
            self._go(self.entries[idx])
        else:
            self.sel = idx
        return True

    def wheel(self, steps, x, y):
        self.sel = max(0, min(len(self.entries) - 1, self.sel - steps * 3))
        return True

    def _go(self, name):
        if name == "..":
            old = os.path.basename(self.cwd)
            self.cwd = os.path.dirname(self.cwd) or "/"
            self.sel = 0
            self._load()
            if old + "/" in self.entries:
                self.sel = self.entries.index(old + "/")
        elif name.endswith("/"):
            self.cwd = os.path.join(self.cwd, name[:-1])
            self.sel = self.top = 0
            self._load()
        else:
            self.shell.open_reader(os.path.join(self.cwd, name))

    def draw(self, img, d, box, focused):
        path = self.cwd.replace(os.path.expanduser("~"), "~", 1)
        lv = self.lv
        lv.sel, lv.top = self.sel, self.top
        lv.draw(img, d, box, path[-((box[2] - box[0]) // CELL_W - 8):],
                [(n, self._size(n), False) for n in self.entries], focused)
        self.sel, self.top = lv.sel, lv.top

    def _size(self, name):
        if name.endswith("/") or name == "..":
            return ""
        path = os.path.join(self.cwd, name)
        if path not in self.sizes:
            try:
                self.sizes[path] = human(os.path.getsize(path))
            except OSError:
                self.sizes[path] = ""
        return self.sizes[path]


TEXT_EXT = (".txt", ".md", ".py", ".sh", ".cfg", ".conf", ".ini", ".json", ".log", ".csv", ".yml", ".yaml", "")


# --- ghostie ------------------------------------------------------------------
LINES = [
    ["Boo.", "Did I scare you?", "No? Rude."],
    ["I live in the", "pixels between", "refreshes."],
    ["Ghosting is when", "old pixels linger.", "Not me. Mostly."],
    ["Press ctrl+alt+R", "to exorcise the", "screen. Not me!"],
    ["Fun fact: this", "screen uses zero", "power to show me."],
    ["Feed me notes.", "I eat to-dos for", "breakfast."],
]


class GhostieApp(App):
    """Look after Ghostie: feed, pet, play hide and seek, or just chat."""
    title = "ghostie"
    kind = "ghostie"
    ACTIONS = ["Feed", "Pet", "Play", "Talk"]

    @property
    def dark(self):
        return "native" if self.shell.roomy(self) else False

    def __init__(self, shell):
        super().__init__(shell)
        self.menu = "main"          # main | feed | seek
        self.sel = 0
        self.said = None
        self.talk_i = 0
        self._cols = 4
        self._boxes = []

    @property
    def pet(self):
        return self.shell.pet

    @property
    def esc_closes(self):
        return self.menu == "main"

    def hint(self):
        return "enter: do  esc: back" if self.menu != "main" else "enter: do  esc: close"

    def _items(self):
        if self.menu == "feed":
            from .pet import SNACKS
            return [n for n, *_ in SNACKS]
        if self.menu == "seek":
            from .pet import HIDING_SPOTS
            return HIDING_SPOTS
        return self.ACTIONS

    def _do(self):
        self.shell.ghost_frame += 1
        if self.menu == "feed":
            self.said, self.menu, self.sel = self.pet.feed(self.sel), "main", 0
        elif self.menu == "seek":
            _, self.said = self.pet.seek(self.sel)
            self.menu, self.sel = "main", 2
        else:
            what = self.ACTIONS[self.sel]
            if what == "Feed":
                self.menu, self.sel, self.said = "feed", 0, None
            elif what == "Pet":
                self.said = self.pet.pet()
            elif what == "Play":
                self.said = self.pet.hide()
                self.menu, self.sel = "seek", 0
            else:
                self.said = LINES[self.talk_i % len(LINES)]
                self.talk_i += 1
        self.shell.dirty()

    def key(self, ev):
        n = len(self._items())
        cols = n if self.shell.buttons_only() else max(1, min(self._cols, n))
        if ev.name == "left":
            self.sel = (self.sel - 1) % n
        elif ev.name in ("right", "tab"):
            self.sel = (self.sel + 1) % n
        elif ev.name == "up":
            self.sel = (self.sel - cols) % n if cols < n else (self.sel - 1) % n
        elif ev.name == "down":
            self.sel = (self.sel + cols) % n if cols < n else (self.sel + 1) % n
        elif ev.name in ("enter", "space"):
            self._do()
        elif ev.name in ("esc", "backspace") and self.menu != "main":
            self.menu, self.sel, self.said = "main", 0, None
            self.pet.hidden = None
        else:
            return False
        return True

    def mouse(self, kind, x, y, button=""):
        if kind != "down" or button != "left":
            return False
        for i, box in enumerate(self._boxes):
            if box[0] <= x <= box[2] and box[1] <= y <= box[3]:
                if i == self.sel:
                    self._do()
                self.sel = i
                return True
        return False

    def _face(self):
        return "hiding" if self.menu == "seek" else self.shell._ghost_mood()

    def tick(self, now):
        face = (self._face(), self.shell.ghost_frame)
        if face != getattr(self, "_shown", None):     # e.g. done eating
            self._shown = face
            return True
        return False

    def _meters(self, img, d, x, y, x1):
        from .gfx import HEART_S, HEART_S_EMPTY, OS_ICONS
        st = self.pet.state
        n = max(3, min(10, (x1 - x - 50) // 8))
        full = round(n * max(0.0, min(1.0, 1 - st.hunger / 100)))
        joy = round(n * max(0.0, min(1.0, st.joy / 100)))
        sprite(img, OS_ICONS["burger"], x, y, scale=1)
        d.text((x + 20, y + 2), "FOOD", font=F12B, fill=B)
        segments(d, x + 52, y + 4, n, full, w=6, h=8, gap=2)
        sprite(img, OS_ICONS["heart"], x, y + 18, scale=1)
        d.text((x + 20, y + 20), "JOY", font=F12B, fill=B)
        for i in range(n):
            sprite(img, HEART_S if i < joy else HEART_S_EMPTY, x + 52 + i * 8, y + 23, scale=1)

    def _button(self, img, d, r, label, sel, focused):
        from .gfx import bevel
        if sel and focused:
            d.rectangle(r, fill=B)
            d.text(((r[0] + r[2]) // 2, r[1] + 2), label, font=F12B, fill=Wt, anchor="ma")
        else:
            bevel(d, r)
            if sel:
                d.rectangle([r[0] + 2, r[1] + 2, r[2] - 3, r[3] - 3], outline=B)
            d.text(((r[0] + r[2]) // 2, r[1] + 2), label, font=F12B if sel else F12, fill=B, anchor="ma")

    def _card(self, img, d, r, name, icon, count, sel, focused):
        """An inventory slot, like the Ghostie OS sheet's: icon, name, how many eaten."""
        from .gfx import OS_ICONS, bevel
        inv = sel and focused
        if inv:
            d.rectangle(r, fill=B)
        else:
            bevel(d, r)
            if sel:
                d.rectangle([r[0] + 2, r[1] + 2, r[2] - 3, r[3] - 3], outline=B)
        rows = OS_ICONS[icon]
        sprite(img, rows, r[0] + 4 + (20 - len(rows[0])) // 2, r[1] + (r[3] - r[1] + 1 - len(rows)) // 2,
               scale=1, invert=inv)
        ink = Wt if inv else B
        label = name
        while d.textlength(label, font=F12) > r[2] - r[0] - 30:
            label = label[:-1]
        d.text((r[0] + 27, r[1] + 3), label, font=F12, fill=ink)
        d.text((r[0] + 27, r[1] + 16), f"x{count:02d}", font=F12, fill=ink)

    def draw(self, img, d, box, focused):
        from .gfx import checker, dialogue
        from .pet import SNACKS, draw_ghost
        if self.dark:
            return self._room(img, d, box, focused)
        x0, y0, x1, y1 = box
        st = self.pet.state
        mood = self._face()
        self._shown = (mood, self.shell.ghost_frame)
        low = y1 - y0 < 92                                    # a sliver of a panel: a smaller ghost, so the buttons fit
        draw_ghost(img, self.shell.sprites, mood, x0 + (22 if low else 10), y0 + 4, scale=2 if low else 3,
                   n=self.shell.ghost_frame)
        tx = x0 + 84
        d.text((tx, y0 + 1), st.name.upper(), font=F12B, fill=B)
        d.text((tx + int(d.textlength(st.name.upper(), font=F12B)) + 8, y0 + 1), mood, font=F12, fill=B)
        age = self.pet.age_days()
        d.text((tx, y0 + 14), f"haunting for {age} day{'s' if age != 1 else ''}", font=F12, fill=B)
        self._meters(img, d, tx, y0 + 30, x1)
        top = y0 + (y1 - y0 - 18 if low else 72)
        width = x1 - x0
        self._boxes = []
        items = self._items()
        if self.menu == "feed":
            cols = 3 if width >= 330 else 2
            cw, ch = (width - (cols - 1) * 5) // cols, 34
            slots = cols * ((len(items) + cols - 1) // cols)
            for i in range(slots):
                cx, cy = x0 + (i % cols) * (cw + 5), top + (i // cols) * (ch + 5)
                r = (cx, cy, cx + cw - 1, cy + ch - 1)
                if i >= len(items):                       # an empty slot
                    checker(img, (r[0], r[1], r[2] + 1, r[1] + 1))
                    checker(img, (r[0], r[3], r[2] + 1, r[3] + 1))
                    checker(img, (r[0], r[1], r[0] + 1, r[3] + 1))
                    checker(img, (r[2], r[1], r[2] + 1, r[3] + 1))
                    continue
                name, *_, icon = SNACKS[i]
                self._card(img, d, r, name, icon, self.pet.fed_count(name), i == self.sel, focused)
                self._boxes.append((r[0] - x0, r[1] - y0, r[2] - x0, r[3] - y0))
            self._cols = cols
            return
        cols = len(items) if width >= 54 * len(items) else 2
        bw = (width - (cols - 1) * 5) // cols
        for i, name in enumerate(items):
            bx, by = x0 + (i % cols) * (bw + 5), top + (i // cols) * 21
            r = (bx, by, bx + bw - 1, by + 16)
            self._button(img, d, r, name.upper(), i == self.sel, focused)
            self._boxes.append((r[0] - x0, r[1] - y0, r[2] - x0, r[3] - y0))
        self._cols = cols
        dy = top + ((len(items) + cols - 1) // cols) * 21 + 6
        if self.said and dy + 50 <= y1:
            dialogue(img, d, (x0, dy, x0 + min(width, 230), min(y1, dy + 56)), st.name.upper(), self.said)


    def _room(self, img, d, box, focused):
        """The whole screen: Ghostie on the scanner, two dials, and what you can do about them."""
        from .pet import SNACKS, draw_ghost
        x0, y0, x1, y1 = box
        st, sh = self.pet.state, self.shell
        mood = self._face()
        self._shown = (mood, sh.ghost_frame)
        side = max(150, (x1 - x0) * 2 // 5)
        foot = y1 - 58
        scan = (x0, y0 + 8, x1 - side - 12, foot - 6)
        deck.grid(d, (scan[0] + 6, scan[1] + 6, scan[2] - 6, scan[3] - 6), 14)
        deck.bezel(d, scan, title=st.name.upper())
        cx, cy = (scan[0] + scan[2]) // 2, (scan[1] + scan[3]) // 2
        k = max(3, min((scan[2] - scan[0] - 70) // 18, (scan[3] - scan[1] - 40) // 21))
        gw, gh = 16 * k, 20 * k
        r = min(cy - scan[1] - 8, int(gh * 0.62))
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=B)
        deck.reticle(d, cx, cy, r)
        if mood == "hiding":
            d.text((cx, cy - 8), "WHERE'D IT GO?", font=F14B, fill=Wt, anchor="ma")
        else:
            draw_ghost(img, sh.sprites, mood, cx - gw // 2, cy - gh // 2, scale=k, n=sh.ghost_frame)
            if sh.sprites:                                    # blown up this far the edges fray: trim them
                spot = (cx - r // 2 - gw // 3, cy - gh // 2 - 8, cx + r // 2 + gw // 3, cy + gh // 2 + 2)
                trimmed = img.crop(spot).convert("L").filter(ImageFilter.MedianFilter(5))
                img.paste(trimmed.convert("1"), spot[:2])
        deck.ruler(d, scan[0] + 5, scan[1] + 16, scan[3] - 16, (time.localtime().tm_hour) / 24, n=12, every=3)
        d.text((scan[2] - 8, scan[3] - 16), mood.upper(), font=F12B, fill=Wt, anchor="ra")
        # dials
        rx = x1 - side
        dr = 25
        for i, (name, frac) in enumerate((("FOOD", 1 - st.hunger / 100), ("JOY", st.joy / 100))):
            px, py = rx + side * (2 * i + 1) // 4, y0 + 20 + dr
            deck.dial(d, px, py, dr, frac, n=10)
            d.text((px, py), f"{max(0, min(100, frac * 100)):.0f}", font=F14B, fill=Wt, anchor="mm")
            d.text((px, y0), name, font=F12B, fill=Wt, anchor="ma")
        age = self.pet.age_days()
        d.text((rx + side // 2, y0 + 78), f"haunting for {age} day{'s' if age != 1 else ''}", font=F12, fill=Wt, anchor="ma")
        # what to do
        items = self._items()
        self._cols, self._boxes = 2, []
        rows = (len(items) + 1) // 2
        top, bw = y0 + 96, (side - 6) // 2
        bh = min(34, (foot - 6 - top - 5 * (rows - 1)) // rows)
        for i, name in enumerate(items):
            bx, by = rx + (i % 2) * (bw + 6), top + (i // 2) * (bh + 5)
            b = (bx, by, bx + bw, by + bh)
            on = i == self.sel
            c = 6
            pts = [(b[0], b[1]), (b[2] - c, b[1]), (b[2], b[1] + c), (b[2], b[3]), (b[0] + c, b[3]), (b[0], b[3] - c)]
            d.polygon(pts, fill=Wt if on and focused else B, outline=Wt)
            ink = B if on and focused else Wt
            label = name.upper() if self.menu == "main" else name
            words = gfx.wrap(label, bw - 8)[: 2 if bh >= 28 else 1]
            if self.menu == "feed" and len(words) == 1 and bh >= 28:
                words.append(f"x{self.pet.fed_count(SNACKS[i][0]):02d}")
            y = (b[1] + b[3] - 13 * len(words)) // 2 + 1
            for n, t in enumerate(words):
                d.text(((b[0] + b[2]) // 2, y + 13 * n), t, font=F12B if n == 0 else F12, fill=ink, anchor="ma")
            self._boxes.append((b[0] - x0, b[1] - y0, b[2] - x0, b[3] - y0))
        # what it says
        said = self.said or {"feed": ["What's on the menu?"], "seek": ["Count to ten, then look."]}.get(
            self.menu) or self.pet.lines() or ["Boo. Arrows pick, Enter does it."]
        gfx.dialogue(img, d, (x0, foot, x1, y1), st.name.upper(), said)


# --- apps & settings ------------------------------------------------------------
def _sudo(argv):
    return argv if os.geteuid() == 0 else ["sudo"] + argv


def _pause(cmd):
    """Run a shell line, then wait for Enter so the output can be read."""
    return ["/bin/sh", "-c", cmd + "; echo; printf 'Done. Enter closes this window. '; read x"]


def settings_command():
    if shutil.which("raspi-config"):
        return _sudo(["raspi-config"])
    return None


def pi_tools():
    """Raspberry Pi OS's own setup tools, run in a terminal window."""
    tools = []
    if settings_command():
        tools.append(("Settings (raspi-config)", "term", settings_command(), "settings"))
    if shutil.which("nmtui"):
        tools.append(("Wi-Fi & network", "term", _sudo(["nmtui"]), "network"))
    tools.append(("Update ghostpios", "app", "updates", None))
    if shutil.which("apt-get"):
        tools.append(("Update everything", "term",
                      _pause(" ".join(_sudo(["apt-get", "update"])) + " && " +
                             " ".join(_sudo(["apt-get", "-y", "full-upgrade"]))), "update"))
    return tools


# Programs worth having on a Pi, installable from the Apps list. (package, label)
STARTER = [("thonny", "Thonny (Python IDE)"), ("chromium", "Chromium (web)"),
           ("netsurf-gtk", "NetSurf (light web browser)"), ("w3m", "w3m (text web browser)"),
           ("lynx", "Lynx (text web browser)"), ("mousepad", "Mousepad (text editor)"),
           ("galculator", "Calculator"), ("pcmanfm", "PCManFM (file manager)"), ("htop", "htop (task manager)"),
           ("frotz", "frotz (plays Adventures)")]
# The shell's own apps beyond the desktop icons, at the top of Apps.
BUILT_IN = [("web", "Web"), ("feeds", "Feeds"), ("tides", "Tides & weather"), ("inbox", "Send to Ghostie"),
            ("writer", "Writer"), ("bench", "Bench (serial monitor)"), ("gallery", "Gallery"), ("timer", "Timer"),
            ("shelf", "Shelf"), ("clock", "Time & date"), ("stats", "Stats"), ("speedtest", "Panel speed test")]
# Games get their own heading, after the Pi's tools (as in the Dead Air handoff's launcher patch).
# The field kit: what the Pi can hear, feel and find.
FIELD = [("navigator", "Navigator (GPS)"), ("airwaves", "Airwaves (Wi-Fi tools)"), ("sensors", "Sensors & level")]
GAMES = [("deadair", "Dead Air Trading Club"), ("sixthlight", "The Sixth Light"), ("gameboo", "Game Boo"), ("doom", "Doom"),
         ("adventures", "Adventures")]
# Text programs with no menu entry of their own, listed when they're installed.
TEXT_PROGRAMS = [("w3m (text web)", ["w3m", "https://lite.duckduckgo.com/lite/"], "w3m"),
                 ("Lynx (text web)", ["lynx", "https://lite.duckduckgo.com/lite/"], "lynx")]


def _installed(pkg):
    try:
        out = subprocess.run(["dpkg-query", "-W", "-f=${Status}", pkg], capture_output=True, text=True, timeout=5)
        return "install ok installed" in out.stdout
    except (OSError, subprocess.SubprocessError):
        return False
SKIP_DESKTOP = {"debian-xterm", "debian-uxterm", "xterm", "uxterm", "display-im6.q16", "vim", "nvim"}
FIELD_CODES = ("%f", "%F", "%u", "%U", "%i", "%c", "%k", "%d", "%D", "%n", "%N", "%v", "%m")


def desktop_programs():
    """Installed programs from their .desktop files: (label, "x" | "term", argv, id)."""
    seen, out = set(), []
    dirs = ["/usr/share/applications", "/usr/local/share/applications",
            os.path.expanduser("~/.local/share/applications")]
    for path in sorted(p for d in dirs for p in glob.glob(os.path.join(d, "*.desktop"))):
        did = os.path.basename(path)[:-8]
        if did in seen or did in SKIP_DESKTOP:
            continue
        cp = configparser.RawConfigParser(strict=False, interpolation=None)
        try:
            cp.read(path, encoding="utf-8")
            e = cp["Desktop Entry"]
        except (configparser.Error, KeyError, UnicodeDecodeError):
            continue
        if e.get("Type", "Application") != "Application" or e.get("NoDisplay", "").lower() == "true" \
                or e.get("Hidden", "").lower() == "true" or not e.get("Exec"):
            continue
        try:
            argv = [a for a in shlex.split(e["Exec"]) if a not in FIELD_CODES and not a.startswith("%")]
        except ValueError:
            continue
        if not argv or not shutil.which(argv[0]):
            continue
        if "TerminalEmulator" in e.get("Categories", ""):   # the shell has its own terminal
            continue
        seen.add(did)
        kind = "term" if e.get("Terminal", "").lower() == "true" else "x"
        out.append((e.get("Name", did), kind, argv, did))
    out.sort(key=lambda t: t[0].lower())
    return out


class AppsApp(App):
    """Everything else on the Pi: its setup tools, installed programs (GUI ones
    run in a window here), and a few to install."""
    title = "apps"
    kind = "apps"
    COLS = 3

    @property
    def dark(self):
        return "native" if self.shell.roomy(self) else True

    def hint(self):
        return "arrows: pick  tab: next bay  enter: open" if self.dark == "native" else "enter: open  esc: back"

    def __init__(self, shell):
        super().__init__(shell)
        self._cards = []
        self.sel = 0
        self.top = 0
        self._load()

    def _load(self):
        rows = [("GHOSTPIOS", "head", None, None)]
        rows += [(label, "app", kind, None) for kind, label in BUILT_IN]
        rows.append(("FIELD KIT", "head", None, None))
        rows += [(label, "app", kind, None) for kind, label in FIELD]
        rows.append(("RASPBERRY PI", "head", None, None))
        rows.append(("Bluetooth", "app", "bluetooth", None))
        rows += [(label, kind, argv, ident) for label, kind, argv, ident in pi_tools()]
        rows.append(("GAMES", "head", None, None))
        rows += [(label, "app", kind, None) for kind, label in GAMES]
        progs = desktop_programs()
        listed = {p[2][0] for p in progs}
        for label, argv, ident in TEXT_PROGRAMS:
            if shutil.which(argv[0]) and argv[0] not in listed:
                progs.append((label, "term", argv, ident))
        progs.sort(key=lambda t: t[0].lower())
        rows.append(("PROGRAMS", "head", None, None))
        if progs:
            rows += progs
        else:
            rows.append(("None with windows yet. Add some below.", "note", None, None))
        have = {p[3] for p in progs}
        missing = [(pkg, label) for pkg, label in STARTER
                   if pkg not in have and not shutil.which(pkg) and not shutil.which(pkg + "-browser")
                   and not _installed(pkg)]
        if missing:
            rows.append(("ADD PROGRAMS", "head", None, None))
            for pkg, label in missing:
                cmd = _pause(" ".join(_sudo(["apt-get", "install", "-y", pkg])))
                rows.append((f"+ {label}", "install", cmd, pkg))
        self.rows = rows
        self.pickable = [i for i, r in enumerate(rows) if r[1] not in ("head", "note")]
        self.sel = min(self.sel, len(self.pickable) - 1)

    def _launch(self, row):
        label, kind, argv, ident = row
        sh = self.shell
        if kind == "app":
            sh.open_app(argv)
        elif kind == "x":
            sh.open_window(label, argv, ident)
        elif kind == "term":
            sh.open_command(label, argv, ident)
        elif kind == "install":
            app = sh.open_command(f"install {ident}", argv, f"install-{ident}")
            if app:
                app.on_finish = self._load

    # -- bays: the headings, as pages of cards ---------------------------------------------------------
    def bays(self):
        """[(name, [positions in pickable])]"""
        out = []
        for i, row in enumerate(self.rows):
            if row[1] == "head":
                out.append((row[0], []))
            elif row[1] != "note":
                out[-1][1].append(self.pickable.index(i))
        return [b for b in out if b[1]]

    def _bay(self):
        bays = self.bays()
        n = next(i for i, (_, at) in enumerate(bays) if self.sel in at)
        return bays, n

    def _wall_key(self, name):
        bays, n = self._bay()
        at = bays[n][1]
        i = at.index(self.sel)
        if name in ("tab", "pagedown"):
            self.sel = bays[(n + 1) % len(bays)][1][0]
        elif name == "pageup":
            self.sel = bays[(n - 1) % len(bays)][1][0]
        elif name in ("left", "right"):
            self.sel = (self.sel + (1 if name == "right" else -1)) % len(self.pickable)
        elif name == "down":
            if i // self.COLS == (len(at) - 1) // self.COLS:            # off the bottom: the next bay
                self.sel = bays[(n + 1) % len(bays)][1][0]
            else:
                self.sel = at[min(len(at) - 1, i + self.COLS)]
        elif name == "up":
            self.sel = at[i - self.COLS] if i >= self.COLS else bays[(n - 1) % len(bays)][1][-1]
        else:
            return False
        return True

    def key(self, ev):
        if self.pickable and self.dark == "native" and not self.shell.buttons_only() and self._wall_key(ev.name):
            return True
        if ev.name in ("up", "down"):
            self.sel = max(0, min(len(self.pickable) - 1, self.sel + (1 if ev.name == "down" else -1)))
        elif ev.name in ("pageup", "pagedown"):
            self.sel = max(0, min(len(self.pickable) - 1, self.sel + (8 if ev.name == "pagedown" else -8)))
        elif ev.name == "enter" and self.pickable:
            self._launch(self.rows[self.pickable[self.sel]])
        elif ev.name == "f5":
            self._load()
        else:
            return False
        return True

    def mouse(self, kind, x, y, button=""):
        if kind != "down" or button != "left":
            return False
        for (bx0, by0, bx1, by1), p, opens in self._cards:
            if bx0 <= x <= bx1 and by0 <= y <= by1:
                if p == self.sel and opens:
                    self._launch(self.rows[self.pickable[p]])
                self.sel = p
                return True
        return False

    def wheel(self, steps, x, y):
        self.sel = max(0, min(len(self.pickable) - 1, self.sel - steps * 2))
        return True

    ABOUT = {"web": "The internet, as pages you turn.", "feeds": "Blogs and news you follow, unread first.",
             "tides": "Tides and the forecast for wherever you are.", "inbox": "Send links and files here from a phone.",
             "writer": "A quiet page and a word count.", "bench": "A serial monitor for the board on your desk.",
             "gallery": "Your pictures, dithered for the panel.", "timer": "Pomodoros, countdowns and alarms.",
             "shelf": "Lists of the things you own.", "clock": "The time, its zone, and who set it.",
             "stats": "The Pi's vital signs.",
             "speedtest": "How fast can the ink go? For science, and Doom.", "navigator": "Where you are, on a map that works offline.",
             "airwaves": "Who's on the air, and how good your signal is.", "sensors": "Damp, tilt and tremors.",
             "deadair": "Card duels in Port Signal, after midnight.", "sixthlight": "Dead Air's story. Mind the gull.",
             "doom": "Yes, that one. On e-paper.", "gameboo": "Game Boy and Super Nintendo, on paper.",
             "adventures": "Text adventures, played with frotz.", "settings": "Raspberry Pi OS's own settings.",
             "bluetooth": "Pair a keyboard, mouse or controller. No typing.",
             "network": "Join and manage Wi-Fi networks.", "updates": "What's new, getting it, and the way back.",
             "update": "Every package on the Pi, brought up to date."}

    def _about(self, row):
        label, kind, argv, ident = row
        key = argv if kind == "app" else ident
        return self.ABOUT.get(key) or {"x": "Opens in a window of its own.", "term": "Runs in a terminal window.",
                                       "install": f"Not installed. Enter fetches {ident} with apt."}.get(kind, "")

    def middle_of(self, p):
        """Where to click for the p-th thing, relative to the app's box, or None if it's on another page."""
        return next((((b[0] + b[2]) // 2, (b[1] + b[3]) // 2) for b, q, opens in self._cards if q == p and opens), None)

    def _wall(self, img, d, box, focused):
        """The parts bay: a card for everything, a heading at a time."""
        x0, y0, x1, y1 = box
        bays, n = self._bay()
        self._cards = []
        x = x0
        for i, (name, at) in enumerate(bays):
            short = {"RASPBERRY PI": "PI", "ADD PROGRAMS": "ADD"}.get(name, name)
            w = int(d.textlength(short, font=F12B)) + 14
            if i == n:
                deck.bar(d, (x, y0, x + w + 4, y0 + 14), ink=Wt, paper=B)
            d.text((x + 6, y0 + 1), short, font=F12B, fill=B if i == n else Wt)
            self._cards.append(((x - x0, 0, x + w - x0, 15), at[0], False))
            x += w + 5
        d.line((x0, y0 + 15, x1, y0 + 15), fill=Wt)
        top, foot = y0 + 21, y1 - 17
        cols = self.COLS = max(3, (x1 - x0) // 150)
        rows = max(1, (foot - top) // 54)
        gap = 5
        cw, ch = (x1 - x0 - gap * (cols - 1)) // cols, (foot - top - gap * (rows - 1)) // rows
        ch = min(ch, 60)
        at = bays[n][1]
        page = at.index(self.sel) // (cols * rows)
        pages = (len(at) - 1) // (cols * rows) + 1
        if pages > 1:
            d.text((x1, y0 + 1), f"{page + 1}/{pages}", font=F12B, fill=Wt, anchor="ra")
        for k, p in enumerate(at[page * cols * rows:(page + 1) * cols * rows]):
            label, kind, argv, ident = self.rows[self.pickable[p]]
            bx, by = x0 + (k % cols) * (cw + gap), top + (k // cols) * (ch + gap)
            b = (bx, by, bx + cw, by + ch)
            on = p == self.sel
            ink = B if on and focused else Wt
            c = 7
            d.polygon([(b[0], b[1]), (b[2] - c, b[1]), (b[2], b[1] + c), (b[2], b[3]), (b[0] + c, b[3]), (b[0], b[3] - c)],
                      fill=Wt if on and focused else B, outline=Wt)
            d.line((b[2] - c - 3, b[1] + 3, b[2] - 3, b[1] + c + 3), fill=ink)      # the notch, etched twice
            icon = argv if kind == "app" else "add" if kind == "install" else ident if ident in deck.GLYPHS else "window"
            iy = (b[1] + b[3] - 37) // 2
            deck.chip(d, b[0] + 4, iy, icon, ink, 2)
            name = label.lstrip("+ ").split(" (")[0]
            words = gfx.wrap(name, cw - 52)[:2]
            ty = (b[1] + b[3] - 13 * len(words)) // 2 + 1
            for i, t in enumerate(words):
                d.text((b[0] + 47, ty + 13 * i), gfx.fit_text(d, t, F12B, cw - 50), font=F12B, fill=ink)
            self._cards.append(((b[0] - x0, b[1] - y0, b[2] - x0, b[3] - y0), p, True))
        gfx.slashes(d, x0, foot + 6, 9, n=2, w=3, gap=3, ink=Wt)
        d.text((x0 + 26, foot + 4), self._about(self.rows[self.pickable[self.sel]])[: (x1 - x0 - 26) // CELL_W], font=F12, fill=Wt)

    def draw(self, img, d, box, focused):
        if self.dark == "native" and self.pickable:
            return self._wall(img, d, box, focused)
        x0, y0, x1, y1 = box
        rows = max(1, (y1 - y0) // 14)
        cur = self.pickable[self.sel] if self.pickable else 0
        if cur < self.top + 1:
            self.top = max(0, cur - 1)
        elif cur >= self.top + rows:
            self.top = cur - rows + 1
        self._cards = []
        size = (F12, F12B, 6, 14)
        for i, (label, kind, _, _) in enumerate(self.rows[self.top:self.top + rows]):
            y, idx = y0 + i * 14, self.top + i
            if kind == "head":
                deck.heading(d, x0, y + 1, x1, label)
            elif kind == "note":
                d.text((x0 + 11, y), label[:(x1 - x0 - 9) // CELL_W], font=F12, fill=B)
            else:
                tag = {"x": "window", "term": "text", "install": "apt", "app": ""}[kind]
                deck.row(img, d, x0, y, x1, label, tag, False, idx == cur, focused, size)
                self._cards.append(((0, y - y0, x1 - x0, y - y0 + 13), self.pickable.index(idx), True))


def _settings(shell):
    cmd = settings_command()
    if not cmd:
        raise RuntimeError("raspi-config isn't installed")
    return TerminalApp(shell, command=cmd, title="settings", kind="settings")


APP_TYPES = {"deadair": DeadAirApp, "sixthlight": SixthLightApp, "clock": ClockApp, "web": WebApp, "feeds": FeedsApp,
             "tides": TidesApp, "inbox": InboxApp, "writer": WriterApp, "airwaves": AirwavesApp, "bluetooth": BluetoothApp,
             "navigator": NavigatorApp, "sensors": SensorsApp, "speedtest": SpeedTestApp, "doom": DoomApp, "gameboo": GameBooApp,
             "bench": BenchApp, "adventures": AdventuresApp, "gallery": GalleryApp, "timer": TimerApp,
             "shelf": ShelfApp, "terminal": TerminalApp, "notes": NotesApp, "stats": StatsApp, "files": FilesApp,
             "reader": ReaderApp, "ghostie": GhostieApp, "apps": AppsApp, "settings": _settings, "checkup": CheckupApp,
             "updates": UpdatesApp}
