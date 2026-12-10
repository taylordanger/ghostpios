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
import termios
import threading
import time

from . import gfx
from .gfx import B, CELL_H, CELL_W, CURSOR, F12, F12B, F14B, Wt, ghost_pose, segments, sprite, wrap
from .sysinfo import human

log = logging.getLogger("ghostink.apps")

NOTES_PATH = os.path.expanduser("~/.local/share/ghostink/notes.txt")
BOOKS_DIR = os.path.expanduser("~/books")


class App:
    title = "app"
    kind = "app"
    finished = False
    esc_closes = True          # Esc = back. Terminals and GUI programs keep Esc for themselves.

    def __init__(self, shell):
        self.shell = shell

    def draw(self, img, d, box, focused):
        pass

    def key(self, ev):
        return False

    def mouse(self, kind, x, y, button=""):
        return False

    def wheel(self, steps, x, y):
        return False

    def tick(self, now):
        return False

    def close(self):
        pass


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


class ReaderApp(App):
    """Paged text reader. Space / PgDn / right: next page. PgUp / left: back."""
    title = "reader"
    kind = "reader"

    last_page = {}            # path -> page, so Esc and coming back doesn't lose your place

    def __init__(self, shell, path=None):
        super().__init__(shell)
        self.path = path or self._default()
        self.text = self._read(self.path)
        self.page = self.last_page.get(self.path, 0)
        self.pages = [[]]
        self.layout_for = None
        self.spread = False       # two-page spread across two panels: turn two at a time

    @staticmethod
    def _default():
        if os.path.isdir(BOOKS_DIR):
            for n in sorted(os.listdir(BOOKS_DIR)):
                if n.lower().endswith((".txt", ".md")):
                    return os.path.join(BOOKS_DIR, n)
        return None

    @staticmethod
    def _read(path):
        if not path:
            return ("Nothing to read yet.\n\nPut .txt files in ~/books, or open one from Files.")
        if not path.lower().endswith(TEXT_EXT):
            return f"{os.path.basename(path)}\n\nI can only read plain text files for now."
        try:
            with open(path, "rb") as fh:
                raw = fh.read(2_000_000)
        except OSError as exc:
            return f"Couldn't open {path}:\n{exc}"
        if b"\0" in raw[:4096]:
            return f"{os.path.basename(path)} looks like a binary file."
        return raw.decode("utf-8", "replace").replace("\r\n", "\n").replace("\t", "    ")

    def name(self):
        return os.path.basename(self.path) if self.path else "reader"

    def close(self):
        self.last_page[self.path] = self.page

    def _turn(self, n):
        last = len(self.pages) - 1
        if self.spread:
            last -= last % 2                  # left page of the last spread
        self.page = max(0, min(last, self.page + n * (2 if self.spread else 1)))

    def key(self, ev):
        if ev.name in ("space", "pagedown", "right", "down", "enter"):
            self._turn(1)
        elif ev.name in ("pageup", "left", "up", "backspace"):
            self._turn(-1)
        elif ev.name == "home":
            self.page = 0
        elif ev.name == "end":
            self.page = len(self.pages) - 1
        else:
            return False
        return True

    def mouse(self, kind, x, y, button=""):
        if kind != "down" or button != "left" or not self.layout_for:
            return False
        self._turn(1 if x > self.layout_for[0] // 2 else -1)    # right half: next page
        return True

    def wheel(self, steps, x, y):
        self._turn(-steps)
        return True

    def _layout(self, w, h, footer=14):
        if self.layout_for != (w, h):
            lines = wrap(self.text, w)
            per = max(1, (h - footer) // 13)
            self.pages = [lines[i:i + per] for i in range(0, len(lines), per)] or [[]]
            self.page = min(self.page, len(self.pages) - 1)
            self.layout_for = (w, h)

    def draw_book_page(self, img, d, size, n, side):
        """One page of a two-page spread, filling a whole panel like a printed page."""
        W, H = size
        gfx.rpg_box(d, (4, 4, W - 6, H - 6))
        x0, y0, x1, y1 = 18, 22, W - 20, H - 26
        self._layout(x1 - x0, y1 - y0, footer=0)
        title = os.path.splitext(self.name())[0]
        if side == "left":
            d.text((x0, 9), title[: (x1 - x0) // 6], font=F12B, fill=B)
        else:
            d.text((x1, 9), "esc: close book", font=F12, fill=B, anchor="ra")
        if n < len(self.pages):
            for i, ln in enumerate(self.pages[n]):
                d.text((x0, y0 + i * 13), ln, font=F12, fill=B)
            d.text(((x0 + x1) // 2, H - 22), f"- {n + 1} -", font=F12B, fill=B, anchor="ma")
        else:
            gfx.big_text(img, ((x0 + x1) // 2, (y0 + y1) // 2 - 18), "THE END", scale=2)
        if side == "left" and len(self.pages) > 2:
            segments(d, x0, H - 18, 20, round(20 * min(1, (n + 2) / len(self.pages))), w=4, h=5)

    def draw(self, img, d, box, focused):
        x0, y0, x1, y1 = box
        self._layout(x1 - x0, y1 - y0)
        for i, ln in enumerate(self.pages[self.page]):
            d.text((x0, y0 + i * 13), ln, font=F12, fill=B)
        n = len(self.pages)
        d.text((x1, y1 - 12), f"{self.page + 1}/{n}", font=F12B, fill=B, anchor="ra")
        if n > 1:
            segments(d, x0, y1 - 9, min(20, n), round(min(20, n) * (self.page + 1) / n), w=4, h=5)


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
    title = "ghostie"
    kind = "ghostie"

    def __init__(self, shell):
        super().__init__(shell)
        self.i = 0
        self.mood = "happy"

    def key(self, ev):
        if ev.name in ("enter", "space", "right"):
            self.i = (self.i + 1) % len(LINES)
            self.mood = "spooked" if self.i % 3 == 0 else "happy"
            return True
        return False

    def mouse(self, kind, x, y, button=""):
        if kind == "down":
            self.i = (self.i + 1) % len(LINES)
            self.mood = "spooked" if self.i % 3 == 0 else "happy"
            return True
        return False

    def draw(self, img, d, box, focused):
        from .gfx import dialogue
        x0, y0, x1, y1 = box
        gx = (x0 + x1) // 2 - 24
        sprite(img, ghost_pose(self.mood), gx, y0 + 6, scale=3)
        bw = min(x1 - x0 - 4, 200)
        bx = (x0 + x1) // 2 - bw // 2
        dialogue(img, d, (bx, y0 + 80, bx + bw, y0 + 136), "GHOSTIE", LINES[self.i])
        d.text(((x0 + x1) // 2, y0 + 148), "enter: next", font=F12, fill=B, anchor="ma")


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
           ("mousepad", "Mousepad (text editor)"), ("galculator", "Calculator"),
           ("pcmanfm", "PCManFM (file manager)"), ("htop", "htop (task manager)")]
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
        rows = [("RASPBERRY PI", "head", None, None)]
        rows += [(label, kind, argv, ident) for label, kind, argv, ident in pi_tools()]
        progs = desktop_programs()
        rows.append(("PROGRAMS", "head", None, None))
        if progs:
            rows += progs
        else:
            rows.append(("None with windows yet. Add some below.", "note", None, None))
        have = {p[3] for p in progs}
        missing = [(pkg, label) for pkg, label in STARTER
                   if pkg not in have and not shutil.which(pkg) and not shutil.which(pkg + "-browser")]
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
        if kind == "x":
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
            tag = {"x": "window", "term": "text", "install": "apt"}[kind]
            d.text((x1, y), tag, font=F12, fill=ink, anchor="ra")


def _settings(shell):
    cmd = settings_command()
    if not cmd:
        raise RuntimeError("raspi-config isn't installed")
    return TerminalApp(shell, command=cmd, title="settings", kind="settings")


APP_TYPES = {"terminal": TerminalApp, "notes": NotesApp, "stats": StatsApp, "files": FilesApp,
             "reader": ReaderApp, "ghostie": GhostieApp, "apps": AppsApp, "settings": _settings}
