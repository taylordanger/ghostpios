"""Word to the launcher.

system/ghostink-launch starts the shell as root, and all it can see is whether
it stopped. These files are how it finds out how things went. They're made for
us by root, in /run/ghostink (gone when the Pi restarts) and /var/lib/ghostink
(kept):

  ok     there's been a picture up for a while: that start was a good one
  drew   the same, with the version that did it: an update that got this far can stay
  why    what went wrong, in a line, for safe mode or the next start to show you
  next   how to start next time: plain, terminal, setup or back

Nothing here matters if they aren't there (a desktop session, somebody trying
things out by hand): it all quietly does nothing.
"""

import json
import os
import time

RUN = os.environ.get("GHOSTINK_RUN") or "/run/ghostink"
KEEP = os.environ.get("GHOSTINK_STATE") or "/var/lib/ghostink"
BASE = os.environ.get("GHOSTINK_BASE") or "/opt/ghostink"
WAYS = ("plain", "terminal", "setup", "back")


def _put(folder, name, text):
    """Write over a file root made for us. We couldn't make one ourselves."""
    try:
        fd = os.open(os.path.join(folder, name), os.O_WRONLY | os.O_TRUNC)
    except OSError:
        return False
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        return True
    except OSError:
        return False


def _get(folder, name, most=600):
    try:
        with open(os.path.join(folder, name), encoding="utf-8", errors="replace") as fh:
            return fh.read(most).strip()
    except OSError:
        return ""


def build(base=None):
    """Which copy of ghostpios this is: every install has its own."""
    return _get(base or BASE, "BUILD", 100)


def up():
    """This start worked out: there's something on the panel, if only safe mode."""
    _put(RUN, "ok", "ok\n")


def good():
    """The shell's up, and has been for a while."""
    up()
    if _get(KEEP, "drew", 100) != build():
        _put(KEEP, "drew", build() + "\n")


def why(text):
    """What went wrong, for whoever starts next."""
    _put(RUN, "why", " ".join(str(text).split())[:500] + "\n")


def last_why(clear=True):
    """What went wrong last time, if anything did."""
    text = _get(RUN, "why")
    if text and clear:
        _put(RUN, "why", "")
    return text


def next_time(how):
    """Start differently next time. False if there's nobody listening."""
    return how in WAYS and _put(RUN, "next", how + "\n")


def listening():
    """Is there a launcher that would do what `next` says?"""
    return os.access(os.path.join(RUN, "next"), os.W_OK)


def outside(**extra):
    """The environment for programs that aren't part of ghostink. Ours tells Python where to find us, and that's no use to yours."""
    env = {k: v for k, v in os.environ.items() if not (k == "PYTHONPATH" and v == BASE)}
    env.update(extra)
    return env


def explain(exc):
    """An exception in one line, with where it happened."""
    import traceback
    said = " ".join(str(exc).split())
    line = type(exc).__name__ + (f": {said}" if said else "")
    frames = traceback.extract_tb(exc.__traceback__)
    ours = [f for f in frames if "ghostink" in f.filename] or frames
    if ours:
        at = ours[-1]
        line += f" ({os.path.basename(at.filename)}, line {at.lineno})"
    return line


# -- versions ------------------------------------------------------------------------------------------------
def version_of(base):
    """The version in an installed copy, or None if it isn't all there."""
    if not os.path.exists(os.path.join(base, ".whole")):
        return None
    try:
        with open(os.path.join(base, "ghostink", "__init__.py"), encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("__version__"):
                    return line.split("=", 1)[1].strip().strip("\"'")
    except OSError:
        pass
    return None


def previous():
    """The version there is to go back to, or None."""
    return version_of(BASE + ".old")


def came_from(base=None):
    """What an installed copy was made from: {"from": "release"|"main"|..., "commit": ..., "when": ...}."""
    try:
        with open(os.path.join(base or BASE, "FROM"), encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def went_back():
    """(the version that wouldn't start, why, when) if an update was undone, else None."""
    text = _get(KEEP, "went-back")
    if not text:
        return None
    try:
        when = os.stat(os.path.join(KEEP, "went-back")).st_mtime
    except OSError:
        when = time.time()
    version, _, reason = text.partition(" ")
    return version.split("+")[0], reason.strip(), when
