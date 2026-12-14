import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pipeline.subtitles import caption_review, write_srt


class CaptionReview(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.clip = {"start": 1, "end": 4, "slug": "intro"}
        self.write([{"w": "Ready.", "s": 1, "e": 2},
                    {"w": "x" * 45 + ".", "s": 2, "e": 3},
                    {"w": "Final.", "s": 3.9998, "e": 4.2}])

    def write(self, words):
        (self.root / "transcript.json").write_text(json.dumps({"segments": [{"words": words}]}))

    def test_cue_numbers_and_clip_relative_times_match_the_export(self):
        result = caption_review(self.root, self.clip)
        self.assertFalse((self.root / "clips").exists())
        self.assertEqual(result["total"], 3)
        second, final = result["flagged"]
        self.assertEqual(second["reasons"], ["fast", "long"])
        self.assertEqual(final["duration_ms"], 1)
        self.assertEqual(final["reasons"], ["short", "fast"])
        content = Path(write_srt(self.root, self.clip)).read_text(encoding="utf-8")
        for row in result["flagged"]:
            self.assertIn(f"{row['cue']}\n{row['at']} -->", content)

    def test_threshold_equality_and_empty_transcript(self):
        self.write([{"s": 1, "e": 1.7, "w": "x" * 14}])
        self.assertEqual(caption_review(self.root, self.clip)["flagged"], [])
        self.write([])
        self.assertEqual(caption_review(self.root, self.clip)["total"], 0)

    def test_review_endpoint_and_missing_transcript(self):
        from fastapi.testclient import TestClient
        import server

        client = TestClient(server.app)
        (self.root / "job.json").write_text("{}")
        (self.root / "clips.json").write_text(json.dumps([self.clip]))
        with patch.object(server.config, "job_dir", return_value=str(self.root)):
            path = "/api/jobs/demo/clips/intro/caption-review"
            self.assertEqual(client.get(path).json(), caption_review(self.root, self.clip))
            (self.root / "transcript.json").unlink()
            self.assertEqual(client.get(path).status_code, 422)
