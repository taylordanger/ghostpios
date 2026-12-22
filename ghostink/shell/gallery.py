"""Gallery: pictures from ~/Pictures, dithered for the panel. A slideshow
turns the panel into a photo frame (one picture every gallery_every minutes;
e-paper keeps it there for free).

Keys: Enter view, ← → previous / next, s slideshow, Esc back.
"""

import os
import time

from PIL import Image, ImageOps

from .appbase import App
from .gfx import B, F12, Wt
from .widgets import ListView

FOLDER = os.path.expanduser("~/Pictures")
EXT = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp")


def dither(path, w, h):
    """A picture fitted into w x h as 1-bit, or None if it can't be read."""
    try:
        im = Image.open(path)
        im.draft("L", (w * 2, h * 2))
        im = ImageOps.exif_transpose(im)
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA")
            bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
            bg.alpha_composite(im)
            im = bg
        im = im.convert("L")
    except Exception:  # noqa: BLE001  not a picture, or a broken one
        return None
    scale = min(w / im.width, h / im.height)
    size = (max(1, int(im.width * scale)), max(1, int(im.height * scale)))
    return ImageOps.autocontrast(im.resize(size, Image.LANCZOS), cutoff=1).convert("1")


class GalleryApp(App):
    title = "gallery"
    kind = "gallery"
    host = "gallery"
    named = True

    def __init__(self, shell):
        super().__init__(shell)
        self.list = ListView(self)
        self.view = "list"
        self.i = 0
        self.slideshow = False
        self.every = 60 * float(getattr(getattr(shell, "cfg", None), "gallery_every", 5) or 5)
        self.shown_at = time.monotonic()
        self.cache = {}
        self._scan()

    @property
    def keeps_awake(self):
        return self.slideshow and self.view == "view"     # a slideshow is its own idle screen

    def _scan(self):
        try:
            self.pics = sorted(os.path.join(FOLDER, n) for n in os.listdir(FOLDER)
                               if n.lower().endswith(EXT) and not n.startswith("."))
        except OSError:
            self.pics = []

    def name(self):
        if self.view == "view" and self.pics:
            return os.path.basename(self.pics[self.i])
        return "gallery"

    def show_path(self, path):
        self._scan()
        if path in self.pics:
            self.i = self.pics.index(path)
            self.view = "view"
            self.shown_at = time.monotonic()

    @property
    def esc_closes(self):
        return self.view == "list"

    def hint(self):
        return "← →  s: slideshow  esc: back" if self.view == "view" else "enter: view  s: slideshow"

    def _step(self, n):
        if self.pics:
            self.i = (self.i + n) % len(self.pics)
            self.shown_at = time.monotonic()
            if not self.slideshow:
                from ..club import earn
                earn.event("gallery")                # Dead Air: cards hide behind pictures

    def key(self, ev):
        if self.view == "list":
            if self.list.key(ev.name, len(self.pics)):
                return True
            if ev.name == "enter" and self.pics:
                self.i, self.view = self.list.sel, "view"
                self.shown_at = time.monotonic()
            elif ev.char == "s" and self.pics:
                self.i, self.view, self.slideshow = self.list.sel, "view", True
                self.shown_at = time.monotonic()
            elif ev.name == "f5":
                self._scan()
            else:
                return False
            return True
        if ev.name == "esc":
            self.view, self.slideshow = "list", False
            self.list.sel = self.i
        elif ev.name in ("right", "space", "down", "pagedown"):
            self._step(1)
        elif ev.name in ("left", "up", "pageup", "backspace"):
            self._step(-1)
        elif ev.char == "s":
            self.slideshow = not self.slideshow
            self.shell.say([f"Slideshow {'on' if self.slideshow else 'off'}."], 3)
        else:
            return False
        return True

    def mouse(self, kind, x, y, button=""):
        if kind != "down" or button != "left":
            return False
        if self.view == "view":
            self._step(1 if x > getattr(self, "_w", 0) // 2 else -1)
            return True
        i = self.list.click(y)
        if i is not None and 0 <= i < len(self.pics):
            if i == self.list.sel:
                self.i, self.view = i, "view"
            self.list.sel = i
            return True
        return False

    def tick(self, now):
        if self.slideshow and self.view == "view" and time.monotonic() - self.shown_at >= self.every:
            self._step(1)
            return True
        return False

    @property
    def dark(self):
        return self.view == "list" or not self.pics

    def draw(self, img, d, box, focused):
        x0, y0, x1, y1 = box
        self._w = x1 - x0
        if self.view == "list" or not self.pics:
            rows = [(os.path.basename(p), "", False) for p in self.pics]
            self.list.draw(img, d, box, "PICTURES", rows, focused,
                           ["No pictures yet. Put some in", "~/Pictures, or send them from your", "phone (Inbox)."])
            return
        path = self.pics[self.i]
        w, h = x1 - x0, y1 - y0 - 15
        key = (path, w, h)
        if key not in self.cache:
            self.cache = {key: dither(path, w, h)}             # just the one: pictures are big
        pic = self.cache[key]
        if pic is None:
            from .web import ghost_card
            ghost_card(img, d, (x0, y0, x1, y0 + h), self.shell.sprites, path, "fail", "can't read this one")
        else:
            px, py = x0 + (w - pic.width) // 2, y0 + (h - pic.height) // 2
            img.paste(pic, (px, py))
        d.rectangle([x0 - 2, y1 - 13, x1 + 2, y1 + 2], fill=Wt)
        d.text((x0, y1 - 12), f"{self.i + 1}/{len(self.pics)}  {os.path.basename(path)}", font=F12, fill=B)
        if self.slideshow:
            d.text((x1, y1 - 12), f"slideshow · {int(self.every // 60)} min", font=F12, fill=B, anchor="ra")
