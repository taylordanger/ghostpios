"""A pretend SSD1683 and the ink in front of it, behind Waveshare's epdconfig.

Takes the real driver's bytes. Keeps the two memories, the window being
written, the timing table and the power state, holds BUSY for as long as the
table says, and moves the ink. What the real chip leaves us to find out is a
setting here: which voltage is black, which way round the four programs go,
whether the speed byte works, and what it does when asked to push without
being switched on again (`quick`: "yes", or it "ignores" that, or "hangs", or
takes just as long and pushes "nothing").

After every push it swaps its two memories over. So does the real one: it's
how a quick refresh that only sends the new picture still knows the old one.
For two versions this file didn't, and the tests passed while a real panel
filled up with other people's rectangles. `swaps=False` for one that doesn't.

Its own quick refresh moves only the dots that differ between the two memories,
so somebody who leaves the wrong picture in one of them can see it.

Anything a careful driver shouldn't do is written down in `sins`.
"""

import time

import numpy as np

W, H = 400, 300
HZ = {1: 25, 2: 50, 3: 75, 4: 100, 5: 125}
RAILS = {0x03: [0x17], 0x04: [0x41, 0xA8, 0x32], 0x2C: [0x30], 0x3F: [0x07]}      # what Waveshare's driver sets
WINDOW = {0x44: 2, 0x45: 4, 0x4E: 1, 0x4F: 2}                                     # commands that say where to write


class Chip:
    def __init__(self, plus_black=True, backwards=True, rate_works=True, dead_ms=25, quick_ms=4, quick="yes",
                 black_ms=130, waste_ms=0, full_s=0.02, partial_s=0.02, swaps=True):
        self.plus_black, self.backwards, self.rate_works, self.quick = plus_black, backwards, rate_works, quick
        self.dead, self.quick_dead, self.black_ms = dead_ms / 1000, quick_ms / 1000, black_ms
        self.full_s, self.partial_s = full_s, partial_s
        self.waste_ms = waste_ms                                 # of every push, before the ink gets going
        self.swaps = swaps                                       # the two memories change places after every push
        self.ink = np.zeros((H, W), np.float32)                  # 0 white, 1 black
        self.charge = np.zeros((H, W), np.float32)               # ms of push, signed, since the chip last moved that dot itself
        self.ram = {0x24: np.full((H, W // 8), 255, np.uint8), 0x26: np.full((H, W // 8), 255, np.uint8)}
        self.cmd, self.args, self.dc = None, [], 1
        self.busy_until, self.deaf = 0.0, False
        self.seq = 0
        self.sins, self.fulls, self.partials, self.shows, self.speeds = [], [], 0, 0, []
        self.sent = 0                                            # bytes of picture
        self.switched_on = 0
        self.stuck = False
        self.worst = 0.0
        self._reset()

    def bits(self, ram):
        return np.unpackbits(self.ram[ram], axis=1).astype(bool)

    # -- the wire ----------------------------------------------------------------------------------------------
    def digital_write(self, pin, value):
        if pin == 25:
            self.dc = value
        elif pin == 17 and value == 0:
            self._reset()

    def digital_read(self, pin):
        return 1 if self.stuck or time.perf_counter() < self.busy_until else 0

    def write(self, data):
        if self.digital_read(24):
            self.sins.append(f"spoke while busy, after {self.cmd:#x}")
        if self.dc == 0:
            self._finish()
            self.cmd, self.args = data[0], []
            if self.cmd == 0x20:
                self._go()
            elif self.cmd == 0x12:
                self._reset()
        elif self.cmd in self.ram:
            self._picture(np.frombuffer(bytes(data), np.uint8))
        else:
            self.args += list(data)
            if self.cmd == 0x22:
                self.seq = data[0]
            elif len(self.args) == WINDOW.get(self.cmd):
                a = self.args
                if self.cmd == 0x44:
                    self.wx = a[0], a[1]
                elif self.cmd == 0x45:
                    self.wy = a[0] | a[1] << 8, a[2] | a[3] << 8
                elif self.cmd == 0x4E:
                    self.x = a[0]
                else:
                    self.y = a[0] | a[1] << 8

    def _picture(self, data):
        (x0, x1), (y0, y1) = self.wx, self.wy
        if not (0 <= x0 <= self.x <= x1 < W // 8 and 0 <= y0 <= self.y <= y1 < H):
            self.sins.append(f"started writing outside its window: {self.x},{self.y} in {self.wx} {self.wy}")
            return
        wide = x1 - x0 + 1
        at = (self.y - y0) * wide + self.x - x0
        box = self.ram[self.cmd][y0:y1 + 1, x0:x1 + 1].reshape(-1).copy()
        if at + len(data) > len(box):
            self.sins.append("wrote past the end of its window")
            data = data[:len(box) - at]
        box[at:at + len(data)] = data
        self.ram[self.cmd][y0:y1 + 1, x0:x1 + 1] = box.reshape(-1, wide)
        self.sent += len(data)
        at = (at + len(data)) % len(box)
        self.x, self.y = x0 + at % wide, y0 + at // wide

    def _finish(self):
        if self.cmd == 0x32:
            if len(self.args) != 227:
                self.sins.append(f"a table of {len(self.args)} bytes")
            self.lut = self.args
        elif self.cmd in RAILS and self.args != RAILS[self.cmd]:
            self.sins.append(f"changed a voltage: {self.cmd:#x} {self.args}")
        elif self.cmd in WINDOW and len(self.args) != WINDOW[self.cmd]:
            self.sins.append(f"half a window: {self.cmd:#x} {self.args}")

    def _reset(self):
        self.lut, self.powered = None, False
        self.wx, self.wy, self.x, self.y = (0, W // 8 - 1), (0, H - 1), 0, 0
        self.stuck = False

    def _busy(self, s):
        self.busy_until = time.perf_counter() + s

    # -- the ink --------------------------------------------------------------------------------------------------
    def _go(self):
        if self.seq == 0xC0:
            self.powered = True
            self.switched_on += 1
            self._busy(self.dead)
        elif self.seq == 0x83:
            self.powered = False
            self._busy(0.004)
        elif self.seq == 0xF7:                                   # its own table, out of its own memory
            self.lut = None
            self.ink = (~self.bits(0x24)).astype(np.float32)
            self.charge[:] = 0
            self.fulls.append(self.bits(0x24))
            self._busy(self.full_s)
        elif self.seq == 0xFF:                                   # the quick one
            self.lut = None
            new = ~self.bits(0x24)
            moved = new == self.bits(0x26)
            self.ink[moved] = new[moved]
            self.charge[moved] = 0                               # it brought them back: that's them even, near enough
            self.partials += 1
            self._busy(self.partial_s)
            if self.swaps:
                self.ram[0x24], self.ram[0x26] = self.ram[0x26], self.ram[0x24]
            else:
                self.ram[0x26] = self.ram[0x24].copy()
        elif self.seq in (0x0C, 0xCC, 0xCF):
            if self.lut is None:
                self.sins.append("showed by a table it hasn't got")
                return
            if self.seq != 0xCF and not self.powered:
                self.sins.append("showed with the drive off")
            quick = self.seq == 0x0C
            if quick and self.quick in ("ignores", "hangs"):
                self.stuck = self.quick == "hangs"
                return
            self.shows += 1
            self._table(self.quick_dead if quick else self.dead, push=not quick or self.quick == "yes")
            if self.swaps:
                self.ram[0x24], self.ram[0x26] = self.ram[0x26], self.ram[0x24]
        else:
            self.sins.append(f"unknown sequence {self.seq:#x}")

    def _table(self, dead, push=True):
        t = self.lut
        rows = [[t[(b * 6 + g) * 7:(b * 6 + g) * 7 + 7] for g in range(6)] for b in range(5)]
        if self.deaf:
            return self._busy(0.05)
        t0 = time.perf_counter()
        hz = HZ[t[224]] if self.rate_works else 50
        frame = 1000 / hz
        total = sum((p & 63) for g in rows[0] for p in g[1:5])
        code = self.bits(0x24).astype(int) + 2 * self.bits(0x26)
        for b in range(1, 5):
            at = code == ((4 - b) if self.backwards else (b - 1))
            for g in rows[b]:
                for p in g[1:5]:
                    volts, ms = p >> 6, (p & 63) * frame
                    if volts and ms and push:
                        sign = 1 if (volts == 1) == self.plus_black else -1
                        self.ink[at] = np.clip(self.ink[at] + sign * max(0, ms - self.waste_ms) / self.black_ms, 0, 1)
                        self.charge[at] += sign * ms
        self.worst = max(self.worst, float(np.abs(self.charge).max()))
        self.busy_until = t0 + dead + total * frame / 1000


def install(epdconfig, chip):
    """Put the chip on the end of a fake epdconfig (see fake_epdconfig.py)."""
    epdconfig.digital_write = chip.digital_write
    epdconfig.digital_read = chip.digital_read
    epdconfig.spi_writebyte = chip.write
    epdconfig.spi_writebyte2 = chip.write

    class Spi:
        def __setattr__(self, name, value):
            chip.speeds.append(value)
            object.__setattr__(self, name, value)
        max_speed_hz = 4_000_000
    epdconfig.SPI = Spi()
