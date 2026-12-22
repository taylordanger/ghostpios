"""Airwaves: who's on the air, and how good your own signal is. Inez is listening.

  Skyline   every network in range as a tower: where it stands is its channel,
            how tall it is is how loud. Crowded channels look crowded.
  Hunt      one network's signal, warmer or colder as you walk about
  Link      your own connection, tested one hop at a time
  Home      what else is on your network, and what's new since last time
  Share     a QR code that lets a phone join your Wi-Fi

It listens and it looks after your own network. It doesn't join, jam or break
into anybody else's.

Keys: Tab or 1-5 views, r look again, Enter hunts the chosen tower,
j join a network (the Pi's own Wi-Fi screen).
"""

import ipaddress
import json
import logging
import os
import re
import shutil
import socket
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor

from . import deck, gfx, qr
from .appbase import App
from .gfx import B, F12, F12B, Wt
from .operators import TabbedApp, panel
from .widgets import Fetcher, LineInput

log = logging.getLogger("ghostink.airwaves")

KNOWN = os.path.expanduser("~/.local/share/ghostink/airwaves.json")
SHARE_S = 120                       # a password doesn't stay on the glass longer than this


# ============================================================================================================
# Asking the Pi. Everything returns plain data; nothing here needs root except the saved password.
def _run(argv, timeout=20, sudo=False):
    if sudo and os.geteuid() != 0:
        argv = ["sudo", "-n"] + argv
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout,
                           env={**os.environ, "LC_ALL": "C"})
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout if r.returncode == 0 else None


def split_terse(line):
    """nmcli -t output: fields split on ':' with '\\:' for a real one."""
    return [f.replace("\\:", ":").replace("\\\\", "\\") for f in re.split(r"(?<!\\):", line)]


def dbm_of(percent):
    """NetworkManager's 0-100 back to something like dBm."""
    return round(percent / 2 - 100)


def bars_of(dbm):
    return 4 if dbm >= -55 else 3 if dbm >= -67 else 2 if dbm >= -75 else 1


def parse_scan(text):
    """[{ssid, bssid, chan, band, dbm, lock, mine}], loudest first."""
    out = []
    for line in (text or "").splitlines():
        f = split_terse(line)
        if len(f) < 7:
            continue
        try:
            chan, freq, sig = int(f[3]), int(f[4].split()[0]), int(f[5])
        except (ValueError, IndexError):
            continue
        out.append({"mine": f[0].strip() == "*", "bssid": f[1], "ssid": f[2], "chan": chan,
                    "band": 2 if freq < 3000 else 5 if freq < 5925 else 6, "dbm": dbm_of(sig),
                    "lock": f[6].strip() or "open"})
    return sorted(out, key=lambda n: -n["dbm"])


SCAN = ["nmcli", "-t", "-f", "IN-USE,BSSID,SSID,CHAN,FREQ,SIGNAL,SECURITY", "device", "wifi", "list", "--rescan"]


def scan(fresh=True):
    text = None
    if fresh:
        text = _run(SCAN + ["yes"], 30) or _run(SCAN + ["yes"], 30, sudo=True)
    if text is None:
        text = _run(SCAN + ["no"], 10)
    if text is None:
        raise RuntimeError("no Wi-Fi here" if shutil.which("nmcli") else "this needs NetworkManager (nmcli)")
    return parse_scan(text)


def quick(path="/proc/net/wireless"):
    """The connected network's signal, cheaply: {ssid, dbm, bars} or None."""
    try:
        with open(path) as fh:
            rows = fh.read().splitlines()[2:]
        f = rows[0].split()
        dbm = int(float(f[3].rstrip(".")))
        if dbm > 0:
            dbm -= 256
    except (OSError, IndexError, ValueError):
        return None
    if dbm <= -110 or dbm >= 0:
        return None
    return {"dev": f[0].rstrip(":"), "dbm": dbm, "bars": bars_of(dbm), "ssid": _ssid.get("name", "")}


_ssid = {}                          # remembered from the last look at the link


def link():
    """Your own connection."""
    out = {"dev": "", "ssid": "", "dbm": None, "chan": None, "rate": "", "ip": "", "gateway": "", "dns": []}
    try:
        routes = json.loads(_run(["ip", "-j", "-4", "route", "show", "default"]) or "[]")
        if routes:
            r = min(routes, key=lambda x: x.get("metric", 0))
            out["dev"], out["gateway"] = r.get("dev", ""), r.get("gateway", "")
        for a in json.loads(_run(["ip", "-j", "-4", "addr", "show"]) or "[]"):
            if a.get("ifname") == out["dev"]:
                info = next(iter(a.get("addr_info", [])), {})
                out["ip"], out["prefix"] = info.get("local", ""), info.get("prefixlen", 24)
    except ValueError:
        pass
    q = quick()
    if q:
        out["dbm"] = q["dbm"]
    text = _run(["iw", "dev", out["dev"] or "wlan0", "link"]) or ""
    m = re.search(r"SSID: (.+)", text)
    out["ssid"] = m.group(1).strip() if m else ""
    m = re.search(r"freq: ([\d.]+)", text)
    if m:
        out["freq"] = int(float(m.group(1)))
    m = re.search(r"tx bitrate: ([\d.]+ \w+/s)", text)
    out["rate"] = m.group(1) if m else ""
    if out["ssid"]:
        _ssid["name"] = out["ssid"]
    try:
        with open("/etc/resolv.conf") as fh:
            out["dns"] = re.findall(r"^nameserver\s+(\S+)", fh.read(), re.M)[:2]
    except OSError:
        pass
    return out


def ping(host, n=3):
    """(average ms, % lost); (None, 100) when nothing comes back."""
    text = ""
    try:
        text = subprocess.run(["ping", "-n", "-c", str(n), "-i", "0.3", "-W", "2", host], capture_output=True,
                              text=True, timeout=5 + 2 * n, env={**os.environ, "LC_ALL": "C"}).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None, 100
    lost = re.search(r"([\d.]+)% packet loss", text)
    avg = re.search(r"= [\d.]+/([\d.]+)/", text)
    return (float(avg.group(1)) if avg else None), (float(lost.group(1)) if lost else 100)


def checkup():
    """The link, tried one hop at a time, and what that means."""
    k = link()
    k["at"] = time.time()
    k["hops"] = []
    if not k["ip"]:
        k["verdict"] = "Not on any network. Press j to join one."
        return k
    ms, lost = ping(k["gateway"]) if k["gateway"] else (None, 100)
    k["hops"].append(("Router", k["gateway"], ms, lost))
    ms2, lost2 = ping("1.1.1.1")
    k["hops"].append(("Internet", "1.1.1.1", ms2, lost2))
    t = time.monotonic()
    try:
        socket.getaddrinfo("raspberrypi.com", 443)
        k["hops"].append(("Names", "DNS", (time.monotonic() - t) * 1000, 0))
    except OSError:
        k["hops"].append(("Names", "DNS", None, 100))
    k["verdict"] = verdict(k)
    return k


def verdict(k):
    (r, _, rms, rl), (_, _, ims, il), (_, _, nms, _) = k["hops"]
    if ims is not None and nms is None:
        return "The internet answers, but names don't. That's DNS: restart the router, or set 1.1.1.1 as your DNS."
    if ims is None and nms is None:
        if rms is None:
            return "Your router isn't answering. Move closer, or restart it."
        return "Your router's fine. The internet past it isn't: that's your provider, or the cable to it."
    if k.get("dbm") is not None and k["dbm"] < -75:
        return "It works, but the signal's thin here. Hunt for a better spot."
    if (rl or 0) > 0 or (rms or 0) > 60:
        return "The Wi-Fi hop is dropping things. Crowded channel, or too far from the router."
    if (il or 0) > 0 or (ims or 0) > 200:
        return "Your Wi-Fi's good. The slow part is out past your router."
    return "Clean all the way through."


# -- the neighbours on your own network ------------------------------------------------------------------------
def own_subnet(k):
    """The private network this Pi is on, at most a /24's worth of it, or None."""
    try:
        net = ipaddress.ip_network(f"{k['ip']}/{k.get('prefix', 24)}", strict=False)
    except (KeyError, ValueError):
        return None
    if not net.is_private:
        return None
    return net if net.prefixlen >= 24 else ipaddress.ip_network(f"{k['ip']}/24", strict=False)


def _knock(ip):
    try:
        subprocess.run(["ping", "-n", "-c", "1", "-W", "1", ip], capture_output=True, timeout=3)
    except (OSError, subprocess.TimeoutExpired):
        pass


def _name(ip):
    try:
        return socket.gethostbyaddr(ip)[0].split(".")[0]
    except OSError:
        return ""


def neighbours():
    """[{ip, mac, name, new, label, private}] for everything answering on your own network."""
    k = link()
    net = own_subnet(k)
    if net is None:
        raise RuntimeError("not on a home network")
    with ThreadPoolExecutor(48) as pool:
        list(pool.map(_knock, [str(h) for h in net.hosts() if str(h) != k["ip"]]))
    rows = []
    for n in json.loads(_run(["ip", "-j", "-4", "neigh", "show", "dev", k["dev"]]) or "[]"):
        if n.get("lladdr") and not {"FAILED", "INCOMPLETE"} & set(n.get("state", [])):
            rows.append({"ip": n["dst"], "mac": n["lladdr"].lower()})
    with ThreadPoolExecutor(16) as pool:
        for r, name in zip(rows, pool.map(_name, [r["ip"] for r in rows])):
            r["name"] = "your router" if r["ip"] == k["gateway"] else name
    rows.append({"ip": k["ip"], "mac": "", "name": "this Pi"})
    return remember(rows, k["ssid"] or str(net))


def _load():
    try:
        with open(KNOWN, encoding="utf-8") as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(d):
    os.makedirs(os.path.dirname(KNOWN), exist_ok=True)
    fd = os.open(KNOWN + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(d, fh)
    os.replace(KNOWN + ".tmp", KNOWN)


def remember(rows, where):
    """Mark what hasn't been seen on this network before. The first look is nobody's news."""
    d = _load()
    seen = d.setdefault("nets", {}).setdefault(where, {})
    first = not seen
    for r in rows:
        m = r["mac"]
        r["private"] = bool(m) and int(m[:2], 16) & 2 == 2          # a phone hiding its real address
        r["label"] = seen.get(m, {}).get("label", "") if m else ""
        r["new"] = bool(m) and m not in seen and not first
        if m:
            seen.setdefault(m, {"first": int(time.time())})
    _save(d)
    rows.sort(key=lambda r: (not r["new"], tuple(int(p) for p in r["ip"].split("."))))
    return rows


def set_label(mac, label):
    d = _load()
    for net in d.get("nets", {}).values():
        if mac in net:
            net[mac]["label"] = label
    _save(d)


def wifi_code(ssid, password, kind="WPA"):
    """What a phone's camera wants in a join-this-network QR code."""
    def esc(s):
        return re.sub(r'([\\;,":])', r"\\\1", s)
    if not password:
        return f"WIFI:T:nopass;S:{esc(ssid)};;"
    return f"WIFI:T:{kind};S:{esc(ssid)};P:{esc(password)};;"


def share_code():
    """(ssid, QR text) for the network the Pi is on now."""
    name = None
    for line in (_run(["nmcli", "-t", "-f", "NAME,TYPE", "connection", "show", "--active"]) or "").splitlines():
        f = split_terse(line)
        if len(f) > 1 and "wireless" in f[1]:
            name = f[0]
            break
    if not name:
        raise RuntimeError("the Pi isn't on Wi-Fi")
    text = _run(["nmcli", "-s", "-t", "-g", "802-11-wireless.ssid,802-11-wireless-security.key-mgmt,"
                 "802-11-wireless-security.psk", "connection", "show", name], sudo=True)
    if text is None:
        raise RuntimeError("couldn't read the saved password (it needs sudo)")
    f = [split_terse(t.replace("\\:", "\x00"))[0].replace("\x00", ":") if t else "" for t in
         (text.splitlines() + ["", "", ""])[:3]]
    if f[1] and f[1] not in ("wpa-psk", "sae", "none"):
        raise RuntimeError("a work or school login can't be shared this way")
    return f[0], wifi_code(f[0], f[2])


# ============================================================================================================
DEMO_NETS = [
    {"mine": True, "bssid": "02:00:00:00:00:01", "ssid": "lunch-tin-camp", "chan": 6, "band": 2, "dbm": -48,
     "lock": "WPA2"},
    {"mine": False, "bssid": "02:00:00:00:00:02", "ssid": "FareGull_Guest", "chan": 1, "band": 2, "dbm": -71,
     "lock": "open"},
    {"mine": False, "bssid": "02:00:00:00:00:03", "ssid": "Lantern Row Cinema", "chan": 6, "band": 2, "dbm": -66,
     "lock": "WPA2"},
    {"mine": False, "bssid": "02:00:00:00:00:04", "ssid": "saltbone-hall", "chan": 11, "band": 2, "dbm": -79,
     "lock": "WPA2"},
    {"mine": True, "bssid": "02:00:00:00:00:05", "ssid": "lunch-tin-camp", "chan": 44, "band": 5, "dbm": -57,
     "lock": "WPA2 WPA3"},
    {"mine": False, "bssid": "02:00:00:00:00:06", "ssid": "UNDERTOW-5G", "chan": 149, "band": 5, "dbm": -74,
     "lock": "WPA2"},
    {"mine": False, "bssid": "02:00:00:00:00:07", "ssid": "", "chan": 100, "band": 5, "dbm": -83, "lock": "WPA3"}]


class AirwavesApp(TabbedApp, App):
    title = "airwaves"
    kind = "airwaves"
    TABS = ("Skyline", "Hunt", "Link", "Home", "Share")
    dark = True

    def __init__(self, shell):
        super().__init__(shell)
        self.demo = str(getattr(shell.cfg, "senses", "")).lower() == "demo"
        self.fetch = Fetcher()
        self.nets, self.sel = [], 0
        self.target = None                    # (ssid, bssid) being hunted
        self.trace = []                       # [(time, dBm)]
        self.link = None
        self.homes, self.home_sel = None, 0
        self.naming = None
        self.code = None                      # (ssid, text, shown at)
        self.busy = {}
        self.error = {}
        self.next_hunt = 0.0
        self._towers = []
        self.look("scan")

    # -- fetching ---------------------------------------------------------------------------------------------
    def look(self, what):
        if self.busy.get(what):
            return
        self.busy[what] = True
        self.error.pop(what, None)
        if self.demo:
            fn = {"scan": lambda: [dict(n) for n in DEMO_NETS], "link": self._demo_link,
                  "home": self._demo_home,
                  "share": lambda: ("lunch-tin-camp", wifi_code("lunch-tin-camp", "a-demo-not-a-password"))}[what]
        else:
            fn = {"scan": scan, "link": checkup, "home": neighbours, "share": share_code}[what]
        self.fetch.run(what, fn)

    @staticmethod
    def _demo_link():
        k = {"dev": "wlan0", "ssid": "lunch-tin-camp", "dbm": -48, "freq": 2437, "rate": "72.2 MBit/s",
             "ip": "10.0.0.17", "gateway": "10.0.0.1", "dns": ["10.0.0.1"], "at": time.time(),
             "hops": [("Router", "10.0.0.1", 3.1, 0), ("Internet", "1.1.1.1", 24.0, 0), ("Names", "DNS", 31.0, 0)]}
        k["verdict"] = verdict(k)
        return k

    @staticmethod
    def _demo_home():
        def row(ip, name, mac="", new=False, private=False):
            return {"ip": ip, "name": name, "mac": mac, "new": new, "private": private, "label": ""}
        return [row("10.0.0.31", "", "3a:00:00:00:00:31", True, True), row("10.0.0.1", "your router", "00:00:00:00:00:01"),
                row("10.0.0.12", "printer", "00:00:00:00:00:12"), row("10.0.0.17", "this Pi")]

    def tick(self, now):
        changed = False
        for key, res, exc in self.fetch.take():
            self.busy[key] = False
            changed = True
            if exc is not None:
                self.error[key] = str(exc)[:80]
                log.info("%s: %s", key, exc)
                continue
            if key == "scan":
                keep = self.nets[self.sel]["bssid"] if self.nets and self.sel < len(self.nets) else None
                self.nets = res
                self.sel = next((i for i, n in enumerate(res) if n["bssid"] == keep), 0)
                if self.target and self.tab == 1:
                    hit = next((n for n in res if n["bssid"] == self.target[1]), None)
                    self._heard(hit["dbm"] if hit else None)
            elif key == "link":
                self.link = res
            elif key == "home":
                self.homes, self.home_sel = res, 0
            elif key == "share":
                self.code = (*res, now)
        if self.tab == 1 and self.target and now >= self.next_hunt:
            q = quick() if self._own_target() and not self.demo else None
            if self.demo:
                import math
                self._heard(round(-62 + 14 * math.sin(now / 9)))
                self.next_hunt = now + 2
                changed = True
            elif q:                             # your own network's strength is there for the asking
                self._heard(q["dbm"])
                self.next_hunt = now + 2
                changed = True
            elif not self.busy.get("scan"):
                self.look("scan")
                self.next_hunt = now + 6
        if self.code and now - self.code[2] > SHARE_S:
            self._forget_code()
            changed = True
        return changed

    def _own_target(self):
        return any(n["mine"] and n["bssid"] == self.target[1] for n in self.nets)

    def _heard(self, dbm):
        self.trace = (self.trace + [(time.time(), dbm)])[-60:]

    def _forget_code(self):
        """Off the glass, and no ghost of it left behind."""
        self.code = None
        self.shell.clean_next = True

    @property
    def keeps_awake(self):
        return self.tab == 1 and self.target is not None

    def close(self):
        if self.code:
            self._forget_code()

    # -- input ---------------------------------------------------------------------------------------------------
    @property
    def esc_closes(self):
        return self.naming is None and self.tab == 0

    def hint(self):
        return {0: "arrows: pick  enter: hunt  r: look again", 1: "r: look again  esc: skyline",
                2: "r: test again  j: join  esc: back", 3: "n: name it  r: look again",
                4: "enter: show it" if not self.code else "esc: hide it"}[self.tab]

    def set_tab(self, i):
        if self.code and i != 4:
            self._forget_code()
        self.tab = i
        if i == 2 and self.link is None:
            self.look("link")
        if i == 3 and self.homes is None:
            self.look("home")
        if i == 1 and self.target is None and self.nets:
            self._hunt(self.nets[self.sel])

    def _hunt(self, n):
        self.target = (n["ssid"] or "(hidden)", n["bssid"])
        self.trace = [(time.time(), n["dbm"])]
        self.next_hunt = 0

    def key(self, ev):
        if self.naming is not None:
            if ev.name == "esc":
                self.naming = None
            elif ev.name == "enter":
                r = self.homes[self.home_sel]
                r["label"] = self.naming.text.strip()[:24]
                if not self.demo:
                    set_label(r["mac"], r["label"])
                self.naming = None
            else:
                return self.naming.key(ev)
            return True
        if self.tab_key(ev):
            return True
        if ev.name == "esc":
            if self.code:
                self._forget_code()
            else:
                self.set_tab(0)
            return True
        if ev.char == "j":
            argv = ["nmtui", "connect"] if os.geteuid() == 0 else ["sudo", "nmtui", "connect"]
            self.shell.open_command("Join Wi-Fi", argv, "network-join")
            return True
        if ev.char == "r":
            self.look({0: "scan", 1: "scan", 2: "link", 3: "home", 4: "share"}[self.tab])
            return True
        if self.tab == 0 and self.nets:
            if ev.name in ("left", "right"):
                order = [i for _, i in self._towers] or list(range(len(self.nets)))
                at = order.index(self.sel) if self.sel in order else 0
                self.sel = order[(at + (1 if ev.name == "right" else -1)) % len(order)]
            elif ev.name in ("up", "down"):
                self.sel = (self.sel + (1 if ev.name == "down" else -1)) % len(self.nets)
            elif ev.name == "enter":
                self._hunt(self.nets[self.sel])
                self.tab = 1
            else:
                return False
            return True
        if self.tab == 3 and self.homes:
            if ev.name in ("up", "down"):
                self.home_sel = (self.home_sel + (1 if ev.name == "down" else -1)) % len(self.homes)
                return True
            if ev.char == "n" and self.homes[self.home_sel]["mac"]:
                self.naming = LineInput("NAME IT", self.homes[self.home_sel]["label"])
                return True
        if self.tab == 4 and ev.name == "enter" and not self.code:
            self.look("share")
            return True
        return False

    def mouse(self, kind, x, y, button=""):
        if kind != "down":
            return False
        if self.tab_click(x, y):
            return True
        if self.tab == 0:
            for (x0, y0, x1, y1), i in self._towers:
                if x0 - self._ox <= x <= x1 - self._ox and y0 - self._oy <= y <= y1 - self._oy:
                    if i == self.sel:
                        self._hunt(self.nets[i])
                        self.tab = 1
                    self.sel = i
                    return True
        if self.tab == 4 and not self.code:
            self.look("share")
            return True
        return False

    # -- drawing ---------------------------------------------------------------------------------------------------
    def draw(self, img, d, box, focused):
        x0, y0, x1, y1 = box
        small = y1 - y0 < 150
        if small and (self.tab != 4 or self.code):
            y = y0
            self._ox, self._oy, self.tab_boxes = x0, y0, []
            if not self.code:
                d.text((x1, y0), self.TABS[self.tab], font=F12B, fill=B, anchor="ra")
        else:
            y = self.draw_tabs(d, box, focused)
        fn = (self._skyline, self._hunting, self._link, self._home, self._share)[self.tab]
        fn(img, d, (x0, y, x1, y1), small)
        if self.naming is not None:
            self.naming.draw(d, (x0 + 10, y1 - 44, x1 - 10, 0), "enter: keep it")

    def _wait(self, what, doing):
        return self.error.get(what) or (doing if self.busy.get(what) else "Nothing yet. Press r.")

    def _clearest(self):
        """The least crowded of the three 2.4 GHz channels that don't overlap."""
        load = {1: 0, 6: 0, 11: 0}
        for n in self.nets:
            if n["band"] == 2 and not n["mine"]:
                for c in load:
                    if abs(n["chan"] - c) < 5:
                        load[c] += max(1, n["dbm"] + 95)
        return min(load, key=load.get), load

    def _skyline(self, img, d, box, small):
        x0, y0, x1, y1 = box
        if not self.nets:
            panel(img, d, box, "inez", [self._wait("scan", "Shh. Listening on every channel...")])
            return
        n = self.nets[self.sel]
        name = n["ssid"] or "(hidden network)"
        info = f"{n['dbm']} dBm  ch {n['chan']}  {'2.4' if n['band'] == 2 else n['band']} GHz  {n['lock']}"
        if small:
            for i, t in enumerate((f"{self.sel + 1}/{len(self.nets)} {name}", info)):
                d.text((x0, y0 + i * 13), t[: (x1 - x0 - (48 if i == 0 else 0)) // 6], font=F12B if i == 0 else F12,
                       fill=B)
            self._towers = []
            return
        ground = y1 - 60
        d.rectangle([x0, y0, x1, ground], fill=B)
        deck.keep((x0, y0, x1, ground))
        # two districts: 2.4 GHz downtown, 5 (and 6) GHz uptown
        split = x0 + (x1 - x0) * 46 // 100
        for (a, b), t in (((x0, split), "2.4 GHz"), ((split + 6, x1), "5 GHz")):
            d.text((a + 4, y0 + 2), t, font=F12, fill=Wt)
            d.line([a + 2, ground - 13, b - 2, ground - 13], fill=Wt)
        def spot(net):
            if net["band"] == 2:
                return x0 + 20 + (split - x0 - 40) * (min(net["chan"], 13) - 1) // 12, 26
            lo, hi = (36, 177) if net["band"] == 5 else (1, 233)
            return split + 24 + (x1 - split - 46) * (max(lo, min(hi, net["chan"])) - lo) // (hi - lo), 20
        for c in (1, 6, 11):
            cx = x0 + 20 + (split - x0 - 40) * (c - 1) // 12
            d.text((cx, ground - 12), str(c), font=F12, fill=Wt, anchor="ma")
        for c in (36, 100, 149):
            cx = split + 24 + (x1 - split - 46) * (c - 36) // 141
            d.text((cx, ground - 12), str(c), font=F12, fill=Wt, anchor="ma")
        base, room = ground - 14, ground - 14 - y0 - 24
        self._towers = []
        order = sorted(range(len(self.nets)), key=lambda i: self.nets[i]["dbm"])
        order = [i for i in order[::-1]][::-1]
        for i in sorted(order, key=lambda i: (i == self.sel, -self.nets[i]["dbm"])):
            net = self.nets[i]
            cx, w = spot(net)
            h = max(8, min(room, (net["dbm"] + 95) * room // 60))
            tb = (cx - w // 2, base - h, cx + w // 2, base)
            sel = i == self.sel
            d.rectangle(tb, fill=Wt if sel else B, outline=Wt)
            ink = B if sel else Wt
            for r, yy in enumerate(range(tb[1] + 5, base - 4, 7)):
                for c, xx in enumerate(range(tb[0] + 4, tb[2] - 3, 5)):
                    if sel or (r * 3 + c * 5 + i) % 4:
                        d.rectangle([xx, yy, xx + 1, yy + 2], fill=ink)
            if net["mine"]:                                # yours flies a flag
                d.line([cx, tb[1] - 11, cx, tb[1]], fill=Wt)
                d.polygon([(cx, tb[1] - 11), (cx + 8, tb[1] - 8), (cx, tb[1] - 5)], fill=Wt)
            elif net["lock"] == "open":
                d.line([cx - 3, tb[1] - 5, cx + 3, tb[1] - 5], fill=Wt)
                d.line([cx, tb[1] - 5, cx, tb[1]], fill=Wt)
            self._towers.append((tb, i))
        self._towers.sort(key=lambda t: t[0][0])
        best, load = self._clearest()
        mine = next((m for m in self.nets if m["mine"] and m["band"] == 2), None)
        tip = f"{len(self.nets)} on the air."
        if mine and mine["chan"] in load and load[mine["chan"]] > load[best] + 15 and mine["chan"] != best:
            tip += f" Channel {best} is quieter than your {mine['chan']}."
        elif n["lock"] == "open":
            tip += " That one's open: anyone can read along."
        elif self.busy.get("scan"):
            tip += " Listening again..."
        panel(img, d, (x0, ground + 5, x1, y1), "inez", [name, info, tip])

    def _hunting(self, img, d, box, small):
        x0, y0, x1, y1 = box
        if not self.target:
            panel(img, d, box, "inez", ["Pick a tower in Skyline first."])
            return
        name = self.target[0]
        heard = [v for _, v in self.trace if v is not None]
        last = self.trace[-1][1] if self.trace else None
        prev = heard[-6:-2]
        trend = (last - sum(prev) / len(prev)) if last is not None and prev else 0
        word = ("Lost it." if last is None else "Warmer." if trend > 2.5 else "Colder." if trend < -2.5
                else "Right on top of it." if last > -42 else "Steady.")
        if small:
            d.text((x0, y0), name[:24], font=F12B, fill=B)
            d.text((x0, y0 + 13), f"{last if last is not None else '--'} dBm  {word}", font=F12B, fill=B)
            return
        r = min((y1 - y0 - 8) // 2, 92)
        cx, cy = x0 + r + 4, y0 + (y1 - y0) // 2
        near = 0 if last is None else max(0.0, min(1.0, (last + 90) / 55))
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=B)
        deck.keep((cx - r, cy - r, cx + r, cy + r), round=True)
        rings = 6
        lit = round(near * rings)
        for k in range(rings, 0, -1):
            rr = r * k // rings - 3
            on = k <= lit
            if rr > 4:
                d.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], fill=Wt if on and k % 2 == lit % 2 else B, outline=Wt)
        d.rectangle([cx - 31, cy - 17, cx + 31, cy + 17], fill=B, outline=Wt)
        gfx.big_text(img, (cx, cy - 15), str(last) if last is not None else "--", scale=2, invert=True)
        tx = x0 + 2 * r + 18
        gfx.bold_text(d, (tx, y0 + 2), name[: (x1 - tx) // 7])
        d.text((tx, y0 + 17), "dBm. Nearer zero is louder.", font=F12, fill=B)
        gfx.big_text(img, (tx, y0 + 34), word if len(word) < 9 else word.split()[0], scale=2, anchor="la")
        gx1, gy0, gy1 = x1 - 2, y0 + 74, y0 + 118
        d.rectangle([tx, gy0, gx1, gy1], outline=B)
        pts = self.trace[-((gx1 - tx - 4) // 4):]
        for i, (_, v) in enumerate(pts):
            if v is not None:
                h = max(1, min(gy1 - gy0 - 4, (v + 95) * (gy1 - gy0 - 4) // 60))
                d.rectangle([tx + 3 + i * 4, gy1 - 2 - h, tx + 5 + i * 4, gy1 - 2], fill=B)
        if y1 - gy1 > 56:
            tip = {"Warmer.": "This way.", "Colder.": "Turn around.", "Lost it.": "Go back to where you last heard it.",
                   "Steady.": "Walk ten steps, then wait for me."}.get(word, "That's as good as it gets.")
            panel(img, d, (tx, gy1 + 8, x1, y1), "inez", [tip])

    def _link(self, img, d, box, small):
        x0, y0, x1, y1 = box
        k = self.link
        if k is None or self.busy.get("link"):
            panel(img, d, box, "inez", [self._wait("link", "Tapping on each hop...")])
            return
        if small:
            d.text((x0, y0), f"{k['ssid'] or k['dev'] or 'offline'} {k['dbm'] or ''}", font=F12B, fill=B)
            d.text((x0, y0 + 13), k["verdict"][: (x1 - x0) // 6], font=F12, fill=B)
            return
        y = panel(img, d, box, "inez", [k["verdict"]]) + 8
        hops = [("This Pi", k["ip"], 0, 0)] + k["hops"]
        w = (x1 - x0) // len(hops)
        for i, (name, where, ms, lost) in enumerate(hops):          # stations along a wire
            cx = x0 + w // 2 + i * w
            good = ms is not None
            if i:
                a, b = cx - w + 15, cx - 15
                if good:
                    d.line([a, y + 13, b, y + 13], fill=B, width=2)
                else:
                    d.line([a, y + 13, (a + b) // 2 - 6, y + 13], fill=B, width=2)
                    d.line([(a + b) // 2 + 6, y + 13, b, y + 13], fill=B, width=2)
                    gfx.sprite(img, gfx.X_GLYPH, (a + b) // 2 - 4, y + 9, scale=2)
            d.ellipse([cx - 13, y, cx + 13, y + 26], fill=B if good else Wt, outline=B, width=2)
            d.text((cx, y + 7), "PI" if i == 0 else f"{ms:.0f}" if good else "?", font=F12B, fill=Wt if good else B,
                   anchor="ma")
            d.text((cx, y + 29), name, font=F12B, fill=B, anchor="ma")
            d.text((cx, y + 41), "" if i == 0 else (f"{ms:.0f} ms" if good else "no answer"), font=F12, fill=B,
                   anchor="ma")
        y += 60
        rows = [("network", f"{k['ssid'] or k['dev']}" + (f", {k['dbm']} dBm" if k["dbm"] else "")),
                ("address", k["ip"]), ("router", k["gateway"]), ("speed", k["rate"] or "wired"),
                ("DNS", ", ".join(k["dns"]))]
        for a, b in rows[: max(0, (y1 - y) // 13)]:
            d.text((x0, y), a, font=F12, fill=B)
            d.text((x0 + 56, y), b[: (x1 - x0 - 56) // 6], font=F12B, fill=B)
            y += 13

    def _home(self, img, d, box, small):
        x0, y0, x1, y1 = box
        if not self.homes:
            panel(img, d, box, "inez", [self._wait("home", "Knocking on every door of your own network. "
                                                           "Ten seconds or so.")])
            return
        news = sum(r["new"] for r in self.homes)
        say = (f"{news} I haven't met before. Yours?" if news else "Nobody new.") + " Press n to name one."
        y = y0
        if not small:
            y = panel(img, d, box, "inez", [f"{len(self.homes)} on your network. " + say]) + 4
        rows = max(1, (y1 - y) // 14)
        top = max(0, min(self.home_sel - rows + 1, len(self.homes) - rows))
        for i, r in enumerate(self.homes[top:top + rows], top):
            sel = i == self.home_sel
            if sel:
                d.rectangle([x0, y, x1, y + 13], fill=B)
            ink = Wt if sel else B
            name = r["label"] or r["name"] or ("a phone or laptop" if r["private"] else "no name")
            d.text((x0 + 4, y + 1), "NEW" if r["new"] else "", font=F12B, fill=ink)
            d.text((x0 + 28, y + 1), name[:24], font=F12B, fill=ink)
            d.text((x1 - 4, y + 1), r["ip"] if small or not r["mac"] else f"{r['mac'][-8:]}  {r['ip']}", font=F12,
                   fill=ink, anchor="ra")
            y += 14

    def _share(self, img, d, box, small):
        x0, y0, x1, y1 = box
        if not self.code:
            y = panel(img, d, box, "inez", [self.error.get("share") or (
                "Reading the saved password..." if self.busy.get("share") else
                "Press Enter for a code your guests can scan to get on this Wi-Fi.")])
            if not small:
                for t in gfx.wrap("It holds your Wi-Fi password, and e-paper keeps a picture even with the power off. "
                                  "So it goes away on its own after two minutes, and the panel is wiped after it.",
                                  x1 - x0):
                    y += 14
                    d.text((x0, y), t, font=F12, fill=B)
            return
        ssid, text, _ = self.code
        side = min(y1 - y0, (x1 - x0) * 3 // 5)
        b = qr.draw(d, (x0, y0, x0 + side, y1), text)
        deck.keep(b)                                  # cameras want it black on white
        tx = b[2] + 8
        d.text((tx, y0 + 4), "Scan to join", font=F12, fill=B)
        for i, t in enumerate(gfx.wrap(ssid, x1 - tx, F12B)[:3]):
            d.text((tx, y0 + 18 + i * 13), t, font=F12B, fill=B)
        if y1 - y0 > 110:
            d.text((tx, y1 - 28), "Gone in 2 minutes.", font=F12, fill=B)
            d.text((tx, y1 - 14), "Esc: hide it now.", font=F12, fill=B)
