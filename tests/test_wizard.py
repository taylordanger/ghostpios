"""Exercise the setup page over HTTP: a working panel, a hung panel, bad input,
and saving the choice. Uses the simulated panels."""

import json
import os
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.environ["PYTHONPATH"] = ROOT
os.environ["XDG_CONFIG_HOME"] = tempfile.mkdtemp()

from ghostink import config as configmod  # noqa: E402
from ghostink import wizard  # noqa: E402

wizard.TRY_TIMEOUT_S = 4
PORT = 8099
BASE = f"http://127.0.0.1:{PORT}"

wiz = wizard.Wizard(configmod.Config(wizard_port=PORT))
wiz.known.add("mock-hang")  # a panel whose BUSY never clears
result = {}
threading.Thread(target=lambda: result.setdefault("choice", wiz.serve()), daemon=True).start()
time.sleep(0.5)


def post(path, **form):
    req = urllib.request.Request(BASE + path, data=urllib.parse.urlencode(form).encode(), method="POST")
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, json.load(e)


def wait_status():
    while True:
        s = json.load(urllib.request.urlopen(BASE + "/status"))
        if s["state"] != "running":
            return s
        time.sleep(0.3)


page = urllib.request.urlopen(BASE + "/").read().decode()
print("page lists panels:", all(n in page for n in ("waveshare-4in2-v2", "waveshare-2in9-v2", "mock")))
print("bad panel ->", post("/try", panel="nope; rm -rf /", rotate="0")[0])
print("bad rotate ->", post("/try", panel="mock", rotate="45")[0])

print("try mock ->", post("/try", panel="mock", rotate="-1")[0])
print("  status:", wait_status()["state"])
print("try mock-hang ->", post("/try", panel="mock-hang", rotate="-1")[0])
t0 = time.time()
s = wait_status()
print(f"  status: {s['state']} after {time.time() - t0:.1f}s")

print("use mock ->", post("/use", panel="mock", rotate="180")[0])
for _ in range(30):  # serve() returns once the HTTP server has shut down
    if "choice" in result:
        break
    time.sleep(0.1)
print("wizard returned:", result.get("choice"))
cfg = configmod.load()
print("saved config: panel =", cfg.panel, "rotate =", cfg.rotate, "from", cfg.sources)
