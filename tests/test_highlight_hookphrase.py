import os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import highlight as h


def seg(text):
    return [{"start": 10.0, "end": 14.0, "text": text}]


class TestHookPhrases(unittest.TestCase):
    def test_pattern_interrupt_openers_count(self):
        for t in ["Nobody tells you this about money", "Here's why it fails", "Stop doing this at the gym",
                  "Most people get this wrong", "What if you could skip it"]:
            self.assertTrue(h._opens_with_hook(10.0, seg(t)), t)

    def test_plain_opener_is_not_a_hook(self):
        self.assertFalse(h._opens_with_hook(10.0, seg("So yeah we kind of went to the store")))

    def test_phrase_outside_window_ignored(self):
        self.assertFalse(h._opens_with_hook(0.0, [{"start": 10.0, "end": 14.0, "text": "Nobody tells you"}]))


if __name__ == "__main__":
    unittest.main()
