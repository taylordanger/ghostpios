"""Bench: a serial monitor for the boards on your desk (ESP32, Arduino, Pico...).

Pick a port; what the board prints shows up a screenful at a time (the panel
is redrawn at most once a second, so a chatty board doesn't keep it flashing)
and everything is saved to ~/bench/<port>-<date>.log as it comes in.

Keys: b baud rate, space pause the screen (the log keeps going), Enter type a
line to send, r reset the board (the ESP32 DTR/RTS dance), c clear, Esc ports.

Ports need the dialout group, which GhostPiOS gives the shell.
"""

import glob
import logging
import os
import termios
import threading
import time
import tty

from .appbase import App
from .gfx import B, CELL_W, F12, F12B, Wt
from .widgets import LineInput, ListView

try:
    import fcntl
    import struct
except ImportError:  # pragma: no cover
    fcntl = None

log = logging.getLogger("ghostink.bench")

LOG_DIR = os.path.expanduser("~/bench")
BAUDS = [115200, 9600, 19200, 38400, 57600, 230400, 460800, 921600]
KEEP_LINES = 2000
REDRAW_S = 1.0
PORT_GLOBS = ["/dev/ttyUSB*", "/dev/ttyACM*", "/dev/serial0", "/dev/ttyAMA[0-9]"]


def list_ports():
    """[(device, label)]: USB serial first, with the names the kernel gives them."""
    names = {}
    for link in glob.glob("/dev/serial/by-id/*"):
        try:
            names[os.path.realpath(link)] = os.path.basename(link).replace("usb-", "").rsplit("-if", 1)[0]
        except OSError:
            pass
    out, seen = [], set()
    for pat in PORT_GLOBS:
        for dev in sorted(glob.glob(pat)):
            real = os.path.realpath(dev)
            if real in seen:
                continue
            seen.add(real)
            label = names.get(real) or ("Pi's own UART" if "serial0" in dev or "AMA" in dev else "")
            out.append((dev, label.replace("_", " ")))
    return out


class Port:
    """A serial port, raw, at a baud rate; read on its own thread."""

    def __init__(self, path, baud, on_data):
        self.path = path
        self.fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        tty.setraw(self.fd)
        self.set_baud(baud)
        self.on_data = on_data
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._read, daemon=True)
        self.thread.start()

    def set_baud(self, baud):
        speed = getattr(termios, f"B{baud}")
        attrs = termios.tcgetattr(self.fd)
        attrs[4] = attrs[5] = speed
        attrs[2] |= termios.CLOCAL | termios.CREAD
        termios.tcsetattr(self.fd, termios.TCSANOW, attrs)

    def _read(self):
        import select
        while not self.stop.is_set():
            try:
                r, _, _ = select.select([self.fd], [], [], 0.2)
                if r:
                    data = os.read(self.fd, 4096)
                    if not data:                         # the board went away
                        time.sleep(0.2)
                        continue
                    self.on_data(data)
            except OSError as exc:
                self.on_data(None, exc)
                return

    def write(self, data):
        os.write(self.fd, data)

    def lines(self, dtr=None, rts=None):
        """Set the DTR / RTS lines (True = asserted)."""
        if fcntl is None:
            return
        for want, bit in ((dtr, termios.TIOCM_DTR), (rts, termios.TIOCM_RTS)):
            if want is not None:
                fcntl.ioctl(self.fd, termios.TIOCMBIS if want else termios.TIOCMBIC, struct.pack("I", bit))

    def reset_esp32(self):
        """EN low then high with IO0 left high: a plain reboot, not the bootloader."""
        self.lines(dtr=False, rts=True)
        time.sleep(0.12)
        self.lines(dtr=False, rts=False)

    def close(self):
        self.stop.set()
        try:
            os.close(self.fd)
        except OSError:
            pass


class BenchApp(App):
    title = "bench"
    kind = "bench"
    host = "bench"
    dark = True

    def __init__(self, shell):
        super().__init__(shell)
        self.view = "ports"
        self.ports = list_ports()
        self.list = ListView(self)
        self.port = None
        self.baud = int(getattr(getattr(shell, "cfg", None), "bench_baud", 115200) or 115200)
        self.lines = [""]
        self.lock = threading.Lock()
        self.new_data = False
        self.drawn_at = 0.0
        self.paused = False
        self.frozen = None
        self.sending = None
        self.logfile = None
        self.error = None
        self.bytes = 0

    @property
    def keeps_awake(self):
        return self.port is not None and not self.paused   # watching a board talk

    @property
    def esc_closes(self):
        return self.view == "ports"

    def hint(self):
        if self.sending is not None:
            return "enter: send  esc: cancel"
        if self.view == "monitor":
            return "b: baud  space: pause  r: reset"
        return "enter: open  f5: look again"

    # -- the port --------------------------------------------------------------------------
    def open_port(self, path):
        self.close_port()
        self.error = None
        try:
            self.port = Port(path, self.baud, self._data)
        except (OSError, termios.error, AttributeError) as exc:
            self.error = str(exc)
            self.shell.alert("error", "Can't open the port", [os.path.basename(path), str(exc)[:30],
                                                               "(dialout group?)"])
            return False
        os.makedirs(LOG_DIR, exist_ok=True)
        name = f"{os.path.basename(path)}-{time.strftime('%Y%m%d-%H%M%S')}.log"
        self.logpath = os.path.join(LOG_DIR, name)
        self.logfile = open(self.logpath, "ab", buffering=0)
        self.lines, self.bytes, self.paused, self.frozen = [""], 0, False, None
        self.view = "monitor"
        return True

    def close_port(self):
        if self.port:
            self.port.close()
            self.port = None
        if self.logfile:
            self.logfile.close()
            self.logfile = None

    def _data(self, data, err=None):
        if data is None:
            self.error = f"port gone: {err}"
            self.new_data = True
            return
        if self.logfile:
            try:
                self.logfile.write(data)
            except OSError:
                pass
        text = data.decode("utf-8", "replace").replace("\r\n", "\n")
        with self.lock:
            self.bytes += len(data)
            for ch in text:
                if ch == "\n":
                    self.lines.append("")
                elif ch == "\r":
                    self.lines[-1] = ""                     # carriage return: start the line again
                elif ch == "\t":
                    self.lines[-1] += "    "
                elif ch.isprintable():
                    self.lines[-1] += ch
            del self.lines[:-KEEP_LINES]
            self.new_data = True

    def close(self):
        self.close_port()

    # -- input ------------------------------------------------------------------------------
    def key(self, ev):
        if self.sending is not None:
            if ev.name == "enter":
                if self.port:
                    try:
                        self.port.write(self.sending.text.encode() + b"\r\n")
                    except OSError as exc:
                        self.error = str(exc)
                self.sending = None
            elif ev.name == "esc":
                self.sending = None
            else:
                return self.sending.key(ev)
            return True
        if self.view == "ports":
            if self.list.key(ev.name, len(self.ports)):
                return True
            if ev.name == "enter" and self.ports:
                self.open_port(self.ports[self.list.sel][0])
            elif ev.name == "f5" or ev.char == "r":
                self.ports = list_ports()
            elif ev.char == "b":
                self._next_baud()
            else:
                return False
            return True
        if ev.name == "esc":
            self.close_port()
            self.ports = list_ports()
            self.view = "ports"
        elif ev.name == "enter":
            self.sending = LineInput("SEND")
        elif ev.name == "space":
            self.paused = not self.paused
            with self.lock:
                self.frozen = list(self.lines) if self.paused else None
        elif ev.char == "b":
            self._next_baud()
        elif ev.char == "r" and self.port:
            try:
                self.port.reset_esp32()
                self.shell.say(["Board reset."], 3)
            except OSError:
                self.shell.say(["This port has no", "reset lines (DTR/RTS)."], 5)
        elif ev.char == "c":
            with self.lock:
                self.lines = [""]
        else:
            return False
        return True

    def _next_baud(self):
        self.baud = BAUDS[(BAUDS.index(self.baud) + 1) % len(BAUDS)] if self.baud in BAUDS else BAUDS[0]
        if self.port:
            try:
                self.port.set_baud(self.baud)
            except (OSError, termios.error) as exc:
                self.error = str(exc)

    def mouse(self, kind, x, y, button=""):
        if kind != "down" or button != "left" or self.view != "ports":
            return False
        i = self.list.click(y)
        if i is not None and 0 <= i < len(self.ports):
            if i == self.list.sel:
                self.open_port(self.ports[i][0])
            self.list.sel = i
            return True
        return False

    def tick(self, now):
        if self.new_data and not self.paused and time.monotonic() - self.drawn_at >= REDRAW_S:
            self.new_data = False
            return True
        return False

    # -- drawing -----------------------------------------------------------------------------
    def draw(self, img, d, box, focused):
        x0, y0, x1, y1 = box
        self.drawn_at = time.monotonic()
        if self.view == "ports":
            rows = [(os.path.basename(p), label, False) for p, label in self.ports]
            self.list.draw(img, d, (x0, y0, x1, y1 - 16), f"PORTS · {self.baud} baud", rows, focused,
                           ["No serial ports. Plug in a board", "(USB) and press F5."])
            d.text((x0, y1 - 12), "b: baud rate   logs go to ~/bench", font=F12, fill=B)
            return
        cols = max(10, (x1 - x0) // CELL_W)
        rows = max(1, (y1 - y0 - 30) // 13)
        with self.lock:
            src = self.frozen if self.frozen is not None else list(self.lines)
        shown = []
        for ln in src[-rows * 2:]:
            shown += [ln[i:i + cols] for i in range(0, max(1, len(ln)), cols)] or [""]
        shown = shown[-rows:]
        name = os.path.basename(self.port.path) if self.port else "(closed)"
        head = f"{name} · {self.baud}" + (" · PAUSED" if self.paused else "")
        d.rectangle([x0 - 2, y0 - 2, x1 + 2, y0 + 12], fill=B)
        d.text((x0 + 1, y0 - 1), head, font=F12B, fill=Wt)
        d.text((x1 - 1, y0 - 1), f"{self.bytes:,} bytes", font=F12, fill=Wt, anchor="ra")
        for i, ln in enumerate(shown):
            d.text((x0, y0 + 16 + i * 13), ln, font=F12, fill=B)
        foot = self.error or ("log: ~/bench/" + os.path.basename(getattr(self, "logpath", "")))
        d.text((x0, y1 - 12), foot[:cols], font=F12, fill=B)
        if self.sending is not None:
            self.sending.draw(d, (x0, y1 - 48, x1, 0), "sent with CR LF")
