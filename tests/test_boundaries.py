"""C1 sentence-aware boundaries: synthetic transcripts only, no ffmpeg/LLM."""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import boundaries as b  # noqa: E402


def transcript(sentences, gap=0.8, punctuated=True, duration=None):
    """sentences: list of strings. Words 0.4s, 0.1s intra-gap."""
    words, t = [], 0.0
    for sent in sentences:
        for w in sent.split():
            words.append({"w": w, "s": round(t, 3), "e": round(t + 0.4, 3)})
            t += 0.5
        t += gap - 0.1
    return {"duration": duration if duration is not None else round(t, 3),
            "segments": [{"start": 0.0, "end": round(t, 3),
                          "text": " ".join(sentences), "words": words}]}


def mid_word(t, tr):
    return any(w["s"] < t < w["e"]
               for seg in tr["segments"] for w in seg.get("words", []))


class SnapTests(unittest.TestCase):
    def test_mid_sentence_pick_extends_to_sentence_edges(self):
        tr = transcript(["Nobody tells you this secret.",
                         "It changes everything you do.",
                         "Try it today and see."])
        s, e, meta = b.snap_sentence(1.2, 4.6, tr)
        self.assertLessEqual(s, 0.0 + 0.001)
        self.assertGreaterEqual(e, 5.4)          # end of sentence 2
        self.assertTrue(meta["clean_start"] and meta["clean_end"])
        self.assertEqual(meta["confidence"], "high")
        self.assertFalse(mid_word(s, tr) or mid_word(e, tr))

    def test_abbreviation_decimal_initial_do_not_split(self):
        tr = transcript(["Dr. Rao said 3.5 percent, e.g. roughly.",
                         "J. Smith agreed with that."])
        sents, signal = b.segment_sentences(tr)
        self.assertEqual(signal, "punctuation")
        self.assertEqual(len(sents), 2)

    def test_unpunctuated_falls_back_to_silence_gaps(self):
        tr = transcript(["nobody tells you this secret",
                         "it changes everything you do"], gap=1.2)
        s, e, meta = b.snap_sentence(1.0, 4.0, tr)
        self.assertEqual(meta["signal"], "silence")
        self.assertEqual(meta["confidence"], "medium")
        self.assertTrue(meta["clean_start"] and meta["clean_end"])
        self.assertFalse(mid_word(s, tr) or mid_word(e, tr))

    def test_no_words_keeps_old_segment_snap_low_confidence(self):
        tr = {"duration": 20.0, "segments": [
            {"start": 0.0, "end": 4.0, "text": "One."},
            {"start": 4.0, "end": 9.5, "text": "Two."}]}
        s, e, meta = b.snap_sentence(4.6, 9.0, tr)
        self.assertEqual((s, e), (4.0, 9.5))
        self.assertEqual(meta["confidence"], "low")
        self.assertFalse(meta["clean_start"])

    def test_padding_clamped_by_neighbour_words_and_zero(self):
        # Tight 0.15s inter-sentence gap: 0.25s end-pad must not eat the
        # next sentence's first word; start pad must not cross 0.
        tr = transcript(["First sentence ends here.",
                         "Second sentence starts now."], gap=0.15)
        s, e, meta = b.snap_sentence(0.6, 1.8, tr)
        self.assertEqual(s, 0.0)
        next_word_start = tr["segments"][0]["words"][4]["s"]
        self.assertLessEqual(e, next_word_start)
        self.assertLess(meta["pad_end"], 0.25)

    def test_cap_trims_whole_sentences_never_mid_sentence(self):
        tr = transcript([" ".join(["word"] * 20) + ".",
                         " ".join(["more"] * 20) + ".",
                         " ".join(["last"] * 20) + "."])
        s, e, meta = b.snap_sentence(1.0, 29.0, tr, max_len=15.0)
        self.assertTrue(meta["truncated_to_sentence"])
        self.assertLessEqual(e - s, 15.0 + 0.37)  # + padding
        self.assertFalse(mid_word(e, tr))

    def test_single_sentence_over_cap_kept_whole_and_flagged(self):
        tr = transcript([" ".join(["word"] * 40) + "."])
        s, e, meta = b.snap_sentence(2.0, 18.0, tr, max_len=10.0)
        self.assertTrue(meta["over_max_len"])
        self.assertGreater(e - s, 10.0)
        self.assertTrue(meta["clean_end"])

    def test_pronoun_opener_flags_and_extends_for_context(self):
        tr = transcript(["The market crashed hard yesterday.",
                         "It wiped out every small investor.",
                         "Nobody saw it coming at all."])
        s, e, meta = b.snap_sentence(4.2, 6.5, tr)  # inside "It wiped..."
        self.assertTrue(meta["needs_context"])
        self.assertLessEqual(s, 0.001)  # pulled context sentence in

    def test_pick_in_silence_gap_expands_to_next_sentence(self):
        tr = transcript(["First sentence is here.",
                         "Second sentence is there."], gap=2.0)
        s, e, meta = b.snap_sentence(2.8, 3.2, tr)  # in the gap
        self.assertTrue(meta["clean_start"] and meta["clean_end"])
        self.assertFalse(mid_word(s, tr) or mid_word(e, tr))


class BenchmarkTests(unittest.TestCase):
    def test_labelled_fixture_clean_rate_and_no_mid_word(self):
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "fixtures", "boundary_cases.json")
        with open(path) as f:
            cases = json.load(f)["cases"]
        clean = mid = 0
        failures = []
        for c in cases:
            tr = {"duration": c["duration"], "segments": c["segments"]}
            s, e, meta = b.snap_sentence(c["pick"][0], c["pick"][1], tr)
            lo, hi = c["expect_sentences"]
            ok = (meta["clean_start"] and meta["clean_end"]
                  and s <= c["sentence_spans"][lo][0] + 0.001
                  and e >= c["sentence_spans"][hi][1] - 0.001)
            clean += bool(ok)
            mid += bool(mid_word(s, tr) or mid_word(e, tr))
            if not ok:
                failures.append((c["name"], s, e, meta))
        print("boundary benchmark: %d/%d clean, %d mid-word cuts"
              % (clean, len(cases), mid))
        self.assertEqual(mid, 0)
        self.assertEqual(failures, [])
        self.assertEqual(clean, len(cases))


if __name__ == "__main__":
    unittest.main()
