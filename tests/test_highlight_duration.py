import unittest
from pipeline.highlight import _adjust_score

BASE = {"dead_air": 0.0, "wps": 3.0, "lead_in": 0.0}


class DurationFit(unittest.TestCase):
    def test_sweet_spot_bonus(self):
        self.assertEqual(_adjust_score(60, dict(BASE, duration=40)), _adjust_score(60, BASE) + 2)

    def test_too_short_penalty(self):
        self.assertEqual(_adjust_score(60, dict(BASE, duration=8)), _adjust_score(60, BASE) - 4)

    def test_too_long_penalty(self):
        self.assertEqual(_adjust_score(60, dict(BASE, duration=90)), _adjust_score(60, BASE) - 3)

    def test_neutral_between(self):
        self.assertEqual(_adjust_score(60, dict(BASE, duration=15)), _adjust_score(60, BASE))

    def test_bounded(self):
        self.assertEqual(_adjust_score(99, dict(BASE, duration=40)), 100)


if __name__ == "__main__":
    unittest.main()
