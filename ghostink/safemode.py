"""Safe mode: what comes up when the shell can't.

Three starts in a row went wrong, so this leans on as little as it can: the
panel, a font, and a mouse or a keyboard if there's one to be had. None of the
shell's own code is in here, since that's what may be broken. It says what went
wrong and offers some ways out, with one click or one key each:

  try again                       it does that by itself after five minutes, too
  without my settings and saves   they're left exactly as they are
  the version before              if the last one's still here
  just a terminal                 for putting things right by hand
  shut down
"""

import logging
import queue
import threading
import time

import numpy as np
from PIL import Image, ImageDraw

from . import __version__, alive
from .cards import font

log = logging.getLogger("ghostink.safemode")

AGAIN_S = 300                           # nobody's here: have another go after this long
GHOST = ("   XXXXXX   ", "  XXXXXXXX  ", " XXXXXXXXXX ", " XX.XXXX.XX ", "XXX..XX..XXX", "XXX.XXXX.XXX", "XXXXXXXXXXXX", "XXXX....XXXX",
         "XXX.XXXX.XXX", "XXXXXXXXXXXX", "XXXXXXXXXXXX", "XXXXXXXXXXXX", "XX.XXX.XXX.X", "X...X...X..X")
ARROW = ((0, 0), (0, 14), (4, 10), (7, 16), (9, 15), (6, 9), (11, 9))


def ways(back=None):
    """[(what to do, what the button says, the same for a small one)]"""
    out = [("again", "TRY AGAIN", "AGAIN"), ("plain", "WITHOUT MY SETTINGS AND SAVES", "PLAIN START")]
    if back:
        out.append(("back", f"GO BACK TO {back}", f"USE {back}"))
    return out + [("terminal", "JUST A TERMINAL", "TERMINAL"), ("off", "SHUT DOWN", "SHUT DOWN")]


def fold(d, text, f, width, most):
    """Words into lines that fit, `most` of them."""
    out, line = [], ""
    for word in text.split():
        while d.textlength(word, font=f) > width:                   # a path, most likely
            cut = max(1, int(width / max(1, d.textlength("M", font=f))) - len(line) - bool(line))
            line, word = (line + " " + word[:cut]).strip(), word[cut:]
            out.append(line)
            line = ""
        longer = (line + " " + word).strip()
        if d.textlength(longer, font=f) <= width:
            line = longer
        else:
            out.append(line)
            line = word
    out.append(line)
    if len(out) > most:
        out = out[:most]
        out[-1] = out[-1][:max(1, len(out[-1]) - 3)] + "..."
    return out


def tape(d, box, step=12):
    """Hazard tape, white on black."""
    x0, y0, x1, y1 = box
    h = y1 - y0
    for x in range(x0 - h, x1 + 1, step):
        d.polygon([(x, y1), (x + step // 2, y1), (x + step // 2 + h, y0), (x + h, y0)], fill=1)


class SafeMode:
    """The screen, as something the Mirror can watch: raw, gray, ready and tag."""
    ready = True

    def __init__(self, size, why="", back=None, speed=0.6, clock=time.monotonic):
        self.W, self.H = size
        self.why = why or "It didn't say. The log might: journalctl -u ghostink"
        self.ways = ways(back)
        self.speed = speed
        self.clock = clock
        self.lit = 0
        self.at = None                          # the pointer, once there's a mouse
        self.boxes = []
        self.picked = None
        self.said = ""
        self.last = clock()
        self.done = threading.Event()
        self.tag = 0
        self._raw = None
        self.draw()

    # -- for the Mirror --------------------------------------------------------------------------------------
    def raw(self):
        return self._raw

    def gray(self, raw=None):
        return self._raw if raw is None else raw

    def close(self):
        pass

    # -- being used --------------------------------------------------------------------------------------------
    def pick(self, i):
        self.picked = self.ways[i][0]
        self.done.set()

    def event(self, ev):
        """A key or the mouse, from shell/keys.py. (Its classes are told apart by name, to stay out of each other's way.)"""
        self.last = self.clock()
        kind = type(ev).__name__
        was = self.lit, self.at and tuple(int(v) for v in self.at)
        if kind == "KeyEvent":
            if ev.name in ("up", "left"):
                self.lit = (self.lit - 1) % len(self.ways)
            elif ev.name in ("down", "right", "tab"):
                self.lit = (self.lit + 1) % len(self.ways)
            elif ev.name == "enter":
                self.pick(self.lit)
            elif ev.char and ev.char.isdigit() and 0 < int(ev.char) <= len(self.ways):
                self.lit = int(ev.char) - 1
                self.pick(self.lit)
        elif kind == "MouseEvent":
            x, y = self.at or (self.W / 2, self.H / 2)
            if ev.kind == "move":
                x, y = x + ev.dx * self.speed, y + ev.dy * self.speed
            elif ev.kind == "abs":
                x, y = ev.dx * self.W if ev.dx >= 0 else x, ev.dy * self.H if ev.dy >= 0 else y
            self.at = min(self.W - 1, max(0, x)), min(self.H - 1, max(0, y))
            over = next((i for i, b in enumerate(self.boxes) if b[0] <= self.at[0] <= b[2] and b[1] <= self.at[1] <= b[3]), None)
            if over is not None:
                self.lit = over
                if ev.kind == "down" and ev.button == "left":
                    self.pick(over)
        if (self.lit, self.at and tuple(int(v) for v in self.at)) != was or self.done.is_set():
            self.draw()

    def tick(self):
        if not self.done.is_set() and self.clock() - self.last > AGAIN_S:
            self.pick(0)
            self.draw()

    # -- drawing -------------------------------------------------------------------------------------------------
    def draw(self):
        W, H = self.W, self.H
        img = Image.new("1", (W, H), 0)
        d = ImageDraw.Draw(img)
        d.fontmode = "1"
        small = W < 360 or H < 240
        big, plain = font(12 if small else 22), font(9 if small else 11)
        m = 4 if small else 10                                          # the margin
        tape(d, (0, 0, W, 5 if small else 9))
        y = 8 if small else 18
        x = m
        if not small:
            for r, row in enumerate(GHOST):
                for c, dot in enumerate(row):
                    if dot == "X":
                        d.rectangle((x + c * 3, y + r * 3, x + c * 3 + 2, y + r * 3 + 2), fill=1)
            d.line((x + 6, y + 9, x + 27, y + 3), fill=0, width=5)       # a bandage
            d.line((x + 6, y + 9, x + 27, y + 3), fill=1, width=3)
            x += 48
        d.text((x, y - (1 if small else 2)), "SAFE MODE", font=big, fill=1)
        d.text((W - m, y + (1 if small else 6)), f"v{__version__}", font=plain, fill=1, anchor="ra")
        y += 14 if small else 26
        if not small:
            d.text((x, y), "I fell over three times in a row.", font=plain, fill=1)
            y += 26
            d.rectangle((m, y, W - m, y + 13), fill=1)
            d.text((m + 4, y), "WHAT I TRIPPED ON", font=plain, fill=0)
            y += 17
        rows, across = (len(self.ways), 1) if not small else ((len(self.ways) + 1) // 2, 2)
        pitch = min(27, (H - y - (13 * 2 + 12)) // rows) if not small else max(14, min(20, (H - y - 14) // rows))
        foot = H - (12 if not small else 4)
        top_y = foot - rows * pitch
        for t in fold(d, self.why, plain, W - 2 * m, max(1, (top_y - y - 2) // (11 if small else 13))):
            d.text((m, y), t, font=plain, fill=1)
            y += 11 if small else 13
        self.boxes = []
        wide = (W - 2 * m - 6 * (across - 1)) // across
        for i, (what, label, short) in enumerate(self.ways):
            bx, by = m + (i % across) * (wide + 6), top_y + (i // across) * pitch
            box = (bx, by, bx + wide, by + pitch - (3 if small else 5))
            self.boxes.append(box)
            on = i == self.lit
            d.rectangle(box, fill=int(on), outline=1)
            mid = (box[1] + box[3]) // 2
            if self.picked == what:
                label = short = "ONE MOMENT..."
            text = f"{i + 1}  {short if across > 1 else label}"
            d.text((bx + 6, mid), text, font=plain, fill=int(not on), anchor="lm")
            aside = {"again": "by itself, if you leave it", "plain": "they're kept"}.get(what)
            if aside and across == 1 and self.picked is None:
                d.text((box[2] - 6, mid), aside, font=plain, fill=int(not on), anchor="rm")
        if not small:
            tape(d, (0, H - 7, W, H))
        if self.at is not None:
            ax, ay = int(self.at[0]), int(self.at[1])
            pts = [(ax + px, ay + py) for px, py in ARROW]
            d.polygon(pts, fill=1, outline=0)
        self._raw = np.asarray(img, dtype=np.uint8) * 255
        self.tag += 1


def run(cfg, last=None):
    """`ghostink safe`. Returns once something's been picked and passed on."""
    from . import mirror as mirrormod
    from .panels import PROFILES, logical_size, make_panel, rotation_for, settle
    why = alive.last_why(clear=False)
    log.info("safe mode. What went wrong: %s", why or "(nobody said)")
    worked = (last or {}).get("panel")
    if worked in PROFILES and worked != cfg.panel:                  # that might be all it is
        cfg.panel, cfg.rotate = worked, int((last or {}).get("rotate", -1))
    settle(cfg, last)
    if not cfg.panel:
        alive.next_time("setup")
        return "setup"

    def stuck():
        alive.why(f"{cfg.panel} isn't answering. Check the wires, or it may be another panel.")
        alive.next_time("setup")
    mirrormod.on_stuck = stuck
    try:
        panel = make_panel(cfg)
        rotate = rotation_for(cfg, panel)
        size = logical_size(panel.native_size, rotate)
        screen = SafeMode(size, why, alive.previous(), cfg.mouse_speed)
        mirror = mirrormod.Mirror(screen, panel, rotate, cfg)
        stop = threading.Event()
        threading.Thread(target=_listen, args=(screen, mirror, stop), name="safemode", daemon=True).start()
        mirror.run(stop)
    except Exception as exc:  # noqa: BLE001  the panel's no use to us at all, so ask on the network instead
        log.exception("safe mode")
        alive.why(f"{cfg.panel}: {alive.explain(exc)}")
        alive.next_time("setup")
        return "setup"
    if screen.picked in alive.WAYS:
        alive.next_time(screen.picked)
    elif screen.picked == "off":
        from . import rights
        if not rights.power("poweroff"):
            alive.why("Nothing here's allowed to shut the Pi down. In a terminal: sudo poweroff")
    return screen.picked


def _listen(screen, mirror, stop):
    """The mouse and the keyboard, if they'll work, and the clock."""
    events = queue.Queue()
    keyboard = None
    try:
        from .shell.keys import Keyboard
        keyboard = Keyboard()
        events = keyboard.events
        keyboard.start()
    except Exception:  # noqa: BLE001
        log.exception("no keyboard or mouse")
    drew = False
    while not screen.done.is_set():
        try:
            screen.event(events.get(timeout=0.25))
            while True:
                screen.event(events.get_nowait())
        except queue.Empty:
            pass
        except Exception:  # noqa: BLE001
            log.exception("safe mode, listening")
        screen.tick()
        mirror.poke()
        if not drew and mirror.done[1] is not None:                 # this much works. (It only counts for this start: not for the version)
            drew = True
            alive.up()
    time.sleep(1.2)                                                  # let ONE MOMENT... reach the glass
    if keyboard is not None:
        keyboard.stop.set()
    stop.set()
