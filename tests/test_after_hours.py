"""GhostPiOS After Hours: the boot reel and the idle scenes, on simulated
panels (which take as long to refresh as real ones, roughly).

Frames land in /tmp/ghostink-afterhours-test. Run: python3 tests/test_after_hours.py
"""

import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.environ["HOME"] = tempfile.mkdtemp(prefix="afterhours-home-")

from PIL import Image  # noqa: E402

from ghostink import config as configmod  # noqa: E402
from ghostink.mirror import Mirror  # noqa: E402
from ghostink.panels.mock import MockPanel  # noqa: E402
from ghostink.shell import afterhours as ah  # noqa: E402

from ghostink.shell.keys import KeyEvent, MouseEvent  # noqa: E402
from ghostink.shell.ui import Shell, ShellSource  # noqa: E402

OUT = "/tmp/ghostink-afterhours-test"
shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(OUT)
ok = True


def check(label, cond):
    global ok
    print(("ok  " if cond else "FAIL"), label)
    ok = ok and cond


def same(a, b):
    return a.size == b.size and a.convert("1").tobytes() == b.convert("1").tobytes()


# --- the pictures, fitted to every panel ----------------------------------------------------------------------
names = ah.BOOT + ah.SCENES
check("all eight pictures are 400x300, one bit", all(ah.picture(n).size == (400, 300) for n in names))
check("400x300: untouched", all(same(ah.fit(n, (400, 300)), ah.picture(n)) for n in names))
for size, inner in (((250, 122), (163, 122)), ((296, 128), (171, 128)), ((264, 176), (235, 176)),
                    ((300, 400), (300, 225)), ((800, 480), (400, 300)), ((800, 600), (800, 600))):
    f = ah.fit("rain_check", size)
    W, H = size
    x0, y0 = (W - inner[0]) // 2, (H - inner[1]) // 2
    expect = ah.picture("rain_check").resize(inner, Image.NEAREST)
    inside = f.crop((x0, y0, x0 + inner[0], y0 + inner[1]))
    bars = [f.crop(b) for b in ((0, 0, x0, H), (x0 + inner[0], 0, W, H), (0, 0, W, y0), (0, y0 + inner[1], W, H))]
    check(f"{W}x{H}: {inner[0]}x{inner[1]}, nearest-neighbour, centred on black",
          f.size == size and same(inside, expect) and all(b.getbbox() is None for b in bars if b.size[0] and b.size[1]))
    f.convert("L").save(f"{OUT}/fit-{W}x{H}.png")
check("fitted pictures are cached", ah.fit("boot_00", (250, 122)) is ah.fit("boot_00", (250, 122)))

prefix = tempfile.mkdtemp(prefix="opt-ghostink-")
shutil.copytree(os.path.join(ROOT, "ghostink"), os.path.join(prefix, "ghostink"),
                ignore=shutil.ignore_patterns("__pycache__"))
r = subprocess.run([sys.executable, "-c", "from ghostink.shell import afterhours as a; "
                    "print(sum(a.picture(n).size == (400, 300) for n in a.BOOT + a.SCENES))"],
                   cwd="/", env=dict(os.environ, PYTHONPATH=prefix), capture_output=True, text=True, timeout=60)
check("an installed copy finds all eight (run from /)", r.stdout.strip() == "8")


# --- the boot reel, with a panel that takes its time ----------------------------------------------------------------
class TimedPanel(MockPanel):
    """Remembers when each refresh started and finished, and what it showed."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.writes = []

    def _write(self, buf, kind):
        t0 = time.monotonic()
        super()._write(buf, kind)
        w, h = self.native_size
        img = Image.frombytes("1", (w, h), bytes(buf))                    # 1 = white, as encoded
        self.writes.append((t0, time.monotonic(), kind, img))


def shell_on_panel(size, partial_s=0.3, full_s=1.2, boot=True, **cfgkw):
    cfg = configmod.Config(timezone="off", inbox="off", panel="mock", mode="shell", sleep_after_s=0,
                           idle_cleanup_s=0, **cfgkw)
    panel = TimedPanel(size, os.path.join(OUT, f"panel-{size[0]}x{size[1]}-{len(os.listdir(OUT))}"),
                       partial_s=partial_s, full_s=full_s)
    shell = Shell(cfg, size, version="test", panel_label="Simulated")
    shell.start(keyboard=False, boot_reel=boot)          # as on the Pi: drawn before the panel's attached
    time.sleep(0.3)
    mirror = Mirror(ShellSource(shell), panel, 0, cfg)
    shell.mirror = mirror
    stop = threading.Event()
    threading.Thread(target=mirror.run, args=(stop,), daemon=True).start()
    return shell, panel, mirror, stop


def frame_matches(img, name, size):
    """Panel buffers come back inverted or not depending on the profile; accept either."""
    want = ah.fit(name, size)
    return same(img, want) or same(Image.eval(img.convert("L"), lambda v: 255 - v), want)


shell, panel, mirror, stop = shell_on_panel((400, 300))
t_start = time.monotonic()
deadline = time.monotonic() + 30
while (shell.reel is not None or len(panel.writes) < 5) and time.monotonic() < deadline:
    time.sleep(0.05)
time.sleep(1.5)
writes = list(panel.writes)
for i, (_, _, kind, img) in enumerate(writes):
    img.convert("L").save(f"{OUT}/boot-{i:02d}-{kind}.png")
check("the panel showed boot_00..boot_03, in order, each once",
      len(writes) >= 5 and all(frame_matches(writes[i][3], ah.BOOT[i], (400, 300)) for i in range(4)))
check("the first is a full refresh, the next three partial (the panel's own policy)",
      [w[2] for w in writes[:4]] == ["full", "partial", "partial", "partial"])
gaps = [writes[i + 1][0] - writes[i][1] for i in range(4)]
check(f"each held at least 0.75 s after the panel finished it ({', '.join(f'{g:.2f}' for g in gaps)} s)",
      all(g >= 0.75 for g in gaps))
check("...and not much longer (under 1.1 s)", all(g < 1.1 for g in gaps))
check("then the shell, with a clean full refresh", writes[4][2] == "full"
      and not any(frame_matches(writes[4][3], n, (400, 300)) for n in ah.BOOT) and shell.reel is None)
check(f"the whole reel took {writes[4][0] - t_start:.1f} s (panel: 1.2 s full, 0.3 s partial)",
      writes[4][0] - t_start < 1.2 + 3 * 0.3 + 4 * 1.1 + 1.0)
stop.set()

# A key skips the rest, and isn't passed on.
shell, panel, mirror, stop = shell_on_panel((400, 300))
deadline = time.monotonic() + 10
while not panel.writes and time.monotonic() < deadline:
    time.sleep(0.05)
shell.keyboard.press(59)                         # F1: the menu
time.sleep(0.4)
check("a key during the reel goes straight to the shell", shell.reel is None)
check("...and doesn't also open the menu", not shell.menu)
time.sleep(2)
check("...where the panel ends up", not any(frame_matches(panel.writes[-1][3], n, (400, 300)) for n in ah.BOOT))
stop.set()

# Small panel: the reel fits.
shell, panel, mirror, stop = shell_on_panel((250, 122), partial_s=0.1, full_s=0.4)
deadline = time.monotonic() + 20
while shell.reel is not None and time.monotonic() < deadline:
    time.sleep(0.05)
time.sleep(1)
check("250x122: the reel plays fitted to the panel",
      all(frame_matches(panel.writes[i][3], ah.BOOT[i], (250, 122)) for i in range(4)))
stop.set()

# A panel that never reports back doesn't hold the shell up forever.
reel = ah.BootReel((400, 300), panel_done=lambda: None, max_wait=0.3)
reel.drawn(1, time.monotonic())
time.sleep(0.4)
reel.tick(time.monotonic())
time.sleep(0.8)
check("a silent panel: the reel moves on after max_wait", reel.tick(time.monotonic()) and reel.step == 1)
check("boot_reel = no: straight to the shell", Shell(configmod.Config(boot_reel=False), (400, 300)).reel is None)

# --- idle scenes -------------------------------------------------------------------------------------------------------------
shell, panel, mirror, stop = shell_on_panel((400, 300), partial_s=0.05, full_s=0.2, boot=False, after_hours=5)
time.sleep(1)
shell.open_app("notes")                            # something on screen worth getting back to
for ch in "[ ] buy more D cells":
    shell.handle(KeyEvent(30, ch, ch))
time.sleep(0.6)
with shell.lock:
    before = shell.img.copy()
middle = (0, shell.TOP, shell.W, shell.BOTTOM)     # (the top bar's clock moves on, of course)
n_before = len(panel.writes)
shell.last_input -= 4 * 60
time.sleep(0.6)
check("not before after_hours minutes", not shell.scenes.showing)
shell.last_input -= 61
deadline = time.monotonic() + 5
while (not shell.scenes.showing or len(panel.writes) == n_before) and time.monotonic() < deadline:
    time.sleep(0.05)
time.sleep(0.6)
check("after 5 quiet minutes, the first scene", shell.scenes.showing and shell.scenes.name == "first_contact"
      and frame_matches(panel.writes[-1][3], "first_contact", (400, 300)))
check("...and the panel goes to sleep with it on", not panel.awake)
seen = ["first_contact"]
for k in range(4):
    shell.scenes.since = time.monotonic() - 89
    time.sleep(0.5)
    still = shell.scenes.name
    shell.scenes.since -= 1.5
    deadline = time.monotonic() + 5
    while shell.scenes.name == still and time.monotonic() < deadline:
        time.sleep(0.05)
    time.sleep(0.8)
    seen.append(shell.scenes.name)
    with shell.lock:
        shell.img.convert("L").save(f"{OUT}/scene-{k + 2}-{shell.scenes.name}.png")
    if k < 3:
        check(f"90 s on, the next: {shell.scenes.name}", still == seen[-2] and
              frame_matches(panel.writes[-1][3], shell.scenes.name, (400, 300)) and not panel.awake)
check("all four, then round again", seen == ah.SCENES + ["first_contact"])
writes = len(panel.writes)
shell.keyboard.press(59)                         # F1: the menu
time.sleep(1)
with shell.lock:
    after = shell.img.copy()
check("a key brings back what was there", not shell.scenes.showing
      and same(after.crop(middle), before.crop(middle)) and shell.apps[shell.active].kind == "notes")
check("...with Ghostie awake again", not shell.sleepy)
check("...without doing anything else (no menu, nothing typed)", not shell.menu
      and "buy more D cells" in open(os.path.join(os.environ["HOME"], ".local/share/ghostink/notes.txt")).read())
check("...and the panel wakes with a full refresh", panel.writes[-1][2] == "full" and panel.awake
      and len(panel.writes) > writes)

shell.last_input -= 6 * 60
time.sleep(0.6)
check("idle again: the scenes carry on where they left off", shell.scenes.showing
      and shell.scenes.name == "midnight_matinee")
shell.handle_mouse(MouseEvent("move", 1, 0))
time.sleep(0.4)
check("a nudge of the mouse wakes it too", not shell.scenes.showing and not shell.pointer_on)
shell.handle_mouse(MouseEvent("up", button="left"))

shell.last_input -= 6 * 60
time.sleep(0.6)
shell.alert("warning", "Timer", ["25 min timer", "is up."])
time.sleep(0.4)
check("an alert ends the scenes, so it's seen", not shell.scenes.showing and shell.notice)
shell.handle(KeyEvent(30, "esc", None))

shell.open_app("gallery")
g = shell.apps[shell.active]
g.slideshow, g.view = True, "view"
shell.last_input -= 6 * 60
time.sleep(0.6)
check("a running slideshow keeps them away", not shell.scenes.showing)
g.slideshow = False
time.sleep(0.6)
check("...until it stops", shell.scenes.showing)
shell.handle(KeyEvent(30, "esc", None))
stop.set()

off = Shell(configmod.Config(after_hours=0, timezone="off", inbox="off"), (400, 300))
off.last_input -= 10 ** 6
off._tick()
check("after_hours = 0: never", not off.scenes.showing)

small, panel, mirror, stop = shell_on_panel((296, 128), partial_s=0.05, full_s=0.2, boot=False)
time.sleep(0.8)
small.last_input -= 6 * 60
time.sleep(1.2)
check("296x128: the scene fits the panel", small.scenes.showing and
      frame_matches(panel.writes[-1][3], "first_contact", (296, 128)))
stop.set()

# --- the real thing: `ghostink shell` on a simulated panel ---------------------------------------------------------------
for size in ("400x300", "250x122"):
    run = tempfile.mkdtemp(prefix="ghostink-run-")
    os.makedirs(os.path.join(run, ".config/ghostink"))
    with open(os.path.join(run, ".config/ghostink/ghostink.txt"), "w") as fh:
        fh.write(f"panel = mock\nmock_dir = {run}/panel\nmock_size = {size}\ninbox = off\ntimezone = off\n")
    proc = subprocess.Popen([sys.executable, "-m", "ghostink", "shell"], cwd="/",
                            env=dict(os.environ, HOME=run, XDG_CONFIG_HOME=os.path.join(run, ".config"),
                                     PYTHONPATH=ROOT), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    log = os.path.join(run, "panel", "refresh.log")
    deadline = time.monotonic() + 40
    while time.monotonic() < deadline:
        if os.path.exists(log) and len([ln for ln in open(log) if "sleep" not in ln]) >= 5:
            break
        time.sleep(0.2)
    proc.send_signal(signal.SIGTERM)
    proc.wait(timeout=30)
    w, h = map(int, size.split("x"))
    frames = sorted(f for f in os.listdir(os.path.join(run, "panel")) if f.startswith("frame-"))
    imgs = [Image.open(os.path.join(run, "panel", f)) for f in frames]
    check(f"`ghostink shell` at {size}: boot_00..03, then the shell, then the resting card",
          len(imgs) >= 6 and all(frame_matches(imgs[i], ah.BOOT[i], (w, h)) for i in range(4))
          and not any(frame_matches(imgs[4], n, (w, h)) for n in ah.BOOT))
    for i, im in enumerate(imgs[:6]):
        im.save(f"{OUT}/run-{size}-{i}.png")

print("\nALL PASSED" if ok else "\nFAILURES")
sys.exit(0 if ok else 1)
