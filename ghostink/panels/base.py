"""Panel interface, plus the pixel plumbing every panel shares.

Coordinates: the *logical* screen is what the session draws (the Xvfb screen).
The *native* buffer is what the controller wants, in its own orientation.
`rotate` is how many degrees clockwise the logical picture is turned to fit
the native panel. Portrait panels default to 270 (the same "horizontal"
orientation Waveshare's own demos use) so terminals come out wide.
"""

import numpy as np
from PIL import Image


class Panel:
    name = "panel"
    label = ""
    native_size = (0, 0)      # (width, height) as the controller sees it
    default_rotate = 0
    supports_partial = False

    def show_full(self, buf):
        """Flashing refresh. Always safe. Leaves the panel ready for partials."""
        raise NotImplementedError

    def show_partial(self, buf, bbox=None):
        """Fast refresh. Falls back to a full refresh when not possible."""
        self.show_full(buf)

    def sleep(self):
        """Power down. The next draw wakes it with a full refresh."""

    def encode(self, native_mono):
        """bool (h, w) native image, True = white -> bytes for this controller."""
        return pack(native_mono)

    @property
    def awake(self):
        return False


def logical_size(native_size, rotate):
    w, h = native_size
    return (w, h) if rotate % 180 == 0 else (h, w)


SNAP_WHITE = 216
SNAP_BLACK = 40
_BAYER4 = (np.array([[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]]) * 16 + 8).astype(np.uint8)


def gray_to_mono(gray, threshold=128, dither="off"):
    """uint8 gray (h, w) -> bool (h, w), True = white.

    off:   hard threshold. Crispest text.
    bayer: ordered dither. Gray areas become fixed patterns, and a change only
           alters the pixels it touches, which keeps partial refreshes small.
    fs:    Floyd-Steinberg. Best for photos, but one changed pixel can ripple
           across the image, so it's a poor fit for a live screen."""
    if dither is True or dither == "fs":
        img = Image.fromarray(gray, "L").convert("1")
        return np.asarray(img, dtype=bool)
    if dither == "bayer":
        # Near-white and near-black snap to solid, so light UI backgrounds stay
        # clean and only real mid-tones (icons, photos, shading) get a pattern.
        h, w = gray.shape
        tile = np.tile(_BAYER4, ((h + 3) // 4, (w + 3) // 4))[:h, :w]
        return np.where(gray >= SNAP_WHITE, True, np.where(gray <= SNAP_BLACK, False, gray >= tile))
    return gray >= threshold


def to_native(mono, rotate):
    """Turn a logical bool image into the panel's native orientation."""
    k = (rotate // 90) % 4
    return np.ascontiguousarray(np.rot90(mono, -k)) if k else mono


def pack(native_mono):
    """bool (h, w), True = white -> Waveshare 1bpp: rows MSB-first, 1 = white,
    each row padded to a whole byte with white."""
    h, w = native_mono.shape
    pad = (-w) % 8
    if pad:
        native_mono = np.hstack([native_mono, np.ones((h, pad), dtype=bool)])
    return bytearray(np.packbits(native_mono, axis=1).tobytes())


def image_to_buffer(img, panel, rotate, threshold=128, dither="off"):
    """PIL image in logical orientation -> encoded native buffer for `panel`."""
    lw, lh = logical_size(panel.native_size, rotate)
    if img.size != (lw, lh):
        img = img.resize((lw, lh))
    gray = np.asarray(img.convert("L"), dtype=np.uint8)
    return panel.encode(to_native(gray_to_mono(gray, threshold, dither), rotate))
