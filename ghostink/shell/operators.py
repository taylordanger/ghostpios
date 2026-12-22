"""The kids from The Sixth Light, running the field kit.

Nell knows routes, Inez listens to the wire, Dev keeps the instruments. Each
one takes a corner of their screen and says the one thing that matters.
"""

from PIL import Image

from ..club import sixth_light as SL
from . import deck, gfx, kana
from .gfx import B, F12, F12B, Wt

_faces = {}
JOB = {"nell": ("NELL", "ナビ"), "inez": ("INEZ", "デンパ"), "dev": ("DEV", "カンカク")}


def face(who, size=48):
    key = (who, size)
    if key not in _faces:
        with Image.open(SL.DIR / f"art/friend_{who}.png") as im:
            g = im.convert("L").crop((24, 6, 120, 102))
        if size != 96:
            g = g.resize((size, size), Image.BOX).point(lambda v: 255 if v >= 110 else 0)
        _faces[key] = g.convert("1")
    return _faces[key]


def panel(img, d, box, who, lines):
    """A portrait, a name tag and up to a few lines of speech. Returns the bottom edge."""
    x0, y0, x1, y1 = box
    name, job = JOB[who]
    size = 48
    d.rectangle([x0, y0, x0 + size + 3, y0 + size + 3], fill=Wt, outline=B)
    img.paste(face(who, size), (x0 + 2, y0 + 2))
    deck.keep((x0, y0, x0 + size + 3, y0 + size + 3))
    tx = x0 + size + 10
    w = int(d.textlength(name, font=F12B))
    d.rectangle([tx - 3, y0, tx + w + 5 + 9 * len(job), y0 + 12], fill=B)
    d.text((tx, y0), name, font=F12B, fill=Wt)
    kana.draw(d, tx + w + 5, y0 + 3, job, Wt)
    y = y0 + 15
    cols = max(8, (x1 - tx) // 6)
    for t in [w for ln in lines for w in gfx.wrap(ln, cols * 6)][: max(1, (y1 - y) // 12)]:
        d.text((tx, y), t, font=F12, fill=B)
        y += 12
    return max(y, y0 + size + 4)


def tabs(d, box, names, sel, focused=True):
    """A row of tabs along the top; returns [(box, index)] and the y under them."""
    x0, y0, x1, _ = box
    out, x = [], x0
    for i, n in enumerate(names):
        w = int(d.textlength(n, font=F12B)) + 9
        b = (x, y0, x + w, y0 + 14)
        if i == sel:
            d.rectangle(b, fill=B)
        else:
            d.line([x, y0 + 14, x + w, y0 + 14], fill=B)
        d.text((x + 5, y0 + 1), n, font=F12B if i == sel else F12, fill=Wt if i == sel else B)
        out.append((b, i))
        x += w + 1
    d.line([x, y0 + 14, x1, y0 + 14], fill=B)
    return out, y0 + 18


class TabbedApp:
    """Mixin: self.TABS, self.tab, self.tab_boxes; Tab key and clicks change it."""

    TABS = ()
    tab = 0
    tab_boxes = ()

    def tab_key(self, ev):
        if ev.name == "tab" or (ev.char == "]"):
            self.set_tab((self.tab + 1) % len(self.TABS))
        elif ev.char == "[":
            self.set_tab((self.tab - 1) % len(self.TABS))
        elif ev.char and ev.char in "123456789" and int(ev.char) <= len(self.TABS):
            self.set_tab(int(ev.char) - 1)
        else:
            return False
        return True

    def tab_click(self, x, y):
        for b, i in self.tab_boxes:
            if b[0] - self._ox <= x <= b[2] - self._ox and b[1] - self._oy <= y <= b[3] - self._oy:
                self.set_tab(i)
                return True
        return False

    def set_tab(self, i):
        self.tab = i

    def draw_tabs(self, d, box, focused):
        self._ox, self._oy = box[0], box[1]
        self.tab_boxes, y = tabs(d, box, self.TABS, self.tab, focused)
        return y
