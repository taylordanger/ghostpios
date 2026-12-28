"""Asking root for things.

Raspberry Pi OS wants your password for that these days, and so it should. The
shell has one small program it may run without (system/ghostink-helper), which
does the handful of things it needs and no more. On a Pi where that isn't there
yet, or where everybody may do anything, the plain commands still work.
"""

import logging
import os
import subprocess

log = logging.getLogger("ghostink.rights")

HELPER = "/usr/local/sbin/ghostink-helper"


def _try(argv, timeout):
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL,
                           env={**os.environ, "LC_ALL": "C"})
    except (OSError, subprocess.TimeoutExpired) as exc:
        log.info("%s: %s", " ".join(argv[:4]), exc)
        return None
    if r.returncode:
        log.info("%s: %s", " ".join(argv[:4]), (r.stderr or "").strip()[:200])
        return None
    return r.stdout


def ask(what, *args, plain=(), timeout=40):
    """Have something from ghostink-helper's list done. `plain` is the command for it, for a Pi without the helper.
    What it printed, or None if it couldn't be done."""
    root = os.geteuid() == 0
    goes = []
    if os.path.exists(HELPER):
        goes.append(([] if root else ["sudo", "-n"]) + [HELPER, what, *args])
    if plain:
        goes.append(list(plain))                                      # some things don't need root after all
        if not root:
            goes.append(["sudo", "-n", *plain])
    for argv in goes:
        out = _try(argv, timeout)
        if out is not None:
            return out
    return None


def power(what):
    """poweroff or reboot. True if it's on its way."""
    return ask(what, plain=("systemctl", what), timeout=30) is not None
