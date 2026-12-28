"""Send to Ghostie: a little page the Pi serves on your network, for sending
links, text and files from your phone to the panel.

Open http://<the pi's name>.local:8475 on your phone, type the six digits the
Inbox app shows, and send. Links open in Web, text can go to Notes, and files
land where they belong: EPUB and .txt in ~/books, pictures in ~/Pictures,
story files in ~/games, cartridges in ~/gameboy or ~/snes, the rest in
~/Downloads. Ghostie tells you when something arrives.

Anyone on your network can see the page, but nothing gets in without the code.
It's only typed once: a phone that gets it right is handed a long key of its
own to use from then on. Ten wrong codes, from anywhere, and nobody new gets to
try for a minute, then two, then four, up to an hour. Phones it already knows
aren't kept waiting. A click on the code in the Inbox app makes a new one and
forgets every phone. inbox = off in ghostink.txt turns it all off.
"""

import hashlib
import hmac
import http.server
import json
import logging
import os
import secrets
import shutil
import socket
import threading
import time
import urllib.parse

from ..textfile import read_json, read_text, write_text
from . import gfx
from .appbase import App
from .gfx import B, CELL_W, F12, F12B, Wt
from .widgets import ListView

log = logging.getLogger("ghostink.inbox")

STATE_PATH = os.path.expanduser("~/.local/share/ghostink/inbox.json")
PORT = 8475
MAX_FILE = 50_000_000
MAX_TEXT = 100_000
SPARE = 200_000_000                 # the card's never filled closer than this
DIGITS = 6
WRONG = 10                          # codes, from everybody together, before it stops listening for a while
WAIT_S, WAIT_MOST_S = 60, 3600
PHONES = 20                         # as many as it'll remember
AT_ONCE = 12
PART = ".ghostie-part"              # on the end of a file that's still arriving
BOOK_EXT = (".epub", ".txt")
PIC_EXT = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp")
GAME_EXT = (".z1", ".z2", ".z3", ".z4", ".z5", ".z6", ".z7", ".z8", ".zblorb", ".zlb")
CART_EXT, SUPER_EXT = (".gb", ".gbc"), (".sfc", ".smc")
PLACES = {BOOK_EXT: "~/books", PIC_EXT: "~/Pictures", GAME_EXT: "~/games", CART_EXT: "~/gameboy", SUPER_EXT: "~/snes"}

PAGE = """<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Send to Ghostie</title>
<style>
 body{font:16px/1.4 ui-monospace,Menlo,monospace;background:#141018;color:#f6d8ea;margin:0;padding:18px;max-width:560px}
 h1{font-size:20px;margin:0 0 4px;color:#ff7ac8} p{margin:6px 0 14px;color:#cfa9c0}
 label{display:block;margin:14px 0 4px;color:#ff7ac8;font-weight:bold}
 input,textarea,button{font:inherit;width:100%;box-sizing:border-box;border:2px solid #ff7ac8;background:#221a27;
  color:#fff;padding:10px;border-radius:0}
 textarea{height:110px} button{background:#ff7ac8;color:#141018;font-weight:bold;margin-top:10px;cursor:pointer}
 #code{width:9em;letter-spacing:.3em;text-align:center}
 #said{margin-top:14px;min-height:1.4em;color:#9effc8}
</style></head><body>
<h1>&#x1F47B; Send to Ghostie</h1>
<p>Links open on the panel in Web. Text can go to Notes. Files land in books, pictures, games or downloads.</p>
<div id="ask"><label for="code">Code (shown in the Inbox app)</label>
<input id="code" inputmode="numeric" maxlength="7" autocomplete="off"></div>
<label for="text">A link or some text</label>
<textarea id="text" placeholder="https://..."></textarea>
<button id="send">Send</button>
<label for="file">Or a file</label>
<input id="file" type="file">
<button id="up">Send the file</button>
<div id="said"></div>
<script>
const $=id=>document.getElementById(id), said=t=>$("said").textContent=t;
let key="";try{key=localStorage.getItem("ghostie-key")||""}catch(e){}
const know=k=>{key=k;try{k?localStorage.setItem("ghostie-key",k):localStorage.removeItem("ghostie-key")}catch(e){};$("ask").hidden=!!k};
know(key);
const code=()=>$("code").value.replace(/\\D/g,"");
async function post(where,head,body){
 try{const r=await fetch(where,{method:"POST",headers:{...head,"X-Key":key,"X-Code":code()},body});const t=await r.text();
  if(r.ok){const k=r.headers.get("X-Key");if(k)know(k);said("Ghostie got it.");return true}
  if(r.status==403){const old=key;know("");said(old?"It's got a new code. Type it in and send again.":"Wrong code.");return false}
  said(t||"Didn't work ("+r.status+").")}catch(e){said("Couldn't reach the Pi.")}return false}
$("send").onclick=async()=>{const t=$("text").value.trim();if(!t)return;said("sending...");
 if(await post("/send",{"Content-Type":"application/json"},JSON.stringify({text:t})))$("text").value=""};
$("up").onclick=async()=>{const f=$("file").files[0];if(!f)return;
 if(f.size>5e7){said("Too big. It takes 50 MB at most.");return}said("sending "+f.name+"...");
 await post("/file",{"X-Name":encodeURIComponent(f.name)},f)};
</script></body></html>"""


def make_code():
    return f"{secrets.randbelow(10 ** DIGITS):0{DIGITS}d}"


def load_state():
    data = read_json(STATE_PATH, {})
    code = str(data.get("code", ""))
    items, phones = data.get("items"), data.get("phones")
    return {"code": code if len(code) == DIGITS and code.isdigit() else make_code(),          # (they used to be four)
            "phones": [p for p in phones if isinstance(p, str)][:PHONES] if isinstance(phones, list) else [],
            "items": [i for i in items if isinstance(i, dict) and isinstance(i.get("text", ""), str)] if isinstance(items, list) else []}


def _sum(key):
    """What's written down about a phone's key: enough to know it again, not enough to use it."""
    return hashlib.sha256(key.encode()).hexdigest()


def place_for(name):
    low = name.lower()
    for exts, folder in PLACES.items():
        if low.endswith(exts):
            return os.path.expanduser(folder)
    return os.path.expanduser("~/Downloads")


def safe_name(name):
    base = os.path.basename(name.replace("\\", "/")).strip().lstrip(".")
    base = "".join(c if c.isalnum() or c in " ._-()" else "_" for c in base)[:120]
    return base or "file"


class Full(Exception):
    """There isn't the room on the card."""


class Inbox:
    """The server and what's come in. One per shell."""

    def __init__(self, port=PORT, on_new=None, clock=time.monotonic):
        self.port = port
        self.on_new = on_new
        self.state = load_state()
        self.lock = threading.Lock()
        self.fresh = []                      # arrived since the shell last looked
        self.clock = clock
        self.wrong = 0                       # codes that weren't it, since the last wait
        self.waits = 0                       # how many times it's stopped listening, each twice as long as the last
        self.shut_until = 0.0                # and until when, this time
        self.last_wrong = 0.0
        self.alarm = False
        self.gate = threading.Lock()
        self.room = threading.BoundedSemaphore(AT_ONCE)
        self.server = None

    @property
    def code(self):
        return self.state["code"]

    def _save(self):
        try:
            os.makedirs(os.path.dirname(STATE_PATH), exist_ok=True)
            with open(STATE_PATH + ".tmp", "w", encoding="utf-8") as fh:
                os.fchmod(fh.fileno(), 0o600)
                json.dump(self.state, fh)
            os.replace(STATE_PATH + ".tmp", STATE_PATH)
        except OSError as exc:
            log.warning("couldn't save the inbox: %s", exc)

    def start(self):
        inbox = self
        self._sweep()
        self._save()                                         # so it's the same code tomorrow

        class Handler(http.server.BaseHTTPRequestHandler):
            server_version = "ghostie"
            sys_version = ""
            timeout = 30                                     # for anybody who connects and then says nothing

            def log_message(self, *a):
                pass

            def handle(self):
                if not inbox.room.acquire(blocking=False):   # too many at once
                    return
                try:
                    super().handle()
                except OSError:                              # they've gone
                    pass
                finally:
                    inbox.room.release()

            def _send(self, code, body=b"", ctype="text/plain; charset=utf-8", key=""):
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                if key:
                    self.send_header("X-Key", key)
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path in ("/", "/index.html"):
                    self._send(200, PAGE.encode(), "text/html; charset=utf-8")
                else:
                    self._send(404, b"not here")

            def do_POST(self):
                if self.path not in ("/send", "/file"):
                    self._send(404, b"not here")
                    return
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    length = -1
                ok, key = inbox.let_in(self.headers.get("X-Key", ""), self.headers.get("X-Code", ""))
                if ok is None:
                    self._no(429, b"Too many wrong codes. Wait a bit, then try again.", length)
                elif not ok:
                    self._no(403, b"wrong code", length)
                elif length <= 0:
                    self._send(400, b"nothing to send")
                elif self.path == "/send":
                    self._text(length, key)
                else:
                    self._file(length, key)

            def _no(self, code, why, length):
                """Turn something down, but hear it out first: a browser that's cut off half way only says the Pi's gone."""
                left = length if length <= MAX_FILE else 0
                while left > 0:
                    chunk = self.rfile.read(min(256 * 1024, left))
                    if not chunk:
                        break
                    left -= len(chunk)
                self._send(code, why)

            def _text(self, length, key):
                if length > MAX_TEXT:
                    self._send(413, b"That's too long.")
                    return
                try:
                    text = str(json.loads(self.rfile.read(length)).get("text", "")).strip()
                except (ValueError, AttributeError):
                    self._send(400, b"bad request")
                    return
                if not text:
                    self._send(400, b"nothing to send")
                    return
                inbox.add_text(text)
                self._send(200, b"ok", key=key)

            def _file(self, length, key):
                if length > MAX_FILE:
                    self._send(413, b"Too big. It takes 50 MB at most.")
                    return
                name = safe_name(urllib.parse.unquote(self.headers.get("X-Name", "file")))
                folder = place_for(name)
                try:
                    path = inbox.take_in(self.rfile, length, folder, name)
                except Full:
                    self._no(507, b"The Pi's card is nearly full, so that didn't go in.", length)
                    return
                except OSError as exc:
                    log.warning("%s: %s", name, exc)
                    self._send(500, b"The Pi couldn't save that.")
                    return
                if path is None:
                    self._send(400, b"The file got cut off.")
                    return
                inbox.add({"kind": "file", "text": os.path.basename(path), "path": path})
                self._send(200, b"ok", key=key)

        self.server = http.server.ThreadingHTTPServer(("0.0.0.0", self.port), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        log.info("Send to Ghostie on port %d", self.port)

    def stop(self):
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            self.server = None

    # -- who gets in ---------------------------------------------------------------------------------------------
    def let_in(self, key, code):
        """(True, a key to keep if it's a phone we've just met), (False, "") for a wrong code, or (None, "") if nobody
        new's being listened to. One at a time, so that a thousand guesses at once are still a thousand guesses."""
        with self.gate:
            if key and any(hmac.compare_digest(_sum(key), p) for p in self.state["phones"]):
                return True, ""
            now = self.clock()
            if now < self.shut_until:
                return None, ""
            if self.last_wrong and now - self.last_wrong > 2 * WAIT_MOST_S:
                self.wrong = self.waits = 0                                    # that was a long time ago
            code = "".join(c for c in code if c.isdigit())[:12]
            if hmac.compare_digest(code, self.code):
                self.wrong = self.waits = 0
                key = secrets.token_urlsafe(24)
                with self.lock:
                    self.state["phones"] = [_sum(key)] + self.state["phones"][:PHONES - 1]
                    self._save()
                return True, key
            if code:                                                           # (a phone whose key's been forgotten sends none)
                self.wrong += 1
                self.last_wrong = now
                if self.wrong >= WRONG:
                    wait = min(WAIT_MOST_S, WAIT_S * 2 ** self.waits)
                    self.wrong, self.waits, self.shut_until = 0, self.waits + 1, now + wait
                    log.warning("Send to Ghostie: %d wrong codes. Not listening to anybody new for %d s", WRONG, wait)
                    self.alarm = True
            return False, ""

    def take_alarm(self):
        """Has somebody been guessing? True once each time it's stopped listening."""
        was, self.alarm = self.alarm, False
        return was

    def take_in(self, stream, length, folder, name):
        """A file off the network and onto the card. Where it is, or None if it was cut short."""
        os.makedirs(folder, exist_ok=True)
        if shutil.disk_usage(folder).free - length < SPARE:
            raise Full
        part = os.path.join(folder, f".{secrets.token_hex(6)}{PART}")
        try:
            left = length
            with open(part, "wb") as fh:
                while left > 0:
                    try:
                        chunk = stream.read(min(256 * 1024, left))
                    except OSError:                                            # they stopped half way
                        return None
                    if not chunk:
                        return None
                    fh.write(chunk)
                    left -= len(chunk)
            with self.lock:                                                    # two at once with one name are still two files
                stem, ext = os.path.splitext(name)
                path, n = os.path.join(folder, name), 2
                while os.path.exists(path):
                    path, n = os.path.join(folder, f"{stem} ({n}){ext}"), n + 1
                os.replace(part, path)
            return path
        finally:
            if os.path.exists(part):
                os.remove(part)

    @staticmethod
    def _sweep():
        """Files that were still arriving when the Pi stopped."""
        for folder in {os.path.expanduser(p) for p in (*PLACES.values(), "~/Downloads")}:
            try:
                for n in os.listdir(folder):
                    if n.startswith(".") and n.endswith(PART):
                        os.remove(os.path.join(folder, n))
            except OSError:
                pass

    def add_text(self, text):
        one = text.split()[0] if text.split() else ""
        kind = "link" if len(text.split()) == 1 and one.startswith(("http://", "https://")) else "text"
        self.add({"kind": kind, "text": text[:MAX_TEXT]})

    def add(self, item):
        item["t"] = int(time.time())
        with self.lock:
            self.state["items"].insert(0, item)
            del self.state["items"][100:]
            self.fresh.append(item)
            self._save()

    def take_fresh(self):
        with self.lock:
            out, self.fresh = self.fresh, []
        return out

    def remove(self, item):
        with self.lock:
            if item in self.state["items"]:
                self.state["items"].remove(item)
                self._save()

    def new_code(self):
        """Start again: another code, and every phone's forgotten."""
        with self.lock:
            self.state["code"], self.state["phones"] = make_code(), []
            self._save()
        self.wrong = self.waits = 0
        self.shut_until = 0.0

    def address(self, ip=None):
        host = socket.gethostname()
        return f"http://{host}.local:{self.port}", (f"http://{ip}:{self.port}" if ip else "")


def open_item(shell, item):
    """What Enter does with something that came in."""
    kind = item.get("kind")
    if kind == "link":
        web = shell.open_app("web")
        if web is not None:
            web.go(item["text"])
    elif kind == "file":
        path = item.get("path", "")
        low = path.lower()
        if low.endswith(BOOK_EXT):
            shell.open_reader(path)
        elif low.endswith(PIC_EXT):
            app = shell.open_app("gallery")
            if app is not None and hasattr(app, "show_path"):
                app.show_path(path)
        elif low.endswith(GAME_EXT):
            from .adventures import play
            play(shell, path)
        elif low.endswith(CART_EXT + SUPER_EXT):
            shell.open_app("gameboo", path=path)
        else:
            shell.say(["It's in ~/Downloads:", os.path.basename(path)[:22]], 8)
    else:
        to_notes(shell, item["text"])


def to_notes(shell, text):
    """Add text to the end of Notes (into the open Notes window if there is one)."""
    from .apps import NOTES_PATH, NotesApp
    lines = text.replace("\r\n", "\n").split("\n")
    for app in shell.apps:
        if isinstance(app, NotesApp):
            app.lines += [""] + lines
            app._save()
            break
    else:
        try:
            old = read_text(NOTES_PATH)
        except OSError:
            old = ""
        write_text(NOTES_PATH, old + "\n" + "\n".join(lines) + "\n")
    shell.say(["Added to Notes."], 4)


class InboxApp(App):
    title = "inbox"
    kind = "inbox"
    dark = True

    def __init__(self, shell):
        super().__init__(shell)
        self.list = ListView(self)
        self.armed = None
        self._code_at = (0, 0, -1, -1)

    @property
    def inbox(self):
        return getattr(self.shell, "inbox", None)

    def hint(self):
        return "enter: open  n: notes  d: delete  c: new code"

    def _new_code(self):
        n = len(self.inbox.state["phones"])
        who = "The next phone to send" if not n else "The phone it knows" if n == 1 else f"The {n} phones it knows"

        def do():
            self.inbox.new_code()
            self.shell.dirty()
        self.shell.confirm = ("Make a new code?", do, [who, "will have to type it in.", "Click elsewhere: leave it."])
        self.shell.dirty()

    def _items(self):
        return self.inbox.state["items"] if self.inbox else []

    def key(self, ev):
        items = self._items()
        if ev.char != "d":
            self.armed = None
        if self.list.key(ev.name, len(items)):
            return True
        if ev.char == "c" and self.inbox:
            self._new_code()
            return True
        if not items:
            return False
        item = items[min(self.list.sel, len(items) - 1)]
        if ev.name == "enter":
            open_item(self.shell, item)
        elif ev.char == "n":
            to_notes(self.shell, item["text"] if item.get("kind") != "file" else item.get("path", ""))
        elif ev.char == "d":
            if self.armed is item:
                self.inbox.remove(item)
                self.armed = None
            else:
                self.armed = item
                self.shell.say(["Press d again", "to delete it."], 4)
        else:
            return False
        return True

    def mouse(self, kind, x, y, button=""):
        if kind != "down" or button != "left":
            return False
        if self.inbox and self._code_at[0] <= x <= self._code_at[2] and y <= self._code_at[3]:
            self._new_code()
            return True
        i = self.list.click(y)
        items = self._items()
        if i is not None and 0 <= i < len(items):
            if i == self.list.sel:
                open_item(self.shell, items[i])
            self.list.sel = i
            return True
        return False

    def tick(self, now):
        n = len(self._items())
        if n != getattr(self, "_n", None):
            self._n = n
            return True
        return False

    def draw(self, img, d, box, focused):
        x0, y0, x1, y1 = box
        ib = self.inbox
        if ib is None:
            d.text((x0, y0), "Send to Ghostie is off (inbox = off).", font=F12, fill=B)
            return
        local, by_ip = ib.address(self.shell.info.ip)
        d.rectangle([x0 - 2, y0 - 2, x1 + 2, y0 + 41], fill=B)
        code, by_ip = f"{ib.code[:3]} {ib.code[3:]}", "or " + by_ip if by_ip else ""
        if max(len(local), len(by_ip)) * CELL_W <= x1 - x0 - 80:
            d.text((x0 + 2, y0), "ON YOUR PHONE, OPEN", font=F12B, fill=Wt)
            d.text((x1 - 2, y0 + 2), "CODE", font=F12B, fill=Wt, anchor="ra")
            d.rectangle([x1 - 74, y0 + 15, x1 - 1, y0 + 39], fill=Wt)
            gfx.big_text(img, (x1 - 37, y0 + 17), code, scale=1)
            self._code_at = (x1 - 74 - x0, 0, x1 - x0, 39)
        else:                                         # not side by side, then: an address is no use without its end
            d.text((x0 + 2, y0), "OPEN THIS, TYPE", font=F12B, fill=Wt)
            d.rectangle([x1 - 48, y0 - 1, x1, y0 + 12], fill=Wt)
            d.text((x1 - 45, y0), code, font=F12B, fill=B)
            self._code_at = (x1 - 74 - x0, 0, x1 - x0, 14)
        for i, line in enumerate((local, by_ip)):
            d.text((x0 + 2, y0 + 13 + 13 * i), line[: (x1 - x0) // CELL_W], font=F12, fill=Wt)
        icons = {"link": "→", "text": "¶", "file": "■"}
        rows = [(f"{icons.get(i.get('kind'), '·')} {i['text'].splitlines()[0] if i.get('text') else ''}",
                 time.strftime("%H:%M", time.localtime(i.get("t", 0))), False) for i in self._items()]
        self.list.draw(img, d, (x0, y0 + 48, x1, y1), "CAME IN", rows, focused,
                       ["Nothing yet. Send a link from", "your phone and it shows up here."])
