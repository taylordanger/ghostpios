"""Writer: a quiet place to type. Files live in ~/writing as plain text
(Markdown headings welcome), saved as you go.

Each line you end with Enter is a paragraph; long ones wrap. The page jumps
half a screen when you reach the bottom instead of scrolling line by line, so
the panel isn't redrawing all the time.

Keys: arrows, Home/End, PgUp/PgDn move; Ctrl+S save; Ctrl+E make an EPUB of it
in ~/books (lines starting # become chapters); Ctrl+= / Ctrl+- text size;
Esc back to your files.
"""

import datetime as dt
import html
import os
import re
import time
import uuid
import zipfile

from .appbase import App
from .gfx import B, CELL_W, F12, F12B, F16, bold_text
from .widgets import LineInput, ListView

FOLDER = os.path.expanduser("~/writing")
BOOKS = os.path.expanduser("~/books")
SAVE_AFTER_S = 8
WORDS = re.compile(r"\S+")


def count_words(text):
    return len(WORDS.findall(text))


def wrap_spans(text, cols):
    """[(start, end)] of each wrapped line of one paragraph; words stay whole
    where they fit, the space at a break belongs to the line before."""
    out, i, n = [], 0, len(text)
    if n == 0:
        return [(0, 0)]
    while i < n:
        end = min(n, i + cols)
        if end < n:
            cut = text.rfind(" ", i, end + 1)
            if cut > i:
                end = cut + 1
        out.append((i, end))
        i = end
    return out


def slug(title):
    s = re.sub(r"[^\w\- ]+", "", title).strip().replace(" ", "-").lower()
    return s[:60] or "untitled"


def export_epub(path, author=""):
    """A Writer file as an EPUB in ~/books. Returns the EPUB's path."""
    with open(path, encoding="utf-8") as fh:
        lines = fh.read().split("\n")
    title = next((ln[2:].strip() for ln in lines if ln.startswith("# ")), "") or \
        os.path.splitext(os.path.basename(path))[0].replace("-", " ").title()
    chapters, cur = [], None
    for ln in lines:
        if ln.startswith("# "):
            cur = [ln[2:].strip(), []]
            chapters.append(cur)
            continue
        if cur is None:
            cur = [title, []]
            chapters.append(cur)
        cur[1].append(ln)
    body = []
    for i, (name, paras) in enumerate(chapters):
        parts = [f"<h1>{html.escape(name)}</h1>"]
        for p in paras:
            p = p.strip()
            if not p:
                continue
            if p in ("***", "---", "* * *"):
                parts.append("<hr/>")
            elif p.startswith("## "):
                parts.append(f"<h2>{html.escape(p[3:])}</h2>")
            else:
                parts.append(f"<p>{html.escape(p)}</p>")
        body.append((f"c{i + 1}.xhtml", name, "\n".join(parts)))
    os.makedirs(BOOKS, exist_ok=True)
    out = os.path.join(BOOKS, slug(title) + ".epub")
    ident = f"urn:uuid:{uuid.uuid5(uuid.NAMESPACE_URL, os.path.abspath(path))}"
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    xhtml = ('<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n<html xmlns="http://www.w3.org/1999/xhtml">'
             '<head><title>{t}</title></head><body>{b}</body></html>')
    with zipfile.ZipFile(out + ".part", "w") as z:
        z.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip")      # first, and not squeezed
        z.writestr("META-INF/container.xml", '<?xml version="1.0"?><container version="1.0" '
                   'xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile '
                   'full-path="OEBPS/book.opf" media-type="application/oebps-package+xml"/></rootfiles></container>',
                   compress_type=zipfile.ZIP_DEFLATED)
        items = "".join(f'<item id="c{i + 1}" href="{f}" media-type="application/xhtml+xml"/>'
                        for i, (f, _, _) in enumerate(body))
        spine = "".join(f'<itemref idref="c{i + 1}"/>' for i in range(len(body)))
        z.writestr("OEBPS/book.opf", f'<?xml version="1.0" encoding="utf-8"?><package xmlns="http://www.idpf.org/2007/opf" '
                   f'version="3.0" unique-identifier="id"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
                   f'<dc:identifier id="id">{ident}</dc:identifier><dc:title>{html.escape(title)}</dc:title>'
                   f'<dc:creator>{html.escape(author)}</dc:creator><dc:language>en</dc:language>'
                   f'<meta property="dcterms:modified">{now}</meta></metadata><manifest>'
                   f'<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>{items}'
                   f'</manifest><spine>{spine}</spine></package>', compress_type=zipfile.ZIP_DEFLATED)
        toc = "".join(f'<li><a href="{f}">{html.escape(n)}</a></li>' for f, n, _ in body)
        z.writestr("OEBPS/nav.xhtml", xhtml.format(t="Contents", b=f'<nav xmlns:epub="http://www.idpf.org/2007/ops" '
                                                                 f'epub:type="toc"><ol>{toc}</ol></nav>'),
                   compress_type=zipfile.ZIP_DEFLATED)
        for f, n, b in body:
            z.writestr(f"OEBPS/{f}", xhtml.format(t=html.escape(n), b=b), compress_type=zipfile.ZIP_DEFLATED)
    os.replace(out + ".part", out)
    return out


class WriterApp(App):
    title = "writer"
    kind = "writer"
    host = "writer"
    named = True

    def __init__(self, shell):
        super().__init__(shell)
        self.view = "files"
        self.list = ListView(self)
        self.naming = None
        self.path = None
        self.paras = [""]
        self.p, self.i = 0, 0
        self.top = 0
        self.big = True
        self.dirty_at = 0.0
        self.saved = True
        self.start_words = 0
        self.goal_col = None
        self._wraps = {}
        self._scan()

    # -- files -------------------------------------------------------------------------------
    def _scan(self):
        try:
            names = [n for n in os.listdir(FOLDER) if n.endswith((".md", ".txt")) and not n.startswith(".")]
        except OSError:
            names = []
        paths = [os.path.join(FOLDER, n) for n in names]
        self.files = sorted(paths, key=lambda p: os.path.getmtime(p), reverse=True)

    def name(self):
        return os.path.basename(self.path) if (self.path and self.view == "edit") else "writer"

    def open(self, path):
        try:
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
        except OSError:
            text = ""
        self.path = path
        self.paras = text.split("\n") or [""]
        self.p = len(self.paras) - 1
        self.i = len(self.paras[-1])
        self.top = 0
        self.saved = True
        self.start_words = count_words(text)
        self._wraps = {}
        self.view = "edit"

    def save(self):
        if not self.path:
            return
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path + ".tmp", "w", encoding="utf-8") as fh:
            fh.write("\n".join(self.paras))
        os.replace(self.path + ".tmp", self.path)
        self.saved = True
        words = count_words("\n".join(self.paras))
        fresh = (words - self.start_words - getattr(self, "_paid", 0)) // 25
        if fresh > 0:                               # Dead Air: Signal for every 25 new words
            from ..club import earn
            self._paid = getattr(self, "_paid", 0) + fresh * 25
            earn.event("writer", fresh)

    def close(self):
        if self.view == "edit" and not self.saved:
            self.save()

    @property
    def esc_closes(self):
        return self.view == "files" and self.naming is None

    def hint(self):
        if self.naming is not None:
            return "enter: start  esc: cancel"
        if self.view == "edit":
            return "ctrl+S save  ctrl+E epub  esc: files"
        return "enter: open  n: new"

    # -- editing ---------------------------------------------------------------------------------
    def _changed(self):
        self.saved = False
        self.dirty_at = time.monotonic()
        self.goal_col = None

    def _cols(self, w):
        return max(10, w // (8 if self.big else CELL_W))

    def _wrap(self, k, cols):
        key = (self.paras[k], cols)
        hit = self._wraps.get(k)
        if hit is None or hit[0] != key:
            hit = (key, wrap_spans(self.paras[k], cols))
            self._wraps[k] = hit
        return hit[1]

    def _visual(self, cols):
        """[(para, start, end)] for the whole text."""
        out = []
        for k in range(len(self.paras)):
            out += [(k, a, b) for a, b in self._wrap(k, cols)]
        return out

    def _cursor_line(self, vis):
        best = 0
        for n, (k, a, b) in enumerate(vis):
            if k == self.p and a <= self.i:
                best = n
                if self.i < b or (self.i == b and (n + 1 >= len(vis) or vis[n + 1][0] != k)):
                    return n
            elif k > self.p:
                break
        return best

    def _move_line(self, delta, cols):
        vis = self._visual(cols)
        n = self._cursor_line(vis)
        k, a, b = vis[n]
        col = self.goal_col if self.goal_col is not None else self.i - a
        m = max(0, min(len(vis) - 1, n + delta))
        k2, a2, b2 = vis[m]
        last = m + 1 >= len(vis) or vis[m + 1][0] != k2
        self.p = k2
        self.i = min(a2 + col, b2 if last else max(a2, b2 - 1))
        self.goal_col = col

    def key(self, ev):
        if self.view == "files":
            return self._files_key(ev)
        cols = getattr(self, "_last_cols", 50)
        rows = getattr(self, "_last_rows", 10)
        line = self.paras[self.p]
        name = ev.name
        if name == "esc":
            self.save()
            self._scan()
            self.view = "files"
        elif ev.ctrl and name == "s":
            self.save()
            self.shell.say(["Saved."], 3)
        elif ev.ctrl and name == "e":
            self.save()
            try:
                author = str(getattr(getattr(self.shell, "cfg", None), "writer_author", "") or "")
                out = export_epub(self.path, author)
                self.shell.say(["Made an EPUB:", os.path.basename(out)[:22], "It's in your books."], 8)
            except OSError as exc:
                self.shell.alert("error", "No EPUB", [str(exc)[:30]])
        elif ev.ctrl and name in ("equal", "minus", "=", "-"):
            self.big = name in ("equal", "=")
            self._wraps = {}
        elif name == "enter":
            self.paras[self.p:self.p + 1] = [line[:self.i], line[self.i:]]
            self.p, self.i = self.p + 1, 0
            self._wraps = {}
            self._changed()
        elif name == "backspace":
            if self.i > 0:
                self.paras[self.p] = line[:self.i - 1] + line[self.i:]
                self.i -= 1
            elif self.p > 0:
                prev = self.paras[self.p - 1]
                self.paras[self.p - 1:self.p + 1] = [prev + line]
                self.p, self.i = self.p - 1, len(prev)
                self._wraps = {}
            self._changed()
        elif name == "delete":
            if self.i < len(line):
                self.paras[self.p] = line[:self.i] + line[self.i + 1:]
            elif self.p + 1 < len(self.paras):
                self.paras[self.p:self.p + 2] = [line + self.paras[self.p + 1]]
                self._wraps = {}
            self._changed()
        elif name == "left":
            if self.i > 0:
                self.i -= 1
            elif self.p > 0:
                self.p, self.i = self.p - 1, len(self.paras[self.p - 1])
            self.goal_col = None
        elif name == "right":
            if self.i < len(line):
                self.i += 1
            elif self.p + 1 < len(self.paras):
                self.p, self.i = self.p + 1, 0
            self.goal_col = None
        elif name in ("up", "down"):
            self._move_line(-1 if name == "up" else 1, cols)
        elif name in ("pageup", "pagedown"):
            self._move_line(-(rows - 2) if name == "pageup" else rows - 2, cols)
        elif name == "home":
            if ev.ctrl:
                self.p, self.i = 0, 0
            else:
                vis = self._visual(cols)
                self.i = vis[self._cursor_line(vis)][1]
        elif name == "end":
            if ev.ctrl:
                self.p, self.i = len(self.paras) - 1, len(self.paras[-1])
            else:
                vis = self._visual(cols)
                k, a, b = vis[self._cursor_line(vis)]
                self.i = b if b == len(self.paras[k]) else max(a, b - 1)
        elif ev.char is not None and not ev.ctrl and not ev.alt:
            self.paras[self.p] = line[:self.i] + ev.char + line[self.i:]
            self.i += 1
            self._changed()
        else:
            return False
        return True

    def _files_key(self, ev):
        if self.naming is not None:
            if ev.name == "enter" and self.naming.text.strip():
                title = self.naming.text.strip()
                path = os.path.join(FOLDER, slug(title) + ".md")
                n = 2
                while os.path.exists(path):
                    path, n = os.path.join(FOLDER, f"{slug(title)}-{n}.md"), n + 1
                os.makedirs(FOLDER, exist_ok=True)
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(f"# {title}\n\n")
                self.naming = None
                self.open(path)
            elif ev.name == "esc":
                self.naming = None
            else:
                return self.naming.key(ev)
            return True
        if self.list.key(ev.name, len(self.files)):
            return True
        if ev.name == "enter" and self.files:
            self.open(self.files[self.list.sel])
        elif ev.char == "n":
            self.naming = LineInput("TITLE")
        elif ev.name == "f5":
            self._scan()
        else:
            return False
        return True

    def mouse(self, kind, x, y, button=""):
        if kind != "down" or button != "left" or self.view != "files":
            return False
        i = self.list.click(y)
        if i is not None and 0 <= i < len(self.files):
            if i == self.list.sel:
                self.open(self.files[i])
            self.list.sel = i
            return True
        return False

    def tick(self, now):
        if self.view == "edit" and not self.saved and time.monotonic() - self.dirty_at > SAVE_AFTER_S:
            self.save()
            return True                          # the footer says "saved"
        return False

    # -- drawing ------------------------------------------------------------------------------------
    @property
    def dark(self):
        return self.view == "files"

    def draw(self, img, d, box, focused):
        x0, y0, x1, y1 = box
        if self.view == "files":
            rows = []
            for p in self.files:
                try:
                    with open(p, encoding="utf-8") as fh:
                        words = count_words(fh.read())
                except OSError:
                    words = 0
                rows.append((os.path.basename(p), f"{words:,} words", False))
            self.list.draw(img, d, box, "WRITING", rows, focused and self.naming is None,
                           ["Nothing written yet. n: start", "something. Files live in ~/writing."])
            if self.naming is not None:
                self.naming.draw(d, (x0, y0, x1, 0), "a title for it")
            return
        font, cw, lh = (F16, 8, 17) if self.big else (F12, CELL_W, 13)
        cols = max(10, (x1 - x0) // cw)
        rows = max(2, (y1 - y0 - 16) // lh)
        self._last_cols, self._last_rows = cols, rows
        vis = self._visual(cols)
        cur = self._cursor_line(vis)
        if cur < self.top or cur >= self.top + rows:            # jump, don't crawl
            self.top = max(0, cur - rows // 2)
        for n, (k, a, b) in enumerate(vis[self.top:self.top + rows]):
            y = y0 + n * lh
            text = self.paras[k][a:b].rstrip(" ")
            if a == 0 and text.startswith("#"):
                if self.big:
                    d.text((x0, y), text, font=font, fill=B)
                    d.text((x0 + 1, y), text, font=font, fill=B)
                else:
                    bold_text(d, (x0, y), text)
            else:
                d.text((x0, y), text, font=font, fill=B)
            if self.top + n == cur and focused:
                cx = x0 + (self.i - a) * cw
                d.rectangle([cx, y + lh - 3, cx + cw - 1, y + lh - 2], fill=B)
        words = count_words("\n".join(self.paras))
        delta = words - self.start_words
        foot = f"{words:,} words" + (f"  ·  {delta:+,} this sitting" if delta else "")
        state = "saved" if self.saved else "editing"
        d.line([x0, y1 - 14, x1, y1 - 14], fill=B)
        d.text((x0, y1 - 12), foot, font=F12, fill=B)
        d.text((x1, y1 - 12), state, font=F12B if not self.saved else F12, fill=B, anchor="ra")
