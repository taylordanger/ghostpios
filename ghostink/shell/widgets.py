"""Bits the shell's apps share: a scrolling list, a one-line text box, a
little form, and fetching from the web in the background."""

import json
import threading
import urllib.request

from . import deck
from .gfx import B, CELL_W, F12, F12B, Wt

ROW_H = 14
UA = "ghostpios (https://github.com/taylordanger/ghostpios)"


class ListView:
    """A list you move through with the arrows or the mouse. rows are
    (left, right, bold) tuples."""

    def __init__(self, app=None):
        self.app = app                  # whose host (deck.HOSTS) may take the empty side
        self.sel = 0
        self.top = 0
        self._rows = 1
        self._y0 = 0
        self._h = ROW_H

    def key(self, name, count):
        if count == 0:
            return name in ("up", "down", "pageup", "pagedown", "home", "end")
        step = {"up": -1, "down": 1, "pageup": -self._rows, "pagedown": self._rows}.get(name)
        if step is not None:
            self.sel = max(0, min(count - 1, self.sel + step))
        elif name == "home":
            self.sel = 0
        elif name == "end":
            self.sel = count - 1
        else:
            return False
        return True

    def click(self, y):
        """Row index under y (relative to the app's box), or None."""
        i = self.top + (y - self._y0) // self._h
        return i if y >= self._y0 else None

    def y_of(self, i):
        """The middle of a row, relative to the app's box (the other way about from click)."""
        return self._y0 + (i - self.top) * self._h + self._h // 2

    def wheel(self, steps, count):
        self.sel = max(0, min(max(0, count - 1), self.sel - steps * 2))

    def draw(self, img, d, box, title, rows, focused, empty=(), y_off=0):
        if self.app is not None:
            box = deck.room(self.app, box, max((len(r[0]) + len(r[1]) + 2 for r in rows), default=0) * CELL_W + 24)
        x0, y0, x1, y1 = box
        top_y = y0 + y_off
        if title:
            deck.heading(d, x0, top_y, x1, title)
            top_y += 17
        size = deck.type_size(d, (x0, top_y, x1, y1), rows)
        self._h = size[3]
        self._y0 = top_y - y0
        self._rows = max(1, (y1 - top_y + 2) // self._h)
        if not rows:
            if max((len(ln) for ln in empty), default=0) * CELL_W > x1 - x0:       # set for a wider screen
                paras = "\n".join(empty).split("\n\n")
                empty = [t for p in paras for t in wrap(p.replace("\n", " "), (x1 - x0) // CELL_W) + [""]]
            for i, ln in enumerate(empty[: max(0, (y1 - top_y - 2) // ROW_H)]):
                d.text((x0, top_y + 4 + i * ROW_H), ln, font=F12, fill=B)
            return
        self.sel = max(0, min(self.sel, len(rows) - 1))
        if self.sel < self.top:
            self.top = self.sel
        elif self.sel >= self.top + self._rows:
            self.top = self.sel - self._rows + 1
        self.top = max(0, min(self.top, max(0, len(rows) - self._rows)))
        for i, (left, right, bold) in enumerate(rows[self.top:self.top + self._rows]):
            deck.row(img, d, x0, top_y + i * self._h, x1, left, right, bold, self.top + i == self.sel, focused, size)
        if len(rows) > self._rows:                      # a thin scroll mark on the right
            h = y1 - top_y
            a = top_y + h * self.top // len(rows)
            b = top_y + h * min(len(rows), self.top + self._rows) // len(rows)
            d.line([x1 + 5, a, x1 + 5, max(a + 2, b)], fill=B)


class LineInput:
    """A one-line text box: type, backspace, ctrl+U clears."""

    def __init__(self, label="", text=""):
        self.label = label
        self.text = text

    def key(self, ev):
        if ev.name == "backspace":
            self.text = self.text[:-1]
        elif ev.ctrl and ev.name == "u":
            self.text = ""
        elif ev.char is not None and not ev.ctrl and not ev.alt and ev.name not in ("enter", "tab", "esc"):
            self.text += ev.char
        else:
            return False
        return True

    def draw(self, d, box, tip=""):
        """box: (x0, y0, x1, _). Draws the label tag, the tip on the right and the
        field under them; takes 32 px."""
        x0, y0, x1, _ = box
        d.rectangle([x0 - 4, y0 - 4, x1 + 4, y0 + 34], fill=Wt)
        d.rectangle([x0 - 2, y0 - 2, x1 + 2, y0 + 32], outline=B)
        lw = int(d.textlength(self.label, font=F12B))
        d.rectangle([x0 - 2, y0 - 2, x0 + 8 + lw, y0 + 13], fill=B)
        d.text((x0 + 3, y0), self.label, font=F12B, fill=Wt)
        if tip:
            d.text((x1 - 2, y0), tip[: max(0, (x1 - x0 - lw - 20) // CELL_W)], font=F12, fill=B, anchor="ra")
        room = max(4, (x1 - x0 - 12) // CELL_W)
        d.rectangle([x0 + 2, y0 + 16, x1 - 2, y0 + 29], outline=B)
        d.text((x0 + 5, y0 + 17), (self.text + "_")[-room:], font=F12, fill=B)


class Form:
    """A few LineInputs one after another; Enter moves on, the last Enter is done."""

    def __init__(self, title, fields, values=None):
        self.title = title
        self.fields = fields
        self.values = dict(values or {})
        self.i = 0
        self.box = LineInput(fields[0], self.values.get(fields[0], ""))
        self.done = False
        self.cancelled = False

    def key(self, ev):
        if ev.name == "esc":
            self.cancelled = True
        elif ev.name in ("enter", "tab"):
            self.values[self.fields[self.i]] = self.box.text.strip()
            self.i += 1
            if self.i >= len(self.fields):
                self.done = True
            else:
                f = self.fields[self.i]
                self.box = LineInput(f, self.values.get(f, ""))
        else:
            return self.box.key(ev)
        return True

    def draw(self, d, box):
        x0, y0, x1, y1 = box
        d.rectangle([x0 - 4, y0 - 4, x1 + 4, y0 + 52], fill=Wt)
        d.text((x0, y0), f"{self.title}  ({self.i + 1}/{len(self.fields)})", font=F12B, fill=B)
        self.box.draw(d, (x0, y0 + 18, x1, 0), "enter: next  esc: cancel")


class Fetcher:
    """Runs fetches off the shell's thread; results are collected with take()."""

    def __init__(self):
        self.lock = threading.Lock()
        self.done = []
        self.busy = 0

    def run(self, key, fn, *args):
        def work():
            try:
                res = (key, fn(*args), None)
            except Exception as exc:  # noqa: BLE001  network trouble of every kind
                res = (key, None, exc)
            with self.lock:
                self.done.append(res)
                self.busy -= 1
        with self.lock:
            self.busy += 1
        threading.Thread(target=work, daemon=True).start()

    def take(self):
        with self.lock:
            out, self.done = self.done, []
        return out


def get(url, headers=None, timeout=20, limit=5_000_000):
    req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(limit)


def get_json(url, headers=None, timeout=20):
    return json.loads(get(url, {"Accept": "application/json", **(headers or {})}, timeout).decode("utf-8", "replace"))


def wrap(text, cols):
    """Plain word wrap for short bits of text (forecasts, summaries)."""
    out = []
    for para in str(text).split("\n"):
        line = ""
        for word in para.split():
            while len(word) > cols:
                if line:
                    out.append(line)
                    line = ""
                out.append(word[:cols])
                word = word[cols:]
            if not line:
                line = word
            elif len(line) + 1 + len(word) <= cols:
                line += " " + word
            else:
                out.append(line)
                line = word
        out.append(line)
    return out
