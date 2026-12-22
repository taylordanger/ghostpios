"""A small I2C bus, straight on /dev/i2c-N, and the sensors that live on it.

No library needed: a combined write-then-read through the kernel's I2C_RDWR
call. Only the addresses below are ever touched, and a chip has to prove who
it is (its ID register, or a checksum over a reading) before it's believed.

  accelerometers  LIS3DH, ADXL345, MPU-6050 and family, LSM6DS3/DSO, MMA8451
  humidity        SHT4x, SHT3x, AHT10/20/21, BME280
"""

import ctypes
import logging
import os
import struct
import time

log = logging.getLogger("ghostink.senses")

I2C_RDWR = 0x0707
I2C_M_RD = 0x0001


class _Msg(ctypes.Structure):
    _fields_ = [("addr", ctypes.c_uint16), ("flags", ctypes.c_uint16), ("len", ctypes.c_uint16),
                ("buf", ctypes.POINTER(ctypes.c_uint8))]


class _Data(ctypes.Structure):
    _fields_ = [("msgs", ctypes.POINTER(_Msg)), ("nmsgs", ctypes.c_uint32)]


class Bus:
    def __init__(self, n=1):
        self.fd = os.open(f"/dev/i2c-{n}", os.O_RDWR)

    def xfer(self, addr, out=b"", n=0):
        """Write `out`, then read `n` bytes, as one transaction. OSError if nobody answers."""
        import fcntl
        msgs, keep = [], []
        if out:
            buf = (ctypes.c_uint8 * len(out))(*out)
            keep.append(buf)
            msgs.append(_Msg(addr, 0, len(out), buf))
        rbuf = None
        if n:
            rbuf = (ctypes.c_uint8 * n)()
            msgs.append(_Msg(addr, I2C_M_RD, n, rbuf))
        arr = (_Msg * len(msgs))(*msgs)
        fcntl.ioctl(self.fd, I2C_RDWR, _Data(arr, len(msgs)))
        return bytes(rbuf) if rbuf is not None else b""

    def reg(self, addr, reg, n=1):
        return self.xfer(addr, bytes([reg]), n)

    def put(self, addr, reg, *values):
        self.xfer(addr, bytes([reg, *values]))

    def close(self):
        os.close(self.fd)


def open_bus(n=1):
    try:
        return Bus(n)
    except OSError:
        return None


def crc8(data):
    """The Sensirion / Aosong checksum: polynomial 0x31, starting at 0xFF."""
    crc = 0xFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = ((crc << 1) ^ 0x31) & 0xFF if crc & 0x80 else (crc << 1) & 0xFF
    return crc


# ============================================================================================================
# Accelerometers: read() -> (x, y, z) in g, in the chip's own axes
class Accel:
    label = "accelerometer"

    def __init__(self, bus, addr):
        self.bus, self.addr = bus, addr
        self.start()

    def start(self):
        pass


class LIS3DH(Accel):
    label = "LIS3DH"
    where = ((0x18, 0x0F, (0x33,)), (0x19, 0x0F, (0x33,)))

    def start(self):
        self.bus.put(self.addr, 0x20, 0x57)          # 100 Hz, x y z on
        self.bus.put(self.addr, 0x23, 0x08)          # +-2 g, high resolution

    def read(self):
        return tuple(v / 16000 for v in struct.unpack("<3h", self.bus.reg(self.addr, 0x28 | 0x80, 6)))


class ADXL345(Accel):
    label = "ADXL345"
    where = ((0x53, 0x00, (0xE5,)), (0x1D, 0x00, (0xE5,)))

    def start(self):
        self.bus.put(self.addr, 0x31, 0x08)          # full resolution, +-2 g
        self.bus.put(self.addr, 0x2D, 0x08)          # measure

    def read(self):
        return tuple(v / 256 for v in struct.unpack("<3h", self.bus.reg(self.addr, 0x32, 6)))


class MPU6050(Accel):
    label = "MPU-6050"
    where = ((0x68, 0x75, (0x68, 0x70, 0x71, 0x73, 0x19)), (0x69, 0x75, (0x68, 0x70, 0x71, 0x73, 0x19)))

    def start(self):
        self.bus.put(self.addr, 0x6B, 0x00)          # wake up
        self.bus.put(self.addr, 0x1C, 0x00)          # +-2 g

    def read(self):
        return tuple(v / 16384 for v in struct.unpack(">3h", self.bus.reg(self.addr, 0x3B, 6)))


class LSM6DS(Accel):
    label = "LSM6DS"
    where = ((0x6A, 0x0F, (0x69, 0x6A, 0x6C)), (0x6B, 0x0F, (0x69, 0x6A, 0x6C)))

    def start(self):
        self.bus.put(self.addr, 0x10, 0x40)          # accelerometer 104 Hz, +-2 g

    def read(self):
        return tuple(v * 0.000061 for v in struct.unpack("<3h", self.bus.reg(self.addr, 0x28, 6)))


class MMA8451(Accel):
    label = "MMA8451"
    where = ((0x1D, 0x0D, (0x1A,)), (0x1C, 0x0D, (0x1A,)))

    def start(self):
        self.bus.put(self.addr, 0x2A, 0x00)          # standby, to change the range
        self.bus.put(self.addr, 0x0E, 0x00)          # +-2 g
        self.bus.put(self.addr, 0x2A, 0x21)          # 50 Hz, active

    def read(self):
        return tuple((v >> 2) / 4096 for v in struct.unpack(">3h", self.bus.reg(self.addr, 0x01, 6)))


ACCELS = (LIS3DH, ADXL345, MPU6050, LSM6DS, MMA8451)


def find_accel(bus):
    for cls in ACCELS:
        for addr, reg, ids in cls.where:
            try:
                if bus.reg(addr, reg, 1)[0] in ids:
                    return cls(bus, addr)
            except OSError:
                continue
    return None


# ============================================================================================================
# Humidity: read() -> (temperature C, relative humidity %)
class SHT4x:
    label = "SHT4x"
    addrs = (0x44, 0x45, 0x46)

    def __init__(self, bus, addr):
        self.bus, self.addr = bus, addr

    def read(self):
        self.bus.xfer(self.addr, b"\xFD")
        time.sleep(0.02)
        d = self.bus.xfer(self.addr, b"", 6)
        if crc8(d[0:2]) != d[2] or crc8(d[3:5]) != d[5]:
            raise OSError("checksum")
        t, h = struct.unpack(">H", d[0:2])[0], struct.unpack(">H", d[3:5])[0]
        return -45 + 175 * t / 65535, max(0.0, min(100.0, -6 + 125 * h / 65535))


class SHT3x:
    label = "SHT3x"
    addrs = (0x44, 0x45)

    def __init__(self, bus, addr):
        self.bus, self.addr = bus, addr

    def read(self):
        self.bus.xfer(self.addr, b"\x24\x00")
        time.sleep(0.025)
        d = self.bus.xfer(self.addr, b"", 6)
        if crc8(d[0:2]) != d[2] or crc8(d[3:5]) != d[5]:
            raise OSError("checksum")
        t, h = struct.unpack(">H", d[0:2])[0], struct.unpack(">H", d[3:5])[0]
        return -45 + 175 * t / 65535, 100 * h / 65535


class AHT20:
    label = "AHT20"
    addrs = (0x38,)

    def __init__(self, bus, addr):
        self.bus, self.addr = bus, addr
        self.checked = None                          # AHT10 sends no checksum byte
        if not self.bus.xfer(addr, b"", 1)[0] & 0x08:
            self.bus.xfer(addr, b"\xBE\x08\x00")     # calibrate
            time.sleep(0.02)

    def read(self):
        self.bus.xfer(self.addr, b"\xAC\x33\x00")
        time.sleep(0.09)
        d = self.bus.xfer(self.addr, b"", 7)
        if d[0] & 0x80 or not d[0] & 0x08:
            raise OSError("not ready")
        if self.checked is None:
            self.checked = crc8(d[:6]) == d[6]
        elif self.checked and crc8(d[:6]) != d[6]:
            raise OSError("checksum")
        h = (d[1] << 12) | (d[2] << 4) | (d[3] >> 4)
        t = ((d[3] & 0x0F) << 16) | (d[4] << 8) | d[5]
        return t / 1048576 * 200 - 50, h / 1048576 * 100


class BME280:
    label = "BME280"
    addrs = (0x76, 0x77)

    def __init__(self, bus, addr):
        self.bus, self.addr = bus, addr
        if bus.reg(addr, 0xD0, 1)[0] != 0x60:        # a BMP280 (0x58) has no humidity
            raise OSError("not a BME280")
        c = bus.reg(addr, 0x88, 26)
        self.t1, self.t2, self.t3 = struct.unpack("<Hhh", c[:6])
        self.h1 = c[25]
        e = bus.reg(addr, 0xE1, 7)
        self.h2, self.h3 = struct.unpack("<hB", e[:3])
        self.h4 = (struct.unpack("b", e[3:4])[0] << 4) | (e[4] & 0x0F)
        self.h5 = (struct.unpack("b", e[5:6])[0] << 4) | (e[4] >> 4)
        self.h6 = struct.unpack("b", e[6:7])[0]

    def read(self):
        self.bus.put(self.addr, 0xF2, 0x01)          # humidity x1
        self.bus.put(self.addr, 0xF4, 0x25)          # temperature x1, pressure x1, one reading
        time.sleep(0.02)
        d = self.bus.reg(self.addr, 0xF7, 8)
        raw_t = (d[3] << 12) | (d[4] << 4) | (d[5] >> 4)
        raw_h = (d[6] << 8) | d[7]
        a = (raw_t / 16384 - self.t1 / 1024) * self.t2
        b = (raw_t / 131072 - self.t1 / 8192) ** 2 * self.t3
        fine = a + b
        h = fine - 76800
        h = ((raw_h - (self.h4 * 64 + self.h5 / 16384 * h))
             * (self.h2 / 65536 * (1 + self.h6 / 67108864 * h * (1 + self.h3 / 67108864 * h))))
        h *= 1 - self.h1 * h / 524288
        return fine / 5120, max(0.0, min(100.0, h))


# SHT4x and SHT3x share an address; each ignores (or garbles) the other's command, so the checksum decides.
AIRS = (SHT4x, SHT3x, AHT20, BME280)


def find_air(bus):
    for cls in AIRS:
        for addr in cls.addrs:
            try:
                s = cls(bus, addr)
                t, h = s.read()
                if cls is AHT20 and h <= 0:          # a PCF8574 also answers at 0x38
                    continue
                if -40 <= t <= 85 and 0 <= h <= 100:
                    return s
            except OSError:
                continue
    return None


class KernelDHT:
    """A DHT11/DHT22 read by Linux's own driver (dtoverlay=dht11,gpiopin=N)."""

    label = "DHT"

    def __init__(self, path):
        self.path = path

    @classmethod
    def find(cls, root="/sys/bus/iio/devices"):
        import glob
        for dev in sorted(glob.glob(root + "/iio:device*")):
            if os.path.exists(dev + "/in_humidityrelative_input"):
                return cls(dev)
        return None

    def read(self):
        for tries in range(4):                       # it misses a beat now and then
            try:
                with open(self.path + "/in_temp_input") as fh:
                    t = int(fh.read()) / 1000
                with open(self.path + "/in_humidityrelative_input") as fh:
                    h = int(fh.read()) / 1000
                return t, h
            except (OSError, ValueError):
                if tries == 3:
                    raise OSError("the DHT didn't answer") from None
                time.sleep(1.2)
