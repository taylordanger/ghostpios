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

from .gfx import B, CELL_H, CELL_W, CURSOR, F12, F12B, F14B, Wt, segments, sprite
from .sysinfo import human

log = logging.getLogger("ghostink.apps")

NOTES_PATH = os.path.expanduser("~/.local/share/ghostink/notes.txt")
BOOKS_DIR = os.path.expanduser("~/books")


from .appbase import App  # noqa: E402  (kept here: other modules import it from apps)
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
        self._spawn()

    def _spawn(self):
        env = dict(os.environ, TERM=_term_name(), COLUMNS=str(self.cols), LINES=str(self.rows))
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


# --- notes ----------------------------------------------------------------
class NotesApp(App):
    """A small text editor that saves as you type. Lines starting with
    [ ] or [x] draw as checkboxes; alt+x toggles one."""
    title = "notes"
    kind = "notes"

    def __init__(self, shell):
        super().__init__(shell)
        try:
            with open(NOTES_PATH, encoding="utf-8") as fh:
                self.lines = fh.read().split("\n")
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
            with open(NOTES_PATH, encoding="utf-8") as fh:
                return [ln[4:].rstrip("\n") for ln in fh if ln.startswith("[ ] ")]
        except OSError:
            return []

    def _save(self):
        os.makedirs(os.path.dirname(NOTES_PATH), exist_ok=True)
        tmp = NOTES_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write("\n".join(self.lines))
        os.replace(tmp, NOTES_PATH)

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

    def __init__(self, shell):
        super().__init__(shell)
        self.last = 0

    def tick(self, now):
        if now - self.last >= 10:
            self.last = now
            return True
        return False

    def draw(self, img, d, box, focused):
        x0, y0, x1, y1 = box
        info = self.shell.info
        used, total = info.mem
        dused, dtotal = info.disk
        temp = info.temp
        rows = [("CPU", f"{info.cpu * 100:.0f}%", info.cpu),
                ("MEM", f"{human(used)}/{human(total)}", used / total),
                ("TEMP", f"{temp:.0f}°C" if temp is not None else "n/a", (temp or 0) / 85),
                ("DISK", f"{human(dused)}/{human(dtotal)}", dused / dtotal)]
        y = y0
        n = max(4, (x1 - x0 + 1) // 6)
        for name, val, frac in rows:
            d.text((x0, y), name, font=F12B, fill=B)
            d.text((x1, y), val, font=F12, fill=B, anchor="ra")
            y += 14
            segments(d, x0, y, n, max(1, round(min(1, frac) * n)), w=5, h=7)
            y += 14
        m = self.shell.mirror
        y += 2
        d.text((x0, y), "REFRESHES", font=F12B, fill=B)
        d.text((x1, y), f"{m.stats['partial']} / {m.stats['full']}" if m else "-", font=F12, fill=B, anchor="ra")
        y += 15
        d.text((x0, y), "UP", font=F12B, fill=B)
        d.text((x1, y), info.uptime(), font=F12, fill=B, anchor="ra")
        y += 15
        d.text((x0, y), "IP", font=F12B, fill=B)
        d.text((x1, y), info.ip or "offline", font=F12, fill=B, anchor="ra")


# --- files and reader ---------------------------------------------------------
class FilesApp(App):
    title = "files"
    kind = "files"

    def __init__(self, shell):
        super().__init__(shell)
        self.cwd = os.path.expanduser("~")
        self.sel = 0
        self.top = 0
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
        if kind != "down" or button != "left" or y < 16:
            return False
        idx = self.top + (y - 16) // 14
        if idx >= len(self.entries):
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
        x0, y0, x1, y1 = box
        path = self.cwd.replace(os.path.expanduser("~"), "~", 1)
        d.text((x0, y0), path[-((x1 - x0) // CELL_W):], font=F12B, fill=B)
        rows = max(1, (y1 - y0 - 16) // 14)
        if self.sel < self.top:
            self.top = self.sel
        elif self.sel >= self.top + rows:
            self.top = self.sel - rows + 1
        for i, name in enumerate(self.entries[self.top:self.top + rows]):
            y = y0 + 16 + i * 14
            idx = self.top + i
            if idx == self.sel:
                d.rectangle([x0 - 2, y - 1, x1 + 2, y + 12], fill=B if focused else Wt, outline=B)
                sprite(img, CURSOR, x0, y + 3, scale=1, invert=focused)
            d.text((x0 + 9, y), name[:(x1 - x0 - 9) // CELL_W], font=F12, fill=Wt if (idx == self.sel and focused) else B)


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
        cols = max(1, min(self._cols, n))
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
        x0, y0, x1, y1 = box
        st = self.pet.state
        mood = self._face()
        self._shown = (mood, self.shell.ghost_frame)
        draw_ghost(img, self.shell.sprites, mood, x0 + 10, y0 + 4, scale=3, n=self.shell.ghost_frame)
        tx = x0 + 84
        d.text((tx, y0 + 1), st.name.upper(), font=F12B, fill=B)
        d.text((tx + int(d.textlength(st.name.upper(), font=F12B)) + 8, y0 + 1), mood, font=F12, fill=B)
        age = self.pet.age_days()
        d.text((tx, y0 + 14), f"haunting for {age} day{'s' if age != 1 else ''}", font=F12, fill=B)
        self._meters(img, d, tx, y0 + 30, x1)
        top = y0 + 72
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
        cols = len(items) if width >= 60 * len(items) else 2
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
    url = getattr(getattr(_shell_cfg, "cfg", None), "update_url", "") or UPDATE_URL
    if shutil.which("curl") and os.path.exists("/opt/ghostink"):
        tools.append(("Update ghostpios", "term", _pause(
            "set -e; cd /tmp; rm -rf ghostpios-update; mkdir ghostpios-update; cd ghostpios-update; "
            f"echo 'Fetching {url}'; curl -fsSL '{url}' | tar xz --strip-components=1; "
            "mode=$(sed -n 's/^mode *= *//p' /boot/firmware/ghostink.txt 2>/dev/null | tail -n1); "
            + " ".join(_sudo(["bash", "install.sh"])) + " --${mode:-shell}; "
            "echo; echo 'Updated. The shell restarts when this window closes.'; "
            "touch /tmp/ghostink-restart"), "update-ghostpios"))
    if shutil.which("apt-get"):
        tools.append(("Update everything", "term",
                      _pause(" ".join(_sudo(["apt-get", "update"])) + " && " +
                             " ".join(_sudo(["apt-get", "-y", "full-upgrade"]))), "update"))
    return tools


UPDATE_URL = "https://github.com/taylordanger/ghostpios/archive/refs/heads/main.tar.gz"
_shell_cfg = None   # set by AppsApp so pi_tools() can see the config

# Programs worth having on a Pi, installable from the Apps list. (package, label)
STARTER = [("thonny", "Thonny (Python IDE)"), ("chromium", "Chromium (web)"),
           ("netsurf-gtk", "NetSurf (light web browser)"), ("w3m", "w3m (text web browser)"),
           ("lynx", "Lynx (text web browser)"), ("mousepad", "Mousepad (text editor)"),
           ("galculator", "Calculator"), ("pcmanfm", "PCManFM (file manager)"), ("htop", "htop (task manager)"),
           ("frotz", "frotz (plays Adventures)")]
# The shell's own apps beyond the desktop icons, at the top of Apps.
BUILT_IN = [("web", "Web"), ("feeds", "Feeds"), ("tides", "Tides & weather"), ("inbox", "Send to Ghostie"),
            ("writer", "Writer"), ("bench", "Bench (serial monitor)"), ("gallery", "Gallery"), ("timer", "Timer"),
            ("shelf", "Shelf"), ("clock", "Time & date"), ("stats", "Stats")]
# Games get their own heading, after the Pi's tools (as in the Dead Air handoff's launcher patch).
# The field kit: what the Pi can hear, feel and find.
FIELD = [("navigator", "Navigator (GPS)"), ("airwaves", "Airwaves (Wi-Fi tools)"), ("sensors", "Sensors & level")]
GAMES = [("deadair", "Dead Air Trading Club"), ("sixthlight", "The Sixth Light"), ("adventures", "Adventures")]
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

    def __init__(self, shell):
        super().__init__(shell)
        global _shell_cfg
        _shell_cfg = shell
        self.sel = 0
        self.top = 0
        self._load()

    def _load(self):
        rows = [("GHOSTPIOS", "head", None, None)]
        rows += [(label, "app", kind, None) for kind, label in BUILT_IN]
        rows.append(("FIELD KIT", "head", None, None))
        rows += [(label, "app", kind, None) for kind, label in FIELD]
        rows.append(("RASPBERRY PI", "head", None, None))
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

    def key(self, ev):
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
        idx = self.top + y // 14
        if idx in self.pickable:
            p = self.pickable.index(idx)
            if p == self.sel:
                self._launch(self.rows[idx])
            self.sel = p
            return True
        return False

    def wheel(self, steps, x, y):
        self.sel = max(0, min(len(self.pickable) - 1, self.sel - steps * 2))
        return True

    def draw(self, img, d, box, focused):
        x0, y0, x1, y1 = box
        rows = max(1, (y1 - y0) // 14)
        cur = self.pickable[self.sel] if self.pickable else 0
        if cur < self.top + 1:
            self.top = max(0, cur - 1)
        elif cur >= self.top + rows:
            self.top = cur - rows + 1
        for i, (label, kind, _, _) in enumerate(self.rows[self.top:self.top + rows]):
            y = y0 + i * 14
            idx = self.top + i
            if kind == "head":
                d.text((x0, y + 1), label, font=F12B, fill=B)
                tw = int(d.textlength(label, font=F12B))
                d.line([x0 + tw + 4, y + 7, x1, y + 7], fill=B)
                continue
            if kind == "note":
                d.text((x0 + 9, y), label[:(x1 - x0 - 9) // CELL_W], font=F12, fill=B)
                continue
            sel = idx == cur
            if sel:
                d.rectangle([x0 - 2, y - 1, x1 + 2, y + 12], fill=B if focused else Wt, outline=B)
                sprite(img, CURSOR, x0, y + 3, scale=1, invert=focused)
            ink = Wt if (sel and focused) else B
            d.text((x0 + 9, y), label[:(x1 - x0 - 40) // CELL_W], font=F12, fill=ink)
            tag = {"x": "window", "term": "text", "install": "apt", "app": ""}[kind]
            d.text((x1, y), tag, font=F12, fill=ink, anchor="ra")


def _settings(shell):
    cmd = settings_command()
    if not cmd:
        raise RuntimeError("raspi-config isn't installed")
    return TerminalApp(shell, command=cmd, title="settings", kind="settings")


APP_TYPES = {"deadair": DeadAirApp, "sixthlight": SixthLightApp, "clock": ClockApp, "web": WebApp, "feeds": FeedsApp,
             "tides": TidesApp, "inbox": InboxApp, "writer": WriterApp, "airwaves": AirwavesApp,
             "navigator": NavigatorApp, "sensors": SensorsApp,
             "bench": BenchApp, "adventures": AdventuresApp, "gallery": GalleryApp, "timer": TimerApp,
             "shelf": ShelfApp, "terminal": TerminalApp, "notes": NotesApp, "stats": StatsApp, "files": FilesApp,
             "reader": ReaderApp, "ghostie": GhostieApp, "apps": AppsApp, "settings": _settings}
