#!/usr/bin/env python3
"""GhostPiOS in Raspberry Pi Imager's list of operating systems.

Imager gets its list from a JSON file on the web. Two files put GhostPiOS in it:

  python3 image/imager-list.py OUT vX.Y.Z    OUT/rpi-imager.json, made from the images in OUT
                                             for release vX.Y.Z: their addresses, sizes and checksums
  python3 image/imager-list.py --repository  the file to point Imager at, docs/rpi-imager.json

The first one goes on every release (.github/workflows/ghostpios.yml), so
releases/latest/download/rpi-imager.json is always the newest images. The second
one never changes. It names the Pis to choose from, and has one GhostPiOS entry
that opens the first one. Imager takes it under App Options > Content Repository >
Edit > Use custom URL. Raspberry Pi's own list would point to the first one in the
same way, if GhostPiOS were in it.

The format is Raspberry Pi's: doc/json-schema in github.com/raspberrypi/rpi-imager.
"""

import hashlib
import json
import lzma
import os
import re
import shutil
import subprocess
import sys

REPO = os.environ.get("GITHUB_REPOSITORY") or "taylordanger/ghostpios"
SITE = "https://taylordanger.github.io/ghostpios/"
ICON = SITE + "ghostpios-icon.png"
SUBLIST = f"https://github.com/{REPO}/releases/latest/download/rpi-imager.json"

# Raspberry Pi OS (64-bit) runs on these, and so the images might. Only a Pi 5 has run GhostPiOS so far.
DEVICES = [
    {"name": "Raspberry Pi 5", "description": "The Pi GhostPiOS is tested on", "tags": ["pi5-64bit", "pi5-32bit"],
     "matching_type": "exclusive", "default": True},
    {"name": "Raspberry Pi 4", "description": "Should work, but nobody's tried it yet", "tags": ["pi4-64bit", "pi4-32bit"],
     "matching_type": "inclusive"},
]
RUNS_ON = ["pi5-64bit", "pi4-64bit"]

KINDS = {
    "shell": ("GhostPiOS",
              "A whole computer, on paper: Raspberry Pi OS with the GhostPiOS shell, for a Waveshare "
              "e-paper panel on the Pi's pins. You choose the panel on first boot."),
    "desktop": ("GhostPiOS Desktop",
                "The Raspberry Pi desktop, mirrored to a Waveshare e-paper panel. The first boot needs "
                "an HDMI screen, to make your account."),
}
IMAGE = re.compile(r"ghostpios-(\d{4}-\d{2}-\d{2})-(shell|desktop)\.img\.xz")
CHUNK = 1 << 20


def repository():
    """What Imager reads first: the Pis, and a GhostPiOS entry that opens the release's list."""
    return {
        "imager": {"devices": DEVICES},
        "os_list": [{
            "name": "GhostPiOS",
            "description": "A whole computer, on paper. Raspberry Pi OS for a Waveshare e-paper panel.",
            "icon": ICON,
            "website": SITE,
            "subitems_url": SUBLIST,
        }],
    }


def _unpacked(path):
    """The image as it'll be on the card, a piece at a time."""
    xz = shutil.which("xz")
    if xz:
        with subprocess.Popen([xz, "-dc", "-T0", path], stdout=subprocess.PIPE) as p:
            while piece := p.stdout.read(CHUNK):
                yield piece
        if p.returncode:
            raise SystemExit(f"{path}: xz couldn't unpack it")
    else:
        with lzma.open(path) as fh:
            while piece := fh.read(CHUNK):
                yield piece


def measure(path):
    """Sizes and checksums of an .img.xz, packed and unpacked."""
    packed = hashlib.sha256()
    with open(path, "rb") as fh:
        while piece := fh.read(CHUNK):
            packed.update(piece)
    said = path + ".sha256"
    if os.path.exists(said):
        with open(said) as fh:
            want = fh.read().split()[0].lower()
        if want != packed.hexdigest():
            raise SystemExit(f"{path} isn't what {os.path.basename(said)} says it is")
    unpacked, size = hashlib.sha256(), 0
    for piece in _unpacked(path):
        unpacked.update(piece)
        size += len(piece)
    return {"image_download_size": os.path.getsize(path), "image_download_sha256": packed.hexdigest(),
            "extract_size": size, "extract_sha256": unpacked.hexdigest()}


def release(out, tag):
    """The images in `out`, as Imager wants them, for release `tag`."""
    if not re.fullmatch(r"v\d+\.\d+\.\d+([-.\w]*)", tag):
        raise SystemExit(f"{tag!r} doesn't look like a release tag (v1.2.3)")
    found = sorted((m for m in map(IMAGE.fullmatch, os.listdir(out)) if m), key=lambda m: (list(KINDS).index(m[2]), m[0]))
    if not found:
        raise SystemExit(f"no ghostpios-DATE-shell.img.xz or -desktop.img.xz in {out}")
    entries = []
    for m in found:
        name, description = KINDS[m[2]]
        entries.append({
            "name": name,
            "description": description,
            "icon": ICON,
            "website": SITE,
            "url": f"https://github.com/{REPO}/releases/download/{tag}/{m[0]}",
            **measure(os.path.join(out, m[0])),
            "release_date": m[1],
            "devices": RUNS_ON,
            "architecture": "armv8",
            # Imager's own setup step (user, Wi-Fi) is left out: the shell asks on the panel.
            "init_format": "none",
        })
    return {"os_list": entries}


def text(data):
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def main(argv):
    if argv == ["--repository"]:
        sys.stdout.write(text(repository()))
        return
    if len(argv) != 2:
        raise SystemExit(__doc__)
    out, tag = argv
    data = release(out, tag)
    with open(os.path.join(out, "rpi-imager.json"), "w") as fh:
        fh.write(text(data))
    for e in data["os_list"]:
        print(f"{e['name']}: {e['url']} ({e['extract_size'] / 2**30:.1f} GiB unpacked)")


if __name__ == "__main__":
    main(sys.argv[1:])
