"""The base every shell app builds on (see apps.py for the interface)."""


class App:
    title = "app"
    kind = "app"
    finished = False
    esc_closes = True          # Esc = back. Terminals and GUI programs keep Esc for themselves.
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
