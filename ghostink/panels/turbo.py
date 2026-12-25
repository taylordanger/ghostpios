"""Turbo: driving the 4.2" V2's controller (an SSD1683) faster than it ships.

A normal refresh pushes every pixel all the way and then stops. Here the ink
gets short pushes instead, and the Pi remembers how far along each pixel is:

  pulse   one push, hard enough to finish the job (or nearly)
  nudge   several small ones. The picture can change its mind between any two,
          so movement shows at once, faint, and firms up over the next few

A dot changes early in its journey and finishes late. Stop as soon as it looks
right and it's still halfway across: a dot that had gone all the way over
before then can't be pulled all the way back, and whatever used to be there
stays faintly printed underneath. So a nudge is always finished off (`finish`
says how many that takes), which costs nothing: the dots that still have some
way to go travel along with the ones that are only starting.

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

Pushing is only half of it. Waveshare's driver has the chip switch its drive
voltages on for every refresh, which costs nearly a tenth of a second, more
than the push itself. They can simply be left on: `fire` asks for them once,
and after that only for the push. And only the part of the picture that
changed goes down the wire.

What the datasheet's text leaves open is found out on the panel itself: which
voltage is black (`boxes`, one look by a person), whether the speed byte is
where it seems to be and whether the chip will push without being switched on
again (`measure`, by timing pushes of nothing at all).
"""

import importlib
import math
import time

import numpy as np

W, H = 400, 300
HOLD, PLUS, MINUS = 0, 1, 2                       # a table's voltage codes: none, VSH1 (+15 V), VSL (-15 V)
RATE_HZ = {2: 50, 3: 75, 4: 100, 5: 125}          # what the speed byte should mean
STOCK_RATE = 2
MAX_PUSH_FRAMES = 40                              # nothing needs a longer push than this
BUSY_LIMIT_S = 4.0
CROSSING_MS = 115                                 # of push, all told, to take a dot right across in a cool room
WASTE_MS = 4                                      # of every push, getting going
REST_S = 4.0                                      # with nothing to push for this long, the drive goes off
_TURN = np.array([int(f"{i:08b}"[::-1], 2) for i in range(256)], np.uint8)          # a byte, back to front
_ONES = np.array([bin(i).count("1") for i in range(256)], np.uint8)


class PanelStuck(RuntimeError):
    """BUSY never cleared."""


def finish(push_ms):
    """How many pushes of that length it takes to be sure a dot's all the way over."""
    return max(2, math.ceil(CROSSING_MS / max(1.0, push_ms - WASTE_MS)))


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
    """The panel's controller, through Waveshare's driver object.

    Pictures go in as a (300, 400) array of bools, True for black, or already
    packed eight to a byte as (300, 50)."""

    def __init__(self, epd, flip=False):
        self.epd = epd
        self.flip = flip                          # mounted upside down
        self.io = importlib.import_module(type(epd).__module__.rsplit(".", 1)[0] + ".epdconfig")
        self.on = False
        self.powered = False
        self.quick = False                        # push without switching the drive on again: `measure` says if it can
        self.hz = 10_000_000
        self.driven_s = 0.0                       # how long the ink's been pushed, all told
        self.fired = 0.0                          # when it last was
        # Learned by `boxes`: codes are a pixel's (0x26, 0x24) bits as 0..3
        self.black = self.white = self.hold = None
        self.blocks = None
        self.frames, self.rate = 1, STOCK_RATE
        self.depth = 1
        self.planes = [np.zeros((H, W // 8), np.uint8)]          # how far along each pixel is, in binary, lowest bit first
        self.boxes_sent = 0
        self._ram, self._last = {}, None
        self.regions = [(0, 0, W // 8, H)]

    # -- talking to it ---------------------------------------------------------------------------------------------
    def cmd(self, c, *data):
        self.epd.send_command(c)
        if data:
            self.epd.send_data2(list(data))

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

    def enter(self, hz=None):
        self.hz = hz or self.hz
        if self.epd.Init_4Gray() == -1:           # Waveshare's own way in: resets, sets the voltages, loads a table
            raise RuntimeError("panel init failed (SPI not enabled?)")
        self.cmd(0x3C, 0x80)                      # leave the border alone
        self.speed(self.hz)
        self.on, self.powered = True, False
        self._last, self._ram = None, {}

    def leave(self):
        """Drive off. The next ordinary refresh resets the chip and its table with it."""
        if self.on:
            self.speed(4_000_000)
            self.rest()
            self.on = False

    def rest(self):
        """Drive off, picture and all else as they were. The next push switches it on again."""
        if self.powered:
            self.powered = False
            self.cmd(0x22, 0x83)
            self.cmd(0x20)
            self.wait()

    def idle(self):
        """Call now and then while there's nothing to push."""
        if self.powered and time.perf_counter() - self.fired > REST_S:
            self.rest()

    def load(self, blocks, frames, rate=STOCK_RATE):
        want = (tuple(blocks), frames, rate)
        if want != self._last:
            self.epd.send_command(0x32)
            self.epd.send_data2(list(table(blocks, frames, rate)))
            self._last = want
        self.frames, self.rate = frames, rate

    def _write(self, ram, plane):
        """One of the chip's two memories, packed: only what's different from what it holds."""
        old = self._ram.get(ram)
        for x0, y0, x1, y1 in self.regions:
            new = plane[y0:y1, x0:x1]
            if old is not None:
                diff = old[y0:y1, x0:x1] != new
                rows = np.flatnonzero(diff.any(axis=1))
                if not len(rows):
                    continue
                cols = np.flatnonzero(diff.any(axis=0))
                a, b, c, e = int(rows[0]), int(rows[-1]) + 1, int(cols[0]), int(cols[-1]) + 1
                new, y0, x0, y1, x1 = new[a:b, c:e], y0 + a, x0 + c, y0 + b, x0 + e
            self.cmd(0x44, x0, x1 - 1)
            self.cmd(0x45, y0 & 0xFF, y0 >> 8, (y1 - 1) & 0xFF, (y1 - 1) >> 8)
            self.cmd(0x4E, x0)
            self.cmd(0x4F, y0 & 0xFF, y0 >> 8)
            self.epd.send_command(ram)
            self.epd.send_data2(new.tobytes())
            self.boxes_sent += 1
        self._ram[ram] = plane

    def _power(self):
        self.cmd(0x22, 0xC0)                      # clock and drive voltages on, and they stay on
        self.cmd(0x20)
        self.wait()
        self.powered = True

    def fire(self):
        """Run the table once. Returns the seconds the chip was busy."""
        if not self.powered:
            self._power()
        # Show, by our table, and leave everything on after. The C in front asks for the voltages again:
        # they're already on, but it goes through the whole warm-up regardless.
        self.cmd(0x22, 0x0C if self.quick else 0xCC)
        self.cmd(0x20)
        s = self.wait()
        self.driven_s += s
        self.fired = time.perf_counter()
        return s

    # -- a photograph -------------------------------------------------------------------------------------------------
    def develop(self, shades):
        """Nothing quick about this one: the panel's own four greys, from Waveshare's table, a few seconds of it.

        `shades` is 300 rows of 400, from 0 for white to 3 for black. The planes come out as the driver's
        display_4Gray would make them, only it takes them a dot at a time. Leave first, and afterwards nobody can
        say where the ink's got to, so give it an ordinary full refresh before pushing it about again."""
        if self.epd.Init_4Gray() == -1:
            raise RuntimeError("panel init failed (SPI not enabled?)")
        if self.flip:
            shades = shades[::-1, ::-1]
        for ram, bright in ((0x24, (0, 2)), (0x26, (0, 1))):
            self.epd.send_command(ram)
            self.epd.send_data2(np.packbits((shades == bright[0]) | (shades == bright[1]), axis=1).tobytes())
        self.epd.TurnOnDisplay_4GRAY()

    # -- finding out ------------------------------------------------------------------------------------------------
    def _clock(self, rate, goes):
        """(seconds a frame, seconds of everything else), from tables of two lengths in which every pixel rests."""
        t = []
        for frames in (4, 24):
            self.load((HOLD,) * 4, frames, rate)
            t.append(min(self.fire() for _ in range(goes)))      # a busy Pi can only ever make it look slower
        frame = (t[1] - t[0]) / 20
        return frame, max(0.0, t[0] - 4 * frame)

    def measure(self, goes=4):
        """{"dead_ms", "was_ms", "quick", "frame_ms": {rate: ms}}, by timing pushes of nothing.

        `was_ms` is the dead time switching on for every push, `dead_ms` with
        it left on if this chip can (`quick`)."""
        driven = self.driven_s
        blank = np.zeros((H, W // 8), np.uint8)
        self._write(0x24, blank)
        self._write(0x26, blank.copy())
        self.quick = False
        stock, was = self._clock(STOCK_RATE, goes)
        if stock <= 0.0005:
            raise RuntimeError("the panel ignored the timing table")
        dead = was
        try:
            self.quick = True
            frame, d = self._clock(STOCK_RATE, goes)
            if abs(frame / stock - 1) < 0.15:     # the same push, so it's doing it
                dead = d
            else:
                self.quick = False
        except PanelStuck:                        # it wanted switching on after all. A reset, and the old way
            self.quick = False
            self.enter()
        good = {STOCK_RATE: stock * 1000}
        for rate in RATE_HZ:
            if rate != STOCK_RATE:
                frame, _ = self._clock(rate, goes)
                # a speed counts only if it really is quicker, about as much as it should be
                if abs(frame * RATE_HZ[rate] / (stock * RATE_HZ[STOCK_RATE]) - 1) < 0.25:
                    good[rate] = frame * 1000
        self.driven_s = driven                    # nothing was driven
        return {"dead_ms": dead * 1000, "was_ms": was * 1000, "quick": self.quick, "frame_ms": good}

    def boxes(self, ms_per_frame, push_ms=220):
        """On a white panel, push each quarter with a different pair of memory bits. One goes dark."""
        codes = np.zeros((H, W), np.uint8)
        for n in range(4):
            codes[(n // 2) * 150:(n // 2) * 150 + 150, (n % 2) * 200:(n % 2) * 200 + 200] = n
        if self.flip:
            codes = codes[::-1, ::-1]
        self.load((PLUS, MINUS, HOLD, HOLD), round(push_ms / ms_per_frame))
        self._write(0x24, np.packbits(codes & 1 != 0, axis=1))
        self._write(0x26, np.packbits(codes & 2 != 0, axis=1))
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
    def start(self, frames, rate, depth, window=None, shown=None):
        """The panel is white now, or showing `shown`. Each push is `frames` long; `depth` of them make black.

        `window` (x0, y0, x1, y1, with the x's on multiples of 8) is where most
        of the changes will be: it goes down the wire apart from its frame."""
        self.load(self.blocks, frames, rate)
        self.depth = depth
        already = self._packed(shown) if shown is not None else np.zeros((H, W // 8), np.uint8)
        self.planes = [already.copy() if depth >> i & 1 else np.zeros((H, W // 8), np.uint8) for i in range(depth.bit_length())]
        self.regions = [(0, 0, W // 8, H)]
        if window:
            x0, y0, x1, y1 = window
            if self.flip:
                x0, y0, x1, y1 = W - x1, H - y1, W - x0, H - y0
            x0, x1 = x0 // 8, x1 // 8
            self.regions = [r for r in ((x0, y0, x1, y1), (0, 0, W // 8, y0), (0, y1, W // 8, H), (0, y0, x0, y1), (x1, y0, W // 8, y1))
                            if r[0] < r[2] and r[1] < r[3]]

    def _packed(self, black):
        p = np.packbits(black, axis=1) if black.shape[1] == W else black
        return _TURN[p[::-1, ::-1]] if self.flip else p

    def _push(self, darker, lighter):
        # A pixel's two bits pick its program. The way the codes fall, one memory says who
        # gets darker and the other who gets lighter, and one of the two is written inside out.
        if self.black == 0:
            self._write(0x24, ~darker)
            self._write(0x26, lighter)
        else:
            self._write(0x24, darker)
            self._write(0x26, ~lighter)
        self.fire()

    def step(self, black):
        """One push towards a picture. Returns how many pixels were pushed."""
        want = self._packed(black)
        some = short = np.uint8(0)
        for i, p in enumerate(self.planes):
            some = some | p                       # not white yet
            short = short | (p ^ np.uint8(0xFF if self.depth >> i & 1 else 0))         # not black yet
        darker, lighter = want & short, ~want & some
        moving = int(_ONES[darker | lighter].sum())
        if not moving:
            return 0
        self._push(darker, lighter)
        carry, borrow = darker, lighter           # add one here, take one there
        for i, p in enumerate(self.planes):
            self.planes[i], carry, borrow = p ^ carry ^ borrow, p & carry, ~p & borrow
        return moving

    def settle(self, black):
        """Finish the picture."""
        for _ in range(self.depth):
            if not self.step(black):
                break

    def flash(self, black, push_ms, frame_ms, only=None):
        """Everything away from this picture and back towards it, in two long
        pushes. Or not everything: `only` is a packed mask of what.

        A flash, for when something should flash. It also shakes loose whatever
        a lot of short pushes have left behind. Each dot goes as far one way as
        the other, so it owes nothing after, and however far along it was it
        still is: `step` or `settle` finishes the picture."""
        want = self._packed(black)
        dark, light = want, ~want
        if only is not None:
            only = self._packed(only)
            dark, light = dark & only, light & only
        keep = self.frames, self.rate
        self.load(self.blocks, max(1, min(MAX_PUSH_FRAMES, round(push_ms / frame_ms))), self.rate)
        self._push(light, dark)
        self._push(dark, light)
        self.load(self.blocks, *keep)


def supported(panel):
    return getattr(panel, "name", "") == "waveshare-4in2-v2" and not getattr(panel, "slot", 0)


def open_turbo(panel, flip=False):
    """Turbo for a WavesharePanel, whose driver it loads if need be."""
    if not supported(panel):
        raise RuntimeError('turbo is only for the Waveshare 4.2" V2')
    panel._load()
    return Turbo(panel._epd, flip)
