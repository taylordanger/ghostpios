"""Bluetooth with nothing but a mouse: pairing, the questions that come with it, letting
go, forgetting, and what the screen says when there's no Bluetooth to be had.

The clicks land on what's been drawn, as yours would. BlueZ is a pretend one
(tests/pretend_bluez.py) that keeps the real one's manners, on a pretend message bus; the
bytes that go over that are checked against some from GNOME's library.

    python3 tests/test_bluetooth.py
"""

import os
import sys
import tempfile
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
os.environ["HOME"] = tempfile.mkdtemp(prefix="ghostink-bluetooth-home")

from PIL import ImageChops  # noqa: E402

from ghostink import bluez as Z  # noqa: E402
from ghostink import config as configmod  # noqa: E402
from ghostink.shell import bluetooth, ui  # noqa: E402
from ghostink.shell.keys import DeviceEvent, KeyEvent, MouseEvent  # noqa: E402

from pretend_bluez import RADIO, Bluez, Thing  # noqa: E402

KBD, MOUSE, PAD = "input-keyboard", "input-mouse", "input-gaming"
fails = 0


def check(name, ok, extra=""):
    global fails
    fails += not ok
    print("ok  " if ok else "FAIL", name, extra if not ok else "")


# --- the bytes ----------------------------------------------------------------------------------------------------------
# InterfacesAdded, as GDBus writes it: little end first, then big
GNOMES = ["6c010001ad000000090000008000000001016f00010000002f0000000000000002017300220000006f72672e667265656465736b746f702e444275732e4f"
          "626a6563744d616e6167657200000000000006017300090000006f72672e626c75657a00000000000000080167000a6f617b73617b73767d7d0003017300"
          "0f000000496e7465726661636573416464656400160000002f6f72672f626c75657a2f686369302f6465765f444300008d000000110000006f72672e626c"
          "75657a2e446576696365310000006d0000000000000005000000416c696173000173000000000d0000005769746368626f61726420363500000000000000"
          "060000005061697265640001620000000100000000000000040000005253534900016e00c3ff000005000000555549447300026173000000090000000400"
          "00003138313200",
          "42010001000000ad000000090000008001016f00000000012f0000000000000002017300000000226f72672e667265656465736b746f702e444275732e4f"
          "626a6563744d616e6167657200000000000006017300000000096f72672e626c75657a00000000000000080167000a6f617b73617b73767d7d0003017300"
          "0000000f496e7465726661636573416464656400000000162f6f72672f626c75657a2f686369302f6465765f444300000000008d000000116f72672e626c"
          "75657a2e446576696365310000000000006d0000000000000005416c696173000173000000000000000d5769746368626f61726420363500000000000000"
          "000000065061697265640001620000000000000100000000000000045253534900016e00ffc3000000000005555549447300026173000000000000090000"
          "00043138313200"]
for end, raw in zip(("little", "big"), map(bytes.fromhex, GNOMES)):
    m = Z.parse(raw)
    check(f"GNOME's messages read right, {end} end first",
          (m.path, m.iface, m.member, m.serial, m.dest) == ("/", Z.OBJECTS, "InterfacesAdded", 9, "org.bluez") and Z.size_of(raw[:16]) == len(raw)
          and m.body == ["/org/bluez/hci0/dev_DC", {Z.DEVICE: {"Alias": "Witchboard 65", "Paired": True, "RSSI": -61, "UUIDs": ["1812"]}}], m)
mine = Z.build(Z.CALL, 9, "oa{sa{sv}}", ["/org/bluez/hci0/dev_DC", {Z.DEVICE: {"Alias": ("s", "Witchboard 65"), "Paired": ("b", True), "RSSI": ("n", -61),
                                                                               "UUIDs": ("as", ["1812"])}}], path="/", iface=Z.OBJECTS,
               member="InterfacesAdded", dest="org.bluez")
check("and written right: the same but for the order of the headings", len(mine) == len(bytes.fromhex(GNOMES[0])) and mine[-0xad:] == bytes.fromhex(GNOMES[0])[-0xad:]
      and Z.parse(mine) == Z.parse(bytes.fromhex(GNOMES[0])))
check("signatures come apart", Z.types("oa{sa{sv}}(ya{sv})asaay") == ["o", "a{sa{sv}}", "(ya{sv})", "as", "aay"] and Z.types("") == [])
os.environ["DBUS_SYSTEM_BUS_ADDRESS"] = "tcp:host=evil;unix:guid=1,path=/tmp/a bus,x=2"
check("only ever a local socket", Z.bus_address() == "/tmp/a bus", Z.bus_address())
os.environ["DBUS_SYSTEM_BUS_ADDRESS"] = "unix:abstract=/x"
check("or an abstract one", Z.bus_address() == "\0/x")
del os.environ["DBUS_SYSTEM_BUS_ADDRESS"]
check("or where they all are", Z.bus_address() == Z.SOCKET)
check("what's what", [Z.kind_of(p) for p in ({"Icon": KBD}, {"Icon": MOUSE}, {"Icon": PAD}, {"Icon": "audio-headset"}, {"Icon": "phone"}, {"Class": 0x5C0},
                                             {"Name": "Joy-Con (L)"}, {"Name": "Acme Mouse"}, {"UUIDs": [Z.HID[1].upper()]}, {"Name": "Toaster"}, {})]
      == ["keyboard", "mouse", "controller", "sound", "phone", "keyboard", "controller", "mouse", "input", "other", "other"])


# --- a shell, a hand and a mouse ------------------------------------------------------------------------------------------
world = None
Z.at_hand = lambda address, path=None: any(t.keys for t in world.things.values() if t.address == address)
Z.installed = lambda: True
ROOTED, ROOT_OK = [], True
Z._root = lambda *argv, **k: (ROOTED.append(argv), ROOT_OK)[1]
Z.Radio.SETTLE_S, Z.Radio.KEYS_S, Z.Radio.HELLO_S = 3, 0.4, 0.6
CALM = bluetooth.CALM_S


def fresh(things=(), size=(400, 300), calm=0.0, **kw):
    """A new Pi: these things in range, a USB mouse, and Bluetooth open in front of you."""
    global world, sh
    if world is not None:
        sh.stop()
        world.close()
    world = Bluez(things, **kw)
    os.environ["DBUS_SYSTEM_BUS_ADDRESS"] = "unix:path=" + world.path
    bluetooth.CALM_S = calm
    ROOTED.clear()
    sh = ui.Shell(configmod.Config(panel="mock", timezone="off", senses="off", inbox="off"), size)
    sh.pet.lines = lambda: None
    sh.on_device(DeviceEvent("added", "mouse", "Logitech M185"))
    sh.toast = None
    sh.render()
    return sh


def pump():
    sh._tick()
    sh.render()


def until(fn, secs=8):
    t = time.time()
    while time.time() - t < secs:
        pump()
        v = fn()
        if v:
            pump()                                      # so the screen shows it too
            return v
        time.sleep(0.01)
    return None


def click(x, y, button="left"):
    sh.px, sh.py, sh.pointer_on = x, y, True
    sh.handle_mouse(MouseEvent("down", button=button))
    sh.handle_mouse(MouseEvent("up", button=button))
    pump()


def middle(b):
    return (b[0] + b[2]) // 2, (b[1] + b[3]) // 2


def bt():
    return next((a for a in sh.apps if a.kind == "bluetooth"), None)


def where(what):
    """The middle of a button or a device's row, on the screen as it's drawn now."""
    a = bt()
    ox, oy = sh.hits["panes"][0]["content"][:2]
    for b, key, _ in a._things:
        d = a._device(key.removesuffix("/card")) if key.startswith("/") else None
        if key == what or (d and d.name + key[len(d.path):] == what):
            x, y = middle(b)
            return x + ox, y + oy
    return None


def press(what, secs=8):
    spot = until(lambda: where(what), secs)
    if spot is None:
        check(f"there's a [{what}] to click", False, [k for _, k, _ in bt()._things])
        return
    click(*spot)


def openly():
    click(*middle(sh.hits["tooth"]))
    return bt()


def key(name, char=None):
    sh.handle(KeyEvent(0, name, char))
    pump()


def result(secs=12):
    until(lambda: bt().radio.outcome, secs)
    out = bt().radio.outcome
    return (out.ok, out.title) if out else None


def words():
    """The keys of what can be clicked."""
    return [k for _, k, _ in bt()._things]


def lit(what):
    """Does it fill in with the pointer on it?"""
    x, y = where(what)
    sh.px, sh.py, sh.pointer_on = 2, sh.H - 60, True
    sh.render()
    before = sh.img.copy()
    sh.px, sh.py = x + 12, y
    sh.render()
    spot = (x - 20, y - 6, x + 8, y + 6)
    return ImageChops.logical_xor(before.crop(spot), sh.img.crop(spot)).histogram()[255] > 200


# --- from the home screen -------------------------------------------------------------------------------------------------
W65 = Thing(4, "Witchboard 65", KBD, "code", battery=77)
fresh([Thing(1, "Pixel 8", "phone"), Thing(2, ""), Thing(3, "WH-1000XM4", "audio-headset", "mute"), W65, Thing(5, "Vermin 2", MOUSE), Thing(6, "")])
check("a mouse and no keyboard", sh.mouse_only())
click(*middle(sh.hits["open"]))
check("home offers to pair one, and one click takes you there", sh.view == "apps" and bt())
check("it's looking already", until(lambda: bt().radio.looking))
click(*middle(sh.hits["close"]))
check("[x] goes home", sh.view == "home" and not bt())
check("and the radio's let go of", until(lambda: not world.looking and not world.clients))
click(200, 150, "right")
i = next(b for b, i in sh.hits["menu_items"] if ui.MENU[i][2] == "open:bluetooth")
click(*middle(i))
check("it's in the ghost menu", bt())
sh.close_active()
sh.open_app("notes")
sh.render()
click(*middle(sh.hits["tooth"]))
check("and on the top bar whatever you're doing", sh.apps[sh.active].kind == "bluetooth")
sh.go_home()
sh.render()
click(*middle(sh.hits["tooth"]))
check("only one of them", [a.kind for a in sh.apps] == ["notes", "bluetooth"], [a.kind for a in sh.apps])
check("the button reaches the edge of the glass, and it's a fair size", sh.hits["tooth"][1] == 0 and sh.hits["tooth"][2] - sh.hits["tooth"][0] >= 36, sh.hits["tooth"])

# --- a code to type ---------------------------------------------------------------------------------------------------------
until(lambda: where("Witchboard 65"))
_, found = bt().radio.devices()
check("what people come for is first, the shy ones last", [d.name for d in found if d.named] == ["Witchboard 65", "Vermin 2", "Pixel 8", "WH-1000XM4"]
      and not found[-1].named and not found[-2].named, [d.name for d in found])
check("and they're kept out of the way", "shy" in words() and sum(k.startswith("/") for k in words()) == 4, words())
check("a row fills in under the pointer", lit("Witchboard 65"))
check("so does a button", lit("off"))
press("shy")
check("until you ask", sum(k.startswith("/") for k in words()) + ("more" in words()) >= 5, words())
press("Witchboard 65")
check("one click and it's pairing", until(lambda: bt().radio.ask))
check("with the radio not trying to listen at the same time", ("StopDiscovery", "hci0") in world.log and world.log.index(("StopDiscovery", "hci0")) < next(i for i, e in enumerate(world.log) if e[0] == "Pair"))
check("there's the code", bt().radio.ask.kind == "show" and bt().radio.ask.code == W65.code)
check("nothing to click but stop", words() == ["stop"], words())
key("enter")
check("Enter on some other keyboard doesn't stop it", bt().radio.job and bt().radio.ask)
W65.said = W65.code
W65.finger.set()
check("LINKED", result() == (True, "LINKED"), bt().radio.outcome)
check("paired, trusted, connected", W65.props["Paired"] and W65.props["Trusted"] and W65.props["Connected"])
sh.on_device(DeviceEvent("added", "keyboard", "Witchboard 65"))
check("no need to offer now", not sh.mouse_only())
key("h", "h")
check("its first key puts that away", bt().radio.outcome is None and bt().radio.devices()[0][0].name == "Witchboard 65")
check("battery and all", until(lambda: bt().radio.devices()[0][0].battery == 77))
check("nobody answered anything that didn't want answering", not world.wrong, world.wrong)

# --- its card ---------------------------------------------------------------------------------------------------------------
press("Witchboard 65")
check("a connected one opens its card", bt().card == W65.path and words() == ["drop", "forget", "back"], words())
press("back")
check("and back", bt().card is None)
press("Witchboard 65")
press("drop")
check("disconnect", until(lambda: not W65.props["Connected"]))
check("and it won't come straight back", W65.props["Trusted"] is False and W65.props["Paired"])
until(lambda: where("Witchboard 65"))
n = len(world.log)
press("Witchboard 65")
check("one click calls it back, no code", result() == (True, "LINKED") and not any(e[0] == "Pair" for e in world.log[n:]))
check("trusted again", W65.props["Trusted"])
press("done")
press("Witchboard 65")
press("forget")
check("forgotten", until(lambda: not bt().radio.devices()[0]))
check("and it's looking, since you'll want it again", until(lambda: world.looking and where("Witchboard 65")))
press("Witchboard 65")
until(lambda: bt().radio.ask)
W65.said = "000000"
W65.finger.set()
check("the wrong code", result() == (False, "IT SAID NO") and words() == ["again", "back"], (bt().radio.outcome, words()))
press("again")
check("try again tries again", until(lambda: bt().radio.ask))
press("stop")
check("stop stops it, there and then", bt().radio.ask is None)
check("and there's no fuss about it", until(lambda: bt().radio.job is None) and bt().radio.outcome is None and not W65.props["Connected"])
check("back to the list, looking", until(lambda: "off" in words() and world.looking), words())

# --- all the other ways -----------------------------------------------------------------------------------------------------
easy, pad = Thing(1, "Vermin 2", MOUSE), Thing(2, "8BitDo SN30 Pro", PAD, "busy")
twin, old, attic = Thing(3, "Loomis 440", "computer", "match"), Thing(4, "Old Mouse", MOUSE, "pin"), Thing(5, "Printer in the Attic", "", "key")
no, off, sulk = Thing(6, "Snooty", KBD, "refuses"), Thing(7, "Nervous", KBD, "hangs up"), Thing(8, "Sulky", KBD, "sulks")
quiet, mute, amnesiac = Thing(9, "Quiet Type", KBD, "silent"), Thing(10, "WH-1000XM4", "audio-headset", "mute"), Thing(11, "Goldfish", KBD)
dud, slam, fib = Thing(12, "Dead Keys", KBD, "dud"), Thing(13, "Slammer", KBD, "slams"), Thing(14, "Fibber", KBD, "fibs")
jump, drop = Thing(15, "Jumpy", KBD, "jumpy"), Thing(16, "Butterfingers", MOUSE, "drops")
fresh([easy, pad, twin, old, attic, no, off, sulk, quiet, mute, amnesiac, dud, slam, fib, jump, drop])
openly()


def pair(name):
    """Find its row, on whichever page, and click it."""
    until(lambda: "off" in words() and bt().radio.devices()[1])
    for _ in range(6):
        if until(lambda: where(name), 0.3):
            break
        press("more")
    press(name)


pair("Vermin 2")
check("a mouse needs no code", result() == (True, "LINKED") and "wiggle" in bt().radio.outcome.text, bt().radio.outcome)
press("done")
bt().radio.look()
pair("8BitDo SN30 Pro")
check("one that calls us while we're calling it", result() == (True, "LINKED") and pad.tries > 1, (bt().radio.outcome, pad.tries))
press("done")
bt().radio.look()
pair("Loomis 440")
until(lambda: bt().radio.ask)
check("same number? yes or no", bt().radio.ask.kind == "match" and bt().radio.ask.code == twin.code and words() == ["yes", "no"], words())
press("no")
check("no is no, and needs no explaining", until(lambda: bt().radio.job is None) and bt().radio.outcome is None and not twin.props["Paired"])
bt().radio.look()
pair("Loomis 440")
until(lambda: bt().radio.ask)
press("yes")
check("yes pairs it", until(lambda: twin.props["Paired"]) and result()[0])
press("done")
bt().radio.look()
pair("Old Mouse")
until(lambda: bt().radio.ask)
press("0000")
check("0000 is a button", result() == (True, "LINKED") and old.said == "0000")
press("done")
bt().radio.look()
pair("Printer in the Attic")
until(lambda: bt().radio.ask)
check("a number to click in", all(f"n{c}" in words() for c in "0123456789") and "ok" in words(), words())
press("ok")
check("OK with nothing in it isn't an answer", bt().radio.ask and bt().radio.job)
press("n7")
press("n<")
for c in attic.code:
    press("n" + c)
press("ok")
check("clicked in, digit by digit", until(lambda: attic.props["Paired"]) and attic.said == int(attic.code))
press("done")
bt().radio.look()
pair("Snooty")
check("one that says no", result() == (False, "IT SAID NO") and not no.props["Connected"], bt().radio.outcome)
press("back")
check("back looks again", until(lambda: world.looking))
pair("Nervous")
check("one that hangs up", result() == (False, "IT HUNG UP"), bt().radio.outcome)
press("back")
pair("Sulky")
check("one that pairs and never says so", result(6) == (True, "LINKED"), bt().radio.outcome)
press("done")
bt().radio.look()
pair("Dead Keys")
check("one that connects without its keys gets called back", result() == (True, "LINKED") and dud.keys and dud.calls == 2 and "Try a key" in bt().radio.outcome.text,
      (bt().radio.outcome, dud.calls))
press("done")
bt().radio.look()
pair("Jumpy")
check("one that jumps the first time gets a second go", result(10) == (True, "LINKED") and jump.jumped, bt().radio.outcome)
press("done")
bt().radio.look()
pair("Butterfingers")
check("so does one that drops the line", result(10) == (True, "LINKED") and drop.jumped, bt().radio.outcome)
press("done")
bt().radio.look()
for name, it, what in (("Slammer", slam, "slams the door without BlueZ mentioning it"), ("Fibber", fib, "leaves, and BlueZ says that went fine")):
    pair(name)
    until(lambda: bt().radio.ask)
    it.said = "1"
    it.finger.set()
    check("a wrong code, and it " + what, result(8) == (False, "IT SAID NO") and bt().radio.ask is None, bt().radio.outcome)
    press("back")
t = time.time()
pair("Quiet Type")
check("one that never says a word gets given up on", result(8) == (False, "NO ANSWER") and time.time() - t < 6, bt().radio.outcome)
check("and BlueZ gets told", until(lambda: world.pairing is None))
press("back")
pair("WH-1000XM4")
check("headphones pair, but there's nothing here to play", result() == (True, "PAIRED, BUT MUTE"), bt().radio.outcome)
press("done")
bt().radio.look()
pair("Goldfish")
result()
press("done")
amnesiac.ways = "forgot"
world._disconnect(amnesiac)
until(lambda: any(not d.connected and d.name == "Goldfish" for d in bt().radio.devices()[0]))
bt().page = 0
pair("Goldfish")
check("one that's forgotten us", result() == (False, "IT'S FORGOTTEN YOU") and words() == ["again", "forget", "back"], (bt().radio.outcome, words()))
press("forget")
check("can be forgotten back", until(lambda: not amnesiac.props["Paired"]))
gone = Thing(20, "Will-o'-the-wisp", KBD)
until(lambda: bt().radio.looking)
world.turn_up(gone)
until(lambda: any(d.name == gone.props["Name"] for d in bt().radio.devices()[1]))
world.known.discard(gone.path)
bt().radio._devices.pop(gone.path)
bt().radio.link(gone.path)
check("one that's gone by the time you click", result() == (False, "IT'S GONE") and words() == ["back"], (bt().radio.outcome, words()))
press("back")
until(lambda: bt().radio.looking)
world.turn_up(gone)
until(lambda: any(d.name == gone.props["Name"] for d in bt().radio.devices()[1]))
world.known.discard(gone.path)
bt().radio.link(gone.path)
check("or that BlueZ forgets as you do", result() == (False, "NO ANSWER") and words() == ["again", "back"], (bt().radio.outcome, words()))
press("again")
check("trying again looks for it first", until(lambda: bt().radio.outcome is None and bt().radio.looking))
check("nothing left an answer lying about", not world.wrong, world.wrong)

# --- one that calls us ------------------------------------------------------------------------------------------------------
fresh([Thing(1, "Wireless Controller", PAD)])
openly()
until(lambda: bt().radio.looking and where("Wireless Controller"))
caller = next(iter(world.things.values()))
got = []
__import__("threading").Thread(target=lambda: got.append(world.ask("RequestAuthorization", "o", caller.path)), daemon=True).start()
check("may it come in?", until(lambda: bt().radio.ask and bt().radio.ask.kind == "allow") and words() == ["yes", "no"], words())
press("yes")
check("yes lets it in", until(lambda: got) and got[0].kind == Z.RETURN)
world.set(caller, Paired=True)
check("and lets it back in tomorrow", until(lambda: caller.props["Trusted"]))
got.clear()
__import__("threading").Thread(target=lambda: got.append(world.ask("AuthorizeService", "os", caller.path, Z.HID[0])), daemon=True).start()
check("it isn't asked about twice", until(lambda: got) and got[0].kind == Z.RETURN and bt().radio.ask is None)
world.set(caller, Trusted=False)
until(lambda: not bt().radio.devices()[0][0].props["Trusted"])
got.clear()
__import__("threading").Thread(target=lambda: got.append(world.ask("AuthorizeService", "os", caller.path, Z.HID[0])), daemon=True).start()
check("one you've let go of has to ask, though", until(lambda: bt().radio.ask and bt().radio.ask.kind == "allow"))
press("yes")
check("and yes means yes from then on", until(lambda: got) and got[0].kind == Z.RETURN and until(lambda: caller.props["Trusted"]))
got.clear()
stranger = f"{RADIO}/dev_66_66_66_00_00_01"
__import__("threading").Thread(target=lambda: got.append(world.ask("RequestAuthorization", "o", stranger)), daemon=True).start()
until(lambda: bt().radio.ask)
check("a stranger's address will do for a name", bt().radio.ask.name == "66:66:66:00:00:01")
key("esc")
check("esc keeps it out", until(lambda: got) and got[0].kind == Z.ERROR and got[0].error.endswith("Rejected"))

# --- not sawing off the branch ------------------------------------------------------------------------------------------------
only = Thing(1, "Vermin 2", MOUSE, Paired=True, Trusted=True, Connected=True)
fresh([only])
world.known.add(only.path)
sh.keyboard.kinds = {"/dev/input/event5": ("mouse", "Vermin 2")}
sh.keyboard.devices = {"/dev/input/event5": types.SimpleNamespace(uniq=only.address.lower())}
openly()
press("Vermin 2")
press("drop")
check("your only mouse: are you sure?", bt().sure and "ONLY MOUSE" in bt().sure[0] and only.props["Connected"], bt().sure)
press("keep")
check("kept", bt().sure is None and only.props["Connected"] and bt().card == only.path)
press("forget")
press("keep")
press("back")
press("off")
check("the same goes for turning it all off", bt().sure and world.on)
press("do")
check("but it's your Pi", until(lambda: not world.on))
world.switch(True)
sh.keyboard.kinds["/dev/input/event2"] = ("mouse", "Logitech M185")
sh.keyboard.devices["/dev/input/event2"] = types.SimpleNamespace(uniq="")
world._connect(only)
until(lambda: any(d.connected for d in bt().radio.devices()[0]))
press("Vermin 2")
press("drop")
check("with another mouse there's no need to ask", bt().sure is None and until(lambda: not only.props["Connected"]))

# --- off, on, and not there at all ----------------------------------------------------------------------------------------------
fresh([Thing(1, "Vermin 2", MOUSE)])
openly()
press("off")
check("off", until(lambda: bt().radio.state == "off" and not world.on) and words() == ["on"], words())
press("on")
check("on, and looking again", until(lambda: bt().radio.state == "ready" and world.on and world.looking))
world.switch(False)
check("somebody else turned it off", until(lambda: bt().radio.state == "off"))
world.stuck = True
Z._root = lambda *argv, **k: (ROOTED.append(argv), setattr(world, "stuck", False), True)[-1]
press("on")
check("held off by Linux: that gets seen to", until(lambda: bt().radio.state == "ready") and ROOTED and "rfkill" in ROOTED[-1][-1], ROOTED)
Z._root = lambda *argv, **k: (ROOTED.append(argv), ROOT_OK)[1]
until(lambda: where("Vermin 2"))
world.restart()
check("BlueZ falls over and gets up", until(lambda: world.agent and bt().radio.state == "ready" and world.looking))
fresh([], on=False)
openly()
check("off to begin with", until(lambda: bt().radio.state == "off") and words() == ["on"])
fresh([], radio=False)
openly()
check("no radio in this Pi", until(lambda: bt().radio.state == "none") and words() == ["look"])
world.radio = True
world.tell("/", Z.OBJECTS, "InterfacesAdded", "oa{sa{sv}}", RADIO, {Z.ADAPTER: {"Powered": ("b", True)}})
check("until you plug one in", until(lambda: bt().radio.state == "ready" and world.looking))
conf = os.path.join(os.environ["HOME"], "config.txt")
for text, said in (("dtoverlay=disable-bt\n", True), ("#dtoverlay=disable-bt\n[all]\n", False), ("", False)):
    with open(conf, "w") as fh:
        fh.write(text)
    check(f"config.txt is asked about it ({'yes' if said else 'no'})", bluetooth.off_in_config((conf + ".none", conf)) is said)
fresh([], running=False)
openly()
check("BlueZ isn't running", until(lambda: bt().radio.state == "asleep") and words() == ["start"])
world.running = True
press("start")
check("one click starts it", until(lambda: bt().radio.state == "ready") and ("bluetooth-on", "systemctl", "enable", "--now", "bluetooth") in ROOTED, ROOTED)
Z.installed = lambda: False
fresh([], running=False)
openly()
until(lambda: bt().radio.state == "asleep")
check("BlueZ isn't installed", words() == ["get"])
ran = []
sh.open_command = lambda label, argv, ident: ran.append(argv)
press("get")
check("one click fetches it", ran and "apt-get install -y bluez" in ran[0][-1], ran)
Z.installed = lambda: True
fresh([], allowed=False)
openly()
check("not allowed", until(lambda: bt().radio.state == "barred") and words() == ["fix"])
flag, ui.RESTART_FLAG = ui.RESTART_FLAG, os.path.join(os.environ["HOME"], "restart")
killed = []
os.kill, kill = lambda *a: killed.append(a), os.kill
press("fix")
check("one click joins the group and starts the shell again", until(lambda: killed) and ROOTED and ROOTED[0][:4] == ("bluetooth-group", "usermod", "-aG", "bluetooth"), (ROOTED, killed))
os.kill, ui.RESTART_FLAG = kill, flag
fresh([])
world.close()
os.unlink(world.path)
openly()
check("no message bus either", until(lambda: bt().radio.state == "asleep"))

# --- clicks meant for the last picture ---------------------------------------------------------------------------------------------
fresh([Thing(1, "Witchboard 65", KBD, "code"), Thing(2, "Pixel 8", "phone")], calm=0.5)
openly()
time.sleep(0.6)
spot = until(lambda: where("Witchboard 65"))
time.sleep(0.6)
n = len(world.log)
click(*spot)
click(*spot)
check("it says so before BlueZ has had time to blink", bt().radio.job and words() == ["stop"], words())
until(lambda: bt().radio.ask)
click(*where("stop"))
check("a click before the new screen's up does nothing", bt().radio.job and not bt().radio.job.stopped)
time.sleep(0.6)
click(*where("stop"))
check("after that it counts", until(lambda: bt().radio.job is None))
time.sleep(0.3)
pump()
check("and a double click only ever pairs once", bt().radio.job is None and sum(e[0] == "Pair" for e in world.log[n:]) == 1)
until(lambda: where("Pixel 8"))
time.sleep(0.6)
pump()
spot = where("Pixel 8")
world.turn_up(Thing(3, "Early Bird", KBD))
until(lambda: any(d.name == "Early Bird" for d in bt().radio.devices()[1]))
check("a keyboard turning up pushes the phones down", where("Pixel 8") != spot, (where("Pixel 8"), spot))
click(*spot)
check("but you get the one you aimed at", until(lambda: bt().radio.job or bt().radio.outcome).name == "Pixel 8", bt().radio.job)
result()

world.deaf = True
time.sleep(0.6)
press("done")
until(lambda: where("Witchboard 65"))
time.sleep(0.6)
click(*where("Witchboard 65"))
until(lambda: world.pairing)
bt().radio.stop_job()
check("stopping it before BlueZ has started still stops it", until(lambda: bt().radio.job is None and world.pairing is None, 5))

# --- quiet when nothing's happening ---------------------------------------------------------------------------------------------------
fresh([Thing(1, "Vermin 2", MOUSE)])
openly()
until(lambda: where("Vermin 2"))
time.sleep(0.1)
pump()
n = bt().radio.changed
mouse = next(iter(world.things.values()))
for i in range(40):
    world.tell(mouse.path, Z.PROPS, "PropertiesChanged", "sa{sv}as", Z.DEVICE, {"RSSI": ("n", -60 - i % 9)}, [])
time.sleep(0.2)
check("a signal that wanders isn't worth a refresh", bt().radio.changed == n and not bt().tick(time.monotonic()))
bt().radio._look_until = 0
check("it doesn't look for ever", until(lambda: not world.looking and "look" in words()))
press("look")
check("but it'll look again", until(lambda: world.looking))
check("no dozing off meanwhile", until(lambda: bt().keeps_awake))

# --- keys, for those who have them -------------------------------------------------------------------------------------------------------
fresh([Thing(1, "Vermin 2", MOUSE), Thing(2, "Printer in the Attic", "", "key")])
openly()
until(lambda: where("Vermin 2") and where("Printer in the Attic"))
key("down")
check("down picks the first", bt().sel == words()[0])
key("down")
key("enter")
until(lambda: bt().radio.ask)
for c in next(t for t in world.things.values() if t.ways == "key").code:
    key(c, c)
key("enter")
check("arrows, Enter, digits", result() is not None and result()[0], bt().radio.outcome)
key("esc")
check("esc puts it away", bt() and bt().radio.outcome is None)
key("esc")
check("and esc again closes it", bt() is None)

# --- every screen, every size ---------------------------------------------------------------------------------------------------------------
wall = [Thing(n, name, icon, battery=50, Paired=n < 3, Trusted=n < 3, Connected=n == 1) for n, (name, icon) in enumerate(
    [("Keychron K2", KBD), ("8BitDo SN30 Pro", PAD), ("Witchboard 65 With A Name That Goes On And On", KBD), ("Vermin 2", MOUSE), ("Pixel 8", "phone"),
     ("WH-1000XM4", "audio-headset"), ("[TV] Samsung", "audio-card"), ("", ""), ("Loomis's MacBook Air", "computer"), ("Thing", "")], 1)]
for size in ((200, 200), (250, 122), (264, 176), (296, 128), (300, 400), (400, 300), (640, 384), (800, 480)):
    fresh(wall, size)
    world.known |= {t.path for t in wall}
    sh.open_app("bluetooth")
    until(lambda: bt().radio.looking)
    r, w3 = bt().radio, wall[2]
    J = Z.Job("link", w3.path, w3.props["Name"], "keyboard", "pairing")
    say = "Is it on, close by, and in pairing mode? The light should be blinking."
    screens = {"list": {}, "found nothing": {"_devices": {}}, "one of yours": {"card": wall[0].path}, "pairing": {"job": J}}
    screens.update({k: {"job": J, "ask": Z.Ask(k, w3.path, w3.props["Name"], "708219", 2)} for k in ("show", "match", "allow", "pin", "key")})
    screens["bad news"] = {"outcome": Z.Outcome(False, "NO ANSWER", say, w3.path, w3.props["Name"], "keyboard", True, True)}
    screens["sure"] = {"sure": ("THAT'S YOUR ONLY KEYBOARD", "Do this and you'll have no keyboard until you plug another one in.", None)}
    screens.update({k: {"state": k} for k in ("off", "none", "asleep", "barred", "waking")})
    trouble = []
    kept = dict(r._devices)
    for name, how in screens.items():
        r.job = r.ask = r.outcome = bt().card = bt().sure = None
        r.state, r._devices, bt().page = "ready", dict(kept), 0
        for k, v in how.items():
            setattr(bt() if k in ("card", "sure") else r, k, v)
        pages = 0
        while True:
            sh.render()
            box = sh.hits["panes"][0]["content"]
            boxes = [b for b, _, _ in bt()._things]
            if any(b[0] < -2 or b[1] < -2 or b[2] > box[2] - box[0] + 2 or b[3] > box[3] - box[1] + 2 or b[2] - b[0] < 14 or b[3] - b[1] < 13 for b in boxes):
                trouble.append((name, "off the edge or too small", boxes, box))
            if any(a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3] for i, a in enumerate(boxes) for b in boxes[:i]):
                trouble.append((name, "on top of each other", boxes))
            if name != "waking" and not boxes:
                trouble.append((name, "nothing to click"))
            pages += 1
            if name != "list" or "more" not in words() or pages > 12:
                break
            press("more")
            if bt().page == 0:
                break
        if name == "list" and pages > 12:
            trouble.append("the pages never come round again")
    check(f"every screen at {size[0]}x{size[1]}", not trouble, trouble[:2])
    r.state, r.job, r.ask = "ready", None, None
    check("  with its button in the bar" if size[0] >= 240 else "  no room in the bar, but the menu has it", ("tooth" in sh.hits) == (size[0] >= 240))

# --- the bar -------------------------------------------------------------------------------------------------------------------------------------
sysfs = tempfile.mkdtemp()
up = Z._up
Z._up = lambda name, root: True
check("no radio, no tooth", Z.tooth(sysfs) is None and Z.tooth(sysfs + "/none") is None)
for n in ("hci0", "hci0:11", "hci0:64"):
    os.makedirs(os.path.join(sysfs, n))
check("on, with two connected", Z.tooth(sysfs) == (True, 2), Z.tooth(sysfs))
Z._up = up
os.makedirs(os.path.join(sysfs, "hci0", "rfkill0"))
for lock, v in (("soft", "1"), ("hard", "0")):
    with open(os.path.join(sysfs, "hci0", "rfkill0", lock), "w") as fh:
        fh.write(v + "\n")
check("held off by Linux", Z.tooth(sysfs)[0] is False)
fresh([])
looks = []
for state in (None, (False, 0), (True, 0), (True, 2)):
    Z.tooth = lambda state=state: state
    sh.check_tooth()
    sh.render()
    looks.append(sh.img.crop(sh.hits["tooth"]).tobytes())
check("the button shows which: off, on, connected", looks[0] == looks[1] and len(set(looks)) == 3)
sh._dirty.clear()
sh._tooth_at = 0
sh._tick()
sh._dirty.clear()
sh._tooth_at = 0
sh._tick()
check("and only redraws when it changes", not sh._dirty.is_set())
sh.launch_sel = next(i for i, (k, _) in enumerate(ui.LAUNCHER) if k == "bluetooth")
check("it's on the home screen's second page", ui.launcher.readings(sh, {"todos": 0, "humidity": None})["bluetooth"] == "2 ON")
a = sh.open_app("apps")
check("and in Apps, with the Pi's tools", ("Bluetooth", "app", "bluetooth", None) in a.rows)

# --- permission ---------------------------------------------------------------------------------------------------------------------------------------
for name in ("system/ghostink-start", "install.sh"):
    with open(os.path.join(ROOT, name)) as fh:
        line = next(ln for ln in fh if ln.startswith("for g in "))
    check(f"{name} puts you in the bluetooth group", "bluetooth" in line.split(";")[0].split())
with open(os.path.join(ROOT, "install.sh")) as fh:
    check("and BlueZ is fetched if it's missing", " bluez " in fh.read())
sh.stop()
world.close()
print("\n%s" % ("all passed" if not fails else f"{fails} FAILED"))
sys.exit(bool(fails))
