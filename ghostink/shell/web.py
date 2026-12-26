"""Web: the internet as pages you turn, in the shell's own fonts.

A page is fetched, the article is pulled out of it (readability-lxml when it's
installed, a simpler guess when it isn't), and the text is laid out like a
book: no scrolling, a page at a time. Links are underlined and numbered; type
the number and Enter, Tab to them, or click. Pictures get a fixed slot so the
page never jumps: a dithered photo when it loads, and Ghostie when it's too
big, broken or switched off.

Keys on a page:
  space → ↓ pgdn   next page          ← ↑ pgup   previous page
  0-9 enter        follow link n      tab        next link on the page
  backspace        back               g / ctrl+L go to an address
  /                search             b          bookmark this page
  m                bookmarks          h          history
  s                start page         r          reload
  f                article / whole page          i  load the pictures Ghostie skipped
  o                open in a real browser        w  open in w3m (forms, logins)

Bookmarks and history live in ~/.local/share/ghostink/web.json.
"""

import bisect
import hashlib
import html.parser
import io
import json
import logging
import os
import queue
import re
import shutil
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

from PIL import Image, ImageOps

from . import gfx
from .appbase import App
from .gfx import B, CELL_W, F12, F12B, Wt, checker, segments
from .reader import LINE_H, wrap_offsets

log = logging.getLogger("ghostink.web")

STATE_PATH = os.path.expanduser("~/.local/share/ghostink/web.json")
BOOKS_DIR = os.path.expanduser("~/books")
DOWNLOADS = os.path.expanduser("~/Downloads")
UA = "Mozilla/5.0 (X11; Linux aarch64; rv:128.0) Gecko/20100101 Firefox/128.0 ghostink"
HEADERS = {"User-Agent": UA, "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9,*/*;q=0.8",
           "Accept-Language": "en-US,en;q=0.7"}
SEARCH = "https://html.duckduckgo.com/html/?q={}"
MAX_PAGE = 4_000_000          # bytes of HTML read; the rest of a giant page is left behind
MAX_DOWNLOAD = 500_000_000
PIC_HARD_MAX = 15_000_000     # even "load anyway" stops here
PIC_PIXELS = 30_000_000
START_LINKS = [("Hackaday", "https://hackaday.com/blog/"),
               ("Wikipedia", "https://en.m.wikipedia.org/wiki/Special:Random"),
               ("NPR, text only", "https://text.npr.org/"),
               ("CNN lite", "https://lite.cnn.com/"),
               ("Hacker News", "https://news.ycombinator.com/")]

try:
    from readability import Document as _Readability
except Exception:  # noqa: BLE001  not installed (or broken): use the built-in guess
    _Readability = None


# --- pages ----------------------------------------------------------------------------
@dataclass
class Link:
    url: str
    text: str


@dataclass
class Pic:
    url: str
    alt: str = ""
    w: int = 0
    h: int = 0


@dataclass
class Doc:
    url: str
    title: str = ""
    blocks: list = field(default_factory=list)   # (kind, text, spans); ("img", pic index, [])
    links: list = field(default_factory=list)
    pics: list = field(default_factory=list)
    mode: str = "reader"                         # reader | full | results | note
    note: str = ""

    def text_len(self):
        return sum(len(b[1]) for b in self.blocks if b[0] != "img")

    def host(self):
        h = urllib.parse.urlsplit(self.url).hostname or ""
        return h[4:] if h.startswith("www.") else h


SKIP_TAGS = {"script", "style", "noscript", "template", "svg", "math", "iframe", "object", "embed", "select",
             "textarea", "button", "canvas", "video", "audio", "map", "head"}
CHROME_TAGS = {"nav", "aside", "footer"}
BLOCK_TAGS = {"p", "div", "section", "article", "main", "header", "footer", "table", "tr", "ul", "ol", "dl",
              "dt", "dd", "figure", "figcaption", "form", "fieldset", "address", "details", "summary", "center",
              "tbody", "thead", "caption", "nav", "aside"}
HEAD_TAGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
TRACKER = re.compile(r"(doubleclick|googlesyndication|adservice|/ads?/|[/.]ads?[0-9]*\.|pixel|beacon|"
                     r"analytics|tracking|/track|spacer|blank\.gif|1x1|gravatar|emoji|/avatar)", re.I)
WS = re.compile(r"[ \t\r\n\f\v ​]+")


def _int(v):
    try:
        return int(str(v).strip().rstrip("px"))
    except (TypeError, ValueError):
        return 0


def _pick_src(src, srcset):
    """From srcset, the biggest picture up to 800 wide (plenty for a panel)."""
    best = None
    for part in (srcset or "").split(","):
        bits = part.strip().split()
        if not bits:
            continue
        w = _int(bits[1][:-1]) if len(bits) > 1 and bits[1].endswith("w") else 0
        if best is None or (w <= 800 and w > best[1]) or (best[1] > 800 and 0 < w < best[1]):
            best = (bits[0], w)
    return best[0] if best else src


class _Page(html.parser.HTMLParser):
    """HTML -> blocks of text with numbered links, and picture slots."""

    def __init__(self, base, drop_chrome=False, scope=None, dims=None):
        super().__init__(convert_charrefs=True)
        self.base, self.drop_chrome, self.scope = base, drop_chrome, scope
        self.dims = dims or {}
        self.in_scope = 0 if scope else 1
        self.blocks, self.links, self.pics, self.by_url = [], [], [], {}
        self.buf, self.spans, self.n, self.last = [], [], 0, ""
        self.kind, self.pre, self.quote = "p", 0, 0
        self.skip = []                       # tags we're inside and ignoring
        self.a = None
        self.title, self.in_title = "", False

    # text ------------------------------------------------------------------------------
    def _base_kind(self):
        return "pre" if self.pre else ("quote" if self.quote else "p")

    def _add(self, s, raw=False):
        if not raw and not self.pre:
            s = WS.sub(" ", s)
            if self.n == 0 or self.last in (" ", "\n"):
                s = s.lstrip(" ")
        if s:
            self.buf.append(s)
            self.n += len(s)
            self.last = s[-1]

    def _trim_space(self):
        if self.last == " " and self.buf:
            self.buf[-1] = self.buf[-1][:-1]
            self.n -= 1
            text = "".join(self.buf)
            self.last = text[-1:] if text else ""

    def _flush(self):
        text = "".join(self.buf)
        spans = self.spans
        self.buf, self.spans, self.n, self.last = [], [], 0, ""
        if self.kind == "pre":
            lead = len(text) - len(text.lstrip("\n"))
            text = text.strip("\n").expandtabs(4)
        else:
            lead = len(text) - len(text.lstrip())
            text = text.strip()
        spans = [(s - lead, e - lead, i, k) for s, e, i, k in spans]
        if not text.strip():
            return
        if self.kind == "li":
            text = "• " + text
            spans = [(s + 2, e + 2, i, k) for s, e, i, k in spans]
        spans = [(max(0, s), min(len(text), e), i, k) for s, e, i, k in spans if e > 0 and s < len(text)]
        self.blocks.append((self.kind, text, spans))
        self.kind = self._base_kind()

    def _link(self, url, label):
        if url not in self.by_url:
            self.by_url[url] = len(self.links)
            self.links.append(Link(url, label))
        return self.by_url[url]

    def _abs(self, href):
        href = (href or "").strip()
        if not href or href.startswith(("javascript:", "mailto:", "tel:", "data:", "#")):
            return None
        url = urllib.parse.urljoin(self.base, href)
        url, _ = urllib.parse.urldefrag(url)
        if not url.startswith(("http://", "https://", "ghostink:")):
            return None
        return url

    # tags ---------------------------------------------------------------------------------
    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "title":
            self.in_title = True
            return
        if tag == "base" and a.get("href"):
            self.base = urllib.parse.urljoin(self.base, a["href"])
            return
        if tag == "body" and self.skip and self.skip[0] == "head":
            self.skip = []                       # <head> never closed
        if self.skip:
            if tag == self.skip[-1]:
                self.skip.append(tag)
            return
        if tag in SKIP_TAGS or (self.drop_chrome and (tag in CHROME_TAGS or a.get("role") in ("navigation",))):
            self.skip.append(tag)
            return
        if self.scope and tag == self.scope:
            self.in_scope += 1
        if not self.in_scope:
            return
        if tag == "a":
            url = self._abs(a.get("href"))
            self.a = (self.n, url) if url else None
        elif tag == "img":
            self._img(a)
        elif tag == "br":
            self._trim_space()
            self._add("\n", raw=True)
        elif tag == "hr":
            self._flush()
            self.blocks.append(("hr", "", []))
        elif tag == "pre":
            self._flush()
            self.pre += 1
            self.kind = "pre"
        elif tag in HEAD_TAGS:
            self._flush()
            self.kind = "h"
        elif tag == "li":
            self._flush()
            self.kind = "li"
        elif tag == "blockquote":
            self._flush()
            self.quote += 1
            self.kind = "quote"
        elif tag in ("td", "th"):
            if self.n and self.last not in (" ", "\n"):
                self._add("  ", raw=True)
                self.last = " "
        elif tag in BLOCK_TAGS:
            if self.n:
                self._flush()

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag in ("a",) and self.a:
            self.a = None

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False
            return
        if self.skip:
            if tag == self.skip[-1]:
                self.skip.pop()
            return
        if self.scope and tag == self.scope and self.in_scope:
            self._flush()
            self.in_scope -= 1
            return
        if not self.in_scope:
            return
        if tag == "a" and self.a:
            start, url = self.a
            self.a = None
            text = "".join(self.buf)
            label = text[start:].strip()
            if not label:
                return
            end = len(text.rstrip(" "))
            had_space = self.last == " "
            if had_space:                        # put the number right after the words
                self.buf = [text[:end]]
                self.n, self.last = end, text[end - 1:end]
            label = label.strip()
            idx = self._link(url, label)
            mark = f"[{idx + 1}]"
            lead = len(text[start:]) - len(text[start:].lstrip(" "))
            self.spans.append((start + lead, end, idx, "a"))
            self.spans.append((end, end + len(mark), idx, "m"))
            self._add(mark, raw=True)
            if had_space:
                self._add(" ", raw=True)
        elif tag == "pre":
            self._flush()
            self.pre = max(0, self.pre - 1)
            self.kind = self._base_kind()
        elif tag == "blockquote":
            self._flush()
            self.quote = max(0, self.quote - 1)
            self.kind = self._base_kind()
        elif tag in HEAD_TAGS:
            self._flush()
            self.kind = self._base_kind()
        elif tag == "li" or tag in BLOCK_TAGS:
            if self.n:
                self._flush()
            if tag == "li":
                self.kind = self._base_kind()

    def handle_data(self, data):
        if self.in_title:
            self.title += data
        elif not self.skip and self.in_scope:
            self._add(data)

    def _img(self, a):
        src = a.get("src") or ""
        for key in ("data-src", "data-lazy-src", "data-original"):
            if a.get(key) and (not src or src.startswith("data:") or "blank" in src or "placeholder" in src
                               or "lazy" in src):
                src = a[key]
        src = _pick_src(src, a.get("srcset") or a.get("data-srcset"))
        if not src or src.startswith("data:"):
            return
        url = urllib.parse.urljoin(self.base, src.strip())
        w, h = _int(a.get("width")), _int(a.get("height"))
        if not (w or h) and url in self.dims:
            w, h, alt0 = self.dims[url]
            a.setdefault("alt", alt0)
        if (w and w < 48) or (h and h < 48):
            return                                         # icons, spacers
        if TRACKER.search(url) or url.lower().split("?")[0].endswith((".svg", ".ico")):
            return
        self._flush()
        self.pics.append(Pic(url, WS.sub(" ", a.get("alt") or "").strip(), w, h))
        self.blocks.append(("img", len(self.pics) - 1, []))

    def close(self):
        super().close()
        self._flush()


class _ImgDims(html.parser.HTMLParser):
    """Every picture's width, height and description, by address."""

    def __init__(self, base):
        super().__init__(convert_charrefs=True)
        self.base, self.dims = base, {}

    def handle_starttag(self, tag, attrs):
        if tag != "img":
            return
        a = dict(attrs)
        w, h = _int(a.get("width")), _int(a.get("height"))
        if not (w or h):
            return
        for key in ("src", "data-src", "data-lazy-src", "data-original"):
            if a.get(key):
                self.dims[urllib.parse.urljoin(self.base, a[key].strip())] = (w, h, a.get("alt") or "")
        for key in ("srcset", "data-srcset"):
            if a.get(key):
                pick = _pick_src("", a[key])
                if pick:
                    self.dims[urllib.parse.urljoin(self.base, pick.strip())] = (w, h, a.get("alt") or "")


def img_dims(html_text, base):
    p = _ImgDims(base)
    try:
        p.feed(html_text)
    except Exception:  # noqa: BLE001
        pass
    return p.dims


def parse(html_text, url, mode="full", scope=None, dims=None):
    p = _Page(url, drop_chrome=mode != "all", scope=scope, dims=dims)
    try:
        p.feed(html_text)
        p.close()
    except Exception as exc:  # noqa: BLE001  html.parser can still trip on the odd page
        log.info("parse trouble on %s: %s", url, exc)
    return Doc(url, WS.sub(" ", p.title).strip(), p.blocks, p.links, p.pics, mode)


class _Results(html.parser.HTMLParser):
    """DuckDuckGo's plain HTML (or lite) results: title, address, snippet."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.items, self.cur, self.grab = [], None, None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = a.get("class") or ""
        if tag == "a" and ("result__a" in cls or "result-link" in cls):
            href = a.get("href") or ""
            if "duckduckgo.com/y.js" in href:         # an ad
                self.cur = None
                return
            self.cur = {"url": _ddg_target(href), "title": "", "snippet": ""}
            self.items.append(self.cur)
            self.grab = "title"
        elif "result__snippet" in cls or "result-snippet" in cls:
            if self.cur is not None:
                self.grab = "snippet"

    def handle_endtag(self, tag):
        if tag in ("a", "td", "div"):
            self.grab = None

    def handle_data(self, data):
        if self.grab and self.cur is not None:
            self.cur[self.grab] += data


def _ddg_target(href):
    full = urllib.parse.urljoin("https://duckduckgo.com/", href)
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(full).query)
    return q.get("uddg", [full])[0]


def results_doc(html_text, url, query=""):
    p = _Results()
    try:
        p.feed(html_text)
    except Exception:  # noqa: BLE001
        pass
    items = [i for i in p.items if i["url"].startswith("http") and i["title"].strip()]
    if not items:
        return None
    doc = Doc(url, f"search: {query}" if query else "search", mode="results")
    for it in items[:30]:
        title = WS.sub(" ", it["title"]).strip()
        idx = len(doc.links)
        doc.links.append(Link(it["url"], title))
        mark = f"[{idx + 1}]"
        doc.blocks.append(("b", title + mark, [(0, len(title), idx, "a"), (len(title), len(title) + len(mark), idx, "m")]))
        host = urllib.parse.urlsplit(it["url"]).hostname or ""
        snip = WS.sub(" ", it["snippet"]).strip()
        doc.blocks.append(("p", host + (" - " + snip if snip else ""), []))
    return doc


def extract(html_text, url, want="auto"):
    """The page as a Doc: the article if we can find it (want=auto/reader), else the
    whole page with menus and footers left out."""
    parts = urllib.parse.urlsplit(url)
    if want != "full" and ("result__a" in html_text or "result-link" in html_text):   # DuckDuckGo's results
        q = urllib.parse.parse_qs(parts.query).get("q", [""])[0]
        doc = results_doc(html_text, url, q)
        if doc:
            return doc
        want = "full"
    if want in ("auto", "reader"):
        doc = None
        if _Readability is not None:
            try:
                rd = _Readability(html_text, url=url)
                doc = parse(rd.summary(html_partial=True), url, "reader", dims=img_dims(html_text, url))
                doc.title = rd.short_title() or doc.title
            except Exception as exc:  # noqa: BLE001
                log.info("readability gave up on %s: %s", url, exc)
                doc = None
        else:
            lower = html_text.lower()
            for tag in ("article", "main"):
                if lower.count("<" + tag) == 1:
                    doc = parse(html_text, url, "reader", scope=tag)
                    break
        if doc is not None and (doc.text_len() >= 400 or want == "reader"):
            if not doc.title:
                doc.title = parse_title(html_text)
            doc.mode = "reader"
            if doc.title and not (doc.blocks and doc.blocks[0][0] == "h"):
                doc.blocks.insert(0, ("h", doc.title, []))          # the headline, at the top
            return doc
    doc = parse(html_text, url, "full")
    if doc.text_len() < 80:
        doc = parse(html_text, url, "all")
    doc.mode = "full"
    return doc


def parse_title(html_text):
    m = re.search(r"<title[^>]*>(.*?)</title>", html_text[:20000], re.I | re.S)
    return html.unescape(WS.sub(" ", m.group(1))).strip() if m else ""


def text_doc(text, url):
    doc = Doc(url, os.path.basename(urllib.parse.urlsplit(url).path) or url, mode="full")
    for chunk in re.split(r"\n\s*\n", text.replace("\r\n", "\n")):
        lines = chunk.split("\n")
        if not chunk.strip():
            continue
        short = len(lines) > 2 and max(len(x) for x in lines[:-1]) < 60
        doc.blocks.append(("pre", chunk.strip("\n"), []) if short else ("p", " ".join(x.strip() for x in lines), []))
    return doc


def note_doc(url, title, lines, links=()):
    """A page of our own: errors, downloads, the start page."""
    doc = Doc(url, title, mode="note")
    doc.blocks.append(("h", title, []))
    for ln in lines:
        doc.blocks.append(("p", ln, []))
    for label, target, heading in links:
        if heading:
            doc.blocks.append(("h", heading, []))
        if target is None:
            doc.blocks.append(("p", label, []))
            continue
        idx = len(doc.links)
        doc.links.append(Link(target, label))
        mark = f"[{idx + 1}]"
        doc.blocks.append(("li", "• " + label + mark, [(2, 2 + len(label), idx, "a"),
                                                       (2 + len(label), 2 + len(label) + len(mark), idx, "m")]))
    return doc


def decode(body, charset):
    if not charset:
        m = re.search(rb"<meta[^>]+charset=[\"']?([\w-]+)", body[:4096], re.I)
        charset = m.group(1).decode("ascii", "replace") if m else "utf-8"
    try:
        return body.decode(charset, errors="replace")
    except LookupError:
        return body.decode("utf-8", errors="replace")


def address_to_url(text):
    """What was typed in the address bar -> a URL (words become a search)."""
    t = text.strip()
    if not t:
        return None
    if t.startswith(("http://", "https://", "ghostink:")):
        return t
    if " " in t or ("." not in t and not t.startswith("localhost")):
        return SEARCH.format(urllib.parse.quote_plus(t))
    return "https://" + t


def _free_name(folder, name):
    name = re.sub(r"[^\w.\- ]+", "_", name).strip() or "download"
    base, ext = os.path.splitext(name)
    path, n = os.path.join(folder, name), 2
    while os.path.exists(path):
        path, n = os.path.join(folder, f"{base} ({n}){ext}"), n + 1
    return path


GAMES_DIR = os.path.expanduser("~/games")
GAME_EXT = (".z1", ".z2", ".z3", ".z4", ".z5", ".z6", ".z7", ".z8", ".zblorb", ".zlb")


CARTS_DIR, SUPER_DIR = os.path.expanduser("~/gameboy"), os.path.expanduser("~/snes")


def destination(name, ctype=""):
    """Where a downloaded file belongs: books, games, cartridges, or Downloads."""
    low = name.lower()
    if ctype == "application/epub+zip" or low.endswith(".epub"):
        return BOOKS_DIR
    if low.endswith(GAME_EXT):
        return GAMES_DIR
    if low.endswith((".gb", ".gbc")):
        return CARTS_DIR
    if low.endswith((".sfc", ".smc")):
        return SUPER_DIR
    return DOWNLOADS


def _human(n):
    return f"{n / 1e6:.1f} MB" if n >= 1e6 else f"{max(1, n // 1000)} KB"


# --- page layout -------------------------------------------------------------------------
class WebLayout:
    """A Doc cut into pages of `rows` lines, `cols` letters wide. A picture takes
    a fixed number of lines, so the text never moves when it loads."""

    def __init__(self, doc, cols, rows):
        self.cols, self.rows = cols, rows
        items = []                 # ("t", text, bold, pos, prefix, spans) / ("img", i, nrows, pos) / ("hr", pos)
        prev = None
        for b, (kind, text, spans) in enumerate(doc.blocks):
            if kind == "img":
                n = self._pic_rows(doc.pics[text])
                if items and items[-1][0] in ("t", "img") and (items[-1][0] == "img" or items[-1][1]):
                    items.append(("t", "", False, (b, 0), 0, []))
                items.append(("img", text, n, (b, 0)))
                prev = kind
                continue
            if kind == "hr":
                items.append(("hr", (b, 0)))
                prev = kind
                continue
            bold = kind in ("h", "b")
            same_run = kind == prev and kind in ("li", "quote", "pre")
            if (items and items[-1][0] in ("t", "img") and (items[-1][0] == "img" or items[-1][1])
                    and not same_run and not (prev == "b" and kind == "p")):
                items.append(("t", "", False, (b, 0), 0, []))          # a blank line between blocks
            hang = 2 if kind in ("li", "quote") else 0
            if kind == "pre":
                lines = _hard(text, cols)
            else:
                first = wrap_offsets(text, cols - (2 if kind == "quote" else 0))
                lines = []
                for k, (ln, off) in enumerate(first):
                    lines.append((ln, off))
                if kind == "li" and len(lines) > 1:       # hanging indent under the bullet
                    rest = wrap_offsets(text[lines[0][1] + len(lines[0][0]):].lstrip(), cols - 2)
                    base = lines[0][1] + len(lines[0][0])
                    base += len(text[base:]) - len(text[base:].lstrip())
                    lines = [lines[0]] + [(ln, base + off) for ln, off in rest]
            for k, (ln, off) in enumerate(lines):
                prefix = (2 if kind == "quote" else 0) + (hang if kind == "li" and k > 0 else 0)
                on = [(max(s, off) - off + prefix, min(e, off + len(ln)) - off + prefix, i, t)
                      for s, e, i, t in spans if s < off + len(ln) and e > off]
                items.append(("t", ln, bold, (b, off), prefix, on))
            if kind == "h":
                items.append(("t", "", False, (b, len(text)), 0, []))
            prev = kind
        self.pages, page, used = [], [], 0
        for it in items:
            need = it[2] if it[0] == "img" else 1
            if used + need > rows and page:
                self.pages.append(page)
                page, used = [], 0
            if not page and it[0] == "t" and not it[1]:
                continue                                  # no blank line at the top of a page
            page.append(it)
            used += need
        if page:
            self.pages.append(page)
        if not self.pages:
            self.pages = [[("t", "", False, (0, 0), 0, [])]]
        self.starts = [p[0][3] if p[0][0] == "img" else (p[0][1] if p[0][0] == "hr" else p[0][3])
                       for p in self.pages]

    def _pic_rows(self, pic):
        width = self.cols * CELL_W
        page_h = self.rows * LINE_H
        if pic.w and pic.h:
            h = pic.h * min(1.0, width / pic.w)
        else:
            h = width * 0.6
        h = max(3 * LINE_H, min(h, page_h * 0.5))
        return max(4, min(self.rows - 1, int(h // LINE_H) + 2))      # + a line for the caption

    def page_for(self, pos):
        return max(0, bisect.bisect_right(self.starts, tuple(pos)) - 1)


def _hard(text, cols):
    out, off = [], 0
    for raw in text.split("\n"):
        if not raw:
            out.append(("", off))
        for i in range(0, len(raw), cols):
            out.append((raw[i:i + cols], off + i))
        off += len(raw) + 1
    return out


# --- pictures ------------------------------------------------------------------------------
class Pictures:
    """Fetches pictures in the background, within a size limit, and keeps them
    small enough for a panel. get(url): None (not asked), "loading", ("ok", img),
    ("big", bytes) or ("fail", why). One of these serves every Web window."""

    _one = None

    @classmethod
    def shared(cls, max_bytes):
        if cls._one is None:
            cls._one = cls(max_bytes)
        cls._one.max_bytes = max_bytes
        return cls._one

    def __init__(self, max_bytes):
        self.max_bytes = max_bytes
        self.listeners = []
        self.status = {}
        self.order = []
        self.q = queue.Queue()
        self.lock = threading.Lock()
        for _ in range(2):
            threading.Thread(target=self._work, daemon=True).start()

    def want(self, url, force=False):
        with self.lock:
            st = self.status.get(url)
            if st == "loading" or (isinstance(st, tuple) and st[0] == "ok"):
                return
            if st is not None and not force:
                return
            self.status[url] = "loading"
        self.q.put((url, force))

    def get(self, url):
        with self.lock:
            return self.status.get(url)

    def put(self, url, data):
        """A picture we already have the bytes of (an image opened as a page)."""
        self._finish(url, self._decode(data))

    def _work(self):
        while True:
            url, force = self.q.get()
            try:
                result = self._fetch(url, PIC_HARD_MAX if force else self.max_bytes)
            except Exception as exc:  # noqa: BLE001
                result = ("fail", str(exc)[:40])
            self._finish(url, result)

    def _finish(self, url, result):
        with self.lock:
            self.status[url] = result
            if isinstance(result, tuple) and result[0] == "ok":
                self.order.append(url)
                while len(self.order) > 60:                   # keep memory in check
                    self.status.pop(self.order.pop(0), None)
        for fn in list(self.listeners):
            fn(url)

    def _fetch(self, url, limit):
        req = urllib.request.Request(url, headers=dict(HEADERS, Accept="image/*,*/*;q=0.5"))
        with urllib.request.urlopen(req, timeout=20) as r:
            length = int(r.headers.get("Content-Length") or 0)
            if length > limit:
                return ("big", length)
            data = r.read(limit + 1)
        if len(data) > limit:
            return ("big", length or len(data))
        return self._decode(data)

    @staticmethod
    def _decode(data):
        try:
            im = Image.open(io.BytesIO(data))
            if im.size[0] * im.size[1] > PIC_PIXELS:
                return ("big", len(data))
            im.draft("L", (900, 900))                          # JPEGs decode smaller, faster
            im = im.convert("RGBA") if im.mode in ("P", "LA", "PA") else im
            if im.mode == "RGBA":
                bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
                bg.alpha_composite(im)
                im = bg
            im = im.convert("L")
            im.thumbnail((1000, 1000))
            return ("ok", im)
        except Exception as exc:  # noqa: BLE001  not a picture PIL knows
            return ("fail", type(exc).__name__)


GHOST_LINES = {
    "big": [("eating", "Ghostie ate this picture."), ("mischievous", "Ghostie hid this one."),
            ("content", "Too big to haunt.")],
    "fail": [("spooked", "This one vanished."), ("sad", "It wouldn't load."), ("glitched", "Picture glitched out.")],
    "off": [("sleepy", "Pictures are off."), ("content", "Pictures are napping.")],
}


def ghost_card(img, d, box, sprites, url, why, detail="", alt=""):
    """Ghostie standing in for a picture: same slot, tidy frame, a line of why."""
    x0, y0, x1, y1 = box
    for (a, b, c, e) in ((x0, y0, x1 + 1, y0 + 1), (x0, y1, x1 + 1, y1 + 1),
                         (x0, y0, x0 + 1, y1 + 1), (x1, y0, x1 + 1, y1 + 1)):
        checker(img, (a, b, c, e))
    choices = GHOST_LINES.get(why, GHOST_LINES["fail"])
    mood, line = choices[int(hashlib.md5(url.encode()).hexdigest(), 16) % len(choices)]
    h = y1 - y0
    scale = max(1, min(3, (h - 14) // 22))
    from .pet import draw_ghost
    gx, gy = x0 + 10, y0 + (h - 20 * scale) // 2 + 2
    draw_ghost(img, sprites, mood, gx, gy, scale=scale)
    tx = gx + 16 * scale + 14
    room = max(4, (x1 - tx - 4) // CELL_W)
    lines = [(line, F12B)]
    if detail:
        lines.append((detail, F12))
    if alt:
        lines.append((f"({alt})", F12))
    ty = y0 + (h - 14 * len(lines)) // 2
    for text, font in lines:
        d.text((tx, ty), text[:room], font=font, fill=B)
        ty += 14


def draw_picture(img, d, box, im, alt):
    """A loaded picture, fitted into its slot and dithered as a photo."""
    x0, y0, x1, y1 = box
    cap = 13 if alt else 0
    w, h = x1 - x0, y1 - y0 - cap
    if w < 8 or h < 8:
        return
    scale = min(w / im.width, h / im.height, 2.0)
    size = (max(1, int(im.width * scale)), max(1, int(im.height * scale)))
    pic = ImageOps.autocontrast(im.resize(size, Image.LANCZOS), cutoff=1).convert("1")
    px, py = x0 + (w - size[0]) // 2, y0 + (h - size[1]) // 2
    img.paste(pic, (px, py))
    d.rectangle([px - 1, py - 1, px + size[0], py + size[1]], outline=B)
    if alt:
        room = max(4, w // CELL_W)
        d.text(((x0 + x1) // 2, y1 - 12), alt[:room], font=F12, fill=B, anchor="ma")


# --- the app ---------------------------------------------------------------------------------
def load_state():
    try:
        with open(STATE_PATH, encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict):
            data.setdefault("bookmarks", [])
            data.setdefault("history", [])
            return data
    except (OSError, ValueError):
        pass
    return {"bookmarks": [{"title": t, "url": u} for t, u in START_LINKS], "history": []}


class WebApp(App):
    title = "web"
    kind = "web"
    named = True

    def __init__(self, shell, url=None):
        super().__init__(shell)
        cfg = getattr(shell, "cfg", None)
        self.images = str(getattr(cfg, "web_images", "on")).lower() not in ("off", "no", "0", "false")
        kb = int(getattr(cfg, "web_image_kb", 1500) or 1500)
        self.search = str(getattr(cfg, "web_search", "") or SEARCH)
        self.state = load_state()
        self.pictures = Pictures.shared(kb * 1000)
        self.pictures.listeners.append(self._pic_changed)
        self.doc = None
        self.pos = (0, 0)
        self.back = []                 # [(doc, pos)]
        self.view = "page"             # page | address
        self.typed, self.typed_kind = "", "go"
        self.num = ""
        self.sel_link = None
        self.loading = None
        self.gen = 0
        self.incoming = None
        self.lock = threading.Lock()
        self.layouts = {}
        self._last_layout = None
        self.last_page = 0
        self._hits = []
        self._visible_pics = set()
        self._pics_dirty = 0.0
        self._drawn_pics = 0.0
        self.spread = False
        self.want = "auto"
        self.go(url or "ghostink:start")

    # -- names -----------------------------------------------------------------------------
    def name(self):
        if self.loading and not self.doc:
            return "loading..."
        return (self.doc.title or self.doc.host()) if self.doc else "web"

    @property
    def esc_closes(self):
        return self.view == "page" and not self.num and not self.loading and self.sel_link is None

    def hint(self):
        if self.view == "address":
            return "enter: go  esc: cancel"
        if self.num:
            return f"link {self.num}_  enter: go  esc: no"
        return "g: go  /: search  bksp: back"

    def can_spread(self):
        return self.view == "page" and self.doc is not None

    # -- going places --------------------------------------------------------------------
    def go(self, url, remember=True, want="auto"):
        if url.startswith("ghostink:"):
            self._internal(url, remember)
            return
        if remember and self.doc is not None:
            self._push()
        self.gen += 1
        gen = self.gen
        self.loading = url
        self.want = want
        self.num, self.sel_link = "", None
        threading.Thread(target=self._load, args=(url, gen, want), daemon=True).start()
        self.shell.dirty()

    def _push(self):
        self.back.append((self.doc, self.pos))
        del self.back[:-30]

    def _internal(self, url, remember):
        what = url.split(":", 2)[1]
        if what == "reader":
            path = url.split(":", 2)[2]
            self.shell.open_reader(path)
            return
        if what == "game":
            from .adventures import play
            play(self.shell, url.split(":", 2)[2])
            return
        if what == "cart":
            self.shell.open_app("gameboo", path=url.split(":", 2)[2])
            return
        if remember and self.doc is not None:
            self._push()
        st = self.state
        if what == "bookmarks":
            links = [(b["title"] or b["url"], b["url"], None) for b in st["bookmarks"]]
            doc = note_doc(url, "Bookmarks", [] if links else ["None yet. Press b on a page to keep it here."],
                           links)
        elif what == "history":
            links = [(h["title"] or h["url"], h["url"], None) for h in reversed(st["history"][-60:])]
            doc = note_doc(url, "History", [] if links else ["Nowhere yet."], links)
        else:
            links = [(b["title"] or b["url"], b["url"], "Bookmarks" if i == 0 else None)
                     for i, b in enumerate(st["bookmarks"][:12])]
            recent = [(h["title"] or h["url"], h["url"], "Recently" if i == 0 else None)
                      for i, h in enumerate(reversed(st["history"][-6:]))]
            doc = note_doc("ghostink:start", "Ghostie's web",
                           ["g: type an address   /: search the web", "Type a link's number and press Enter,"
                            " or Tab to it. Backspace goes back."], links + recent)
        self._show(doc)

    def _load(self, url, gen, want):
        try:
            doc, raw = self._fetch_doc(url, want)
        except urllib.error.HTTPError as exc:
            doc, raw = note_doc(url, "That page said no", [f"{exc.code} {exc.reason}", url,
                                                           "r: try again   o: open in a real browser"]), None
        except Exception as exc:  # noqa: BLE001  DNS, TLS, timeouts, offline
            reason = getattr(exc, "reason", exc)
            doc, raw = note_doc(url, "Couldn't get there", [str(reason)[:120], url,
                                                            "r: try again   o: open in a real browser"]), None
        with self.lock:
            if gen == self.gen:
                self.incoming = (doc, raw)

    def _fetch_doc(self, url, want):
        req = urllib.request.Request(url, headers=HEADERS)
        with urllib.request.urlopen(req, timeout=25) as r:
            final = r.geturl()
            ctype = r.headers.get_content_type()
            charset = r.headers.get_content_charset()
            name = os.path.basename(urllib.parse.unquote(urllib.parse.urlsplit(final).path)) or "download"
            if ctype in ("text/html", "application/xhtml+xml") or (ctype == "text/plain" and
                                                                     not name.endswith(".epub")):
                body = r.read(MAX_PAGE)
                text = decode(body, charset)
                if ctype == "text/plain":
                    return text_doc(text, final), None
                return extract(text, final, want), None
            if ctype.startswith("image/"):
                data = r.read(PIC_HARD_MAX + 1)
                doc = Doc(final, name, [("img", 0, [])], [], [Pic(final, name)], "full")
                return doc, data
            folder = destination(name, ctype)
            os.makedirs(folder, exist_ok=True)
            path = _free_name(folder, name)
            size = 0
            with open(path + ".part", "wb") as fh:
                while size < MAX_DOWNLOAD:
                    chunk = r.read(256 * 1024)
                    if not chunk:
                        break
                    fh.write(chunk)
                    size += len(chunk)
            os.replace(path + ".part", path)
        if folder == GAMES_DIR:
            return note_doc(final, "Saved to your games", [f"{os.path.basename(path)} ({_human(size)}) is in ~/games."],
                            [("Play it now", f"ghostink:game:{path}", None)]), None
        if folder in (CARTS_DIR, SUPER_DIR):
            return note_doc(final, "Saved to your cartridges", [f"{os.path.basename(path)} ({_human(size)}) is in ~/{os.path.basename(folder)}."],
                            [("Play it now", f"ghostink:cart:{path}", None)]), None
        if folder == BOOKS_DIR:
            return note_doc(final, "Saved to your books", [f"{os.path.basename(path)} ({_human(size)}) is in ~/books."],
                            [("Read it now", f"ghostink:reader:{path}", None)]), None
        return note_doc(final, "Downloaded", [f"{os.path.basename(path)} ({_human(size)})", f"is in {DOWNLOADS}.",
                                              "Ghostie can't show this kind of file."]), None

    def _show(self, doc, raw=None, pos=(0, 0)):
        if doc is not None and doc is not getattr(self, "doc", None):
            from ..club import earn
            earn.event("web")                        # Dead Air: Signal for reading, and cards in the page
        self.doc = doc
        self.pos = pos
        self.layouts = {}
        self._last_layout = None
        self.loading = None
        self.num, self.sel_link = "", None
        if raw is not None and doc.pics:
            self.pictures.put(doc.pics[0].url, raw)
        if not doc.url.startswith("ghostink:") and doc.mode != "note":
            h = self.state["history"]
            h[:] = [x for x in h if x["url"] != doc.url][-199:]
            h.append({"title": doc.title, "url": doc.url, "t": int(time.time())})
            self._save()
        self.shell.dirty()

    def _save(self):
        try:
            os.makedirs(os.path.dirname(STATE_PATH), exist_ok=True)
            tmp = STATE_PATH + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(self.state, fh)
            os.replace(tmp, STATE_PATH)
        except OSError as exc:
            log.warning("couldn't save web state: %s", exc)

    def open_doc(self, doc):
        """Show a page we already have (a post from a feed, say); Backspace comes back."""
        if self.doc is not None:
            self._push()
        self.gen += 1
        self._show(doc)

    def go_back(self):
        if self.loading:
            self.gen += 1
            self.loading = None
            self.shell.dirty()
            return
        if not self.back:
            self.shell.say(["Nowhere to go back to."], 4)
            return
        doc, pos = self.back.pop()
        self._show(doc, pos=pos)

    def follow(self, idx):
        if self.doc and 0 <= idx < len(self.doc.links):
            self.go(self.doc.links[idx].url)

    def toggle_bookmark(self):
        if not self.doc or self.doc.url.startswith("ghostink:"):
            return
        marks = self.state["bookmarks"]
        if any(b["url"] == self.doc.url for b in marks):
            marks[:] = [b for b in marks if b["url"] != self.doc.url]
            self.shell.say(["Bookmark gone."], 4)
        else:
            marks.insert(0, {"title": self.doc.title or self.doc.host(), "url": self.doc.url})
            self.shell.say(["Bookmarked.", "m shows them all."], 4)
        self._save()

    def open_elsewhere(self, how):
        if not self.doc or self.doc.url.startswith("ghostink:"):
            return
        url = self.doc.url
        if how == "text":
            for prog in ("w3m", "lynx"):
                if shutil.which(prog):
                    self.shell.open_command(prog, [prog, url], prog)
                    return
            self.shell.say(["No w3m or Lynx yet.", "Apps > Add programs", "has them."], 8)
            return
        for prog, args in (("netsurf-gtk3", []), ("netsurf-gtk", []), ("netsurf", []),
                           ("chromium", ["--disable-smooth-scrolling"]),
                           ("chromium-browser", ["--disable-smooth-scrolling"]), ("firefox", [])):
            if shutil.which(prog):
                self.shell.open_window(prog, [prog, *args, url], prog)
                return
        self.shell.say(["No browser to open", "it in. Apps > Add", "programs has some."], 8)

    # -- pictures ----------------------------------------------------------------------------
    def _pic_changed(self, url):
        if self.doc and any(p.url == url for i, p in enumerate(self.doc.pics) if i in self._visible_pics):
            self._pics_dirty = time.monotonic()

    def _want_pics(self, indices, force=False):
        for i in indices:
            p = self.doc.pics[i]
            if self.images or force:
                self.pictures.want(p.url, force=force)

    # -- pages ---------------------------------------------------------------------------------
    @staticmethod
    def page_area(size):
        return max(40, size[0] - 38), max(26, size[1] - 48)

    def layout(self, w, h):
        key = (max(10, w // CELL_W), max(4, h // LINE_H))
        if key not in self.layouts:
            self.layouts[key] = WebLayout(self.doc, *key)
        return self.layouts[key]

    def _turn(self, n):
        lay = self._last_layout
        if lay is None:
            return
        i = lay.page_for(self.pos)
        k = i + n * (2 if self.spread else 1)
        if self.spread and k >= len(lay.starts):
            return
        k = max(0, min(len(lay.starts) - 1, k))
        if k == i and n > 0:
            return
        self.pos = lay.starts[k]
        self.last_page = k
        self.sel_link = None

    def _links_on_page(self):
        lay = self._last_layout
        if lay is None:
            return []
        seen = []
        for it in lay.pages[lay.page_for(self.pos)]:
            if it[0] == "t":
                for _, _, idx, kind in it[5]:
                    if kind == "a" and idx not in seen:
                        seen.append(idx)
        return seen

    # -- input -----------------------------------------------------------------------------------
    def key(self, ev):
        name, ch = ev.name, ev.char
        if self.view == "address":
            if name == "enter":
                url = address_to_url(self.typed) if self.typed_kind == "go" else (
                    self.search.format(urllib.parse.quote_plus(self.typed.strip())) if self.typed.strip() else None)
                self.view = "page"
                if url:
                    self.go(url)
            elif name == "esc":
                self.view = "page"
            elif name == "backspace":
                self.typed = self.typed[:-1]
            elif ev.ctrl and name == "u":
                self.typed = ""
            elif ch is not None and not ev.ctrl and not ev.alt:
                self.typed += ch
            else:
                return False
            return True
        if (ev.ctrl and name == "l") or (name == "g" and not ev.ctrl and not ev.alt):
            self.view, self.typed, self.typed_kind = "address", "", "go"
            return True
        if ch == "/" and not ev.ctrl:
            self.view, self.typed, self.typed_kind = "address", "", "search"
            return True
        if ev.ctrl or ev.alt:
            return False
        if ch is not None and ch.isdigit():
            self.num = (self.num + ch)[-4:]
            return True
        if name == "esc":
            if self.num or self.sel_link is not None:
                self.num, self.sel_link = "", None
                return True
            if self.loading:
                self.gen += 1
                self.loading = None
                return True
            return False
        if name == "enter":
            if self.num:
                n = int(self.num) - 1
                self.num = ""
                if self.doc and 0 <= n < len(self.doc.links):
                    self.follow(n)
                else:
                    self.shell.say(["No link with", "that number."], 4)
            elif self.sel_link is not None:
                self.follow(self.sel_link)
            else:
                self._turn(1)
            return True
        if name == "tab":
            links = self._links_on_page()
            if links:
                if self.sel_link in links:
                    i = links.index(self.sel_link) + (-1 if ev.shift else 1)
                    self.sel_link = links[i % len(links)]
                else:
                    self.sel_link = links[-1 if ev.shift else 0]
            return True
        if name == "backspace":
            if self.num:
                self.num = self.num[:-1]
            else:
                self.go_back()
            return True
        if name in ("space", "right", "down", "pagedown"):
            self._turn(1)
        elif name in ("left", "up", "pageup"):
            self._turn(-1)
        elif name == "home" and self._last_layout:
            self.pos = self._last_layout.starts[0]
        elif name == "end" and self._last_layout:
            self.pos = self._last_layout.starts[-1]
        elif ch == "b":
            self.toggle_bookmark()
        elif ch == "m":
            self.go("ghostink:bookmarks")
        elif ch == "h":
            self.go("ghostink:history")
        elif ch == "s":
            self.go("ghostink:start")
        elif ch == "r" and self.doc and not self.doc.url.startswith("ghostink:"):
            self.go(self.doc.url, remember=False, want=self.want)
        elif ch == "f" and self.doc and not self.doc.url.startswith("ghostink:"):
            self.go(self.doc.url, remember=False, want="reader" if self.doc.mode == "full" else "full")
        elif ch == "i" and self.doc:
            self._want_pics(self._visible_pics, force=True)
        elif ch == "o":
            self.open_elsewhere("gui")
        elif ch == "w":
            self.open_elsewhere("text")
        else:
            return False
        return True

    def mouse(self, kind, x, y, button=""):
        if kind != "down" or button != "left" or self.view != "page":
            return kind == "down"
        for (bx0, by0, bx1, by1), what, idx in self._hits:
            if bx0 <= x <= bx1 and by0 <= y <= by1:
                if what == "link":
                    self.follow(idx)
                else:
                    self._want_pics([idx], force=True)
                return True
        self._turn(1 if x > getattr(self, "_box_w", 0) // 2 else -1)
        return True

    def wheel(self, steps, x, y):
        self._turn(-steps)
        return True

    def tick(self, now):
        with self.lock:
            got, self.incoming = self.incoming, None
        if got:
            self._show(*got)
            return True
        if self._pics_dirty and self._pics_dirty > self._drawn_pics and time.monotonic() - self._pics_dirty > 1.2:
            self._drawn_pics = time.monotonic()
            return True                       # pictures arrived: one redraw for the batch
        return False

    def close(self):
        self.gen += 1
        if self._pic_changed in self.pictures.listeners:
            self.pictures.listeners.remove(self._pic_changed)
        self._save()

    # -- drawing --------------------------------------------------------------------------------
    def _draw_page(self, img, d, page, x0, y0, x1, focused, origin):
        ox, oy = origin
        hits = []
        y = y0
        for it in page:
            if it[0] == "img":
                idx, n = it[1], it[2]
                box = (x0, y, x1, y + n * LINE_H - 5)
                self._visible_pics.add(idx)
                pic = self.doc.pics[idx]
                st = self.pictures.get(pic.url)
                if isinstance(st, tuple) and st[0] == "ok":
                    draw_picture(img, d, box, st[1], pic.alt)
                elif st == "loading":
                    checker(img, (x0, y, x1 + 1, y + 1))
                    checker(img, (x0, box[3], x1 + 1, box[3] + 1))
                    d.text(((x0 + x1) // 2, (y + box[3]) // 2 - 6), "a picture is on its way...", font=F12,
                           fill=B, anchor="ma")
                else:
                    if st is None and not self.images:
                        why, detail = "off", "i: show it"
                    elif isinstance(st, tuple) and st[0] == "big":
                        why, detail = "big", f"{_human(st[1])} · click or i: load it"
                    else:
                        why, detail = "fail", (st[1] if isinstance(st, tuple) else "")
                    ghost_card(img, d, box, self.shell.sprites, pic.url, why, detail, pic.alt)
                    hits.append(((box[0] - ox, box[1] - oy, box[2] - ox, box[3] - oy), "pic", idx))
                y += n * LINE_H
                continue
            if it[0] == "hr":
                for xx in range(x0 + 20, x1 - 20, 4):
                    d.point((xx, y + 6), fill=B)
                y += LINE_H
                continue
            _, text, bold, _, prefix, spans = it
            if prefix == 2 and text and not text.startswith("•") and self.doc.blocks[it[3][0]][0] == "quote":
                d.line([x0 + 2, y - 1, x0 + 2, y + LINE_H - 2], fill=B)
            cuts = sorted({0, len(text) + prefix, *[c for s, e, _, _ in spans for c in (s, e)]})
            style = {}
            for s, e, idx, k in spans:
                for c in range(s, e):
                    style[c] = (k, idx)
            for a, b in zip(cuts, cuts[1:]):
                seg = (" " * prefix + text)[a:b]
                if not seg:
                    continue
                k, idx = style.get(a, (None, None))
                sx = x0 + a * CELL_W
                ink = B
                if k == "a" and focused and idx == self.sel_link:
                    d.rectangle([sx - 1, y - 1, x0 + b * CELL_W, y + 12], fill=B)
                    ink = Wt
                if bold:
                    gfx.bold_text(d, (sx, y), seg, fill=ink)
                else:
                    d.text((sx, y), seg, font=F12, fill=ink)
                if k == "a":
                    d.line([sx, y + 12, x0 + b * CELL_W - 1, y + 12], fill=B)
                    hits.append(((sx - ox - 1, y - oy - 1, x0 + b * CELL_W - ox, y + 13 - oy), "link", idx))
            y += LINE_H
        return hits

    def draw(self, img, d, box, focused):
        x0, y0, x1, y1 = box
        self._box_w = x1 - x0
        self._visible_pics = set()
        self._drawn_pics = time.monotonic()
        if self.doc is None:
            self._loading_card(img, d, box)
            return
        lay = self.layout(x1 - x0, y1 - y0 - 14)
        self._last_layout = lay
        i = lay.page_for(self.pos)
        self.last_page = i
        self._hits = self._draw_page(img, d, lay.pages[i], x0, y0, x1, focused, (x0, y0))
        self._want_pics(sorted(self._visible_pics))
        for j in range(i + 1, min(i + 2, len(lay.pages))):          # and the next page's, ahead of time
            self._want_pics([it[1] for it in lay.pages[j] if it[0] == "img"])
        # footer: where we are, which page, what's happening
        d.line([x0, y1 - 15, x1, y1 - 15], fill=B)
        right = f"{i + 1}/{len(lay.pages)}"
        if self.loading:
            left = "loading " + (urllib.parse.urlsplit(self.loading).hostname or self.loading) + "..."
        elif self.num:
            n = int(self.num) - 1
            target = self.doc.links[n].text if 0 <= n < len(self.doc.links) else "no such link"
            left = f"link {self.num}: {target}"
        elif self.sel_link is not None:
            left = "→ " + self.doc.links[self.sel_link].url
        else:
            mode = {"reader": "article", "full": "whole page", "results": "results"}.get(self.doc.mode, "")
            left = self.doc.host() + (f" · {mode}" if mode and self.doc.host() else "")
        rw = int(d.textlength(right, font=F12B))
        d.text((x1, y1 - 12), right, font=F12B, fill=B, anchor="ra")
        d.text((x0, y1 - 12), left[: max(0, (x1 - x0 - rw - 10) // CELL_W)], font=F12, fill=B)
        if any(b["url"] == self.doc.url for b in self.state["bookmarks"]):
            d.polygon([(x1 - 5, y0 - 2), (x1 + 4, y0 - 2), (x1 + 4, y0 + 7)], fill=B)
        if self.view == "address":
            self._address_bar(img, d, box)

    def _loading_card(self, img, d, box):
        x0, y0, x1, y1 = box
        from .pet import draw_ghost
        draw_ghost(img, self.shell.sprites, "content", (x0 + x1) // 2 - 16, (y0 + y1) // 2 - 40, scale=2)
        d.text(((x0 + x1) // 2, (y0 + y1) // 2 + 10), "fetching...", font=F12B, fill=B, anchor="ma")

    def _address_bar(self, img, d, box):
        x0, y0, x1, y1 = box
        label = "GO TO" if self.typed_kind == "go" else "SEARCH"
        d.rectangle([x0 - 4, y0 - 4, x1 + 4, y0 + 34], fill=Wt)
        d.rectangle([x0 - 2, y0 - 2, x1 + 2, y0 + 32], outline=B)
        d.rectangle([x0 - 2, y0 - 2, x0 + 8 + int(d.textlength(label, font=F12B)), y0 + 13], fill=B)
        d.text((x0 + 3, y0), label, font=F12B, fill=Wt)
        tip = "words search, an address goes" if self.typed_kind == "go" else "DuckDuckGo, plain HTML"
        d.text((x1 - 2, y0), tip, font=F12, fill=B, anchor="ra")
        room = max(4, (x1 - x0 - 12) // CELL_W)
        shown = (self.typed + "_")[-room:]
        d.rectangle([x0 + 2, y0 + 16, x1 - 2, y0 + 29], outline=B)
        d.text((x0 + 5, y0 + 17), shown, font=F12, fill=B)

    def draw_book_page(self, img, d, size, slot, side, other_size=None):
        """One page of a long read open across two panels (see the reader's)."""
        W, H = size
        gfx.rpg_box(d, (4, 4, W - 6, H - 6))
        x0, y0, x1, y1 = 18, 22, W - 20, H - 26
        if not self.can_spread():
            d.text(((x0 + x1) // 2, (y0 + y1) // 2), "open a page first", font=F12B, fill=B, anchor="ma")
            return
        a, b = self.page_area(size), self.page_area(other_size or size)
        lay = self.layout(min(a[0], b[0]), min(a[1], b[1]))
        self._last_layout = lay
        first = lay.page_for(self.pos)
        self.last_page = first
        i = first + slot
        if side == "left":
            d.text((x0, 9), (self.doc.title or self.doc.host())[: (x1 - x0) // CELL_W], font=F12B, fill=B)
        else:
            d.text((x1, 9), self.doc.host()[: (x1 - x0) // CELL_W], font=F12, fill=B, anchor="ra")
        if i >= len(lay.pages):
            gfx.big_text(img, ((x0 + x1) // 2, (y0 + y1) // 2 - 18), "THE END", scale=2)
            return
        if slot == 0:
            self._visible_pics = set()
        self._draw_page(img, d, lay.pages[i], x0, y0, x1, False, (x0, y0))
        self._want_pics(sorted(self._visible_pics))
        d.text(((x0 + x1) // 2, H - 22), f"- {i + 1} -", font=F12B, fill=B, anchor="ma")
        if side == "left":
            segments(d, x0, H - 18, 20, max(1, round(20 * (i + 1) / len(lay.pages))), w=4, h=5)
        else:
            d.text((x1, H - 21), "esc: close", font=F12, fill=B, anchor="ra")
