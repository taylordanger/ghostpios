"""Panel registry."""

import difflib
import re

from .base import Panel, image_to_buffer, logical_size  # noqa: F401
from .mock import MockPanel
from .waveshare import PROFILES, WavesharePanel


def catalog():
    """[(name, label)] for the wizard and `ghostink panels`."""
    items = [(name, p.label) for name, p in PROFILES.items()]
    return items + [("mock", "Simulated panel (writes PNGs, for testing)")]


def _plain(name):
    """What's left of a panel's name once the decoration's gone: waveshare-4in2-v2, epd4in2_V2 and Waveshare 4.2" V2 are all 4in2v2."""
    s = name.lower().replace('"', "in").replace("\u2033", "in").replace("\u201d", "in").replace("inches", "in").replace("inch", "in")
    s = re.sub(r"(\d)[.,](\d)", r"\1in\2", s)
    s = re.sub(r"waveshare|epaper|e-paper|epd|eink|e-ink|panel|display|hat", "", s)
    s = re.sub(r"[^a-z0-9]", "", s)
    s = re.sub(r"^[a-z]+(?=\d)", "", s)                             # wavehsare4in2, and whatever else comes before the size
    return re.sub(r"^(\d+in\d+)in", r"\1", s)


def find(name):
    """(the panel that's meant, whether that's sure) for a name as somebody typed it, or (None, False)."""
    tidy = re.sub(r"[\s_]+", "-", name.strip().lower())
    if tidy in PROFILES or tidy in ("mock", "mock-hang"):
        return tidy, True
    names = {_plain(n): n for n in PROFILES}
    want = _plain(name)
    if "v" not in want and any(n.startswith(want + "v") for n in names) and want in names:
        return None, False                                          # just "4.2", and there are two of those
    if want in names:
        return names[want], True
    near = difflib.get_close_matches(want, names, 3, 0.8) if want else []
    return (names[near[0]], False) if len(near) == 1 else (None, False)                   # two that fit is no answer


def settle(cfg, last=None):
    """Make sure cfg names a panel there is. A name that isn't one becomes the last panel that worked, or the
    only one it could be, or nothing at all (which brings up the setup page), and cfg.problems says so."""
    from ..config import Problem
    for key in ("panel", "panel2"):
        name = getattr(cfg, key)
        if not name:
            continue
        got, sure = find(name)
        if not sure:
            old = (last or {}).get(key)
            got = old if old in PROFILES else got
            instead = f"Using {got}" + (", the last one that worked" if got and got == old else "") if got else (
                "The setup page can help" if key == "panel" else "Going without it")
            cfg.problems.append(Problem("ghostink.txt", 0, f"{key} = {name}", f"no such panel. {instead}"))
        setattr(cfg, key, got or "")
    return cfg


def make_panel(cfg, name=None, slot=0):
    name = name or cfg.panel
    if name == "mock" or name == "mock-hang":
        w, h = (int(x) for x in cfg.mock_size.lower().split("x"))
        return MockPanel((w, h), cfg.mock_dir, hang=(name == "mock-hang"))
    if name in PROFILES:
        return WavesharePanel(name, PROFILES[name], pins=cfg.pin_overrides(), cs=cfg.cs, slot=slot)
    known = ", ".join(n for n, _ in catalog())
    raise SystemExit(f"ghostink: unknown panel {name!r}. Known panels: {known}")


def rotation_for(cfg, panel):
    return panel.default_rotate if cfg.rotate < 0 else cfg.rotate % 360
