"""Exercise the 1-bit home and menu without launching hardware or external processes."""

import os
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PIL import ImageChops

from ghostink import config
from ghostink.shell import deck, launcher, town
from ghostink.shell.keys import KeyEvent, MotionEvent, MouseEvent
from ghostink.shell.ui import LAUNCHER, MENU_ROWS, Shell


class LauncherTest(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        env = patch.dict(os.environ, HOME=home.name, XDG_CONFIG_HOME=home.name)
        env.start()
        self.addCleanup(env.stop)

    def shell(self, size):
        sh = Shell(config.Config(panel="mock", timezone="off", senses="off", inbox="off"), size)
        self.addCleanup(sh.stop)
        sh.open_app = Mock()
        sh.pet.lines = lambda: None
        return sh

    def test_pages(self):
        self.assertLessEqual(set(town.KINDS), set(deck.GLYPHS))
        self.assertCountEqual([kind for kind, _ in LAUNCHER], town.KINDS + ["bluetooth"])      # it isn't somewhere you'd go
        for size in ((200, 200), (250, 122), (296, 128), (264, 176), (300, 400),
                     (340, 240), (400, 300), (640, 384), (800, 480)):
            with self.subTest(size=size):
                sh = self.shell(size)
                for i, (kind, _) in enumerate(LAUNCHER):
                    sh.render()
                    self.assertEqual(sh.img.mode, "1")
                    self.assertEqual(i, sh.launch_sel)
                    hits = {j: box for box, j in sh.hits["icons"]}
                    x, y, r, b = hits[i]
                    self.assertTrue(0 <= x < r < sh.W and sh.TOP <= y < b < sh.BOTTOM)
                    sh._click((x + r) // 2, (y + b) // 2, "left")
                    sh.open_app.assert_called_once_with(kind)
                    sh.open_app.reset_mock()
                    sh.handle(KeyEvent(0, "down", None))
                self.assertEqual(sh.launch_sel, 0)
                sh.handle(KeyEvent(0, "f1", None))
                for i in MENU_ROWS:
                    sh.render()
                    self.assertEqual(sh.menu_sel, i)
                    hits = {j: box for box, j in sh.hits["menu_items"]}
                    self.assertLess(hits[i][3], sh.BOTTOM)
                    sh.handle(KeyEvent(0, "down", None))

    @patch("ghostink.shell.clock.hhmm", return_value="23:59")
    def test_partial_refresh(self, _):
        sh = self.shell((400, 300))
        sh.render()
        frame = sh.img
        sh.render()
        self.assertIsNone(ImageChops.difference(frame, sh.img).getbbox())
        sh.handle(KeyEvent(0, "down", None))
        sh.render()
        self.assertEqual(sh.launch_sel, 1)
        # Only the list and the caption under the portrait change: she stays still.
        portrait = (170, sh.TOP, sh.W, sh.BOTTOM - 35)
        self.assertIsNone(ImageChops.difference(frame.crop(portrait), sh.img.crop(portrait)).getbbox())
        changed = ImageChops.difference(frame, sh.img).convert("L").histogram()[255]
        self.assertLess(changed, sh.W * sh.H // 10)              # well inside a quick partial refresh
        sh.handle(KeyEvent(0, "enter", None))
        sh.open_app.assert_called_once_with("notes")
        sh.on_motion(MotionEvent("tilt-right"))
        self.assertEqual(sh.launch_sel, 9)
        sh.render()
        box, _ = sh.hits["launcher_pages"][0]
        sh._click(box[0], box[1], "left")
        self.assertEqual(sh.launch_sel, 1)
        sh.handle_mouse(MouseEvent("wheel", steps=-1))
        self.assertEqual(sh.launch_sel, 2)

    def test_short_menu_clicks(self):
        sh = self.shell((250, 122))
        sh.handle(KeyEvent(0, "f1", None))
        seen = set()
        for _ in MENU_ROWS:
            sh.render()
            seen.update(i for box, i in sh.hits["menu_items"])
            box, target = sh.hits["menu_pages"][1]
            sh._click(box[0], box[1], "left")
            self.assertEqual(sh.menu_sel, target)
            if target == MENU_ROWS[0]:
                break
        self.assertEqual(seen, set(MENU_ROWS))

    def test_home_preference(self):
        sh = self.shell((400, 300))
        for style in ("town", "icons", "launcher"):
            sh.run_action("home-style")
            sh.render()
            self.assertEqual(config.load([config.state_path()]).home, style)


if __name__ == "__main__":
    unittest.main()
