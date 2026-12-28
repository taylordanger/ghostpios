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
changed goes down the wire (`_write` has the catch: the chip swaps its two
memories over after every push).

What the datasheet's text leaves open is found out on the panel itself: which
way is black (`either`, one look by a person), whether the speed byte is where
it seems to be and whether the chip will push without being switched on again
(`measure`, by timing pushes of nothing at all).
"""

import importlib
import math
import time

import numpy as np

W, H = 400, 300
HOLD, PLUS, MINUS = 0, 1, 2                       # a table's voltage codes: none, VSH1 (+15 V), VSL (-15 V)
# The four pixel programs. A pixel's two bits pick one. Both set or both clear gets the first or the last, so
# that's a push, one way or the other. One of each gets one in the middle: a rest, whichever of them is set.
PROGRAMS = (PLUS, HOLD, HOLD, MINUS)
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
        # Both bits set is a push towards black, going by where the pushes end up in Waveshare's table of greys.
        # `either` lets someone make sure.
        self.black = 1
        self.frames, self.rate = 1, STOCK_RATE
        self.pushing = False                      # there's a push on its way that nobody's waited for yet
        self.takes = {}                           # how long they turn out to be, chip and all
        self.depth = 1
        self.planes = [np.zeros((H, W // 8), np.uint8)]          # how far along each pixel is, in binary, lowest bit first
        self._sent = self._last = None            # the two memories, and the table, as they last went down the wire
        self.regions = [(0, 0, W // 8, H)]

    # -- talking to it ---------------------------------------------------------------------------------------------
    def cmd(self, c, *data):
        self.done()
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
        self.on, self.powered, self.pushing = True, False, False
        self._last = self._sent = None

    def slip_in(self, hz=None):
        """`enter`, for a chip that's awake and has just finished a refresh of its own. No reset, which costs Waveshare's
        driver a fifth of a second: this only sends what's different, and the voltages are the driver's again."""
        volts = getattr(self.epd, "LUT_ALL", ())[227:]
        if len(volts) != 6:                       # not the driver this was written against
            return self.enter(hz)
        self.hz = hz or self.hz
        self.pushing = False
        self.wait()
        self.speed(self.hz)
        self.cmd(0x21, 0x00, 0x00)                # both memories count
        self.cmd(0x3C, 0x80)
        self.cmd(0x0C, 0x8B, 0x9C, 0xA4, 0x0F)    # how gently the drive starts up, as Init_4Gray has it
        for c, volt in ((0x3F, volts[:1]), (0x03, volts[1:2]), (0x04, volts[2:5]), (0x2C, volts[5:])):
            self.cmd(c, *volt)
        self.on, self.powered = True, False
        self._last = self._sent = None

    def prime(self):
        """Get what's slow over with ahead of the first push: both memories full of nothing to do, and the drive on."""
        rest = np.zeros((H, W // 8), np.uint8)
        self._write(rest, ~rest)
        if not self.powered:
            self._power()

    def blank(self):
        """A push of nothing at all. Returns how long it took."""
        rest = np.zeros((H, W // 8), np.uint8)
        self._write(rest, ~rest)
        self.fire()
        return self.done()

    def leave(self):
        """Drive off. The next ordinary refresh resets the chip and its table with it."""
        if self.on:
            self.speed(4_000_000)
            self.rest()
            self.on = False

    def rest(self):
        """Drive off, picture as it was. The next push switches it on again, and sends everything afresh."""
        if self.powered:
            self.powered, self._sent = False, None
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
            self.cmd(0x32, *table(blocks, frames, rate))
            self._last = want
        self.frames, self.rate = frames, rate

    def _write(self, first, second):
        """The chip's two memories, packed: in each region, the box round what's different from last time.

        The same box for both, even if only one of them has anything new in it. After every push the chip swaps
        its memories over ("RAM ping-pong", an option in the datasheet, and switched on in this panel): that's how,
        on an ordinary quick refresh, it still knows what it showed before. So outside the box the bits are the
        right ones in the wrong memories. A push is two bits alike and a rest is two that differ, so that makes no
        odds, but update one memory without the other and it does."""
        old, self._sent = self._sent, (first, second)
        for x0, y0, x1, y1 in self.regions:
            if old is not None:
                diff = (old[0][y0:y1, x0:x1] ^ first[y0:y1, x0:x1]) | (old[1][y0:y1, x0:x1] ^ second[y0:y1, x0:x1])
                rows = np.flatnonzero(diff.any(axis=1))
                if not len(rows):
                    continue
                cols = np.flatnonzero(diff.any(axis=0))
                x0, y0, x1, y1 = x0 + int(cols[0]), y0 + int(rows[0]), x0 + int(cols[-1]) + 1, y0 + int(rows[-1]) + 1
            for ram, plane in ((0x24, first), (0x26, second)):
                self.cmd(0x44, x0, x1 - 1)
                self.cmd(0x45, y0 & 0xFF, y0 >> 8, (y1 - 1) & 0xFF, (y1 - 1) >> 8)
                self.cmd(0x4E, x0)
                self.cmd(0x4F, y0 & 0xFF, y0 >> 8)
                self.epd.send_command(ram)
                self.epd.send_data2(plane[y0:y1, x0:x1].tobytes())

    def _power(self):
        self.cmd(0x22, 0xC0)                      # clock and drive voltages on, and they stay on
        self.cmd(0x20)
        self.wait()
        self.powered = True

    def fire(self):
        """Run the table once. Doesn't hang about for it: `done` does that, and whoever next wants the chip."""
        self.done()
        if not self.powered:
            self._power()
        # Show, by our table, and leave everything on after. The C in front asks for the voltages again:
        # they're already on, but it goes through the whole warm-up regardless.
        self.cmd(0x22, 0x0C if self.quick else 0xCC)
        self.cmd(0x20)
        self.fired = time.perf_counter()
        pin, read = self.epd.busy_pin, self.io.digital_read
        while not read(pin) and time.perf_counter() - self.fired < 0.002:           # it takes a moment to come up
            pass
        self.pushing = True

    def done(self):
        """Until the push that's on its way is over, if there is one. Returns the seconds it took, all told."""
        if not self.pushing:
            return 0.0
        self.pushing = False
        pin, read, how = self.epd.busy_pin, self.io.digital_read, (self.frames, self.rate, self.quick)
        early = read(pin)
        while read(pin):
            if time.perf_counter() - self.fired > BUSY_LIMIT_S:
                raise PanelStuck("the panel stopped answering")
            time.sleep(0.0003)
        s = time.perf_counter() - self.fired
        if early:                                 # we were there when it finished, so that's how long they are
            self.takes[how] = s
        else:
            s = min(s, self.takes.get(how, s))
        self.driven_s += s
        return s

    def nearly(self, s):
        """Sleep until the push that's on its way has only this many seconds to go. The first of a kind gets seen
        right out, and after that we know."""
        takes = self.takes.get((self.frames, self.rate, self.quick))
        if self.pushing and takes is None:
            self.done()
        elif self.pushing:
            time.sleep(max(0.0, self.fired + takes - s - time.perf_counter()))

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
            t.append(min((self.fire(), self.done())[1] for _ in range(goes)))         # a busy Pi can only ever make it look slower
        frame = (t[1] - t[0]) / 20
        return frame, max(0.0, t[0] - 4 * frame)

    def measure(self, goes=4):
        """{"dead_ms", "was_ms", "quick", "frame_ms": {rate: ms}}, by timing pushes of nothing.

        `was_ms` is the dead time switching on for every push, `dead_ms` with
        it left on if this chip can (`quick`)."""
        driven = self.driven_s
        blank = np.zeros((H, W // 8), np.uint8)
        self._write(blank, blank)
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

    def either(self, one, other):
        """Which way is black? After `start` on a white panel: push `one` all the way towards what we take for
        black, and `other` all the way towards white. White can't get any whiter, so only one of the two turns up,
        and which one says whether `self.black` is right."""
        one, other = self._packed(one), self._packed(other)
        for _ in range(self.depth):
            self._push(one, other)

    # -- moving pictures ----------------------------------------------------------------------------------------------
    def start(self, frames, rate, depth, window=None, shown=None):
        """The panel is white now, or showing `shown`. Each push is `frames` long; `depth` of them make black.

        `window` (x0, y0, x1, y1, with the x's on multiples of 8) is where most
        of the changes will be: it goes down the wire apart from its frame."""
        self.load(PROGRAMS, frames, rate)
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
        ones, zeros = (darker, lighter) if self.black else (lighter, darker)
        self._write(ones, ~zeros)                 # both bits set for the ones, both clear for the zeros, one of each for the rest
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
        """Everything away from this picture and back to it, in two long
        pushes. Or not everything: `only` is a packed mask of what.

        A flash, for when something should flash. It also shakes loose whatever
        a lot of short pushes have left behind. One of its pushes is as long as
        a few ordinary ones and counts as that many, so the books still balance.
        A dot that hasn't got where it's going yet doesn't turn back: it carries
        on, if it has that far to go. If not it sits this out, since pushed past
        the end it would look finished before it was, and leave a speck behind
        if it was called back."""
        want = np.unpackbits(self._packed(black), axis=1) > 0
        at = sum(np.unpackbits(p, axis=1).astype(np.int8) << i for i, p in enumerate(self.planes))         # how far along they all are
        there = at == np.where(want, self.depth, 0)
        if only is not None:
            there &= np.unpackbits(self._packed(only), axis=1) > 0
        n = max(1, min(self.depth, MAX_PUSH_FRAMES // self.frames, math.ceil(push_ms / (self.frames * frame_ms) - 0.1)))
        keep = self.frames, self.rate
        self.load(PROGRAMS, n * self.frames, self.rate)
        for to in (want ^ there, want):
            darker, lighter = to & (at <= self.depth - n), ~to & (at >= n)
            self._push(np.packbits(darker, axis=1), np.packbits(lighter, axis=1))
            at = at + np.int8(n) * darker - np.int8(n) * lighter
        self.planes = [np.packbits(at >> i & 1, axis=1) for i in range(len(self.planes))]
        self.load(PROGRAMS, *keep)


def supported(panel):
    return getattr(panel, "name", "") == "waveshare-4in2-v2" and not getattr(panel, "slot", 0)


def open_turbo(panel, flip=False):
    """Turbo for a WavesharePanel, whose driver it loads if need be."""
    if not supported(panel):
        raise RuntimeError('turbo is only for the Waveshare 4.2" V2')
    panel._load()
    return Turbo(panel._epd, flip)
