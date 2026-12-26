"""A message bus with one thing on it: a pretend BlueZ, and whatever's pretending to be in range.

What it says and when was copied from the real one (5.72, with virtual radios), sulks included:
it can pair something and never answer, call a keyboard busy while it's still introducing
itself, and take for ever over something that's left the room.
"""

import os
import queue
import socket
import struct
import tempfile
import threading
import time

from ghostink import bluez as z

RADIO = "/org/bluez/hci0"
LATER = object()


def typed(v):
    """A value the way it goes in a property: (type, value)."""
    return ("b" if isinstance(v, bool) else "s" if isinstance(v, str) else "u" if isinstance(v, int) else "as", v)


class Thing:
    """Something in range. `ways` is how it likes to be paired:

    easy, code (type this on it), match (same number?), pin, key (it shows us one), refuses, hangs up, silent
    (never answers), sulks (pairs, and never says so), busy (calls us back while we're calling it), mute
    (pairs, and there's nothing here for it to do), dud (the first time it connects, its keys don't work),
    slams (a code, and if it's wrong it hangs up and BlueZ doesn't pass that on), fibs (the same, but BlueZ
    says it went fine), jumpy (hangs up the first time it's spoken to, and BlueZ doesn't pass that on either),
    drops (the same, but BlueZ says "not paired")
    """

    def __init__(self, n, name, icon="", ways="easy", battery=None, **props):
        self.address = f"DC:2C:26:00:00:{n:02X}"
        self.path = f"{RADIO}/dev_{self.address.replace(':', '_')}"
        self.ways, self.battery, self.here = ways, battery, True
        self.code = f"{(n * 77003 + 4096) % 1000000:06d}"
        self.props = {"Address": self.address, "Alias": name or self.address.replace(":", "-"), "Paired": False,
                      "Trusted": False, "Connected": False, **({"Name": name} if name else {}), **({"Icon": icon} if icon else {}), **props}
        self.keys = False                          # it's become an input device
        self.finger = threading.Event()            # somebody typed the code on it
        self.said = None


class Client:
    def __init__(self, sock, name):
        self.sock, self.name, self.serial = sock, name, 0
        self.lock = threading.Lock()
        self.waiting = {}

    def send(self, kind, *a, **k):
        with self.lock:
            self.serial += 1
            raw = bytearray(z.build(kind, self.serial, *a, **k))
            if kind == z.CALL and k.get("member", "").startswith("Display"):
                raw[2] |= 1                            # these don't want an answer, and dbus-daemon minds if they get one
            self.sock.sendall(raw)
            return self.serial


class Bluez:
    def __init__(self, things=(), on=True, radio=True, allowed=True, running=True):
        self.path = os.path.join(tempfile.mkdtemp(prefix="pretend-bus"), "bus")
        self.things = {t.path: t for t in things}
        self.on, self.radio, self.allowed, self.running = on, radio, allowed, running
        self.stuck = False                          # held off by Linux: it won't go on
        self.deaf = False
        self.known, self.agent, self.looking = set(), None, False
        self.clients, self.log, self.wrong = [], [], []
        self.pairing = None
        self.ear = socket.socket(socket.AF_UNIX)
        self.ear.bind(self.path)
        self.ear.listen(5)
        threading.Thread(target=self._listen, daemon=True).start()

    # -- the bus
    def _listen(self):
        n = 0
        while True:
            try:
                s, _ = self.ear.accept()
            except OSError:
                return
            n += 1
            threading.Thread(target=self._serve, args=(Client(s, f":1.{n}"),), daemon=True).start()

    def _serve(self, c):
        f = c.sock.makefile("rb")
        hello = f.readline()
        if not hello.startswith(b"\0AUTH EXTERNAL ") or bytes.fromhex(hello.split()[2].decode()).decode() != str(os.geteuid()):
            c.sock.sendall(b"REJECTED EXTERNAL\r\n")
            return
        c.sock.sendall(b"OK 0123456789abcdef0123456789abcdef\r\n")
        assert f.readline() == b"BEGIN\r\n"
        self.clients.append(c)
        try:
            while True:
                start = f.read(16)
                if len(start) < 16:
                    break
                m = z.parse(start + f.read(z.size_of(start) - 16))
                if m.kind in (z.RETURN, z.ERROR):
                    box = c.waiting.pop(m.reply_to, None)
                    if box is None:
                        self.wrong.append(f"an answer nobody asked for: {m}")
                    else:
                        box.put(m)
                    continue
                threading.Thread(target=self._take, args=(c, m), daemon=True).start()
        except (OSError, ValueError, struct.error):
            pass
        self.clients.remove(c)
        if self.agent is c:
            self.agent, self.looking = None, False

    def _take(self, c, m):
        try:
            out = self._bus(c, m) if m.dest == z.DBUS else self._bluez(c, m)
            sig, values = out if out else ("", ())
            c.send(z.RETURN, sig, values, reply_to=m.serial, dest=c.name)
        except z.BusError as e:
            try:
                c.send(z.ERROR, "s", (e.text,), reply_to=m.serial, dest=c.name, error=e.name)
            except OSError:
                pass
        except OSError:
            pass

    def _bus(self, c, m):
        if m.member == "Hello":
            return "s", (c.name,)
        if m.member == "AddMatch":
            return None
        raise z.BusError(z.DBUS + ".Error.UnknownMethod")

    def tell(self, path, iface, member, sig, *values):
        for c in list(self.clients):
            try:
                c.send(z.SIGNAL, sig, values, path=path, iface=iface, member=member)
            except OSError:
                pass

    # -- BlueZ
    def fail(self, name, text=""):
        raise z.BusError(z.BLUEZ + ".Error." + name, text)

    def set(self, t, **props):
        t.props.update(props)
        if t.path in self.known:
            self.tell(t.path, z.PROPS, "PropertiesChanged", "sa{sv}as", z.DEVICE, {k: typed(v) for k, v in props.items()}, [])

    def shape(self, t):
        out = {z.DEVICE: {k: typed(v) for k, v in t.props.items()}}
        if t.battery is not None and t.props["Connected"]:
            out[z.BATTERY] = {"Percentage": ("y", t.battery)}
        return out

    def turn_up(self, t):
        """It's come into range, or been switched on."""
        self.things[t.path] = t
        t.here = True
        if self.looking and t.path not in self.known:
            self.known.add(t.path)
            self.tell("/", z.OBJECTS, "InterfacesAdded", "oa{sa{sv}}", t.path, self.shape(t))

    def leave(self, t, quietly=False):
        t.here = False
        if not quietly and not t.props["Paired"] and t.path in self.known:
            self.known.discard(t.path)
            self.tell("/", z.OBJECTS, "InterfacesRemoved", "oas", t.path, [z.DEVICE])

    def switch(self, on):
        self.on = on
        if not on:
            self.looking = False
            for t in self.things.values():
                if t.props["Connected"]:
                    t.keys = False
                    self.set(t, Connected=False)
        self.tell(RADIO, z.PROPS, "PropertiesChanged", "sa{sv}as", z.ADAPTER, {"Powered": ("b", on)}, [])

    def restart(self):
        """BlueZ falls over, and gets up again."""
        self.tell("/org/freedesktop/DBus", z.DBUS, "NameOwnerChanged", "sss", z.BLUEZ, ":1.99", "")
        self.known = {p for p in self.known if self.things[p].props["Paired"]}
        self.agent, self.looking = None, False
        time.sleep(0.1)
        self.tell("/org/freedesktop/DBus", z.DBUS, "NameOwnerChanged", "sss", z.BLUEZ, "", ":1.100")

    def ask(self, member, sig, *values):
        """Something for the screen to ask you. The answer, or an error."""
        c, box = self.agent, queue.Queue()
        if c is None:
            self.fail("AuthenticationFailed", "nobody to ask")
        quiet = member.startswith("Display")
        with c.lock:
            serial = c.serial + 1
            if not quiet:
                c.waiting[serial] = box
        c.send(z.CALL, sig, values, path=z.HERE, iface=z.AGENT, member=member, dest=c.name)
        return None if quiet else box.get(timeout=30)

    def _bluez(self, c, m):
        what = m.member
        if what != "Get":
            self.log.append((what, m.path.rsplit("/", 1)[-1], *m.body))
        if not self.allowed:
            raise z.BusError(z.DBUS + ".Error.AccessDenied", "Rejected send message")
        if not self.running:
            raise z.BusError(z.DBUS + ".Error.ServiceUnknown", "The name org.bluez was not provided by any .service files")
        if what == "GetManagedObjects":
            objects = {"/org/bluez": {z.AGENTS: {}}}
            if self.radio:
                objects[RADIO] = {z.ADAPTER: {"Address": ("s", "00:AA:01:00:00:00"), "Powered": ("b", self.on)}}
                objects.update({p: self.shape(self.things[p]) for p in self.known})
            return "a{oa{sa{sv}}}", (objects,)
        if what == "RegisterAgent":
            assert m.body == [z.HERE, "KeyboardDisplay"]
            self.agent = c
            return None
        if what == "RequestDefaultAgent":
            return None
        if m.path == RADIO:
            return self._radio(what, m)
        t = self.things.get(m.path)
        if t is None or m.path not in self.known:
            raise z.BusError(z.DBUS + ".Error.UnknownObject", "it's gone")
        if what == "Set":
            assert m.body[1] == "Trusted"
            self.set(t, Trusted=m.body[2])
            return None
        if what == "Get":
            return "v", (typed(t.props[m.body[1]]),)
        return getattr(self, "_" + what.lower())(t)

    def _radio(self, what, m):
        if what == "Set":
            assert m.body[1] == "Powered"
            if m.body[2] and self.stuck:
                self.fail("Failed")
            self.switch(m.body[2])
        elif what == "StartDiscovery":
            if not self.on:
                self.fail("NotReady", "Resource Not Ready")
            if self.looking:
                self.fail("InProgress", "Operation already in progress")
            self.looking = True
            for t in list(self.things.values()):
                if t.here:
                    self.turn_up(t)
        elif what == "StopDiscovery":
            if not self.looking:
                self.fail("Failed", "No discovery started")
            self.looking = False
        elif what == "RemoveDevice":
            t = self.things[m.body[0]]
            self.known.discard(t.path)
            t.keys = False
            t.props.update(Paired=False, Trusted=False, Connected=False)
            self.tell("/", z.OBJECTS, "InterfacesRemoved", "oas", t.path, [z.DEVICE])
        else:
            raise z.BusError(z.DBUS + ".Error.UnknownMethod", what)

    def _pair(self, t):
        if self.pairing:
            self.fail("InProgress")
        if t.props["Paired"]:
            self.fail("AlreadyExists")
        t.finger.clear()
        self.pairing, t.stop = t, False
        try:
            if t.ways == "silent" or not t.here:
                while not t.stop:
                    time.sleep(0.02)
                self.fail("AuthenticationCanceled")
            self.set(t, Connected=True)
            if t.ways == "refuses":
                self.fail("AuthenticationFailed", "Authentication Failed")
            if t.ways == "jumpy" and not getattr(t, "jumped", False):
                t.jumped, self.pairing = True, None
                self.set(t, Connected=False)
                while t.path in self.known:
                    time.sleep(0.05)
            if t.ways == "drops" and not getattr(t, "jumped", False):
                t.jumped = True
                self.fail("Failed", "Not paired")
            if t.ways == "hangs up":
                self.fail("AuthenticationCanceled", "Authentication Canceled")
            if t.ways in ("code", "slams", "fibs"):
                self.ask("DisplayPasskey", "ouq", t.path, int(t.code), 0)
                while not t.finger.wait(0.02):
                    if t.stop:
                        self.fail("AuthenticationCanceled", "Authentication Canceled")
                if t.said != t.code:
                    if t.ways == "fibs":
                        self.set(t, Connected=False)
                        return
                    if t.ways == "slams":
                        self.pairing = None
                        self.set(t, Connected=False)
                        while t.path in self.known:
                            time.sleep(0.05)
                    self.fail("AuthenticationFailed", "Authentication Failed")
            elif t.ways in ("match", "pin", "key"):
                a = self.ask(*{"match": ("RequestConfirmation", "ou", t.path, int(t.code)), "pin": ("RequestPinCode", "o", t.path),
                               "key": ("RequestPasskey", "o", t.path)}[t.ways])
                t.said = a.body[0] if a.body else None
                if a.kind == z.ERROR or (t.ways == "pin" and t.said != "0000") or (t.ways == "key" and t.said != int(t.code)):
                    self.fail("AuthenticationFailed", "Authentication Failed")
            self.set(t, Paired=True)
            if t.ways == "sulks":
                t.keys, self.pairing = True, None
                while t.path in self.known:               # it's done, and it'll never say so
                    time.sleep(0.05)
        except z.BusError:
            self.set(t, Connected=False)
            raise
        finally:
            if self.pairing is t:
                self.pairing = None

    def _cancelpairing(self, t):
        if self.deaf:                                 # the first one got there before the pairing did
            self.deaf = False
            self.fail("DoesNotExist")
        if self.pairing is not t:
            self.fail("DoesNotExist")
        t.stop = True

    def _connect(self, t):
        if t.ways == "busy" and not t.keys:
            t.tries = getattr(t, "tries", 0) + 1
            if t.tries > 1:
                t.keys = True
                self.set(t, Connected=True)
            self.fail("InProgress", "br-connection-busy")
        if t.ways == "mute":
            self.fail("NotAvailable", "br-connection-profile-unavailable")
        if t.ways == "forgot":
            self.fail("Failed", "br-connection-key-missing")
        if not t.here:
            self.fail("Failed", "br-connection-page-timeout")
        t.calls = getattr(t, "calls", 0) + 1
        t.keys = t.ways != "dud" or t.calls > 1
        self.set(t, Connected=True)
        if t.battery is not None:
            self.tell("/", z.OBJECTS, "InterfacesAdded", "oa{sa{sv}}", t.path, {z.BATTERY: {"Percentage": ("y", t.battery)}})

    def _disconnect(self, t):
        if not t.props["Connected"]:
            self.fail("NotConnected", "Not Connected")
        t.keys = False
        self.set(t, Connected=False)

    def close(self):
        self.ear.close()
        for c in list(self.clients):
            c.sock.close()
