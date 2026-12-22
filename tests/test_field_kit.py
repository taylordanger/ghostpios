"""The field kit: Navigator, Airwaves, Sensors, and the town you find them in.

A fake nmcli, iw, ip and ping on the PATH stand in for the Pi's Wi-Fi; a map
server on this machine stands in for Overpass; Port Signal, a town that isn't
there, stands in for the outdoors. Then the apps are used through the shell
with real key events, and every screen is drawn at seven panel sizes.

Frames land in /tmp/ghostink-field-test. Run: python3 tests/test_field_kit.py
"""

import http.server
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import urllib.parse
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
HOME = tempfile.mkdtemp(prefix="field-")
os.environ["HOME"] = HOME
os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"

from PIL import Image, ImageDraw  # noqa: E402

from ghostink import config as configmod  # noqa: E402
from ghostink import setup_desktop as SD  # noqa: E402
from ghostink.senses import gps as G  # noqa: E402
from ghostink.senses import nmea  # noqa: E402
from ghostink.shell import airwaves as A  # noqa: E402
from ghostink.shell import mapdata as M  # noqa: E402
from ghostink.shell import navigator as N  # noqa: E402
from ghostink.shell import qr, town  # noqa: E402
from ghostink.shell.keys import KeyEvent, MotionEvent  # noqa: E402
from ghostink.shell.ui import Shell  # noqa: E402

OUT = "/tmp/ghostink-field-test"
shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(OUT)
ok = True


def check(what, cond):
    global ok
    print(("ok   " if cond else "FAIL ") + what)
    ok = ok and bool(cond)


def until(cond, s=8):
    end = time.monotonic() + s
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.03)
    return False


def shell(size=(400, 300), **kw):
    return Shell(configmod.Config(**{"panel": "mock", "inbox": "off", "timezone": "off", "gps": "off", **kw}), size)


def key(sh, *names):
    for n in names:
        sh.handle(KeyEvent(30, n if len(n) > 1 else n, n if len(n) == 1 else None))


def snap(sh, name):
    sh.render()
    sh.img.convert("L").save(f"{OUT}/{sh.W}-{name}.png")
    return sh.img


# --- the town ----------------------------------------------------------------------------------------------------------
for wide in (True, False):
    seen, todo = {0}, [0]
    while todo:
        at = todo.pop()
        for k in ("left", "right", "up", "down"):
            to = town.move(at, k, wide)
            if to not in seen:
                seen.add(to)
                todo.append(to)
    check(f"the arrows reach every building ({'the whole town' if wide else 'one street'})", seen == set(range(len(town.KINDS))))
sh = shell(home="town")
check("home = town opens on the town", sh.view == "home" and sh._town_live())
snap(sh, "town")
check("every building can be clicked", len(sh.hits["icons"]) == len(town.KINDS))
sh.town_sel = town.KINDS.index("navigator")
key(sh, "enter")
check("Enter at the lighthouse opens Navigator", sh.apps and sh.apps[sh.active].kind == "navigator")
says = town.facts(sh)["says"]
check("every building has something to say for itself", set(says) == set(town.KINDS) and all(b for _, b in says.values()))
sh.stop()
sh = shell(home="icons")
check("home = icons keeps the plain grid", not sh._town_live())
sh.stop()

# --- QR ----------------------------------------------------------------------------------------------------------------
code = A.wifi_code('Lan;tern "Row"', "p:a,ss\\word")
check("a Wi-Fi code's odd characters are escaped", code == 'WIFI:T:WPA;S:Lan\\;tern \\"Row\\";P:p\\:a\\,ss\\\\word;;')
check("an open network says so", A.wifi_code("cafe", "") == "WIFI:T:nopass;S:cafe;;")
try:
    import cv2
    import numpy as np
    good = 0
    texts = ["HI", code, "WIFI:T:WPA;S:lunch-tin-camp;P:" + "x" * 63 + ";;", "https://ghostpios.example/" + "q" * 150]
    for t in texts:
        im = Image.new("1", (320, 320), 1)
        qr.draw(ImageDraw.Draw(im), (10, 10, 310, 310), t)
        big = np.array(im.convert("L").resize((960, 960), Image.NEAREST))
        good += cv2.QRCodeDetector().detectAndDecode(big)[0] == t
    check("a camera's decoder reads our codes back", good == len(texts))
except ImportError:
    print("     (no OpenCV here: QR codes not read back)")

# --- airwaves: a pretend Pi --------------------------------------------------------------------------------------------
BIN = tempfile.mkdtemp(prefix="bin-")
SCAN = r"""*:AA\:BB\:CC\:00\:00\:01:lunch\:tin:6:2437 MHz:92:WPA2
 :AA\:BB\:CC\:00\:00\:02::36:5180 MHz:40:WPA3
 :AA\:BB\:CC\:00\:00\:03:back\\slash:11:2462 MHz:55:
garbage
 :AA\:BB\:CC\:00\:00\:04:six:5:5975 MHz:20:WPA3"""


def fake(name, body):
    with open(f"{BIN}/{name}", "w") as fh:
        fh.write("#!/bin/sh\n" + body)
    os.chmod(f"{BIN}/{name}", 0o755)


with open(f"{BIN}/scan.txt", "w") as fh:
    fh.write(SCAN)
fake("nmcli", f'''echo "$@" >> {BIN}/log
case "$*" in
  *"wifi list"*) cat {BIN}/scan.txt;;
  *"--active"*) printf 'Wired one:802-3-ethernet\\nlunch\\\\:tin:802-11-wireless\\n';;
  *psk*) printf 'lunch\\\\:tin\\nwpa-psk\\nhunter\\\\:2\\n';;
esac
''')
fake("sudo", 'shift; exec "$@"\n')
fake("iw", 'printf "Connected to aa:bb\\n\\tSSID: lunch:tin\\n\\tfreq: 2437.0\\n\\ttx bitrate: 72.2 MBit/s\\n"\n')
fake("ip", f'''case "$*" in
  *route*) echo '[{{"dst":"default","gateway":"192.168.7.1","dev":"wlan0","metric":600}}]';;
  *addr*) echo '[{{"ifname":"wlan0","addr_info":[{{"local":"192.168.7.20","prefixlen":24}}]}}]';;
  *neigh*) cat {BIN}/neigh.json;;
esac
''')
fake("ping", f'''printf '%s\\n' "$*" >> {BIN}/pings
[ -e {BIN}/down ] && case "$*" in *1.1.1.1*) echo "3 packets transmitted, 0 received, 100% packet loss"; exit 1;; esac
echo "3 packets transmitted, 3 received, 0% packet loss, time 400ms"
echo "rtt min/avg/max/mdev = 1.0/4.2/9.0/1.0 ms"
''')
neigh = [{"dst": "192.168.7.1", "lladdr": "aa:bb:cc:00:00:01", "state": ["REACHABLE"]},
         {"dst": "192.168.7.31", "lladdr": "10:20:30:40:50:60", "state": ["STALE"]},
         {"dst": "192.168.7.44", "state": ["FAILED"]}]


def set_neigh(rows):
    with open(f"{BIN}/neigh.json", "w") as fh:
        json.dump(rows, fh)


set_neigh(neigh)
os.environ["PATH"] = BIN + ":" + os.environ["PATH"]
nets = A.scan()
check("the scan: colons and backslashes in names, a hidden one, and three bands",
      [(n["ssid"], n["chan"], n["band"], n["lock"]) for n in nets] == [("lunch:tin", 6, 2, "WPA2"),
      ("back\\slash", 11, 2, "open"), ("", 36, 5, "WPA3"), ("six", 5, 6, "WPA3")] and nets[0]["mine"] and nets[0]["dbm"] == -54)
with open(f"{BIN}/wireless", "w") as fh:
    fh.write("Inter-| sta-|\n face | tus |\n wlan0: 0000   58.  -52.  -256        0\n")
check("the connected network's own strength", A.quick(f"{BIN}/wireless")["dbm"] == -52)
check("...and no Wi-Fi at all", A.quick("/nowhere") is None)

real_names = A.socket.getaddrinfo
A.socket.getaddrinfo = lambda *a, **k: [1]
k = A.checkup()
check("the link, a hop at a time: all well", k["ip"] == "192.168.7.20" and k["ssid"] == "lunch:tin"
      and [h[2] for h in k["hops"][:2]] == [4.2, 4.2] and k["verdict"] == "Clean all the way through.")


def broken(*a, **k):
    raise OSError("no names")


A.socket.getaddrinfo = broken
check("names gone but the internet's there: it says DNS", "DNS" in A.checkup()["verdict"])
open(f"{BIN}/down", "w").close()
check("past the router gone: it blames the provider, not you", "provider" in A.checkup()["verdict"])
os.remove(f"{BIN}/down")
A.socket.getaddrinfo = real_names
hops = lambda r, i, n: {"hops": [("Router", "", r, 0), ("Internet", "", i, 0), ("Names", "", n, 0)], "dbm": -50}  # noqa: E731
check("no router: it says so", "router isn't answering" in A.verdict(hops(None, None, None)))
check("weak but working: it says so", "thin" in A.verdict({**hops(3, 20, 20), "dbm": -80}))

os.remove(f"{BIN}/pings")
rows = A.neighbours()
pinged = {ln.split()[-1] for ln in open(f"{BIN}/pings")}
check("who's home: the router, a stranger, this Pi", [(r["ip"], r["name"]) for r in rows if r["name"]] ==
      [("192.168.7.1", "your router"), ("192.168.7.20", "this Pi")] and len(rows) == 3)
check("only your own network's addresses are ever knocked on",
      len(pinged) == 253 and all(p.startswith("192.168.7.") for p in pinged))
check("nothing's 'new' on the first look", not any(r["new"] for r in rows))
set_neigh(neigh + [{"dst": "192.168.7.50", "lladdr": "3a:00:00:00:00:31", "state": ["REACHABLE"]}])
A.set_label("10:20:30:40:50:60", "the printer")
rows = A.neighbours()
check("a newcomer goes to the top, marked new, and as a phone hiding its address", rows[0]["ip"] == "192.168.7.50"
      and rows[0]["new"] and rows[0]["private"])
check("...once", not any(r["new"] for r in A.neighbours()))
check("a name you gave sticks", next(r for r in rows if r["ip"] == "192.168.7.31")["label"] == "the printer")
check("the list is for you alone", os.stat(A.KNOWN).st_mode & 0o77 == 0)
check("a public address is never swept", A.own_subnet({"ip": "8.8.8.8", "prefix": 24}) is None)
check("a big office network: only your own corner of it",
      str(A.own_subnet({"ip": "10.20.30.40", "prefix": 8})) == "10.20.30.0/24")
check("the code to share, colons and all", A.share_code() == ("lunch:tin", "WIFI:T:WPA;S:lunch\\:tin;P:hunter\\:2;;"))

sh = shell()
a = sh.open_app("airwaves")
until(lambda: a.tick(time.monotonic()) and a.nets)
check("Airwaves opens on the skyline, scanned", len(a.nets) == 4)
snap(sh, "skyline")
key(sh, "enter")
check("Enter hunts the tower", a.tab == 1 and a.target == ("lunch:tin", "AA:BB:CC:00:00:01"))
key(sh, "5", "enter")
until(lambda: a.tick(time.monotonic()) or a.code)
snap(sh, "share")
check("Share shows the code", a.code and a.code[0] == "lunch:tin")
a.tick(time.monotonic() + A.SHARE_S + 1)
check("...and takes it down by itself after two minutes, with a full refresh", a.code is None and sh.clean_next)
sh.stop()

# --- maps --------------------------------------------------------------------------------------------------------------
check("simplify drops what a panel can't show and keeps the corners",
      M.simplify([(45, -124), (45.00001, -123.999), (45, -123.998), (45.01, -123.998)], 5) ==
      [(45, -124), (45, -123.998), (45.01, -123.998)])
way = lambda tags, *pts: {"type": "way", "tags": tags, "geometry": [{"lat": a, "lon": b} for a, b in pts]}  # noqa: E731
answer = {"elements": [
    way({"highway": "primary", "name": "Coast Road"}, (44.63, -124.06), (44.64, -124.05)),
    way({"highway": "proposed"}, (44.63, -124.06), (44.64, -124.05)),
    way({"natural": "coastline"}, (44.60, -124.07), (44.65, -124.07)),
    {"type": "way", "tags": {"man_made": "lighthouse", "name": "Head Light"},
     "bounds": {"minlat": 44.67, "maxlat": 44.68, "minlon": -124.08, "maxlon": -124.07}},
    {"type": "node", "lat": 44.62, "lon": -124.05, "tags": {"amenity": "cafe", "name": "Net & Kettle"}},
    {"type": "node", "lat": 44.62, "lon": -124.05, "tags": {"amenity": "bench"}}]}
asked = []


class Server(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"])).decode()
        asked.append((self.path, urllib.parse.parse_qs(body)["data"][0], self.headers["User-Agent"]))
        busy = self.path == "/busy"
        out = b"busy" if busy else json.dumps(answer).encode()
        self.send_response(429 if busy else 200)
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *a):
        pass


srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Server)
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{srv.server_port}"
M.SERVERS = [base + "/busy", base + "/good"]
m = M.download("Around me", 44.63, -124.05, 1500)
check("a busy server: the next one's asked", [p for p, *_ in asked] == ["/busy", "/good"])
check("one polite question, by name, with a box and a time limit", "ghost" in asked[1][2].lower()
      and "[timeout:60]" in asked[1][1] and "44.61653" in asked[1][1])
check("what comes back: roads and coast, a lighthouse, a cafe; no benches", [ln[0] for ln in m["lines"]] == ["big", "coast"]
      and [p[0] for p in m["places"]] == ["light", "cafe"])
check("it's kept, with its credit", M.saved()[0]["credit"].endswith("OpenStreetMap contributors"))
answer["elements"] = []
try:
    M.download("Nowhere", 0, 0, 1500)
    check("an empty answer isn't a map", False)
except RuntimeError as exc:
    check("an empty answer isn't a map", "nothing mapped" in str(exc) and len(M.saved()) == 1)
big = M.query(44.6, -124.0, 10000)
check("a big area leaves out the footpaths and back streets", "residential" not in big and "footway" not in big)
check("the best map for a spot is the closest-up one", M.best_for([{**m, "r": 10000}, m], (44.63, -124.05)) is m
      and M.best_for([m], (10, 10)) is None)

# --- the trail ---------------------------------------------------------------------------------------------------------
N.quick = lambda: {"dbm": -61, "bars": 3, "ssid": "", "dev": "wlan0"}
gps = G.GPS("off")
gps.want = "/dev/fake"


def stand(east, north):
    la, lo = G.offset(east, north, (44.63, -124.05))
    dm = lambda v, w: f"{int(abs(v)):0{w}d}{abs(v) % 1 * 60:09.6f}"  # noqa: E731
    gps.reader.line(nmea.sentence(f"GPRMC,010203.00,A,{dm(la, 2)},N,{dm(lo, 3)},W,2.0,45.0,211226,,"))
    gps.reader.line(nmea.sentence(f"GPGGA,010203.00,{dm(la, 2)},N,{dm(lo, 3)},W,1,08,1.0,12.0,M,,M,,"))


t = N.Track(HOME + "/trail.json")
stand(0, 0)
check("trail off: nothing kept", not t.poll(gps) and not t.trail)
t.on = True
grew = [t.poll(gps)]
stand(3, 0)
grew.append(t.poll(gps))
stand(30, 0)
grew.append(t.poll(gps))
check("a point every few steps, not for standing still", grew == [True, False, True] and abs(t.walked - 30) < 1)
check("each with its height and the Wi-Fi there", t.trail[-1][3:] == [12.0, -61])
t.marks.append({"name": "Tide <pool> & kelp", "lat": 44.63, "lon": -124.05})
t.save()
check("it comes back after a restart, and only you can read it", N.Track(t.path).trail == t.trail
      and os.stat(t.path).st_mode & 0o77 == 0)
x = ET.fromstring(M.gpx("walk", t.trail, t.marks))
ns = {"g": "http://www.topografix.com/GPX/1/1"}
check("GPX any map program can read", len(x.findall(".//g:trkpt", ns)) == 2
      and x.find("g:wpt/g:name", ns).text == "Tide <pool> & kelp")
check("which way to turn", [N.turn(0, w) for w in (5, 45, 90, 180, 300)] ==
      ["straight on", "bear right", "turn right", "turn around", "turn left"] and N.turn(355, 10) == "straight on")

# --- navigator, used ---------------------------------------------------------------------------------------------------
N.Track._one = t
sh = shell()
sh.senses.gps = gps
n = sh.open_app("navigator")
snap(sh, "nav")
check("the map that covers you is picked by itself", n._map(n.here())["name"] == "Around me")
key(sh, "m", "enter")
check("m, Enter: a mark where you're standing", abs(N.Track.shared().marks[-1]["lat"] - gps.fix.lat) < 1e-6)
key(sh, "3")
key(sh, "enter")
check("Places, Enter: headed there, back on the map", n.tab == 0 and n.target)
key(sh, "right", "+", "h")
check("look about, zoom in, heading up", n.pan[0] > 0 and n.zoom == 1 and n.heading_up)
key(sh, "space", "x")
check("space comes back; x saves the trail", n.pan == [0.0, 0.0] and len(os.listdir(HOME + "/trails")) == 1)
key(sh, "s")
check("s: not headed anywhere", n.target is None)
key(sh, "5")
snap(sh, "nav-plug")
check("Plug in lists the demo walk", any(s[0] == "demo" for s in n._src()))
n.sel = [s[0] for s in n._src()].index("demo")
key(sh, "enter")
gps.start()
until(lambda: gps.fresh())
snap(sh, "nav-demo")
check("the demo walk is in Port Signal, and leaves your own trail alone", n.demo and n._map(n.here())["name"] == "Port Signal"
      and not N.Track.shared().poll(gps))
check("the choice is remembered", G.saved_choice() == "demo")
G.save_choice("off")
gps.stop()
sh.stop()

# --- sensors, used -----------------------------------------------------------------------------------------------------
sh = shell()
s = sh.open_app("sensors")
check("with nothing wired up, it opens on the wiring", s.tab == 3)
snap(sh, "wiring")
key(sh, "p")
check("p pretends", until(lambda: sh.senses.air.fresh and sh.senses.motion_label == "demo"))
key(sh, "2", "c")
sh.senses.motion.g = (0, 0, 1)
key(sh, "enter")
sh.senses.motion.g = (0, 0.9, 0.4)
key(sh, "enter")
check("taught which way is up, in two poses", s.teach is None and "Got it" in s.note)
sh.on_motion(MotionEvent("tilt-right"))
sh.on_motion(MotionEvent("shake"))
check("on the level, being tipped about isn't a command", not sh.exorcise_until and s.tab == 1)
key(sh, "1", "p")
check("p again stops, and none of it is kept", until(lambda: not sh.senses.air.fresh) and not sh.senses.air.points)
sh.stop()

# --- every screen, every size ------------------------------------------------------------------------------------------
for size in ((400, 300), (640, 384), (800, 480), (300, 400), (264, 176), (296, 128), (250, 122)):
    sh = shell(size, senses="demo", home="town")
    sh.senses.start()
    until(lambda: sh.senses.air.fresh and sh.senses.gps.fresh())
    blank = []
    snap(sh, "home")
    for kind, tabs in (("navigator", 5), ("airwaves", 5), ("sensors", 4)):
        a = sh.open_app(kind)
        until(lambda: getattr(a, "nets", True), 3) or a.tick(0)
        for i in range(tabs):
            a.set_tab(i)
            for _ in range(5):
                a.tick(time.monotonic())
                time.sleep(0.02)
            im = snap(sh, f"{kind}-{i}")
            if len(im.getcolors()) < 2:
                blank.append((kind, i))
        sh.close_app() if hasattr(sh, "close_app") else None
    check(f"{size[0]}x{size[1]}: fourteen screens and the town", not blank)
    sh.stop()

# --- the bridge for Starlight Navigator, on a pretend board -----------------------------------------------------------
import types  # noqa: E402

said = []


class Done(Exception):
    pass


class Port:
    def __init__(self, *a, **k):
        self.left = [ln.encode() + b"\r\n" for ln in G.demo_sentences(20)]

    def read(self, n):
        if not self.left:
            raise Done
        return self.left.pop(0)


src = open(ROOT + "/extras/starlight_bridge/code.py").read().replace("DHT_PIN = None ", "DHT_PIN = 5 ")
fakes = {"board": types.SimpleNamespace(TX=0, RX=1), "busio": types.SimpleNamespace(UART=Port),
         "usb_cdc": types.SimpleNamespace(console=types.SimpleNamespace(write=said.append)),
         "adafruit_dht": types.SimpleNamespace(DHT11=lambda pin: types.SimpleNamespace(temperature=21.5, humidity=48))}
sys.modules.update(fakes)
try:
    exec(compile(src, "code.py", "exec"), {"__name__": "__main__"})
except Done:
    pass
for name in fakes:
    del sys.modules[name]
r = nmea.Reader()
r.bytes(b"".join(said))
check("what the board sends is what Navigator hears: a fix, satellites, and the DHT11", r.fix.ok and len(r.fix.sats) == 8
      and r.extra == {"T": 21.5, "H": 48.0})

# --- the image gets the serial port and the bus ------------------------------------------------------------------------
boot = tempfile.mkdtemp()
with open(boot + "/config.txt", "w") as fh:
    fh.write("dtparam=spi=on\n")
first = SD.enable_gps_uart(boot)
text = open(boot + "/config.txt").read()
check("a Pi 5's serial pins, and only a Pi 5's", first.startswith("turned on") and "[pi5]\ndtparam=uart0=on\n[all]" in text)
check("once", SD.enable_gps_uart(boot) == "already on" and open(boot + "/config.txt").read() == text)
with open(boot + "/config.txt", "w") as fh:
    fh.write("dtparam=spi=on\n")
with open(boot + "/ghostink.txt", "w") as fh:
    fh.write("buttons = up:15 down:5\n")
check("not if a button's on one of them", "left off" in SD.enable_gps_uart(boot))
root = tempfile.mkdtemp()
SD.load_i2c_dev(root)
check("i2c-dev is loaded at boot", "i2c-dev" in open(root + "/etc/modules-load.d/ghostink.conf").read())

print("\nALL PASSED" if ok else "\nFAILURES")
sys.exit(0 if ok else 1)
