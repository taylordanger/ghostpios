"""Bluetooth, by way of BlueZ, the Bluetooth service Raspberry Pi OS already runs.

BlueZ answers on the system's message bus (D-Bus). What that takes is small and hasn't
changed in years, so it's written out here: nothing to install, and nobody reading what
bluetoothctl prints.

  Bus     one connection to the message bus: calling, being told things, being called back
  Radio   the Pi's Bluetooth: who's about, pairing (and the questions that come with it),
          connecting, letting go, forgetting
  tooth   what the top bar shows, read straight from Linux, so it's cheap to keep asking

Nothing in a Radio waits. Its own thread does the slow things one at a time, `changed` goes
up whenever there's something new to draw, and the screen looks when it's ready to.
"""

import fcntl
import logging
import os
import queue
import re
import shutil
import socket
import struct
import subprocess
import threading
import time
from dataclasses import dataclass, field, replace

log = logging.getLogger("ghostink.bluez")


# ============================================================================================================
# D-Bus, on the wire
CALL, RETURN, ERROR, SIGNAL = 1, 2, 3, 4
PATH, IFACE, MEMBER, ERROR_NAME, REPLY_TO, DEST, SENDER, SIGNATURE = 1, 2, 3, 4, 5, 6, 7, 8
ALIGN = {"y": 1, "b": 4, "n": 2, "q": 2, "i": 4, "u": 4, "x": 8, "t": 8, "d": 8, "h": 4, "s": 4, "o": 4, "g": 1,
         "a": 4, "(": 8, "{": 8, "v": 1}
NUMBERS = {"y": "B", "b": "I", "n": "h", "q": "H", "i": "i", "u": "I", "x": "q", "t": "Q", "d": "d", "h": "I"}


class BusError(Exception):
    """An error reply: `name` is org.bluez.Error.Something, `text` whatever it added."""

    def __init__(self, name, text=""):
        super().__init__(f"{name}: {text}" if text else name)
        self.name, self.text = name, text


def types(sig):
    """The types in a signature, one at a time: 'oa{sv}' is ['o', 'a{sv}']."""
    out, i = [], 0
    while i < len(sig):
        j = i
        while sig[j] == "a":
            j += 1
        depth = 0
        while True:
            depth += (sig[j] in "({") - (sig[j] in ")}")
            j += 1
            if depth <= 0:
                break
        out.append(sig[i:j])
        i = j
    return out


def pack(out, sig, v):
    """Put one value on the end of `out`, a bytearray that began on an 8-byte boundary."""
    c = sig[0]
    out += bytes(-len(out) % ALIGN[c])
    if c in NUMBERS:
        out += struct.pack("<" + NUMBERS[c], v)
    elif c in "so":
        raw = v.encode()
        out += struct.pack("<I", len(raw)) + raw + b"\0"
    elif c == "g":
        raw = v.encode()
        out += bytes([len(raw)]) + raw + b"\0"
    elif c == "v":                                  # (type, value)
        pack(out, "g", v[0])
        pack(out, v[0], v[1])
    elif c == "a":
        at, item = len(out), sig[1:]
        out += bytes(4)
        out += bytes(-len(out) % ALIGN[item[0]])    # not counted in the length, and there even when it's empty
        start = len(out)
        for x in (v.items() if item[0] == "{" else v):
            pack(out, item, x)
        struct.pack_into("<I", out, at, len(out) - start)
    else:
        for s, x in zip(types(sig[1:-1]), v):
            pack(out, s, x)


def unpack(raw, at, sig, order="<"):
    """(value, where the next one starts). Variants come out as just the value."""
    c = sig[0]
    at += -at % ALIGN[c]
    if c in NUMBERS:
        v, = struct.unpack_from(order + NUMBERS[c], raw, at)
        return (bool(v) if c == "b" else v), at + struct.calcsize(NUMBERS[c])
    if c in "so":
        n, = struct.unpack_from(order + "I", raw, at)
        return bytes(raw[at + 4:at + 4 + n]).decode("utf-8", "replace"), at + 5 + n
    if c == "g":
        n = raw[at]
        return bytes(raw[at + 1:at + 1 + n]).decode(), at + 2 + n
    if c == "v":
        inner, at = unpack(raw, at, "g", order)
        return unpack(raw, at, inner, order)
    if c == "a":
        n, = struct.unpack_from(order + "I", raw, at)
        item, at = sig[1:], at + 4
        at += -at % ALIGN[item[0]]
        end = at + n
        if item == "y":
            return bytes(raw[at:end]), end
        got = []
        while at < end:
            x, at = unpack(raw, at, item, order)
            got.append(x)
        return (dict(got) if item[0] == "{" else got), end
    got = []
    for s in types(sig[1:-1]):
        x, at = unpack(raw, at, s, order)
        got.append(x)
    return tuple(got), at


@dataclass
class Message:
    kind: int
    serial: int
    path: str = ""
    iface: str = ""
    member: str = ""
    error: str = ""
    reply_to: int = 0
    dest: str = ""
    sender: str = ""
    body: list = field(default_factory=list)
    quiet: bool = False                         # it doesn't want an answer


def build(kind, serial, sig="", values=(), path="", iface="", member="", error="", reply_to=0, dest=""):
    body = bytearray()
    for s, v in zip(types(sig), values):
        pack(body, s, v)
    fields = [(PATH, ("o", path)), (IFACE, ("s", iface)), (MEMBER, ("s", member)), (ERROR_NAME, ("s", error)),
              (REPLY_TO, ("u", reply_to)), (DEST, ("s", dest)), (SIGNATURE, ("g", sig))]
    head = bytearray(struct.pack("<cBBBII", b"l", kind, 0 if kind == CALL else 1, 1, len(body), serial))
    pack(head, "a(yv)", [f for f in fields if f[1][1]])
    head += bytes(-len(head) % 8)
    return bytes(head + body)


def size_of(start):
    """How long a whole message is, from its first 16 bytes."""
    order = "<" if start[:1] == b"l" else ">"
    body, = struct.unpack_from(order + "I", start, 4)
    fields, = struct.unpack_from(order + "I", start, 12)
    return 16 + fields + (-fields % 8) + body


def parse(raw):
    order = "<" if raw[:1] == b"l" else ">"
    serial, = struct.unpack_from(order + "I", raw, 8)
    fields, at = unpack(raw, 12, "a(yv)", order)
    f, body = dict(fields), []
    at += -at % 8
    for s in types(f.get(SIGNATURE, "")):
        v, at = unpack(raw, at, s, order)
        body.append(v)
    return Message(raw[1], serial, f.get(PATH, ""), f.get(IFACE, ""), f.get(MEMBER, ""), f.get(ERROR_NAME, ""),
                   f.get(REPLY_TO, 0), f.get(DEST, ""), f.get(SENDER, ""), body, bool(raw[2] & 1))


# ============================================================================================================
# The message bus
DBUS = "org.freedesktop.DBus"
SOCKET = "/run/dbus/system_bus_socket"


def bus_address():
    """Where the system's bus is. The environment can say otherwise; anything not a local socket is ignored."""
    for part in os.environ.get("DBUS_SYSTEM_BUS_ADDRESS", "").split(";"):
        m = re.match(r"unix:(?:.*,)?(path|abstract)=([^,]+)", part)
        if m:
            return ("\0" if m.group(1) == "abstract" else "") + m.group(2)
    return SOCKET


class Bus:
    """`on_signal(msg)` and `on_call(msg)` run on the reading thread, so they mustn't wait for anything."""

    def __init__(self, address=None, on_signal=None, on_call=None, on_lost=None):
        self.on_signal, self.on_call, self.on_lost = on_signal, on_call, on_lost
        self.name = ""
        self.closed = False
        self._waiting = {}                      # serial: [event, answer]
        self._serial = 0
        self._lock = threading.Lock()
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            self.sock.settimeout(10)
            self.sock.connect(address or bus_address())
            self.sock.sendall(b"\0AUTH EXTERNAL " + str(os.geteuid()).encode().hex().encode() + b"\r\n")
            line = b""
            while not line.endswith(b"\r\n"):
                got = self.sock.recv(1)
                if not got or len(line) > 500:
                    raise OSError("the message bus hung up")
                line += got
            if not line.startswith(b"OK "):
                raise BusError(DBUS + ".Error.AccessDenied", line.decode("ascii", "replace").strip())
            self.sock.sendall(b"BEGIN\r\n")
            self.sock.settimeout(None)
        except BaseException:
            self.sock.close()
            raise
        threading.Thread(target=self._read, name="bus", daemon=True).start()
        try:
            self.name = self.call(DBUS, "/org/freedesktop/DBus", DBUS, "Hello")[0]
        except BusError:
            self.close()
            raise

    def _send(self, kind, *args, waiter=None, **kw):
        with self._lock:
            if self.closed:
                raise BusError(DBUS + ".Error.Disconnected")
            self._serial += 1
            if waiter is not None:
                self._waiting[self._serial] = waiter
            try:
                self.sock.sendall(build(kind, self._serial, *args, **kw))
            except OSError as exc:
                self._waiting.pop(self._serial, None)
                raise BusError(DBUS + ".Error.Disconnected", str(exc)) from exc
            return self._serial

    def call(self, dest, path, iface, member, sig="", *values, timeout=25, watch=None):
        """Call, wait, and return what came back. Not for on_signal or on_call: they'd be waiting for themselves.
        `watch(seconds so far)` can end the wait early: True for "that's happened, never mind the answer", False
        for "give up", or the BusError it ought to have been."""
        box = [threading.Event(), None]
        began = time.monotonic()
        serial = self._send(CALL, sig, values, path=path, iface=iface, member=member, dest=dest, waiter=box)
        while not box[0].wait(0.5 if watch else timeout):
            spent = time.monotonic() - began
            seen = watch(spent) if watch else None
            if seen or seen is False or spent >= timeout:
                self._waiting.pop(serial, None)
                if isinstance(seen, BusError):
                    raise seen
                if seen:
                    return None
                raise BusError(DBUS + ".Error.NoReply", f"no answer to {member} in {spent:.0f} s")
        if box[1].kind == ERROR:
            raise BusError(box[1].error, str(box[1].body[0]) if box[1].body else "")
        return box[1].body

    def tell(self, dest, path, iface, member, sig="", *values):
        """Call, and never mind the answer."""
        try:
            self._send(CALL, sig, values, path=path, iface=iface, member=member, dest=dest)
        except BusError as exc:
            log.info("%s: %s", member, exc)

    def reply(self, msg, sig="", *values):
        self._answer(RETURN, msg, sig, values)

    def refuse(self, msg, name, text=""):
        self._answer(ERROR, msg, "s", (text,), error=name)

    def _answer(self, kind, msg, sig, values, **kw):
        if msg.quiet:
            return
        try:
            self._send(kind, sig, values, reply_to=msg.serial, dest=msg.sender, **kw)
        except BusError as exc:
            log.info("answering %s: %s", msg.member, exc)

    def _exactly(self, n):
        out = bytearray()
        while len(out) < n:
            got = self.sock.recv(min(65536, n - len(out)))
            if not got:
                raise OSError("the message bus hung up")
            out += got
        return bytes(out)

    def _read(self):
        try:
            while True:
                start = self._exactly(16)
                msg = parse(start + self._exactly(size_of(start) - 16))
                try:
                    self._got(msg)
                except Exception:  # noqa: BLE001  one odd message mustn't end the conversation
                    log.exception("couldn't take in %s", msg.member or msg.error)
        except (OSError, ValueError, struct.error, IndexError, KeyError) as exc:
            if not self.closed:
                log.info("off the message bus: %s", exc)
        lost = not self.closed
        with self._lock:
            self.closed = True
            waiting, self._waiting = self._waiting, {}
        for box in waiting.values():
            box[1] = Message(ERROR, 0, error=DBUS + ".Error.Disconnected")
            box[0].set()
        self.sock.close()
        if lost and self.on_lost:
            self.on_lost()

    def _got(self, msg):
        if msg.kind in (RETURN, ERROR):
            box = self._waiting.pop(msg.reply_to, None)
            if box:
                box[1] = msg
                box[0].set()
        elif msg.kind == SIGNAL:
            if self.on_signal:
                self.on_signal(msg)
        elif msg.kind == CALL:
            if self.on_call:
                self.on_call(msg)
            else:
                self.refuse(msg, DBUS + ".Error.UnknownObject")

    def close(self):
        self.closed = True
        try:
            self.sock.shutdown(socket.SHUT_RDWR)     # and the reader finds out
        except OSError:
            pass


# ============================================================================================================
# What's out there
BLUEZ = "org.bluez"
ADAPTER, DEVICE, BATTERY = BLUEZ + ".Adapter1", BLUEZ + ".Device1", BLUEZ + ".Battery1"
AGENT, AGENTS = BLUEZ + ".Agent1", BLUEZ + ".AgentManager1"
PROPS, OBJECTS = DBUS + ".Properties", DBUS + ".ObjectManager"
HERE = "/ghostpios/agent"

INPUT = ("keyboard", "mouse", "controller", "input")            # what people come here for
WORDS = {"keyboard": "keyboard", "mouse": "mouse", "controller": "controller", "input": "keyboard or mouse",
         "sound": "headphones or speaker", "phone": "phone", "computer": "computer", "other": "something"}
BY_ICON = {"input-keyboard": "keyboard", "input-mouse": "mouse", "input-tablet": "mouse", "input-gaming": "controller",
           "phone": "phone", "computer": "computer", "multimedia-player": "sound"}
BY_NAME = ((r"keyboard|\bkeys\b", "keyboard"), (r"mouse|track(ball|pad)|touchpad", "mouse"),
           (r"controller|gamepad|joy-?con|joystick", "controller"), (r"headphone|headset|earbud|\bbuds\b|speaker|soundbar", "sound"))
HID = ("00001124-0000-1000-8000-00805f9b34fb", "00001812-0000-1000-8000-00805f9b34fb")


def kind_of(props):
    """keyboard, mouse, controller, sound, phone, computer, input (it's for pressing, that's all it'll say) or other."""
    icon = props.get("Icon", "")
    if icon in BY_ICON:
        return BY_ICON[icon]
    if icon.startswith("audio-"):
        return "sound"
    cod = props.get("Class", 0)
    if cod >> 8 & 0x1F == 5 and cod & 0x40:                       # a keyboard with a trackpad: BlueZ has no icon for it
        return "keyboard"
    for pattern, kind in BY_NAME:
        if re.search(pattern, props.get("Name", ""), re.I):
            return kind
    return "input" if any(u.lower() in HID for u in props.get("UUIDs", ())) else "other"


@dataclass
class Device:
    path: str
    order: int = 0                              # when it first turned up
    props: dict = field(default_factory=dict)
    battery: int | None = None

    @property
    def address(self):
        return self.props.get("Address", "")

    @property
    def named(self):
        """Has it said what it's called? BlueZ makes an alias out of the address when it hasn't."""
        alias = self.props.get("Alias", "")
        return bool(self.props.get("Name")) or (bool(alias) and alias.replace("-", ":").upper() != self.address.upper())

    @property
    def name(self):
        return " ".join((self.props.get("Alias") or self.props.get("Name") or self.address or "?").split())

    @property
    def kind(self):
        return kind_of(self.props)

    @property
    def paired(self):
        """Newer BlueZes say Bonded first, and Paired only once they've had a good look at it."""
        return bool(self.props.get("Paired") or self.props.get("Bonded"))

    @property
    def connected(self):
        return bool(self.props.get("Connected"))

    @property
    def mine(self):
        return self.paired or bool(self.props.get("Trusted"))


@dataclass
class Ask:
    """Something the other end wants from you before it'll pair.

    show    type `code` on it (`typed` counts the keys so far, if it says)
    match   does it show the same `code`?
    allow   it wants to connect; may it?
    pin     what's its PIN? Letters are allowed, but nobody uses them
    key     what number is it showing, or has printed on it?
    """
    kind: str
    path: str
    name: str
    code: str = ""
    typed: int = 0
    msg: Message | None = None


@dataclass
class Job:
    """What's being done just now. `step` moves from pairing to connecting."""
    what: str                                   # link | drop | forget | power
    path: str = ""
    name: str = ""
    kind: str = "other"
    step: str = ""
    stopped: bool = False
    met: bool = False                           # it's been on the line at some point
    asked: bool = False                         # and wanted something typed or checked


@dataclass
class Outcome:
    ok: bool
    title: str
    text: str
    path: str = ""
    name: str = ""
    kind: str = "other"
    again: bool = False                         # worth another go
    forget: bool = False                        # worth forgetting and starting over


def explain(exc, dev, was_mine):
    """(title, what to do about it, whether forgetting it would help) for a link that didn't take."""
    err = exc.name.rsplit(".", 1)[-1]
    say = f"{err} {exc.text}".lower()
    if "key-missing" in say:
        return "IT'S FORGOTTEN YOU", "It doesn't know this Pi any more. Forget it here too, then pair it again.", True
    if was_mine:
        if err in ("NotReady",) or "not-powered" in say:
            return "BLUETOOTH IS OFF", "Turn it on and try again.", False
        return "NO ANSWER", ("Switch it on, or press a key to wake it. If it's been paired with something else since, "
                             "forget it here and pair it again."), True
    if err == "AuthenticationFailed":
        return "IT SAID NO", "Wrong code, or it's still promised to another computer. Put it back in pairing mode and try again.", False
    if err == "AuthenticationTimeout":
        return "OUT OF TIME", "Nobody finished the code. Try again, and type it on the device itself.", False
    if err in ("AuthenticationCanceled", "AuthenticationRejected"):
        return "IT HUNG UP", "It stopped halfway. Put it back in pairing mode and try again.", False
    if err in ("ConnectionAttemptFailed", "NoReply", "DoesNotExist", "UnknownObject", "UnknownMethod") \
            or "timeout" in say or "abort" in say or "refused" in say:
        return "NO ANSWER", "Is it on, close by, and in pairing mode? The light should be blinking.", False
    if err == "NotReady" or "not-powered" in say:
        return "BLUETOOTH IS OFF", "Turn it on and try again.", False
    return "THAT DIDN'T TAKE", f"BlueZ says: {exc.text or err}. Switch the device off and on, and try again.", False


def no_use(exc):
    """Did it pair, only for there to be nothing here that knows what to do with it?"""
    say = f"{exc.name} {exc.text}".lower()
    return "profileunavailable" in say or "profile-unavailable" in say or "notavailable" in say or "not-supported" in say


def _root(*argv, timeout=20):
    """Run something as root, without asking. True if it worked."""
    try:
        r = subprocess.run((["sudo", "-n"] if os.geteuid() else []) + list(argv), capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        log.info("%s: %s", argv[0], exc)
        return False
    if r.returncode:
        log.info("%s: %s", " ".join(argv), r.stderr.strip()[:200])
    return r.returncode == 0


UNBLOCK = 'for f in /sys/class/rfkill/*; do [ "$(cat $f/type)" = bluetooth ] && echo 0 > $f/soft; done; true'


def at_hand(address, path="/proc/bus/input/devices"):
    """Has Linux made a keyboard, a mouse or a controller out of what's at this address?"""
    try:
        with open(path) as fh:
            return bool(address) and f"uniq={address.lower()}\n" in fh.read().lower()
    except OSError:
        return False


def installed():
    return bool(shutil.which("bluetoothctl") or any(os.path.exists(p + "/bluetoothd") for p in (
        "/usr/libexec/bluetooth", "/usr/lib/bluetooth", "/usr/sbin")))


# ============================================================================================================
class Radio:
    """`state` is waking, ready, off, none (no Bluetooth in this Pi), asleep (BlueZ isn't running) or
    barred (we aren't allowed to talk to it)."""

    LOOK_S = 120                                # a look round doesn't go on for ever: the Wi-Fi shares the aerial
    PAIR_S, CONNECT_S = 100, 45
    HELLO_S = 30                                # but if there's not so much as a hello by now, it isn't there
    SETTLE_S = 20                               # how long a new device gets to finish introducing itself
    KEYS_S = 6                                  # and then to turn into something with keys

    def __init__(self, address=None):
        self.address = address
        self.lock = threading.RLock()
        self.changed = 0
        self.state, self.looking = "waking", False
        self.ask = self.job = self.outcome = None
        self.adapter = ""
        self.bus = None
        self._devices = {}
        self._count = 0
        self._let_in = set()                    # said yes to when they called us
        self._look_until = 0.0
        self._todo = queue.Queue()
        self._closing = False
        self.thread = threading.Thread(target=self._work, name="bluetooth", daemon=True)

    # -- for the screen ------------------------------------------------------------------------------------
    def start(self):
        self._todo.put((self._setup,))
        self.thread.start()
        return self

    def devices(self):
        """(yours, found): copies, in an order that doesn't shuffle under the pointer."""
        with self.lock:
            every = [replace(d, props=dict(d.props)) for d in self._devices.values()]
        def rank(d):
            return d.kind not in INPUT, d.order
        return (sorted((d for d in every if d.mine), key=lambda d: (not d.connected, *rank(d))),
                sorted((d for d in every if not d.mine), key=lambda d: (not d.named, *rank(d))))

    def look(self):
        self._todo.put((self._look,))

    def link(self, path):
        """Pair with it if that's not been done, and connect."""
        self._take_on("link", path, self._link)

    def drop(self, path):
        self._take_on("drop", path, self._drop)

    def forget(self, path):
        self._take_on("forget", path, self._forget)

    def power(self, on):
        self._take_on("power", "", lambda job: self._power(on))

    def _take_on(self, what, path, how):
        """One thing at a time, and it shows from the moment you ask: a double click is only one click."""
        with self.lock:
            if self.job is not None:
                return
            dev = self._devices.get(path)
            self.changed += 1
            if path and dev is None:
                self.outcome = Outcome(False, "IT'S GONE", "It went quiet before you clicked. Put it back in pairing mode, and look again.")
                return
            self.job = Job(what, path, dev.name if dev else "", dev.kind if dev else "other")
        self._todo.put((self._run, self.job, how))

    def wake(self):
        """Start again from the top, seeing to what was wrong if that's something we can see to."""
        self._todo.put((self._mend,))
        self._todo.put((self._setup,))

    def stop_job(self):
        """Call off whatever's being paired or connected."""
        with self.lock:
            job, ask = self.job, self.ask
            if job is None:
                return
            job.stopped = True
            self.ask = None
            self.changed += 1
        if self.bus is None:
            return
        if ask is not None and ask.msg is not None:
            self.bus.refuse(ask.msg, BLUEZ + ".Error.Canceled")
        if job.path and job.step:
            if job.step == "pairing":
                self.bus.tell(BLUEZ, job.path, DEVICE, "CancelPairing")
            self.bus.tell(BLUEZ, job.path, DEVICE, "Disconnect")    # or it thinks it's still being talked to, and hides

    def answer(self, value):
        """What you said to `ask`: True or False, or the digits."""
        with self.lock:
            ask, self.ask = self.ask, None
            self.changed += 1
            if ask is None or ask.msg is None:
                return
            if ask.kind == "allow" and value:                       # and let it back in tomorrow
                dev = self._devices.get(ask.path)
                if dev is not None and dev.paired:
                    self._todo.put((self._set, ask.path, DEVICE, "Trusted", True))
                else:
                    self._let_in.add(ask.path)
            if value is False and self.job is not None and self.job.path == ask.path:
                self.job.stopped = True                             # you know why: there's nothing to explain
        if value is False or value == "":
            self.bus.refuse(ask.msg, BLUEZ + ".Error.Rejected")
        elif ask.kind == "pin":
            self.bus.reply(ask.msg, "s", str(value)[:16])
        elif ask.kind == "key":
            self.bus.reply(ask.msg, "u", int(value) % 1000000)
        else:
            self.bus.reply(ask.msg)

    def close(self):
        """BlueZ stops looking, calls off any pairing and forgets our agent as soon as we're off the bus."""
        self._closing = True
        self._todo.put(None)
        if self.bus is not None:
            self.bus.close()

    # -- the thread that waits for things -----------------------------------------------------------------------
    def _work(self):
        while not self._closing:
            try:
                item = self._todo.get(timeout=1)
            except queue.Empty:
                if self.looking and time.monotonic() > self._look_until:
                    self._hush()
                continue
            if item is None:
                return
            try:
                item[0](*item[1:])
            except BusError as exc:
                log.info("%s: %s", getattr(item[0], "__name__", "bluetooth"), exc)
            except Exception:  # noqa: BLE001
                log.exception("bluetooth")

    def _is(self, state):
        with self.lock:
            if state != self.state:
                self.state = state
                self.changed += 1

    def _setup(self):
        old, self.bus = self.bus, None
        if old is not None:
            old.close()
        with self.lock:
            self._devices, self.adapter, self.ask, self.looking = {}, "", None, False
        self._is("waking")
        try:
            bus = Bus(self.address, on_signal=self._told, on_call=self._asked, on_lost=self._lost)
        except OSError as exc:
            log.info("no message bus: %s", exc)
            return self._is("asleep")
        except BusError as exc:
            log.info("the message bus: %s", exc)
            return self._is("barred")
        self.bus = bus
        if self._closing:
            bus.close()
            return None
        for rule in (f"type='signal',sender='{BLUEZ}',interface='{OBJECTS}'",
                     f"type='signal',sender='{BLUEZ}',interface='{PROPS}'",
                     f"type='signal',sender='{DBUS}',member='NameOwnerChanged',arg0='{BLUEZ}'"):
            bus.call(DBUS, "/org/freedesktop/DBus", DBUS, "AddMatch", "s", rule)
        try:
            objects, = bus.call(BLUEZ, "/", OBJECTS, "GetManagedObjects")      # and this starts BlueZ, if it can be
        except BusError as exc:
            log.info("BlueZ: %s", exc)
            return self._is("barred" if exc.name.endswith(".AccessDenied") else "asleep")
        radios = [p for p, i in objects.items() if ADAPTER in i]
        if not radios:
            return self._is("none")

        def worth(p):                                               # more than one: the one that's on, then the one in use
            known = sum(bool(i.get(DEVICE, {}).get("Paired")) for q, i in objects.items() if q.startswith(p + "/"))
            return not objects[p][ADAPTER].get("Powered"), -known, p
        with self.lock:
            self.adapter = min(radios, key=worth)
            for path in sorted(objects):
                self._met(path, objects[path])
            self.changed += 1
        try:
            bus.call(BLUEZ, "/org/bluez", AGENTS, "RegisterAgent", "os", HERE, "KeyboardDisplay")
            bus.call(BLUEZ, "/org/bluez", AGENTS, "RequestDefaultAgent", "o", HERE)
        except BusError as exc:
            log.warning("pairing may not be able to ask questions: %s", exc)
        if not objects[self.adapter][ADAPTER].get("Powered"):
            return self._is("off")
        self._is("ready")
        return self._look()

    def _mend(self):
        """What a [fix it] button can do without a keyboard."""
        if self.state == "asleep":
            _root("systemctl", "enable", "--now", "bluetooth")

    def _look(self):
        if self.state != "ready":
            return
        try:
            self.bus.call(BLUEZ, self.adapter, ADAPTER, "StartDiscovery")
        except BusError as exc:
            if exc.name.endswith(".NotReady"):
                return self._is("off")
            if not exc.name.endswith(".InProgress"):
                raise
        self._look_until = time.monotonic() + self.LOOK_S
        with self.lock:
            self.looking = True
            self.changed += 1

    def _hush(self):
        """Stop looking. Radios are poor at calling and listening at once, so this comes before any pairing too."""
        if not self.looking:
            return
        with self.lock:
            self.looking = False
            self.changed += 1
        try:
            self.bus.call(BLUEZ, self.adapter, ADAPTER, "StopDiscovery")
        except BusError as exc:
            log.info("stopping the look round: %s", exc)

    def _run(self, job, how):
        outcome = None
        try:
            if not job.stopped:
                outcome = how(job)
        except BusError as exc:
            log.info("%s %s: %s", job.what, job.path, exc)
            if not job.stopped:
                outcome = Outcome(False, "THAT DIDN'T TAKE", f"BlueZ says: {exc.text or exc.name.rsplit('.', 1)[-1]}.")
        finally:
            with self.lock:
                if outcome is not None and not job.stopped:
                    outcome.path, outcome.name, outcome.kind = job.path, job.name, job.kind
                    self.outcome = outcome
                self.job = self.ask = None
                self.changed += 1
        if job.stopped:
            self._look()                                            # you'll be wanting something else, then

    def _step(self, job, step):
        with self.lock:
            job.step = step
            self.changed += 1
        if job.stopped:
            raise BusError(BLUEZ + ".Error.Canceled")

    def _link(self, job):
        with self.lock:
            dev = self._devices.get(job.path)
            if dev is None:
                raise BusError(BLUEZ + ".Error.DoesNotExist", "it's gone")
            dev = replace(dev)
        self._hush()
        was_mine = dev.paired
        try:
            if not was_mine:
                self._step(job, "pairing")
                self._pair(job)
            with self.lock:
                self.ask = None                                     # the number's done with, whatever happens next
            self._set(job.path, DEVICE, "Trusted", True)            # so it can come back by itself tomorrow
            self._step(job, "connecting")
            try:
                self._connect(job)
            except BusError as exc:
                if dev.kind in INPUT:
                    if job.stopped or not self._arrived(dev):       # some call us back while we're calling them
                        raise
                elif no_use(exc) or (not was_mine and dev.kind != "sound" and not job.stopped):
                    return self._paired_only(dev)
                else:
                    raise
        except BusError as exc:
            if job.stopped:
                if not was_mine and exc.name.endswith(".NoReply"):
                    self.bus.tell(BLUEZ, job.path, DEVICE, "CancelPairing")
                    self.bus.tell(BLUEZ, job.path, DEVICE, "Disconnect")
                raise
            title, text, forget = explain(exc, dev, was_mine)
            if not was_mine:
                if self._now(job.path, "Paired"):                   # it did pair, and then wouldn't connect
                    title, text, forget = "NEARLY", "It's paired but not connected. Press a key on it, or try again.", True
                else:
                    if exc.name.endswith(".NoReply"):               # it was us that gave up. Tell BlueZ
                        self.bus.tell(BLUEZ, job.path, DEVICE, "CancelPairing")
                    self.bus.tell(BLUEZ, job.path, DEVICE, "Disconnect")
            if exc.name.endswith((".UnknownObject", ".UnknownMethod", ".DoesNotExist")):
                with self.lock:
                    self._devices.pop(job.path, None)               # BlueZ has forgotten it. Trying again starts with a look
            log.info("link %s: %s", job.path, exc)
            return Outcome(False, title, text, again=True, forget=forget)
        if dev.kind in INPUT and not self._arrived(dev) and not self._call_back(job, dev):
            return Outcome(True, "LINKED", "Press something on it. If nothing happens, switch it off and on again.")
        return Outcome(True, "LINKED", {
            "keyboard": "Try a key. It'll find its own way back from now on.",
            "input": "Try it. It'll find its own way back from now on.",
            "mouse": "Give it a wiggle. It'll find its own way back from now on.",
            "controller": "Every screen takes it, and so does Game Boo."}.get(dev.kind, "It'll find its own way back from now on."))

    def _pair(self, job, tries=2):
        try:
            self.bus.call(BLUEZ, job.path, DEVICE, "Pair", timeout=self.PAIR_S, watch=self._watch(job, lambda d: d.paired, True))
        except BusError as exc:
            if exc.name.endswith(".Failed") and "not paired" in exc.text.lower():         # BlueZ for "it hung up halfway"
                exc = BusError(BLUEZ + ".Error.Authentication" + ("Failed" if job.asked else "Canceled"), exc.text)
            if exc.name.endswith((".InProgress", ".AuthenticationCanceled")) and tries > 1 and not job.stopped and not job.asked:
                # An old one that never got finished, or one that jumped before it had been asked anything: once more
                log.info("pairing %s: %s. Trying again", job.path, exc)
                self.bus.tell(BLUEZ, job.path, DEVICE, "CancelPairing")
                self.bus.tell(BLUEZ, job.path, DEVICE, "Disconnect")
                time.sleep(1)
                job.met = False
                self._pair(job, tries - 1)
            elif not exc.name.endswith(".AlreadyExists"):
                raise exc
        else:
            until = time.monotonic() + 1                            # it'll say "done" about one that said no, too
            while self._now(job.path, "Paired") is False:
                if time.monotonic() > until:
                    raise BusError(BLUEZ + ".Error.AuthenticationFailed", "it didn't take")
                time.sleep(0.1)

    def _watch(self, job, done, pairing=False):
        """BlueZ can finish the job and forget to say so, not mention that it was hung up on, or wait far too long
        for something that isn't there."""
        since, down = [], []

        def watch(spent):
            with self.lock:
                dev = self._devices.get(job.path)
                if dev is not None and done(dev):
                    since.append(spent)
                    return spent - since[0] >= 2 or None
                if job.stopped and spent > 1.5:                       # stopped before BlueZ had even started
                    return False
                if dev is not None and dev.connected:
                    down.clear()
                    return None
                if pairing and job.met:
                    down.append(spent)
                    if spent - down[0] >= 3:
                        return BusError(BLUEZ + ".Error.Authentication" + ("Failed" if job.asked else "Canceled"), "it hung up")
                elif spent > self.HELLO_S and self.ask is None:
                    return False
            return None
        return watch

    def _connect(self, job):
        until = time.monotonic() + self.SETTLE_S
        while True:
            try:
                self.bus.call(BLUEZ, job.path, DEVICE, "Connect", timeout=self.CONNECT_S,
                              watch=self._watch(job, lambda d: d.connected and at_hand(d.address)))
                return
            except BusError as exc:
                if exc.name.endswith(".AlreadyConnected"):
                    return
                if not exc.name.endswith(".InProgress") or time.monotonic() > until or job.stopped:
                    raise
                time.sleep(0.7)                                     # still introducing itself

    def _arrived(self, dev):
        """Wait a moment for a keyboard to become one."""
        until = time.monotonic() + self.KEYS_S
        while not at_hand(dev.address):
            if time.monotonic() > until:
                return False
            time.sleep(0.2)
        return True

    def _call_back(self, job, dev):
        """On the line, but it never turned into a keyboard. Hanging up and trying again is what you'd do, and it works."""
        if job.stopped:
            return False
        log.info("%s is connected but has no keys: calling it back", job.path)
        try:
            self.bus.call(BLUEZ, job.path, DEVICE, "Disconnect")
            time.sleep(1)
            self._connect(job)
        except BusError as exc:
            log.info("calling it back: %s", exc)
        return self._arrived(dev)

    @staticmethod
    def _paired_only(dev):
        if dev.kind == "sound":
            return Outcome(True, "PAIRED, BUT MUTE", "It's paired. This Pi just has nothing that plays sound over Bluetooth yet.")
        return Outcome(True, "PAIRED", "They know each other now. There's nothing else here for it to do yet.")

    def _drop(self, job):
        """Let go, and mean it: a trusted keyboard that's still awake calls straight back."""
        self._set(job.path, DEVICE, "Trusted", False)
        try:
            self.bus.call(BLUEZ, job.path, DEVICE, "Disconnect")
        except BusError as exc:
            if not exc.name.endswith(".NotConnected"):              # it had gone already
                raise

    def _forget(self, job):
        self._hush()                                                # a radio only mentions each thing once a look round
        self.bus.call(BLUEZ, self.adapter, ADAPTER, "RemoveDevice", "o", job.path)
        self._look()                                                # and you'll most likely want to pair it again

    def _power(self, on):
        if on and not self.adapter:
            return self._setup()
        if not on:
            self._hush()
        try:
            self._set(self.adapter, ADAPTER, "Powered", on)
        except BusError:
            if not on or not _root("sh", "-c", UNBLOCK):            # Linux itself is holding it off
                raise
            time.sleep(0.5)
            self._set(self.adapter, ADAPTER, "Powered", on)
        until = time.monotonic() + 2                                # it says when it's done it, and that's what counts
        while self.state != ("ready" if on else "off") and time.monotonic() < until:
            time.sleep(0.05)
        if self.state == "ready":
            self._look()
        return None

    def _set(self, path, iface, name, on):
        self.bus.call(BLUEZ, path, PROPS, "Set", "ssv", iface, name, ("b", on))

    def _now(self, path, name):
        try:
            return self.bus.call(BLUEZ, path, PROPS, "Get", "ss", DEVICE, name)[0]
        except BusError:
            return None

    # -- what BlueZ tells us (on the bus's own thread) ------------------------------------------------------------
    def _met(self, path, ifaces):
        """A device, or some more of one. With the lock held."""
        if not path.startswith(self.adapter + "/") or not (DEVICE in ifaces or BATTERY in ifaces):
            return False
        dev = self._devices.get(path)
        if dev is None:
            if DEVICE not in ifaces:
                return False
            self._count += 1
            dev = self._devices[path] = Device(path, self._count)
        dev.props.update(ifaces.get(DEVICE, {}))
        dev.battery = ifaces.get(BATTERY, {}).get("Percentage", dev.battery)
        return True

    # What's worth drawing again for. Signal strength isn't in it: that never stops changing.
    SHOWS = {"Alias", "Name", "Icon", "Class", "Paired", "Bonded", "Trusted", "Connected", "UUIDs"}

    def _told(self, msg):
        if msg.member == "NameOwnerChanged":
            if msg.body[0] == BLUEZ:
                log.info("BlueZ has %s", "come back" if msg.body[2] else "gone")
                if msg.body[2]:
                    self._todo.put((self._setup,))
                else:
                    self._is("asleep")
            return
        trust = None
        with self.lock:
            if not self.adapter:
                if msg.member == "InterfacesAdded" and ADAPTER in msg.body[1]:       # a radio, at last
                    self._todo.put((self._setup,))
                return
            if msg.member == "InterfacesAdded":
                if self._met(*msg.body[:2]):
                    self.changed += 1
            elif msg.member == "InterfacesRemoved":
                path, gone = msg.body[:2]
                if path == self.adapter and ADAPTER in gone:
                    self._todo.put((self._setup,))
                elif DEVICE in gone and self._devices.pop(path, None):
                    self.changed += 1
            elif msg.member == "PropertiesChanged":
                iface, news, gone = msg.body[:3]
                if msg.path == self.adapter and iface == ADAPTER:
                    self._adapter_news(news)
                    return
                dev = self._devices.get(msg.path)
                if dev is None:
                    return
                before = (dev.battery, {k: dev.props.get(k) for k in self.SHOWS})
                if iface == BATTERY:
                    dev.battery = news.get("Percentage", dev.battery)
                elif iface == DEVICE:
                    dev.props.update(news)
                    for k in gone:
                        dev.props.pop(k, None)
                if before != (dev.battery, {k: dev.props.get(k) for k in self.SHOWS}):
                    self.changed += 1
                if news.get("Connected") and self.job is not None and self.job.path == msg.path:
                    self.job.met = True
                if (news.get("Paired") or news.get("Bonded")) and msg.path in self._let_in:      # it called, you said yes: let it back in tomorrow
                    self._let_in.discard(msg.path)
                    trust = msg.path
        if trust:
            self._todo.put((self._set, trust, DEVICE, "Trusted", True))

    def _adapter_news(self, news):
        if "Powered" in news:
            was, self.state = self.state, "ready" if news["Powered"] else "off"
            if was != self.state:
                self.looking = self.looking and news["Powered"]
                self.changed += 1
                if news["Powered"] and self.job is None:
                    self._todo.put((self._look,))

    def _lost(self):
        self._is("asleep")

    # -- what BlueZ asks us ------------------------------------------------------------------------------------
    def _asked(self, msg):
        if msg.path != HERE or msg.iface not in (AGENT, ""):
            self.bus.refuse(msg, DBUS + ".Error.UnknownMethod")
            return
        what, args = msg.member, msg.body
        if what in ("Release", "Cancel"):
            with self.lock:
                self.ask = None
                self.changed += 1
            self.bus.reply(msg)
            return
        path = args[0] if args else ""
        with self.lock:
            dev, job = self._devices.get(path), self.job
            name = dev.name if dev else path.rsplit("dev_", 1)[-1].replace("_", ":")
            known = bool(dev and dev.props.get("Trusted")) or bool(job and job.path == path and not job.stopped)
        ask = None
        if what == "DisplayPasskey":
            ask = Ask("show", path, name, f"{args[1]:06d}", args[2])
        elif what == "DisplayPinCode":
            ask = Ask("show", path, name, args[1])
        elif what == "RequestConfirmation":
            ask = Ask("match", path, name, f"{args[1]:06d}", msg=msg)
        elif what in ("RequestAuthorization", "AuthorizeService"):
            if known:                                               # you've already said yes to this one
                self.bus.reply(msg)
                return
            ask = Ask("allow", path, name, msg=msg)
        elif what in ("RequestPinCode", "RequestPasskey"):
            ask = Ask("pin" if what == "RequestPinCode" else "key", path, name, msg=msg)
        else:
            self.bus.refuse(msg, DBUS + ".Error.UnknownMethod")
            return
        with self.lock:
            old, self.ask = self.ask, ask
            if job is not None and job.path == path:
                job.asked = True
            self.changed += 1
        if old is not None and old.msg is not None:
            self.bus.refuse(old.msg, BLUEZ + ".Error.Canceled")
        if ask.msg is None:                                         # only to be shown: BlueZ is waiting to hear it's up
            self.bus.reply(msg)


# ============================================================================================================
# For the top bar
def _up(name, root):
    """Is this radio switched on? True if Linux won't say."""
    folder = os.path.join(root, name)
    try:
        for f in os.listdir(folder):
            if f.startswith("rfkill"):
                for lock in ("soft", "hard"):
                    with open(os.path.join(folder, f, lock)) as fh:
                        if fh.read().strip() == "1":
                            return False
    except OSError:
        pass
    try:
        with socket.socket(31, socket.SOCK_RAW, 1) as s:            # AF_BLUETOOTH, BTPROTO_HCI
            info = bytearray(256)
            struct.pack_into("H", info, 0, int(name[3:]))
            fcntl.ioctl(s, 0x800448D3, info, True)                  # HCIGETDEVINFO
            return bool(struct.unpack_from("I", info, 16)[0] & 1)   # HCI_UP
    except (OSError, ValueError):
        return True


def tooth(root="/sys/class/bluetooth"):
    """None if this Pi has no Bluetooth, else (is it on, how many things are connected)."""
    try:
        names = os.listdir(root)
    except OSError:
        return None
    radios = [n for n in names if re.fullmatch(r"hci\d+", n)]
    if not radios:
        return None
    return any(_up(n, root) for n in radios), sum(":" in n for n in names)

