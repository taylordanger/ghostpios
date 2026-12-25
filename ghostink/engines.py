"""What the game engines have in common (doom_engine.py, boo_engine.py).

They're C. The Pi builds one the first time it's wanted, and it runs as a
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
import time
import urllib.request

log = logging.getLogger("ghostink.engines")

ANSWER_S = 15                            # none of them has ever needed a hundredth of this


class Trouble(RuntimeError):
    """Something went wrong, in words fit for the screen."""


# ============================================================================================================
# Building one
def compiler():
    return shutil.which("gcc") or shutil.which("cc") or shutil.which("clang")


def sources(folder):
    return sorted(glob.glob(os.path.join(folder, "*.c")))


def stamp(folder, flags):
    """Changes when the source does, so an update to it gets built."""
    h = hashlib.sha256(" ".join(flags).encode())
    for path in sources(folder) + sorted(glob.glob(os.path.join(folder, "*.h"))):
        with open(path, "rb") as fh:
            h.update(fh.read())
    return h.hexdigest()[:12]


def build(folder, flags, out, say, stop, cc):
    """Compile everything in `folder` into the program `out` (its name ends in -stamp) with the compiler `cc`.
    `say(done, total)` as it goes; Trouble if it can't be done."""
    if not cc:
        raise Trouble("There's no C compiler here. sudo apt install gcc libc6-dev")
    files = sources(folder)
    if not files:
        raise Trouble("The engine's source is missing. Run Update ghostpios.")
    home = os.path.dirname(out)
    os.makedirs(home, exist_ok=True)
    nice = ["nice", "-n", "10"] if shutil.which("nice") else []
    with tempfile.TemporaryDirectory(prefix="build-", dir=home) as tmp:
        def one(path):
            if stop():
                return None
            obj = os.path.join(tmp, os.path.basename(path)[:-2] + ".o")
            r = subprocess.run([*nice, cc, *flags, "-c", path, "-o", obj], capture_output=True, text=True, cwd=tmp)
            if r.returncode:
                log.error("%s: %s", path, r.stderr)
                raise Trouble(f"{os.path.basename(path)} wouldn't compile")
            return obj
        done = 0
        say(0, len(files) + 1)
        with concurrent.futures.ThreadPoolExecutor(max(1, os.cpu_count() or 1)) as pool:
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
        r = subprocess.run([cc, *sorted(glob.glob(os.path.join(tmp, "*.o"))), "-o", new, "-lm"], capture_output=True, text=True, cwd=tmp)
        if r.returncode:
            log.error("linking: %s", r.stderr)
            raise Trouble("it wouldn't link")
        for old in glob.glob(out.rsplit("-", 1)[0] + "-*"):
            os.unlink(old)
        os.replace(new, out)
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
            self.p = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err, cwd=folder, bufsize=0)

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
