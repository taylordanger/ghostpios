"""Live Pi numbers for the HUD, the clock card and the stats app."""

import os
import shutil
import socket
import time


class SysInfo:
    def __init__(self):
        self._cpu_prev = None
        self.cpu = 0.0
        self.mem = (0, 1)
        self.temp = None
        self.disk = (0, 1)
        self.room = None                # what's free where your files are, in bytes
        self.read_only = False          # what Linux does to a card that's started making mistakes
        self.ip = None
        self.updated = 0
        self.update()

    def update(self):
        self.cpu = self._cpu()
        self.mem = self._mem()
        self.temp = self._temp()
        du = shutil.disk_usage("/")
        self.disk = (du.used, du.total)
        home = os.statvfs(os.path.expanduser("~"))
        self.room, self.read_only = home.f_bavail * home.f_frsize, bool(home.f_flag & os.ST_RDONLY)
        self.ip = self._ip()
        self.updated = time.monotonic()

    def _cpu(self):
        try:
            with open("/proc/stat") as fh:
                parts = [int(v) for v in fh.readline().split()[1:]]
        except OSError:
            return 0.0
        idle, total = parts[3] + (parts[4] if len(parts) > 4 else 0), sum(parts)
        prev, self._cpu_prev = self._cpu_prev, (idle, total)
        if not prev or total == prev[1]:
            return self.cpu
        return max(0.0, min(1.0, 1 - (idle - prev[0]) / (total - prev[1])))

    @staticmethod
    def _mem():
        info = {}
        try:
            with open("/proc/meminfo") as fh:
                for line in fh:
                    k, v = line.split(":", 1)
                    info[k] = int(v.split()[0]) * 1024
        except OSError:
            return (0, 1)
        total = info.get("MemTotal", 1)
        return (total - info.get("MemAvailable", total), total)

    @staticmethod
    def _temp():
        try:
            with open("/sys/class/thermal/thermal_zone0/temp") as fh:
                return int(fh.read().strip()) / 1000
        except (OSError, ValueError):
            return None

    @staticmethod
    def _ip():
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("10.255.255.255", 1))   # no packet is sent; this just picks the route
            ip = s.getsockname()[0]
            s.close()
            return None if ip.startswith("127.") else ip
        except OSError:
            return None

    @staticmethod
    def uptime():
        try:
            with open("/proc/uptime") as fh:
                secs = int(float(fh.read().split()[0]))
        except OSError:
            return "?"
        h, m = divmod(secs // 60, 60)
        return f"{h}h {m:02d}m" if h < 48 else f"{h // 24} days"


def human(n):
    for unit in ("B", "K", "M", "G", "T"):
        if n < 1024 or unit == "T":
            return f"{n:.1f}{unit}" if unit in ("G", "T") else f"{n:.0f}{unit}"
        n /= 1024
