"""The Reader: a library of your books, chapters, contents, bookmarks.

Your place in a book is a position in its text, (chapter, paragraph, letter),
not a page number. Pages are worked out for whatever size the book is shown
at: a window, a whole panel, or two panels as an open book (even two panels
of different sizes). Positions and bookmarks are kept in
~/.local/share/ghostink/reader.json.

Keys in a book: space / → / ↓ next page, ← / ↑ back, [ ] chapter,
t contents, b bookmark this page, m bookmarks, Esc library.
"""

import bisect
import json
import logging
import os
import time

from . import books as bookmod
from . import gfx
from .appbase import App
from .gfx import B, CELL_W, CURSOR, F12, F12B, Wt, segments, sprite

log = logging.getLogger("ghostink.reader")

BOOKS_DIR = os.path.expanduser("~/books")
STATE_PATH = os.path.expanduser("~/.local/share/ghostink/reader.json")
LINE_H = 13
SAVE_EVERY_S = 5


def wrap_offsets(text, cols, indent=0):
    """[(line, offset of its first letter in text)], words kept whole where they fit."""
    out = []
    base = 0
    for seg in text.split("\n"):
        first = True
        i, n = 0, len(seg)
        while i < n or first:
            pad = indent if (first and not out and indent) else 0
            room = max(1, cols - pad)
            while i < n and seg[i] == " ":
                i += 1
            if i >= n:
                if first:
                    out.append(("", base + i))
                break
            end = min(n, i + room)
            if end < n and seg[end] != " ":
                cut = seg.rfind(" ", i, end)
                if cut > i:
                    end = cut
            out.append((" " * pad + seg[i:end].rstrip(), base + i))
            i = end
            first = False
        base += len(seg) + 1
    return out


class Layout:
    """A book cut into pages for one text area size."""

    def __init__(self, book, cols, rows):
        self.cols, self.rows = cols, rows
        lines = []                       # (text, bold, pos)
        for c, ch in enumerate(book.chapters):
            if lines:
                lines.append(None)       # chapter break: new page
            for b, (kind, text) in enumerate(ch.blocks):
                if kind == "h":
                    if lines and lines[-1] is not None and lines[-1][0] != "":
                        lines.append(("", False, (c, b, 0)))
                    for ln, off in wrap_offsets(text, cols):
                        lines.append((ln, True, (c, b, off)))
                    lines.append(("", False, (c, b, len(text))))
                elif kind == "hr":
                    lines.append(("*   *   *".center(cols).rstrip(), False, (c, b, 0)))
                elif kind == "pre":
                    for seg_ln, off in _hard_lines(text, cols):
                        lines.append((seg_ln, False, (c, b, off)))
                else:
                    for ln, off in wrap_offsets(text, cols, indent=2):
                        lines.append((ln, False, (c, b, off)))
        self.pages = []
        page = []
        for item in lines:
            if item is None or len(page) >= rows:
                if page:
                    self.pages.append(page)
                page = []
                if item is None:
                    continue
            if not page and item[0] == "":
                continue                 # no blank line at the top of a page
            page.append(item)
        if page:
            self.pages.append(page)
        if not self.pages:
            self.pages = [[("", False, (0, 0, 0))]]
        self.starts = [p[0][2] for p in self.pages]

    def page_for(self, pos):
        return max(0, bisect.bisect_right(self.starts, tuple(pos)) - 1)


def _hard_lines(text, cols):
    off = 0
    for raw in text.split("\n"):
        if not raw:
            yield "", off
        for i in range(0, len(raw), cols):
            yield raw[i:i + cols], off + i
        off += len(raw) + 1


def load_state():
    try:
        with open(STATE_PATH, encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict):
            data.setdefault("books", {})
            return data
    except (OSError, ValueError):
        pass
    return {"books": {}}


def save_state(state):
    try:
        os.makedirs(os.path.dirname(STATE_PATH), exist_ok=True)
        tmp = STATE_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(state, fh)
        os.replace(tmp, STATE_PATH)
    except OSError as exc:
        log.warning("couldn't save reading positions: %s", exc)


_INFO = {}


def _info(path):
    try:
        key = (path, os.path.getmtime(path))
    except OSError:
        return bookmod._pretty(path), ""
    if key not in _INFO:
        _INFO[key] = bookmod.info(path)
    return _INFO[key]


class ReaderApp(App):
    title = "reader"
    kind = "reader"
    named = True                # the window title shows the book's name

    def can_spread(self):
        return self.view == "book"

    def __init__(self, shell, path=None):
        super().__init__(shell)
        self.state = load_state()
        self.view = "library"
        self.book = None
        self.path = None
        self.pos = (0, 0, 0)
        self.layouts = {}
        self.spread = False         # open across two panels (the shell sets this)
        self.sel = 0
        self.top = 0
        self.saved_at = 0
        self.last_page = 0          # page index in the most recent layout (for the page count)
        self._scan()
        if path:
            self.open(path)
        else:
            last = self.state.get("last")
            if last in self.entries:
                self.sel = self.entries.index(last)

    # -- library -------------------------------------------------------------------
    def _scan(self):
        found = []
        if os.path.isdir(BOOKS_DIR):
            for name in os.listdir(BOOKS_DIR):
                if name.lower().endswith(bookmod.BOOK_EXT) and not name.startswith("."):
                    found.append(os.path.join(BOOKS_DIR, name))
        books = self.state["books"]
        found.sort(key=lambda p: (-books.get(p, {}).get("opened", 0), _info(p)[0].lower()))
        self.entries = found

    def open(self, path):
        self.book = bookmod.load(path)
        self.path = path
        self.layouts = {}
        rec = self.state["books"].get(path, {})
        self.pos = tuple(rec.get("pos", (0, 0, 0)))
        if self.pos[0] >= len(self.book.chapters):
            self.pos = (0, 0, 0)
        self._total()
        self.view = "book"
        self._save(force=True)

    def _total(self):
        self.cum = {}
        n = 0
        for c, ch in enumerate(self.book.chapters):
            for b, (_, text) in enumerate(ch.blocks):
                self.cum[(c, b)] = n
                n += len(text) + 1
        self.total = max(1, n)

    def progress(self, pos=None):
        c, b, o = pos or self.pos
        return min(1.0, (self.cum.get((c, b), 0) + o) / self.total)

    def _save(self, force=False):
        if not self.book or self.book.error:
            return
        now = time.time()
        rec = self.state["books"].setdefault(self.path, {})
        rec.update(pos=list(self.pos), progress=round(self.progress(), 4), opened=now)
        self.state["last"] = self.path
        if force or now - self.saved_at > SAVE_EVERY_S:
            self.saved_at = now
            save_state(self.state)

    @property
    def marks(self):
        if not self.path:
            return []
        return self.state["books"].setdefault(self.path, {}).setdefault("marks", [])

    @property
    def esc_closes(self):
        return self.view == "library"         # elsewhere Esc goes back a step

    def hint(self):
        return {"library": "enter: read  esc: close", "book": "t contents  b mark  esc library",
                "toc": "enter: go  esc: back", "marks": "enter: go  d: delete  esc: back"}[self.view]

    def name(self):
        if self.view == "library" or not self.book:
            return "library"
        return self.book.title

    def close(self):
        self._save(force=True)

    # -- pages -----------------------------------------------------------------------
    def layout(self, w, h):
        key = (max(10, w // CELL_W), max(1, h // LINE_H))
        if key not in self.layouts:
            self.layouts[key] = Layout(self.book, *key)
        return self.layouts[key]

    @property
    def page(self):
        return self.last_page

    _last_layout = None         # the layout last drawn (the shared one, in an open book)

    @staticmethod
    def page_area(size):
        """Text area of a whole-panel book page."""
        return max(40, size[0] - 38), max(26, size[1] - 48)

    def _turn(self, n):
        """Next (n > 0) or previous page; two at a time when open across two panels."""
        lay = self._last_layout
        if lay is None:
            return
        i = lay.page_for(self.pos)
        k = i + n * (2 if self.spread else 1)
        if self.spread and k >= len(lay.starts):
            return                               # already showing the last spread
        self.pos = lay.starts[max(0, min(len(lay.starts) - 1, k))]
        self.last_page = lay.page_for(self.pos)
        self._save()
        if self.last_page > i:
            from ..club import earn
            earn.event("reader")                 # Dead Air: Signal for reading, and cards between the pages

    def motion(self, name):
        """A quick lean and back turns the page."""
        if name.startswith("tilt") and self.view == "book" and self._last_layout is not None:
            self._turn(1 if name == "tilt-right" else -1)
            return True
        return False

    def _chapter_jump(self, d):
        c = max(0, min(len(self.book.chapters) - 1, self.pos[0] + d))
        self.pos = (c, 0, 0)
        self._save()

    def _page_marked(self, lay, i):
        a = lay.starts[i]
        b = lay.starts[i + 1] if i + 1 < len(lay.starts) else (10 ** 9, 0, 0)
        return any(a <= tuple(m[:3]) < b for m in self.marks)

    def _toggle_mark(self):
        lay = self._last_layout
        if lay is None:
            return
        i = lay.page_for(self.pos)
        a = lay.starts[i]
        b = lay.starts[i + 1] if i + 1 < len(lay.starts) else (10 ** 9, 0, 0)
        hits = [m for m in self.marks if a <= tuple(m[:3]) < b]
        if hits:
            for m in hits:
                self.marks.remove(m)
            self.shell.say(["Bookmark gone."], 4)
        else:
            snippet = " ".join(t.strip() for t, _, _ in lay.pages[i] if t.strip())[:40]
            self.marks.append(list(a) + [snippet])
            self.marks.sort(key=lambda m: m[:3])
            self.shell.say(["Page marked.", f"{len(self.marks)} bookmark{'s' if len(self.marks) != 1 else ''}",
                            "m lists them."], 4)
        self._save(force=True)

    # -- input -------------------------------------------------------------------------
    def key(self, ev):
        name = ev.name
        if self.view == "library":
            if name in ("up", "down"):
                self.sel = max(0, min(len(self.entries) - 1, self.sel + (1 if name == "down" else -1)))
            elif name in ("pageup", "pagedown"):
                self.sel = max(0, min(len(self.entries) - 1, self.sel + (8 if name == "pagedown" else -8)))
            elif name in ("enter", "right") and self.entries:
                self.open(self.entries[self.sel])
            elif name == "f5":
                self._scan()
            else:
                return False
            return True
        if self.view in ("toc", "marks"):
            items = self.book.toc if self.view == "toc" else self.marks
            if name in ("up", "down"):
                self.sel = max(0, min(len(items) - 1, self.sel + (1 if name == "down" else -1)))
            elif name in ("enter", "right") and items:
                it = items[self.sel]
                self.pos = (it[1], 0, 0) if self.view == "toc" else tuple(it[:3])
                self.view = "book"
                self._save()
            elif name in ("d", "delete") and self.view == "marks" and items:
                items.pop(self.sel)
                self.sel = max(0, min(self.sel, len(items) - 1))
                self._save(force=True)
            elif name in ("esc", "backspace", "left", "t", "m"):
                self.view = "book"
            else:
                return False
            return True
        # book
        if name in ("space", "pagedown", "right", "down", "enter"):
            self._turn(1)
        elif name in ("pageup", "left", "up", "backspace"):
            self._turn(-1)
        elif name == "home":
            self.pos = (0, 0, 0)
        elif name == "end" and self._last_layout:
            self.pos = self._last_layout.starts[-1]
        elif name == "]":
            self._chapter_jump(1)
        elif name == "[":
            self._chapter_jump(-1)
        elif name == "t":
            self.view = "toc"
            self.sel = max((i for i, (_, c) in enumerate(self.book.toc) if c <= self.pos[0]), default=0)
        elif name == "m":
            self.view, self.sel = "marks", 0
        elif name == "b":
            self._toggle_mark()
        elif name in ("esc", "l"):
            self._save(force=True)
            self.view = "library"
            self._scan()
            self.sel = self.entries.index(self.path) if self.path in self.entries else 0
        else:
            return False
        return True

    def mouse(self, kind, x, y, button=""):
        if kind != "down" or button != "left":
            return False
        if self.view == "book":
            w = getattr(self, "_box_w", 0)
            self._turn(1 if x > w // 2 else -1)
            return True
        rows_top = 16 if self.view != "library" else 16
        idx = self.top + (y - rows_top) // 14
        items = self.entries if self.view == "library" else (self.book.toc if self.view == "toc" else self.marks)
        if 0 <= idx < len(items):
            if idx == self.sel:
                from types import SimpleNamespace
                self.key(SimpleNamespace(name="enter", ctrl=False, alt=False))
            else:
                self.sel = idx
            return True
        return False

    def wheel(self, steps, x, y):
        if self.view == "book":
            self._turn(-steps)
        else:
            items = self.entries if self.view == "library" else (self.book.toc if self.view == "toc" else self.marks)
            self.sel = max(0, min(len(items) - 1, self.sel - steps * 2))
        return True

    # -- drawing -------------------------------------------------------------------------
    def _draw_list(self, d, img, box, title, rows_data, focused, empty):
        x0, y0, x1, y1 = box
        d.text((x0, y0), title, font=F12B, fill=B)
        d.line([x0 + int(d.textlength(title, font=F12B)) + 4, y0 + 7, x1, y0 + 7], fill=B)
        rows = max(1, (y1 - y0 - 16) // 14)
        if not rows_data:
            for i, ln in enumerate(empty):
                d.text((x0, y0 + 20 + i * 14), ln, font=F12, fill=B)
            return
        self.sel = min(self.sel, len(rows_data) - 1)
        if self.sel < self.top:
            self.top = self.sel
        elif self.sel >= self.top + rows:
            self.top = self.sel - rows + 1
        for i, (left, right, bold) in enumerate(rows_data[self.top:self.top + rows]):
            y = y0 + 16 + i * 14
            sel = self.top + i == self.sel
            if sel:
                d.rectangle([x0 - 2, y - 1, x1 + 2, y + 12], fill=B if focused else Wt, outline=B)
                sprite(img, CURSOR, x0, y + 3, scale=1, invert=focused)
            ink = Wt if (sel and focused) else B
            rw = int(d.textlength(right, font=F12)) + 8 if right else 0
            room = max(4, (x1 - x0 - 9 - rw) // CELL_W)
            d.text((x0 + 9, y), left[:room], font=F12B if bold else F12, fill=ink)
            if right:
                d.text((x1, y), right, font=F12, fill=ink, anchor="ra")

    def _draw_lines(self, d, page, x0, y0):
        for i, (text, bold, _) in enumerate(page):
            if bold:
                gfx.bold_text(d, (x0, y0 + i * LINE_H), text)
            else:
                d.text((x0, y0 + i * LINE_H), text, font=F12, fill=B)

    def _dog_ear(self, d, x1, y0):
        d.polygon([(x1 - 9, y0), (x1, y0), (x1, y0 + 9)], fill=B)

    def draw(self, img, d, box, focused):
        x0, y0, x1, y1 = box
        self._box_w = x1 - x0
        if self.view == "library":
            rows = []
            for p in self.entries:
                title, author = _info(p)
                rec = self.state["books"].get(p, {})
                pct = rec.get("progress")
                right = "new" if pct is None else ("done" if pct >= 0.995 else f"{int(pct * 100)}%")
                rows.append((title + (f" · {author}" if author else ""), right, p == self.state.get("last")))
            self._draw_list(d, img, box, "BOOKS", rows, focused,
                            ["Nothing to read yet.", "", "Put .epub or .txt files in ~/books", "(Files app, a USB stick,",
                             "or copy them over the network)."])
            return
        if self.view == "toc":
            here = max((i for i, (_, c) in enumerate(self.book.toc) if c <= self.pos[0]), default=0)
            rows = [(t, "", i == here) for i, (t, _) in enumerate(self.book.toc)]
            self._draw_list(d, img, box, "CONTENTS", rows, focused, ["No contents."])
            return
        if self.view == "marks":
            rows = [(m[3] if len(m) > 3 else "", f"{int(self.progress(tuple(m[:3])) * 100)}%", False)
                    for m in self.marks]
            self._draw_list(d, img, box, "BOOKMARKS", rows, focused, ["No bookmarks yet.", "",
                                                                       "Press b on a page to mark it."])
            return
        lay = self.layout(x1 - x0, y1 - y0 - 14)
        self._last_layout = lay
        i = lay.page_for(self.pos)
        self.last_page = i
        self._draw_lines(d, lay.pages[i], x0, y0)
        if self._page_marked(lay, i):
            self._dog_ear(d, x1 + 4, y0 - 2)
        chap = self.book.chapters[min(self.pos[0], len(self.book.chapters) - 1)].title
        right = f"{i + 1}/{len(lay.pages)}  {int(self.progress() * 100)}%"
        rw = int(d.textlength(right, font=F12B))
        d.text((x1, y1 - 12), right, font=F12B, fill=B, anchor="ra")
        d.text((x0, y1 - 12), chap[: max(0, (x1 - x0 - rw - 10) // CELL_W)], font=F12, fill=B)

    def draw_book_page(self, img, d, size, slot, side, other_size=None):
        """One page of a book open across two panels: slot 0 the earlier page,
        slot 1 the next. Both are cut for the smaller of the two page areas, so
        they always follow on exactly, whatever the two panels' sizes."""
        W, H = size
        gfx.rpg_box(d, (4, 4, W - 6, H - 6))
        x0, y0, x1, y1 = 18, 22, W - 20, H - 26
        if self.view != "book" or not self.book:
            d.text(((x0 + x1) // 2, (y0 + y1) // 2), "open a book first", font=F12B, fill=B, anchor="ma")
            return
        a, b = self.page_area(size), self.page_area(other_size or size)
        lay = self.layout(min(a[0], b[0]), min(a[1], b[1]))
        self._last_layout = lay
        first = lay.page_for(self.pos)
        self.last_page = first
        i = first + slot
        chap = self.book.chapters[min(self.pos[0], len(self.book.chapters) - 1)].title
        if side == "left":
            d.text((x0, 9), self.book.title[: (x1 - x0) // CELL_W], font=F12B, fill=B)
        else:
            d.text((x1, 9), chap[: (x1 - x0) // CELL_W], font=F12, fill=B, anchor="ra")
        if i >= len(lay.pages):
            gfx.big_text(img, ((x0 + x1) // 2, (y0 + y1) // 2 - 18), "THE END", scale=2)
            return
        self._draw_lines(d, lay.pages[i], x0, y0)
        if self._page_marked(lay, i):
            self._dog_ear(d, W - 7, 5)
        d.text(((x0 + x1) // 2, H - 22), f"- {i + 1} -", font=F12B, fill=B, anchor="ma")
        if side == "left":
            pct = int(self.progress(lay.starts[i]) * 100)
            segments(d, x0, H - 18, 20, max(1, round(20 * pct / 100)), w=4, h=5)
        else:
            d.text((x1, H - 21), "esc: close", font=F12, fill=B, anchor="ra")
