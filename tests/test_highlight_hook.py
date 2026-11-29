import unittest
from pipeline.highlight import _opens_with_hook, _adjust_score

SEGS = [{"start": 10.0, "end": 13.0, "text": "Why do 90% of startups fail?"},
        {"start": 13.0, "end": 16.0, "text": "Because nobody wants it."}]
PLAIN = [{"start": 10.0, "end": 13.0, "text": "So anyway we went to the shop."}]


class Hook(unittest.TestCase):
    def test_question_or_number_opens(self):
        self.assertTrue(_opens_with_hook(10.0, SEGS))

    def test_plain_opening(self):
        self.assertFalse(_opens_with_hook(10.0, PLAIN))

    def test_no_segments(self):
        self.assertFalse(_opens_with_hook(0.0, []))

    def test_late_hook_ignored(self):
        self.assertFalse(_opens_with_hook(0.0, SEGS))

    def test_score_bonus(self):
        base = {"dead_air": 0.0, "wps": 3.0, "lead_in": 0.0}
        self.assertEqual(_adjust_score(60, dict(base, hook=True)), _adjust_score(60, base) + 2)


if __name__ == "__main__":
    unittest.main()
