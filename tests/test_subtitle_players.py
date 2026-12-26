"""Check cue boundaries with both paragraph-based readers and FFprobe."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from pipeline.subtitles import write_srt


class SubtitlePlayers(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        words = [
            {"s": 4.125, "e": 4.41, "w": "First.\r\n\r\nSecond."},
            {"s": 4.63, "e": 4.78, "w": "東京。"},
            {"s": 4.9998, "e": 5.1, "w": "Final."},
        ]
        (root / "transcript.json").write_text(
            json.dumps({"segments": [{"words": words}]}), encoding="utf-8"
        )
        self.path = Path(write_srt(temp.name, {"slug": "clip", "start": 4, "end": 5},
                                   words_per_line=1))

    def test_blank_lines_inside_one_token_cannot_split_a_cue(self):
        cues = self.path.read_text(encoding="utf-8").strip().split("\n\n")
        self.assertEqual([c.splitlines()[-1] for c in cues],
                         ["First. Second.", "東京。", "Final."])
        self.assertTrue(all(len(c.splitlines()) == 3 for c in cues))

    @unittest.skipUnless(shutil.which("ffprobe"), "requires FFprobe")
    def test_player_packet_times_match_the_clipped_transcript(self):
        result = subprocess.check_output([
            "ffprobe", "-v", "error", "-show_entries", "packet=pts,duration:stream=time_base",
            "-of", "json", str(self.path),
        ], timeout=15)
        parsed = json.loads(result)
        self.assertEqual(parsed["streams"][0]["time_base"], "1/1000")
        self.assertEqual([(p["pts"], p["duration"]) for p in parsed["packets"]],
                         [(125, 285), (630, 150), (999, 1)])
