"""Check every Waveshare profile against the real driver code (with fake GPIO/SPI):

  * our fast numpy packer produces exactly the bytes Waveshare's getbuffer() does,
    in both orientations
  * the full -> partial -> partial -> sleep -> wake sequence runs and calls the
    methods we expect, with buffers of the size the controller wants
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

import fake_epdconfig  # noqa: E402

fake_epdconfig.install(os.path.join(ROOT, "vendor"))

import importlib  # noqa: E402

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from ghostink.panels.base import image_to_buffer, logical_size  # noqa: E402
from ghostink.panels.waveshare import PROFILES, WavesharePanel, _ensure_rpi_gpio_importable  # noqa: E402

_ensure_rpi_gpio_importable()


def random_image(size, seed):
    rng = np.random.default_rng(seed)
    arr = (rng.random((size[1], size[0])) > 0.5).astype(np.uint8) * 255
    return Image.fromarray(arr, "L")


failures = 0
for name, prof in PROFILES.items():
    mod = importlib.import_module("waveshare_epd." + prof.module)
    # BUSY polarity differs per controller (some wait for 0, some for 1); the
    # fake pin can't satisfy both, so skip the wait.
    mod.EPD.ReadBusy = lambda self: None
    epd = mod.EPD()
    assert (epd.width, epd.height) == prof.size, (name, epd.width, epd.height)

    # 1. packer vs getbuffer, compared pixel by pixel over the visible area
    #    (row padding bits are off-panel). Waveshare's "horizontal" mode is our
    #    rotate=270. Square panels can't signal rotation to getbuffer, so skip it.
    w, h = prof.size
    row = (w + 7) // 8

    def visible(buf):
        arr = np.frombuffer(bytes(bytearray(buf)), dtype=np.uint8)[: row * h].reshape(h, row)
        return np.unpackbits(arr, axis=1)[:, :w]

    panel = WavesharePanel(name, prof)
    for rotate in ((0,) if w == h else (0, 270)):
        img = random_image(logical_size(prof.size, rotate), seed=sum(map(ord, name)))
        ours = image_to_buffer(img, panel, rotate)
        theirs = epd.getbuffer(img.convert("1"))
        if len(bytes(bytearray(theirs))) != len(ours) or not np.array_equal(visible(ours), visible(theirs)):
            failures += 1
            print(f"FAIL pack {name} rotate={rotate}")
        else:
            print(f"ok   pack {name} rotate={rotate}")

    # 2. call sequence
    calls = []
    for meth in {prof.full, prof.partial, prof.init[0], "sleep"} | ({prof.partial_init[0]} if prof.partial_init else set()):
        if meth is None:
            continue
        original = getattr(mod.EPD, meth)

        def wrap(orig, label):
            def inner(self, *a):
                calls.append(label)
                return orig(self, *a)
            return inner
        setattr(mod.EPD, meth, wrap(original, meth))

    buf = image_to_buffer(random_image(logical_size(prof.size, 0), 1), panel, 0)
    panel.show_partial(buf)          # asleep -> must become a full refresh
    panel.show_partial(buf)
    panel.show_partial(buf)
    panel.show_full(buf)
    panel.show_partial(buf)
    panel.sleep()
    panel.show_partial(buf)          # after sleep -> full again
    seq = " ".join(calls)
    expected_full = f"{prof.init[0]} {prof.full}"
    ok = seq.startswith(expected_full) and "sleep" in calls and seq.endswith(expected_full)
    if prof.partial:
        ok = ok and calls.count(prof.partial) == 3
    print(("ok  " if ok else "FAIL"), f"{name:20s} {seq}")
    failures += 0 if ok else 1

    fake_epdconfig.LOG.clear()

print("\nALL PASSED" if failures == 0 else f"\n{failures} FAILURES")
sys.exit(1 if failures else 0)
