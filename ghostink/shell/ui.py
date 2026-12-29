"""The ghostpios shell: a desktop made for e-paper.

It draws whole 1-bit frames itself and hands them to the same Mirror the
other modes use, so the partial/full/sleep rules stay in one place.

Keys
  F1 / Super / Menu   ghost menu            alt+1-9   switch app
  ctrl+alt+T / N / F  terminal, notes, files  alt+0     home
  ctrl+alt+A          apps                    alt+W     close app
  ctrl+alt+R          exorcise (full refresh) alt+S     split view, alt+arrows to move focus
  ctrl+alt+S          sleep the panel         ctrl+alt+- and =, Enter  zoom a program, or give it the lot
  alt+M               two panels: move the app to the other screen (the reader: open as a book)

Mouse
  click an icon, tab, menu item or [x]; right-click outside a window: ghost menu.
  In lists, click once to pick and again to open. Everything inside a window
  (GUI programs included) gets the mouse as is.
"""

import json
import logging
import os
import queue
import signal
import socket
import threading
import time

import numpy as np
from PIL import Image, ImageDraw

from . import gfx
from .apps import APP_TYPES, NotesApp, ReaderApp, TerminalApp
from .gfx import (B, CURSOR, F12, F12B, F14B, HEART_S, HEART_S_EMPTY, ICONS, MENU_S, MINI_GHOST,
                  WIFI_S, Wt, ghost_pose, sprite)
from . import afterhours, clock, deck, kana, launcher, mend, pocket, town
from .pet import Pet, Sprites, draw_ghost
from .keys import DeviceEvent, Keyboard, MotionEvent, MouseEvent
from .. import alive, bluez, rights
from ..update import RESTART_FLAG
from ..textfile import read_json, write_text
from ..senses import Senses
from .sysinfo import SysInfo

log = logging.getLogger("ghostink.shell")

BAR, STRIP = 16, 14
DOCK = 17                               # under an app: what's open, and what the keys do
# The desktop's icons: the Ghostie OS set where it has one, the originals otherwise.
HOME_ART = {"terminal": "terminal", "notes": "doc", "files": "folder", "settings": "gear", "ghostie": "ghost2",
            "web": "search"}
HOME_ICONS = [("terminal", "Terminal"), ("notes", "Notes"), ("files", "Files"), ("reader", "Reader"),
              ("apps", "Apps"), ("settings", "Settings"), ("web", "Web"), ("ghostie", "Ghostie")]
LAUNCHER = HOME_ICONS + launcher.EXTRAS + [("bluetooth", "Bluetooth")]
HOME_STYLES = ("launcher", "town", "icons")
MENU = [("About ghostpios", "", "about"), None,
        ("Terminal", "ctrl+alt+T", "open:terminal"), ("Notes", "ctrl+alt+N", "open:notes"),
        ("Files", "ctrl+alt+F", "open:files"), ("Reader", "", "open:reader"), ("Web", "ctrl+alt+W", "open:web"),
        ("Apps", "ctrl+alt+A", "open:apps"), ("Bluetooth", "", "open:bluetooth"), ("Settings", "", "open:settings"), ("Stats", "", "open:stats"), None,
        ("Exorcise screen", "ctrl+alt+R", "exorcise"), ("Sleep panel", "ctrl+alt+S", "sleep"), None,
        ("Change home", "", "home-style"), ("Restart", "", "restart"), ("Shut down", "", "poweroff")]
MENU_ROWS = [i for i, m in enumerate(MENU) if m]
SLEEPY_AFTER_S = 40
EXORCISE_S = 1.6
CARD_FULL = 50_000_000                 # bytes left, when it's time to say so


class Shell:
    def __init__(self, cfg, size, version="", panel_label="", size2=None, plain=False):
        self.cfg = cfg
        self.plain = plain             # started without your settings and saves (safe mode offers that)
        self.beat = time.monotonic()   # when the loop last went round
        self.began = time.time()
        self.leaving = False           # on the way out, to be started again
        self._moans = {}               # what's gone wrong lately, so that it's only logged now and then
        self._bad_homes = {}           # home screens that wouldn't draw, and when to give them another chance
        self._home_wanted = None       # the one you'd have, if it weren't one of those
        self._broken = {}              # apps that couldn't draw themselves just now, and why
        self.waiting = []              # alerts for once the boot reel's done with, one after another
        self._card = None              # what's the matter with the card, if anything: full | read-only
        self.W, self.H = size
        self.TOP, self.BOTTOM = BAR + 2, self.H - STRIP
        self.version, self.panel_label = version, panel_label
        self.lock = threading.Lock()
        self.img = Image.new("1", size, Wt)
        self.frame_no = 0
        self.bg = gfx.starfield(size)
        self.info = SysInfo()
        self.keyboard = Keyboard()
        self.mirror = None
        self.apps, self.active, self.other = [], 0, None
        self.view, self.split, self.focus = "home", False, 0
        self.menu, self.menu_sel = False, MENU_ROWS[0]
        self.home_sel = 0
        self.confirm = None
        self.toast, self.toast_until = None, 0
        self.notice = None             # a Ghostie OS alert panel: (kind, title, lines, button, until, what the button does)
        self.exorcise_until = 0
        self.last_input = time.monotonic()
        self.sleepy = False
        self.playing = False, False
        self.full, self.peek = None, False       # the program that's got the whole panel, and whether you're after the bars
        self.minute = None
        self.frozen = False            # panel asleep on request: draw nothing until a key
        self._freeze_after_render = False
        self._dirty = threading.Event()
        self.stop_event = threading.Event()
        self.thread = None
        # mouse
        self.px, self.py = self.W / 2, self.H / 2
        self.pointer_on = False
        self.pointed = [True, True]    # does each screen's latest frame want the pointer on top? (see ShellSource)
        self.moused = [0.0, 0.0]       # when the mouse last did anything on each
        self._over = None              # the app under the pointer
        self.mouse_speed = float(getattr(cfg, "mouse_speed", 0.6) or 0.6)
        self.drag = None               # (app, content box) that got the button press
        self.hits = {}                 # clickable areas from the last render
        self.inputs = {}               # name -> what, for About
        self.tooth, self._tooth_at = None, 0.0      # (Bluetooth's on, how many things are connected), for the top bar
        # second panel
        self.second = size2 is not None
        self.W2, self.H2 = size2 or (0, 0)
        self.img2 = Image.new("1", size2 or (1, 1), Wt)
        self.frame_no2 = 0
        self.bg2 = gfx.starfield(size2, seed=7) if size2 else None
        self.mirror2 = None
        self.s2_app = None             # the app shown on screen 2 (None: status)
        self.spread_app = None         # a reader open as a two-page book
        self.screen_focus = 0          # 0 main, 1 screen 2
        self.status_only = str(getattr(cfg, "screen2", "monitor")).lower() == "status"
        self.side = "left" if str(getattr(cfg, "screen2_side", "right")).lower() == "left" else "right"
        self.pscreen = 0               # which screen the pointer is on
        self.hits2 = {}
        # pocket mode: battery and buttons
        self.battery = pocket.BatteryWatch(self, cfg)
        self.buttons = pocket.Buttons(self.keyboard, str(getattr(cfg, "buttons", "") or ""),
                                      taken=self._panel_pins(cfg))
        self.exit_reason = None
        # Ghostie
        self.pet = Pet()
        self.sprites = Sprites(str(getattr(cfg, "pet_sprites", "") or "") or None)
        self.ghost_frame = 0            # Ghostie's animation steps on once a minute, and when you play
        from .timer import Timers
        self.timers = Timers()
        from .clock import Clock
        self.clock = Clock(cfg, say=self.say)
        from ..club import earn
        earn.set_notify(lambda lines: self.say(lines, 10))   # Dead Air: cards found around the OS
        self.inbox = None               # Send to Ghostie, started with the shell
        self._ghost_shown = None
        # The three home styles remember their own selection.
        self.town = town.Town()
        self.town_sel = town.FIRST
        style = str(getattr(cfg, "home", "launcher")).lower()
        self.home_style = style if style in HOME_STYLES else "launcher"
        self.launch_sel = 0
        self._home_art = None
        # GPS, motion and air; gestures arrive in the same queue as keys
        self.senses = Senses(cfg, on_gesture=lambda g: self.keyboard.events.put(MotionEvent(g)))
        self.turned = False             # held upside down: the picture's turned to match
        self._face_slept = False
        self._tracked = 0.0
        # GhostPiOS After Hours: the boot reel, and the scenes when nobody's about
        self.reel = None
        self.clean_next = False                 # the next frame deserves a full refresh
        self.scenes = afterhours.Scenes(cfg, size)

    # -- lifecycle ------------------------------------------------------------
    @staticmethod
    def _panel_pins(cfg):
        """GPIOs the panels (and SPI / I2C) use, which buttons mustn't take."""
        pins = {2, 3, 8, 9, 10, 11}
        for name, default in (("rst_pin", 17), ("dc_pin", 25), ("busy_pin", 24), ("pwr_pin", 18)):
            v = getattr(cfg, name, -1)
            pins.add(default if v is None or v < 0 else v)
        if getattr(cfg, "panel2", ""):
            pins |= {7, cfg.rst2, cfg.dc2, cfg.busy2, cfg.pwr2}
        return pins

    def start(self, keyboard=True, pocket_mode=None, boot_reel=False):
        real = keyboard if pocket_mode is None else pocket_mode
        if boot_reel:
            self.reel = afterhours.BootReel((self.W, self.H), panel_done=self._panel_done)
        # None of these is worth staying dark for: whichever won't start, the rest carry on without it.
        self._get_going("the clock", self.clock.start)
        if str(getattr(self.cfg, "inbox", "on")).lower() not in ("off", "no", "0", "false"):
            self._get_going("Send to Ghostie", self._open_inbox)
        missed = self._get_going("Ghostie", self.pet.wake)
        if missed:
            self.say(missed, 120)
        self._get_going("the news", self._what_happened)
        self.render()
        if keyboard:
            self._get_going("the keyboard", self.keyboard.start)
        if real or self.senses.demo:
            self._get_going("the sensors", self.senses.start)
        if real:
            self._get_going("the battery watch", self.battery.start)
            self._get_going("the buttons", self.buttons.start)
        self.beat = time.monotonic()
        self.thread = threading.Thread(target=self._run, name="shell", daemon=True)
        self.thread.start()

    def _get_going(self, what, start):
        try:
            return start()
        except Exception as exc:  # noqa: BLE001
            self._moan(f"{what} couldn't start", exc)
            return None

    def _open_inbox(self):
        from .inbox import Inbox
        inbox = Inbox(int(getattr(self.cfg, "inbox_port", 8475) or 8475))
        inbox.start()                                # OSError if the port's taken
        self.inbox = inbox

    def _moan(self, what, exc):
        """Something went wrong that we can live with. In the log, but not over and over. True the first time."""
        key = what, type(exc).__name__, str(exc)[:80]
        now = time.monotonic()
        if now - self._moans.get(key, -1e9) < 600:
            return False
        if len(self._moans) > 200:
            self._moans.clear()
        self._moans[key] = now
        log.error("%s", what, exc_info=exc)
        return True

    def _what_happened(self):
        """What you ought to know about before you start: an update that was undone, a fall, settings that made no sense."""
        undone, fell = alive.went_back(), alive.last_why()
        kept = os.path.expanduser("~/.local/share/ghostink/running.json")
        was = read_json(kept, {})
        if undone and undone[2] != was.get("undone"):
            self.waiting.append(("failure", f"{undone[0]} didn't start",
                                 [f"So it's back to {self.version}.", *gfx.wrap(undone[1], 210)[:2]], 86400, "OK", None))
        elif fell:
            self.waiting.append(("failure", "I fell over", [*gfx.wrap(fell, 210)[:2], "Up again now."], 86400, "OK", None))
        if self.plain:
            self.waiting.append(("info", "A plain start", ["None of your settings or", "saves are in use. They're safe.", "Restart to have them back."], 86400, "OK", None))
        wrong = list(getattr(self.cfg, "problems", []))
        said = [f"{p.text}: {p.why}" for p in wrong]
        if said == was.get("problems"):                               # you've heard. They're still in About
            wrong = []
        if len(wrong) == 1:
            p = wrong[0]
            self.waiting.append(("warning", p.where + (f", line {p.line}" if p.line else ""), [p.text[:36], *gfx.wrap(p.why, 210)[:2]], 86400, "OK", None))
        elif wrong:
            self.waiting.append(("warning", "ghostink.txt", [f"{len(wrong)} things in it don't", "make sense, so I've left", "them as they were."], 86400, "SHOW ME",
                                 lambda: self.open_app("checkup")))
        if was.get("version") not in (None, self.version) or (not was and self.pet.known):
            self.say([f"This is {self.version} now."] + (["What's new is in Apps,", "Update ghostpios."] if self.version else []), 25)
        now = {"version": self.version, "undone": undone[2] if undone else was.get("undone"), "problems": said}
        if now != was and not self.plain:
            try:
                write_text(kept, json.dumps(now) + "\n")
            except OSError as exc:
                log.info("couldn't keep %s: %s", kept, exc)

    def stop(self):
        self.stop_event.set()
        self.keyboard.stop.set()
        self.battery.stop()
        self.buttons.stop()
        self.senses.stop()
        if self.inbox is not None:
            self.inbox.stop()
        for app in self.apps:
            app.close()

    def alive(self):
        return self.thread is not None and self.thread.is_alive()

    def dirty(self):
        self._dirty.set()

    def _run(self):
        while not self.stop_event.is_set():
            self.beat = time.monotonic()
            try:
                ev = self.keyboard.events.get(timeout=0.05 if self.reel is not None or any(self.playing) else 0.25)
            except queue.Empty:
                ev = None
            while ev is not None:
                if isinstance(ev, (DeviceEvent, MotionEvent)):
                    try:
                        (self.on_device if isinstance(ev, DeviceEvent) else self.on_motion)(ev)
                    except Exception as exc:  # noqa: BLE001
                        self._moan("device event", exc)
                    try:
                        ev = self.keyboard.events.get_nowait()
                    except queue.Empty:
                        ev = None
                    continue
                if self.frozen and not (isinstance(ev, MouseEvent) and ev.kind == "up"):
                    # first key, click or nudge wakes everything up
                    self.frozen, self.toast = False, None
                    self.last_input = time.monotonic()
                    self.dirty()
                    try:
                        ev = self.keyboard.events.get_nowait()
                    except queue.Empty:
                        ev = None
                    continue
                try:
                    if isinstance(ev, MouseEvent):
                        self.handle_mouse(ev)
                    else:
                        self.handle(ev)
                except Exception as exc:  # noqa: BLE001  an app bug must not take the shell down
                    if self._moan("input handling failed", exc) and getattr(ev, "kind", "key") in ("key", "down"):
                        self.say(["That didn't work:", type(exc).__name__, "(it's in the log)"], 6)
                try:
                    ev = self.keyboard.events.get_nowait()
                except queue.Empty:
                    ev = None
            if self.frozen:
                continue
            try:
                self._tick()
            except Exception as exc:  # noqa: BLE001
                self._moan("tick failed", exc)
            if self._dirty.is_set():
                self._dirty.clear()
                try:
                    self.render()
                except Exception as exc:  # noqa: BLE001
                    self._moan("render failed", exc)
                if self._freeze_after_render:
                    self._freeze_after_render = False
                    self.frozen = True
                    for m in self._mirrors():
                        m.request_sleep()
                if self.scenes.showing and self.mirror is not None:
                    self.mirror.rest_after(self.frame_no)     # the panel sleeps once the scene's up

    def _tick(self):
        now = time.monotonic()
        if self.reel is not None and self.reel.tick(now):
            if self.reel.finished:
                self._end_reel()
            self.dirty()
        if self.scenes.showing:
            if self.scenes.tick(now):
                self.dirty()
        elif (self.reel is None and not self.frozen and not self.notice and not self.confirm
              and not self.exorcise_until and not any(self._ask(a, "keeps_awake", False) for a in self._visible())
              and self.scenes.due(now, self.last_input)):
            self.scenes.begin(now)
            self.pointer_on = False
            self.dirty()
        minute = time.strftime("%Y%m%d%H%M")
        if minute != self.minute:
            self.minute = minute
            self.ghost_frame += 1
            self._get_going("the Pi's readings", self.info.update)
            self._get_going("the card", self._mind_the_card)
            self._get_going("the weather", self._look_outside)
            self._get_going("the clock", self.clock.poll)
            if self.timers.items:
                self.dirty()                    # the bottom bar's countdown
            self._get_going("Ghostie", lambda: self.pet.advance(active_minutes=1 if now - self.last_input < 60 else 0))
            if self.view == "home" or self.second:
                self.dirty()
        if now - self._tooth_at >= 5:
            self._get_going("Bluetooth", self.check_tooth)
        if now - self._tracked >= 1:
            self._tracked = now
            self._get_going("the track", self._follow)
        if self.toast and now > self.toast_until:
            self.toast = None
            self.dirty()
        if self.notice and now > self.notice[4]:
            self.notice = None
            self.dirty()
        if self.waiting and self.notice is None and self.reel is None and not self.scenes.showing:
            kind, title, lines, seconds, button, then = self.waiting.pop(0)
            self.alert(kind, title, lines, seconds, button, then)
        self._get_going("the timers", self._ring)
        if self.inbox is not None:
            self._get_going("Send to Ghostie", self._post)
        if self.exorcise_until and now > self.exorcise_until:
            self.exorcise_until = 0
            self.say(self.pet.exorcised(), 30)
            self.render()
            for m in self._mirrors():
                m.request_full()
        if not self.sleepy and now - self.last_input > SLEEPY_AFTER_S and self.view == "home":
            self.sleepy = True
            self.dirty()
        if self.view == "home" or self.second:
            face = self._ghost_mood()
            if face != self._ghost_shown:          # e.g. the shock of an exorcism wearing off
                self._ghost_shown = face
                self.dirty()
        shown = self._visible() + ([self.s2_app] if self._s2_live() else [])
        for app in shown:
            try:
                if app.tick(now):
                    self.dirty()
            except Exception as exc:  # noqa: BLE001  one app's trouble must not stop the shell
                self._moan(f"{app.title} tick failed", exc)
        for app in [a for a in self.apps if a.finished]:
            self._remove(app)
        self._watch_films()
        if not self.leaving and not any(a.kind == "update-ghostpios" for a in self.apps) and self._asked_to_restart():
            log.info("ghostpios was updated; restarting to load it")
            self.start_again()

    def _asked_to_restart(self):
        """Has an update (or anything else) left word that we should start again? It counts once, even if it can't be
        cleared away: whoever's here next came after it."""
        try:
            when = os.stat(RESTART_FLAG).st_mtime
            if when < self.began:
                return False
            os.remove(RESTART_FLAG)
        except FileNotFoundError:
            return False
        except OSError:                                             # root left it. We've seen it, and that'll do
            pass
        return True

    def _mind_the_card(self):
        """Say something while there's still something to be done about it. Once, until it's better."""
        if self.info.read_only:
            now = "read-only"
        elif self.info.room is not None and self.info.room < (CARD_FULL * 2 if self._card == "full" else CARD_FULL):
            now = "full"
        else:
            now = None
        was, self._card = self._card, now
        if now == was:
            return
        if now == "read-only":
            self.waiting.append(("failure", "Nothing's being saved", ["The card's gone read-only.", "They do that when they're worn", "out. Copy it while you can."], 86400, "OK", None))
        elif now == "full":
            self.waiting.append(("warning", "The card's full", [f"{self.info.room // 1_000_000} MB left. What you make", "from here on might not be", "saved. Delete something big."], 86400, "OK", None))

    def _look_outside(self):
        from .tides import Service
        Service.shared(self.cfg).maybe_refresh()

    def _follow(self):
        from .navigator import Track
        if Track.shared().poll(self.senses.gps):
            self.dirty()

    def _ring(self):
        for t in self.timers.due():
            from .timer import fire
            fire(self, t)

    def _post(self):
        """Whatever's come in from your phone."""
        for item in self.inbox.take_fresh():
            what = {"link": "A link", "file": "A file", "text": "A note"}.get(item.get("kind"), "Something")
            first = (item.get("text", "").splitlines() or [""])[0]
            self.say([f"{what} from your phone:", first[:26], "Apps > Send to Ghostie"], 30)
        if self.inbox.take_alarm():
            self.say(["Somebody's guessing at", "Send to Ghostie's code.", "I've stopped listening."], 60)

    def check_tooth(self):
        """Look at Bluetooth again, for the top bar."""
        self._tooth_at = time.monotonic()
        tooth = bluez.tooth()
        if tooth != self.tooth:
            self.tooth = tooth
            self.dirty()

    # -- After Hours ------------------------------------------------------------
    def _panel_done(self):
        """(shell frame number, when) of the main panel's last finished refresh."""
        return self.mirror.done if self.mirror is not None else None

    def _end_reel(self):
        self.reel = None
        self.last_input = time.monotonic()
        self.clean_next = True                  # off the boot art cleanly, onto the shell
        self.dirty()

    def _end_scenes(self):
        self.scenes.end()
        self.last_input = time.monotonic()
        self.sleepy = False                     # you're back: so is Ghostie
        if self.mirror is not None:
            self.mirror.rest_after(None)
        self.clean_next = True
        self.dirty()

    def _wake(self, ev=None):
        """Input that only ends the boot reel or the idle scenes. True if it was used up."""
        if self.reel is None and not self.scenes.showing:
            return False
        if isinstance(ev, MouseEvent) and ev.kind == "up":
            return True                         # the end of the click that woke us
        if self.reel is not None:
            self._end_reel()
        else:
            self._end_scenes()
        return True

    # -- actions ----------------------------------------------------------------
    def _mirrors(self):
        return [m for m in (self.mirror, self.mirror2) if m]

    def _s2_live(self):
        return self.second and self.s2_app is not None and self.s2_app in self.apps

    def _spread_live(self):
        return (self.second and self.spread_app is not None and self.view == "apps" and self.apps
                and self.apps[self.active] is self.spread_app)

    def _focused_app(self):
        if self.screen_focus == 1 and self._s2_live():
            return self.s2_app
        targets = self._visible()
        if not targets:
            return None
        return targets[1] if (self.split and self.focus == 1 and len(targets) > 1) else targets[0]

    def _main_fallback(self):
        """Keep the main screen on an app that isn't on screen 2 (or go home)."""
        if self.view == "apps" and self.apps and self.apps[self.active] is self.s2_app:
            for i, a in enumerate(self.apps):
                if a is not self.s2_app:
                    self.active = i
                    return
            self.view = "home"

    def move_to_other(self):
        """alt+M: send the focused app to the other screen; the reader becomes a book."""
        if not self.second:
            self.say(["Only one screen.", "Add panel2 in", "ghostink.txt."], 8)
            return
        if self.status_only:
            self.say(["Screen 2 is status", "only. Set screen2", "= monitor to share."], 8)
            return
        app = self._focused_app()
        if app is None:
            return
        if hasattr(app, "draw_book_page") and self.screen_focus == 0:
            on = self.spread_app is not app
            if on and not app.can_spread():
                what = "a book" if app.kind == "reader" else "a page"
                self.say([f"Open {what} first,", "then alt+M opens", "it across both."], 6)
                return
            self.spread_app = app if on else None
            app.spread = on
            if on and self.s2_app is app:
                self.s2_app = None
            self.dirty()
            return
        if self.screen_focus == 1:              # back to the main screen
            self.s2_app = None
            self.active, self.view, self.screen_focus = self.apps.index(app), "apps", 0
        else:
            if self.spread_app is app:
                self.spread_app, app.spread = None, False
            self.s2_app = app
            self.split = False
            self._main_fallback()
            self.screen_focus = 1
        self.dirty()

    def _focus_slots(self):
        slots = [("main", 0)] + ([("main", 1)] if self.split and len(self._visible()) == 2 else [])
        if self._s2_live():
            slots = slots + [("s2", 0)] if self.side == "right" else [("s2", 0)] + slots
        return slots

    def _move_focus(self, step):
        slots = self._focus_slots()
        cur = ("s2", 0) if (self.screen_focus == 1 and self._s2_live()) else ("main", self.focus)
        i = slots.index(cur) if cur in slots else 0
        kind, n = slots[max(0, min(len(slots) - 1, i + step))]
        self.screen_focus = 1 if kind == "s2" else 0
        if kind == "main":
            self.focus = n
        self.dirty()

    def on_device(self, ev):
        pointer = "mouse" in ev.what or "touch" in ev.what
        if ev.kind == "added":
            self.inputs[ev.name] = ev.what
            if pointer:
                self.pointer_on = True
                self.px, self.py = self.W / 2, self.H / 2
                self.say(["Mouse found:", ev.name[:22], "Hello, little cursor."], 10 if not self.mouse_only() else 5)
            elif "controller" in ev.what:
                self.say(["Controller found:", ev.name[:22], "It works everywhere."], 8)
            elif "keyboard" in ev.what and len(self.inputs) > 1 and not self.toast:
                self.say(["Keyboard found:", ev.name[:22]], 6)
        else:
            self.inputs.pop(ev.name, None)
            if pointer:
                self.pointer_on = False
                self.say(["Mouse unplugged.", ev.name[:22]], 6)
        self.dirty()

    def on_motion(self, ev):
        """A gesture from the accelerometer (see senses/motion.py)."""
        g = ev.name
        if g == "flip":
            self.turned = self.senses.motion.flipped
            self.clean_next = True
            self.dirty()
            return
        if g == "lift":
            if self.frozen and self._face_slept:
                self.frozen, self.toast, self._face_slept = False, None, False
            elif self.scenes.showing:
                self._end_scenes()
            elif self.frozen:
                return                          # put to sleep by hand: it stays asleep until a key
            self.last_input = time.monotonic()
            self.sleepy = False
            self.dirty()
            return
        if self.frozen:
            return
        if self._wake():
            return
        self.last_input = time.monotonic()
        app = None if self.view == "home" or self.menu or self.confirm else self._focused_app()
        if app is not None and hasattr(app, "motion") and app.motion(g):
            self.dirty()
        elif g == "shake" and not self.exorcise_until:
            self.exorcise()
        elif g == "facedown":
            self._face_slept = True
            self.say(["Face down.", "I'll keep quiet.", "Pick me up."], seconds=3600)
            self._freeze_after_render = True
        elif g.startswith("tilt") and self.view == "home" and not self.menu:
            if self._town_live():
                self.town_sel = town.move(self.town_sel, g[5:], town.fits((self.W, self.H)))
                self.dirty()
            elif self.home_style == "launcher":
                self._move_launcher(g[5:])

    def _town_live(self):
        return self.home_style == "town"

    def _move_launcher(self, key):
        self.launch_sel = launcher.move(self.launch_sel, key, launcher.capacity(self.BOTTOM - self.TOP), len(LAUNCHER))
        self.dirty()

    def say(self, lines, seconds=20):
        self.toast, self.toast_until = lines[:3], time.monotonic() + seconds
        self.dirty()

    def alert(self, kind, title, lines, seconds=30, button="OK", then=None):
        """A system alert (warning, failure, error, info) over whatever is on screen.
        Any key or click puts it away. Enter, or a click on the button, does `then` as well."""
        self.notice = (kind, title, list(lines)[:3], button, time.monotonic() + seconds, then)
        if self.scenes.showing:
            self._end_scenes()                  # an alarm has to be seen
        self.dirty()

    def _answer(self, yes):
        """Put the alert away, and do what its button says if that's what was wanted."""
        then, self.notice = self.notice[5], None
        self.dirty()
        if yes and then is not None:
            then()

    def open_app(self, kind, **kw):
        for i, app in enumerate(self.apps):
            if app.kind == kind and not kw:
                self._switch(i)
                return app
        return self._add(kind, lambda: APP_TYPES[kind](self, **kw))

    def _add(self, label, make):
        if len(self.apps) >= 9:
            self.say(["Nine apps open.", "Close one with", "alt+W first."])
            return None
        try:
            app = make()
        except Exception as exc:  # noqa: BLE001
            log.exception("could not open %s", label)
            if mend.saves(label):
                self.alert("error", f"{label[:18]} won't open", [*gfx.wrap(alive.explain(exc), 210)[:2], "It may be something it saved."], 600,
                           "START AFRESH", lambda: self._afresh(label))
            else:
                self.say([f"{label[:16]} won't open:", str(exc)[:24], "(see the log)"])
            return None
        self.apps.append(app)
        if self.second and self.screen_focus == 1 and not self.status_only:
            self.s2_app = app                   # opened from screen 2: it lives there
            self.dirty()
        else:
            self._switch(len(self.apps) - 1)
        return app

    def _afresh(self, kind):
        """Offer to put an app's saves to one side. The shell starts again after, since it may be holding on to them itself."""
        def do():
            try:
                kept = mend.set_aside(kind)
            except OSError as exc:
                self.alert("error", "That didn't work", [exc.strerror or str(exc)])
                return
            log.info("set aside: %s", ", ".join(kept))
            self.start_again()
        self.confirm = (f"Start {kind} afresh?", do, ["YES: its old save stays,", "with .old on the end.", "Anywhere else: leave it."])
        self.dirty()

    def start_again(self):
        """Stop, and have systemd start the shell again. (Not the Pi: that's the menu's Restart.)"""
        self.leaving = True
        self.cfg.exit_card = False              # straight back, no resting card
        os.kill(os.getpid(), signal.SIGTERM)

    @staticmethod
    def _short(label):
        return label.split(" (")[0].lower()[:14]

    def toggle_sharp(self):
        """ctrl+alt+D: a program's window in dots, sharp, or some of each."""
        app = self._focused_app()
        if app is None or not hasattr(app, "next_look"):
            self.say(["ctrl+alt+D sharpens", "program windows", "(Chromium & co)."], 5)
            return
        look = app.next_look()
        self.say({"sharp": ["Sharp: crisp text.", "Photos go blotchy.", "ctrl+alt+D: both"], "dots": ["Dots: smooth photos,", "fuzzier text.", "ctrl+alt+D: sharp"],
                  "both": ["Both: crisp text,", "pictures in dots.", "ctrl+alt+D: dots"]}[look], 5)

    # -- more room for a program ----------------------------------------------------------
    def zoom(self, steps):
        """ctrl+alt+- and =: more of a program, smaller, or less of it, bigger."""
        app = self._focused_app()
        if app is None or not self._ask(app, "zooms", False):
            self.say(["ctrl+alt+- and = zoom", "program windows", "(Chromium & co)."], 5)
        elif not app.zoom_by(steps):
            self.say(["That's as far out", "as it goes."] if steps > 0 else ["That's life size."], 3)
        elif self._full_live() and not self.peek:                       # (if the bars are showing, it says so up there)
            self.say([f"{app.zoom}%"], 1.5)
        self.dirty()

    def toggle_full(self):
        """ctrl+alt+Enter: a program gets the whole panel, and nobody else's bars. And back."""
        app = self._focused_app()
        if self._full_live():
            self.full.bars(True)
            self.full = None
        elif app is None or not self._ask(app, "zooms", False) or app is self.s2_app:
            self.say(["ctrl+alt+Enter gives a", "program (Chromium", "& co) the whole panel."], 5)
        else:
            self.split, self.full, self.peek = False, app, False
            self.active = self.apps.index(app)
            app.bars(False)
            self.say(["To get the bars back:", "ctrl+alt+Enter, or push", "the mouse up top."], 5)
        self.dirty()

    def _full_live(self):
        """Is there a program with the whole panel to itself just now?"""
        seen = self._visible()
        return self.full is not None and len(seen) == 1 and seen[0] is self.full and self.full not in self._broken

    def _watch_films(self):
        """Is there a video on, on either screen? (Found out here, because the panel's thread wants to know, and what's open
        is only ours to look at.)"""
        self.playing = tuple(any(self._ask(a, "playing", False) for a in up)
                             for up in (self._visible(), [self.s2_app] if self._s2_live() else []))

    def _barless(self):
        return self._full_live() and not self.peek and not self.menu

    def open_command(self, label, argv, ident):
        """A text-mode program (raspi-config, nmtui...) in a terminal window."""
        for i, app in enumerate(self.apps):
            if app.kind == ident:
                self._switch(i)
                return app
        return self._add(label, lambda: TerminalApp(self, command=argv, title=self._short(label), kind=ident))

    def open_window(self, label, argv, ident):
        """A GUI program, on its own invisible X screen, shown in a window."""
        from .xapp import XApp
        for i, app in enumerate(self.apps):
            if getattr(app, "ident", None) == ident:
                self._switch(i)
                return app
        return self._add(label, lambda: XApp(self, argv, title=self._short(label), ident=ident))

    def content_size(self):
        """Inside of a full-width window, where a GUI program's screen goes
        (on screen 2 if that's where it's opening)."""
        if self.second and self.screen_focus == 1 and not self.status_only:
            return (self.W2 - 24, self.H2 - BAR - 39)
        x0, y0, x1, y1 = deck.inside(self._screen_box())
        return x1 - x0, y1 - y0

    def buttons_only(self):
        """GPIO buttons and no keyboard: up and down have to reach everything on their own."""
        return bool(getattr(self.cfg, "buttons", "")) and not any("keyboard" in v for v in self.inputs.values())

    def mouse_only(self):
        """Something to click with and nothing to type on: what they need next is a keyboard."""
        what = " ".join(self.inputs.values())
        return ("mouse" in what or "touch" in what) and "keyboard" not in what and not getattr(self.cfg, "buttons", "")

    def roomy(self, app):
        """Has this app the main panel to itself, and is it big enough for the full instruments?"""
        return self.W >= 360 and self.H >= 270 and not self.split and app is not self.s2_app

    def _screen_box(self):
        """Everything between the top bar and the dock: one app's screen."""
        return 0, BAR + 1, self.W - 1, self.H - DOCK - 1

    def open_reader(self, path):
        for i, app in enumerate(self.apps):
            if app.kind == "reader":
                self.apps[i].close()
                self.apps[i] = ReaderApp(self, path)
                self._switch(i)
                return
        self.open_app("reader", path=path)

    def _switch(self, i):
        if self.second and self.apps[i] is self.s2_app:
            self.screen_focus = 1
            self.dirty()
            return
        self.screen_focus = 0
        if i != self.active:
            self.other = self.active if self.active < len(self.apps) else None
        self.active, self.view, self.focus = i, "apps", 0
        self.dirty()

    def _remove(self, app):
        if app not in self.apps:
            return
        idx = self.apps.index(app)
        cur = self.apps[self.active] if self.active < len(self.apps) else None
        self.apps.pop(idx)
        self._broken.pop(app, None)
        try:
            app.close()
        except Exception:  # noqa: BLE001
            log.exception("closing %s", app.title)
        cb = getattr(app, "on_finish", None)
        if cb:
            try:
                cb()
            except Exception:  # noqa: BLE001
                log.exception("after %s", app.title)
        if self.drag and self.drag[0] is app:
            self.drag = None
        if app is self.s2_app:
            self.s2_app, self.screen_focus = None, 0
        if app is self.spread_app:
            self.spread_app = None
        if app is self.full:
            self.full = None
        self.split, self.focus, self.other = False, 0, None
        if not self.apps:
            self.view, self.active = "home", 0
        elif cur is not None and cur in self.apps:
            self.active = self.apps.index(cur)
        else:
            self.active = min(max(0, idx - 1), len(self.apps) - 1)
        self._main_fallback()
        self.dirty()

    def close_active(self):
        app = self._focused_app()
        if app is None and self.apps:
            app = self.apps[min(self.active, len(self.apps) - 1)]
        if app is not None:
            self._remove(app)

    def exorcise(self):
        self.exorcise_until = time.monotonic() + EXORCISE_S
        self.menu = False
        self.dirty()

    @staticmethod
    def _ask(app, name, otherwise):
        """Something an app says about itself. It might get that wrong, and that shouldn't be our problem."""
        try:
            return getattr(app, name, otherwise)
        except Exception:  # noqa: BLE001
            return otherwise

    def _next_home(self):
        return HOME_STYLES[(HOME_STYLES.index(self.home_style) + 1) % len(HOME_STYLES)]

    def quick_pointer(self):
        """Does the pointer keep up with your hand (glide.py)? None if this panel can't."""
        if getattr(self.mirror, "glide", None) is None:
            return None
        return str(getattr(self.cfg, "pointer", "quick")).lower() != "plain"

    def switch_pointer(self):
        self.cfg.pointer = "plain" if self.quick_pointer() else "quick"
        self._keep(pointer=self.cfg.pointer)
        self.dirty()

    @staticmethod
    def _keep(**settings):
        """Remember a setting."""
        from .. import config as configmod
        try:
            configmod.save_state(settings)
        except OSError as exc:
            log.info("couldn't keep %s: %s", settings, exc)

    def run_action(self, action):
        self.menu = False
        if action.startswith("open:"):
            self.open_app(action[5:])
        elif action == "about":
            mice = [n for n, w in self.inputs.items() if "mouse" in w or "touch" in w]
            wrong = len(getattr(self.cfg, "problems", []))
            self.alert("info", f"ghostpios {self.version}".strip(),
                       [f"ip {self.info.ip or 'offline'}",
                        ("mouse: " + mice[0])[:28] if mice else "mouse: none found",
                        f"ghostink.txt: {wrong} to put right" if wrong else
                        f"keyboards: {sum('keyboard' in w for w in self.inputs.values())}"], 30,
                       button="SHOW ME" if wrong else "UPDATES", then=lambda: self.open_app("checkup" if wrong else "updates"))
        elif action == "exorcise":
            self.exorcise()
        elif action == "home-style":
            self.home_style, self._home_wanted = self._next_home(), None
            self._bad_homes.clear()
            self._keep(home=self.home_style)
            self.go_home()
        elif action == "sleep":
            self.say(["Panel's asleep.", "The picture stays.", "Press any key."], seconds=3600)
            self._freeze_after_render = True
        elif action in ("restart", "poweroff"):
            verb = "Restart" if action == "restart" else "Shut down"
            self.confirm = (f"{verb} the Pi?", lambda: self._power("reboot" if action == "restart" else "poweroff"))
        self.dirty()

    def battery_shutdown(self):
        """Called by the battery watch: power off cleanly while there's still charge."""
        if self.exit_reason == "battery":
            return
        self.exit_reason = "battery"
        self.alert("failure", "Power failure", ["Battery's empty.", "Going dark before", "I fade for good..."],
                   60, button=None)

        def later():
            time.sleep(4)
            self._power("poweroff")
        threading.Thread(target=later, daemon=True).start()

    def _draw_battery(self, d, x_right, y, small=False, ink=B):
        """Battery icon and percent, right-aligned at x_right. Returns its left edge."""
        r = self.battery.reading
        if r is None:
            return x_right
        x = x_right - 16
        d.rectangle([x, y + 2, x + 13, y + 9], outline=ink)
        d.rectangle([x + 14, y + 4, x + 15, y + 7], fill=ink)
        cells = round(4 * r.percent / 100)
        for i in range(cells):                   # four cells, like the Ghostie OS gauge
            d.rectangle([x + 2 + i * 3, y + 4, x + 3 + i * 3, y + 7], fill=ink)
        text = ("+" if r.charging else "") + f"{round(r.percent)}%"
        d.text((x - 3, y), text, font=F12, fill=ink, anchor="ra")
        return x - 3 - int(d.textlength(text, font=F12))

    def _power(self, what):
        def go():
            if not rights.power(what):
                self.alert("error", "It won't let me", ["Open the terminal and", f"type: sudo {what}", "It'll ask for your password."])
        threading.Thread(target=go, daemon=True).start()

    def _visible(self):
        if self.view != "apps" or not self.apps or self.apps[self.active] is self.s2_app:
            return []
        out = [self.apps[self.active]]
        if self.split and self.other is not None and self.other < len(self.apps) and self.other != self.active:
            out.append(self.apps[self.other])
        return out

    # -- keys -------------------------------------------------------------------
    def handle(self, ev):
        if self._wake(ev):
            return
        self.last_input = time.monotonic()
        if self.sleepy:
            self.sleepy = False
            self.dirty()
        if self.pointer_on and not self.drag:       # typing hides the pointer
            self.pointer_on = False
            self.dirty()
        app = self._focused_app()
        if app is not None and app not in self._broken and self._ask(app, "grabs", False):
            if app.key(ev):
                self.dirty()
            return
        c = ev.combo()
        if self.notice and not self.confirm:
            self._answer(ev.name == "enter")
            return
        if self.confirm:
            if ev.name == "enter":
                action = self.confirm[1]
                self.confirm = None
                action()
            elif ev.name == "esc":
                self.confirm = None
            self.dirty()
            return
        shortcuts = {"ctrl+alt+r": self.exorcise, "ctrl+alt+s": lambda: self.run_action("sleep"),
                     "ctrl+alt+t": lambda: self.open_app("terminal"), "ctrl+alt+n": lambda: self.open_app("notes"),
                     "ctrl+alt+f": lambda: self.open_app("files"), "ctrl+alt+a": lambda: self.open_app("apps"),
                     "ctrl+alt+w": lambda: self.open_app("web"), "ctrl+alt+d": self.toggle_sharp,
                     "ctrl+alt+h": self.go_home, "alt+0": self.go_home, "ctrl+alt+enter": self.toggle_full,
                     "ctrl+alt+-": lambda: self.zoom(1), "ctrl+alt+=": lambda: self.zoom(-1), "ctrl+alt+shift+=": lambda: self.zoom(-1)}
        if c in shortcuts:
            shortcuts[c]()
            self.dirty()
            return
        if ev.name in ("f1", "super", "menu") and not ev.ctrl and not ev.alt:
            self.menu = not self.menu
            self.menu_sel = MENU_ROWS[0]
            self.dirty()
            return
        if self.menu:
            self._menu_key(ev)
            return
        if ev.alt and not ev.ctrl:
            if ev.name in "123456789" and len(ev.name) == 1:
                i = int(ev.name) - 1
                if i < len(self.apps):
                    self._switch(i)
                return
            if ev.name == "w":
                self.close_active()
                return
            if ev.name == "m":
                self.move_to_other()
                return
            if ev.name in ("left", "right") and self.second and self._s2_live():
                left = ev.name == "left"
                self._move_focus(-1 if left else 1)
                return
            if ev.name == "s" and len(self.apps) > 1:
                self.split = not self.split
                if self.split and (self.other is None or self.other == self.active):
                    self.other = (self.active + 1) % len(self.apps)
                self.focus = 0
                self.dirty()
                return
            if ev.name in ("left", "right") and self.split:
                self.focus = 0 if ev.name == "left" else 1
                self.dirty()
                return
            if ev.name == "tab" and self.apps:
                self._switch((self.active + 1) % len(self.apps))
                return
        if self.view == "home" and not (self.screen_focus == 1 and self._s2_live()):
            self._home_key(ev)
            return
        target = self._focused_app()
        if target in self._broken and ev.name == "enter" and mend.saves(target.kind):
            self._afresh(target.kind)
            return
        if target is not None:
            if ev.name == "esc" and not ev.ctrl and not ev.alt and target is self.spread_app:
                self.spread_app, target.spread = None, False      # close the book, keep reading
                self.dirty()
                return
            if ev.name == "esc" and not ev.ctrl and not ev.alt and (target in self._broken or self._ask(target, "esc_closes", True)):
                self.toast = None
                self._remove(target)               # back: close it, like a phone
                return
            if target.key(ev):
                self.dirty()

    # -- mouse ------------------------------------------------------------------
    @staticmethod
    def _inside(box, x, y):
        return box[0] <= x <= box[2] and box[1] <= y <= box[3]

    def _pane_at(self, x, y, screen=0):
        for pane in (self.hits2 if screen == 1 else self.hits).get("panes", []):
            if self._inside(pane["box"], x, y):
                return pane
        return None

    def handle_mouse(self, ev):
        if self._wake(ev):
            return
        now = time.monotonic()
        self.last_input = now
        if self.sleepy:
            self.sleepy = False
            self.dirty()
        if ev.kind in ("move", "abs"):
            was, screen, sel = self.pointer(self.pscreen), self.pscreen, self.menu_sel
            if ev.kind == "move":
                self._move_pointer(ev.dx * self.mouse_speed, ev.dy * self.mouse_speed)
            else:
                self.pscreen = 0
                if ev.dx >= 0:
                    self.px = max(0, min(self.W - 1, (1 - ev.dx if self.turned else ev.dx) * self.W))
                if ev.dy >= 0:
                    self.py = max(0, min(self.H - 1, (1 - ev.dy if self.turned else ev.dy) * self.H))
            self.pointer_on = True
            if self.pscreen == 0 and self._full_live() and self.peek != (self.py < (2 * BAR + 8 if self.peek else 2)):
                self.peek = not self.peek                         # up at the very top: that's where the bars are kept
                self.dirty()
            if self.menu and self.pscreen == 0:
                for box, i in self.hits.get("menu_items", []):
                    if self._inside(box, self.px, self.py):
                        self.menu_sel = i
                        break
            # The pointer itself goes on top of the frame when the panel wants it, so moving it isn't a reason to draw
            # another. Something lighting up underneath is.
            x, y = int(self.px), int(self.py)
            app, over = None, self._over
            if self.drag:
                app, cb = self.drag
            else:
                pane = self._pane_at(x, y, self.pscreen)
                if pane and self._inside(pane["content"], x, y):
                    app, cb = pane["app"], pane["content"]
                self._over = app
            if (app is not None and app.mouse("move", x - cb[0], y - cb[1])) or self._over is not over or self.menu_sel != sel:
                self.dirty()
            if screen != self.pscreen:
                self._mousing(screen)
            if self.pointer(self.pscreen) != was:             # a mouse that can't sit still isn't always going anywhere
                self._mousing(self.pscreen)
            return
        x, y = int(self.px), int(self.py)
        self.pointer_on = True
        self._mousing(self.pscreen)
        if ev.kind == "wheel":
            if self.menu:
                pos = MENU_ROWS.index(self.menu_sel)
                self.menu_sel = MENU_ROWS[(pos - ev.steps) % len(MENU_ROWS)]
                self.dirty()
                return
            if self.view == "home" and self.home_style == "launcher" and self.pscreen == 0:
                self.launch_sel = (self.launch_sel - ev.steps) % len(LAUNCHER)
                self.dirty()
                return
            if self._spread_live():
                self.spread_app.wheel(ev.steps, x, y)
                self.dirty()
                return
            pane = self._pane_at(x, y, self.pscreen)
            if pane and not self.menu:
                cb = pane["content"]
                if pane["app"].wheel(ev.steps, x - cb[0], y - cb[1]):
                    self.dirty()
            return
        if ev.kind == "up":
            if self.drag:
                app, cb = self.drag
                self.drag = None
                if app.mouse("up", x - cb[0], y - cb[1], ev.button):
                    self.dirty()
            return
        if self.pscreen == 1:
            self._click2(x, y, ev.button)
        else:
            self._click(x, y, ev.button)
        self.dirty()

    def pointer(self, screen=0):
        """Where the pointer's tip is, if it's on this screen and there's anything to point at."""
        if not self.pointer_on or self.pscreen != screen or not self.pointed[screen]:
            return None
        return int(self.px), int(self.py)

    def _mousing(self, screen):
        """The mouse did something: the panel shouldn't dawdle."""
        self.moused[screen] = time.monotonic()
        mirror = self.mirror2 if screen else self.mirror
        if mirror is not None:
            mirror.poke()

    def _move_pointer(self, dx, dy):
        sizes = {0: (self.W, self.H), 1: (self.W2, self.H2)}
        W, H = sizes[self.pscreen]
        nx, ny = self.px + dx, self.py + dy
        if self.second:
            # Screen 2 sits to the right of the main panel (or the left, screen2_side).
            right_of = {0: 1, 1: None} if self.side == "right" else {0: None, 1: 0}
            left_of = {0: None, 1: 0} if self.side == "right" else {0: 1, 1: None}
            to = right_of[self.pscreen] if nx > W - 1 else left_of[self.pscreen] if nx < 0 else None
            if to is not None:
                W2, H2 = sizes[to]
                self.px = min(W2 - 1, nx - W) if nx > W - 1 else max(0, W2 + nx)
                self.py = max(0, min(H2 - 1, ny * H2 / H))
                self.pscreen = to
                return
        self.px = max(0, min(W - 1, nx))
        self.py = max(0, min(H - 1, ny))

    def _spread_turn(self, screen, button):
        """In a book, the panel on the right turns forward, the one on the left goes back."""
        right = (screen == 1) == (self.side == "right")
        fwd = right if button == "left" else not right
        self.spread_app._turn(1 if fwd else -1)

    def _click2(self, x, y, button):
        """A click on the second panel."""
        if self.exorcise_until:
            return
        if self.menu or self.confirm:
            self.menu, self.confirm = False, None
            return
        if self._spread_live():
            self._spread_turn(1, button)
            return
        pane = self._pane_at(x, y, 1)
        if pane is None:
            return
        self.screen_focus = 1
        if self._inside(pane["close"], x, y) and button == "left":
            self._remove(pane["app"])
            return
        if self._inside(pane["min"], x, y) and button == "left":
            self.screen_focus = 0
            self.go_home()
            return
        cb = pane["content"]
        if self._inside(cb, x, y):
            self.drag = (pane["app"], cb)
            pane["app"].mouse("down", x - cb[0], y - cb[1], button)

    def _click(self, x, y, button):
        if self.exorcise_until:
            return
        self.screen_focus = 0                   # clicking the main panel puts you there
        if self.notice and not self.confirm:
            self._answer(button == "left" and self._inside(self.hits.get("notice", (0, 0, -1, -1)), x, y))
            return
        if self.confirm:
            box = self.hits.get("confirm")
            if button == "left" and box and self._inside(box, x, y):
                action = self.confirm[1]
                self.confirm = None
                action()
            else:
                self.confirm = None
            return
        if self.menu:
            for box, i in self.hits.get("menu_pages", []):
                if self._inside(box, x, y):
                    self.menu_sel = i
                    return
            for box, i in self.hits.get("menu_items", []):
                if self._inside(box, x, y):
                    self.run_action(MENU[i][2])
                    return
            self.menu = False
            return
        for box, act in self.hits.get("zoom", []):
            if self._inside(box, x, y):
                if button == "left":
                    act()
                return
        if self._barless():                      # there's nothing up there but the program
            self.drag = (self.full, (0, 0, self.W, self.H))
            self.full.mouse("down", x, y, button)
            return
        if y < BAR and (x < 20 or self._inside(self.hits.get("menu_btn", (0, 0, -1, -1)), x, y)):
            self.menu, self.menu_sel = True, MENU_ROWS[0]
            return
        if y < BAR and button == "left":
            if self._inside(self.hits.get("close", (0, 0, -1, -1)), x, y):
                self.close_active()
                return
            if self._inside(self.hits.get("min", (0, 0, -1, -1)), x, y):
                self.go_home()                  # [_]: tuck it away, back to the desktop
                return
        if y < BAR and self._inside(self.hits.get("clock", (0, 0, -1, -1)), x, y):
            self.open_app("clock")
            return
        if y < BAR and self._inside(self.hits.get("tooth", (0, 0, -1, -1)), x, y):
            self.open_app("bluetooth")
            return
        if y < BAR and self._inside(self.hits.get("hearts", (0, 0, -1, -1)), x, y):
            self.open_app("ghostie")
            return
        if y < BAR and x < self.W // 2:          # the title: back to home
            self.go_home()
            return
        if self.view == "home" or not self.apps:
            if self.home_style == "launcher":
                self._click_launcher(x, y, button)
                return
            for box, i in self.hits.get("icons", []):
                if self._inside(box, x, y):
                    if self._town_live():
                        self.town_sel = i
                    else:
                        self.home_sel = i
                    if button == "left":
                        self.open_app(town.KINDS[i] if self._town_live() else HOME_ICONS[i][0])
                    return
            if button == "right":
                self.menu, self.menu_sel = True, MENU_ROWS[0]
            return
        for box, i in self.hits.get("tabs", []):
            if self._inside(box, x, y):
                self._switch(i)
                return
        if self._spread_live():
            self._spread_turn(0, button)
            return
        pane = self._pane_at(x, y)
        if pane is None:
            if button == "right":
                self.menu, self.menu_sel = True, MENU_ROWS[0]
            return
        self.screen_focus = 0
        if self.split:
            self.focus = pane["slot"]
        if self._inside(pane["close"], x, y) and button == "left":
            self._remove(pane["app"])
            return
        if self._inside(pane["min"], x, y) and button == "left":
            self.go_home()
            return
        cb = pane["content"]
        if pane["app"] in self._broken:
            self._broken_click(pane["app"], x, y, button)
        elif self._inside(cb, x, y):
            self.drag = (pane["app"], cb)
            pane["app"].mouse("down", x - cb[0], y - cb[1], button)
        elif button == "right":
            self.menu, self.menu_sel = True, MENU_ROWS[0]

    def _click_launcher(self, x, y, button):
        if button == "right":
            self.menu, self.menu_sel = True, MENU_ROWS[0]
            return
        if button != "left":
            return
        if "message" in self.hits and self._inside(self.hits["message"], x, y):
            if self.toast:
                self.toast = None
            else:
                self.open_app("ghostie")
            return
        if "open" in self.hits and self._inside(self.hits["open"], x, y):
            self.open_app("bluetooth" if self.mouse_only() else LAUNCHER[self.launch_sel][0])
            return
        for box, key in self.hits.get("launcher_pages", []):
            if self._inside(box, x, y):
                self._move_launcher(key)
                return
        for box, i in self.hits.get("icons", []):
            if self._inside(box, x, y):
                self.launch_sel = i
                self.open_app(LAUNCHER[i][0])
                return

    def go_home(self):
        self.view, self.menu, self.screen_focus = "home", False, 0
        self.dirty()

    def _menu_key(self, ev):
        pos = MENU_ROWS.index(self.menu_sel)
        if ev.name == "up":
            self.menu_sel = MENU_ROWS[(pos - 1) % len(MENU_ROWS)]
        elif ev.name == "down":
            self.menu_sel = MENU_ROWS[(pos + 1) % len(MENU_ROWS)]
        elif ev.name == "enter":
            self.run_action(MENU[self.menu_sel][2])
        elif ev.name == "esc":
            self.menu = False
        self.dirty()

    def _home_key(self, ev):
        if self.home_style == "launcher":
            if ev.name in ("left", "right", "up", "down"):
                self._move_launcher(ev.name)
            elif ev.name == "enter":
                self.open_app(LAUNCHER[self.launch_sel][0])
            elif ev.name == "esc":
                self.toast = None
                self.dirty()
            return
        if self._town_live():
            if ev.name in ("left", "right", "up", "down"):
                self.town_sel = town.move(self.town_sel, ev.name, town.fits((self.W, self.H)))
            elif ev.name == "enter":
                self.open_app(town.KINDS[self.town_sel])
            elif ev.name == "esc":
                self.toast = None
            else:
                return
            self.dirty()
            return
        n = len(HOME_ICONS)
        moves = {"left": -1, "right": 1, "up": -2, "down": 2}
        if ev.name in moves:
            self.home_sel = (self.home_sel + moves[ev.name]) % n
        elif ev.name == "enter":
            self.open_app(HOME_ICONS[self.home_sel][0])
        elif ev.name == "esc":
            self.toast = None
        else:
            return
        self.dirty()

    # -- drawing ---------------------------------------------------------------
    def _at_home(self):
        return self.view == "home" or not self._visible()

    def render(self):
        if self.reel is not None or self.scenes.showing:
            art = (self.reel or self.scenes).image().copy()
            with self.lock:
                self.img = art
                self.frame_no += 1
                n = self.frame_no
                self.pointed[0] = False
            if self.reel is not None:
                self.reel.drawn(n, time.monotonic())
            if self.second:
                self._render2()
            self._show()
            return
        img = Image.new("1", (self.W, self.H), Wt)
        d = ImageDraw.Draw(img)
        self.hits = {}
        if self.exorcise_until:
            self._draw_exorcise(img, d)
        elif self._spread_live() and not self.menu and not self.confirm:
            self.spread_app.draw_book_page(img, d, (self.W, self.H), 0 if self.side == "right" else 1,
                                           "left" if self.side == "right" else "right", (self.W2, self.H2))
            if self.toast:
                gfx.dialogue(img, d, (self.W - 216, self.H - 72, self.W - 10, self.H - 16), "GHOSTIE", self.toast)
        else:
            img.paste(self.bg, (0, 0))
            if self._at_home():
                self._home(img, d)
            else:
                self._draw_apps(img, d)
            if not self._barless() and not self._part("the top bar", lambda: self._draw_menubar(img, d)):
                self._bare_bar(img, d)
            if self._full_live() and self.peek and not self.menu:
                self._part("the zoom", lambda: self._draw_strip(d))
            if self._at_home():
                self._part("the footer", lambda: self._draw_hud(img, d))
            if self.menu:
                self._draw_menu(img, d)
            if self.notice and not self.confirm:
                kind, title, lines, button, *_ = self.notice
                self.hits["notice"] = self._draw_alert(img, d, kind, title, lines, button)
            if self.confirm:
                lines = self.confirm[2] if len(self.confirm) > 2 else ["Enter or YES: do it.", "Esc or a click", "elsewhere: don't."]
                self.hits["confirm"] = self._draw_alert(img, d, "warning", self.confirm[0], lines, "YES")
        with self.lock:
            self.img = img
            self.frame_no += 1
            self.pointed[0] = not self.exorcise_until
            if self.clean_next and self.mirror is not None:      # only now: any sooner and the panel would
                self.mirror.request_full()                       # flash the old picture again
            self.clean_next = False
        if self.second:
            self._render2()
        self._show()

    # One part of the screen that can't be drawn isn't worth losing the rest of it for. Whatever it was, there's
    # still something there to click on.
    def _part(self, what, draw):
        try:
            draw()
            return True
        except Exception as exc:  # noqa: BLE001
            self._moan(f"couldn't draw {what}", exc)
            return False

    def _home(self, img, d):
        """Your home screen. If that won't draw, one of the others, and if none of them will, a plain list."""
        want = self._home_wanted or self.home_style
        for style in [want] + [s for s in HOME_STYLES if s != want]:
            if time.monotonic() < self._bad_homes.get(style, 0):
                continue
            self.home_style, self._home_wanted = style, None if style == want else want
            if self._part(f"the home screen ({style})", lambda: self._draw_home(img, d)):
                return
            self._bad_homes[style] = time.monotonic() + 120
            self.hits = {}
            d.rectangle((0, self.TOP - 1, self.W, self.H), fill=Wt)
        self.home_style, self._home_wanted = "launcher", want
        cols = 2 if self.W < 360 else 3
        rows = (len(LAUNCHER) + cols - 1) // cols
        wide, tall = (self.W - 8) // cols, min(22, (self.BOTTOM - self.TOP - 18) // rows)
        d.text((6, self.TOP + 1), gfx.fit_text(d, "The home screen's broken. These still work:", F12, self.W - 12), font=F12, fill=B)
        self.hits["icons"] = []
        for i, (_, name) in enumerate(LAUNCHER):
            x, y = 4 + (i % cols) * wide, self.TOP + 17 + (i // cols) * tall
            box = (x, y, x + wide - 4, y + tall - 3)
            on = i == self.launch_sel
            d.rectangle(box, fill=B if on else Wt, outline=B)
            d.text((x + 5, (box[1] + box[3]) // 2), gfx.fit_text(d, name, F12, wide - 12), font=F12, fill=Wt if on else B, anchor="lm")
            self.hits["icons"].append((box, i))

    def _bare_bar(self, img, d):
        """A top bar that can hardly go wrong: the menu, and an app's [x]."""
        d.rectangle([0, 0, self.W - 1, BAR - 2], fill=B)
        d.text((24, 1), "GHOSTPIOS", font=F12B, fill=Wt)
        shut = not self._at_home() and not self.menu
        d.text((self.W - 4, 1), "[x]" if shut else "MENU", font=F12B, fill=Wt, anchor="ra")
        self.hits["close" if shut else "menu_btn"] = (self.W - 34, 0, self.W, BAR)

    def _show_app(self, img, d, app, box, focused, framed=True):
        """An app in its box. If it can't draw itself there's a page that says so, and it can still be closed."""
        try:
            content = deck.show(img, d, app, box, focused, framed=framed)
            self._broken.pop(app, None)
            return content
        except Exception as exc:  # noqa: BLE001
            self._moan(f"{app.kind} couldn't draw itself", exc)
            self._broken[app] = exc
        x0, y0, x1, y1 = box
        d.rectangle(box, fill=Wt)
        d.rectangle((x0 + 4, y0 + 5, x1 - 4, y0 + 21), fill=B)
        d.text((x0 + 10, y0 + 7), gfx.fit_text(d, f"{app.kind.upper()} CAN'T SHOW ITSELF", F12B, x1 - x0 - 20), font=F12B, fill=Wt)
        y = y0 + 27
        old = bool(mend.saves(app.kind))
        for para in (alive.explain(self._broken[app]), "Everything else is fine. Close it (Esc, or the [x] at the top) and open it again.",
                     "If it does this every time, it may be something it saved." if old else ""):
            for t in gfx.wrap(para, x1 - x0 - 20):
                if y > y1 - (36 if old else 14):
                    break
                d.text((x0 + 10, y), t, font=F12, fill=B)
                y += 14
            y += 6
        if old:
            label = "START IT AFRESH"
            at = (x0 + 10, y1 - 24, x0 + 26 + int(d.textlength(label, font=F12B)), y1 - 6)
            d.rectangle(at, fill=B)
            d.text((at[0] + 8, at[1] + 3), label, font=F12B, fill=Wt)
            self.hits.setdefault("afresh", []).append((at, app))
        return x0 + 8, y0 + 24, x1 - 8, y1 - 4

    def _broken_click(self, app, x, y, button):
        """A click on an app that can't draw itself. There's only the one thing in there to click on."""
        if button == "left" and any(a is app and self._inside(at, x, y) for at, a in self.hits.get("afresh", [])):
            self._afresh(app.kind)

    def _show(self):
        """There's a new frame up."""
        for m in self._mirrors():
            m.poke()

    # -- second panel ------------------------------------------------------------
    def _render2(self):
        W, H = self.W2, self.H2
        img = Image.new("1", (W, H), Wt)
        d = ImageDraw.Draw(img)
        self.hits2 = {}
        if self.exorcise_until:
            self._draw_exorcise(img, d, (W, H))
        elif self._spread_live():
            self.spread_app.draw_book_page(img, d, (W, H), 1 if self.side == "right" else 0,
                                           "right" if self.side == "right" else "left", (self.W, self.H))
        elif self._s2_live() and not self.status_only:
            img.paste(self.bg2, (0, 0))
            self._draw_s2_window(img, d)
        elif not self._part("the status screen", lambda: self._draw_status(img, d, (W, H))):
            d.rectangle((0, 0, W, H), fill=Wt)
            gfx.big_text(img, (W // 2, H // 2 - 20), time.strftime("%H:%M"), scale=2)
        with self.lock:
            self.img2 = img
            self.frame_no2 += 1

    def _draw_s2_window(self, img, d):
        W, H = self.W2, self.H2
        app = self.s2_app
        focused = self.screen_focus == 1
        self._black_bar(img, d, W)
        d.text((24, 1), "Screen 2", font=F12B, fill=Wt)
        hint = ("esc: back" if app.esc_closes else "alt+W close") + "  alt+M: move back"
        d.text((W - 4, 1), hint if focused else "alt+arrow: focus", font=F12, fill=Wt, anchor="ra")
        box = (2, BAR + 3, W - 6, H - 6)
        title = app.name() if getattr(app, "named", False) else app.title
        content = gfx.window(img, d, box, title, active=focused)
        self._show_app(img, d, app, content, focused and not self.menu, framed=False)
        self.hits2["panes"] = [{"box": box, "content": content, "app": app, "slot": 0, **gfx.window_buttons(box)}]

    def _draw_status(self, img, d, size):
        """Screen 2 with nothing on it: clock, Ghostie, to-dos, how the Pi is doing."""
        W, H = size
        img.paste(self.bg2, (0, 0))
        small = W < 300 or H < 200
        self._black_bar(img, d, W)
        host = socket.gethostname()
        d.text((24, 1), f"{host} · {self.info.ip or 'offline'}"[: (W - 90) // 6], font=F12B, fill=Wt)
        temp = self.info.temp
        d.text((W - 4, 1), (f"{temp:.0f}°C" if temp is not None else ""), font=F12, fill=Wt, anchor="ra")
        todos = NotesApp.todo_list()
        if small:
            gfx.big_text(img, (W // 2, BAR + 8), clock.hhmm(), scale=3)
            d.text((W // 2, H - 30), time.strftime("%a %d %b").upper(), font=F12B, fill=B, anchor="ma")
            d.text((W // 2, H - 16), f"{len(todos)} to-do{'s' if len(todos) != 1 else ''}", font=F12, fill=B,
                   anchor="ma")
            return
        # clock card
        cx1 = W - 98
        gfx.rpg_box(d, (8, BAR + 8, cx1, BAR + 98))
        mid = (8 + cx1) // 2
        gfx.big_text(img, (mid, BAR + 18), clock.hhmm(), scale=4 if cx1 > 250 else 3)
        d.text((mid, BAR + 78), (time.strftime("%A %d %B").upper() + (" · " + clock.ampm() if clock.ampm() else ""))[:34],
               font=F12B, fill=B, anchor="ma")
        # Ghostie
        draw_ghost(img, self.sprites, self._ghost_mood(), W - 76, BAR + 12, scale=3, n=self.ghost_frame)
        st = self.pet.state
        yy = BAR + 76
        d.text((W - 92, yy - 2), "FOOD", font=F12, fill=B)
        gfx.segments(d, W - 60, yy, 6, round(6 * max(0, min(1, 1 - st.hunger / 100))), w=6, h=7, gap=2)
        d.text((W - 92, yy + 9), "JOY", font=F12, fill=B)
        joy = round(6 * max(0, min(1, st.joy / 100)))
        for i in range(6):
            sprite(img, HEART_S if i < joy else HEART_S_EMPTY, W - 60 + i * 8, yy + 12, scale=1)
        # the next tide and the weather, when Tides & weather knows where you are
        from .tides import Service
        line = Service.shared(self.cfg).summary()
        if line:
            d.rectangle([8, H - 31, W - 10, H - 18], fill=Wt)
            d.text((W // 2, H - 30), line.upper()[: (W - 20) // 6], font=F12B, fill=B, anchor="ma")
        # to-dos
        ty0, ty1 = BAR + 110, H - 34
        gfx.rpg_box(d, (8, ty0, W - 10, ty1))
        gfx.tag(d, (20, ty0 - 6), f" TO-DO · {len(todos)} " if todos else " TO-DO ", F12B, anchor="la",
                inverse=True)
        rows = max(1, (ty1 - ty0 - 14) // 14)
        if todos:
            for i, t in enumerate(todos[:rows if len(todos) <= rows else rows - 1]):
                y = ty0 + 9 + i * 14
                d.rectangle([20, y + 2, 27, y + 9], outline=B)
                d.text((34, y), t[: (W - 60) // 6], font=F12, fill=B)
            if len(todos) > rows:
                d.text((34, ty0 + 9 + (rows - 1) * 14), f"...and {len(todos) - rows + 1} more", font=F12,
                       fill=B)
        else:
            d.text((20, ty0 + 9), "Nothing to do. Suspicious.", font=F12, fill=B)
            d.text((20, ty0 + 23), "Add [ ] lines in Notes.", font=F12, fill=B)
        # how the Pi is doing
        y = H - STRIP
        d.rectangle([0, y, W - 1, H - 1], fill=B)
        d.line([0, y + 1, W, y + 1], fill=Wt)
        used, total = self.info.mem
        x = 4
        for name, frac in (("CPU", self.info.cpu), ("MEM", used / total)):
            if x + 55 > W - 80:
                break
            d.text((x, y + 2), name, font=F12B, fill=Wt)
            x += 22
            x += gfx.segments(d, x, y + 4, 8, max(1, round(frac * 8)), w=3, h=8, invert=True) + 6
        d.text((W - 4, y + 2), f"UP {self.info.uptime()}", font=F12, fill=Wt, anchor="ra")
        self._draw_battery(d, W - 4 - int(d.textlength(f"UP {self.info.uptime()}", font=F12)) - 10, y + 2, ink=Wt)

    def _black_bar(self, img, d, W):
        """The black top bar with Ghostie's head on the left."""
        d.rectangle([0, 0, W - 1, BAR - 2], fill=B)
        d.line([0, BAR - 1, W, BAR - 1], fill=Wt)
        d.line([0, BAR, W, BAR], fill=B)
        sprite(img, MINI_GHOST, 3, 1, scale=1, invert=True)

    def _draw_menubar(self, img, d):
        """The Ghostie OS status bar: black, segmented, white text."""
        W = self.W
        self._black_bar(img, d, W)
        if self.menu:
            d.rectangle([0, 0, 17, BAR - 2], fill=Wt)
            sprite(img, MINI_GHOST, 3, 1, scale=1)
        app = None if self._at_home() or self.menu else self._focused_app() or self._visible()[0]
        if self.menu:
            title = "Menu   esc: close"
        elif app is not None:
            title = app.title.upper()
            if getattr(app, "named", False) and app.name().lower() != app.title:
                title += "  " + app.name()
        else:
            title = "GHOSTPIOS" if self.home_style == "launcher" else "Home"
        x = W - 2
        # right to left: menu (or an app's [x] and [_]), time, network, temperature, battery, Ghostie's hearts
        if app is not None and not self.split:
            self.hits["close"], self.hits["min"] = (x - 14, 0, W, BAR), (x - 29, 0, x - 15, BAR)
            for bx, rows, up in ((x - 13, gfx.X_GLYPH, 3), (x - 27, gfx.MIN_GLYPH, 9)):
                d.rectangle([bx, 1, bx + 11, 12], fill=Wt)
                sprite(img, rows, bx + 3, 1 + up, scale=1)
            x -= 27
        else:
            x -= 13
            sprite(img, MENU_S, x + 2, 3, scale=1, invert=True)
            self.hits["menu_btn"] = (x - 1, 0, W, BAR)
        x = self._bar_sep(d, x - 3)
        now = clock.hhmm() + (clock.ampm()[0].lower() if clock.ampm() else "")
        x -= int(d.textlength(now, font=F12B))
        d.text((x, 1), now, font=F12B, fill=Wt)
        self.hits["clock"] = (x - 2, 0, x + int(d.textlength(now, font=F12B)) + 2, BAR)
        x = self._bar_sep(d, x - 4)
        x -= 9
        if self.info.ip:
            sprite(img, WIFI_S, x, 4, scale=1, invert=True)
        else:
            d.text((x + 4, 1), "?", font=F12B, fill=Wt, anchor="ma")
        x -= 13
        for i, hgt in enumerate((3, 5, 7, 9)):
            rx = x + i * 3
            if self.info.ip:
                d.rectangle([rx, 11 - hgt, rx + 1, 11], fill=Wt)
            else:
                d.point((rx, 11), fill=Wt)
        x = self._bar_sep(d, x - 4)
        if W >= 240:
            x = self._draw_tooth(d, x)
        if W >= 340 and self.info.temp is not None:
            t = f"{self.info.temp:.0f}°"
            x -= int(d.textlength(t, font=F12))
            d.text((x, 1), t, font=F12, fill=Wt)
            x = self._bar_sep(d, x - 4)
        if self.battery.reading is not None:
            x = self._draw_battery(d, x, 1, ink=Wt)
            x = self._bar_sep(d, x - 4)
        if W >= 360 and app is None:
            hearts = max(0, min(5, round(self.pet.state.joy / 20)))
            x -= 5 * 8 + 2
            for i in range(5):
                sprite(img, HEART_S if i < hearts else HEART_S_EMPTY, x + i * 8, 4, scale=1, invert=True)
            self.hits["hearts"] = (x, 0, x + 42, BAR)
            x = self._bar_sep(d, x - 4)
        left = 24
        if app is not None:
            deck.glyph(d, 25, 2, app.kind, Wt)
            left = 39
        room = x - left - 4
        title = gfx.fit_text(d, title, F12B, room)
        d.text((left, 1), title, font=F12B, fill=Wt)
        if title == "GHOSTPIOS" and room >= 140:
            gfx.slashes(d, 102, 4, 8, n=2, w=3, gap=3, ink=Wt)
            kana.draw(d, 126, 4, "ゴースト", Wt)

    def _draw_tooth(self, d, x):
        """Bluetooth's button: BT, solid while something's connected, struck out while it's off. Click it from anywhere."""
        on, linked = self.tooth or (False, 0)
        w = 33 if self.W >= 340 else 13
        x0 = x - w + 1
        ink, paper = (B, Wt) if linked else (Wt, B)
        d.rectangle((x0 - 2, 0, x + 2, BAR - 3), fill=paper)
        deck.glyph(d, x0 + 1, 2, "bluetooth", ink)
        if self.W >= 340:
            d.text((x0 + 14, 1), "BT", font=F12B, fill=ink)
        if not on:
            d.line((x0, 11, x - 2, 1), fill=Wt)
        self.hits["tooth"] = (x0 - 4, 0, x + 4, BAR)
        return self._bar_sep(d, x0 - 5)

    def _draw_alert(self, img, d, kind, title, lines, button):
        """An alert panel in the middle of the screen. Returns its button's box."""
        wdt = min(self.W - 20, 250)
        hgt = 34 + 13 * len(lines) + (18 if button else 0)
        x0, y0 = (self.W - wdt) // 2, max(BAR + 4, (self.H - hgt) // 2 - 6)
        box = (x0, y0, x0 + wdt, y0 + hgt)
        gfx.alert(img, d, box, kind, title, lines, button)
        if not button:
            return box
        bw = int(d.textlength(button, font=F12B)) + 20
        return (box[2] - 9 - bw, box[3] - 22, box[2] - 9, box[3] - 8)

    def _bar_sep(self, d, x):
        """A divider in the top bar; returns where the next segment ends."""
        d.line([x, 2, x, BAR - 4], fill=Wt)
        return x - 4

    def _draw_hud(self, img, d):
        """The footer: a prompt, the slashes, CPU, memory, uptime and the exorcism meter."""
        W, y = self.W, self.H - STRIP
        d.rectangle([0, y, W - 1, self.H - 1], fill=B)
        d.line([0, y + 1, W, y + 1], fill=Wt)
        state = ("LOW BATT" if self.battery.warned else self.timers.footer() or
                 ("ASLEEP" if self.sleepy and self.view == "home" else "READY"))
        d.text((3, y + 2), f"> {state}_", font=F12B, fill=Wt)
        x = 3 + int(d.textlength(f"> {state}_", font=F12B)) + 6
        if W >= 360:
            x += gfx.slashes(d, x, y + 3, STRIP - 4, n=3, w=3, gap=2, slant=5, ink=Wt) + 4
        used, total = self.info.mem
        for name, frac in (("CPU", self.info.cpu), ("MEM", used / total)):
            if x + 55 > W - 80:
                break
            d.text((x, y + 2), name, font=F12, fill=Wt)
            x += 21
            x += gfx.segments(d, x, y + 4, 6, max(1, round(frac * 6)), w=3, h=8, invert=True) + 4
        m = self.mirror
        frac = (m.partials / self.cfg.full_every) if m else 0
        gx = W - 4 - 10 * 5
        gfx.segments(d, gx, y + 4, 10, round(min(1, frac) * 10), w=4, h=8, invert=True)
        d.text((gx - 4, y + 2), "EXO", font=F12B, fill=Wt, anchor="ra")
        up = "right-click: menu" if self.mouse_only() else "F1: menu" if self.home_style == "launcher" else f"UP {self.info.uptime()}"
        if W >= 380 and x + d.textlength(up, font=F12) < gx - 30:
            d.text((x + 2, y + 2), up, font=F12, fill=Wt)

    def _ghost_mood(self):
        """Ghostie's face: the pet's mood, unless something is happening right now."""
        if self.menu:
            return "spooked"
        mood = self.pet.mood()
        if mood in ("glitched", "spooked", "mischievous", "eating"):
            return mood
        if self.battery.warned:
            return "worried"
        if mood in ("hungry", "sad"):
            return mood
        return "sleepy" if self.sleepy else mood

    def _home_lines(self):
        if self.toast:
            return self.toast
        worry = self.pet.lines()
        if worry:
            return worry
        h = int(time.strftime("%H"))
        greet = ("Up late? Me too." if h < 5 else "Boo! Good morning." if h < 12
                 else "Boo! Afternoon." if h < 18 else "Evening. Spooky.")
        n = NotesApp.open_todos()
        todo = f"{n} open to-do{'s' if n != 1 else ''}." if n else "No to-dos. Odd."
        return [greet, todo, f"Pi up {self.info.uptime()}."]

    def _draw_town(self, img, d):
        def ghost(x, y):
            draw_ghost(img, self.sprites, self._ghost_mood(), x, y, scale=1, n=self.ghost_frame)
        self.town.draw(img, d, self.W, self.TOP, self.BOTTOM, self.town_sel, town.facts(self), ghost)
        self.hits["icons"] = [(box, i) for box, i in self.town.boxes]
        lines = self.toast or self.pet.lines()
        if lines:
            x0 = min(self.town.L["left"] + 8, self.W - 150)
            w = max(120, max(len(t) for t in lines[:3]) * 6 + 16)
            town.bubble(d, (x0, self.TOP + 2, min(self.W - 6, x0 + w), self.TOP + 8 + 13 * len(lines[:3])), lines)

    def _draw_home(self, img, d):
        if self.home_style == "launcher":
            # Keep persistent pet messages clear of the page controls on narrow displays.
            lines = self.toast or (self.pet.lines() if self.W >= 264 else None)
            facts = town.facts(self)
            art = launcher.scene(str(getattr(self.cfg, "home_art", "auto")).lower(), facts["sky"], time.localtime().tm_hour)
            if art != self._home_art:
                if self._home_art is not None:
                    self.clean_next = True               # a new picture deserves a clean start
                self._home_art = art
            says = facts["says"].get(LAUNCHER[self.launch_sel][0], ("", ""))[1]
            if self.mouse_only():
                says = "No keyboard? Click here and I'll pair one."
            self.hits.update(launcher.draw(img, d, self.TOP, self.BOTTOM, LAUNCHER, self.launch_sel, lines, art,
                                           launcher.readings(self, facts), says, self._ghost_mood()))
            return
        if self._town_live():
            return self._draw_town(img, d)
        pitch = max(56, min(80, (self.BOTTOM - 24) // ((len(HOME_ICONS) + 1) // 2)))
        icons = []
        for i, (kind, name) in enumerate(HOME_ICONS):
            col, row = i % 2, i // 2
            x, y = 14 + col * 62, 24 + row * pitch
            rows = gfx.OS_ICONS[HOME_ART[kind]] if kind in HOME_ART else ICONS[kind]
            ih = 34                                   # icons stand on a common line
            d.rectangle([x - 3, y - 3, x + 35, y + ih + 2], fill=Wt)
            sprite(img, rows, x + (32 - 2 * len(rows[0])) // 2, y + ih - 2 * len(rows), scale=2)
            sel = i == self.home_sel and not self.menu
            box = gfx.tag(d, (x + 16, y + ih + 5), name, F12B if sel else F12, inverse=sel)
            if sel:
                sprite(img, CURSOR, box[0] - 7, box[1] + 3, scale=1)
            icons.append(((x - 12, y - 4, x + 46, box[3] + 2), i))
        self.hits["icons"] = icons
        x0, x1 = 148, self.W - 14
        gfx.rpg_box(d, (x0, 30, x1, 134))
        gfx.big_text(img, ((x0 + x1) // 2, 40), clock.hhmm(), scale=3)
        d.text(((x0 + x1) // 2, 92), (time.strftime("%a %d %b").upper() + (" " + clock.ampm() if clock.ampm() else "")),
               font=F14B, fill=B, anchor="ma")
        gfx.checker(img, (x0 + 12, 112, x1 - 11, 113))
        host = socket.gethostname()
        d.text(((x0 + x1) // 2, 116), f"{host} · {self.info.ip or 'offline'}"[:36], font=F12, fill=B, anchor="ma")
        gx, gy = self.W - 64, self.BOTTOM - 92
        draw_ghost(img, self.sprites, self._ghost_mood(), gx + 2, gy, scale=2, n=self.ghost_frame)
        gfx.checker(img, (gx + 6, gy + 46, gx + 32, gy + 49))
        gfx.dialogue(img, d, (150, self.BOTTOM - 90, self.W - 74, self.BOTTOM - 34), "GHOSTIE", self._home_lines())

    def _draw_apps(self, img, d):
        apps = self._visible()
        x0, y0, x1, y1 = self._screen_box()
        panes = []
        if len(apps) == 2:                      # side by side: each in a window of its own, to tell them apart
            d.rectangle((x0, y0, x1, y1), fill=B)
            mid = self.W // 2
            for n, (app, box) in enumerate(zip(apps, ((2, y0 + 1, mid - 3, y1 - 2), (mid + 2, y0 + 1, x1 - 2, y1 - 2)))):
                focused = n == self.focus and self.screen_focus == 0
                d.rectangle(box, fill=Wt)
                content = gfx.window(img, d, box, app.name() if getattr(app, "named", False) else app.title,
                                     active=focused)
                self._show_app(img, d, app, content, focused and not self.menu, framed=False)
                panes.append({"box": box, "content": content, "app": app, "slot": n, **gfx.window_buttons(box)})
        elif self._full_live():                 # on its own, with nothing round it at all
            d.rectangle((0, 0, self.W, self.H), fill=Wt)
            box = (0, 0, self.W, self.H)
            content = self._show_app(img, d, apps[0], box, True, framed=False)
            panes.append({"box": box, "content": content, "app": apps[0], "slot": 0, "close": (0, 0, -1, -1), "min": (0, 0, -1, -1)})
        else:                                   # on its own: the whole screen
            app, box = apps[0], (x0, y0, x1, y1)
            content = self._show_app(img, d, app, box, self.screen_focus == 0 and not self.menu)
            panes.append({"box": box, "content": content, "app": app, "slot": 0,
                          "close": (self.W - 16, 0, self.W, BAR), "min": (self.W - 31, 0, self.W - 17, BAR)})
        self.hits["panes"] = panes
        if not self._full_live():
            self._part("the dock", lambda: self._draw_dock(d))
        if self.toast:                      # Ghostie talks over apps too, not just at home
            bx1, by1 = self.W - 8, self.H - DOCK - 8
            box = (bx1 - 206, by1 - 56, bx1, by1)
            d.rectangle((box[0] - 2, box[1] - 9, box[2] + 5, box[3] + 5), fill=B if self._ask(apps[0], "dark", False) else Wt)
            gfx.dialogue(img, d, box, "GHOSTIE", self.toast)

    def _hint(self, app):
        if app in self._broken:
            hint = "esc: close it"
        elif hasattr(app, "hint"):
            hint = app.hint()
        else:
            hint = "esc: back" if app is None or app.esc_closes else "alt+W close  alt+0 home"
        if self.second and app is not None and hasattr(app, "draw_book_page") and app is not self.spread_app:
            hint = "alt+M: book  " + hint
        return hint

    def _zoom_buttons(self, d, right, y, app):
        """- 50% + and FULL, ending at `right`. How much room they took. (And without `d`, how much they would.)"""
        full = "BARS" if self._full_live() else "FULL"
        x = right
        for text, act in ((full, self.toggle_full), ("+", lambda: self.zoom(-1)), (f"{app.zoom}%", None), ("-", lambda: self.zoom(1))):
            w = 32 if text == full else 28 if act is None else 17
            x -= w
            if d is not None:
                if act:
                    d.rectangle((x, y + 1, x + w - 3, y + 14), outline=Wt)
                    self.hits.setdefault("zoom", []).append(((x - 1, y, x + w - 2, y + 16), act))
                d.text((x + (w - 2) // 2, y + 1), text, font=F12B if act else F12, fill=Wt, anchor="ma")
            x -= 1
        return right - x

    def _draw_strip(self, d):
        """Under the top bar, when a program's got the whole panel and you've gone looking for the way back."""
        d.rectangle((0, BAR, self.W - 1, 2 * BAR + 1), fill=B)
        d.line((0, 2 * BAR + 2, self.W, 2 * BAR + 2), fill=Wt)
        w = self._zoom_buttons(d, self.W - 2, BAR + 1, self.full)
        d.text((6, BAR + 3), gfx.fit_text(d, "- shows more of it, smaller.  + the other way.", F12, self.W - w - 14), font=F12, fill=Wt)

    def _draw_dock(self, d):
        """The foot of an app: what's open on the left, what the keys do on the right."""
        W, y = self.W, self.H - DOCK
        d.rectangle([0, y, W - 1, self.H - 1], fill=B)
        d.line([0, y, W, y], fill=Wt)
        alarm = "LOW BATT" if self.battery.warned else self.timers.footer()
        mine = self._focused_app()
        zooms = mine is not None and mine not in self._broken and mine is not self.s2_app and self._ask(mine, "zooms", False)
        hint = "" if zooms else self._hint(mine)
        hint_w = self._zoom_buttons(None, 0, 0, mine) + 4 if zooms else int(d.textlength(hint, font=F12)) + 8
        # The one in front has its name; the rest are a number and their symbol, while there's room.
        name = f"{self.active + 1} {self.apps[self.active].title}"
        name_w = int(d.textlength(name, font=F12B)) + 18
        alarm_w = int(d.textlength(alarm, font=F12B)) + 12 if alarm else 0
        rest = W - hint_w - name_w - alarm_w
        many = [i for i in range(len(self.apps)) if i != self.active]
        fits = rest >= 27 * len(many)
        tabs, x = [], 0
        for i, app in enumerate(self.apps):
            on = i == self.active
            if not on and not fits:
                continue
            w = name_w if on else 26
            tabs.append(((x, y + 1, x + w, self.H - 1), i))
            if on:
                d.polygon([(x, y), (x + w, y), (x + w - 9, self.H - 1), (x, self.H - 1)], fill=Wt)
                d.text((x + 5, y + 2), name, font=F12B, fill=B)
            else:
                d.text((x + 3, y + 2), str(i + 1), font=F12, fill=Wt)
                deck.glyph(d, x + 12, y + 4, app.kind, Wt)
                if app is self.s2_app:
                    d.line([x + 3, self.H - 2, x + 21, self.H - 2], fill=Wt)      # it's on the other screen
            x += w + 1
        if alarm and W - x >= alarm_w:
            d.text((x + 6, y + 2), alarm, font=F12B, fill=Wt)
            x += alarm_w
        if zooms:
            left = W - 2 - self._zoom_buttons(d, W - 2, y + 1, mine)
            if left - x > 96:
                d.text((left - 8, y + 2), "alt+W close", font=F12, fill=Wt, anchor="ra")
        else:
            d.text((W - 4, y + 2), gfx.fit_text(d, hint, F12, W - x - 8), font=F12, fill=Wt, anchor="ra")
        self.hits["tabs"] = tabs

    def _draw_menu(self, img, d):
        # Page by selection so moving the pointer cannot scroll the list under a click.
        w = min(202, self.W - 6)
        space = self.BOTTOM - self.TOP
        full = space >= len(MENU_ROWS) * 15 + 34
        count = len(MENU_ROWS) if full else max(1, (space - 36) // 15)
        start = MENU_ROWS.index(self.menu_sel) // count * count
        rows = MENU_ROWS[start:start + count]
        h = count * 15 + (30 if full else 32)
        y0 = self.TOP + (space - h) // 2
        if self.W >= 340 and full:
            # Keep the Rain Check portrait at its original pixel density.
            d.rectangle((0, self.TOP - 1, self.W, self.BOTTOM - 1), fill=B)
            art = afterhours.picture("rain_check")
            width = min(art.width, self.W - w - 7)
            left = min(art.width - width, 222 - width // 2)
            offset = (self.W - width - w - 7) // 2
            y0_art = self.TOP + max(0, (space - art.height) // 2)
            img.paste(art.crop((left, 0, left + width, min(space, art.height))), (w + 7 + offset, y0_art))
        d.rectangle((0, y0 - 3, w + 5, y0 + h + 3), fill=B)
        deck.bezel(d, (2, y0, w + 2, y0 + h))
        x, y, right = 11, y0 + 8, w - 7
        items = []
        for i in rows:
            if full and i and MENU[i - 1] is None:
                d.point([(px, y + 2) for px in range(x, right, 2)], fill=Wt)
                y += 5
            name, key, action = MENU[i]
            if action == "home-style":
                name = "Switch to " + self._next_home()
            box = (x - 2, y, right + 2, y + 14)
            items.append((box, i))
            selected = i == self.menu_sel
            ink = B if selected else Wt
            if selected:
                deck.bar(d, (box[0] - 2, box[1], box[2] + 3, box[3]), ink=Wt, paper=B)
                sprite(img, CURSOR, x, y + 4, scale=1)
            if d.textlength(name, font=F12B) + d.textlength(key, font=F12) > right - x - 15:
                key = ""
            name = gfx.fit_text(d, name, F12B, right - x - 10)
            d.text((x + 10, y + 1), name, font=F12B if selected else F12, fill=ink)
            d.text((right, y + 1), key, font=F12, fill=ink, anchor="ra")
            y += 15
        self.hits["menu_items"] = items
        if not full:
            y += (count - len(rows)) * 15 + 1
            mid = (x + right) // 2
            pages = (len(MENU_ROWS) + count - 1) // count
            d.line((x - 2, y, right + 2, y), fill=Wt)
            d.text((x, y + 1), "< PREV", font=F12B, fill=Wt)
            d.text((mid, y + 1), f"{start // count + 1}/{pages}", anchor="ma", font=F12, fill=Wt)
            d.text((right, y + 1), "NEXT >", anchor="ra", font=F12B, fill=Wt)
            self.hits["menu_pages"] = [
                ((x - 2, y, mid - 15, y + 14), MENU_ROWS[start - 1]),
                ((mid + 15, y, right + 2, y + 14), MENU_ROWS[start + count] if start + count < len(MENU_ROWS) else MENU_ROWS[0]),
            ]

    def _draw_exorcise(self, img, d, size=None):
        W, H = size or (self.W, self.H)
        d.rectangle([0, 0, W, H], fill=B)
        gfx.static(img, (0, 0, W, H), seed=int(time.time()) % 97, ink=Wt)
        cx, cy = W // 2, H // 2
        d.rectangle([cx - 116, cy - 84, cx + 116, cy + 84], fill=B)
        d.rectangle([cx - 112, cy - 80, cx + 112, cy + 80], outline=Wt, width=2)
        d.rectangle([cx - 108, cy - 76, cx + 108, cy + 76], outline=Wt, width=1)
        draw_ghost(img, self.sprites, "glitched", cx - 16, cy - 68, scale=2, n=self.ghost_frame, invert=True)
        gfx.big_text(img, (cx, cy - 18), "EXORCISING", scale=2, invert=True)
        bx = cx - (16 * 9) // 2
        for i in range(16):
            x = bx + i * 9
            if i < 11:
                d.rectangle([x, cy + 26, x + 6, cy + 36], fill=Wt)
            else:
                d.rectangle([x, cy + 26, x + 6, cy + 36], outline=Wt)
        d.text((cx, cy + 50), "full refresh: ghosts out", font=F12, fill=Wt, anchor="ma")
        gfx.hazard(img, (cx - 106, cy + 67, cx + 107, cy + 75), ink=Wt)       # caution tape


def rest_card(size, second=False, battery=False, sprites=None):
    """What stays on the panel after shutdown: e-paper keeps it with the power off."""
    W, H = size
    img = gfx.starfield(size, seed=11)
    d = ImageDraw.Draw(img)
    if battery and not second:
        bw, bh = min(W - 24, 300), (96 if H < 200 else 128)
        x0, y0 = (W - bw) // 2, (H - bh) // 2 - 4
        gfx.rpg_box(d, (x0, y0, x0 + bw, y0 + bh))
        for yy in (y0 + 6, y0 + bh - 12):                                    # caution tape
            gfx.hazard(img, (x0 + 6, yy, x0 + bw - 5, yy + 6))
        gfx.tag(d, (x0 + 10, y0 - 6), " GHOSTPIOS ", F12B, anchor="la", inverse=True)
        cx = x0 + bw // 2
        _, th = gfx.big_text(img, (cx, y0 + (bh - 70) // 2), "LIGHTS OUT", scale=2)
        ty = y0 + (bh - 70) // 2 + th + 8
        d.text((cx, ty), "the battery ran dry", font=F12, fill=B, anchor="ma")
        d.text((cx, ty + 15), "charge me to wake me", font=F12, fill=B, anchor="ma")
        return img.convert("L")
    if second:
        bw, bh = min(W - 24, 260), (80 if H < 200 else 110)
        x0, y0 = (W - bw) // 2, (H - bh) // 2 - 4
        gfx.rpg_box(d, (x0, y0, x0 + bw, y0 + bh))
        cx = x0 + bw // 2
        _, th = gfx.big_text(img, (cx, y0 + (bh - 54) // 2), "THE END?", scale=2)
        d.text((cx, y0 + (bh - 54) // 2 + th + 8), "...or is it", font=F12, fill=B, anchor="ma")
        return img.convert("L")
    small = H < 200
    bw, bh = min(W - 24, 300), (96 if small else 128)
    x0, y0 = (W - bw) // 2, (H - bh) // 2 - 4
    gfx.rpg_box(d, (x0, y0, x0 + bw, y0 + bh))
    scale = 2 if small else 3
    gx = x0 + 18
    gy = y0 + (bh - 20 * scale) // 2 + 4
    if sprites:
        draw_ghost(img, sprites, "sleepy", gx + 4, gy, scale=scale)   # its own z's
    else:
        sprite(img, ghost_pose("sleepy"), gx, gy, scale=scale)
        d.text((gx + 16 * scale + 2, gy - 6), "z", font=F12B, fill=B)
        d.text((gx + 16 * scale + 9, gy - 15), "Z", font=F14B, fill=B)
    tx = gx + 16 * scale + 22
    cx = (tx + x0 + bw - 12) // 2
    gap = 2 if small else 8
    ty = y0 + (bh - (36 + gap + 29)) // 2
    _, th = gfx.big_text(img, (cx, ty), "RESTING", scale=2)
    ty += th + gap
    d.text((cx, ty), f"since {clock.hhmm()}{clock.ampm().lower()}  " + time.strftime("%a %d %b"), font=F12, fill=B,
           anchor="ma")
    ty += 16
    d.text((cx, ty), "power up to haunt again", font=F12, fill=B, anchor="ma")
    gfx.tag(d, (x0 + 10, y0 - 6), " GHOSTPIOS ", F12B, anchor="la", inverse=True)
    return img.convert("L")


class ShellSource:
    """Frame source for the Mirror: the shell's latest frame, with the mouse pointer on top of it."""
    shifts = [(0xFF0000, 16), (0x00FF00, 8), (0x0000FF, 0)]
    ready = True   # no need to wait for a first draw: push the first frame right away

    @property
    def tag(self):
        """The shell frame number of the last picture handed over."""
        return self._key[0]

    @property
    def moused(self):
        """When the mouse last did anything on this screen (time.monotonic)."""
        return self.shell.moused[self.screen] if hasattr(self.shell, "moused") else 0.0

    @property
    def playing(self):
        """Is there something on it that's never going to settle?"""
        return getattr(self.shell, "playing", (False, False))[self.screen]

    def __init__(self, shell, screen=0):
        self.shell = shell
        self.screen = screen
        self.size = (shell.W2, shell.H2) if screen == 1 else (shell.W, shell.H)
        self.point = gfx.Pointer()
        self._frame = (None, None)
        self._key, self._mono = (None, None, None), None
        self._raw = (None, None)

    def mono(self):
        """The picture as it is this moment: rows of bools, True for white. The same one again if nothing's changed."""
        shell = self.shell
        with shell.lock:
            n, img = (shell.frame_no2, shell.img2) if self.screen == 1 else (shell.frame_no, shell.img)
            turned = getattr(shell, "turned", False)           # (the first-boot form has no senses, and no mouse)
            at = shell.pointer(self.screen) if hasattr(shell, "pointer") else None
        if n != self._frame[0]:
            self._frame = n, np.asarray(img, dtype=bool)
        if (n, turned, at) != self._key:
            mono = self._frame[1]
            if at is not None:
                mono = mono.copy()
                self.point.stamp(mono, *at)
            self._key, self._mono = (n, turned, at), mono[::-1, ::-1] if turned else mono             # held upside down
        return self._mono

    def raw(self):
        mono = self.mono()
        if self._raw[0] is not mono:
            self._raw = mono, np.where(mono, np.uint32(0xFFFFFF), np.uint32(0))
        return self._raw[1]

    def gray(self, raw=None):
        from ..xserver import pixels_to_gray
        return pixels_to_gray(self.raw() if raw is None else raw, self.shifts)

    def close(self):
        pass
