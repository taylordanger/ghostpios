"""Keyboards, mice and game controllers, read straight from Linux (no X, no Wayland).

Every one the Pi sees, USB or Bluetooth, hot-plugged too, is grabbed so the
text console underneath doesn't also get them. Presses turn into KeyEvents with
the modifiers applied (US layout for now); the mouse turns into MouseEvents.
Both arrive in order on one queue.

A controller's stick and pad are the arrow keys, its bottom button is Enter and
its right one is Esc, so it'll drive anything here. A game that's watching the
keys go down and up (`Keyboard.watch`) gets the buttons by their own numbers.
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

# A controller's buttons, by where they are: Linux's numbers again
SOUTH, EAST, NORTH, WEST, SHOULDER_L, SHOULDER_R, SELECT, START, GUIDE = 304, 305, 307, 308, 310, 311, 314, 315, 316
PAD_NAMES = {SOUTH: "enter", EAST: "esc", START: "enter", GUIDE: "esc", SHOULDER_L: "pageup", SHOULDER_R: "pagedown", SELECT: "tab"}
NAMES.update(PAD_NAMES)
PAD_ARROWS = {544: UP, 545: DOWN, 546: LEFT, 547: RIGHT}
# The cheap ones only number theirs. This is how the usual SNES-shaped ones are wired
PLAIN_PAD = {288: NORTH, 289: EAST, 290: SOUTH, 291: WEST, 292: SHOULDER_L, 293: SHOULDER_R, 296: SELECT, 297: START}

TERM_SEQ = {"enter": "\r", "backspace": "\x7f", "tab": "\t", "esc": "\x1b",
            "up": "\x1b[A", "down": "\x1b[B", "right": "\x1b[C", "left": "\x1b[D",
            "home": "\x1b[H", "end": "\x1b[F", "insert": "\x1b[2~", "delete": "\x1b[3~",
            "pageup": "\x1b[5~", "pagedown": "\x1b[6~",
            "f1": "\x1bOP", "f2": "\x1bOQ", "f3": "\x1bOR", "f4": "\x1bOS", "f5": "\x1b[15~",
            "f6": "\x1b[17~", "f7": "\x1b[18~", "f8": "\x1b[19~", "f9": "\x1b[20~", "f10": "\x1b[21~",
            "f11": "\x1b[23~", "f12": "\x1b[24~"}


BTN_LEFT, BTN_RIGHT, BTN_MIDDLE, BTN_TOUCH = 272, 273, 274, 330
BUTTONS = {BTN_LEFT: "left", BTN_RIGHT: "right", BTN_MIDDLE: "middle", BTN_TOUCH: "left"}
REL_X, REL_Y, REL_HWHEEL, REL_WHEEL = 0, 1, 6, 8
ABS_X, ABS_Y, HAT_X, HAT_Y = 0, 1, 16, 17


@dataclass
class MouseEvent:
    kind: str                 # move | down | up | wheel | abs
    dx: float = 0.0           # move: relative counts; abs: 0..1 across the device
    dy: float = 0.0
    button: str = ""          # down/up: left | right | middle
    steps: int = 0            # wheel: +1 up, -1 down


@dataclass
class MotionEvent:
    name: str                 # shake | facedown | lift | flip | tilt-left | tilt-right


@dataclass
class DeviceEvent:
    kind: str                 # added | removed
    what: str                 # keyboard | mouse | touch | controller | keyboard + mouse ...
    name: str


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
        self.watch = None              # called with (code, down) as each key goes down and comes up, as well as all this
        self.caps = False
        self.devices = {}
        self.abs_range = {}
        self.pads = {}                 # path: {axis: (middle, how far either way counts, which arrow's down)}
        self.motion = {}
        self.kinds = {}
        self.stop = threading.Event()

    # -- decoding -------------------------------------------------------
    def raw(self, code, value):
        """value: 1 press, 2 auto-repeat, 0 release."""
        watch = self.watch
        if watch is not None and value != 2:
            watch(code, bool(value))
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

    # -- controllers ----------------------------------------------------------
    def pad(self, path, axes):
        """A controller at `path`, whose `axes` are {axis: (lowest, highest)}."""
        self.pads[path] = {a: [(lo + hi) / 2, max(0.5, (hi - lo) / 4), None] for a, (lo, hi) in axes.items() if a in (ABS_X, ABS_Y, HAT_X, HAT_Y)}

    def _lean(self, path, axis, value):
        """A stick or a pad has moved: that's an arrow going down, or coming up, or nothing."""
        state = self.pads[path].get(axis)
        if state is None:
            return
        middle, far, was = state
        less, more = (LEFT, RIGHT) if axis in (ABS_X, HAT_X) else (UP, DOWN)
        reach = far * (0.7 if was else 1)                       # a stick has to come back a bit further than it went
        now = less if value < middle - reach else more if value > middle + reach else None
        if now != was:
            state[2] = now
            if was:
                self.raw(was, 0)
            if now:
                self.raw(now, 1)

    # -- mouse ----------------------------------------------------------------
    def mouse(self, kind, **kw):
        self.events.put(MouseEvent(kind, **kw))

    def move(self, dx, dy):
        """Test helper: relative motion in device counts."""
        self.mouse("move", dx=dx, dy=dy)

    def click(self, button="left"):
        self.mouse("down", button=button)
        self.mouse("up", button=button)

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
                caps = dev.capabilities()
                keys = caps.get(ecodes.EV_KEY, [])
                rel = caps.get(ecodes.EV_REL, [])
                absaxes = {a[0] if isinstance(a, tuple) else a: a for a in caps.get(ecodes.EV_ABS, [])}
                is_kbd = ecodes.KEY_A in keys and ecodes.KEY_Z in keys
                is_mouse = REL_X in rel and REL_Y in rel and BTN_LEFT in keys
                is_abs = ABS_X in absaxes and ABS_Y in absaxes and (BTN_TOUCH in keys or BTN_LEFT in keys)
                is_pad = not (is_kbd or is_mouse or is_abs) and (SOUTH in keys or (289 in keys and ABS_X in absaxes))
                if not (is_kbd or is_mouse or is_abs or is_pad):
                    dev.close()
                    continue
                if is_pad:
                    self.pad(path, {a: (i.min, i.max) for a in absaxes for i in (dev.absinfo(a),)})
                if is_abs and not is_mouse:
                    ax, ay = dev.absinfo(ABS_X), dev.absinfo(ABS_Y)
                    self.abs_range[path] = ((ax.min, ax.max), (ay.min, ay.max))
                try:
                    dev.grab()
                except OSError:
                    log.warning("could not grab %s; it will also reach the console", dev.name)
                self.devices[path] = dev
                what = " + ".join(w for w, on in (("keyboard", is_kbd), ("mouse", is_mouse),
                                                  ("touch", is_abs and not is_mouse), ("controller", is_pad)) if on)
                self.kinds[path] = (what, dev.name)
                log.info("%s connected: %s", what, dev.name)
                self.events.put(DeviceEvent("added", what, dev.name))
            except OSError:
                continue

    def _feed(self, path, ev, ecodes):
        """One evdev event -> keys, buttons, or motion gathered until SYN_REPORT."""
        if path in self.pads:
            if ev.type == ecodes.EV_KEY:
                self.raw(PAD_ARROWS.get(ev.code) or PLAIN_PAD.get(ev.code, ev.code), ev.value)
            elif ev.type == ecodes.EV_ABS:
                self._lean(path, ev.code, ev.value)
            return
        acc = self.motion.setdefault(path, {"dx": 0, "dy": 0, "ax": None, "ay": None, "wheel": 0})
        if ev.type == ecodes.EV_KEY:
            if ev.code in BUTTONS:
                if ev.value in (0, 1):
                    self._flush(path)
                    self.mouse("down" if ev.value else "up", button=BUTTONS[ev.code])
            else:
                self.raw(ev.code, ev.value)
        elif ev.type == ecodes.EV_REL:
            if ev.code == REL_X:
                acc["dx"] += ev.value
            elif ev.code == REL_Y:
                acc["dy"] += ev.value
            elif ev.code == REL_WHEEL:
                acc["wheel"] += ev.value
        elif ev.type == ecodes.EV_ABS and path in self.abs_range:
            (x0, x1), (y0, y1) = self.abs_range[path]
            if ev.code == ABS_X:
                acc["ax"] = (ev.value - x0) / max(1, x1 - x0)
            elif ev.code == ABS_Y:
                acc["ay"] = (ev.value - y0) / max(1, y1 - y0)
        elif ev.type == ecodes.EV_SYN:
            self._flush(path)

    def _flush(self, path):
        acc = self.motion.get(path)
        if not acc:
            return
        if acc["dx"] or acc["dy"]:
            self.mouse("move", dx=acc["dx"], dy=acc["dy"])
        if acc["ax"] is not None or acc["ay"] is not None:
            self.mouse("abs", dx=acc["ax"] if acc["ax"] is not None else -1,
                       dy=acc["ay"] if acc["ay"] is not None else -1)
        if acc["wheel"]:
            self.mouse("wheel", steps=acc["wheel"])
        acc.update(dx=0, dy=0, ax=None, ay=None, wheel=0)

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
                        self._feed(path, ev, ecodes)
                except OSError:
                    log.info("disconnected: %s", dev.name)
                    self.devices.pop(path, None)
                    what, name = self.kinds.pop(path, ("device", dev.name))
                    self.pads.pop(path, None)
                    for code in list(self.held):               # nobody's going to let go of them now
                        self.raw(code, 0)
                    self.events.put(DeviceEvent("removed", what, name))


def lo_differs(code):
    lo, hi = CHARS[code]
    return lo != hi
