"""The ghostpios shell: a desktop made for e-paper.

It draws whole 1-bit frames itself and hands them to the same Mirror the
other modes use, so the partial/full/sleep rules stay in one place.

Keys
  F1 / Super / Menu   ghost menu            alt+1-9   switch app
  ctrl+alt+T / N / F  terminal, notes, files  alt+0     home
  ctrl+alt+A          apps                    alt+W     close app
  ctrl+alt+R          exorcise (full refresh) alt+S     split view, alt+arrows to move focus
  ctrl+alt+S          sleep the panel

Mouse
  click an icon, tab, menu item or [x]; right-click outside a window: ghost menu.
  In lists, click once to pick and again to open. Everything inside a window
  (GUI programs included) gets the mouse as is.
"""

import logging
import os
import queue
import signal
import socket
import subprocess
import threading
import time

import numpy as np
from PIL import Image, ImageDraw

from . import gfx
from .apps import APP_TYPES, NotesApp, ReaderApp, TerminalApp
from .gfx import B, CLOSE_BOX, CURSOR, F12, F12B, F14B, ICONS, MINI_GHOST, POINTER, Wt, ghost_pose, sprite
from .keys import DeviceEvent, Keyboard, MouseEvent
from .sysinfo import SysInfo

log = logging.getLogger("ghostink.shell")

BAR, STRIP, TABS = 16, 14, 16
HOME_ICONS = [("terminal", "Terminal"), ("notes", "Notes"), ("files", "Files"), ("reader", "Reader"),
              ("apps", "Apps"), ("settings", "Settings"), ("stats", "Stats"), ("ghostie", "Ghostie")]
MENU = [("About ghostpios", "", "about"), None,
        ("Terminal", "ctrl+alt+T", "open:terminal"), ("Notes", "ctrl+alt+N", "open:notes"),
        ("Files", "ctrl+alt+F", "open:files"), ("Reader", "", "open:reader"),
        ("Apps", "ctrl+alt+A", "open:apps"), ("Settings", "", "open:settings"), ("Stats", "", "open:stats"), None,
        ("Exorcise screen", "ctrl+alt+R", "exorcise"), ("Sleep panel", "ctrl+alt+S", "sleep"), None,
        ("Restart", "", "restart"), ("Shut down", "", "poweroff")]
MENU_ROWS = [i for i, m in enumerate(MENU) if m]
SLEEPY_AFTER_S = 40
RESTART_FLAG = "/tmp/ghostink-restart"
EXORCISE_S = 1.6


class Shell:
    def __init__(self, cfg, size, version="", panel_label=""):
        self.cfg = cfg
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
        self.exorcise_until = 0
        self.last_input = time.monotonic()
        self.sleepy = False
        self.minute = None
        self.frozen = False            # panel asleep on request: draw nothing until a key
        self._freeze_after_render = False
        self._dirty = threading.Event()
        self.stop_event = threading.Event()
        self.thread = None
        # mouse
        self.px, self.py = self.W / 2, self.H / 2
        self.pointer_on = False
        self.mouse_speed = float(getattr(cfg, "mouse_speed", 0.6) or 0.6)
        self.drag = None               # (app, content box) that got the button press
        self.hits = {}                 # clickable areas from the last render
        self.inputs = {}               # name -> what, for About

    # -- lifecycle ------------------------------------------------------------
    def start(self, keyboard=True):
        self.render()
        if keyboard:
            self.keyboard.start()
        self.thread = threading.Thread(target=self._run, name="shell", daemon=True)
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        self.keyboard.stop.set()
        for app in self.apps:
            app.close()

    def alive(self):
        return self.thread is not None and self.thread.is_alive()

    def dirty(self):
        self._dirty.set()

    def _run(self):
        while not self.stop_event.is_set():
            try:
                ev = self.keyboard.events.get(timeout=0.25)
            except queue.Empty:
                ev = None
            while ev is not None:
                if isinstance(ev, DeviceEvent):
                    try:
                        self.on_device(ev)
                    except Exception:  # noqa: BLE001
                        log.exception("device event")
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
                except Exception:  # noqa: BLE001  an app bug must not take the shell down
                    log.exception("input handling failed")
                try:
                    ev = self.keyboard.events.get_nowait()
                except queue.Empty:
                    ev = None
            if self.frozen:
                continue
            self._tick()
            if self._dirty.is_set():
                self._dirty.clear()
                try:
                    self.render()
                except Exception:  # noqa: BLE001
                    log.exception("render failed")
                if self._freeze_after_render:
                    self._freeze_after_render = False
                    self.frozen = True
                    if self.mirror:
                        self.mirror.request_sleep()

    def _tick(self):
        now = time.monotonic()
        minute = time.strftime("%H:%M")
        if minute != self.minute:
            self.minute = minute
            self.info.update()
            self.dirty()
        if self.toast and now > self.toast_until:
            self.toast = None
            self.dirty()
        if self.exorcise_until and now > self.exorcise_until:
            self.exorcise_until = 0
            self.render()
            if self.mirror:
                self.mirror.request_full()
        if not self.sleepy and now - self.last_input > SLEEPY_AFTER_S and self.view == "home":
            self.sleepy = True
            self.dirty()
        for app in self._visible():
            if app.tick(now):
                self.dirty()
        for app in [a for a in self.apps if a.finished]:
            self._remove(app)
        if os.path.exists(RESTART_FLAG) and not any(a.kind == "update-ghostpios" for a in self.apps):
            try:
                os.remove(RESTART_FLAG)
            except OSError:
                pass
            log.info("ghostpios was updated; restarting to load it")
            self.cfg.exit_card = False          # straight back, no resting card
            os.kill(os.getpid(), signal.SIGTERM)  # systemd starts the new version

    # -- actions ----------------------------------------------------------------
    def on_device(self, ev):
        pointer = "mouse" in ev.what or "touch" in ev.what
        if ev.kind == "added":
            self.inputs[ev.name] = ev.what
            if pointer:
                self.pointer_on = True
                self.px, self.py = self.W / 2, self.H / 2
                self.say(["Mouse found:", ev.name[:22], "Hello, little cursor."], 10)
            elif "keyboard" in ev.what and len(self.inputs) > 1 and not self.toast:
                self.say(["Keyboard found:", ev.name[:22]], 6)
        else:
            self.inputs.pop(ev.name, None)
            if pointer:
                self.pointer_on = False
                self.say(["Mouse unplugged.", ev.name[:22]], 6)
        self.dirty()

    def say(self, lines, seconds=20):
        self.toast, self.toast_until = lines[:3], time.monotonic() + seconds
        self.dirty()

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
            self.say([f"{label[:16]} won't open:", str(exc)[:24], "(see the log)"])
            return None
        self.apps.append(app)
        self._switch(len(self.apps) - 1)
        return app

    @staticmethod
    def _short(label):
        return label.split(" (")[0].lower()[:14]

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
        """Inside of a full-width window, where a GUI program's screen goes."""
        top, bot = self.TOP + 2, self.BOTTOM - TABS - 6
        return (self.W - 6 - 2 - 16, bot - top - 30)

    def open_reader(self, path):
        for i, app in enumerate(self.apps):
            if app.kind == "reader":
                self.apps[i].close()
                self.apps[i] = ReaderApp(self, path)
                self._switch(i)
                return
        self.open_app("reader", path=path)

    def _switch(self, i):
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
        self.split, self.focus, self.other = False, 0, None
        if not self.apps:
            self.view, self.active = "home", 0
        elif cur is not None and cur in self.apps:
            self.active = self.apps.index(cur)
        else:
            self.active = min(max(0, idx - 1), len(self.apps) - 1)
        self.dirty()

    def close_active(self):
        if not self.apps:
            return
        idx = self.active
        if self.split and self.focus == 1 and self.other is not None:
            idx = self.other
        self._remove(self.apps[idx])

    def exorcise(self):
        self.exorcise_until = time.monotonic() + EXORCISE_S
        self.menu = False
        self.dirty()

    def run_action(self, action):
        self.menu = False
        if action.startswith("open:"):
            self.open_app(action[5:])
        elif action == "about":
            mice = [n for n, w in self.inputs.items() if "mouse" in w or "touch" in w]
            self.say([f"ghostpios {self.version}  ip {self.info.ip or 'offline'}",
                      ("mouse: " + mice[0])[:30] if mice else "mouse: none found",
                      f"keyboards: {sum('keyboard' in w for w in self.inputs.values())}"], 15)
        elif action == "exorcise":
            self.exorcise()
        elif action == "sleep":
            self.say(["Panel's asleep.", "The picture stays.", "Press any key."], seconds=3600)
            self._freeze_after_render = True
        elif action in ("restart", "poweroff"):
            verb = "Restart" if action == "restart" else "Shut down"
            self.confirm = (f"{verb} the Pi?", lambda: self._power("reboot" if action == "restart" else "poweroff"))
        self.dirty()

    def _power(self, what):
        def go():
            for cmd in (["sudo", "-n", "systemctl", what], ["systemctl", what]):
                try:
                    if subprocess.run(cmd, capture_output=True, timeout=20).returncode == 0:
                        return
                except (OSError, subprocess.TimeoutExpired):
                    continue
            self.say(["I'm not allowed", "to do that.", "(needs sudo)"])
        threading.Thread(target=go, daemon=True).start()

    def _visible(self):
        if self.view != "apps" or not self.apps:
            return []
        out = [self.apps[self.active]]
        if self.split and self.other is not None and self.other < len(self.apps) and self.other != self.active:
            out.append(self.apps[self.other])
        return out

    # -- keys -------------------------------------------------------------------
    def handle(self, ev):
        self.last_input = time.monotonic()
        if self.sleepy:
            self.sleepy = False
            self.dirty()
        if self.pointer_on and not self.drag:       # typing hides the pointer
            self.pointer_on = False
            self.dirty()
        c = ev.combo()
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
                     "ctrl+alt+h": self.go_home, "alt+0": self.go_home}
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
        if self.view == "home":
            self._home_key(ev)
            return
        targets = self._visible()
        if targets:
            target = targets[1] if (self.split and self.focus == 1 and len(targets) > 1) else targets[0]
            if ev.name == "esc" and not ev.ctrl and not ev.alt and target.esc_closes:
                self.toast = None
                self._remove(target)               # back: close it, like a phone
                return
            if target.key(ev):
                self.dirty()

    # -- mouse ------------------------------------------------------------------
    @staticmethod
    def _inside(box, x, y):
        return box[0] <= x <= box[2] and box[1] <= y <= box[3]

    def _pane_at(self, x, y):
        for pane in self.hits.get("panes", []):
            if self._inside(pane["box"], x, y):
                return pane
        return None

    def handle_mouse(self, ev):
        now = time.monotonic()
        self.last_input = now
        if self.sleepy:
            self.sleepy = False
            self.dirty()
        if ev.kind in ("move", "abs"):
            if ev.kind == "move":
                self.px = max(0, min(self.W - 1, self.px + ev.dx * self.mouse_speed))
                self.py = max(0, min(self.H - 1, self.py + ev.dy * self.mouse_speed))
            else:
                if ev.dx >= 0:
                    self.px = max(0, min(self.W - 1, ev.dx * self.W))
                if ev.dy >= 0:
                    self.py = max(0, min(self.H - 1, ev.dy * self.H))
            self.pointer_on = True
            self.dirty()
            x, y = int(self.px), int(self.py)
            if self.drag:
                app, cb = self.drag
                if app.mouse("move", x - cb[0], y - cb[1]):
                    self.dirty()
            else:
                pane = self._pane_at(x, y)
                if pane and self._inside(pane["content"], x, y):
                    cb = pane["content"]
                    pane["app"].mouse("move", x - cb[0], y - cb[1])
            return
        x, y = int(self.px), int(self.py)
        self.pointer_on = True
        if ev.kind == "wheel":
            pane = self._pane_at(x, y)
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
        self._click(x, y, ev.button)
        self.dirty()

    def _click(self, x, y, button):
        if self.exorcise_until:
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
            for box, i in self.hits.get("menu_items", []):
                if self._inside(box, x, y):
                    self.run_action(MENU[i][2])
                    return
            self.menu = False
            return
        if x < 20 and y < BAR:
            self.menu, self.menu_sel = True, MENU_ROWS[0]
            return
        if y < BAR and x < self.W // 2:          # the title: back to home
            self.go_home()
            return
        if self.view == "home" or not self.apps:
            for box, i in self.hits.get("icons", []):
                if self._inside(box, x, y):
                    self.home_sel = i
                    if button == "left":
                        self.open_app(HOME_ICONS[i][0])
                    return
            if button == "right":
                self.menu, self.menu_sel = True, MENU_ROWS[0]
            return
        for box, i in self.hits.get("tabs", []):
            if self._inside(box, x, y):
                self._switch(i)
                return
        pane = self._pane_at(x, y)
        if pane is None:
            if button == "right":
                self.menu, self.menu_sel = True, MENU_ROWS[0]
            return
        if self.split:
            self.focus = pane["slot"]
        if self._inside(pane["close"], x, y) and button == "left":
            self._remove(pane["app"])
            return
        cb = pane["content"]
        if self._inside(cb, x, y):
            self.drag = (pane["app"], cb)
            pane["app"].mouse("down", x - cb[0], y - cb[1], button)
        elif button == "right":
            self.menu, self.menu_sel = True, MENU_ROWS[0]

    def go_home(self):
        self.view, self.menu = "home", False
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
    def render(self):
        img = Image.new("1", (self.W, self.H), Wt)
        d = ImageDraw.Draw(img)
        self.hits = {}
        if self.exorcise_until:
            self._draw_exorcise(img, d)
        else:
            img.paste(self.bg, (0, 0))
            if self.view == "home" or not self.apps:
                self._draw_home(img, d)
            else:
                self._draw_apps(img, d)
            self._draw_menubar(img, d)
            self._draw_hud(img, d)
            if self.menu:
                self._draw_menu(img, d)
            if self.confirm:
                cx, cy = self.W // 2, self.H // 2
                box = (cx - 110, cy - 28, cx + 110, cy + 28)
                gfx.dialogue(img, d, box, "GHOSTIE",
                             [self.confirm[0], "", "enter or click: yes  esc: no"])
                self.hits["confirm"] = box
            if self.pointer_on:
                sprite(img, POINTER, int(self.px), int(self.py), scale=1)
        with self.lock:
            self.img = img
            self.frame_no += 1

    def _draw_menubar(self, img, d):
        W = self.W
        d.rectangle([0, 0, W - 1, BAR - 1], fill=Wt)
        d.line([0, BAR - 1, W, BAR - 1], fill=B)
        d.line([0, BAR, W, BAR], fill=B)
        if self.menu:
            d.rectangle([0, 0, 17, BAR - 2], fill=B)
            sprite(img, MINI_GHOST, 3, 1, scale=1, invert=True)
        else:
            sprite(img, MINI_GHOST, 3, 1, scale=1)
        if self.menu:
            title = "Menu   esc: close"
        elif self.view == "apps" and self.apps:
            app = self.apps[self.active]
            title = f"{app.title} · {app.name()}" if app.kind == "reader" else app.title.capitalize()
        else:
            title = "Home"
        d.text((24, 2), title[:30], font=F12B, fill=B)
        d.text((W - 4, 2), time.strftime("%H:%M"), font=F12B, fill=B, anchor="ra")
        temp = self.info.temp
        d.text((W - 44, 2), f"{temp:.0f}°" if temp is not None else "", font=F12, fill=B, anchor="ra")
        for i, hgt in enumerate((3, 6, 9, 12)):
            rx = W - 86 + i * 4
            if self.info.ip:
                d.rectangle([rx, 13 - hgt, rx + 2, 13], fill=B)
            else:
                d.rectangle([rx, 13 - hgt, rx + 2, 13], outline=B)

    def _draw_hud(self, img, d):
        W, y = self.W, self.H - STRIP
        d.rectangle([0, y, W - 1, self.H - 1], fill=Wt)
        d.line([0, y, W, y], fill=B)
        used, total = self.info.mem
        x = 4
        for name, frac in (("CPU", self.info.cpu), ("MEM", used / total)):
            d.text((x, y + 1), name, font=F12B, fill=B)
            x += 22
            x += gfx.segments(d, x, y + 3, 8, max(1, round(frac * 8)), w=3, h=8) + 6
        if W >= 360:
            d.text((x, y + 1), f"UP {self.info.uptime()}", font=F12, fill=B)
        m = self.mirror
        frac = (m.partials / self.cfg.full_every) if m else 0
        gx = W - 4 - 10 * 5
        gfx.segments(d, gx, y + 3, 10, round(min(1, frac) * 10), w=4, h=8)
        d.text((gx - 4, y + 1), "EXO", font=F12B, fill=B, anchor="ra")

    def _home_lines(self):
        if self.toast:
            return self.toast
        h = int(time.strftime("%H"))
        greet = ("Up late? Me too." if h < 5 else "Boo! Good morning." if h < 12
                 else "Boo! Afternoon." if h < 18 else "Evening. Spooky.")
        n = NotesApp.open_todos()
        todo = f"{n} open to-do{'s' if n != 1 else ''}." if n else "No to-dos. Odd."
        return [greet, todo, f"Pi up {self.info.uptime()}."]

    def _draw_home(self, img, d):
        pitch = max(56, min(80, (self.BOTTOM - 24) // ((len(HOME_ICONS) + 1) // 2)))
        icons = []
        for i, (kind, name) in enumerate(HOME_ICONS):
            col, row = i % 2, i // 2
            x, y = 14 + col * 62, 24 + row * pitch
            rows = ICONS[kind]
            d.rectangle([x - 3, y - 3, x + 34, y + 2 * len(rows) + 2], fill=Wt)
            sprite(img, rows, x + (32 - 2 * len(rows[0])) // 2, y, scale=2)
            sel = i == self.home_sel and not self.menu
            box = gfx.tag(d, (x + 16, y + 2 * len(rows) + 7), name, F12B if sel else F12, inverse=sel)
            if sel:
                sprite(img, CURSOR, box[0] - 7, box[1] + 3, scale=1)
            icons.append(((x - 12, y - 4, x + 46, box[3] + 2), i))
        self.hits["icons"] = icons
        x0, x1 = 148, self.W - 14
        gfx.rpg_box(d, (x0, 30, x1, 134))
        gfx.big_text(img, ((x0 + x1) // 2, 40), time.strftime("%H:%M"), scale=3)
        d.text(((x0 + x1) // 2, 92), time.strftime("%a %d %b").upper(), font=F14B, fill=B, anchor="ma")
        gfx.checker(img, (x0 + 12, 112, x1 - 11, 113))
        host = socket.gethostname()
        d.text(((x0 + x1) // 2, 116), f"{host} · {self.info.ip or 'offline'}"[:36], font=F12, fill=B, anchor="ma")
        mood = "spooked" if self.menu else "sleepy" if self.sleepy else "happy"
        gx, gy = self.W - 64, self.BOTTOM - 92
        sprite(img, ghost_pose(mood), gx, gy, scale=2)
        gfx.checker(img, (gx + 6, gy + 46, gx + 32, gy + 49))
        gfx.dialogue(img, d, (150, self.BOTTOM - 90, self.W - 74, self.BOTTOM - 34), "GHOSTIE", self._home_lines())

    def _pane_boxes(self):
        top, bot = self.TOP + 2, self.BOTTOM - TABS - 6
        if self.split and len(self._visible()) == 2:
            mid = self.W // 2 + 2
            return [(2, top, mid - 6, bot), (mid, top, self.W - 6, bot)]
        return [(2, top, self.W - 6, bot)]

    def _draw_apps(self, img, d):
        apps = self._visible()
        boxes = self._pane_boxes()
        panes = []
        for n, (app, box) in enumerate(zip(apps, boxes)):
            focused = (n == self.focus) or len(apps) == 1
            title = app.name() if app.kind == "reader" else app.title
            content = gfx.window(img, d, box, title, active=focused)
            app.draw(img, d, content, focused and not self.menu)
            cx, cy = box[2] - 17, box[1] + 7
            d.rectangle([cx - 2, cy - 2, cx + 10, cy + 10], fill=Wt)
            sprite(img, CLOSE_BOX, cx, cy, scale=1)
            panes.append({"box": box, "content": content, "app": app, "slot": n,
                          "close": (cx - 3, cy - 3, cx + 11, cy + 11)})
        self.hits["panes"] = panes
        tabs = []
        tgt = apps[self.focus] if self.split and self.focus < len(apps) else (apps[0] if apps else None)
        hint = "esc: back" if (tgt is None or tgt.esc_closes) else "alt+W close  alt+0 home"
        hint_w = int(d.textlength(hint, font=F12)) + 8
        y = self.BOTTOM - TABS
        d.rectangle([0, y, self.W - 1, self.BOTTOM - 1], fill=Wt)
        d.line([0, y, self.W, y], fill=B)
        x = 4
        for i, app in enumerate(self.apps):
            text = f"{i + 1} {app.title}"
            wdt = int(d.textlength(text, font=F12B)) + 14
            if x + wdt > self.W - hint_w:
                break
            tabs.append(((x, y + 1, x + wdt, self.BOTTOM - 1), i))
            if i == self.active:
                d.rectangle([x, y + 2, x + wdt, self.BOTTOM - 2], fill=B)
                sprite(img, CURSOR, x + 2, y + 4, scale=1, invert=True)
                d.text((x + 9, y + 2), text, font=F12B, fill=Wt)
            else:
                d.rectangle([x, y + 2, x + wdt, self.BOTTOM - 2], outline=B)
                d.text((x + 9, y + 2), text, font=F12, fill=B)
            x += wdt + 4
        d.text((self.W - 4, y + 2), hint, font=F12, fill=B, anchor="ra")
        self.hits["tabs"] = tabs
        if self.toast:                      # Ghostie talks over apps too, not just at home
            bx1, by1 = self.W - 10, self.BOTTOM - TABS - 10
            gfx.dialogue(img, d, (bx1 - 206, by1 - 56, bx1, by1), "GHOSTIE", self.toast)

    def _draw_menu(self, img, d):
        x0, y0, wdt = 2, BAR + 1, 196
        hgt = sum(5 if it is None else 15 for it in MENU) + 14
        ix0, iy0, ix1, _ = gfx.rpg_box(d, (x0, y0, x0 + wdt, y0 + hgt))
        y = iy0
        items = []
        for i, it in enumerate(MENU):
            if it is None:
                gfx.checker(img, (ix0, y + 2, ix1, y + 3))
                y += 5
                continue
            name, key, _ = it
            items.append(((ix0 - 2, y, ix1 + 2, y + 14), i))
            if self.pointer_on and ix0 - 2 <= self.px <= ix1 + 2 and y <= self.py <= y + 14:
                self.menu_sel = i
            if i == self.menu_sel:
                d.rectangle([ix0 - 2, y, ix1 + 2, y + 14], fill=B)
                sprite(img, CURSOR, ix0, y + 4, scale=1, invert=True)
                d.text((ix0 + 9, y + 1), name, font=F12B, fill=Wt)
                d.text((ix1, y + 1), key, font=F12, fill=Wt, anchor="ra")
            else:
                d.text((ix0 + 9, y + 1), name, font=F12, fill=B)
                d.text((ix1, y + 1), key, font=F12, fill=B, anchor="ra")
            y += 15
        self.hits["menu_items"] = items

    def _draw_exorcise(self, img, d):
        W, H = self.W, self.H
        d.rectangle([0, 0, W, H], fill=B)
        gfx.static(img, (0, 0, W, H), seed=int(time.time()) % 97, ink=Wt)
        cx, cy = W // 2, H // 2
        d.rectangle([cx - 116, cy - 84, cx + 116, cy + 84], fill=B)
        d.rectangle([cx - 112, cy - 80, cx + 112, cy + 80], outline=Wt, width=2)
        d.rectangle([cx - 108, cy - 76, cx + 108, cy + 76], outline=Wt, width=1)
        sprite(img, ghost_pose("spooked"), cx - 16, cy - 68, scale=2, invert=True)
        gfx.big_text(img, (cx, cy - 18), "EXORCISING", scale=2, invert=True)
        bx = cx - (16 * 9) // 2
        for i in range(16):
            x = bx + i * 9
            if i < 11:
                d.rectangle([x, cy + 26, x + 6, cy + 36], fill=Wt)
            else:
                d.rectangle([x, cy + 26, x + 6, cy + 36], outline=Wt)
        d.text((cx, cy + 50), "full refresh: ghosts out", font=F12, fill=Wt, anchor="ma")


def rest_card(size):
    """What stays on the panel after shutdown: e-paper keeps it with the power off."""
    W, H = size
    img = gfx.starfield(size, seed=11)
    d = ImageDraw.Draw(img)
    small = H < 200
    bw, bh = min(W - 24, 300), (96 if small else 128)
    x0, y0 = (W - bw) // 2, (H - bh) // 2 - 4
    gfx.rpg_box(d, (x0, y0, x0 + bw, y0 + bh))
    scale = 2 if small else 3
    gx = x0 + 18
    gy = y0 + (bh - 20 * scale) // 2 + 4
    sprite(img, ghost_pose("sleepy"), gx, gy, scale=scale)
    d.text((gx + 16 * scale + 2, gy - 6), "z", font=F12B, fill=B)
    d.text((gx + 16 * scale + 9, gy - 15), "Z", font=F14B, fill=B)
    tx = gx + 16 * scale + 22
    cx = (tx + x0 + bw - 12) // 2
    gap = 2 if small else 8
    ty = y0 + (bh - (36 + gap + 29)) // 2
    _, th = gfx.big_text(img, (cx, ty), "RESTING", scale=2)
    ty += th + gap
    d.text((cx, ty), time.strftime("since %H:%M  %a %d %b"), font=F12, fill=B, anchor="ma")
    ty += 16
    d.text((cx, ty), "power up to haunt again", font=F12, fill=B, anchor="ma")
    gfx.tag(d, (x0 + 10, y0 - 6), " GHOSTPIOS ", F12B, anchor="la", inverse=True)
    return img.convert("L")


class ShellSource:
    """Frame source for the Mirror: the shell's latest frame as pixels."""
    shifts = [(0xFF0000, 16), (0x00FF00, 8), (0x0000FF, 0)]
    ready = True   # no need to wait for a first draw: push the first frame right away

    def __init__(self, shell):
        self.shell = shell
        self.size = (shell.W, shell.H)
        self._cache = (None, None)

    def raw(self):
        with self.shell.lock:
            n, img = self.shell.frame_no, self.shell.img
        if self._cache[0] != n:
            arr = np.asarray(img, dtype=bool)
            self._cache = (n, np.where(arr, np.uint32(0xFFFFFF), np.uint32(0)))
        return self._cache[1]

    def gray(self, raw=None):
        from ..xserver import pixels_to_gray
        return pixels_to_gray(self.raw() if raw is None else raw, self.shifts)

    def close(self):
        pass
