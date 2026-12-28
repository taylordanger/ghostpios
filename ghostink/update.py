"""Updates: is there anything newer, fetching it, and going back.

There are two places ghostpios comes from. A release has been looked over: it
has a number, and a checksum to compare the download with. `main` is whatever
landed on GitHub last. `updates` in ghostink.txt says which one you'd like (so
does the switch in Apps > Update ghostpios), and until there's been a release
it's main either way.

This part runs as you: it looks, fetches, and checks that what arrived is what
was asked for. Installing is install.sh's job. That runs as root, so it asks
for your password if the Pi's set up to. It puts the new version together next
to the one you have, tries it out on a pretend panel, and only then swaps them.
If the new one can't get a picture up, ghostink-launch puts the old one back.
"""

import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field

from . import __version__, alive

log = logging.getLogger("ghostink.update")

REPO = "taylordanger/ghostpios"
API = f"https://api.github.com/repos/{REPO}"
GITHUB = f"https://github.com/{REPO}"
RESTART_FLAG = "/tmp/ghostink-restart"       # the shell looks out for this, and starts again
BY_HAND = f"curl -fsSL {GITHUB}/archive/refs/heads/main.tar.gz | tar xz && sudo bash ghostpios-main/install.sh && touch {RESTART_FLAG}"
RAW = f"https://raw.githubusercontent.com/{REPO}"
UA = f"ghostpios/{__version__} ({GITHUB})"
MOST = 200_000_000                           # nothing we'd want is anywhere near this big
ROOM = 150_000_000                           # what has to be free on the card to be putting versions together


class Trouble(Exception):
    """Something that stops an update, said so that it makes sense."""


@dataclass
class Offer:
    """Something there is to install."""
    kind: str                       # release | main
    version: str
    url: str
    commit: str = ""
    when: float = 0.0
    sha256: str = ""                # what the download has to add up to, if anybody said
    notes: list = field(default_factory=list)


def _get(url, timeout=20, most=5_000_000):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/vnd.github+json, */*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(most)


def reason(exc):
    """What went wrong with the network, in words."""
    if isinstance(exc, urllib.error.HTTPError):
        if exc.code in (403, 429):
            return "GitHub's been asked too often from here. Try again in an hour"
        return f"GitHub said {exc.code}, {exc.reason}"
    exc = getattr(exc, "reason", None) or exc
    said = str(getattr(exc, "strerror", None) or exc) or type(exc).__name__
    return "the Pi couldn't look it up" if "name resolution" in said or "not known" in said else said


def _json(url):
    return json.loads(_get(url).decode("utf-8", "replace"))


def _when(text):
    import calendar
    try:
        return float(calendar.timegm(time.strptime(str(text)[:19], "%Y-%m-%dT%H:%M:%S")))
    except ValueError:
        return 0.0


def _plain(markdown):
    """Release notes as short lines: no headings, links or stars."""
    out = []
    for ln in str(markdown or "").splitlines():
        ln = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", ln)
        ln = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", ln)
        ln = re.sub(r"^\s*(#+|[-*+]|\d+\.)\s+", "", ln)
        ln = re.sub(r" by @\S+ in https?://\S+$", "", ln)
        ln = re.sub(r"[*_`]{1,3}", "", ln).strip()
        if ln and not re.match(r"(?i)co-authored-by|full changelog|http|(notes|changes|highlights|what.?s (new|changed)|new contributors)\W*$", ln):
            out.append(ln)
    return out[:12]


def release():
    """The newest release, or None if there's never been one."""
    try:
        got = _json(API + "/releases/latest")
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise
    tag = str(got["tag_name"])
    offer = Offer("release", tag.lstrip("vV"), f"{GITHUB}/archive/refs/tags/{tag}.tar.gz",
                  when=_when(got.get("published_at")), notes=_plain(got.get("body")))
    for asset in got.get("assets", []):
        if re.fullmatch(r"ghostpios-[\w.]+\.tar\.gz", str(asset.get("name"))):
            offer.url = asset["browser_download_url"]
            digest = str(asset.get("digest") or "")
            offer.sha256 = digest[7:] if digest.startswith("sha256:") else ""
    if not offer.sha256:
        for asset in got.get("assets", []):
            if re.fullmatch(r"ghostpios-[\w.]+\.tar\.gz\.sha256", str(asset.get("name"))):
                offer.sha256 = _get(asset["browser_download_url"]).decode("ascii", "replace").split()[0].lower()
    return offer


def main_branch(have=""):
    """Whatever landed on GitHub last. The notes are what's changed since `have`."""
    commits = _json(API + "/commits?sha=main&per_page=15")
    top = commits[0]
    sha = str(top["sha"])
    notes = []
    for c in commits:
        if have and c["sha"].startswith(have):
            break
        line = str(c["commit"]["message"]).splitlines()[0].strip()
        if not line.startswith("Merge "):
            notes.append(line)
    said = _get(f"{RAW}/{sha}/ghostink/__init__.py").decode("utf-8", "replace")
    version = re.search(r'__version__\s*=\s*"([^"]+)"', said)
    if not version:
        raise Trouble("What's on GitHub doesn't look like ghostpios.")
    return Offer("main", version.group(1), f"{GITHUB}/archive/{sha}.tar.gz", commit=sha,
                 when=_when(top["commit"]["committer"]["date"]), notes=notes)


def look(channel="releases"):
    """The newest thing there is to install."""
    if channel != "main":
        got = release()
        if got is not None:
            return got
    return main_branch(alive.came_from().get("commit") or "")


def number(version):
    """1.2.10 as something that can be compared. 1.2-beta3 comes before 1.2."""
    base, _, early = str(version).split("+")[0].partition("-")
    parts = [int(n) for n in re.findall(r"\d+", base)[:4]]
    return tuple(parts + [0] * (4 - len(parts))), not early, int((re.findall(r"\d+", early) or [0])[-1])


def standing(offer, have=None, version=__version__):
    """How what you have compares with an offer: "new" (it's newer), "same", or "ahead" (yours is)."""
    have = alive.came_from() if have is None else have
    if number(offer.version) != number(version):
        return "new" if number(offer.version) > number(version) else "ahead"
    if offer.kind == "main" and have.get("commit") and not offer.commit.startswith(have["commit"]):
        return "new"                                        # the same number, but there's been more since
    return "same"


# -- fetching it --------------------------------------------------------------------------------------------------
def fetch(offer, folder, say=lambda text: None):
    """Download an offer into `folder`, make sure of it, and unpack it. Where it's unpacked to."""
    if shutil.disk_usage(folder).free < ROOM:
        raise Trouble(f"The card's too full. An update wants {ROOM // 1_000_000} MB free, and it gives most of that back.")
    path, sums, size = os.path.join(folder, "ghostpios.tar.gz"), hashlib.sha256(), 0
    req = urllib.request.Request(offer.url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=30) as r, open(path, "wb") as fh:
            while True:
                chunk = r.read(256 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > MOST:
                    raise Trouble("That's far too big to be ghostpios.")
                fh.write(chunk)
                sums.update(chunk)
                say(f"{size / 1e6:.1f} MB")
            promised = r.headers.get("Content-Length") or ""
    except OSError as exc:
        raise Trouble(f"The download stopped: {reason(exc)}.") from exc
    if promised.isdigit() and int(promised) != size:                # (Python doesn't mind, if you read it a piece at a time)
        raise Trouble("The download stopped part of the way through. Try again.")
    if offer.sha256 and sums.hexdigest() != offer.sha256.lower():
        raise Trouble("The download isn't what the release says it should be (its checksum's wrong), so it's been thrown away. Try again.")
    into = os.path.join(folder, "ghostpios")
    os.makedirs(into)
    try:
        with tarfile.open(path, "r:gz") as tar:
            commit = tar.pax_headers.get("comment", "")
            _unpack(tar, into)
    except (tarfile.TarError, OSError, EOFError) as exc:
        raise Trouble(f"The download was damaged on the way ({exc}). Try again.") from exc
    inside = [os.path.join(into, n) for n in os.listdir(into)]
    tree = inside[0] if len(inside) == 1 and os.path.isdir(inside[0]) else into
    got = _version_in(tree)
    if not os.path.isfile(os.path.join(tree, "install.sh")) or not got:
        raise Trouble("What arrived isn't ghostpios.")
    if number(got) != number(offer.version) or (offer.commit and commit and commit != offer.commit):
        raise Trouble(f"What arrived is {got}, not the {offer.version} that was asked for.")
    return tree


def _unpack(tar, into):
    """Files and folders first and links after, so there's never a link to be led astray by, and nothing gets to land
    outside. (Python can do this by itself from 3.11.4 on. Raspberry Pi OS Bookworm has 3.11.2.)"""
    top, links = os.path.realpath(into), []
    for m in tar:
        to = os.path.normpath(os.path.join(top, m.name))
        if not (to + "/").startswith(top + "/"):
            raise tarfile.TarError(f"{m.name} would land outside its folder")
        if m.isdir():
            os.makedirs(to, exist_ok=True)
        elif m.isreg():
            os.makedirs(os.path.dirname(to), exist_ok=True)
            with tar.extractfile(m) as src, open(to, "wb") as out:
                shutil.copyfileobj(src, out)
            os.chmod(to, 0o755 if m.mode & 0o100 else 0o644)
        elif m.issym():
            links.append((to, m.linkname))
    for to, where in links:
        home = os.path.dirname(to)
        aim = os.path.normpath(os.path.join(home, where))
        if (aim + "/").startswith(top + "/") and os.path.realpath(home) == home and os.path.isdir(home) and not os.path.lexists(to):
            os.symlink(where, to)


def _version_in(tree):
    try:
        with open(os.path.join(tree, "ghostink", "__init__.py"), encoding="utf-8") as fh:
            found = re.search(r'__version__\s*=\s*"([^"]+)"', fh.read())
        return found.group(1) if found else None
    except OSError:
        return None


# -- on the command line ----------------------------------------------------------------------------------------
def command(args, cfg):
    """`ghostink update`. The exit code: 0 if all's well."""
    import sys
    if args.back:
        return _back()
    channel = "main" if args.main else cfg.updates
    print(f"ghostpios {__version__}" + (f" ({alive.came_from()['commit'][:7]})" if alive.came_from().get("commit") else ""))
    try:
        offer = look(channel)
    except Trouble as exc:
        print(exc)
        return 1
    except (OSError, ValueError, KeyError, IndexError) as exc:
        print(f"Couldn't find out what's new: {reason(exc)}.")
        return 1
    how = standing(offer)
    what = f"{offer.version}, " + ("the newest release" if offer.kind == "release" else f"on GitHub now ({offer.commit[:7]})")
    if offer.kind == "main" and channel != "main":
        what += ". There hasn't been a release yet"
    print({"new": f"There's {what}.", "same": f"That's the newest: {what}.", "ahead": f"You're ahead of {what}."}[how])
    for ln in offer.notes[:8] if how == "new" else []:
        print("  -", ln)
    if args.check or (how != "new" and not args.again):
        return 0
    cache = os.path.expanduser("~/.cache/ghostink")             # not /tmp: that's memory these days
    os.makedirs(cache, exist_ok=True)
    for old in os.listdir(cache):
        if old.startswith("update-"):
            shutil.rmtree(os.path.join(cache, old), ignore_errors=True)
    folder = tempfile.mkdtemp(prefix="update-", dir=cache)
    try:
        print(f"\nFetching {offer.url}")

        def say(text):
            if sys.stdout.isatty():
                print(f"\r  {text}  ", end="", flush=True)
        tree = fetch(offer, folder, say)
        print("\r  Got it, and it's all there." + ("" if not offer.sha256 else " (The checksum's right.)"))
        with open(os.path.join(tree, "FROM"), "w", encoding="utf-8") as fh:
            json.dump({"from": offer.kind, "version": offer.version, "commit": offer.commit, "when": offer.when}, fh)
        mode = cfg.mode if cfg.mode in ("shell", "terminal", "desktop") else "shell"
        argv = ["bash", os.path.join(tree, "install.sh"), f"--{mode}"]
        if os.geteuid() != 0:
            argv.insert(0, "sudo")
            print("\nInstalling it takes an administrator, so this may ask for your password.")
        sys.stdout.flush()
        status = subprocess.call(argv, cwd=tree)
        if status:
            print("\nThat didn't work out. What you had is still what you have.")
            return status
    except Trouble as exc:
        print(f"\n{exc}\nNothing's been changed.")
        return 1
    except Exception as exc:  # noqa: BLE001  whatever it was, there has to be another way in
        print(f"\nThe updater itself fell over: {alive.explain(exc)}\nNothing's been changed. This does the same thing without it:\n\n  {BY_HAND}")
        return 1
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    print(f"\nThat's {offer.version} in place. The screen starts again in a moment.")
    with open(RESTART_FLAG, "w"):
        pass
    time.sleep(3)
    return 0


def _back():
    was = alive.previous()
    if not was:
        print("There isn't a version to go back to.")
        return 1
    if not alive.next_time("back"):
        print("That needs ghostpios to be running on the panel.")
        return 1
    print(f"Going back to {was}. The screen starts again in a moment.")
    with open(RESTART_FLAG, "w"):
        pass
    return 0
