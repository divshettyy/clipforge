"""Unit tests for pipeline.metadata cleaners and bulk-failure isolation (no LLM)."""
import json
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from pipeline import metadata  # noqa: E402


class Cleaners(unittest.TestCase):
    def test_title_always_ends_with_shorts_and_fits(self):
        t = metadata._clean_title("x" * 300, "fb")
        self.assertTrue(t.endswith(" #Shorts"))
        self.assertLessEqual(len(t), metadata.TITLE_MAX)

    def test_title_strips_existing_tag_and_uses_fallback(self):
        self.assertEqual(metadata._clean_title("Hello #shorts", "fb"), "Hello #Shorts")
        self.assertEqual(metadata._clean_title("", "fb"), "fb #Shorts")

    def test_tags_dedupe_lowercase_and_limit(self):
        tags = metadata._clean_tags(["#Foo", "foo", "Bar  Baz"] + [f"t{i}" for i in range(40)])
        self.assertEqual(tags[:2], ["foo", "bar baz"])
        self.assertLessEqual(len(tags), metadata.TAGS_COUNT_MAX)
        self.assertLessEqual(len(",".join(tags)), metadata.TAGS_TOTAL_MAX)

    def test_hashtags_drop_shorts_and_prefix(self):
        self.assertEqual(metadata._clean_hashtags(["#Shorts", "fitness", "#Gym  extra"]),
                         ["#fitness", "#Gym"])

    def test_strip_fences(self):
        self.assertEqual(json.loads(metadata._strip_fences('```json\n{"a":1}\n```')), {"a": 1})
        self.assertEqual(json.loads(metadata._strip_fences('Sure! {"a":1} done')), {"a": 1})


class BulkIsolation(unittest.TestCase):
    def test_one_failing_clip_does_not_lose_others(self):
        calls = []

        def fake_complete(prompt, system=None, max_tokens=0):
            calls.append(prompt)
            if len(calls) == 1:
                raise RuntimeError("llm down")
            return json.dumps({"title": "Good", "description": "d", "tags": ["a"], "hashtags": ["#x"]})

        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "clips.json"), "w") as fh:
                json.dump([{"slug": "a", "start": 0, "end": 5}, {"slug": "b", "start": 5, "end": 9}], fh)
            fake = types.SimpleNamespace(complete=fake_complete)
            with mock.patch.dict(sys.modules, {"llm": fake}):
                out = metadata.generate_metadata(d)
            self.assertIn("youtube_error", out[0])
            self.assertEqual(out[1]["youtube"]["title"], "Good #Shorts")
            with open(os.path.join(d, "clips.json")) as fh:
                self.assertIn("youtube", json.load(fh)[1])


if __name__ == "__main__":
    unittest.main()
