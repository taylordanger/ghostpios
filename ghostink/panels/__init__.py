"""Panel registry."""

from .base import Panel, image_to_buffer, logical_size  # noqa: F401
from .mock import MockPanel
from .waveshare import PROFILES, WavesharePanel


def catalog():
    """[(name, label)] for the wizard and `ghostink panels`."""
    items = [(name, p.label) for name, p in PROFILES.items()]
    return items + [("mock", "Simulated panel (writes PNGs, for testing)")]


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
