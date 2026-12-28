"""Config loading.

Two files, simple `key = value` lines, `#` comments:

  1. The boot partition file (/boot/firmware/ghostink.txt, or /boot/ghostink.txt
     on older images). You can edit it from any computer before first boot.
  2. The state file (~/.config/ghostink/ghostink.txt), written by the setup wizard.

Values in the boot file win, so a hand-written config always beats the wizard.

A setting that makes no sense is never a reason not to start. It's left as it
was, and `problems` says which line it's on and what's wrong with it, so the
shell can tell you.
"""

import difflib
import logging
import os
import re
from dataclasses import dataclass, field, fields

from .textfile import read_text, write_text

log = logging.getLogger("ghostink.config")

BOOT_PATHS = ["/boot/firmware/ghostink.txt", "/boot/ghostink.txt"]


def state_path():
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(base, "ghostink", "ghostink.txt")


@dataclass
class Config:
    panel: str = ""              # profile name, e.g. waveshare-4in2-v2 (see `ghostink panels`)
    mode: str = "shell"          # shell: the ghostpios e-paper desktop. terminal: a login shell on a
                                 # hidden X screen. desktop: the Raspberry Pi desktop
    rotate: int = -1             # 0/90/180/270; -1 = the panel profile's default
    session: str = "xterm"       # "xterm" or any command line to run fullscreen
    font_size: int = 12          # xterm font size in points
    font: str = "DejaVu Sans Mono"

    threshold: int = 128         # gray level below which a pixel is black
    dither: str = "auto"         # off (crisp text) | bayer (ordered: icons, wallpaper) | fs (photos)
                                 # auto = bayer in desktop mode, off otherwise

    poll_ms: int = 100           # how often the framebuffer is checked
    settle_ms: int = 120         # wait for the screen to stop changing this long before drawing...
    max_latency_ms: int = 500    # ...but never wait longer than this
    full_every: int = 40         # force a full (flashing) refresh after this many partials
    full_threshold: float = 0.6  # if the changed area covers more than this fraction, refresh fully
    idle_cleanup_s: int = 45     # after this much quiet, one full refresh to clear ghosting (0 = off)
    cleanup_min_partials: int = 8  # ...but only after at least this many partials
    sleep_after_s: int = 120     # put the panel to sleep after this much quiet (0 = never)

    keyboard: bool = True        # forward USB/Bluetooth keyboards into the session
    mouse_speed: float = 0.6     # shell mode: pointer pixels per mouse count
    pointer: str = "quick"       # quick: on the 4.2" V2 it keeps up with your hand. plain: ordinary refreshes only
    display: int = 7             # X display number used for the hidden screen
    exit_card: bool = True       # leave a "stopped" card on the panel when ghostink exits

    # Optional pin overrides (BCM numbers). Defaults are Waveshare's HAT wiring.
    rst_pin: int = -1
    dc_pin: int = -1
    busy_pin: int = -1
    pwr_pin: int = -1
    cs: int = 0                  # SPI chip select: 0 = CE0 (GPIO 8, the HAT default), 1 = CE1 (GPIO 7)

    # A second panel (shell mode). Shares 3.3V, GND, DIN and CLK with the first;
    # gets its own CS, DC, RST, BUSY (and PWR, if it has one).
    panel2: str = ""             # "" = no second panel
    rotate2: int = -1
    cs2: int = 1                 # CE1, GPIO 7, header pin 26
    rst2: int = 27               # header pin 13
    dc2: int = 22                # header pin 15
    busy2: int = 23              # header pin 16
    pwr2: int = 26               # header pin 37 (or tie the panel's PWR to 3.3V)
    screen2: str = "monitor"     # monitor: status until you send an app there. status: always status
    screen2_side: str = "right"  # where it sits, for the mouse: right or left of the main panel

    # Pocket mode (shell mode): battery boards and GPIO buttons.
    battery: str = "auto"        # auto | none | sysfs | pisugar | max1704x | upshat-e | ina219
    battery_warn: int = 20       # % where Ghostie starts to worry (and again at 10%)
    battery_shutdown: int = 5    # % where the Pi shuts itself down cleanly; 0 = never
    battery_ac_pin: int = 6      # X120x boards: GPIO that goes low when the adapter is unplugged
    battery_i2c_bus: int = 1
    battery_address: int = 0     # INA219 address if not 0x42/0x43
    buttons: str = ""            # e.g. "menu:5 prev:6 next:13 select:19", or waveshare-2in7
    timezone: str = "auto"       # auto: work it out once online; or e.g. America/Los_Angeles; off: leave it
    place: str = ""              # Tides & weather: a US town, ZIP or "lat,lon" ("" = ask in the app)
    tide_station: str = ""       # a NOAA tide station id, instead of the nearest one
    inbox: str = "on"            # Send to Ghostie: the little page for your phone (off to close it)
    dead_air_club: str = ""      # the Dead Air club's address (https://...workers.dev); blank = the default
    inbox_port: int = 8475
    bench_baud: int = 115200     # Bench's first baud rate
    writer_author: str = ""      # the author written into Writer's EPUBs
    gallery_every: int = 5       # minutes between pictures in a slideshow
    web_images: str = "on"       # pictures in the Web app: on, or off (Ghostie stands in)
    web_image_kb: int = 1500     # pictures bigger than this wait for "load anyway"
    web_search: str = ""         # search address with {} for the words; "" = DuckDuckGo's plain HTML page
    boot_reel: bool = True       # GhostPiOS After Hours: the "TUNING..." frames when the shell starts
    after_hours: float = 5       # minutes with no input before the idle scenes (0 = never)
    after_hours_every: int = 90  # seconds on each scene
    pet_sprites: str = ""        # folder of Ghostie frames (happy_1.png, ...); "" = yours or the shipped ones; builtin

    # The home screen, and the senses (GPS, accelerometer, humidity)
    home: str = "launcher"       # launcher, town or icons
    home_art: str = "auto"       # the launcher's portrait: auto (weather and hour), first_contact, midnight_matinee, ...
    terminal: str = "dark"       # dark: white on black. paper: black on white
    senses: str = "auto"         # auto: use whatever's wired up. demo: make it all up. off
    gps: str = "auto"            # auto | off | demo | gpsd | wifi (UDP 10110) | /dev/ttyACM0 ...
    dht_pin: int = -1            # GPIO of a DHT11 or DHT22, e.g. 4 (I2C sensors are found on their own)
    air_offset: float = 0        # degrees C added to the thermometer, if the Pi warms it
    gestures: str = "all"        # any of: shake facedown lift flip tilt; or off

    # Simulated panel, for developing on a desktop.
    mock_dir: str = "/tmp/ghostink-mock"
    mock_size: str = "400x300"
    mock_dir2: str = "/tmp/ghostink-mock2"
    mock_size2: str = "400x300"

    wizard_port: int = 8080

    # Desktop mode
    desktop_session: str = ""    # command that starts the desktop; "" = the Pi's own labwc session
    desktop_backends: str = "headless,libinput"  # wlroots backends: invisible screen + real keyboard/mouse
    desktop_renderer: str = ""   # WLR_RENDERER override, e.g. pixman (no GPU)
    vnc_port: int = 5910         # local-only port ghostink reads the desktop from
    desktop_tweaks: bool = True  # turn off cursor blinking/animations for the desktop user

    # Releases, or everything that lands on GitHub (Apps > Update ghostpios)
    updates: str = "releases"    # releases | main
    not_panel: str = ""          # the setup page keeps this: the panel ghostink.txt names, when it didn't answer

    sources: list = field(default_factory=list)  # which files were read (for logs)
    problems: list = field(default_factory=list)  # what was in them that couldn't be used (Problem)

    def dither_mode(self):
        d = self.dither.lower()
        if d == "auto":
            return "bayer" if self.mode == "desktop" else "off"   # shell and terminal draw pure 1-bit
        if d in ("yes", "on", "true", "fs", "floyd"):
            return "fs"
        if d in ("bayer", "ordered"):
            return "bayer"
        return "off"

    def second(self):
        """This config as seen by the second panel, or None if there isn't one."""
        if not self.panel2:
            return None
        import dataclasses
        return dataclasses.replace(self, panel=self.panel2, rotate=self.rotate2, cs=self.cs2,
                                   rst_pin=self.rst2, dc_pin=self.dc2, busy_pin=self.busy2,
                                   pwr_pin=self.pwr2, mock_dir=self.mock_dir2, mock_size=self.mock_size2,
                                   sources=list(self.sources))

    def pin_overrides(self):
        names = {"rst_pin": "RST_PIN", "dc_pin": "DC_PIN", "busy_pin": "BUSY_PIN", "pwr_pin": "PWR_PIN"}
        return {names[k]: getattr(self, k) for k in names if getattr(self, k) >= 0}


OWN = ("sources", "problems")          # Config's own, not settings


@dataclass
class Problem:
    """One thing in a settings file that couldn't be used."""
    where: str                         # the file
    line: int                          # 0 if it isn't about one line
    text: str                          # what's written there
    why: str                           # what's wrong with it, and what's happening instead

    def __str__(self):
        return f"{self.where}{f', line {self.line}' if self.line else ''}: {self.text}: {self.why}"


_TRUE = {"1", "yes", "true", "on"}
_FALSE = {"0", "no", "false", "off"}
_PIN = (-1, 27)

# The lowest and highest that work. (Numbers that aren't here can be anything.)
RANGES = {
    "font_size": (4, 96), "threshold": (1, 255), "poll_ms": (5, 5000), "settle_ms": (0, 5000), "max_latency_ms": (0, 20000),
    "full_every": (1, 100000), "full_threshold": (0.01, 1), "idle_cleanup_s": (0, 604800), "cleanup_min_partials": (0, 100000),
    "sleep_after_s": (0, 604800), "mouse_speed": (0.02, 50), "display": (1, 999),
    "rst_pin": _PIN, "dc_pin": _PIN, "busy_pin": _PIN, "pwr_pin": _PIN, "cs": (0, 2), "cs2": (0, 2), "rst2": _PIN, "dc2": _PIN,
    "busy2": _PIN, "pwr2": _PIN, "battery_warn": (0, 100), "battery_shutdown": (0, 100), "battery_ac_pin": _PIN,
    "battery_i2c_bus": (0, 99), "battery_address": (0, 127), "inbox_port": (1024, 65535), "wizard_port": (1024, 65535),
    "vnc_port": (1024, 65535), "bench_baud": (50, 10000000), "gallery_every": (1, 100000), "web_image_kb": (0, 1000000),
    "after_hours": (0, 100000), "after_hours_every": (5, 86400), "dht_pin": _PIN, "air_offset": (-60, 60),
}
_ON = "on yes true 1 off no false 0"
# The words that mean something. The first few are the ones worth telling people about.
WORDS = {
    "mode": "shell terminal desktop", "home": "launcher town icons", "pointer": "quick plain", "terminal": "dark paper",
    "dither": "auto off bayer fs no yes on true ordered floyd false", "screen2": "monitor status", "screen2_side": "right left",
    "battery": "auto none sysfs pisugar max1704x upshat-e ina219 off", "inbox": _ON, "web_images": _ON, "updates": "releases main",
    "senses": "auto demo off no none false 0",
}
_TELL = {"dither": 4, "battery": 7, "inbox": 1, "web_images": 1, "senses": 3}


def _types():
    return {f.name: f.type for f in fields(Config) if f.name not in OWN}


def _bare(value):
    """Without the quotes round it."""
    pairs = {'"': '"', "'": "'", "\u201c": "\u201d", "\u2018": "\u2019"}
    value = value.strip()
    return value[1:-1].strip() if len(value) > 1 and pairs.get(value[0]) == value[-1] else value


def _named(line):
    """(name, value) from a line that's a setting, else None. `name: value` will do."""
    if "=" in line:
        key, value = line.split("=", 1)
    elif ":" in line and line.split(":", 1)[0].strip().lower().replace("-", "_") in _types():
        key, value = line.split(":", 1)
    else:
        return None
    return key.strip().lower().replace("-", "_").replace(" ", "_"), _bare(value)


def lines_of(text):
    """(line number, the line, (name, value) or None) for every line that isn't blank or a comment."""
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.split("#", 1)[0].strip()
        if line and not (line.startswith("[") and line.endswith("]")):            # [a heading] does no harm
            yield n, line, _named(line)


def parse_text(text):
    return {got[0]: got[1] for _, _, got in lines_of(text) if got}


def _coerce(cfg, key, value):
    """Set cfg.key from what's written. None if it took, else what's wrong with it."""
    current = getattr(cfg, key)
    low = value.lower()
    if not value and (not isinstance(current, str) or key in WORDS or key == "panel"):
        return None                                              # left empty: that's asking for the usual
    if isinstance(current, bool):
        if low not in _TRUE and low not in _FALSE:
            return "it's yes or no"
        value = low in _TRUE
    elif isinstance(current, (int, float)):
        try:
            value = int(low, 16) if low.startswith("0x") else float(low.replace(",", "."))          # 0x42 works too
        except ValueError:
            return "it wants a number"
        if value != value or value in (float("inf"), float("-inf")):
            return "it wants a number"
        if isinstance(current, int):
            if value != int(value):
                return "it wants a whole number"
            value = int(value)
        if key in ("rotate", "rotate2"):
            if value not in (-1, 0, 90, 180, 270, 360, -90, -180, -270):
                return "it's 0, 90, 180 or 270"
            value = value if value == -1 else value % 360
        low_, high = RANGES.get(key, (None, None))
        if low_ is not None and not low_ <= value <= high:
            return "it's a GPIO, 0 to 27" if RANGES[key] == _PIN else f"it's from {low_:g} to {high:g}"
        value = float(value) if isinstance(current, float) else value
    elif key in WORDS:
        words = WORDS[key].split()
        if low not in words:
            if key in ("inbox", "web_images"):
                return "it's on or off"
            tell = words[:_TELL.get(key, len(words))]
            return f"it's {', '.join(tell[:-1])} or {tell[-1]}"
        value = low
    elif key == "web_search" and value and "{}" not in value:
        return "it needs {} where the words go"
    elif key in ("mock_size", "mock_size2") and not re.fullmatch(r"[1-9]\d{1,3}x[1-9]\d{1,3}", low):
        return "it's like 400x300"
    setattr(cfg, key, value)
    return None


def _usual(cfg, key):
    """What's being used instead, for saying so."""
    v = getattr(cfg, key)
    if key.startswith("rotate") and v == -1:
        return "the panel's own way up"
    if v == -1 and RANGES.get(key) == _PIN:
        return "the usual one"
    if isinstance(v, bool):
        return "yes" if v else "no"
    return f"{v:g}" if isinstance(v, (int, float)) else v or "nothing"


def read_into(cfg, path):
    """Put a file's settings into cfg, and what couldn't be used into cfg.problems."""
    name = os.path.basename(path)
    try:
        text = read_text(path)
    except OSError as exc:
        cfg.problems.append(Problem(name, 0, path, f"it can't be read ({exc.strerror or exc})"))
        return
    known, values = _types(), {}
    for n, line, got in lines_of(text):
        if got is None:
            first = line.split()[0].lower().replace("-", "_")
            cfg.problems.append(Problem(name, n, line, f"it needs an = after {first}" if first in known else "it isn't a setting (name = value)"))
            continue
        key, value = got
        if key not in known:
            near = difflib.get_close_matches(key, known, 1, 0.75)
            cfg.problems.append(Problem(name, n, key, f"no such setting{f'. Is it {near[0]}?' if near else ''}"))
            continue
        why = _coerce(cfg, key, value)
        if why:
            cfg.problems.append(Problem(name, n, f"{key} = {value}", f"{why}. Using {_usual(cfg, key)}"))
        elif value:
            values[key] = value
    cfg.sources.append(path)
    return values


def load(paths=None):
    """Read the state file, then the boot file on top of it."""
    cfg = Config()
    mine = None
    if paths is None:
        paths = [state_path()] + [p for p in BOOT_PATHS if os.path.exists(p)][:1]
    for path in paths:
        if not os.path.exists(path):
            continue
        before = cfg.panel
        values = read_into(cfg, path) or {}
        if mine is None:
            mine = values if path == state_path() else {}
        elif before and values.get("panel") and values["panel"].lower() == mine.get("not_panel", "").lower():
            cfg.panel = before                                   # you've picked another since, because that one didn't answer
            cfg.problems.append(Problem(os.path.basename(path), 0, f"panel = {values['panel']}",
                                        f"it didn't answer, so it's {before}, the one you picked"))
    for p in cfg.problems:
        log.warning("%s", p)
    return cfg


def named_panel():
    """The panel ghostink.txt names, just as it's written there, or "". """
    for path in BOOT_PATHS:
        if os.path.exists(path):
            try:
                return parse_text(read_text(path)).get("panel", "")
            except OSError:
                return ""
    return ""


def save_panel(panel, rotate="-1"):
    """Keep the panel somebody picked, where it'll count: in ghostink.txt if we're allowed (it's root who asks on the first
    boot), or else in our own file, with a note of what ghostink.txt says, since that would normally have the last word."""
    if os.geteuid() == 0:
        for path in BOOT_PATHS:
            if os.path.exists(path):
                from .setup_desktop import set_ghostink_txt
                try:
                    set_ghostink_txt(os.path.dirname(path), {"panel": panel, **({"rotate": rotate} if rotate != "-1" else {})})
                    return path
                except OSError as exc:
                    log.warning("%s: %s", path, exc)
    named = named_panel()
    return save_state({"panel": panel, "rotate": rotate, "not_panel": named if named.lower() != panel else ""})


def save_state(updates):
    """Merge `updates` into the wizard's state file."""
    path = state_path()
    try:
        existing = parse_text(read_text(path))
    except OSError:
        existing = {}
    existing.update({k: str(v) for k, v in updates.items()})
    lines = ["# Written by the ghostink setup wizard. Settings in", "# /boot/firmware/ghostink.txt override these.", ""]
    lines += [f"{k} = {v}" for k, v in existing.items()]
    write_text(path, "\n".join(lines) + "\n")
    return path
