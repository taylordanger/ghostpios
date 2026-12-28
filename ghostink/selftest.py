"""Does this copy work, on this Pi, before anybody trusts it?

install.sh puts a new version together next to the one in use and runs
`ghostink selftest` from it. That starts the whole shell on a pretend panel
the size of yours, in a home folder that isn't, looks into every room, and
checks that pictures come out. Nothing's asked of the real panel, the network
or your files. If it can't get through, the new version never goes in.
"""

import logging
import os
import shutil
import sys
import tempfile
import threading
import time

import numpy as np

LIMIT_S = 240                   # a Pi Zero takes its time, but not for ever
# Everything that opens without wanting something from outside.
ROOMS = ("terminal", "notes", "files", "reader", "apps", "ghostie", "stats", "clock", "timer", "shelf", "writer", "gallery", "inbox",
         "sensors", "navigator", "deadair", "gameboo", "doom", "adventures", "speedtest", "checkup")


def _quiet():
    """Nothing in here gets to go online, or to start building a game's engine."""
    import urllib.request
    from . import engines

    def no(*a, **k):
        raise OSError("not during the self-test")
    urllib.request.urlopen = no
    engines.build = no


def run(cfg, say=print):
    """[what went wrong]. Empty if nothing did."""
    from .config import Config
    from .mirror import Mirror
    from .panels import PROFILES, logical_size, make_panel
    wrong = []
    profile = PROFILES.get(cfg.panel)
    size = logical_size(profile.size, cfg.rotate if cfg.rotate >= 0 else profile.default_rotate) if profile else (400, 300)
    pictures = tempfile.mkdtemp(prefix="glass-")
    mine = Config(panel="mock", mock_dir=pictures, mock_size=f"{size[0]}x{size[1]}", inbox="off", battery="none", senses="off", timezone="off",
                  boot_reel=False, after_hours=0, poll_ms=20, settle_ms=20, max_latency_ms=60)
    from . import __version__
    from .shell.ui import Shell, ShellSource
    from .shell.keys import KeyEvent
    panel = make_panel(mine)
    panel.partial_s = panel.full_s = 0.02
    shell = Shell(mine, size, version=__version__, panel_label="self-test")
    moan = shell._moan

    def noted(what, exc):
        wrong.append(f"{what}: {type(exc).__name__}: {exc}")
        return moan(what, exc)
    shell._moan = noted
    shell.start(keyboard=False)
    stop = threading.Event()
    mirror = Mirror(ShellSource(shell), panel, 0, mine)
    shell.mirror = mirror
    thread = threading.Thread(target=mirror.run, args=(stop,), daemon=True)
    thread.start()

    def settle(most=20.0):
        """Until the picture on the glass is the one the shell last drew."""
        until, frame = time.monotonic() + most, shell.frame_no
        while time.monotonic() < until:
            shell.keyboard.events.put(None)                 # don't wait for something to happen: go round now
            time.sleep(0.02)
            if (shell.frame_no > frame or not frame) and not shell._dirty.is_set() and mirror.shown is not None \
                    and np.array_equal(np.asarray(shell.img, dtype=bool), mirror.shown):
                return True
        return False
    if not settle(60):
        return wrong + ["there was never a picture"]
    try:
        for kind in ROOMS:
            app = shell.open_app(kind)
            if app is None:
                wrong.append(f"{kind}: wouldn't open ({' '.join(shell.toast or [])})")
                continue
            shell.keyboard.events.put(KeyEvent(0, "down", None))
            shell.dirty()
            if not settle():
                wrong.append(f"{kind}: the picture never settled")
            for a in list(shell.apps):
                shell._remove(a)
            shell.notice = shell.confirm = None
            shell.waiting.clear()
        shell.go_home()
        if not settle():
            wrong.append("home: the picture never settled")
        shown = mirror.shown
        if shown is None or not 0.02 < shown.mean() < 0.98:
            wrong.append("the home screen's blank")
        if not shell.alive():
            wrong.append("the shell stopped")
    finally:
        stop.set()
        thread.join(5)
        shell.stop()
        shutil.rmtree(pictures, ignore_errors=True)
    say(f"  {mirror.stats['full'] + mirror.stats['partial']} pictures of {len(ROOMS)} rooms and home, {size[0]} by {size[1]}")
    return wrong


def command(cfg):
    """`ghostink selftest`. 0 if this copy's fit to use."""
    home = tempfile.mkdtemp(prefix="ghostink-selftest-")
    os.environ.update(HOME=home, XDG_CONFIG_HOME=os.path.join(home, ".config"), TMPDIR=home)
    tempfile.tempdir = home
    os.chdir(home)
    logging.disable(logging.CRITICAL)
    _quiet()
    done = threading.Event()

    def too_long():
        if not done.wait(LIMIT_S):
            print(f"the self-test hadn't finished after {LIMIT_S} s", flush=True)
            shutil.rmtree(home, ignore_errors=True)
            os._exit(3)
    threading.Thread(target=too_long, daemon=True).start()
    try:
        wrong = run(cfg)
    except Exception as exc:  # noqa: BLE001
        from .alive import explain
        wrong = [explain(exc)]
    done.set()
    for line in dict.fromkeys(wrong):
        print("  !", line)
    shutil.rmtree(home, ignore_errors=True)
    sys.stdout.flush()
    os._exit(1 if wrong else 0)
