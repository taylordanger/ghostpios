"""Keyboards -> the hidden screen.

Xvfb has no input devices of its own, so this reads every keyboard the Pi
sees (USB or Bluetooth, hot-plugged too) and replays the keys into the
session with XTest. Keyboards are grabbed, so the text console underneath
doesn't receive your keystrokes as well.

Ctrl+Alt+R forces a full refresh (wipes ghosting on demand).
"""

import logging
import select
import threading
import time

log = logging.getLogger("ghostink.input")

EVDEV_TO_X = 8  # X keycode = Linux evdev keycode + 8 under the standard evdev keymap


class InputBridge(threading.Thread):
    def __init__(self, display, stop, on_refresh=None):
        super().__init__(name="input", daemon=True)
        self.display_name = f":{display}"
        self.stop = stop
        self.on_refresh = on_refresh
        self.devices = {}
        self.held = set()

    def _scan(self, evdev, ecodes):
        for path in evdev.list_devices():
            if path in self.devices:
                continue
            try:
                dev = evdev.InputDevice(path)
                keys = dev.capabilities().get(ecodes.EV_KEY, [])
                if ecodes.KEY_A not in keys or ecodes.KEY_Z not in keys:
                    dev.close()
                    continue
                try:
                    dev.grab()
                except OSError:
                    log.warning("could not grab %s; keys will also reach the console", dev.name)
                self.devices[path] = dev
                log.info("keyboard connected: %s", dev.name)
            except OSError:
                continue

    def _drop(self, path):
        dev = self.devices.pop(path, None)
        if dev:
            log.info("keyboard disconnected: %s", dev.name)
            try:
                dev.close()
            except OSError:
                pass

    def run(self):
        try:
            import evdev
            from evdev import ecodes
            from Xlib import X, display as xdisplay
            from Xlib.ext import xtest
        except ImportError as exc:
            log.warning("keyboard bridge disabled (%s)", exc)
            return

        d = xdisplay.Display(self.display_name)
        # Linux sends its own key repeats (value 2); turn off X's so keys don't double up.
        d.change_keyboard_control(auto_repeat_mode=X.AutoRepeatModeOff)
        d.sync()
        refresh_combo = {ecodes.KEY_LEFTCTRL, ecodes.KEY_LEFTALT}
        last_scan = 0

        while not self.stop.is_set():
            if time.monotonic() - last_scan > 2:
                self._scan(evdev, ecodes)
                last_scan = time.monotonic()
            if not self.devices:
                self.stop.wait(1)
                continue
            fds = {dev.fd: path for path, dev in self.devices.items()}
            ready, _, _ = select.select(list(fds), [], [], 1.0)
            for fd in ready:
                path = fds[fd]
                dev = self.devices.get(path)
                try:
                    events = list(dev.read())
                except OSError:
                    self._drop(path)
                    continue
                for ev in events:
                    if ev.type != ecodes.EV_KEY:
                        continue
                    code = _canonical(ev.code, ecodes)
                    if ev.value == 0:
                        self.held.discard(code)
                    else:
                        self.held.add(code)
                    if ev.value == 1 and ev.code == ecodes.KEY_R and refresh_combo <= self.held:
                        if self.on_refresh:
                            self.on_refresh()
                        continue
                    kind = X.KeyRelease if ev.value == 0 else X.KeyPress
                    xtest.fake_input(d, kind, ev.code + EVDEV_TO_X)
                d.sync()

        for path in list(self.devices):
            self._drop(path)


def _canonical(code, ecodes):
    """Treat right Ctrl/Alt like left for the hotkey."""
    return {ecodes.KEY_RIGHTCTRL: ecodes.KEY_LEFTCTRL, ecodes.KEY_RIGHTALT: ecodes.KEY_LEFTALT}.get(code, code)
