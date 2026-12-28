"""ghostink command line.

  ghostink run                 the appliance: wizard if needed, then terminal or desktop (config `mode`)
  ghostink desktop             the Pi desktop on the panel
  ghostink terminal            a shell on the panel
  ghostink shell               the ghostpios e-paper desktop
  ghostink refresh             full refresh of a running ghostink (bind it to a key)
  ghostink wizard              re-run panel setup (stop the service first)
  ghostink panels              list supported panels
  ghostink testcard --panel X  draw the test card on panel X
  ghostink show IMAGE          put an image file on the configured panel
"""

import argparse
import logging
import shutil
import signal
import sys
import tempfile
import threading

from . import __version__
from . import config as configmod
from .cards import exit_card, test_card
from .panels import catalog, image_to_buffer, logical_size, make_panel, rotation_for

log = logging.getLogger("ghostink")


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


def cmd_wizard(args):
    from .wizard import Wizard

    cfg = configmod.load()
    choice = Wizard(cfg).serve()
    print(f"panel set to {choice}")


def _pidfile():
    import os
    base = os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir()
    return os.path.join(base, f"ghostink-{os.getuid()}.pid")


def cmd_refresh(args):
    """Ask a running ghostink for a full refresh (bind this to a key)."""
    import os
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

    def __init__(self, cfg, size, stop, panel=None):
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
        self.shell = Shell(cfg, size, version=__version__, panel_label=panel.label if panel else "", size2=size2)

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


def cmd_run(args, mode=None):
    import os
    from .mirror import Mirror, guarded

    cfg = configmod.load()
    mode = mode or cfg.mode
    if not cfg.panel:
        from .wizard import Wizard
        Wizard(cfg).serve()
        cfg = configmod.load()
    cfg.mode = mode

    panel = make_panel(cfg)
    rotate = rotation_for(cfg, panel)
    size = logical_size(panel.native_size, rotate)
    log.info("ghostink %s (%s mode): %s, screen %dx%d, rotate %d (config: %s)", __version__, mode,
             panel.label, size[0], size[1], rotate, ", ".join(cfg.sources) or "defaults")

    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, lambda *_: stop.set())

    if mode == "shell":
        backend = ShellBackend(cfg, size, stop, panel)
    else:
        backend = (DesktopBackend if mode == "desktop" else TerminalBackend)(cfg, size, stop)
    try:
        source = backend.start()
        mirror = Mirror(source, panel, rotate, cfg)
        signal.signal(signal.SIGUSR1, lambda *_: mirror.request_full())
        with open(_pidfile(), "w") as fh:
            fh.write(str(os.getpid()))
        backend.attach(mirror)

        def watchdog():
            while not stop.wait(1):
                if not backend.alive():
                    log.error("the %s session ended; stopping", mode)
                    stop.set()
        threading.Thread(target=watchdog, daemon=True).start()

        mirror.run(stop)
        log.info("stopping (%d full, %d partial refreshes)", mirror.stats["full"], mirror.stats["partial"])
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


def main(argv=None):
    p = argparse.ArgumentParser(prog="ghostink", description="A Linux session on a wired-up e-paper panel.")
    p.add_argument("-v", "--verbose", action="store_true", help="log every refresh")
    p.add_argument("--version", action="version", version=f"ghostink {__version__}")
    sub = p.add_subparsers(dest="cmd")
    sub.add_parser("run", help="run the appliance (default; mode from config)")
    sub.add_parser("desktop", help="run the Pi desktop on the panel")
    sub.add_parser("terminal", help="run a shell on the panel")
    sub.add_parser("shell", help="run the ghostpios e-paper desktop")
    sub.add_parser("refresh", help="ask the running ghostink for a full refresh")
    sub.add_parser("firstboot", help="(root) ask for the Pi's account on the panel")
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
    if args.cmd in (None, "run", "desktop", "terminal", "shell", "firstboot"):
        # Under lightdm there's no journal to read, so keep a small log file too.
        import os
        from logging.handlers import RotatingFileHandler
        try:
            logdir = os.path.expanduser("~/.cache/ghostink")
            os.makedirs(logdir, exist_ok=True)
            fh = RotatingFileHandler(os.path.join(logdir, "ghostink.log"), maxBytes=256_000, backupCount=1)
            fh.setFormatter(logging.Formatter("%(asctime)s %(name)s: %(message)s"))
            logging.getLogger().addHandler(fh)
        except OSError:
            pass
    {"run": cmd_run, None: cmd_run, "wizard": cmd_wizard, "panels": cmd_panels,
     "testcard": cmd_testcard, "show": cmd_show, "refresh": cmd_refresh,
     "desktop": lambda a: cmd_run(a, mode="desktop"),
     "terminal": lambda a: cmd_run(a, mode="terminal"),
     "shell": lambda a: cmd_run(a, mode="shell"),
     "firstboot": cmd_firstboot}[args.cmd](args)


if __name__ == "__main__":
    main()
