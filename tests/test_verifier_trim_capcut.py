"""C2 verifier/trim + C5 CapCut guard. Mocked model only; no live LLM,
no ffmpeg, synthetic transcript. Live verifier quality is not proven here.
"""
import importlib.util
import json
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, rel))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


verifier = _load("verifier", "pipeline/verifier.py")
trim = _load("trim", "pipeline/trim.py")
capcut = _load("capcut_guard", "pipeline/capcut_guard.py")

TRANSCRIPT = {"duration": 30.0, "segments": [
    {"start": 0.0, "end": 10.0, "text": "Intro words here. The hook lands now.",
     "words": [{"w": "Intro", "s": 0.0, "e": 0.5},
               {"w": "words", "s": 0.5, "e": 1.0},
               {"w": "here.", "s": 1.0, "e": 1.5},
               {"w": "The", "s": 2.0, "e": 2.3},
               {"w": "hook", "s": 2.3, "e": 2.7},
               {"w": "lands", "s": 2.7, "e": 3.1},
               {"w": "now.", "s": 3.1, "e": 3.6}]},
    {"start": 10.0, "end": 20.0, "text": "Payoff sentence completes it.",
     "words": [{"w": "Payoff", "s": 10.0, "e": 10.5},
               {"w": "sentence", "s": 10.5, "e": 11.0},
               {"w": "completes", "s": 11.0, "e": 11.6},
               {"w": "it.", "s": 11.6, "e": 12.0}]},
]}


def _clip(score=80):
    return {"slug": "demo", "start": 2.0, "end": 12.0, "score": score,
            "status": "done", "boundary": {"clean_start": True}}


class VerifierTest(unittest.TestCase):
    def test_clip_transcript_is_window_only(self):
        text = verifier.clip_transcript(TRANSCRIPT, 2.0, 12.0)
        self.assertEqual(text, "The hook lands now. Payoff sentence completes it.")
        self.assertNotIn("Intro", text)

    def test_clean_verdict_no_demotion(self):
        seen = {}

        def fake(prompt, system="", max_tokens=0):
            seen["prompt"] = prompt
            return json.dumps({"starts_abruptly": False, "ends_abruptly": False,
                               "needs_context": False,
                               "suggested_extend": "none", "reason": "complete"})
        clip = _clip()
        rec = verifier.verify_clip(clip, TRANSCRIPT, fake)
        self.assertTrue(rec["ran"])
        self.assertEqual(rec["demotion"], 0)
        self.assertEqual(clip["score"], 80)
        # Model saw only the clip transcript, never the intro.
        self.assertNotIn("Intro", seen["prompt"])

    def test_failing_verdict_demotes_not_drops(self):
        def fake(prompt, system="", max_tokens=0):
            return ('```json\n{"starts_abruptly": true, "ends_abruptly": false,'
                    ' "needs_context": true, "suggested_extend": "start",'
                    ' "reason": "opens mid-thought"}\n```')
        clip = _clip()
        rec = verifier.verify_clip(clip, TRANSCRIPT, fake)
        self.assertEqual(rec["demotion"], 18)
        self.assertEqual(clip["score"], 62)
        self.assertEqual(rec["score_before"], 80)
        self.assertTrue(clip["boundary"]["needs_context"])

    def test_model_failure_labels_not_fakes(self):
        def boom(prompt, system="", max_tokens=0):
            raise RuntimeError("model down")
        clip = _clip()
        rec = verifier.verify_clip(clip, TRANSCRIPT, boom)
        self.assertFalse(rec["ran"])
        self.assertIn("model down", rec["reason"])
        self.assertEqual(clip["score"], 80)  # unchanged, not a fake pass

    def test_unparseable_and_partial_verdicts_rejected(self):
        for reply in ("looks fine to me", '{"starts_abruptly": false}',
                      '{"starts_abruptly": "no", "ends_abruptly": false,'
                      ' "needs_context": false}'):
            with self.assertRaises(ValueError):
                verifier.parse_verdict(reply)

    def test_no_speech_skips(self):
        clip = dict(_clip(), start=25.0, end=29.0)
        rec = verifier.verify_clip(clip, TRANSCRIPT,
                                   lambda *a, **k: self.fail("must not call"))
        self.assertFalse(rec["ran"])

    def test_verify_clips_reranks(self):
        replies = iter([
            json.dumps({"starts_abruptly": True, "ends_abruptly": True,
                        "needs_context": True, "suggested_extend": "both",
                        "reason": "bad"}),
            json.dumps({"starts_abruptly": False, "ends_abruptly": False,
                        "needs_context": False, "suggested_extend": "none",
                        "reason": "good"})])
        a, b = _clip(90), dict(_clip(70), slug="other")
        out = verifier.verify_clips([a, b], TRANSCRIPT,
                                    lambda *x, **k: next(replies))
        self.assertEqual(out[0]["slug"], "other")


class TrimTest(unittest.TestCase):
    SENTENCES = [{"start": 0.0, "end": 1.5}, {"start": 2.0, "end": 3.6},
                 {"start": 10.0, "end": 12.0}]

    def test_nudge_both_ends_and_history(self):
        clip = _clip()
        trim.apply_trim(clip, {"action": "nudge_start", "delta": -0.5},
                        duration=30.0)
        trim.apply_trim(clip, {"action": "nudge_end", "delta": 0.1},
                        duration=30.0)
        self.assertEqual((clip["start"], clip["end"]), (1.5, 12.1))
        self.assertEqual(clip["status"], "pending")
        self.assertEqual(len(clip["boundary"]["trim_history"]), 2)

    def test_explicit_window(self):
        clip = _clip()
        trim.apply_trim(clip, {"start": 1.0, "end": 9.0}, duration=30.0)
        self.assertEqual((clip["start"], clip["end"]), (1.0, 9.0))

    def test_extend_to_sentence(self):
        clip = dict(_clip(), start=2.4, end=11.0)
        trim.apply_trim(clip, {"action": "extend_to_sentence_end"},
                        duration=30.0, sentences=self.SENTENCES)
        self.assertEqual(clip["end"], 12.0)
        trim.apply_trim(clip, {"action": "extend_to_sentence_start"},
                        duration=30.0, sentences=self.SENTENCES)
        self.assertEqual(clip["start"], 2.0)

    def test_invalid_trims_leave_clip_unchanged(self):
        bad = [{"action": "nudge_start", "delta": 0},
               {"action": "nudge_end", "delta": 5},
               {"action": "delete_everything"},
               {"start": -1, "end": 5},
               {"start": 5, "end": 5.5},
               {"start": 0, "end": 99},
               {"start": "soon"},
               {},
               {"action": "extend_to_sentence_end"}]  # no sentences given
        for body in bad:
            clip = _clip()
            with self.assertRaises(ValueError, msg=str(body)):
                trim.apply_trim(clip, body, duration=30.0)
            self.assertEqual((clip["start"], clip["end"]), (2.0, 12.0))

    def test_words_in_window_only(self):
        words = trim.words_in_window(TRANSCRIPT, 2.0, 3.6)
        self.assertEqual([w["w"] for w in words],
                         ["The", "hook", "lands", "now."])


class CapCutGuardTest(unittest.TestCase):
    FIXTURE = {"capcut_version": "1.2.3", "sanitised": True,
               "windows_open_test": True, "files": ["draft_content.json"]}

    def test_disabled_without_fixture(self):
        a = capcut.assess_capcut("1.2.3", None)
        self.assertFalse(a["enabled"])
        self.assertTrue(a["experimental"])
        self.assertTrue(any("sample draft" in n for n in a["needs"]))

    def test_disabled_on_version_mismatch(self):
        a = capcut.assess_capcut("9.9.9", self.FIXTURE)
        self.assertFalse(a["enabled"])
        self.assertTrue(any("9.9.9" in n for n in a["needs"]))

    def test_disabled_without_windows_proof(self):
        fixture = dict(self.FIXTURE, windows_open_test=False)
        self.assertFalse(capcut.assess_capcut("1.2.3", fixture)["enabled"])

    def test_enabled_only_with_exact_fixture_and_proof(self):
        a = capcut.assess_capcut("v1.2.3", self.FIXTURE)
        self.assertTrue(a["enabled"])
        self.assertIn("experimental", a["reason"])

    def test_writer_always_refuses_no_fake_claim(self):
        with self.assertRaises(capcut.CapCutDisabled):
            capcut.write_capcut_draft(requested_version="1.2.3",
                                      fixture=self.FIXTURE)


if __name__ == "__main__":
    unittest.main()
