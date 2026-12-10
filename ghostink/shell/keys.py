"""Keyboards, read straight from Linux (no X, no Wayland).

Every keyboard the Pi sees, USB or Bluetooth, hot-plugged too, is grabbed
so the text console underneath doesn't also get the keys. Presses turn into
KeyEvents with the modifiers applied (US layout for now).
"""

import logging
import queue
import select
import threading
import time
from dataclasses import dataclass

log = logging.getLogger("ghostink.keys")

# Linux input key codes (linux/input-event-codes.h); stable across kernels.
ESC, BACKSPACE, TAB, ENTER, SPACE, CAPSLOCK = 1, 14, 15, 28, 57, 58
LEFTCTRL, RIGHTCTRL, LEFTSHIFT, RIGHTSHIFT, LEFTALT, RIGHTALT = 29, 97, 42, 54, 56, 100
LEFTMETA, RIGHTMETA, COMPOSE = 125, 126, 127
HOME, UP, PAGEUP, LEFT, RIGHT, END, DOWN, PAGEDOWN, INSERT, DELETE = 102, 103, 104, 105, 106, 107, 108, 109, 110, 111
KPENTER = 96
F_KEYS = {59: "f1", 60: "f2", 61: "f3", 62: "f4", 63: "f5", 64: "f6", 65: "f7", 66: "f8", 67: "f9", 68: "f10",
          87: "f11", 88: "f12"}

CHARS = {}
for code, ch in zip(range(16, 26), "qwertyuiop"):
    CHARS[code] = (ch, ch.upper())
for code, ch in zip(range(30, 39), "asdfghjkl"):
    CHARS[code] = (ch, ch.upper())
for code, ch in zip(range(44, 51), "zxcvbnm"):
    CHARS[code] = (ch, ch.upper())
for code, (a, b) in zip(range(2, 12), zip("1234567890", "!@#$%^&*()")):
    CHARS[code] = (a, b)
CHARS.update({12: ("-", "_"), 13: ("=", "+"), 26: ("[", "{"), 27: ("]", "}"), 39: (";", ":"), 40: ("'", '"'),
              41: ("`", "~"), 43: ("\\", "|"), 51: (",", "<"), 52: (".", ">"), 53: ("/", "?"), SPACE: (" ", " "),
              55: ("*", "*"), 74: ("-", "-"), 78: ("+", "+"), 98: ("/", "/"), 83: (".", "."),
              71: ("7", "7"), 72: ("8", "8"), 73: ("9", "9"), 75: ("4", "4"), 76: ("5", "5"), 77: ("6", "6"),
              79: ("1", "1"), 80: ("2", "2"), 81: ("3", "3"), 82: ("0", "0")})

NAMES = {ESC: "esc", BACKSPACE: "backspace", TAB: "tab", ENTER: "enter", KPENTER: "enter",
         HOME: "home", UP: "up", PAGEUP: "pageup", LEFT: "left", RIGHT: "right", END: "end", DOWN: "down",
         PAGEDOWN: "pagedown", INSERT: "insert", DELETE: "delete", LEFTMETA: "super", RIGHTMETA: "super",
         COMPOSE: "menu", **F_KEYS}

TERM_SEQ = {"enter": "\r", "backspace": "\x7f", "tab": "\t", "esc": "\x1b",
            "up": "\x1b[A", "down": "\x1b[B", "right": "\x1b[C", "left": "\x1b[D",
            "home": "\x1b[H", "end": "\x1b[F", "insert": "\x1b[2~", "delete": "\x1b[3~",
            "pageup": "\x1b[5~", "pagedown": "\x1b[6~",
            "f1": "\x1bOP", "f2": "\x1bOQ", "f3": "\x1bOR", "f4": "\x1bOS", "f5": "\x1b[15~",
            "f6": "\x1b[17~", "f7": "\x1b[18~", "f8": "\x1b[19~", "f9": "\x1b[20~", "f10": "\x1b[21~",
            "f11": "\x1b[23~", "f12": "\x1b[24~"}


@dataclass
class KeyEvent:
    code: int
    name: str          # "a", "enter", "f1", ... (the unshifted key)
    char: str | None   # printable character after shift/caps, else None
    ctrl: bool = False
    alt: bool = False
    shift: bool = False

    def combo(self):
        """'ctrl+alt+r' style string for matching shortcuts."""
        parts = [p for p, on in (("ctrl", self.ctrl), ("alt", self.alt), ("shift", self.shift)) if on]
        return "+".join(parts + [self.name])

    def terminal_bytes(self):
        if self.char is not None and self.name not in TERM_SEQ:
            ch = self.char
            if self.ctrl:
                low = ch.lower()
                if "a" <= low <= "z":
                    ch = chr(ord(low) - 96)
                else:
                    ch = {" ": "\x00", "[": "\x1b", "\\": "\x1c", "]": "\x1d", "/": "\x1f", "-": "\x1f"}.get(ch, ch)
            return (("\x1b" if self.alt else "") + ch).encode()
        seq = TERM_SEQ.get(self.name)
        if seq is None:
            return b""
        if self.alt and len(seq) == 1:
            seq = "\x1b" + seq
        return seq.encode()


class Keyboard:
    """Turns raw key codes into KeyEvents. Feed it from evdev (start()) or
    by hand (press()) in tests."""

    def __init__(self):
        self.events = queue.Queue()
        self.held = set()
        self.caps = False
        self.devices = {}
        self.stop = threading.Event()

    # -- decoding -------------------------------------------------------
    def raw(self, code, value):
        """value: 1 press, 2 auto-repeat, 0 release."""
        if value == 0:
            self.held.discard(code)
            return
        self.held.add(code)
        if code == CAPSLOCK and value == 1:
            self.caps = not self.caps
            return
        if code in (LEFTCTRL, RIGHTCTRL, LEFTSHIFT, RIGHTSHIFT, LEFTALT, RIGHTALT):
            return
        shift = bool(self.held & {LEFTSHIFT, RIGHTSHIFT})
        ctrl = bool(self.held & {LEFTCTRL, RIGHTCTRL})
        alt = bool(self.held & {LEFTALT, RIGHTALT})
        char, name = None, NAMES.get(code)
        if code in CHARS:
            lo, hi = CHARS[code]
            name = name or lo
            upper = shift ^ (self.caps and lo.isalpha())
            char = hi if upper else lo
            if code == SPACE:
                name = "space"
        if name is None:
            return
        self.events.put(KeyEvent(code, name, char, ctrl, alt, shift))

    def press(self, code, mods=()):
        """Test helper: tap a key with modifier codes held."""
        for m in mods:
            self.raw(m, 1)
        self.raw(code, 1)
        self.raw(code, 0)
        for m in mods:
            self.raw(m, 0)

    def type(self, text):
        rev = {}
        for code, (lo, hi) in CHARS.items():
            rev.setdefault(lo, (code, False))
            rev.setdefault(hi, (code, True))
        for ch in text:
            if ch == "\n":
                self.press(ENTER)
                continue
            code, shifted = rev[ch]
            self.press(code, (LEFTSHIFT,) if shifted and lo_differs(code) else ())

    # -- real keyboards ---------------------------------------------------
    def start(self):
        threading.Thread(target=self._run, name="keys", daemon=True).start()

    def _scan(self, evdev, ecodes):
        for path in evdev.list_devices():
            if path in self.devices:
                continue
            try:
                dev = evdev.InputDevice(path)
                keys = dev.capabilities().get(ecodes.EV_KEY, [])
                if ecodes.KEY_A not in keys or ecodes.KEY_Z not in keys:
                    dev.close()
                    continue
                try:
                    dev.grab()
                except OSError:
                    log.warning("could not grab %s; keys will also reach the console", dev.name)
                self.devices[path] = dev
                log.info("keyboard connected: %s", dev.name)
            except OSError:
                continue

    def _run(self):
        try:
            import evdev
            from evdev import ecodes
        except ImportError:
            log.error("python3-evdev is missing: no keyboard input")
            return
        last_scan = 0
        while not self.stop.is_set():
            if time.monotonic() - last_scan > 2:
                self._scan(evdev, ecodes)
                last_scan = time.monotonic()
            if not self.devices:
                self.stop.wait(1)
                continue
            fds = {dev.fd: path for path, dev in self.devices.items()}
            ready, _, _ = select.select(list(fds), [], [], 1.0)
            for fd in ready:
                path = fds[fd]
                dev = self.devices.get(path)
                try:
                    for ev in dev.read():
                        if ev.type == ecodes.EV_KEY:
                            self.raw(ev.code, ev.value)
                except OSError:
                    log.info("keyboard disconnected: %s", dev.name)
                    self.devices.pop(path, None)
                    self.held.clear()


def lo_differs(code):
    lo, hi = CHARS[code]
    return lo != hi
