"""Drive the real InputBridge with a fake keyboard (no /dev/uinput needed):
keys go through evdev -> XTest -> xterm -> Xvfb -> mirror -> mock panel.

Run on a machine with Xvfb + xterm: python3 tests/test_input_bridge.py
"""

import os
import shutil
import sys
import tempfile
import threading
import time
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import evdev  # noqa: E402
from evdev import ecodes  # noqa: E402

from ghostink import config as configmod  # noqa: E402
from ghostink.inputbridge import InputBridge  # noqa: E402
from ghostink.mirror import Mirror  # noqa: E402
from ghostink.panels.mock import MockPanel  # noqa: E402
from ghostink.xserver import FrameSource, FullscreenWM, Session, start_xvfb  # noqa: E402

DISPLAY = 9
OUT = "/tmp/ghostink-bridge-test"


class FakeKeyboard:
    name = "Fake USB Keyboard"

    def __init__(self):
        self._r, self._w = os.pipe()
        self.fd = self._r
        self.queue = []
        self.grabbed = False

    def capabilities(self):
        return {ecodes.EV_KEY: list(range(1, 120))}

    def grab(self):
        self.grabbed = True

    def send(self, code, value):
        self.queue.append(types.SimpleNamespace(type=ecodes.EV_KEY, code=code, value=value))
        os.write(self._w, b"x")

    def read(self):
        os.read(self._r, 4096)
        events, self.queue = self.queue, []
        return events

    def close(self):
        pass


kbd = FakeKeyboard()
evdev.list_devices = lambda: ["/dev/input/fake0"]
evdev.InputDevice = lambda path: kbd

KEYS = {c: getattr(ecodes, f"KEY_{c.upper()}") for c in "abcdefghijklmnopqrstuvwxyz"}
KEYS[" "] = ecodes.KEY_SPACE


def tap(code):
    kbd.send(code, 1)
    kbd.send(code, 0)
    time.sleep(0.03)


def type_text(text):
    for ch in text:
        tap(KEYS[ch])


cfg = configmod.Config(panel="mock", font_size=11, idle_cleanup_s=0, sleep_after_s=0, display=DISPLAY)
shutil.rmtree(OUT, ignore_errors=True)
panel = MockPanel((400, 300), OUT, partial_s=0.05, full_s=0.2)
stop = threading.Event()
fbdir = tempfile.mkdtemp()
xvfb, path = start_xvfb(DISPLAY, (400, 300), fbdir)
session = Session(cfg, stop)
try:
    FullscreenWM(DISPLAY, (400, 300), stop).start()
    session.start()
    mirror = Mirror(FrameSource(path), panel, 0, cfg)
    bridge = InputBridge(DISPLAY, stop, on_refresh=mirror.request_full)
    bridge.start()
    threading.Thread(target=mirror.run, args=(stop,), daemon=True).start()
    time.sleep(3)

    from Xlib import XK, display as xdisplay
    d = xdisplay.Display(f":{DISPLAY}")
    sym = d.keycode_to_keysym(ecodes.KEY_A + 8, 0)
    print("evdev KEY_A + 8 ->", XK.keysym_to_string(sym), "(expect 'a')")

    type_text("echo bridged keys work")
    tap(ecodes.KEY_ENTER)
    time.sleep(1.5)
    before = list(panel.history)
    kbd.send(ecodes.KEY_LEFTCTRL, 1)
    kbd.send(ecodes.KEY_LEFTALT, 1)
    tap(ecodes.KEY_R)
    kbd.send(ecodes.KEY_LEFTALT, 0)
    kbd.send(ecodes.KEY_LEFTCTRL, 0)
    time.sleep(1.5)
    after = panel.history[len(before):]
    print("grabbed:", kbd.grabbed)
    print("history:", " ".join(panel.history))
    print("Ctrl+Alt+R produced a full refresh:", "full" in after)
finally:
    stop.set()
    session.terminate()
    xvfb.terminate()
    shutil.rmtree(fbdir, ignore_errors=True)
print("last frame:", os.path.join(OUT, "latest.png"))
