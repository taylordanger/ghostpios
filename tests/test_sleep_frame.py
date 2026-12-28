"""Simulate a sleep request arriving while Mirror is sampling the previous frame."""

import os
import sys
import unittest
from unittest.mock import Mock

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ghostink.config import Config
from ghostink.mirror import Mirror


class SleepFrameTest(unittest.TestCase):
    def test_final_frame_before_sleep(self):
        before = np.zeros((8, 8), dtype=np.uint8)
        after = np.full_like(before, 255)
        panel = Mock(awake=True, supports_partial=True)
        source = Mock(ready=True, moused=0.0)
        source.gray.side_effect = lambda raw: raw
        mirror = Mirror(source, panel, 0, Config(settle_ms=0, poll_ms=0))
        order = []
        panel.sleep.side_effect = lambda: order.append("sleep")
        panel.show_full.side_effect = lambda buf: order.append("full")

        # Initial sample, startup push, stale sample, final frame, idle.
        frames = iter([before, before, None, after, after])

        def read():
            frame = next(frames)
            if frame is None:
                mirror.request_sleep()
                return before
            return frame

        source.raw.side_effect = read
        stop = Mock()
        stop.is_set.side_effect = [False] * 4 + [True]
        mirror.run(stop)
        self.assertEqual(order, ["full", "full", "sleep"])


if __name__ == "__main__":
    unittest.main()
