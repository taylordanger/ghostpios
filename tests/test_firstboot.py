"""First-boot account form: scripted keys on a mock panel, then (as root, on a
throwaway placeholder user) the real account change."""

import os
import pwd
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from ghostink import config as configmod  # noqa: E402
from ghostink.mirror import Mirror  # noqa: E402
from ghostink.panels.mock import MockPanel  # noqa: E402
from ghostink.shell import firstboot as fbmod  # noqa: E402
from ghostink.shell import keys as K  # noqa: E402
from ghostink.shell.ui import ShellSource  # noqa: E402

OUT = "/tmp/ghostink-firstboot-test"
os.makedirs(OUT, exist_ok=True)
ok = True


def check(label, cond):
    global ok
    print(("ok  " if cond else "FAIL"), label)
    ok = ok and cond


made = []
fb = fbmod.FirstBoot((400, 300), create=lambda n, p: (time.sleep(0.3), made.append((n, p))), keyboard=False)
cfg = configmod.Config(panel="mock", settle_ms=40, max_latency_ms=100, poll_ms=20)
panel = MockPanel((400, 300), os.path.join(OUT, "panel"), partial_s=0.05, full_s=0.2)
fb.start()
mirror = Mirror(ShellSource(fb), panel, 0, cfg)
stop = threading.Event()
threading.Thread(target=mirror.run, args=(stop,), daemon=True).start()
kb = fb.keyboard


def settle(t=0.3):
    time.sleep(t)


def snap(name):
    with fb.lock:
        fb.img.save(os.path.join(OUT, f"{name}.png"))


settle(0.6)
snap("1-form")
# The first thing to come from a keyboard is word that it's there. (That used to be the last thing the form ever heard.)
kb.events.put(K.DeviceEvent("added", "keyboard + mouse", "A Keyboard"))
kb.events.put(K.DeviceEvent("added", "mouse", "A Mouse"))
kb.events.put(K.MouseEvent("move", dx=3, dy=4))
kb.events.put(K.MouseEvent("down", button="left"))
kb.events.put(K.MotionEvent("shake"))
kb.type("Root")
kb.press(K.ENTER)
settle()
snap("2-reserved")
check("reserved name refused", fb.error and "taken" in fb.error and fb.field == 0)
for _ in range(4):
    kb.press(K.BACKSPACE)
kb.type("tay\n")
settle()
check("good name moves to password", fb.field == 1 and fb.values["name"] == "tay" and not fb.error)
kb.type("boo1\nboo2\n")
settle()
snap("3-mismatch")
check("mismatch caught and cleared", "match" in (fb.error or "") and fb.values["pw"] == "" and fb.field == 1)
kb.type("Boo!")
kb.press(K.TAB)
kb.type("Boo!")
snap("4-typed")
kb.press(K.ENTER)
fb.done.wait(5)
settle(0.5)
snap("5-welcome")
check("account made with what was typed", made == [("tay", "Boo!")])
check("welcome shown, passwords wiped", fb.state == "welcome" and fb.values["pw"] == "")
stop.set()
check("frames reached the panel", mirror.stats["partial"] + mirror.stats["full"] >= 4)
print("   refreshes:", mirror.stats)

fbmod.NO_KEYS_S = 0.3
lonely = fbmod.FirstBoot((400, 300), create=lambda n, p: None)
lonely.keyboard.start = lambda: None
lonely.start()
settle(1)
lonely.img.save(os.path.join(OUT, "7-no-keyboard.png"))
check("no keyboard: it asks for one", lonely.keyless)
lonely.keyboard.events.put(K.DeviceEvent("added", "keyboard", "At Last"))
settle(0.5)
check("and carries on when there is one", not lonely.keyless and lonely.keyboards == ["At Last"])
lonely.keyboard.events.put(object())
lonely.keyboard.type("x")
settle(0.5)
check("nothing that turns up stops it listening", lonely.values["name"] == "x")
lonely.stop()

# Small panel layout doesn't crash.
small = fbmod.FirstBoot((296, 128), create=lambda n, p: None, keyboard=False)
small.render()
small.img.save(os.path.join(OUT, "6-small.png"))

# Real account change, root only: rename a locked placeholder like Pi OS's "pi".
if os.geteuid() == 0:
    for u in ("ghosttest", "pitest"):
        subprocess.run(["userdel", "-r", u], capture_output=True)
    subprocess.run(["useradd", "-m", "-u", "31000", "-s", "/bin/bash", "pitest"], check=True)
    subprocess.run(["usermod", "-L", "pitest"], check=True)
    saved_user = open("/etc/ghostink/user").read() if os.path.exists("/etc/ghostink/user") else None
    try:
        fbmod.create_account("ghosttest", "s3cret pass", first_uid=31000)
        ent = pwd.getpwnam("ghosttest")
        check("placeholder renamed, same UID", ent.pw_uid == 31000 and ent.pw_dir == "/home/ghosttest"
              and os.path.isdir("/home/ghosttest"))
        h = subprocess.run(["getent", "shadow", "ghosttest"], capture_output=True, text=True).stdout.split(":")[1]
        salt = h.split("$")[2]
        again = subprocess.run(["openssl", "passwd", "-6", "-salt", salt, "-stdin"], input="s3cret pass\n",
                               capture_output=True, text=True).stdout.strip()
        check("password set", h == again)
        groups = subprocess.run(["id", "-nG", "ghosttest"], capture_output=True, text=True).stdout.split()
        check("in sudo group", "sudo" in groups)
        check("recorded for the launcher", open("/etc/ghostink/user").read().strip() == "ghosttest")
        check("sudo isn't thrown open to do it", not os.path.exists("/etc/sudoers.d/010_ghostink-nopasswd"))
    finally:
        subprocess.run(["rm", "-f", "/etc/sudoers.d/010_ghostink-nopasswd"])
        subprocess.run(["userdel", "-r", "ghosttest"], capture_output=True)
        subprocess.run(["userdel", "-r", "pitest"], capture_output=True)
        if saved_user is None:
            subprocess.run(["rm", "-rf", "/etc/ghostink"])
        else:
            open("/etc/ghostink/user", "w").write(saved_user)
else:
    print("skip account change (not root)")

print("\nALL PASSED" if ok else "\nFAILURES")
sys.exit(0 if ok else 1)
