"""Starting an app afresh.

When an app won't open, or can't draw itself, it's nearly always something it
saved: a file edited by hand, or written by a version you've since gone back
from. The way out is to put that file to one side. Nothing's deleted. The old
one stays where it was, with `.old` and the date on the end of its name.
"""

import os
import time

HOME = os.path.expanduser("~/.local/share/ghostink")
# What each app keeps, from there. Things you made yourself (notes, writing, shelves, books) aren't on the list.
SAVES = {
    "web": ["web.json"], "feeds": ["feeds.json"], "tides": ["place.json", "tides-weather.json", "tide-stations.json"], "timer": ["timers.json"],
    "clock": ["clock.json"], "reader": ["reader.json"], "inbox": ["inbox.json"], "ghostie": ["ghostie.json"], "airwaves": ["airwaves.json"],
    "navigator": ["navigator.json", "maps", "senses/gps.json"], "sensors": ["senses/air.json", "senses/motion.json"],
    "speedtest": ["speedtest.json"], "doom": ["doom/settings.json"], "gameboo": ["gameboo/settings.json", "superboo/settings.json"],
    "deadair": ["dead-air/collection.json", "dead-air/duel.json"], "sixthlight": ["dead-air/sixth-light.json"],
}


def saves(kind):
    """The files (or folders) of this app's that are there."""
    paths = [os.path.join(HOME, *name.split("/")) for name in SAVES.get(kind, ())]
    return [p for p in paths if os.path.exists(p)]


def set_aside(kind):
    """Put them out of the way. What they're called now."""
    out, stamp = [], time.strftime("%Y%m%d-%H%M%S")
    for path in saves(kind):
        new = f"{path}.old-{stamp}"
        os.replace(path, new)
        out.append(new)
    return out
