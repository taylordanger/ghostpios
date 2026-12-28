"""ghostink command line.

  ghostink run                 the appliance: wizard if needed, then terminal or desktop (config `mode`)
  ghostink desktop             the Pi desktop on the panel
  ghostink terminal            a shell on the panel
  ghostink shell               the ghostpios e-paper desktop
  ghostink refresh             full refresh of a running ghostink (bind it to a key)
  ghostink safe                safe mode: what comes up after three starts in a row go wrong
  ghostink update              fetch the newest version and install it (--check only looks, --back goes back)
  ghostink wizard              re-run panel setup (stop the service first)
  ghostink panels              list supported panels
  ghostink testcard --panel X  draw the test card on panel X
  ghostink show IMAGE          put an image file on the configured panel
"""

import argparse
import json
import logging
import os
import shutil
import signal
import sys
import tempfile
import threading
import time

from . import __version__, alive
from . import config as configmod
from .textfile import read_json, write_text

try:
    from .cards import exit_card, test_card
    from .panels import catalog, image_to_buffer, logical_size, make_panel, rotation_for, settle
except Exception as exc:  # something Raspberry Pi OS should have isn't there, or is broken
    alive.why(alive.explain(exc))
    raise

log = logging.getLogger("ghostink")

SETTLED_S = 20          # a picture up for this long, and it was a good start
NO_PICTURE_S = 150      # none at all by now: it isn't coming
FROZEN_S = 180          # the shell hasn't gone round its loop in this long: neither is that


def _elbow_room():
    """Somewhere to put temporary files. A card that's full, or has gone read-only, hasn't got any, but there's memory."""
    try:
        tempfile.gettempdir()
    except FileNotFoundError:
        for d in ("/dev/shm", os.environ.get("XDG_RUNTIME_DIR")):
            if d and os.access(d, os.W_OK):
                tempfile.tempdir = os.environ["TMPDIR"] = d
                log.warning("nothing can be written in /tmp, so %s will have to do", d)
                return


def _rotation(cfg, panel, override=None):
    if override not in (None, "-1"):
        return int(override) % 360
    return rotation_for(cfg, panel)


def cmd_panels(args):
    for name, label in catalog():
        print(f"{name:22s} {label}")


def cmd_testcard(args):
    import dataclasses
    cfg = configmod.load()
    slot = 0
    if args.second:
        # The second panel's wiring (CE1, GPIO 22/27/23/6 unless ghostink.txt says otherwise).
        name = args.panel or cfg.panel2
        if not name:
            raise SystemExit("which panel is it? ghostink testcard --second --panel NAME")
        cfg = dataclasses.replace(cfg, panel2=name).second()
        slot = 1
    elif not args.panel:
        raise SystemExit("ghostink testcard --panel NAME   (ghostink panels lists them)")
    panel = make_panel(cfg, args.panel or cfg.panel, slot=slot)
    rotate = _rotation(cfg, panel, args.rotate)
    size = logical_size(panel.native_size, rotate)
    panel.show_full(image_to_buffer(test_card(size, panel.label, cfg.wizard_port), panel, rotate))
    panel.sleep()
    print(f"test card sent to {panel.name} ({size[0]}x{size[1]}, rotate {rotate})")


def cmd_show(args):
    from PIL import Image

    cfg = configmod.load()
    panel = make_panel(cfg)
    rotate = _rotation(cfg, panel)
    size = logical_size(panel.native_size, rotate)
    img = Image.open(args.image).convert("L")
    img.thumbnail(size)
    canvas = Image.new("L", size, 255)
    canvas.paste(img, ((size[0] - img.width) // 2, (size[1] - img.height) // 2))
    panel.show_full(image_to_buffer(canvas, panel, rotate, cfg.threshold, dither="off" if args.no_dither else "fs"))
    panel.sleep()


def cmd_firstboot(args):
    from .shell.firstboot import run
    run(configmod.load())


# -- the panel that worked ---------------------------------------------------------------------------------------
def _worked_path():
    return os.path.join(os.path.dirname(configmod.state_path()), "worked.json")


def last_panel():
    """The panel (and which way up) that last had a picture on it."""
    return read_json(_worked_path(), {})


def remember_panel(cfg):
    now = {"panel": cfg.panel, "rotate": cfg.rotate, "panel2": cfg.panel2}
    if last_panel() != now:
        try:
            write_text(_worked_path(), json.dumps(now) + "\n")
        except OSError as exc:
            log.info("couldn't note down the panel: %s", exc)


def cmd_safe(args):
    from .safemode import run
    log.info("safe mode: %s", run(configmod.load(), last_panel()))


def cmd_update(args):
    from .update import command
    raise SystemExit(command(args, configmod.load()))


def cmd_selftest(args):
    from .selftest import command
    raise SystemExit(command(configmod.load()))


def cmd_wizard(args):
    from .wizard import Wizard

    cfg = configmod.load()
    alive.up()
    choice = Wizard(cfg, why=alive.last_why(clear=False)).serve()
    alive.last_why()
    print(f"panel set to {choice}")


def _pidfile():
    base = os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir()
    return os.path.join(base, f"ghostink-{os.getuid()}.pid")


def cmd_refresh(args):
    """Ask a running ghostink for a full refresh (bind this to a key)."""
    try:
        with open(_pidfile()) as fh:
            os.kill(int(fh.read().strip()), signal.SIGUSR1)
    except (OSError, ValueError):
        sys.exit("ghostink doesn't seem to be running")


class TerminalBackend:
    """A login shell (or any X program) on a hidden Xvfb screen."""

    def __init__(self, cfg, size, stop):
        self.cfg, self.size, self.stop_event = cfg, size, stop
        self.fbdir = tempfile.mkdtemp(prefix="ghostink-fb-")
        self.xvfb = self.source = self.session = None

    def start(self):
        from .xserver import FrameSource, FullscreenWM, Session, start_xvfb
        self.xvfb, fbpath = start_xvfb(self.cfg.display, self.size, self.fbdir)
        self.source = FrameSource(fbpath)
        FullscreenWM(self.cfg.display, self.size, self.stop_event).start()
        self.session = Session(self.cfg, self.stop_event)
        self.session.start()
        return self.source

    def attach(self, mirror):
        if self.cfg.keyboard:
            from .inputbridge import InputBridge
            InputBridge(self.cfg.display, self.stop_event, on_refresh=mirror.request_full).start()

    def alive(self):
        return self.xvfb is not None and self.xvfb.poll() is None

    def stop(self):
        if self.session:
            self.session.terminate()
        if self.source:
            self.source.close()
        if self.xvfb:
            self.xvfb.terminate()
            try:
                self.xvfb.wait(5)
            except Exception:  # noqa: BLE001
                self.xvfb.kill()
        shutil.rmtree(self.fbdir, ignore_errors=True)


class DesktopBackend:
    """The Pi's own desktop on a headless labwc screen, read through wayvnc.
    Keyboards and mice go straight to the desktop, so there's no input bridge."""

    def __init__(self, cfg, size, stop):
        from .desktop import Desktop
        self.desktop = Desktop(cfg, size)

    def start(self):
        return self.desktop.start()

    def attach(self, mirror):
        pass

    def alive(self):
        return self.desktop.alive()

    def stop(self):
        self.desktop.stop()


class ShellBackend:
    """The ghostpios shell: draws its own 1-bit frames, reads keyboards itself."""

    def __init__(self, cfg, size, stop, panel=None, plain=False):
        from .shell.ui import Shell
        self.cfg = cfg
        self.cfg2 = cfg.second()
        self.panel2 = self.mirror2 = self.thread2 = None
        self.stop2 = threading.Event()
        size2 = None
        if self.cfg2:
            self.panel2 = make_panel(self.cfg2, slot=1)
            self.rotate2 = rotation_for(self.cfg2, self.panel2)
            size2 = logical_size(self.panel2.native_size, self.rotate2)
            log.info("second panel: %s, %dx%d, CE%d, %s of the main one (%s)", self.panel2.label, *size2,
                     self.cfg2.cs, cfg.screen2_side, cfg.screen2)
        self.size2 = size2
        self.shell = Shell(cfg, size, version=__version__, panel_label=panel.label if panel else "", size2=size2, plain=plain)

    def start(self):
        from .mirror import Mirror
        from .shell.ui import ShellSource
        self.shell.start(boot_reel=bool(getattr(self.cfg, "boot_reel", True)))
        if self.panel2:
            self.mirror2 = Mirror(ShellSource(self.shell, 1), self.panel2, self.rotate2, self.cfg2)
            self.shell.mirror2 = self.mirror2
            self.thread2 = threading.Thread(target=self.mirror2.run, args=(self.stop2,), name="panel2", daemon=True)
            self.thread2.start()
        return ShellSource(self.shell)

    def attach(self, mirror):
        from . import glide
        mirror.glide = glide.fit(mirror.panel)
        self.shell.mirror = mirror
        self.shell.dirty()

    def alive(self):
        return self.shell.alive()

    def beat(self):
        """When the shell last went round its loop."""
        return self.shell.beat

    def stop(self):
        self.shell.stop()
        if not self.panel2:
            return
        from .mirror import guarded
        from .shell.ui import rest_card
        self.stop2.set()
        if self.thread2:
            self.thread2.join(timeout=20)
        try:
            if self.cfg.exit_card:
                card = rest_card(self.size2, second=True)
                guarded(self.panel2.show_full, image_to_buffer(card, self.panel2, self.rotate2), timeout=30)
            guarded(self.panel2.sleep, timeout=10)
        except Exception as exc:  # noqa: BLE001
            log.warning("second panel: %s", exc)

    def exit_card(self, size):
        from .shell.ui import rest_card
        return rest_card(size, battery=self.shell.exit_reason == "battery", sprites=self.shell.sprites)


def _setup(cfg, why=""):
    """The setup page, until somebody's picked a panel. The configuration as it is afterwards."""
    from .wizard import Wizard
    alive.up()                                              # there's nothing on the panel, but this is as it should be
    Wizard(cfg, why=why).serve()
    return settle(configmod.load(), last_panel())


def _plain(cfg):
    """Nothing but the panel, and a home folder that's never been lived in."""
    keep = ("panel", "rotate", "cs", "rst_pin", "dc_pin", "busy_pin", "pwr_pin", "mouse_speed", "mock_dir", "mock_size", "timezone")
    fresh = configmod.Config(**{k: getattr(cfg, k) for k in keep}, inbox="off", sources=list(cfg.sources))
    home = tempfile.mkdtemp(prefix="ghostink-plain-")
    os.environ.update(HOME=home, XDG_CONFIG_HOME=os.path.join(home, ".config"))
    os.chdir(home)
    return fresh


def _watch(backend, mirror, stop, cfg, mode):
    """Keep an eye on things. A start's a good one once there's been a picture up for a while. If there never is, or the
    shell stops going round, it's better to start again than to sit there: say why, and let systemd do it."""
    began, settled = time.monotonic(), False

    def give_up(status, text):
        import faulthandler
        log.error("%s", text)
        faulthandler.dump_traceback()                        # what everything was doing, for the journal
        alive.why(text)
        logging.shutdown()
        os._exit(status)
    while not stop.wait(1):
        now = time.monotonic()
        if not backend.alive():
            log.error("the %s session ended; stopping", mode)
            stop.set()
        elif mirror.done[1] is None:
            if now - began > NO_PICTURE_S:
                give_up(5, "There was never a picture to show.")
        elif not settled and now - mirror.done[1] >= 0 and now - began > SETTLED_S:
            settled = True
            alive.good()
            remember_panel(cfg)
        if hasattr(backend, "beat") and now - backend.beat() > FROZEN_S:
            give_up(4, "The shell froze, so it had to start again.")


def cmd_run(args, mode=None):
    from . import mirror as mirrormod
    from .mirror import Mirror, guarded

    cfg = settle(configmod.load(), last_panel())
    mode = mode or cfg.mode
    if not cfg.panel:
        said = [str(p) for p in cfg.problems if p.text.startswith("panel ")]
        cfg = _setup(cfg, said[0] if said else "")
    worked = last_panel()                                     # (a plain start can't see this once it's moved out)
    plain = bool(getattr(args, "plain", False))
    if plain:
        cfg = _plain(cfg)
        mode = "shell"
    cfg.mode = mode

    def stuck():
        alive.why(f"The panel stopped answering ({cfg.panel}). A loose wire, or it's another panel.")
        if worked.get("panel") != cfg.panel and last_panel().get("panel") != cfg.panel:      # it never has: ask which one it is
            alive.next_time("setup")
    mirrormod.on_stuck = stuck

    panel = make_panel(cfg)
    rotate = rotation_for(cfg, panel)
    size = logical_size(panel.native_size, rotate)
    log.info("ghostink %s (%s mode%s): %s, screen %dx%d, rotate %d (config: %s)", __version__, mode, ", plain" if plain else "",
             panel.label, size[0], size[1], rotate, ", ".join(cfg.sources) or "defaults")

    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, lambda *_: stop.set())

    if mode == "shell":
        backend = ShellBackend(cfg, size, stop, panel, plain=plain)
    else:
        backend = (DesktopBackend if mode == "desktop" else TerminalBackend)(cfg, size, stop)
    mirror = None
    try:
        source = backend.start()
        mirror = Mirror(source, panel, rotate, cfg)
        signal.signal(signal.SIGUSR1, lambda *_: mirror.request_full())
        with open(_pidfile(), "w") as fh:
            fh.write(str(os.getpid()))
        backend.attach(mirror)
        threading.Thread(target=_watch, args=(backend, mirror, stop, cfg, mode), name="watch", daemon=True).start()

        mirror.run(stop)
        log.info("stopping (%d full, %d partial refreshes)", mirror.stats["full"], mirror.stats["partial"])
        if mirror.done[1] is not None and backend.alive():     # told to stop, with a picture up: nothing wrong with that
            alive.up()
    finally:
        stop.set()
        backend.stop()
        if cfg.exit_card:
            try:
                card = backend.exit_card(size) if hasattr(backend, "exit_card") else exit_card(size)
                guarded(panel.show_full, image_to_buffer(card, panel, rotate), timeout=30)
            except Exception as exc:  # noqa: BLE001
                log.warning("could not draw exit card: %s", exc)
        try:
            guarded(panel.sleep, timeout=10)
        except Exception:  # noqa: BLE001
            pass
        try:
            os.remove(_pidfile())
        except OSError:
            pass
        if plain:
            shutil.rmtree(os.environ["HOME"], ignore_errors=True)


def main(argv=None):
    p = argparse.ArgumentParser(prog="ghostink", description="A Linux session on a wired-up e-paper panel.")
    p.add_argument("-v", "--verbose", action="store_true", help="log every refresh")
    p.add_argument("--version", action="version", version=f"ghostink {__version__}")
    sub = p.add_subparsers(dest="cmd")
    r = sub.add_parser("run", help="run the appliance (default; mode from config)")
    r.add_argument("--plain", action="store_true", help="with none of your settings or saves (they're left alone)")
    sub.add_parser("desktop", help="run the Pi desktop on the panel")
    sub.add_parser("terminal", help="run a shell on the panel")
    sub.add_parser("shell", help="run the ghostpios e-paper desktop")
    sub.add_parser("refresh", help="ask the running ghostink for a full refresh")
    sub.add_parser("firstboot", help="(root) ask for the Pi's account on the panel")
    sub.add_parser("safe", help="safe mode: say what went wrong, and offer some ways out")
    sub.add_parser("selftest", help="try this copy out on a pretend panel (the installer does, before trusting it)")
    u = sub.add_parser("update", help="fetch the newest version and install it")
    u.add_argument("--check", action="store_true", help="only look")
    u.add_argument("--back", action="store_true", help="go back to the version before")
    u.add_argument("--again", action="store_true", help="install it even if it's the one you have")
    u.add_argument("--main", action="store_true", help="whatever's on GitHub, released or not")
    sub.add_parser("wizard", help="pick the panel from a web page")
    sub.add_parser("panels", help="list supported panels")
    t = sub.add_parser("testcard", help="draw the test card")
    t.add_argument("--panel")
    t.add_argument("--second", action="store_true", help="the second panel's wiring (CE1 and its own pins)")
    t.add_argument("--rotate", default=None)
    s = sub.add_parser("show", help="show an image file")
    s.add_argument("image")
    s.add_argument("--no-dither", action="store_true")
    args = p.parse_args(argv)

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(name)s: %(message)s", stream=sys.stdout)
    if args.cmd in (None, "run", "desktop", "terminal", "shell", "firstboot", "safe", "wizard"):
        # Under lightdm there's no journal to read, so keep a small log file too.
        from logging.handlers import RotatingFileHandler

        class LogFile(RotatingFileHandler):
            def handleError(self, record):
                """The card's full, most likely. The journal has it too, and doesn't need telling every time."""
        try:
            logdir = os.path.expanduser("~/.cache/ghostink")
            os.makedirs(logdir, exist_ok=True)
            fh = LogFile(os.path.join(logdir, "ghostink.log"), maxBytes=256_000, backupCount=1)
            fh.setFormatter(logging.Formatter("%(asctime)s %(name)s: %(message)s"))
            logging.getLogger().addHandler(fh)
        except OSError:
            pass
        _elbow_room()
    does = {"run": cmd_run, None: cmd_run, "wizard": cmd_wizard, "panels": cmd_panels, "safe": cmd_safe,
            "testcard": cmd_testcard, "show": cmd_show, "refresh": cmd_refresh, "update": cmd_update, "selftest": cmd_selftest,
            "desktop": lambda a: cmd_run(a, mode="desktop"),
            "terminal": lambda a: cmd_run(a, mode="terminal"),
            "shell": lambda a: cmd_run(a, mode="shell"),
            "firstboot": cmd_firstboot}
    if args.cmd not in (None, "run", "desktop", "terminal", "shell", "firstboot", "safe"):
        does[args.cmd](args)
        return
    try:
        does[args.cmd](args)
    except KeyboardInterrupt:
        raise
    except SystemExit as exc:
        if exc.code not in (0, None):
            alive.why(exc.code if isinstance(exc.code, str) else f"It stopped with status {exc.code}.")
        raise
    except BaseException as exc:  # noqa: BLE001  into the log, and somewhere safe mode can find it
        log.exception("ghostink fell over")
        alive.why(alive.explain(exc))
        logging.shutdown()
        sys.exit(1)


if __name__ == "__main__":
    main()
