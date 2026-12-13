"""Protect late words from rounding down to a zero-length cue."""
import json
from pathlib import Path
import tempfile
import unittest


def captions(root):
    from pipeline.subtitles import write_srt
    failures = 0
    for precision in [.00001,.0001,.0004,.00049,.00051,.00099,.0011,.02]:
        word = {"w":"Final.", "s":1-precision, "e":1.2}
        (root/'transcript.json').write_text(json.dumps({"segments":[{"words":[word]}]}))
        srt = Path(write_srt(str(root), {"start":0,"end":1,"slug":"sample"})).read_text()
        start, end = srt.splitlines()[1].split(' --> ')
        failures += int(not ('00:00:00,000' <= start < end <= '00:00:01,000'))
        assert 'Final.' in srt
    return {"zero_duration":failures,"tested":8}


class SubtitleBoundsTests(unittest.TestCase):
    def test_near_end_words_have_positive_duration(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(captions(Path(folder))["zero_duration"], 0)
