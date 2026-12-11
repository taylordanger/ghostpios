"""The v0.8 apps: Tides & weather, Feeds, Send to Ghostie, Bench, Writer,
Adventures, Gallery, Timer and Shelf. Everything that would go to the internet
goes to a little local server pretending to be NOAA, the Weather Service,
OpenStreetMap and a couple of blogs; Bench talks to a pseudo-terminal."""

import http.server
import io
import json
import os
import stat
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
home = tempfile.mkdtemp(prefix="appshome-")
os.environ["HOME"] = home

from PIL import Image, ImageDraw  # noqa: E402

from ghostink import config as configmod  # noqa: E402
from ghostink.shell import feeds as feedsmod  # noqa: E402
from ghostink.shell import tides as tidesmod  # noqa: E402
from ghostink.shell import books  # noqa: E402
from ghostink.shell.keys import KeyEvent  # noqa: E402
from ghostink.shell.ui import Shell  # noqa: E402

OUT = "/tmp/ghostink-apps-test"
os.makedirs(OUT, exist_ok=True)
ok = True


def check(label, cond):
    global ok
    print(("ok  " if cond else "FAIL"), label)
    ok = ok and cond


# --- a pretend internet -------------------------------------------------------------------------
TODAY = time.strftime("%Y-%m-%d")
HILO = {"predictions": [{"t": f"{TODAY} 03:12", "v": "6.912", "type": "H"},
                        {"t": f"{TODAY} 09:40", "v": "1.204", "type": "L"},
                        {"t": f"{TODAY} 15:58", "v": "7.410", "type": "H"},
                        {"t": f"{TODAY} 22:21", "v": "-0.310", "type": "L"},
                        {"t": "2099-01-01 04:00", "v": "6.0", "type": "H"}]}
import math  # noqa: E402
CURVE = {"predictions": [{"t": f"{TODAY} {h // 2:02d}:{30 * (h % 2):02d}",
                          "v": f"{3.5 + 3.6 * math.cos((h / 2 - 3.2) * 2 * math.pi / 12.4):.3f}"} for h in range(48)]}
RSS = f"""<?xml version="1.0"?><rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/">
<channel><title>Spooky Hardware Weekly</title>
<item><title>Haunted panels, explained</title><link>http://HOST/post1</link><guid>p1</guid>
<pubDate>Wed, 09 Dec 2026 10:00:00 GMT</pubDate><content:encoded><![CDATA[<p>{"E-paper remembers. " * 60}</p>
<p><a href="http://HOST/more">More</a></p>]]></content:encoded></item>
<item><title>Short one</title><link>http://HOST/post2</link><guid>p2</guid><description>Just a line.</description></item>
</channel></rss>"""
ATOM = """<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><title>Ghost Log</title>
<entry><title>First haunting</title><id>g1</id><link rel="alternate" href="http://HOST/g1"/>
<updated>2026-12-08T12:00:00Z</updated><summary>Boo.</summary></entry></feed>"""
SITE = """<html><head><link rel="alternate" type="application/atom+xml" href="/atom.xml"></head>
<body>a site</body></html>"""
ROUTES = {}


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        path = self.path.split("?")[0]
        q = self.path
        if path == "/nominatim":
            body = json.dumps([{"lat": "44.6368", "lon": "-124.0535", "display_name": "Newport, Lincoln County, Oregon"}])
        elif path == "/stations":
            body = json.dumps({"stations": [
                {"id": "9435380", "name": "South Beach", "state": "OR", "lat": 44.625, "lng": -124.043},
                {"id": "9432780", "name": "Charleston", "state": "OR", "lat": 43.345, "lng": -124.322},
                {"id": "9414290", "name": "San Francisco", "state": "CA", "lat": 37.806, "lng": -122.465}]})
        elif path == "/tides":
            body = json.dumps(HILO if "interval=hilo" in q else CURVE)
        elif path.startswith("/points/"):
            body = json.dumps({"properties": {"forecast": f"http://{HOST}/forecast"}})
        elif path == "/forecast":
            body = json.dumps({"properties": {"periods": [
                {"name": "Tonight", "temperature": 46, "temperatureUnit": "F", "shortForecast": "Rain Likely",
                 "isDaytime": False},
                {"name": "Friday", "temperature": 52, "temperatureUnit": "F", "shortForecast": "Patchy Fog then Showers",
                 "isDaytime": True},
                {"name": "Friday Night", "temperature": 44, "temperatureUnit": "F", "shortForecast": "Windy",
                 "isDaytime": False}]}})
        elif path == "/alerts":
            body = json.dumps({"features": [{"properties": {"event": "Gale Warning"}}]})
        elif path == "/rss":
            body = RSS.replace("HOST", HOST)
        elif path == "/atom.xml":
            body = ATOM.replace("HOST", HOST)
        elif path == "/site":
            body = SITE
        else:
            self.send_error(404)
            return
        data = body.encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
HOST = f"127.0.0.1:{srv.server_address[1]}"
threading.Thread(target=srv.serve_forever, daemon=True).start()
B = f"http://{HOST}"
tidesmod.NOMINATIM = B + "/nominatim?q={}"
tidesmod.STATIONS = B + "/stations"
tidesmod.TIDES = B + "/tides?interval={interval}&day={day}&station={station}&range={hours}"
tidesmod.POINTS = B + "/points/{lat:.4f},{lon:.4f}"
tidesmod.ALERTS = B + "/alerts?point={lat:.4f},{lon:.4f}"
feedsmod.DEFAULT_FEEDS = [{"url": B + "/rss", "title": ""}]

shell = Shell(configmod.Config(panel="mock", screen2="status"), (400, 300), size2=(400, 300))


def key(name, ch=None, ctrl=False):
    shell.handle(KeyEvent(30, name, ch, ctrl=ctrl))


def typ(text):
    for c in text:
        key(" " if c == " " else c, c) if c != " " else key("space", " ")


def settle(cond=None, t=6.0):
    end = time.time() + t
    while time.time() < end:
        shell._tick()
        if cond is not None and cond():
            break
        time.sleep(0.05)
    shell._tick()
    shell.render()


def snap(name):
    shell.render()
    shell.img.convert("L").save(f"{OUT}/{name}.png")


def app():
    return shell.apps[shell.active]


# --- Tides & weather -------------------------------------------------------------------------------
shell.open_app("tides")
t = app()
check("Tides asks where you are first", t.asking is not None)
typ("Newport, OR")
key("enter")
settle(lambda: t.svc.cache.get("periods"))
snap("01-tides")
pl = t.svc.place
check("the place is found, with the nearest tide station", pl and pl["station"] == "9435380"
      and "Newport" in pl["name"] and pl["station_miles"] < 5)
check("tides and the forecast come in", len(t.svc.cache.get("hilo", [])) == 5 and len(t.svc.cache["periods"]) == 3)
check("alerts too", t.svc.cache.get("alerts") == ["Gale Warning"])
check("the place stays on the Pi", os.path.exists(os.path.join(home, ".local/share/ghostink/place.json")))
summ = t.svc.summary()
check("a one-line summary for the status screen", "GALE" in summ and "ft" in summ and "46°" in summ)
check("weather words become pictures", tidesmod.icon_for("Rain Likely") == "rain" and
      tidesmod.icon_for("Patchy Fog") == "fog" and tidesmod.icon_for("Clear", day=False) == "moon")
img = Image.new("1", (400, 300), 1)
shell._draw_status(img, ImageDraw.Draw(img), (400, 300))
img.convert("L").save(f"{OUT}/02-status.png")
check("the status screen shows the next tide", sum(1 for x in range(400) if img.getpixel((x, 300 - 26)) == 0) > 20)
key("esc")

# --- Feeds -----------------------------------------------------------------------------------------------
shell.open_app("feeds")
f = app()
settle(lambda: f.state["items"].get(B + "/rss"))
snap("03-feeds")
check("a feed is fetched, titled from the feed", f.state["feeds"][0]["title"] == "Spooky Hardware Weekly"
      and len(f.state["items"][B + "/rss"]) == 2)
check("unread counts", f.unread() == 2)
key("down")
key("enter")
check("into a feed's posts", f.view == "items")
snap("04-feed-items")
f.lists["items"].sel = [it["title"] for _, it in f._items()].index("Haunted panels, explained")
key("enter")
settle()
w = app()
check("a full post opens in Web, straight from the feed", w.kind == "web" and w.doc.title == "Haunted panels, explained"
      and w.doc.mode == "reader" and any("site" in lk.text for lk in w.doc.links))
snap("05-feed-post")
check("...and counts as read", f.unread() == 1)
shell._switch(shell.apps.index(f))
key("esc")
key("a", "a")
typ(B + "/site")
key("enter")
settle(lambda: f.state["items"].get(B + "/atom.xml"))
check("a site's address finds its feed (Atom)", any(x["url"] == B + "/atom.xml" and x["title"] == "Ghost Log"
                                                     for x in f.state["feeds"]))
key("esc")

# --- Send to Ghostie --------------------------------------------------------------------------------------
from ghostink.shell.inbox import Inbox  # noqa: E402
shell.inbox = Inbox(port=0)
shell.inbox.start()
port = shell.inbox.port
code = shell.inbox.code


def post(path, data, headers):
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status
    except urllib.error.HTTPError as exc:
        return exc.code


page = urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5).read().decode()
check("the phone page is served", "Send to Ghostie" in page and "/send" in page)
check("a wrong code is refused", post("/send", json.dumps({"code": "0000" if code != "0000" else "1111",
                                                           "text": "x"}).encode(),
                                      {"Content-Type": "application/json"}) == 403)
check("the right code gets a link in", post("/send", json.dumps({"code": code, "text": B + "/rss"}).encode(),
                                            {"Content-Type": "application/json"}) == 200)
buf = io.BytesIO()
Image.new("RGB", (40, 30), (200, 100, 150)).save(buf, "PNG")
check("files come in too", post("/file", buf.getvalue(), {"X-Code": code, "X-Name": "phone%20pic.png"}) == 200)
check("...and land where they belong", os.path.exists(os.path.join(home, "Pictures", "phone pic.png")))
post("/send", json.dumps({"code": code, "text": "buy candles\nand more candles"}).encode(),
     {"Content-Type": "application/json"})
settle(lambda: shell.toast)
check("Ghostie says something arrived", shell.toast and "phone" in shell.toast[0])
shell.open_app("inbox")
ib = app()
settle()
snap("06-inbox")
items = shell.inbox.state["items"]
check("the Inbox lists it all, newest first", [i["kind"] for i in items] == ["text", "file", "link"])
key("n", "n")
notes = open(os.path.join(home, ".local/share/ghostink/notes.txt")).read()
check("n puts text into Notes", "buy candles" in notes)
for _ in range(11):
    post("/send", json.dumps({"code": "nope", "text": "x"}).encode(), {"Content-Type": "application/json"})
check("too many wrong codes and it stops listening", post("/send", json.dumps({"code": code, "text": "x"}).encode(),
                                                         {"Content-Type": "application/json"}) == 429)
shell.inbox.strikes.clear()
key("esc")

# --- Bench --------------------------------------------------------------------------------------------------
master, slave = os.openpty()
port_path = os.ttyname(slave)
shell.open_app("bench")
bench = app()
bench.open_port(port_path)
check("Bench opens a serial port", bench.view == "monitor" and bench.port is not None)
os.write(master, b"ets Jun  8 2016 00:22:57\r\nrst:0x1 (POWERON_RESET)\r\nboo from the ESP32\r\n")
settle(lambda: any("ESP32" in ln for ln in bench.lines), 3)
settle(None, 1.2)
snap("07-bench")
check("what the board says shows up", any("boo from the ESP32" in ln for ln in bench.lines))
check("...and is logged in ~/bench", "boo from the ESP32" in open(bench.logpath, encoding="utf-8").read())
key("enter")
typ("ping")
key("enter")
time.sleep(0.2)
check("Enter sends a line (CR LF)", os.read(master, 100).endswith(b"ping\r\n"))
key("b", "b")
check("b changes the baud rate", bench.baud == 9600)
key("space")
os.write(master, b"while paused\r\n")
time.sleep(0.4)
check("space pauses the screen, not the log", bench.paused and not any("while paused" in ln for ln in bench.frozen))
key("space")
key("esc")
check("Esc closes the port", bench.port is None and bench.view == "ports")
key("esc")

# --- Writer ----------------------------------------------------------------------------------------------------
shell.open_app("writer")
wr = app()
key("n", "n")
typ("The Tested Configuration")
key("enter")
check("n starts a new piece in ~/writing", wr.view == "edit" and wr.path.endswith("the-tested-configuration.md"))
typ("It was the third spin test of the night.")
key("enter")
typ("Nobody wrote down what the gauge said.")
key("backspace")
typ(".")
key("s", "s", ctrl=True)
saved = open(wr.path, encoding="utf-8").read()
check("typing, Enter and Backspace edit the text; ctrl+S saves", saved.endswith(
    "It was the third spin test of the night.\nNobody wrote down what the gauge said.") and wr.saved)
snap("08-writer")
from ghostink.shell.writer import count_words  # noqa: E402
check("words are counted", count_words("\n".join(wr.paras)) == 20)
key("e", "e", ctrl=True)
epub = os.path.join(home, "books", "the-tested-configuration.epub")
check("ctrl+E makes an EPUB in ~/books", os.path.exists(epub))
bk = books.load_epub(epub)
check("...that the Reader can read", bk.title == "The Tested Configuration" and
      "gauge" in " ".join(t for ch in bk.chapters for _, t in ch.blocks))
key("up")
key("home")
typ("Chapter: ")
check("arrows move through the text", "Chapter: It was" in wr.paras[2])
key("esc")
check("Esc saves and goes back to your files", wr.view == "files" and "Chapter:" in open(wr.path).read())
key("esc")

# --- Adventures ----------------------------------------------------------------------------------------------------
os.makedirs(os.path.join(home, "games"), exist_ok=True)
open(os.path.join(home, "games", "dark_house.z5"), "wb").write(b"\x05" + b"\0" * 63)
shell.open_app("adventures")
adv = app()
check("stories in ~/games are listed", [os.path.basename(g) for g in adv.games] == ["dark_house.z5"])
binpath = os.path.join(home, "bin")
os.makedirs(binpath, exist_ok=True)
fake = os.path.join(binpath, "frotz")
open(fake, "w").write("#!/bin/sh\necho \"FROTZ $1\"\nsleep 5\n")
os.chmod(fake, os.stat(fake).st_mode | stat.S_IEXEC)
os.environ["PATH"] = binpath + ":" + os.environ["PATH"]
key("enter")
settle(None, 1.0)
check("Enter plays it with frotz in a terminal window", app().kind == "frotz:dark_house.z5")
shell._remove(app())
shell.open_app("adventures")
snap("09-adventures")
key("esc")

# --- Gallery ----------------------------------------------------------------------------------------------------
pic = Image.new("RGB", (300, 200), (240, 240, 240))
ImageDraw.Draw(pic).ellipse((50, 30, 250, 170), fill=(120, 60, 90))
pic.save(os.path.join(home, "Pictures", "ghost moon.jpg"))
open(os.path.join(home, "Pictures", "broken.png"), "wb").write(b"not a picture")
shell.open_app("gallery")
g = app()
check("pictures in ~/Pictures are listed", len(g.pics) == 3)
key("enter")
snap("10-gallery-broken")
check("a broken picture gets Ghostie", g.view == "view" and list(g.cache.values()) == [None])
key("right")
snap("11-gallery")
check("arrows step through them", g.i == 1)
g.every = 0
key("s", "s")
settle(None, 0.3)
check("s runs a slideshow", g.slideshow and g.i != 1)
key("esc")
key("esc")

# --- Timer ------------------------------------------------------------------------------------------------------------
shell.open_app("timer")
tm = app()
key("n", "n")
typ("25")
key("enter")
check("n starts a countdown", tm.timers.items and tm.timers.items[0]["name"] == "25 min timer")
key("p", "p")
check("p starts a Pomodoro", any(x["kind"] == "pomo" for x in tm.timers.items))
key("a", "a")
typ("07:30")
key("enter")
check("a sets an alarm", any(x["name"] == "alarm 07:30" for x in tm.timers.items))
snap("12-timer")
check("the bottom bar shows the next one", shell.timers.footer() in ("TIMER 25M", "FOCUS 25M"))
pomo = next(x for x in tm.timers.items if x["kind"] == "pomo")
pomo["end"] = time.time() - 1
settle(lambda: shell.notice)
check("when it's up, an alert", shell.notice and shell.notice[1] == "Break time")
check("...and the Pomodoro moves on to its break", any(x.get("phase") == "break" for x in tm.timers.items))
shell.notice = None
key("esc")

# --- Shelf ----------------------------------------------------------------------------------------------------------------
shell.open_app("shelf")
sh = app()
key("n", "n")
typ("LaserDiscs")
key("enter")
key("enter")                                     # keep the usual columns
check("n makes a shelf (a CSV in ~/shelf)", sh.view == "items" and os.path.exists(os.path.join(home, "shelf",
                                                                                                "LaserDiscs.csv")))
for title, year in (("The Thing", "1982"), ("Alien", "1979"), ("Poltergeist", "1982")):
    key("a", "a")
    typ(title)
    key("enter")
    typ(year)
    key("enter")
    typ("LD")
    key("enter")
    key("enter")
check("a adds things", len(sh.items) == 3)
check("sorted by title", [i["Title"] for i in sh._shown()] == ["Alien", "Poltergeist", "The Thing"])
key("/", "/")
typ("1982")
check("/ narrows it down", len(sh._shown()) == 2)
key("esc")
snap("13-shelf")
key("enter")
key("d", "d")
key("d", "d")
check("d d takes something off", len(sh.items) == 2)
csvtext = open(os.path.join(home, "shelf", "LaserDiscs.csv"), encoding="utf-8").read()
check("it's all kept as CSV", csvtext.startswith("Title,Year,Format,Notes") and "Poltergeist" in csvtext)

# --- Apps lists them all ----------------------------------------------------------------------------------------------
shell.open_app("apps")
labels = [r[0] for r in app().rows]
check("Apps lists the new apps at the top", labels[0] == "GHOSTPIOS" and "Tides & weather" in labels
      and "Send to Ghostie" in labels and labels.index("RASPBERRY PI") > labels.index("Shelf"))
snap("14-apps")

shell.inbox.stop()
srv.shutdown()
print("\nALL PASSED" if ok else "\nFAILURES")
sys.exit(0 if ok else 1)
