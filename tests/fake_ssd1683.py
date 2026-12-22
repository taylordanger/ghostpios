"""A pretend SSD1683 and the ink in front of it, behind Waveshare's epdconfig.

Takes the real driver's bytes. Keeps the two memories, the timing table and the
power state, holds BUSY for as long as the table says, and moves the ink. What
the real chip leaves us to find out is a setting here: which voltage is black,
which way round the four programs go, and whether the speed byte works.
Anything a careful driver shouldn't do is written down in `sins`.
"""

import time

import numpy as np

W, H = 400, 300
HZ = {1: 25, 2: 50, 3: 75, 4: 100, 5: 125}
RAILS = {0x03: [0x17], 0x04: [0x41, 0xA8, 0x32], 0x2C: [0x30], 0x3F: [0x07]}      # what Waveshare's driver sets


class Chip:
    def __init__(self, plus_black=True, backwards=True, rate_works=True, dead_ms=8, black_ms=130, full_s=0.02):
        self.plus_black, self.backwards, self.rate_works = plus_black, backwards, rate_works
        self.dead, self.black_ms, self.full_s = dead_ms / 1000, black_ms, full_s
        self.ink = np.zeros((H, W), np.float32)                  # 0 white, 1 black
        self.charge = np.zeros((H, W), np.float32)               # ms of push, signed, since the last full refresh
        self.ram = {0x24: np.ones((H, W), bool), 0x26: np.ones((H, W), bool)}
        self.lut, self.powered, self.busy_until, self.deaf = None, False, 0.0, False
        self.cmd, self.args, self.y, self.dc = None, [], 0, 1
        self.seq = 0
        self.sins, self.fulls, self.shows, self.speeds = [], [], 0, []
        self.stuck = False
        self.worst = 0.0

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
            rows = np.unpackbits(np.frombuffer(bytes(data), np.uint8)).reshape(-1, W).astype(bool)
            if self.y + len(rows) > H:
                self.sins.append("wrote past the end of the memory")
            self.ram[self.cmd][self.y:self.y + len(rows)] = rows
        else:
            self.args += list(data)
            if self.cmd == 0x22:
                self.seq = data[0]
            elif self.cmd == 0x4F and len(self.args) == 2:
                self.y = self.args[0] | self.args[1] << 8

    def _finish(self):
        if self.cmd == 0x32:
            if len(self.args) != 227:
                self.sins.append(f"a table of {len(self.args)} bytes")
            self.lut = self.args
        elif self.cmd in RAILS and self.args != RAILS[self.cmd]:
            self.sins.append(f"changed a voltage: {self.cmd:#x} {self.args}")

    def _reset(self):
        self.lut, self.powered, self.y = None, False, 0

    def _busy(self, s):
        self.busy_until = time.perf_counter() + s

    # -- the ink --------------------------------------------------------------------------------------------------
    def _go(self):
        if self.seq == 0xC0:
            self.powered = True
            self._busy(0.004)
        elif self.seq == 0x83:
            self.powered = False
            self._busy(0.004)
        elif self.seq in (0xF7, 0xFF):                           # its own table, out of its own memory
            self.lut = None
            self.ink = (~self.ram[0x24]).astype(np.float32)
            self.charge[:] = 0
            self.fulls.append(self.ram[0x24].copy())
            self._busy(self.full_s)
        elif self.seq in (0xCC, 0xCF):
            if self.lut is None:
                self.sins.append("showed by a table it hasn't got")
                return
            if self.seq == 0xCC and not self.powered:
                self.sins.append("showed with the drive off")
            self.shows += 1
            self._table()
        else:
            self.sins.append(f"unknown sequence {self.seq:#x}")

    def _table(self):
        t = self.lut
        rows = [[t[(b * 6 + g) * 7:(b * 6 + g) * 7 + 7] for g in range(6)] for b in range(5)]
        if self.deaf:
            return self._busy(0.05)
        hz = HZ[t[224]] if self.rate_works else 50
        frame = 1000 / hz
        total = sum((p & 63) for g in rows[0] for p in g[1:5])
        code = self.ram[0x24].astype(int) + 2 * self.ram[0x26]
        for b in range(1, 5):
            at = code == ((4 - b) if self.backwards else (b - 1))
            for g in rows[b]:
                for p in g[1:5]:
                    volts, ms = p >> 6, (p & 63) * frame
                    if volts and ms:
                        sign = 1 if (volts == 1) == self.plus_black else -1
                        self.ink[at] = np.clip(self.ink[at] + sign * ms / self.black_ms, 0, 1)
                        self.charge[at] += sign * ms
        self.worst = max(self.worst, float(np.abs(self.charge).max()))
        self._busy(self.dead + total * frame / 1000)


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
