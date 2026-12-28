"""Windows you can do everything in with one button of a mouse.

Whatever can be clicked is a "thing": a box, a name and what it does, noted
down as it's drawn. Arrows and Enter go round the same things for people with
keys. It fills in when you're on it, which costs a partial refresh, so hovering
only asks for a new frame when what's lit changes.
"""

from . import gfx
from .appbase import App
from .gfx import B, F12B, Wt


class Clicky(App):
    def __init__(self, shell):
        super().__init__(shell)
        self.sel = None                         # the key of what's picked, for people with keys
        self._things = []                       # [(box, key, action)] as drawn
        self._was_on = []                       # what the pointer was on in the last frame
        self._at = None                         # and where it was, inside this window
        self._box, self._focused = (0, 0, 0, 0), False

    # -- being used ----------------------------------------------------------------------------------------------
    def _on(self, x, y):
        """Everything at this spot that lights up."""
        return [key for (x0, y0, x1, y1), key, _ in self._things if x0 <= x <= x1 and y0 <= y <= y1]

    def mouse(self, kind, x, y, button=""):
        if kind == "move":                                            # is it something else that ought to be lit now?
            return not self.shell.menu and self._on(x, y) != self._was_on
        if kind != "down" or button != "left":
            return False
        for (x0, y0, x1, y1), key, action in self._things:
            if x0 <= x <= x1 and y0 <= y <= y1:
                self.sel = None
                action()
                return True
        return False

    def pick(self, ev):
        """Arrows and Enter, over whatever's there to click. True if that's what it was."""
        names = [k for _, k, _ in self._things]
        if not names:
            return False
        at = names.index(self.sel) if self.sel in names else -1
        if ev.name in ("down", "right", "tab"):
            self.sel = names[(at + 1) % len(names)]
        elif ev.name in ("up", "left"):
            self.sel = names[(at - 1) % len(names)] if at >= 0 else names[-1]
        elif ev.name == "enter":
            i = max(0, at)
            self.sel = names[i]
            self._things[i][2]()
        else:
            return False
        return True

    # -- drawing -------------------------------------------------------------------------------------------------
    def _begin(self, box, focused):
        """Start a frame. Returns the things that were in the last one."""
        self._box, self._focused = box, focused
        old, self._things = self._things, []
        sh = self.shell
        here = 1 if sh.second and sh.s2_app is self else 0
        self._at = (sh.px - box[0], sh.py - box[1]) if sh.pointer_on and sh.pscreen == here and not sh.menu else None
        self.stage_box = None
        return old

    @staticmethod
    def _tag(d, x, y, title):
        """A heading on a tag. Returns the next free line."""
        w = int(d.textlength(title, font=F12B))
        d.polygon([(x, y), (x + w + 14, y), (x + w + 7, y + 14), (x, y + 14)], fill=Wt)
        d.text((x + 5, y + 1), title, font=F12B, fill=B)
        return y + 22

    def _lit(self, box, key):
        """Is this what you're pointing at, or what you've picked with the arrows?"""
        x0, y0 = self._box[:2]
        b = (box[0] - x0, box[1] - y0, box[2] - x0, box[3] - y0)
        if self._at is not None:
            return b[0] <= self._at[0] <= b[2] and b[1] <= self._at[1] <= b[3]
        return self._focused and key == self.sel

    def _thing(self, box, key, action):
        x0, y0 = self._box[:2]
        self._things.append(((box[0] - x0, box[1] - y0, box[2] - x0, box[3] - y0), key, action))

    def _button(self, d, box, label, key, action, font=None):
        """A plate with two corners off. It fills in when you're on it."""
        x0, y0, x1, y1 = box
        lit = self._lit(box, key)
        c = 5
        d.polygon([(x0, y0), (x1 - c, y0), (x1, y0 + c), (x1, y1), (x0 + c, y1), (x0, y1 - c)], fill=Wt if lit else B, outline=Wt)
        d.line((x1 - c - 3, y0 + 2, x1 - 2, y0 + c + 3), fill=B if lit else Wt)
        font = font or F12B
        d.text(((x0 + x1) // 2, (y0 + y1) // 2 + 1), gfx.fit_text(d, label, font, x1 - x0 - 10), font=font, fill=B if lit else Wt, anchor="mm")
        self._thing(box, key, action)

    def _buttons(self, d, x0, x1, y, h, items, gap=6):
        """A row of them, sharing the width by how much each has to say."""
        says = [d.textlength(label, font=F12B) for label, _, _ in items]
        room = x1 - x0 - gap * (len(items) - 1) - sum(says)
        pad = max(6, min(82, room / max(1, len(items))))
        x = x0
        for (label, key, action), w in zip(items, says):
            self._button(d, (int(x), y, min(x1, int(x + w + pad) - 1), y + h), label, key, action)
            x += w + pad + gap
