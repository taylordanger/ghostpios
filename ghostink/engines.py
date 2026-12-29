"""What the game engines have in common (doom_engine.py, boo_engine.py,
super_engine.py).

They're C, or C++. The Pi builds one the first time it's wanted, and it runs as a
program of its own at the other end of a pipe: say something to it and it
answers, always at the same length. Nothing happens in there otherwise, and if
one falls over it doesn't take the shell with it.
"""

import concurrent.futures
import glob
import hashlib
import logging
import os
import select
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.request

log = logging.getLogger("ghostink.engines")

ANSWER_S = 15                            # none of them has ever needed a hundredth of this
SEAL = b"ghostink"                       # goes on the end of one that's finished, and then what it all adds up to


class Trouble(RuntimeError):
    """Something went wrong, in words fit for the screen."""


# ============================================================================================================
# Building one
def compiler():
    return shutil.which("gcc") or shutil.which("cc") or shutil.which("clang")


def compiler_plus():
    return shutil.which("g++") or shutil.which("c++") or shutil.which("clang++")


def sources(folder):
    return sorted(glob.glob(os.path.join(folder, "*.c")))


def stamp(folder, flags, files=None):
    """Changes when the source does, so an update to it gets built. `files` if it's not only the C in `folder` that matters."""
    h = hashlib.sha256(" ".join(flags).encode())
    for path in files or sources(folder) + sorted(glob.glob(os.path.join(folder, "*.h"))):
        with open(path, "rb") as fh:
            h.update(fh.read())
    return h.hexdigest()[:12]


def hands(each=0):
    """How many files to compile at once: one to a processor, if there's the memory for it at `each` KB apiece."""
    n = os.cpu_count() or 1
    try:
        with open("/proc/meminfo", encoding="ascii") as fh:
            free = next(int(ln.split()[1]) for ln in fh if ln.startswith("MemAvailable"))
        n = min(n, free // each) if each else n
    except (OSError, StopIteration, ValueError):
        pass
    return max(1, n)


_whole = {}                              # programs that have been looked over, as they were when they were


def whole(path):
    """Is that program all there? Pull the plug at the wrong moment and a file can have its name and nothing in it, or half of
    itself, and still look like a program to anybody who only asks if it's there."""
    try:
        s = os.stat(path)
        now = s.st_size, s.st_mtime_ns, s.st_ino
        if _whole.get(path) != now:
            with open(path, "rb") as fh:
                data = fh.read()
            body, seal = data[:-len(SEAL) - 32], data[-len(SEAL) - 32:]
            if not body or seal != SEAL + hashlib.sha256(body).digest():
                return False
            _whole[path] = now
        return os.access(path, os.X_OK)
    except OSError:
        return False


def _finish(new, out):
    """Seal it, and put it where it goes, and don't come back until it's really on the card."""
    with open(new, "rb") as fh:
        seal = SEAL + hashlib.sha256(fh.read()).digest()
    with open(new, "ab") as fh:
        fh.write(seal)
        fh.flush()
        os.fsync(fh.fileno())
    for old in glob.glob(out.rsplit("-", 1)[0] + "-*"):
        os.unlink(old)
    os.replace(new, out)
    fd = os.open(os.path.dirname(out), os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


_going, _door = {}, threading.Lock()     # what's being built just now: how far along, and what became of it


def build(folder, flags, out, say, stop, cc, files=None, plus=None, each=0):
    """`_build`, unless somebody's at it already (you left while it was building, and came back). Then it's a matter of waiting
    for theirs."""
    with _door:
        theirs = _going.get(out)
        if not theirs:
            mine = _going[out] = {"at": (0, 1), "why": "", "done": threading.Event()}
    if theirs:
        while not theirs["done"].wait(0.2):
            if stop():
                raise Trouble("stopped")
            say(*theirs["at"])
        if theirs["why"]:
            raise Trouble(theirs["why"])
        return

    def tell(done, total):
        mine["at"] = done, total
        say(done, total)
    try:
        _build(folder, flags, out, tell, stop, cc, files, plus, each)
    except BaseException as exc:
        mine["why"] = str(exc)[:90] or type(exc).__name__
        raise
    finally:
        with _door:
            del _going[out]
        mine["done"].set()


def _build(folder, flags, out, say, stop, cc, files, plus, each):
    """Compile everything in `folder` into the program `out` (its name ends in -stamp) with the compiler `cc`.
    `say(done, total)` as it goes; Trouble if it can't be done. If that's not all there is to it: `files` is what to compile,
    from `folder`, `plus` is (compiler, flags) for the C++ ones, and `each` is how much memory one takes, in KB."""
    if not cc or plus and not plus[0]:
        raise Trouble("There's no C compiler here. sudo apt install gcc libc6-dev" if not cc else "There's no C++ compiler here. sudo apt install g++")
    files = [os.path.join(folder, f) for f in files] if files else sources(folder)
    if not files or not all(os.path.exists(f) for f in files):
        raise Trouble("The engine's source is missing. Run Update ghostpios.")
    home = os.path.dirname(out)
    os.makedirs(home, exist_ok=True)
    nice = ["nice", "-n", "10"] if shutil.which("nice") else []
    with tempfile.TemporaryDirectory(prefix="build-", dir=home) as tmp:
        def one(path):
            if stop():
                return None
            obj = os.path.join(tmp, os.path.relpath(path, folder).replace(os.sep, "-") + ".o")
            how = [plus[0], *plus[1]] if path.endswith(".cpp") else [cc, *flags]
            r = subprocess.run([*nice, *how, "-c", path, "-o", obj], capture_output=True, text=True, cwd=tmp)
            if r.returncode:
                log.error("%s: %s", path, r.stderr)
                raise Trouble(f"{os.path.basename(path)} wouldn't compile")
            return obj
        done = 0
        say(0, len(files) + 1)
        with concurrent.futures.ThreadPoolExecutor(hands(each)) as pool:
            jobs = [pool.submit(one, s) for s in files]
            try:
                for job in concurrent.futures.as_completed(jobs):
                    job.result()
                    done += 1
                    say(done, len(files) + 1)
            except Trouble:
                for job in jobs:
                    job.cancel()
                raise
        if stop():
            raise Trouble("stopped")
        new = os.path.join(tmp, "engine")
        r = subprocess.run([plus[0] if plus else cc, *sorted(glob.glob(os.path.join(tmp, "*.o"))), "-o", new, "-lm", "-ldl"], capture_output=True,
                           text=True, cwd=tmp)
        if r.returncode:
            log.error("linking: %s", r.stderr)
            raise Trouble("it wouldn't link")
        _finish(new, out)
    say(len(files) + 1, len(files) + 1)


# ============================================================================================================
def download(url, sha, path, say=lambda done, total: None, stop=lambda: False, size=0):
    """A file, but only if it's the one we know. Nothing's left at `path` if it isn't."""
    h, done = hashlib.sha256(), 0
    part = path + ".part"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "ghostpios"})
        with urllib.request.urlopen(req, timeout=30) as src, open(part, "wb") as dst:
            total = int(src.headers.get("Content-Length") or size)
            while chunk := src.read(1 << 17):
                if stop():
                    raise Trouble("stopped")
                h.update(chunk)
                dst.write(chunk)
                done += len(chunk)
                say(done, total)
        if h.hexdigest() != sha:
            raise Trouble("That download wasn't what it should have been. Nothing was kept.")
        os.replace(part, path)
    finally:
        if os.path.exists(part):
            os.unlink(part)


# ============================================================================================================
class Piped:
    """A program that answers whatever's said to it with `size` bytes. `start` takes the first answer, which it gives unasked."""

    def __init__(self, argv, size, folder):
        self.size, self.folder = size, folder
        os.makedirs(folder, exist_ok=True)
        self.log = os.path.join(folder, "log.txt")
        with open(self.log, "wb") as err:
            try:
                self.p = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err, cwd=folder, bufsize=0)
            except OSError as exc:
                raise Trouble(f"the engine won't start: {exc.strerror or exc}") from exc

    def start(self):
        try:
            return self.take(self.answer())
        except Trouble:
            self.close()
            raise

    def take(self, data):
        """Make sense of an answer."""
        return data

    def answer(self, size=None):
        buf, fd, end = bytearray(), self.p.stdout.fileno(), time.monotonic() + ANSWER_S
        size = size or self.size
        while len(buf) < size:
            if not select.select([fd], [], [], max(0, end - time.monotonic()))[0]:
                raise Trouble("the engine stopped answering")
            got = os.read(fd, size - len(buf))
            if not got:
                raise Trouble(self.last_words())
            buf += got
        return bytes(buf)

    def say(self, *data):
        try:
            self.p.stdin.write(bytes(data))
        except (OSError, ValueError) as exc:
            raise Trouble(self.last_words()) from exc

    def send(self, *data):
        self.say(*data)
        return self.take(self.answer())

    def last_words(self):
        try:
            self.p.wait(1)
            with open(self.log, "rb") as fh:
                lines = [ln.strip() for ln in fh.read()[-2000:].decode("latin1").splitlines() if ln.strip()]
            return f"the engine gave up: {lines[-1]}"[:100] if lines else "the engine gave up"
        except (OSError, subprocess.TimeoutExpired):
            return "the engine gave up"

    def close(self):
        """Let it finish what it's doing. It won't take long, and if it does it's told to stop."""
        try:
            self.p.stdin.write(b"Q")
            self.p.stdin.close()
        except (OSError, ValueError):
            pass
        try:
            self.p.wait(3)
        except subprocess.TimeoutExpired:
            self.p.kill()
            self.p.wait()
        self.p.stdout.close()
