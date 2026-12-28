"""Books for the Reader: EPUB 2/3 and plain text, as chapters of paragraphs.

Nothing to install: zipfile, ElementTree and html.parser are enough. An EPUB
is a zip with an OPF file listing its documents in reading order (the spine)
and a table of contents (EPUB 3 nav document, or EPUB 2 toc.ncx). Each spine
document becomes a chapter; its XHTML becomes paragraphs and headings.
Pictures, styling and footnote links are left out: this is 1-bit e-paper.
"""

import html.parser
import os
import posixpath
import re
import zipfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from urllib.parse import unquote

from ..textfile import decode

BOOK_EXT = (".epub", ".txt", ".md")
MAX_TEXT = 8_000_000        # characters; more than any novel


@dataclass
class Chapter:
    title: str
    blocks: list            # [(kind, text)]: kind is "p", "h", "pre" or "hr"


@dataclass
class Book:
    path: str
    title: str
    author: str = ""
    chapters: list = field(default_factory=list)
    toc: list = field(default_factory=list)      # [(title, chapter index)]
    error: str = ""


def _local(tag):
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _find_all(root, name):
    return [el for el in root.iter() if _local(el.tag) == name]


def _text(el):
    return re.sub(r"\s+", " ", "".join(el.itertext())).strip() if el is not None else ""


# --- XHTML to paragraphs --------------------------------------------------------
BLOCK_TAGS = {"p", "div", "li", "blockquote", "section", "article", "aside", "tr", "dd", "dt", "figcaption",
              "header", "footer", "td", "th", "caption", "nav", "ul", "ol", "table", "body"}
HEAD_TAGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
SKIP_TAGS = {"script", "style", "head", "title", "svg", "math"}
BR = " "


class _Paragraphs(html.parser.HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks = []
        self.buf = []
        self.kind = "p"
        self.skip = 0
        self.pre = 0

    def handle_starttag(self, tag, attrs):
        if tag in SKIP_TAGS:
            self.skip += 1
        elif self.skip:
            return
        elif tag == "br":
            self.buf.append(BR)
        elif tag == "hr":
            self._flush()
            self.blocks.append(("hr", ""))
        elif tag == "img":
            alt = (dict(attrs).get("alt") or "").strip()
            if alt and not alt.lower().startswith(("cover", "image")):
                self.buf.append(f"[{alt}]")
        elif tag == "pre":
            self._flush()
            self.pre += 1
            self.kind = "pre"
        elif tag in HEAD_TAGS:
            self._flush()
            self.kind = "h"
        elif tag in BLOCK_TAGS:
            self._flush()

    def handle_endtag(self, tag):
        if tag in SKIP_TAGS:
            self.skip = max(0, self.skip - 1)
        elif self.skip:
            return
        elif tag == "pre":
            self._flush()
            self.pre = max(0, self.pre - 1)
        elif tag in HEAD_TAGS or tag in BLOCK_TAGS:
            self._flush()

    def handle_data(self, data):
        if not self.skip:
            self.buf.append(data)

    def _flush(self):
        raw = "".join(self.buf)
        self.buf = []
        if self.kind == "pre":
            text = raw.replace(BR, "\n").strip("\n")
            if text.strip():
                self.blocks.append(("pre", text.expandtabs(4)))
        else:
            text = re.sub(r"[ \t\r\n\f\v ​]+", " ", raw)
            text = "\n".join(part.strip() for part in text.split(BR)).strip()
            if text:
                self.blocks.append((self.kind, text))
        self.kind = "pre" if self.pre else "p"

    def close(self):
        super().close()
        self._flush()


def paragraphs(xhtml):
    p = _Paragraphs()
    try:
        p.feed(xhtml)
        p.close()
    except Exception:  # noqa: BLE001  a broken chapter shouldn't sink the book
        p._flush()
    return p.blocks


class _NavLinks(html.parser.HTMLParser):
    """(href, text) of every link in the table-of-contents <nav> (not landmarks
    or page lists, which EPUB 3 books also keep in <nav>s)."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.depth = 0
        self.navs = []          # [kind, [(href, text)]]
        self.href = None
        self.buf = []

    @property
    def links(self):
        for kind, links in self.navs:
            if "toc" in kind and links:
                return links
        return next((links for kind, links in self.navs if links and "landmark" not in kind
                     and "page-list" not in kind), [])

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "nav":
            if self.depth:
                self.depth += 1
            else:
                self.depth = 1
                self.navs.append([(a.get("epub:type") or a.get("type") or a.get("role") or "").lower(), []])
        elif tag == "a" and self.depth and a.get("href"):
            self.href, self.buf = a["href"], []

    def handle_endtag(self, tag):
        if tag == "nav" and self.depth:
            self.depth -= 1
        elif tag == "a" and self.href is not None:
            text = re.sub(r"\s+", " ", "".join(self.buf)).strip()
            if text:
                self.navs[-1][1].append((self.href, text))
            self.href = None

    def handle_data(self, data):
        if self.href is not None:
            self.buf.append(data)


# --- EPUB -------------------------------------------------------------------------
def _resolve(base_dir, href):
    href = unquote(href.split("#", 1)[0])
    return posixpath.normpath(posixpath.join(base_dir, href)) if href else ""


def _opf(z):
    container = ET.fromstring(z.read("META-INF/container.xml"))
    for el in container.iter():
        if _local(el.tag) == "rootfile" and el.get("full-path"):
            path = el.get("full-path")
            return path, ET.fromstring(z.read(path))
    raise ValueError("no rootfile in META-INF/container.xml")


def _meta(opf):
    title = next((_text(e) for e in _find_all(opf, "title") if _text(e)), "")
    author = next((_text(e) for e in _find_all(opf, "creator") if _text(e)), "")
    return title, author


def epub_info(path):
    """(title, author) without reading the chapters."""
    try:
        with zipfile.ZipFile(path) as z:
            _, opf = _opf(z)
            title, author = _meta(opf)
    except Exception:  # noqa: BLE001
        title, author = "", ""
    return title or _pretty(path), author


def _toc_entries(z, opf, opf_dir, manifest):
    """[(title, document path)] in reading order, from nav (EPUB 3) or NCX (EPUB 2)."""
    nav = next((m for m in manifest.values() if "nav" in m["props"].split()), None)
    if nav:
        try:
            parser = _NavLinks()
            parser.feed(z.read(nav["path"]).decode("utf-8", "replace"))
            nav_dir = posixpath.dirname(nav["path"])
            entries = [(t, _resolve(nav_dir, h)) for h, t in parser.links]
            if entries:
                return entries
        except Exception:  # noqa: BLE001
            pass
    spine = next(iter(_find_all(opf, "spine")), None)
    ncx_id = spine.get("toc") if spine is not None else None
    ncx = manifest.get(ncx_id) or next((m for m in manifest.values() if m["type"] == "application/x-dtbncx+xml"),
                                       None)
    if ncx:
        try:
            root = ET.fromstring(z.read(ncx["path"]))
            ncx_dir = posixpath.dirname(ncx["path"])
            out = []
            for point in _find_all(root, "navPoint"):
                label = next((_text(e) for e in point if _local(e.tag) == "navLabel"), "")
                content = next((e.get("src") for e in point if _local(e.tag) == "content"), None)
                if label and content:
                    out.append((label, _resolve(ncx_dir, content)))
            return out
        except Exception:  # noqa: BLE001
            pass
    return []


def load_epub(path):
    with zipfile.ZipFile(path) as z:
        opf_path, opf = _opf(z)
        opf_dir = posixpath.dirname(opf_path)
        title, author = _meta(opf)
        manifest = {}
        for item in _find_all(opf, "item"):
            if item.get("id") and item.get("href"):
                manifest[item.get("id")] = {"path": _resolve(opf_dir, item.get("href")),
                                            "type": item.get("media-type", ""),
                                            "props": item.get("properties", "")}
        order = [manifest[r.get("idref")]["path"] for r in _find_all(opf, "itemref")
                 if r.get("idref") in manifest and r.get("linear", "yes") != "no"]
        toc = _toc_entries(z, opf, opf_dir, manifest)
        toc_title = {}
        for t, doc in toc:
            toc_title.setdefault(doc, t)
        names = set(z.namelist())
        chapters, by_doc, total = [], {}, 0
        for doc in order:
            if doc not in names:
                continue
            blocks = paragraphs(z.read(doc).decode("utf-8", "replace"))
            if not any(k != "hr" for k, _ in blocks):
                continue
            total += sum(len(t) for _, t in blocks)
            if total > MAX_TEXT:
                break
            heading = next((t for k, t in blocks[:4] if k == "h"), "")
            by_doc[doc] = len(chapters)
            chapters.append(Chapter(toc_title.get(doc) or heading.split("\n")[0][:60] or f"Part {len(chapters) + 1}",
                                    blocks))
    contents, seen = [], set()
    for t, doc in toc:
        i = by_doc.get(doc)
        if i is not None and i not in seen:
            seen.add(i)
            contents.append((t, i))
    if not contents:
        contents = [(c.title, i) for i, c in enumerate(chapters)]
    return Book(path, title or _pretty(path), author, chapters, contents)


# --- plain text -------------------------------------------------------------------
CHAPTER_LINE = re.compile(r"^\s*((chapter|part|book|letter|act)\s+([0-9]+|[ivxlcdm]+|[a-z-]+)\b.{0,60}|"
                          r"[ivxlcdm]+\.?|prologue|epilogue|preface|introduction)\s*$", re.I)


def load_text(path):
    with open(path, "rb") as fh:
        raw = fh.read(MAX_TEXT)
    if b"\0" in raw[:4096] and not raw.startswith((b"\xff\xfe", b"\xfe\xff")):          # (those two are Notepad's "Unicode")
        return Book(path, _pretty(path), error="That looks like a binary file, not text.")
    text = decode(raw, cut=len(raw) == MAX_TEXT).expandtabs(4)
    md = path.lower().endswith(".md")
    # How wide this file wraps its prose: lines well short of that, in a
    # paragraph of several, are verse or a table, and keep their breaks.
    widths = sorted(len(ln.rstrip()) for ln in text.split("\n") if ln.strip())
    wrap_w = widths[int(len(widths) * 0.9)] if widths else 70
    chapters = [Chapter(_pretty(path), [])]
    for para in re.split(r"\n\s*\n", text):
        lines = [ln.rstrip() for ln in para.split("\n") if ln.strip()]
        if not lines:
            continue
        head = lines[0].strip()
        if md and head.startswith("#"):
            level = len(head) - len(head.lstrip("#"))
            title = head.lstrip("#").strip()
            if level <= 2 and chapters[-1].blocks:
                chapters.append(Chapter(title, []))
            chapters[-1].blocks.append(("h", title))
            lines = lines[1:]
        elif len(lines) <= 2 and CHAPTER_LINE.match(head):
            title = " ".join(ln.strip() for ln in lines)
            if chapters[-1].blocks:
                chapters.append(Chapter(title, []))
            else:
                chapters[-1].title = title
            chapters[-1].blocks.append(("h", title))
            continue
        if not lines:
            continue
        indented = sum(1 for ln in lines if ln.startswith(("  ", "\t"))) > len(lines) // 2
        short = len(lines) > 1 and max(len(ln) for ln in lines[:-1]) < 0.6 * wrap_w
        if md and lines[0].startswith("```") or indented or short:
            chapters[-1].blocks.append(("pre", "\n".join(ln for ln in lines if not ln.startswith("```"))))
        else:
            chapters[-1].blocks.append(("p", " ".join(ln.strip() for ln in lines)))
    chapters = [c for c in chapters if c.blocks]
    return Book(path, _pretty(path), "", chapters, [(c.title, i) for i, c in enumerate(chapters)])


def _pretty(path):
    name = os.path.splitext(os.path.basename(path))[0]
    return re.sub(r"[-_]+", " ", name).strip().title() or "Untitled"


def load(path):
    """Any supported book. Never raises: problems come back as Book.error."""
    try:
        if path.lower().endswith(".epub"):
            book = load_epub(path)
        else:
            book = load_text(path)
    except Exception as exc:  # noqa: BLE001
        book = Book(path, _pretty(path), error=f"Couldn't open it: {exc}")
    if not book.chapters and not book.error:
        book.error = "No text found in this book."
    if book.error:
        book.chapters = [Chapter(book.title, [("p", book.error)])]
        book.toc = [(book.title, 0)]
    return book


def info(path):
    if path.lower().endswith(".epub"):
        return epub_info(path)
    return _pretty(path), ""
