"""Send to Ghostie: a little page the Pi serves on your network, for sending
links, text and files from your phone to the panel.

Open http://<the pi's name>.local:8475 on your phone, type the four-digit code
the Inbox app shows (once; the phone remembers it), and send. Links open in
Web, text can go to Notes, and files land where they belong: EPUB and .txt in
~/books, pictures in ~/Pictures, story files in ~/games, cartridges in
~/gameboy or ~/snes, the rest in ~/Downloads. Ghostie tells you when
something arrives.

Anyone on your network can see the page, but nothing gets in without the code;
ten wrong codes and it stops listening to that address for a minute. inbox = off
in ghostink.txt turns it off.
"""

import http.server
import json
import logging
import os
import random
import socket
import threading
import time
import urllib.parse

from .appbase import App
from .gfx import B, CELL_W, F12, F12B, Wt
from .widgets import ListView

log = logging.getLogger("ghostink.inbox")

STATE_PATH = os.path.expanduser("~/.local/share/ghostink/inbox.json")
PORT = 8475
MAX_FILE = 50_000_000
MAX_TEXT = 100_000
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
 #code{width:7em;letter-spacing:.3em;text-align:center}
 #said{margin-top:14px;min-height:1.4em;color:#9effc8}
</style></head><body>
<h1>&#x1F47B; Send to Ghostie</h1>
<p>Links open on the panel in Web. Text can go to Notes. Files land in books, pictures, games or downloads.</p>
<label for="code">Code (shown in the Inbox app)</label>
<input id="code" inputmode="numeric" maxlength="4" autocomplete="off">
<label for="text">A link or some text</label>
<textarea id="text" placeholder="https://..."></textarea>
<button id="send">Send</button>
<label for="file">Or a file</label>
<input id="file" type="file">
<button id="up">Send the file</button>
<div id="said"></div>
<script>
const $=id=>document.getElementById(id), said=t=>$("said").textContent=t;
try{$("code").value=localStorage.getItem("ghostie-code")||""}catch(e){}
function code(){const c=$("code").value.trim();try{localStorage.setItem("ghostie-code",c)}catch(e){};return c}
async function reply(r){if(r.ok){said("Ghostie got it.")}else{said(r.status==403?"Wrong code.":"Didn't work ("+r.status+").")}}
$("send").onclick=async()=>{const t=$("text").value.trim();if(!t)return;said("sending...");
 try{const r=await fetch("/send",{method:"POST",headers:{"Content-Type":"application/json"},
  body:JSON.stringify({code:code(),text:t})});await reply(r);if(r.ok)$("text").value=""}catch(e){said("Couldn't reach the Pi.")}};
$("up").onclick=async()=>{const f=$("file").files[0];if(!f)return;said("sending "+f.name+"...");
 try{const r=await fetch("/file",{method:"POST",headers:{"X-Code":code(),"X-Name":encodeURIComponent(f.name)},
  body:f});await reply(r)}catch(e){said("Couldn't reach the Pi.")}};
</script></body></html>"""


def load_state():
    try:
        with open(STATE_PATH, encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict) and data.get("code"):
            data.setdefault("items", [])
            return data
    except (OSError, ValueError):
        pass
    return {"code": f"{random.randint(0, 9999):04d}", "items": []}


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


class Inbox:
    """The server and what's come in. One per shell."""

    def __init__(self, port=PORT, on_new=None):
        self.port = port
        self.on_new = on_new
        self.state = load_state()
        self.lock = threading.Lock()
        self.fresh = []                      # arrived since the shell last looked
        self.strikes = {}                    # address -> (wrong tries, since)
        self.server = None

    @property
    def code(self):
        return self.state["code"]

    def _save(self):
        try:
            os.makedirs(os.path.dirname(STATE_PATH), exist_ok=True)
            with open(STATE_PATH + ".tmp", "w", encoding="utf-8") as fh:
                json.dump(self.state, fh)
            os.replace(STATE_PATH + ".tmp", STATE_PATH)
        except OSError as exc:
            log.warning("couldn't save the inbox: %s", exc)

    def start(self):
        inbox = self

        class Handler(http.server.BaseHTTPRequestHandler):
            server_version = "ghostie"

            def log_message(self, *a):
                pass

            def _send(self, code, body=b"", ctype="text/plain; charset=utf-8"):
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path in ("/", "/index.html"):
                    self._send(200, PAGE.encode(), "text/html; charset=utf-8")
                else:
                    self._send(404, b"not here")

            def do_POST(self):
                who = self.client_address[0]
                if inbox._locked(who):
                    self._send(429, b"too many wrong codes; wait a minute")
                    return
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    length = 0
                if self.path == "/send":
                    if length > MAX_TEXT:
                        self._send(413, b"too long")
                        return
                    try:
                        data = json.loads(self.rfile.read(length) or b"{}")
                    except ValueError:
                        self._send(400, b"bad request")
                        return
                    if not inbox._check(who, str(data.get("code", ""))):
                        self._send(403, b"wrong code")
                        return
                    text = str(data.get("text", "")).strip()
                    if not text:
                        self._send(400, b"nothing to send")
                        return
                    inbox.add_text(text)
                    self._send(200, b"ok")
                elif self.path == "/file":
                    if not inbox._check(who, self.headers.get("X-Code", "")):
                        self._send(403, b"wrong code")
                        return
                    if length <= 0 or length > MAX_FILE:
                        self._send(413, b"too big (50 MB at most)")
                        return
                    name = safe_name(urllib.parse.unquote(self.headers.get("X-Name", "file")))
                    folder = place_for(name)
                    os.makedirs(folder, exist_ok=True)
                    path, n = os.path.join(folder, name), 2
                    stem, ext = os.path.splitext(name)
                    while os.path.exists(path):
                        path, n = os.path.join(folder, f"{stem} ({n}){ext}"), n + 1
                    left = length
                    with open(path + ".part", "wb") as fh:
                        while left > 0:
                            chunk = self.rfile.read(min(256 * 1024, left))
                            if not chunk:
                                break
                            fh.write(chunk)
                            left -= len(chunk)
                    if left:
                        os.remove(path + ".part")
                        self._send(400, b"the file got cut off")
                        return
                    os.replace(path + ".part", path)
                    inbox.add({"kind": "file", "text": os.path.basename(path), "path": path})
                    self._send(200, b"ok")
                else:
                    self._send(404, b"not here")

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

    def _locked(self, who):
        tries, since = self.strikes.get(who, (0, 0))
        if tries >= 10 and time.time() - since < 60:
            return True
        if tries >= 10:
            self.strikes.pop(who, None)
        return False

    def _check(self, who, code):
        if code.strip() == self.code:
            self.strikes.pop(who, None)
            return True
        tries, since = self.strikes.get(who, (0, time.time()))
        self.strikes[who] = (tries + 1, time.time())
        return False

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
        self.state["code"] = f"{random.randint(0, 9999):04d}"
        self._save()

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
        os.makedirs(os.path.dirname(NOTES_PATH), exist_ok=True)
        with open(NOTES_PATH, "a", encoding="utf-8") as fh:
            fh.write("\n" + "\n".join(lines) + "\n")
    shell.say(["Added to Notes."], 4)


class InboxApp(App):
    title = "inbox"
    kind = "inbox"
    dark = True

    def __init__(self, shell):
        super().__init__(shell)
        self.list = ListView(self)
        self.armed = None

    @property
    def inbox(self):
        return getattr(self.shell, "inbox", None)

    def hint(self):
        return "enter: open  n: to notes  d: delete"

    def _items(self):
        return self.inbox.state["items"] if self.inbox else []

    def key(self, ev):
        items = self._items()
        if ev.char != "d":
            self.armed = None
        if self.list.key(ev.name, len(items)):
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
        d.text((x0 + 2, y0), "ON YOUR PHONE, OPEN", font=F12B, fill=Wt)
        d.text((x0 + 2, y0 + 13), local[: (x1 - x0) // CELL_W], font=F12, fill=Wt)
        if by_ip:
            d.text((x0 + 2, y0 + 26), ("or " + by_ip)[: (x1 - x0 - 80) // CELL_W], font=F12, fill=Wt)
        d.text((x1 - 2, y0 + 2), "CODE", font=F12B, fill=Wt, anchor="ra")
        from .gfx import big_text
        d.rectangle([x1 - 62, y0 + 15, x1 - 1, y0 + 39], fill=Wt)
        big_text(img, (x1 - 31, y0 + 17), ib.code, scale=1)
        icons = {"link": "→", "text": "¶", "file": "■"}
        rows = [(f"{icons.get(i.get('kind'), '·')} {i['text'].splitlines()[0] if i.get('text') else ''}",
                 time.strftime("%H:%M", time.localtime(i.get("t", 0))), False) for i in self._items()]
        self.list.draw(img, d, (x0, y0 + 48, x1, y1), "CAME IN", rows, focused,
                       ["Nothing yet. Send a link from", "your phone and it shows up here."])
