"""Reading files people have had their hands on.

ghostink.txt, notes and to-dos get edited on whatever computer's nearest, and
they don't all save the same way. Notepad has a "Unicode" that's UTF-16, older
Windows programs write accents their own way, some put an invisible mark at the
front, and a card that lost power half way through a save can leave a run of
zeros. None of that is a reason not to start, so nothing in here complains.
"""

import json
import os

MARKS = ((b"\xef\xbb\xbf", "utf-8"), (b"\xff\xfe", "utf-16-le"), (b"\xfe\xff", "utf-16-be"))


def decode(data, cut=False):
    """Bytes from a text file, however it was saved, as text. `cut`: it's only the start of one, so the last letter may be in half."""
    body = data.rstrip(b"\0")
    for mark, how in MARKS:
        if data.startswith(mark):
            text = data[len(mark):].decode(how, "replace")
            break
    else:
        if body.count(0) > len(body) // 4:                          # UTF-16 that's lost its mark
            text = data[:len(body) + len(body) % 2].decode("utf-16-le" if body[1::2].count(0) >= body[::2].count(0) else "utf-16-be", "replace")
        else:
            try:
                text = body.decode("utf-8")
            except UnicodeDecodeError as exc:
                text = body.decode("utf-8", "ignore") if cut and exc.start > len(body) - 4 else body.decode("cp1252", "replace")
    return text.replace("\0", "").replace("\r\n", "\n").replace("\r", "\n")


def read_text(path):
    """The text in a file. OSError if there isn't one."""
    with open(path, "rb") as fh:
        return decode(fh.read())


def read_json(path, like=None):
    """What's saved in a JSON file, or `like` if there's nothing there that can be used.
    `like` is also the shape it has to have: a dict for a dict, a list for a list."""
    try:
        with open(path, "rb") as fh:
            data = json.loads(decode(fh.read()))
    except (OSError, ValueError, RecursionError):
        return like
    return data if like is None or isinstance(data, type(like)) else like


def write_text(path, text):
    """Swap the new text in for the old in one go, with the card brought up to date first: a power cut
    leaves one or the other, never half of each. True if there was anything to change."""
    try:
        with open(path, "rb") as fh:
            if fh.read() == text.encode("utf-8"):
                return False
    except OSError:
        pass
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".new"
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)
    try:                                                            # ...and the folder, so the new name's really there
        fd = os.open(os.path.dirname(path) or ".", os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError:
        pass
    return True
