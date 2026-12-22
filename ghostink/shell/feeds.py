"""Feeds: RSS and Atom, read as pages.

Feeds and what you've read live in ~/.local/share/ghostink/feeds.json. They're
fetched when you open the app and every half hour while it's open. A post
opens in the Web app: straight from the feed when the feed carries the whole
post (so it reads offline too), otherwise from the site.

Keys: Enter open, a add a feed (a site's address is fine: its feed is found),
d d remove a feed, r refresh, m mark all read, Esc back.
"""

import html
import json
import logging
import os
import re
import time
import urllib.parse
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime

from .appbase import App
from .gfx import B, F12
from .widgets import Fetcher, LineInput, ListView, get

log = logging.getLogger("ghostink.feeds")

STATE_PATH = os.path.expanduser("~/.local/share/ghostink/feeds.json")
DEFAULT_FEEDS = [{"url": "https://hackaday.com/blog/feed/", "title": "Hackaday"}]
KEEP = 60
EVERY_S = 30 * 60
CONTENT_NS = "{http://purl.org/rss/1.0/modules/content/}encoded"


def _local(tag):
    return tag.rsplit("}", 1)[-1].lower()


def _text(el, *names):
    for child in el:
        if _local(child.tag) in names and (child.text or "").strip():
            return child.text.strip()
    return ""


def _when(s):
    if not s:
        return 0
    try:
        return int(parsedate_to_datetime(s).timestamp())
    except (TypeError, ValueError, IndexError):
        pass
    try:
        from datetime import datetime
        return int(datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp())
    except ValueError:
        return 0


def parse_feed(data, url):
    """bytes -> (title, [item dicts]). Raises ValueError if it isn't a feed."""
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise ValueError("not a feed") from exc
    if _local(root.tag) not in ("rss", "feed", "rdf"):
        raise ValueError("not a feed")
    title, items = "", []
    for el in root.iter():
        name = _local(el.tag)
        if name in ("channel",) or (name == "feed" and el is root):
            title = title or _text(el, "title")
        if name not in ("item", "entry"):
            continue
        link = ""
        for child in el:
            if _local(child.tag) == "link":
                href = child.get("href")
                if href and child.get("rel", "alternate") == "alternate":
                    link = href
                    break
                if not href and (child.text or "").strip():
                    link = child.text.strip()
                    break
        body = ""
        for child in el:
            if child.tag == CONTENT_NS or _local(child.tag) == "content":
                body = (child.text or "").strip()
                if body:
                    break
        summary = _text(el, "description", "summary")
        items.append({
            "id": _text(el, "guid", "id") or link or _text(el, "title"),
            "title": html.unescape(re.sub(r"<[^>]+>", "", _text(el, "title"))).strip() or "(untitled)",
            "link": urllib.parse.urljoin(url, link) if link else "",
            "when": _when(_text(el, "pubdate", "published", "updated", "date")),
            "html": body or summary,
        })
    if title == "" and _local(root.tag) == "rdf":
        for el in root.iter():
            if _local(el.tag) == "channel":
                title = _text(el, "title")
    return html.unescape(title) or urllib.parse.urlsplit(url).hostname or url, items


def discover(page_html, base):
    """A site's own feed, from its <link rel="alternate"> tags."""
    for m in re.finditer(r"<link\b[^>]*>", page_html, re.I):
        tag = m.group(0)
        if re.search(r"rel=[\"']?alternate", tag, re.I) and re.search(r"(rss|atom)\+xml", tag, re.I):
            href = re.search(r"href=[\"']([^\"']+)", tag, re.I)
            if href:
                return urllib.parse.urljoin(base, html.unescape(href.group(1)))
    return None


def fetch(url):
    """(feed url, title, items): follows a site's address to its feed if need be."""
    data = get(url, {"Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, */*"})
    try:
        title, items = parse_feed(data, url)
        return url, title, items
    except ValueError:
        found = discover(data[:200000].decode("utf-8", "replace"), url)
        if not found:
            raise ValueError("no feed found there") from None
        title, items = parse_feed(get(found), found)
        return found, title, items


def load_state():
    try:
        with open(STATE_PATH, encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict):
            data.setdefault("feeds", [])
            data.setdefault("items", {})
            return data
    except (OSError, ValueError):
        pass
    return {"feeds": [dict(f) for f in DEFAULT_FEEDS], "items": {}}


def _ago(t):
    if not t:
        return ""
    s = max(0, time.time() - t)
    for size, unit in ((86400, "d"), (3600, "h"), (60, "m")):
        if s >= size:
            return f"{int(s // size)}{unit}"
    return "now"


class FeedsApp(App):
    title = "feeds"
    kind = "feeds"
    host = "feeds"
    dark = True

    def __init__(self, shell):
        super().__init__(shell)
        self.state = load_state()
        self.view = "feeds"                     # feeds | items
        self.feed = None                        # url, or "*" for everything unread
        self.lists = {"feeds": ListView(self), "items": ListView(self)}
        self.adding = None
        self.armed_delete = None
        self.fetcher = Fetcher()
        self.last_fetch = 0.0
        self.refresh()

    # -- data ------------------------------------------------------------------------------
    def _save(self):
        try:
            os.makedirs(os.path.dirname(STATE_PATH), exist_ok=True)
            with open(STATE_PATH + ".tmp", "w", encoding="utf-8") as fh:
                json.dump(self.state, fh)
            os.replace(STATE_PATH + ".tmp", STATE_PATH)
        except OSError as exc:
            log.warning("couldn't save feeds: %s", exc)

    def refresh(self):
        self.last_fetch = time.monotonic()
        for f in self.state["feeds"]:
            self.fetcher.run(("feed", f["url"]), fetch, f["url"])

    def _merge(self, url, got):
        final, title, items = got
        feeds = self.state["feeds"]
        f = next((x for x in feeds if x["url"] == url), None)
        if f is None:
            return
        if final != url:                                # we followed a site to its feed
            self.state["items"][final] = self.state["items"].pop(url, [])
            f["url"] = url = final
        if not f.get("title") or f.get("title") == f["url"]:
            f["title"] = title
        old = {i["id"]: i for i in self.state["items"].get(url, [])}
        merged = []
        for it in items:
            prev = old.get(it["id"])
            it["read"] = bool(prev and prev.get("read"))
            it["got"] = prev.get("got") if prev else int(time.time())
            merged.append(it)
        ids = {i["id"] for i in merged}
        merged += [i for i in old.values() if i["id"] not in ids]
        merged.sort(key=lambda i: i.get("when") or i.get("got") or 0, reverse=True)
        self.state["items"][url] = merged[:KEEP]

    def unread(self, url=None):
        groups = [self.state["items"].get(url, [])] if url else self.state["items"].values()
        return sum(1 for g in groups for i in g if not i.get("read"))

    def _items(self):
        if self.feed == "*":
            out = [(u, i) for u, g in self.state["items"].items() for i in g if not i.get("read")]
            out.sort(key=lambda p: p[1].get("when") or 0, reverse=True)
            return out
        return [(self.feed, i) for i in self.state["items"].get(self.feed, [])]

    def _feed_rows(self):
        rows = [("Everything unread", str(self.unread()) if self.unread() else "", True)]
        for f in self.state["feeds"]:
            n = self.unread(f["url"])
            rows.append((f.get("title") or f["url"], str(n) if n else "", bool(n)))
        return rows

    # -- doing ---------------------------------------------------------------------------------
    def _open_item(self, url, item):
        item["read"] = True
        self._save()
        from ..club import earn
        earn.event("feeds")                          # Dead Air: Signal for a post, and cards in it
        from . import web
        body = item.get("html") or ""
        web_app = self.shell.open_app("web")
        if web_app is None:
            return
        if len(re.sub(r"<[^>]+>", "", body)) >= 600:          # the whole post is in the feed
            doc = web.parse(body, item.get("link") or url, "reader")
            doc.title = item["title"]
            doc.blocks.insert(0, ("h", item["title"], []))
            if item.get("link"):
                idx = len(doc.links)
                doc.links.append(web.Link(item["link"], "on the site"))
                mark = f"[{idx + 1}]"
                doc.blocks.append(("p", "Read it on the site" + mark,
                                   [(11, 19, idx, "a"), (19, 19 + len(mark), idx, "m")]))
            web_app.open_doc(doc)
        elif item.get("link"):
            web_app.go(item["link"])

    def key(self, ev):
        if self.adding is not None:
            if ev.name == "enter" and self.adding.text.strip():
                url = self.adding.text.strip()
                if not url.startswith(("http://", "https://")):
                    url = "https://" + url
                if not any(f["url"] == url for f in self.state["feeds"]):
                    self.state["feeds"].append({"url": url, "title": ""})
                    self._save()
                    self.fetcher.run(("feed", url), fetch, url)
                self.adding = None
            elif ev.name == "esc":
                self.adding = None
            else:
                return self.adding.key(ev)
            return True
        lv = self.lists[self.view]
        rows = self._feed_rows() if self.view == "feeds" else self._items()
        if ev.name != "d" and ev.char != "d":
            self.armed_delete = None
        if lv.key(ev.name, len(rows)):
            return True
        if ev.name in ("enter", "right") and rows:
            if self.view == "feeds":
                self.feed = "*" if lv.sel == 0 else self.state["feeds"][lv.sel - 1]["url"]
                self.view = "items"
                self.lists["items"].sel = 0
            else:
                self._open_item(*rows[lv.sel])
            return True
        if ev.name in ("esc", "left", "backspace") and self.view == "items":
            self.view = "feeds"
            return True
        if ev.char == "a":
            self.adding = LineInput("ADD A FEED")
        elif ev.char == "r":
            self.refresh()
            self.shell.say(["Fetching feeds..."], 3)
        elif ev.char == "m" and self.view == "items":
            for _, it in rows:
                it["read"] = True
            self._save()
        elif ev.char == "d" and self.view == "feeds" and lv.sel > 0:
            f = self.state["feeds"][lv.sel - 1]
            if self.armed_delete == f["url"]:
                self.state["feeds"].remove(f)
                self.state["items"].pop(f["url"], None)
                self._save()
                self.armed_delete = None
                self.shell.say(["Feed removed."], 4)
            else:
                self.armed_delete = f["url"]
                self.shell.say(["Press d again to", "remove that feed."], 4)
        else:
            return False
        return True

    @property
    def esc_closes(self):
        return self.view == "feeds" and self.adding is None

    def hint(self):
        if self.adding:
            return "enter: add  esc: cancel"
        if self.view == "items":
            return "enter: read  m: all read  esc: back"
        return "a: add  r: refresh  d: remove"

    def mouse(self, kind, x, y, button=""):
        if kind != "down" or button != "left":
            return False
        lv = self.lists[self.view]
        i = lv.click(y)
        rows = self._feed_rows() if self.view == "feeds" else self._items()
        if i is not None and 0 <= i < len(rows):
            if i == lv.sel:
                from types import SimpleNamespace
                self.key(SimpleNamespace(name="enter", char=None, ctrl=False, alt=False, shift=False))
            lv.sel = i
            return True
        return False

    def wheel(self, steps, x, y):
        rows = self._feed_rows() if self.view == "feeds" else self._items()
        self.lists[self.view].wheel(steps, len(rows))
        return True

    def tick(self, now):
        changed = False
        for (kind, url), got, err in self.fetcher.take():
            if err is not None:
                log.info("feed %s: %s", url, err)
                f = next((x for x in self.state["feeds"] if x["url"] == url), None)
                if f is not None:
                    f["error"] = str(err)[:60]
            else:
                self._merge(url, got)
                for f in self.state["feeds"]:
                    if f["url"] == got[0]:
                        f.pop("error", None)
            changed = True
        if changed and not self.fetcher.busy:
            self._save()
        if time.monotonic() - self.last_fetch > EVERY_S:
            self.refresh()
        return changed and not self.fetcher.busy

    def draw(self, img, d, box, focused):
        x0, y0, x1, y1 = box
        busy = " (fetching...)" if self.fetcher.busy else ""
        if self.view == "feeds":
            self.lists["feeds"].draw(img, d, box, "FEEDS" + busy, self._feed_rows(), focused and not self.adding,
                                     ["No feeds yet. a: add one."])
            bad = [f for f in self.state["feeds"] if f.get("error")]
            if bad and not self.fetcher.busy:
                d.text((x0, y1 - 12), f"couldn't fetch {bad[0].get('title') or bad[0]['url']}"[: (x1 - x0) // 6],
                       font=F12, fill=B)
        else:
            name = "EVERYTHING UNREAD" if self.feed == "*" else next(
                (f.get("title") or f["url"] for f in self.state["feeds"] if f["url"] == self.feed), "").upper()
            rows = [(it["title"], _ago(it.get("when") or it.get("got")), not it.get("read"))
                    for _, it in self._items()]
            self.lists["items"].draw(img, d, box, name + busy, rows, focused,
                                     ["Nothing here.", "", "Everything's read, or the feed", "hasn't come in yet."])
        if self.adding is not None:
            self.adding.draw(d, (x0, y0, x1, 0), "a feed or a site")
