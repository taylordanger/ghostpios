"""Send to Ghostie, from the outside: who gets in, who's kept waiting, and what
happens to the card. The server's real; the phones are threads.

  python3 tests/test_inbox.py      (needs nothing but Python and Pillow)
"""

import http.client
import json
import os
import socket
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
HOME = tempfile.mkdtemp(prefix="inbox-")
os.environ["HOME"] = HOME

from ghostink import config as configmod  # noqa: E402
from ghostink.shell import inbox as I  # noqa: E402
from ghostink.shell.keys import KeyEvent  # noqa: E402
from ghostink.shell.ui import Shell  # noqa: E402

fails = 0


def check(what, ok, more=""):
    global fails
    fails += not ok
    print(("ok   " if ok else "FAIL ") + what + (f"  {more}" if not ok and more != "" else ""))


now = [1000.0]
state = os.path.join(HOME, ".local/share/ghostink/inbox.json")
os.makedirs(os.path.dirname(state))
with open(state, "w") as fh:
    json.dump({"code": "0417", "items": [{"kind": "text", "text": "from before", "t": 1}, 7, {"text": None}]}, fh)
box = I.Inbox(port=0, clock=lambda: now[0])
box.start()


def ask(path="/send", body=None, code="", key="", name="", source="127.0.0.1", port=None):
    """(status, what it said, the key it handed over)"""
    head = {"X-Code": code, "X-Key": key, "X-Name": name}
    c = http.client.HTTPConnection("127.0.0.1", port or box.port, timeout=15, source_address=(source, 0))
    try:
        c.request("POST", path, body=json.dumps({"text": "boo"}) if body is None else body, headers=head)
        r = c.getresponse()
        return r.status, r.read().decode(), r.getheader("X-Key") or ""
    finally:
        c.close()


def wrong(n=1):
    return f"{(int(box.code) + n) % 10 ** I.DIGITS:0{I.DIGITS}d}"


# --- the code ------------------------------------------------------------------------------------------------------
check("a four-digit code from before is swapped for six", len(box.code) == 6 and box.code.isdigit(), box.code)
check("and what came in before is still there, without the rubbish", [i["text"] for i in box.state["items"]] == ["from before"], box.state["items"])
check("it's the same code tomorrow", I.load_state()["code"] == box.code)
check("only you can read it", os.stat(state).st_mode & 0o077 == 0, oct(os.stat(state).st_mode))
check("codes don't repeat", len({I.make_code() for _ in range(300)}) > 290)

# --- getting in ----------------------------------------------------------------------------------------------------
check("no code", ask()[0] == 403)
check("the wrong one", ask(code=wrong())[0] == 403)
status, _, key = ask(code=box.code[:3] + " " + box.code[3:])
check("the right one, typed the way it's shown", status == 200 and len(key) > 20, (status, key))
check("after that the phone's key does it", ask(key=key)[0] == 200 and ask(key=key)[2] == "")
check("somebody else's won't", ask(key=key[:-1] + ("a" if key[-1] != "a" else "b"))[0] == 403)
with open(state) as fh:
    kept = fh.read()
check("the key itself isn't written down", key not in kept and I._sum(key) in kept)
again = I.Inbox(port=0)
check("and it's still good after a restart", again.let_in(key, "") == (True, ""))

# --- guessing --------------------------------------------------------------------------------------------------------
box.wrong = box.waits = 0
got = {}


def guess(n):
    s = ask(code=wrong(n + 1), source=f"127.0.{n // 200 + 1}.{n % 200 + 1}")[0]
    got[s] = got.get(s, 0) + 1


threads = [threading.Thread(target=guess, args=(n,)) for n in range(10)]
for t in threads:
    t.start()
for t in threads:
    t.join()
check("ten wrong codes from ten different addresses", got == {403: 10}, got)
check("and then not even the right one's listened to", ask(code=box.code, source="127.0.9.9")[0] == 429)
check("the phone it knows isn't kept waiting", ask(key=key)[0] == 200)
check("you're told", box.take_alarm() and not box.take_alarm())
now[0] += 59
check("a minute's a minute", ask(code=box.code)[0] == 429)
now[0] += 2
check("then it listens again", ask(code=wrong())[0] == 403)
waits = []
for _ in range(8):
    while box.clock() >= box.shut_until:
        ask(code=wrong())
    waits.append(round(box.shut_until - now[0]))
    now[0] = box.shut_until + 0.1
check("each wait's twice the last, up to an hour", waits == [120, 240, 480, 960, 1920, 3600, 3600, 3600], waits)
tried = 0
start = now[0]
while now[0] - start < 24 * 3600:                              # somebody who never gives up
    while box.clock() >= box.shut_until:
        box.let_in("", wrong(tried % 900000 + 1))
        tried += 1
    now[0] = box.shut_until + 0.1
check("a whole day of it is a few hundred guesses in a million", tried < 300, tried)
check("the right code still works, and all's forgiven", ask(code=box.code)[0] == 200 and box.waits == 0)

many = [threading.Thread(target=lambda n=n: box.let_in("", wrong(n + 1))) for n in range(400)]
before, box.wrong, box.waits, box.shut_until = box.wrong, 0, 0, 0.0
heard = []
real = I.hmac.compare_digest
I.hmac.compare_digest = lambda a, b: heard.append(1) or real(a, b)
for t in many:
    t.start()
for t in many:
    t.join()
I.hmac.compare_digest = real
phones = len(box.state["phones"])
check("four hundred at the same moment are still only ten", box.shut_until > now[0] and len(heard) <= 10, len(heard))

# --- a new code -----------------------------------------------------------------------------------------------------
old = box.code
box.new_code()
check("a new code forgets every phone, and the wait", box.code != old and ask(key=key)[0] == 403 and ask(code=box.code)[0] == 200)

# --- files -----------------------------------------------------------------------------------------------------------
key = ask(code=box.code)[2]
s, _, _ = ask("/file", b"x" * 3000, key=key, name="..%2F..%2Fetc%2Fpasswd.txt")
check("a name can't climb out of the folder", s == 200 and os.listdir(os.path.join(HOME, "books")) == ["passwd.txt"], os.listdir(os.path.join(HOME, "books")))
got = []
threads = [threading.Thread(target=lambda n=n: got.append(ask("/file", bytes([n]) * 1000, key=key, name="same.bin")[0])) for n in range(6)]
for t in threads:
    t.start()
for t in threads:
    t.join()
down = os.path.join(HOME, "Downloads")
check("six at once with one name are six files", got == [200] * 6 and len(os.listdir(down)) == 6
      and len({open(os.path.join(down, n), "rb").read() for n in os.listdir(down)}) == 6, os.listdir(down))
real_free = I.shutil.disk_usage
I.shutil.disk_usage = lambda p: type("U", (), {"free": I.SPARE + 1000})
s, said, _ = ask("/file", b"x" * 500_000, key=key, name="big.bin")
check("it won't fill the card", s == 507 and "full" in said and "big.bin" not in os.listdir(down), (s, said))
I.shutil.disk_usage = real_free
c = socket.create_connection(("127.0.0.1", box.port))
c.sendall(f"POST /file HTTP/1.0\r\nX-Key: {key}\r\nX-Name: half.bin\r\nContent-Length: 90000\r\n\r\n".encode() + b"x" * 5000)
time.sleep(0.3)
part = [n for n in os.listdir(down) if n.endswith(I.PART)]
c.close()
until = time.time() + 5
while time.time() < until and any(n.endswith(I.PART) for n in os.listdir(down)):
    time.sleep(0.02)
check("a file that stops half way leaves nothing behind", part and not any("half" in n or n.endswith(I.PART) for n in os.listdir(down)), os.listdir(down))
open(os.path.join(down, ".abc" + I.PART), "w").close()
open(os.path.join(down, "mine.part"), "w").close()
box.stop()
box = I.Inbox(port=0)
box.start()
check("nor does one the Pi was turned off during (and yours aren't touched)", "mine.part" in os.listdir(down)
      and not any(n.endswith(I.PART) for n in os.listdir(down)))

# --- being a nuisance ----------------------------------------------------------------------------------------------------
for what, raw in (("a negative length", b"POST /send HTTP/1.0\r\nX-Key: %s\r\nContent-Length: -5\r\n\r\n" % key.encode()),
                  ("no length", b"POST /send HTTP/1.0\r\nX-Key: %s\r\n\r\n" % key.encode()),
                  ("JSON that isn't what it should be", b"POST /send HTTP/1.0\r\nX-Key: %s\r\nContent-Length: 4\r\n\r\n[1]\n" % key.encode())):
    c = socket.create_connection(("127.0.0.1", box.port), timeout=5)
    c.sendall(raw)
    said = c.recv(200)
    c.close()
    check(what, b" 400 " in said.split(b"\r\n")[0], said[:60])
idle = [socket.create_connection(("127.0.0.1", box.port)) for _ in range(I.AT_ONCE + 5)]
time.sleep(0.3)
for c in idle:
    c.close()
until = time.time() + 5
s = 0
while time.time() < until and s != 200:
    try:
        s = ask(key=key)[0]
    except OSError:
        time.sleep(0.05)
check("a crowd that says nothing goes away again", s == 200, s)

# --- on the panel ----------------------------------------------------------------------------------------------------------
sh = Shell(configmod.Config(panel="mock", timezone="off", senses="off", inbox="off"), (400, 300))
sh.inbox = box
app = sh.open_app("inbox")
sh.render()
x0, y0, x1, y1 = app._code_at
pane = sh.hits["panes"][0]["content"]
sh.px, sh.py = pane[0] + (x0 + x1) / 2, pane[1] + 25
old = box.code
sh._click(int(sh.px), int(sh.py), "left")
check("a click on the code asks first", sh.confirm and "code" in sh.confirm[0] and box.code == old)
sh.render()
bx = sh.hits["confirm"]
sh._click((bx[0] + bx[2]) // 2, (bx[1] + bx[3]) // 2, "left")
check("and YES makes a new one", box.code != old and not box.state["phones"])
sh.handle(KeyEvent(0, "c", "c"))
check("so does c", sh.confirm is not None)
sh.confirm = None
for n in range(I.WRONG):
    ask(code=wrong(n + 1))
sh._tick()
check("if somebody's guessing, Ghostie says so", sh.toast and "guessing" in sh.toast[0], sh.toast)
box.stop()
print("\n%s" % ("ALL PASSED" if not fails else f"{fails} FAILED"))
sys.exit(bool(fails))
