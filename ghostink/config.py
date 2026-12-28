"""Config loading.

Two files, simple `key = value` lines, `#` comments:

  1. The boot partition file (/boot/firmware/ghostink.txt, or /boot/ghostink.txt
     on older images). You can edit it from any computer before first boot.
  2. The state file (~/.config/ghostink/ghostink.txt), written by the setup wizard.

Values in the boot file win, so a hand-written config always beats the wizard.
"""

import os
from dataclasses import dataclass, field, fields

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

    sources: list = field(default_factory=list)  # which files were read (for logs)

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


_TRUE = {"1", "yes", "true", "on"}
_FALSE = {"0", "no", "false", "off"}


def parse_text(text):
    out = {}
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or "=" not in line:
            continue
        key, value = line.split("=", 1)
        out[key.strip().lower().replace("-", "_")] = value.strip().strip('"').strip("'")
    return out


def _coerce(cfg, key, value):
    types = {f.name: f.type for f in fields(Config)}
    if key not in types or key == "sources":
        return False
    current = getattr(cfg, key)
    if isinstance(current, bool):
        low = value.lower()
        if low in _TRUE:
            setattr(cfg, key, True)
        elif low in _FALSE:
            setattr(cfg, key, False)
        else:
            raise ValueError(f"{key}: expected yes/no, got {value!r}")
    elif isinstance(current, int):
        v = value.strip().lower()
        setattr(cfg, key, int(v, 16) if v.startswith("0x") else int(v))   # 0x42 works too
    elif isinstance(current, float):
        setattr(cfg, key, float(value))
    else:
        setattr(cfg, key, value)
    return True


def load(paths=None):
    """Read the state file, then the boot file on top of it."""
    cfg = Config()
    if paths is None:
        paths = [state_path()] + [p for p in BOOT_PATHS if os.path.exists(p)][:1]
    for path in paths:
        if not os.path.exists(path):
            continue
        with open(path, encoding="utf-8") as fh:
            values = parse_text(fh.read())
        unknown = [k for k, v in values.items() if not _coerce(cfg, k, v)]
        cfg.sources.append(path)
        for k in unknown:
            print(f"ghostink: ignoring unknown setting {k!r} in {path}")
    return cfg


def save_state(updates):
    """Merge `updates` into the wizard's state file."""
    path = state_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    existing = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            existing = parse_text(fh.read())
    existing.update({k: str(v) for k, v in updates.items()})
    lines = ["# Written by the ghostink setup wizard. Settings in", "# /boot/firmware/ghostink.txt override these.", ""]
    lines += [f"{k} = {v}" for k, v in existing.items()]
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    os.replace(tmp, path)
    return path
