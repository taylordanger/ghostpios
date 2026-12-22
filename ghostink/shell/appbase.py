"""The base every shell app builds on (see apps.py for the interface)."""


class App:
    title = "app"
    kind = "app"
    finished = False
    esc_closes = True          # Esc = back. Terminals and GUI programs keep Esc for themselves.
    dark = False               # white on black: True turns the drawing over, "native" paints its own black
    host = ""                  # who keeps the empty side of the screen company (deck.HOSTS)
    stage_box = None           # where they are in this frame, set while drawing
    grabs = False              # True while every key, F1 and the shortcuts included, belongs to the app
    keeps_awake = False        # True while it's worth watching without touching anything (no idle scenes)

    def __init__(self, shell):
        self.shell = shell

    def draw(self, img, d, box, focused):
        pass

    def key(self, ev):
        return False

    def mouse(self, kind, x, y, button=""):
        return False

    def wheel(self, steps, x, y):
        return False

    def tick(self, now):
        return False

    def close(self):
        pass
