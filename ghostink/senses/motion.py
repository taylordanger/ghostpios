"""How the thing is being held: posture and gestures out of an accelerometer.

  shake       a few hard back-and-forths: clears the ghosting
  facedown    laid on its face and left there: the panel sleeps
  lift        picked up again after lying still (or face down): it wakes
  flip        turned upside down for a second: the picture turns over
  tilt-right  a quick lean right and back: next page (tilt-left: the one before)

The chip can be mounted any way round. Two poses teach it which way is up:
flat on the table, screen to the ceiling; then standing the way you read it.
"""

import json
import math
import os
from collections import deque


def _path():
    return os.path.join(os.path.expanduser("~/.local/share/ghostink/senses"), "motion.json")


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def unit(a):
    n = math.sqrt(dot(a, a)) or 1.0
    return tuple(x / n for x in a)


class Frame:
    """The chip's axes turned into the screen's: right, up, and out of the glass."""

    def __init__(self, right=(1, 0, 0), up=(0, 1, 0), out=(0, 0, 1)):
        self.right, self.up, self.out = right, up, out

    @classmethod
    def taught(cls, flat, standing):
        """From the reading lying flat face up, and the reading standing up."""
        out = unit(flat)
        s = unit(standing)
        side = dot(s, out)
        up = tuple(a - side * b for a, b in zip(s, out))
        if dot(up, up) < 0.1:
            raise ValueError("those two poses look the same")
        up = unit(up)
        return cls(cross(up, out), up, out)

    @classmethod
    def load(cls):
        try:
            with open(_path(), encoding="utf-8") as fh:
                d = json.load(fh)
            return cls(*(tuple(float(v) for v in d[k]) for k in ("right", "up", "out")))
        except (OSError, ValueError, KeyError, TypeError):
            return cls()

    @staticmethod
    def exists():
        return os.path.exists(_path())

    def save(self):
        os.makedirs(os.path.dirname(_path()), exist_ok=True)
        with open(_path(), "w", encoding="utf-8") as fh:
            json.dump({"right": self.right, "up": self.up, "out": self.out}, fh)

    def turn(self, a):
        return dot(a, self.right), dot(a, self.up), dot(a, self.out)


class Gestures:
    """feed(t, (x, y, z)) in g -> a list of gestures that just happened."""

    SHAKE_G, SHAKE_TURNS, SHAKE_WINDOW = 1.1, 4, 1.2
    STILL_G = 0.06                  # wobble under this counts as lying still
    FACE_S, FLIP_S = 1.5, 1.2
    REST_S = 20.0                   # still this long, then moved = picked up
    LEAN, LEAN_BACK = 0.42, 0.2     # sideways lean that starts a tilt, and where it ends
    LEAN_MIN_S, LEAN_MAX_S = 0.12, 0.9
    TOO_ROUGH_G = 0.9

    def __init__(self, frame=None):
        self.frame = frame or Frame()
        self.g = None                # slow average: gravity
        self.pose = (0.0, 0.0, 1.0)  # gravity in the screen's axes
        self.jolt = 0.0              # how far the last sample was from gravity, in g
        self.peak = 0.0
        self.trace = deque(maxlen=750)          # (t, jolt): the seismograph's last half minute
        self.down = False            # lying on its face
        self.flipped = False
        self._turns = deque()
        self._way = None
        self._face_t = self._flip_t = self._lean = None
        self._still_t = None
        self._quiet_until = 0.0
        self._hard = -9.0            # when it was last knocked about: too rough to be a tilt

    def feed(self, t, a):
        out = []
        if self.g is None:
            self.g, self._still_t = a, t
        k = 0.12
        self.g = tuple(g + (v - g) * k for g, v in zip(self.g, a))
        d = tuple(v - g for v, g in zip(a, self.g))
        self.jolt = math.sqrt(dot(d, d))
        self.peak = max(self.peak, self.jolt)
        self.trace.append((t, self.jolt))
        self.pose = x, y, z = self.frame.turn(self.g)

        # shake: hard moves that keep reversing
        if self.jolt > self.TOO_ROUGH_G:
            self._hard = t
        if self.jolt > self.SHAKE_G:
            axis = max(range(3), key=lambda i: abs(d[i]))
            way = (axis, d[axis] > 0)
            if way != self._way:
                self._way = way
                self._turns.append(t)
        while self._turns and t - self._turns[0] > self.SHAKE_WINDOW:
            self._turns.popleft()
        if len(self._turns) >= self.SHAKE_TURNS and t > self._quiet_until:
            self._turns.clear()
            self._quiet_until = t + 2.5
            self._lean = None
            out.append("shake")

        still = self.jolt < self.STILL_G
        # face down, and left there
        if z < -0.85 and still:
            self._face_t = self._face_t or t
            if not self.down and t - self._face_t >= self.FACE_S:
                self.down = True
                out.append("facedown")
        elif z > -0.6:
            self._face_t = None
            if self.down:
                self.down = False
                out.append("lift")
                self._still_t = None
        # picked up after a rest
        if still:
            self._still_t = self._still_t if self._still_t is not None else t
        elif self.jolt > 0.12:
            if self._still_t is not None and t - self._still_t >= self.REST_S and not self.down:
                out.append("lift")
            self._still_t = None
        # upside down (only when it's standing up enough to have an up)
        over = y < -0.7
        if over != self.flipped and (over or y > 0.5) and self.jolt < 0.25:
            self._flip_t = self._flip_t if self._flip_t is not None else t
            if t - self._flip_t >= self.FLIP_S:
                self.flipped, self._flip_t = over, None
                out.append("flip")
        else:
            self._flip_t = None
        # a quick lean and back
        side = x if not self.flipped else -x
        if self._lean is None:
            if abs(side) > self.LEAN and t > self._quiet_until:
                self._lean = (t, side > 0)
        else:
            t0, right = self._lean
            if abs(side) < self.LEAN_BACK:
                if self.LEAN_MIN_S <= t - t0 <= self.LEAN_MAX_S and t - self._hard > 0.8:
                    # gravity reads up: leaning the right edge down lifts the left, so x goes negative
                    out.append("tilt-left" if right else "tilt-right")
                    self._quiet_until = t + 0.4
                self._lean = None
        return out

    def level(self):
        """Degrees off level: (left-right, front-back) lying flat, and how far it's stood up."""
        x, y, z = self.pose
        return (math.degrees(math.atan2(x, math.sqrt(y * y + z * z) or 1e-9)),
                math.degrees(math.atan2(y, math.sqrt(x * x + z * z) or 1e-9)),
                math.degrees(math.acos(max(-1.0, min(1.0, z / (math.sqrt(x * x + y * y + z * z) or 1))))))
