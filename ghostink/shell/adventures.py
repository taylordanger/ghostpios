"""Adventures: interactive fiction (Zork's kind) from ~/games, played in a
terminal window with frotz. Turn-based text is what e-paper was born for.

Story files (.z3, .z5, .z8, .zblorb...) downloaded in the Web app or sent from
your phone land in ~/games by themselves. f opens the IF Archive's shelf of
them in Web.

Keys: Enter play, f find games, F5 look again.
"""

import os
import shutil

from .appbase import App
from .gfx import B, F12
from .widgets import ListView

GAMES_DIR = os.path.expanduser("~/games")
EXT = (".z1", ".z2", ".z3", ".z4", ".z5", ".z6", ".z7", ".z8", ".zblorb", ".zlb")
FIND_URL = "https://www.ifarchive.org/if-archive/games/zcode/"


def pretty(path):
    name = os.path.splitext(os.path.basename(path))[0]
    return name.replace("_", " ").replace("-", " ").strip().title() or name


def play(shell, path):
    """Start a story in a terminal window."""
    games_path = "/usr/games:/usr/local/games"                 # where Debian puts frotz
    prog = (shutil.which("frotz") or shutil.which("dfrotz") or shutil.which("frotz", path=games_path)
            or shutil.which("dfrotz", path=games_path))
    if not prog:
        shell.alert("error", "No frotz yet", ["It plays the stories.", "Apps > Add programs", "> frotz"])
        return None
    return shell.open_command(pretty(path), [prog, path], "frotz:" + os.path.basename(path))


class AdventuresApp(App):
    title = "adventures"
    kind = "adventures"
    host = "adventures"
    dark = True

    def __init__(self, shell):
        super().__init__(shell)
        self.list = ListView(self)
        self._scan()

    def _scan(self):
        try:
            self.games = sorted((os.path.join(GAMES_DIR, n) for n in os.listdir(GAMES_DIR)
                                 if n.lower().endswith(EXT)), key=lambda p: pretty(p).lower())
        except OSError:
            self.games = []

    def hint(self):
        return "enter: play  f: find games"

    def key(self, ev):
        if self.list.key(ev.name, len(self.games)):
            return True
        if ev.name == "enter" and self.games:
            play(self.shell, self.games[self.list.sel])
        elif ev.char == "f":
            web = self.shell.open_app("web")
            if web is not None:
                web.go(FIND_URL)
        elif ev.name == "f5":
            self._scan()
        else:
            return False
        return True

    def mouse(self, kind, x, y, button=""):
        if kind != "down" or button != "left":
            return False
        i = self.list.click(y)
        if i is not None and 0 <= i < len(self.games):
            if i == self.list.sel:
                play(self.shell, self.games[i])
            self.list.sel = i
            return True
        return False

    def tick(self, now):
        n = len(self.games)
        if int(now) % 10 == 0:
            self._scan()
        return len(self.games) != n

    def draw(self, img, d, box, focused):
        x0, y0, x1, y1 = box
        rows = [(pretty(p), os.path.splitext(p)[1][1:], False) for p in self.games]
        self.list.draw(img, d, (x0, y0, x1, y1 - 16), "ADVENTURES", rows, focused,
                       ["No stories yet.", "", "f opens the IF Archive in Web: pick a .z5",
                        "or .z8 and it lands in ~/games. Free", "horror to try: Anchorhead, Shade."])
        d.text((x0, y1 - 12), "frotz plays them; save with SAVE, quit with QUIT", font=F12, fill=B)
