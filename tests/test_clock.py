"""The clock: a time zone worked out once online (from Tides & weather's place,
or the network), set by hand in Time & date, or named in ghostink.txt; the
Pi's own zone set to match; 12- or 24-hour."""

import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
home = tempfile.mkdtemp(prefix="clockhome-")
os.environ["HOME"] = home
os.environ.pop("TZ", None)

from ghostink import config as configmod, rights  # noqa: E402
from ghostink.shell import clock as clockmod  # noqa: E402
from ghostink.shell.keys import KeyEvent  # noqa: E402
from ghostink.shell.ui import Shell  # noqa: E402

ok = True


def check(label, cond):
    global ok
    print(("ok  " if cond else "FAIL"), label)
    ok = ok and cond


# Nothing here really changes this machine's zone: commands are recorded instead.
ran = []
sys_zone = ["Europe/London"]


def fake_run(cmd, **kw):
    ran.append(cmd)
    if cmd[-2:] == ["Timezone", "--value"] or cmd[-3:-1] == ["-p", "Timezone"]:
        return subprocess.CompletedProcess(cmd, 0, stdout=sys_zone[0] + "\n", stderr="")
    if "NTPSynchronized" in cmd:
        return subprocess.CompletedProcess(cmd, 0, stdout="yes\n", stderr="")
    if "set-timezone" in cmd:
        sys_zone[0] = cmd[-1]
    return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")


clockmod.subprocess = rights.subprocess = types.SimpleNamespace(
    run=fake_run, CompletedProcess=subprocess.CompletedProcess, SubprocessError=subprocess.SubprocessError,
    TimeoutExpired=subprocess.TimeoutExpired, DEVNULL=subprocess.DEVNULL)
rights.HELPER = "/nowhere"


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps({"timezone": "America/Los_Angeles"}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
clockmod.LOOKUPS = [("http://127.0.0.1:1/nothing", "timezone"),
                    (f"http://127.0.0.1:{srv.server_address[1]}/", "timezone")]

check("time zones are known", clockmod.valid("America/Los_Angeles") and not clockmod.valid("Mars/Olympus")
      and not clockmod.valid("../../etc/passwd"))
zones = clockmod.all_zones()
check("the list of zones is the real one", "America/Los_Angeles" in zones and "Europe/Paris" in zones
      and not any(z.startswith(("posix/", "right/")) for z in zones))
check("the system's zone is read", clockmod.system_zone() == "Europe/London")

# Auto: nobody has chosen, so it's worked out once online.
said = []
c = clockmod.Clock(configmod.Config(), say=lambda lines, secs=0: said.append(lines))
c.start()
end = time.time() + 5
while time.time() < end and c.busy:
    time.sleep(0.05)
c.poll()
check("online, the zone is worked out from the network", c.state.get("zone") == "America/Los_Angeles"
      and c.state.get("how") == "auto")
check("the shell's clock uses it straight away", os.environ.get("TZ") == "America/Los_Angeles"
      and time.strftime("%Z") in ("PST", "PDT"))
check("...and so does the Pi (timedatectl)", any(list(r)[-3:] == ["timedatectl", "set-timezone", "America/Los_Angeles"] for r in ran))
check("Ghostie says what it did", said and "Los Angeles" in said[0][0])
ran.clear()
c2 = clockmod.Clock(configmod.Config(), say=None)
c2.start()
time.sleep(0.2)
check("...once: next time it's just applied", not c2.busy and os.environ["TZ"] == "America/Los_Angeles"
      and not any("set-timezone" in r for r in ran))

# Tides & weather's place wins over the network.
os.makedirs(os.path.dirname(clockmod.PLACE_PATH), exist_ok=True)
json.dump({"name": "Honolulu", "lat": 21.3, "lon": -157.8, "tz": "Pacific/Honolulu"}, open(clockmod.PLACE_PATH, "w"))
check("a place in Tides & weather says which zone", clockmod.detect() == ("Pacific/Honolulu",
                                                                         "your place in Tides & weather"))
os.remove(clockmod.PLACE_PATH)

# Named in ghostink.txt: used, no lookup.
c3 = clockmod.Clock(configmod.Config(timezone="Europe/Paris"))
c3.start()
check("timezone = Europe/Paris in ghostink.txt is used", os.environ["TZ"] == "Europe/Paris" and not c3.busy
      and c3.state["how"] == "ghostink.txt")

# 12-hour.
clockmod.apply("America/Los_Angeles", system=False)
t = time.mktime((2026, 12, 10, 20, 54, 0, 0, 0, -1))
clockmod._hours[0] = 24
check("24-hour clock", clockmod.hhmm(t) == "20:54" and clockmod.ampm(t) == "")
clockmod._hours[0] = 12
check("12-hour clock", clockmod.hhmm(t) == "8:54" and clockmod.ampm(t) == "PM")
clockmod._hours[0] = 24

# Time & date, in the shell.
shell = Shell(configmod.Config(panel="mock"), (400, 300))


def key(name, ch=None):
    shell.handle(KeyEvent(30, name, ch))


shell.render()
hit = shell.hits["clock"]
shell._click(hit[0] + 3, 5, "left")
app = shell.apps[shell.active]
check("clicking the time opens Time & date", app.kind == "clock")
shell.render()
shell.img.convert("L").save("/tmp/ghostink-clock.png")
key("z", "z")
for ch in "chicago":
    key(ch, ch)
check("typing finds zones", app._matches() == ["America/Chicago"])
key("enter")
check("Enter uses it", os.environ["TZ"] == "America/Chicago" and shell.clock.state["how"] == "chosen")
key("h", "h")
shell.render()
check("h switches to the 12-hour clock", clockmod._hours[0] == 12 and shell.clock.state["hours"] == 12)
key("h", "h")

srv.shutdown()
print("\nALL PASSED" if ok else "\nFAILURES")
sys.exit(0 if ok else 1)
