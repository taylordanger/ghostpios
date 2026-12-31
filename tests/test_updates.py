"""Updates, against a pretend GitHub on this machine: is there anything newer,
downloads that arrive cut short or aren't what they say, installing, going back,
and the window it's all done from. (tests/real_install.sh does it for real, on a
whole machine.)

  python3 tests/test_updates.py      (needs Pillow and numpy; writes frames to /tmp/ghostink-updates)
"""

import contextlib
import hashlib
import http.server
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
HOME = tempfile.mkdtemp(prefix="updates-")
os.environ["HOME"] = HOME
os.environ.pop("XDG_CONFIG_HOME", None)
for k in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "all_proxy", "ALL_PROXY"):
    os.environ.pop(k, None)
RUN = os.environ["GHOSTINK_RUN"] = os.path.join(HOME, "run")
KEEP = os.environ["GHOSTINK_STATE"] = os.path.join(HOME, "keep")
BASE = os.environ["GHOSTINK_BASE"] = os.path.join(HOME, "opt", "ghostink")
for d in (RUN, KEEP, HOME + "/bin"):
    os.makedirs(d)
os.environ["PATH"] = HOME + "/bin:" + os.environ["PATH"]
OUT = "/tmp/ghostink-updates"
shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(OUT)

import logging  # noqa: E402

from ghostink import alive, rights, update  # noqa: E402
from ghostink.config import Config  # noqa: E402
from ghostink.shell import updates as window  # noqa: E402
from ghostink.shell.keys import KeyEvent  # noqa: E402
from ghostink.shell.ui import Shell  # noqa: E402

logging.disable(logging.CRITICAL)
fails = 0


def check(what, ok, more=""):
    global fails
    fails += not ok
    print(("ok   " if ok else "FAIL ") + what + (f"  {more}" if not ok and more != "" else ""), flush=True)


def put(path, data, mode=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data if isinstance(data, bytes) else data.encode())
    if mode:
        os.chmod(path, mode)


def get(path):
    try:
        with open(path) as fh:
            return fh.read().strip()
    except OSError:
        return None


# --- a pretend GitHub --------------------------------------------------------------------------------------------------
PAGES = {}                      # path: bytes, or (status, bytes), or a function that answers for itself
ASKED = []


class GitHub(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        ASKED.append(self.path)
        page = PAGES.get(self.path)
        if callable(page):
            return page(self)
        status, body = page if isinstance(page, tuple) else (200, page) if page is not None else (404, b'{"message": "Not Found"}')
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), GitHub)
threading.Thread(target=server.serve_forever, daemon=True).start()
HERE = f"http://127.0.0.1:{server.server_port}"
update.API, update.GITHUB, update.RAW = HERE + "/api", HERE + "/hub", HERE + "/raw"
A, B, C = "a" * 40, "b" * 40, "c" * 40


def tarball(version="0.18.1", commit="", install="#!/bin/sh\nexit 0\n", top="ghostpios-x", extra=(), drop=()):
    """A download, near enough. `extra` are TarInfos (and what's in them) to slip in."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz", format=tarfile.PAX_FORMAT, pax_headers={"comment": commit} if commit else {}) as tar:
        for name, data in (("ghostink/__init__.py", f'"""ghostpios"""\n__version__ = "{version}"\n'), ("install.sh", install)):
            if name in drop:
                continue
            info = tarfile.TarInfo(f"{top}/{name}")
            info.size = len(data)
            info.mode = 0o755
            tar.addfile(info, io.BytesIO(data.encode()))
        for info, data in extra:
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data) if data else None)
    return buf.getvalue()


def commit_page(*them):
    PAGES["/api/commits?sha=main&per_page=15"] = json.dumps(
        [{"sha": sha, "commit": {"message": msg, "committer": {"date": "2026-12-27T18:00:00Z"}}} for sha, msg in them]).encode()


def on_main(sha=C, version="0.18.1", notes=((C, "v0.18.1: smoother\n\nand more"), (B, "Merge pull request #9"), (A, "v0.18.0: safe")), **kw):
    commit_page(*notes)
    PAGES[f"/raw/{sha}/ghostink/__init__.py"] = f'__version__ = "{version}"\n'.encode()
    PAGES[f"/hub/archive/{sha}.tar.gz"] = tarball(version, commit=sha, **kw)


def released(version="0.19.0", digest=True, sums=False, body="## Notes\n\n- **Quicker** [things](http://x)\n* ![pic](y)\n- `Nicer` words\n\nCo-Authored-By: x\n", data=None, tag=None):
    data = tarball(version) if data is None else data
    sha = hashlib.sha256(data).hexdigest()
    name = f"ghostpios-{version}.tar.gz"
    assets = [{"name": "ghostpios-2027-01-01-shell.img.xz", "browser_download_url": HERE + "/hub/the.img.xz", "digest": "sha256:" + "0" * 64},
              {"name": name, "browser_download_url": f"{HERE}/hub/{name}", "digest": f"sha256:{sha}" if digest else None}]
    if sums:
        assets.append({"name": name + ".sha256", "browser_download_url": f"{HERE}/hub/{name}.sha256"})
        PAGES[f"/hub/{name}.sha256"] = f"{sha}  {name}\n".encode()
    PAGES[f"/hub/{name}"] = data
    PAGES["/api/releases/latest"] = json.dumps({"tag_name": tag or f"v{version}", "published_at": "2027-01-01T12:00:00Z", "body": body, "assets": assets}).encode()
    return data


# --- which is newer ----------------------------------------------------------------------------------------------------------
order = ["0.9.0", "0.17.1", "0.18.0-beta1", "0.18.0-beta2", "0.18.0-beta10", "0.18.0", "0.18.1", "0.18.10", "0.20", "1.0.0-rc1", "1.0", "1.0.1"]
check("versions, oldest first", sorted(order, key=update.number) == order and update.number("1.0") == update.number("1.0.0"))
offer = update.Offer("main", "0.18.0", "", commit=B)
check("something newer", update.standing(update.Offer("release", "0.19.0", ""), {}, "0.18.0") == "new")
check("something older", update.standing(update.Offer("release", "0.17.0", ""), {}, "0.18.0") == "ahead")
check("the same number, another commit", update.standing(offer, {"commit": A}, "0.18.0") == "new")
check("the same number, the same commit", update.standing(offer, {"commit": B}, "0.18.0") == "same" and update.standing(offer, {"commit": B[:7]}, "0.18.0") == "same")
check("the same number, and there's no telling", update.standing(offer, {}, "0.18.0") == "same")

# --- what there is --------------------------------------------------------------------------------------------------------------
on_main()
got = update.look("releases")
check("no releases yet: it's what's on main", (got.kind, got.version, got.commit) == ("main", "0.18.1", C) and got.when > 0)
check("what's new, without the merges", got.notes == ["v0.18.1: smoother", "v0.18.0: safe"], got.notes)
put(BASE + "/FROM", json.dumps({"from": "main", "commit": A}))
check("only as far back as the one you have", update.look("releases").notes == ["v0.18.1: smoother"])
released()
got = update.look("releases")
check("a release, by its update and not its image", (got.kind, got.version) == ("release", "0.19.0") and got.url.endswith("/ghostpios-0.19.0.tar.gz") and len(got.sha256) == 64)
check("its notes, in plain words", got.notes == ["Quicker things", "Nicer words"], got.notes)
check("GitHub's own kind, too", update._plain("## What's Changed\n* A better mouse by @someone in https://github.com/x/y/pull/4\n\n**Full Changelog**: https://x") == ["A better mouse"])
check("or main, if that's what you'd like", update.look("main").kind == "main")
released(digest=False, sums=True)
check("a checksum out of the file beside it", update.look().sha256 == hashlib.sha256(PAGES["/hub/ghostpios-0.19.0.tar.gz"]).hexdigest())
PAGES["/api/releases/latest"] = json.dumps({"tag_name": "v0.19.0", "assets": [], "body": None}).encode()
got = update.look()
check("a release with nothing on it: GitHub's own archive of the tag", got.url == HERE + "/hub/archive/refs/tags/v0.19.0.tar.gz" and not got.sha256 and got.notes == [])
PAGES["/api/releases/latest"] = (403, b"rate limit")
try:
    update.look()
    check("GitHub's had enough of us: that's an error, not 'no releases'", False)
except OSError:
    check("GitHub's had enough of us: that's an error, not 'no releases'", True)

# --- downloads --------------------------------------------------------------------------------------------------------------------


def fetched(offer):
    """Where it was unpacked to, or what stopped it."""
    folder = tempfile.mkdtemp(dir=HOME)
    try:
        return update.fetch(offer, folder)
    except update.Trouble as exc:
        return str(exc)


released()
good = update.look()
tree = fetched(good)
check("one that's fine", os.path.isfile(tree + "/install.sh") and update._version_in(tree) == "0.19.0", tree)
bad = update.look()
bad.sha256 = "f" * 64
check("a wrong checksum", "checksum" in fetched(bad), fetched(bad))


HOW_MUCH = [100]


def cut(h):
    data = tarball("0.19.0")
    h.send_response(200)
    h.send_header("Content-Length", str(len(data)))
    h.end_headers()
    h.wfile.write(data[:HOW_MUCH[0]])
    h.close_connection = True


url = "/hub/ghostpios-0.19.0.tar.gz"
PAGES[url] = cut
check("cut off half way", "stopped" in fetched(good), fetched(good))
nosum = update.Offer("release", "0.19.0", HERE + url)
check("cut off half way, with no checksum to tell by", "stopped" in fetched(nosum), fetched(nosum))
HOW_MUCH[0] = -8
check("all but the last few bytes", "stopped" in fetched(nosum), fetched(nosum))
PAGES[url] = tarball("0.19.0")[:-30]
check("cut off before it ever got to GitHub", "damaged" in fetched(nosum), fetched(nosum))
for what, data, says in (("a page saying sorry", b"<html>Sorry</html>", "damaged"), ("somebody else's program", tarball("0.19.0", drop=("install.sh",)), "isn't ghostpios"),
                         ("ghostpios without the ghost", tarball("0.19.0", drop=("ghostink/__init__.py",)), "isn't ghostpios"), ("another version", tarball("0.17.0"), "What arrived is 0.17.0"),
                         ("nothing", b"", "damaged")):
    PAGES[url] = data
    check(f"what came was {what}", says in fetched(nosum), fetched(nosum))


def link(name, to, kind=tarfile.SYMTYPE):
    info = tarfile.TarInfo(name)
    info.type, info.linkname = kind, to
    return info, b""


target = HOME + "/escaped"
for what, extra in (("a file with .. in its name", [(tarfile.TarInfo("ghostpios-x/../../../escaped"), b"x")]), ("a file with a whole path", [(tarfile.TarInfo(target), b"x")]),
                    ("a link out of the folder", [link("ghostpios-x/out", HOME), (tarfile.TarInfo("ghostpios-x/out/escaped"), b"x")]),
                    ("a hard link to something of yours", [link("ghostpios-x/pw", "/etc/hostname", tarfile.LNKTYPE)]), ("a device", [link("ghostpios-x/dev", "", tarfile.CHRTYPE)])):
    PAGES[url] = tarball("0.19.0", extra=extra)
    said = fetched(nosum)
    check(f"{what} doesn't get out of the folder", not os.path.exists(target) and ("damaged" in said or not os.path.exists(os.path.join(said, "pw"))), said)
PAGES[url] = tarball("0.19.0", extra=[link("ghostpios-x/docs/latest", "../ghostink/__init__.py"), link("ghostpios-x/way-out", "../../.."), link("ghostpios-x/etc", "/etc"),
                                      (tarfile.TarInfo("ghostpios-x/docs/a.txt"), b"a")])
tree = fetched(nosum)
check("a link to something of its own is only a link", os.path.islink(tree + "/docs/latest") and get(tree + "/docs/latest") == get(tree + "/ghostink/__init__.py"), tree)
check("the ones that lead outside aren't there", not os.path.lexists(tree + "/way-out") and not os.path.lexists(tree + "/etc") and get(tree + "/docs/a.txt") == "a")
check("programs can still be run, and nothing else can", os.stat(tree + "/install.sh").st_mode & 0o777 == 0o755 and os.stat(tree + "/docs/a.txt").st_mode & 0o777 == 0o644)
PAGES[url] = tarball("0.19.0", commit=A)
check("the wrong commit", "not the" in fetched(update.Offer("main", "0.19.0", HERE + url, commit=B)))
PAGES[url] = tarball("0.19.0")
real, update.MOST = update.MOST, 100
check("far too big", "too big" in fetched(nosum))
update.MOST, update.ROOM = real, 1 << 62
check("no room for it", "too full" in fetched(nosum))
update.ROOM = 1
check("nobody there", "stopped" in fetched(update.Offer("release", "0.19.0", "http://127.0.0.1:9/x")))

# --- ghostink update ------------------------------------------------------------------------------------------------------------------
update.RESTART_FLAG = HOME + "/restart"
update.time = types.SimpleNamespace(sleep=lambda s: None, strptime=update.time.strptime)
put(HOME + "/bin/sudo", '#!/bin/sh\necho "sudo $*" >> $HOME/sudo\nexec "$@"\n', 0o755)
SAYS = '#!/bin/sh\n[ -f "$(dirname "$0")/FROM" ] && cp "$(dirname "$0")/FROM" $HOME/from\necho "installed $*" >> $HOME/installed\nexit %d\n'


def ghostink_update(version="0.18.0", updates="releases", have=None, **flags):
    """(exit code, what it said) of `ghostink update`."""
    for n in ("installed", "from", "sudo", "restart"):
        with contextlib.suppress(OSError):
            os.remove(os.path.join(HOME, n))
    put(BASE + "/FROM", json.dumps(have or {}))
    args = types.SimpleNamespace(**{**dict(back=False, main=False, check=False, again=False), **flags})
    was, update.__version__ = update.__version__, version
    real, update.standing = update.standing, lambda o, h=None, v=version: real_standing(o, h, v)
    said = io.StringIO()
    try:
        with contextlib.redirect_stdout(said):
            code = update.command(args, Config(updates=updates))
    finally:
        update.__version__, update.standing = was, real
    return code, said.getvalue()


real_standing = update.standing
os.environ["HOME"] = HOME
released(data=tarball("0.19.0", install=SAYS % 0))
code, said = ghostink_update(check=True)
check("--check only looks", code == 0 and "There's 0.19.0" in said and "Quicker things" in said and get(HOME + "/installed") is None, said)
code, said = ghostink_update()
check("a new release: fetched, checked and handed to install.sh", code == 0 and "checksum's right" in said and get(HOME + "/installed") == "installed --shell", said)
came = json.loads(get(HOME + "/from") or "{}")
check("which is told where it came from", came.get("from") == "release" and came.get("version") == "0.19.0", came)
check("as root, asking if it has to", os.geteuid() == 0 or "sudo bash" in (get(HOME + "/sudo") or ""))
check("the shell's asked to start again", os.path.exists(update.RESTART_FLAG))
check("and nothing's left lying about", os.listdir(HOME + "/.cache/ghostink") == [])
code, said = ghostink_update(version="0.19.0")
check("you've got it already: nothing to do", code == 0 and "That's the newest" in said and get(HOME + "/installed") is None, said)
code, said = ghostink_update(version="0.19.0", again=True)
check("unless you'd like it again", code == 0 and get(HOME + "/installed"), said)
code, said = ghostink_update(version="0.20.0")
check("yours is newer: it's left alone", code == 0 and "ahead" in said and get(HOME + "/installed") is None, said)
code, said = ghostink_update(updates="main")
check("'updates = main' gets main", get(HOME + "/installed") is None or "on GitHub now" in said, said)
on_main(install=SAYS % 0)
code, said = ghostink_update(main=True)
check("so does --main", code == 0 and "on GitHub now (ccccccc)" in said and json.loads(get(HOME + "/from"))["commit"] == C, said)
code, said = ghostink_update(version="0.18.1", have={"commit": C}, main=True)
check("the same commit: nothing to do", "That's the newest" in said and get(HOME + "/installed") is None)
released(data=tarball("0.19.0", install=SAYS % 1))
code, said = ghostink_update()
check("it can't be installed: it says so, and the shell's left alone", code == 1 and "still what you have" in said and not os.path.exists(update.RESTART_FLAG), said)
released()
PAGES[url] = tarball("0.19.0") + b"x"
code, said = ghostink_update()
check("a bad download gets nowhere near install.sh", code == 1 and "checksum" in said and "Nothing's been changed" in said and get(HOME + "/installed") is None, said)
released(data=tarball("0.19.0", install=SAYS % 0))
unpack, update._unpack = update._unpack, lambda tar, into: tar.extractall(into, mistake="ours")
code, said = ghostink_update()
update._unpack = unpack
check("if it's the updater that's broken, it says how to do without it", code == 1 and "fell over" in said and "install.sh" in said and "Traceback" not in said and get(HOME + "/installed") is None, said)
api, update.API = update.API, "http://127.0.0.1:9"
code, said = ghostink_update()
check("offline: one line, no traceback", code == 1 and "Couldn't find out" in said and len(said.splitlines()) == 2, said)
update.API = api
code, said = ghostink_update(back=True)
check("nothing to go back to", code == 1 and "isn't a version" in said, said)
put(BASE + ".old/ghostink/__init__.py", '__version__ = "0.17.1"\n')
code, said = ghostink_update(back=True)
check("(half a version doesn't count)", code == 1)
put(BASE + ".old/.whole", "")
code, said = ghostink_update(back=True)
check("something to go back to, and nobody to ask", code == 1 and "running on the panel" in said, said)
put(RUN + "/next", "")
code, said = ghostink_update(back=True)
check("back", code == 0 and get(RUN + "/next") == "back" and os.path.exists(update.RESTART_FLAG) and "0.17.1" in said, said)
put(RUN + "/next", "")

# --- the bundle that goes on a release -----------------------------------------------------------------------------------------------------
if shutil.which("git") and os.path.isfile(ROOT + "/vendor/waveshare_epd/COMMIT"):
    src = HOME + "/src"
    git = ["git", "-C", src, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "core.autocrlf=false"]
    for name in ("image", "system", "ghostink", "vendor", "tests", "install.sh", "ghostink.txt.example", "GUIDE.md", "LICENSE", ".gitattributes", ".gitignore"):
        if os.path.isdir(f"{ROOT}/{name}"):                         # a repository of its own, with whatever's being worked on in it
            shutil.copytree(f"{ROOT}/{name}", f"{src}/{name}", ignore=shutil.ignore_patterns("__pycache__"))
        else:
            shutil.copy2(f"{ROOT}/{name}", f"{src}/{name}")
    subprocess.run(["git", "init", "-q", src], check=True)
    subprocess.run(git + ["add", "-A"], check=True)
    subprocess.run(git + ["commit", "-q", "-m", "x", "--allow-empty"], check=True)
    r = subprocess.run(["bash", src + "/image/bundle.sh", HOME + "/bundle"], capture_output=True, text=True)
    made = sorted(os.listdir(HOME + "/bundle")) if os.path.isdir(HOME + "/bundle") else []
    want = update.__version__
    with open(ROOT + "/ghostink/__init__.py") as fh:
        want = fh.read().split('__version__ = "')[1].split('"')[0]
    check("it's made, with its checksum", made == [f"ghostpios-{want}.tar.gz", f"ghostpios-{want}.tar.gz.sha256"], (r.stderr[-400:], made))
    if made:
        with open(f"{HOME}/bundle/{made[0]}", "rb") as fh:
            data = fh.read()
        released(want, digest=False, sums=False, data=data)
        PAGES["/api/releases/latest"] = json.dumps({"tag_name": "v" + want, "assets": [{"name": n, "browser_download_url": f"{HERE}/hub/{n}"} for n in made]}).encode()
        with open(f"{HOME}/bundle/{made[1]}", "rb") as fh:
            PAGES[f"/hub/{made[1]}"] = fh.read()
        tree = fetched(update.look())
        head = subprocess.run(git + ["rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        check("a Pi takes it", os.path.isdir(tree), tree)
        check("with the panel drivers in it", os.path.isfile(tree + "/vendor/waveshare_epd/epd4in2_V2.py") and os.path.isfile(tree + "/vendor/waveshare_epd/epdconfig.py"))
        check("and which commit it is", json.loads(get(tree + "/FROM") or "{}").get("commit") == head and (get(tree + "/system/COMMIT") or "").startswith(head), (get(tree + "/FROM"), get(tree + "/system/COMMIT")))
        check("and nothing a Pi has no use for", sorted(os.listdir(tree)) == ["FROM", "GUIDE.md", "LICENSE", "ghostink", "ghostink.txt.example", "install.sh", "system", "vendor"], sorted(os.listdir(tree)))
        check("and it runs", subprocess.run([sys.executable, "-P", "-m", "ghostink", "selftest"], cwd="/", env={**os.environ, "PYTHONPATH": tree}, capture_output=True).returncode == 0)
else:
    print("--   (no git, or no drivers in vendor/: the bundle's not been tried)")

# --- the window ---------------------------------------------------------------------------------------------------------------------------------
on_main()
released()


def open_window(size=(400, 300), version="0.18.0", have=None, installed=True, updates="releases"):
    window.UpdatesApp._last.clear()
    put(BASE + "/BUILD", version + "+20261227-aaaaaaa\n" if installed else "")
    put(BASE + "/FROM", json.dumps(have or {"from": "main", "commit": A, "when": 1766880000}))
    window.COMMAND = "/bin/sh" if installed else "/nowhere"
    s = Shell(Config(panel="mock", inbox="off", timezone="off", senses="off", after_hours=0, updates=updates), size, version=version)
    s.keyboard.start = lambda: None
    s.ran = []
    s.open_command = lambda title, argv, kind=None: s.ran.append(argv)
    a = s.open_app("updates")
    settle(s, a)
    return s, a


def settle(s, a):
    import time
    until = time.time() + 5
    while time.time() < until and not (a.offer or a.error):
        a.tick(0)
        time.sleep(0.01)


def snap(s, name):
    s.render()
    s.img.convert("L").save(f"{OUT}/{name}.png")


def press(s, a, which):
    """Click the button that does `which`."""
    s.render()
    for (x0, y0, x1, y1), key, _ in a._things:
        if key == which:
            a.mouse("down", (x0 + x1) // 2, (y0 + y1) // 2, "left")
            return True
    return False


def labels(a):
    """What the buttons say."""
    said = []
    real, a._buttons = a._buttons, lambda d, x0, x1, y, h, things: said.extend(t[0] for t in things)
    a.shell.render()
    a._buttons = real
    return said


s, a = open_window()
snap(s, "new")
check("a new release is offered", a.offer and a.offer.version == "0.19.0" and update.standing(a.offer, a.have, "0.18.0") == "new")
check("UPDATE runs `ghostink update` in a terminal", press(s, a, "update") and s.ran == [["/bin/sh", "update"]], (s.ran, a._things))
check("GO BACK asks first", press(s, a, "back") and s.confirm and "0.17.1" in s.confirm[0] and get(RUN + "/next") == "")
went = []
s.start_again = lambda: went.append(1)
snap(s, "back")
s.confirm[1]()
check("and then does it", get(RUN + "/next") == "back" and went == [1])
s.confirm = None
put(RUN + "/next", "")
check("changing your mind about releases", press(s, a, "main") and s.cfg.updates == "main")
settle(s, a)
snap(s, "main")
check("looks at main instead, and remembers", a.offer.kind == "main" and "updates = main" in (get(HOME + "/.config/ghostink/ghostink.txt") or ""), get(HOME + "/.config/ghostink/ghostink.txt"))
s.ran.clear()
press(s, a, "update")
check("and fetches main", s.ran == [["/bin/sh", "update", "--main"]], s.ran)
s, a = open_window(version="0.19.0")
snap(s, "same")
press(s, a, "update")
check("nothing newer: it can be put in again", s.ran == [["/bin/sh", "update", "--again"]], s.ran)
s, a = open_window(version="0.20.0")
snap(s, "ahead")
check("yours is newer: it says which one you'd be going to", any("0.19.0" in str(t) for t in labels(a)), labels(a))
api, update.API = update.API, "http://127.0.0.1:9"
s, a = open_window()
snap(s, "offline")
check("offline: it says so, and can look again", a.error and not a.offer)
update.API = api
check("  by clicking", press(s, a, "again"))
settle(s, a)
check("  and there it is", a.offer and a.offer.version == "0.19.0")
s, a = open_window(installed=False)
snap(s, "folder")
check("run out of a folder: nothing to press that wouldn't work", not press(s, a, "update"))
for size in ((296, 128), (250, 122), (200, 200), (800, 480), (300, 400)):
    s, a = open_window(size)
    snap(s, f"new-{size[0]}x{size[1]}")
    inside = all(0 <= b[0] and b[2] <= size[0] and 0 <= b[1] and b[3] <= size[1] for b, _, _ in a._things)
    check(f"{size[0]} by {size[1]}: the buttons are on the screen", inside and any(k == "update" for _, k, _ in a._things), a._things)
s, a = open_window()
s.handle(KeyEvent(0, "char", "r"))
check("r looks again", ASKED[-1].startswith("/api") or a.offer)

# --- asking root for things ------------------------------------------------------------------------------------------------------------------------
HELPER = os.path.join(ROOT, "system", "ghostink-helper")


def helper(*argv):
    return subprocess.run([sys.executable, "-I", HELPER, *argv], capture_output=True, text=True, timeout=20).returncode


for argv in ((), ("sh",), ("poweroff", "now"), ("timezone",), ("dht",), ("wifi-scan", "x"), ("--help",), ("poweroff;reboot",), ("",)):
    check(f"the helper won't do {' '.join(argv) or 'nothing in particular'!r}", helper(*argv) == 64)
with open(HELPER) as fh:
    code = fh.read()
check("and never uses a shell to do anything", "shell=True" not in code and "os.system" not in code and "eval" not in code)
spec = types.ModuleType("helper")
exec(compile(code.replace("os.environ.clear()", "").replace("os.environ.update(", "dict("), HELPER, "exec"), spec.__dict__)
ran = []
spec.run = lambda *a, **k: ran.append(a) or 0
bad = [spec.timezone(z) for z in ("../../etc/shadow", "/etc/passwd", "Europe/Paris; reboot", "Europe", "", "-h", "Europe/Paris\n", "Europe/../../../etc/hostname")]
check("time zones that aren't", bad == [2] * 8 and not ran, bad)
check("pins that aren't", [spec.dht(p) for p in ("99", "-1", "4 x", "", "1e1", "٤")] == [2] * 6 and not ran)
check("one of each that is", spec.dht("4") == 0 and ran == [("dtoverlay", "dht11", "gpiopin=4")])
rule = [ln for ln in get(os.path.join(ROOT, "system", "ghostink.sudoers")).splitlines() if ln and not ln.startswith("#")]
check("that's the only thing it may do without a password", rule == ["%ghostink ALL=(root) NOPASSWD: /usr/local/sbin/ghostink-helper"], rule)
if shutil.which("visudo"):
    check("and sudo understands it", subprocess.run(["visudo", "-c", "-q", "-f", os.path.join(ROOT, "system", "ghostink.sudoers")], capture_output=True).returncode == 0)
tried = []
rights._try = lambda argv, timeout: tried.append(argv) or None
rights.os = types.SimpleNamespace(geteuid=lambda: 1000, path=types.SimpleNamespace(exists=lambda p: True), environ=os.environ)
check("shutting down: the helper, then the plain way, then sudo", not rights.power("poweroff")
      and tried == [["sudo", "-n", rights.HELPER, "poweroff"], ["systemctl", "poweroff"], ["sudo", "-n", "systemctl", "poweroff"]], tried)

assert alive
shutil.rmtree(HOME, ignore_errors=True)
print("\n%s" % ("ALL PASSED" if not fails else f"{fails} FAILED"))
sys.exit(bool(fails))
