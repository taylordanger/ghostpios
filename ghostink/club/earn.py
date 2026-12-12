"""Signal for using GhostPiOS, and cards hiding around it.

Apps call event("reader"), event("web") and so on as things happen; this adds
Signal up to the day's cap for that kind of thing and, where cards hide,
sometimes turns one up. Finds are announced through the shell's toast (set
with set_notify). Never raises: a broken collection mustn't break Reader.
"""

import logging

from . import cards, prints
from .collection import EARN, HIDE_PLACES, collection

log = logging.getLogger("ghostink.club")
_notify = None


def set_notify(fn):
    global _notify
    _notify = fn


def event(kind, amount=None, hunt=True):
    """Something happened. Returns (signal given, (card id, print) found or None)."""
    try:
        col = collection()
        got = col.earn(kind, amount) if kind in EARN else 0
        find = col.hunt(kind) if hunt and kind in HIDE_PLACES else None
        if got and not find:
            col.save()
        if find and _notify:
            cid, pr = find
            name = cards.registry()[cid].name
            _notify([f"A card was hiding {HIDE_PLACES[kind]}:",
                     name + ("" if pr == "clear" else f" ({prints.NAME[pr]})"),
                     "It's in Dead Air now."])
        return got, find
    except Exception:                                     # noqa: BLE001 - never break the app that called
        log.exception("Dead Air earning failed")
        return 0, None
