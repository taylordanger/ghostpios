"""Shelf: catalogues of the things you collect, each a CSV file in ~/shelf
(so a spreadsheet opens them too). The first row names the columns.

Keys on a shelf: a add, e edit, d d remove, / filter, s sort by the next column,
Enter details, Esc back. On the list of shelves: n new shelf.
"""

import csv
import io
import os

from ..textfile import read_text
from .appbase import App
from .gfx import B, CELL_W, F12, F12B
from .widgets import Form, LineInput, ListView

FOLDER = os.path.expanduser("~/shelf")
DEFAULT_COLUMNS = ["Title", "Year", "Format", "Notes"]


def read_shelf(path):
    try:
        rows = list(csv.reader(io.StringIO(read_text(path))))       # Excel has its own ideas about how to save these
    except (OSError, csv.Error):
        return list(DEFAULT_COLUMNS), []
    if not rows:
        return list(DEFAULT_COLUMNS), []
    cols = [c.strip() or f"Column {i + 1}" for i, c in enumerate(rows[0])]
    items = [dict(zip(cols, r + [""] * (len(cols) - len(r)))) for r in rows[1:] if any(x.strip() for x in r)]
    return cols, items


def write_shelf(path, cols, items):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(cols)
        for it in items:
            w.writerow([it.get(c, "") for c in cols])
    os.replace(path + ".tmp", path)


class ShelfApp(App):
    title = "shelf"
    kind = "shelf"
    host = "shelf"
    dark = True
    named = True

    def __init__(self, shell):
        super().__init__(shell)
        self.view = "shelves"            # shelves | items | item
        self.lists = {"shelves": ListView(self), "items": ListView(self)}
        self.form = None
        self.form_for = None
        self.filter = None
        self.sort_col = 0
        self.armed = None
        self.path = None
        self.cols, self.items = [], []
        self._scan()

    def _scan(self):
        try:
            self.shelves = sorted(os.path.join(FOLDER, n) for n in os.listdir(FOLDER) if n.endswith(".csv"))
        except OSError:
            self.shelves = []

    def name(self):
        return os.path.splitext(os.path.basename(self.path))[0] if self.path and self.view != "shelves" else "shelf"

    def _open(self, path):
        from ..club import earn
        earn.event("shelf")                          # Dead Air: a card might be on the shelf
        self.path = path
        self.cols, self.items = read_shelf(path)
        self.sort_col, self.filter = 0, None
        self.lists["items"].sel = 0
        self.view = "items"

    def _save(self):
        write_shelf(self.path, self.cols, self.items)

    def _shown(self):
        key = self.cols[self.sort_col] if self.cols else None
        out = sorted(self.items, key=lambda it: (it.get(key, "") or "").lower()) if key else list(self.items)
        if self.filter and self.filter.text.strip():
            q = self.filter.text.strip().lower()
            out = [it for it in out if any(q in (v or "").lower() for v in it.values())]
        return out

    @property
    def esc_closes(self):
        return self.view == "shelves" and self.form is None

    def hint(self):
        if self.form is not None:
            return "enter: next  esc: cancel"
        if self.view == "items":
            return "a: add  /: find  s: sort  enter: open"
        if self.view == "item":
            return "e: edit  d d: remove  esc: back"
        return "enter: open  n: new shelf"

    def key(self, ev):
        if self.form is not None:
            self.form.key(ev)
            if self.form.cancelled:
                self.form = None
            elif self.form.done:
                self._form_done()
            return True
        if self.filter is not None and self.view == "items":
            if ev.name == "esc":
                self.filter = None
                return True
            if ev.name not in ("up", "down", "pageup", "pagedown", "home", "end", "enter") and self.filter.key(ev):
                self.lists["items"].sel = 0
                return True
        if ev.char != "d":
            self.armed = None
        if self.view == "shelves":
            lv = self.lists["shelves"]
            if lv.key(ev.name, len(self.shelves)):
                return True
            if ev.name == "enter" and self.shelves:
                self._open(self.shelves[lv.sel])
            elif ev.char == "n":
                self.form = Form("NEW SHELF", ["Name", "Columns"], {"Columns": ", ".join(DEFAULT_COLUMNS)})
                self.form_for = "shelf"
            elif ev.name == "f5":
                self._scan()
            else:
                return False
            return True
        shown = self._shown()
        if self.view == "item":
            item = shown[self.lists["items"].sel] if shown else None
            if ev.name in ("esc", "backspace", "left"):
                self.view = "items"
            elif ev.char == "e" and item:
                self.form = Form("EDIT", self.cols, item)
                self.form_for = item
            elif ev.char == "d" and item:
                if self.armed is item:
                    self.items.remove(item)
                    self._save()
                    self.armed = None
                    self.view = "items"
                    self.shell.say(["Taken off the shelf."], 4)
                else:
                    self.armed = item
                    self.shell.say(["Press d again to", "take it off."], 4)
            else:
                return False
            return True
        lv = self.lists["items"]
        if lv.key(ev.name, len(shown)):
            return True
        if ev.name in ("esc", "backspace"):
            self.view = "shelves"
            self._scan()
        elif ev.name == "enter" and shown:
            self.view = "item"
        elif ev.char == "a":
            self.form = Form("ADD", self.cols)
            self.form_for = "new"
        elif ev.char == "e" and shown:
            self.form = Form("EDIT", self.cols, shown[lv.sel])
            self.form_for = shown[lv.sel]
        elif ev.char == "/":
            self.filter = LineInput("FIND")
        elif ev.char == "s" and self.cols:
            self.sort_col = (self.sort_col + 1) % len(self.cols)
            self.shell.say([f"Sorted by {self.cols[self.sort_col]}."], 3)
        else:
            return False
        return True

    def _form_done(self):
        vals, target = self.form.values, self.form_for
        self.form = None
        if target == "shelf":
            name = "".join(c for c in vals.get("Name", "") if c.isalnum() or c in " -_").strip() or "My shelf"
            cols = [c.strip() for c in vals.get("Columns", "").split(",") if c.strip()] or list(DEFAULT_COLUMNS)
            path = os.path.join(FOLDER, name + ".csv")
            if not os.path.exists(path):
                write_shelf(path, cols, [])
            self._scan()
            self._open(path)
        elif target == "new":
            if any(vals.get(c) for c in self.cols):
                self.items.append({c: vals.get(c, "") for c in self.cols})
                self._save()
        elif isinstance(target, dict):
            target.update({c: vals.get(c, "") for c in self.cols})
            self._save()

    def mouse(self, kind, x, y, button=""):
        if kind != "down" or button != "left" or self.view == "item":
            return False
        lv = self.lists[self.view]
        rows = self.shelves if self.view == "shelves" else self._shown()
        i = lv.click(y)
        if i is not None and 0 <= i < len(rows):
            if i == lv.sel:
                if self.view == "shelves":
                    self._open(rows[i])
                else:
                    self.view = "item"
            lv.sel = i
            return True
        return False

    def draw(self, img, d, box, focused):
        x0, y0, x1, y1 = box
        active = focused and self.form is None
        if self.view == "shelves":
            rows = []
            for p in self.shelves:
                n = len(read_shelf(p)[1])
                rows.append((os.path.splitext(os.path.basename(p))[0], f"{n} item{'s' if n != 1 else ''}", False))
            self.lists["shelves"].draw(img, d, box, "SHELVES", rows, active,
                                       ["No shelves yet. n: start one (films,", "LaserDiscs, books, records...).",
                                        "They're CSV files in ~/shelf."])
        elif self.view == "items":
            shown = self._shown()
            c1 = self.cols[1] if len(self.cols) > 1 else None
            c2 = self.cols[2] if len(self.cols) > 2 else None
            rows = [(it.get(self.cols[0], "") if self.cols else "",
                     " · ".join(v for v in (it.get(c1, "") if c1 else "", it.get(c2, "") if c2 else "") if v), False)
                    for it in shown]
            title = f"{self.name().upper()} · {len(shown)}"
            if self.sort_col:
                title += f" · by {self.cols[self.sort_col].lower()}"
            top = 40 if self.filter is not None else 0
            self.lists["items"].draw(img, d, (x0, y0 + top, x1, y1), title, rows, active,
                                     ["Empty shelf. a: add the first one."])
            if self.filter is not None:
                self.filter.draw(d, (x0, y0, x1, 0), "type to narrow it down")
        else:
            shown = self._shown()
            item = shown[min(self.lists["items"].sel, len(shown) - 1)] if shown else {}
            y = y0
            cols = (x1 - x0) // CELL_W
            for c in self.cols:
                d.text((x0, y), c.upper(), font=F12B, fill=B)
                y += 13
                val = item.get(c, "") or "-"
                for k in range(0, max(1, len(val)), cols - 2):
                    if y > y1 - 13:
                        break
                    d.text((x0 + 12, y), val[k:k + cols - 2], font=F12, fill=B)
                    y += 13
                y += 4
        if self.form is not None:
            self.form.draw(d, (x0, y0, x1, y1))
