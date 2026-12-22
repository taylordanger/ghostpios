"""Turbo: driving the 4.2" V2's controller (an SSD1683) faster than it ships.

A normal refresh pushes every pixel all the way and then stops. Here the ink
gets short pushes instead, and the Pi remembers how far along each pixel is:

  pulse   one push, hard enough to finish the job (or nearly)
  nudge   several small ones. The picture can change its mind between any two,
          so movement shows at once, faint, and firms up over the next few

The controller keeps a table of what voltage to put on a pixel and for how
long, five short programs of it: one for the common electrode and one for each
combination of a pixel's two memory bits. Waveshare's 4-gray mode loads such a
table from the outside, and so do we. What we never do is change the voltages:
those stay exactly as Waveshare's driver sets them.

Every push one way is later undone by an equal push the other way, because a
pixel's level only ever moves between 0 (white) and `depth` (black). That
keeps the charge on the ink balanced, which is what stops it getting stuck.

The table lives in the controller's memory. `leave()` powers the drive down,
and the next ordinary refresh resets the chip, which brings back its own.

Two things the datasheet's text leaves open are found out on the panel itself:
which voltage is black (`boxes`, one look by a person) and whether the speed
byte is where it seems to be (`measure`, by timing pushes of nothing at all).
"""

import importlib
import time

import numpy as np

W, H = 400, 300
HOLD, PLUS, MINUS = 0, 1, 2                       # a table's voltage codes: none, VSH1 (+15 V), VSL (-15 V)
RATE_HZ = {2: 50, 3: 75, 4: 100, 5: 125}          # what the speed byte should mean
STOCK_RATE = 2
MAX_PUSH_FRAMES = 40                              # nothing needs a longer push than this
BUSY_LIMIT_S = 4.0


class PanelStuck(RuntimeError):
    """BUSY never cleared."""


def table(blocks, frames, rate=STOCK_RATE):
    """The 227 bytes for command 0x32. `blocks` is what each of the four pixel
    programs does for `frames` frames: HOLD, PLUS or MINUS.

    Five programs of six groups, seven bytes a group: a repeat, four phases
    (voltage in the top two bits, frames in the rest) and two more repeats. We
    use one phase of the first group and leave every repeat at 1."""
    frames = max(1, min(MAX_PUSH_FRAMES, int(frames)))
    if rate not in RATE_HZ or len(blocks) != 4 or any(b not in (HOLD, PLUS, MINUS) for b in blocks):
        raise ValueError("not a table we'd send")
    out = bytearray()
    for b in (HOLD, *blocks):                     # the first is the common electrode: it rests
        out += bytes([1, b << 6 | frames, 0, 0, 0, 1, 1])
        out += bytes([1, 0, 0, 0, 0, 1, 1]) * 5
    out += bytes(14)
    out += bytes([rate, 0, 0])
    return bytes(out)


class Turbo:
    """The panel's controller, through Waveshare's driver object."""

    def __init__(self, epd, flip=False):
        self.epd = epd
        self.flip = flip                          # mounted upside down
        self.io = importlib.import_module(type(epd).__module__.rsplit(".", 1)[0] + ".epdconfig")
        self.on = False
        self.powered = False
        self.driven_s = 0.0                       # how long the ink's been pushed, all told
        # (blocks, codes): learned by `boxes`; codes are a pixel's (0x26, 0x24) bits as 0..3
        self.black = self.white = self.hold = None
        self.blocks = None
        self.frames, self.rate = 1, STOCK_RATE
        self.level = np.zeros((H, W), np.uint8)
        self.depth = 1

    # -- talking to it ---------------------------------------------------------------------------------------------
    def cmd(self, c, *data):
        self.epd.send_command(c)
        for b in data:
            self.epd.send_data(b)

    def wait(self):
        """Until BUSY clears. Returns how long that took. The driver's own wait only looks every 20 ms."""
        t0 = time.perf_counter()
        pin, read = self.epd.busy_pin, self.io.digital_read
        while not read(pin) and time.perf_counter() - t0 < 0.002:       # it takes a moment to come up
            pass
        while read(pin):
            if time.perf_counter() - t0 > BUSY_LIMIT_S:
                raise PanelStuck("the panel stopped answering")
            time.sleep(0.0003)
        return time.perf_counter() - t0

    def speed(self, hz):
        """The data line. The controller is rated for 20 MHz; Waveshare uses 4."""
        spi = getattr(self.io, "SPI", None)
        if spi is not None and hasattr(spi, "max_speed_hz"):
            spi.max_speed_hz = min(20_000_000, int(hz))

    def enter(self, hz=10_000_000):
        if self.epd.Init_4Gray() == -1:           # Waveshare's own way in: resets, sets the voltages, loads a table
            raise RuntimeError("panel init failed (SPI not enabled?)")
        self.cmd(0x3C, 0x80)                      # leave the border alone
        self.speed(hz)
        self.on, self.powered = True, False
        self._last = self._ram = None

    def leave(self):
        """Drive off. The next ordinary refresh resets the chip and its table with it."""
        if self.on:
            self.speed(4_000_000)
            if self.powered:
                self.cmd(0x22, 0x83)
                self.cmd(0x20)
                self.wait()
            self.on = self.powered = False

    def load(self, blocks, frames, rate=STOCK_RATE):
        want = (tuple(blocks), frames, rate)
        if want != self._last:
            self.epd.send_command(0x32)
            self.epd.send_data2(list(table(blocks, frames, rate)))
            self._last = want
        self.frames, self.rate = frames, rate

    def write(self, codes):
        """A 0..3 code for every pixel, into the two memories: only the rows that changed."""
        if self.flip:
            codes = codes[::-1, ::-1]
        a, b = 0, H
        if self._ram is not None:
            rows = np.flatnonzero((self._ram != codes).any(axis=1))
            if not len(rows):
                return
            a, b = int(rows[0]), int(rows[-1]) + 1
        self._ram = codes.copy()
        for ram, bit in ((0x24, 1), (0x26, 2)):
            self.cmd(0x4E, 0x00)
            self.cmd(0x4F, a & 0xFF, a >> 8)
            self.epd.send_command(ram)
            self.epd.send_data2(np.packbits(codes[a:b] & bit != 0, axis=1).tobytes())

    def fire(self):
        """Run the table once. Returns the seconds the chip was busy."""
        if not self.powered:
            self.cmd(0x22, 0xC0)                  # clock and drive voltages on, and they stay on
            self.cmd(0x20)
            self.wait()
            self.powered = True
        self.cmd(0x22, 0xCC)                      # show, by our table, and leave everything on after
        self.cmd(0x20)
        s = self.wait()
        self.driven_s += s
        return s

    # -- finding out ------------------------------------------------------------------------------------------------
    def measure(self):
        """{"dead_ms", "frame_ms": {rate: ms}}, by timing tables in which every pixel rests.

        Two lengths give the time for one frame and what's left over; doing it
        at each speed shows whether the speed byte does anything."""
        self.write(np.zeros((H, W), np.uint8))
        out, dead = {}, []
        for rate in RATE_HZ:
            t = []
            for frames in (4, 24):
                self.load((HOLD,) * 4, frames, rate)
                t.append(min(self.fire() for _ in range(5)))      # a busy Pi can only ever make it look slower
            frame = (t[1] - t[0]) / 20
            out[rate] = frame * 1000
            dead.append(t[0] - 4 * frame)
        self.driven_s = 0.0                       # nothing was driven
        stock = out[STOCK_RATE]
        if stock <= 0.5:
            raise RuntimeError("the panel ignored the timing table")
        # a speed counts only if it really is quicker, about as much as it should be
        good = {r: ms for r, ms in out.items() if abs(ms * RATE_HZ[r] / (stock * RATE_HZ[STOCK_RATE]) - 1) < 0.25}
        return {"dead_ms": max(0.0, sorted(dead)[len(dead) // 2] * 1000), "frame_ms": good}

    def boxes(self, ms_per_frame, push_ms=220):
        """On a white panel, push each quarter with a different pair of memory bits. One goes dark."""
        codes = np.zeros((H, W), np.uint8)
        for n in range(4):
            codes[(n // 2) * 150:(n // 2) * 150 + 150, (n % 2) * 200:(n % 2) * 200 + 200] = n
        self.load((PLUS, MINUS, HOLD, HOLD), round(push_ms / ms_per_frame))
        self.write(codes)
        self.fire()

    def learned(self, dark):
        """What the dark quarter (0..3) says. The four programs belong to the
        pairs of bits in order, one way round or the other, and the first got
        PLUS and the second MINUS, so each quarter can mean only one thing."""
        volts, order = {0: (PLUS, (0, 1, 2, 3)), 3: (PLUS, (3, 2, 1, 0)),
                        1: (MINUS, (0, 1, 2, 3)), 2: (MINUS, (3, 2, 1, 0))}[dark]
        other = MINUS if volts == PLUS else PLUS
        self.blocks = (volts, HOLD, HOLD, other)
        self.black, self.hold, self.white = order[0], order[1], order[3]

    # -- moving pictures ----------------------------------------------------------------------------------------------
    def start(self, frames, rate, depth):
        """The panel is white now. Each push is `frames` long; `depth` of them make black."""
        self.load(self.blocks, frames, rate)
        self.level[:] = 0
        self.depth = depth

    def step(self, black):
        """One push towards a picture (True = black). Returns how many pixels were pushed."""
        want = np.where(black, self.depth, 0).astype(np.uint8)
        darker, lighter = self.level < want, self.level > want
        moving = int(darker.sum()) + int(lighter.sum())
        if not moving:
            return 0
        codes = np.full((H, W), self.hold, np.uint8)
        codes[darker], codes[lighter] = self.black, self.white
        self.write(codes)
        self.fire()
        self.level += darker
        self.level -= lighter
        return moving

    def settle(self, black):
        """Finish the picture."""
        for _ in range(self.depth):
            if not self.step(black):
                break


def supported(panel):
    return getattr(panel, "name", "") == "waveshare-4in2-v2" and not getattr(panel, "slot", 0)


def open_turbo(panel, flip=False):
    """Turbo for a WavesharePanel, whose driver it loads if need be."""
    if not supported(panel):
        raise RuntimeError('turbo is only for the Waveshare 4.2" V2')
    panel._load()
    return Turbo(panel._epd, flip)
