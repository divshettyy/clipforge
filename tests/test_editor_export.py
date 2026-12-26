"""Editor export core tests: synthetic fixture only, no network, no real media.

Run: python -m unittest tests.test_editor_export -v
The melt round-trip test skips (loudly, as a skip) when melt is absent; CI's
optional melt job installs it and the same test then renders for real.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from fractions import Fraction

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import editor_export as ee  # noqa: E402

FIXTURE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                       "fixtures", "editor_export_clip.json")


def load_fixture():
    with open(FIXTURE, encoding="utf-8") as fh:
        return json.load(fh)


def make_timeline(fps=30, keep=True, **kw):
    fx = load_fixture()
    return ee.build_timeline(
        fx["clip"], fps=fps, source="source.mp4",
        caption_srt="synthetic-hook.srt",
        keep_segments=fx["keep_segments"] if keep else None, **kw)


class TimelineModel(unittest.TestCase):
    def test_silence_keep_segments_become_source_segments(self):
        tl = make_timeline()
        self.assertEqual([(s.source_in, s.source_out) for s in tl.segments],
                         [(10.0, 15.0), (17.5, 25.0)])
        self.assertEqual(tl.duration, 12.5)
        self.assertEqual([round(r, 3) for _, r in tl.record_offsets()],
                         [0.0, 5.0])

    def test_trim_silence_without_keep_segments_warns_not_silent(self):
        tl = make_timeline(keep=False)
        self.assertEqual(tl.duration, 15.0)
        self.assertTrue(any("trim_silence" in w for w in tl.warnings))

    def test_fps_is_never_assumed(self):
        fx = load_fixture()
        with self.assertRaises(ValueError):
            ee.build_timeline(fx["clip"])  # no fps
        self.assertEqual(ee.build_timeline(fx["clip"], fps=29.97).fps,
                         Fraction(30000, 1001))

    def test_absolute_media_paths_rejected(self):
        fx = load_fixture()
        for bad in ("/home/user/source.mp4", "C:\\videos\\source.mp4"):
            with self.assertRaises(ValueError):
                ee.build_timeline(fx["clip"], fps=30, source=bad)

    def test_bad_keep_segments_rejected(self):
        fx = load_fixture()
        for bad in ([[0, 99]], [[5, 4]], [[8, 10], [2, 3]]):
            with self.assertRaises(ValueError):
                ee.build_timeline(fx["clip"], fps=30, keep_segments=bad)

    def test_aspect_table_matches_render_when_importable(self):
        try:
            from pipeline import render
        except Exception:
            self.skipTest("pipeline.render not importable in this env")
        self.assertEqual(ee.ASPECTS, render.ASPECTS)


class Writers(unittest.TestCase):
    def test_mlt_well_formed_profile_entries_and_duration(self):
        tl = make_timeline(fps=30)
        xml = ee.to_mlt(tl)
        root = ET.fromstring(xml)
        profile = root.find("profile")
        self.assertEqual((profile.get("width"), profile.get("height")),
                         ("1080", "1920"))
        self.assertEqual(profile.get("frame_rate_num"), "30")
        entries = root.find("playlist[@id='timeline']").findall("entry")
        self.assertEqual([(e.get("in"), e.get("out")) for e in entries],
                         [("300", "449"), ("525", "749")])
        self.assertAlmostEqual(ee.mlt_duration(xml, 30), 12.5, places=6)
        self.assertIn("synthetic-hook.srt", xml)      # caption sidecar ref
        self.assertNotIn("/home/", xml)               # relative paths only

    def test_escaping_of_title(self):
        tl = make_timeline()
        for text in (ee.to_mlt(tl), ee.to_fcpxml(tl)):
            ET.fromstring(text)  # must parse despite & < > " in the title
            self.assertIn("&amp;", text)
            self.assertIn("&lt;Hook&gt;", text)

    def test_edl_events_record_continuity(self):
        edl = ee.to_edl(make_timeline(fps=25))
        self.assertIn("FCM: NON-DROP FRAME", edl)
        events = [l for l in edl.splitlines() if l[:3].isdigit()]
        self.assertEqual(len(events), 4)  # 2 segments x V+A
        self.assertIn("00:00:10:00 00:00:15:00 00:00:00:00 00:00:05:00",
                      events[0])
        self.assertIn("00:00:17:13 00:00:25:00 00:00:05:00 00:00:12:12",
                      events[2])
        self.assertIn("* FROM CLIP NAME: source.mp4", edl)
        self.assertIn("captions sidecar: synthetic-hook.srt", edl)

    def test_timecode_rates(self):
        self.assertEqual(ee.timecode(61.5, 25), "00:01:01:13")  # half-frame -> nearest
        self.assertEqual(ee.timecode(61.5, 30), "00:01:01:15")
        # Drop-frame: frame 1800 (60.06 real seconds) labels 00:01:00;02 --
        # labels ;00/;01 are skipped, no frames are dropped. One hour of
        # 29.97 (frame 107892) labels 01:00:00;00.
        self.assertEqual(ee.timecode(1800 * 1001 / 30000, Fraction(30000, 1001)),
                         "00:01:00;02")
        self.assertEqual(ee.timecode(60.0, Fraction(30000, 1001)),
                         "00:00:59;28")
        self.assertEqual(ee.timecode(3599.996, Fraction(30000, 1001)),
                         "01:00:00;00")
        edl = ee.to_edl(make_timeline(fps=29.97))
        self.assertIn("FCM: DROP FRAME", edl)

    def test_fcpxml_spine_offsets_and_caption_lane(self):
        root = ET.fromstring(ee.to_fcpxml(make_timeline(fps=30)))
        clips = root.findall(".//asset-clip")
        self.assertEqual(len(clips), 2)
        self.assertEqual(clips[0].get("offset"), "0/30s")
        self.assertEqual(clips[0].get("start"), "300/30s")
        self.assertEqual(clips[1].get("offset"), "150/30s")
        self.assertEqual(clips[1].get("duration"), "225/30s")
        cap = root.find(".//caption")
        self.assertIsNotNone(cap)
        self.assertIn("synthetic-hook.srt", cap.find("note").text)
        asset = root.find(".//asset")
        self.assertEqual(asset.find("media-rep").get("src"), "source.mp4")

    def test_deterministic_and_write_all(self):
        tl = make_timeline()
        self.assertEqual(ee.to_mlt(tl), ee.to_mlt(tl))
        self.assertEqual(ee.to_edl(tl), ee.to_edl(tl))
        self.assertEqual(ee.to_fcpxml(tl), ee.to_fcpxml(tl))
        with tempfile.TemporaryDirectory() as tmp:
            written = ee.write_editor_exports(tl, tmp, basename="../../evil")
            for kind, path in written.items():
                self.assertTrue(os.path.isfile(path))
                self.assertEqual(os.path.dirname(path), tmp)  # no traversal
            self.assertTrue(written["mlt"].endswith("evil.mlt"))


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),
                     "ffmpeg/ffprobe absent: fps probe not run")
class ProbeFps(unittest.TestCase):
    def test_probe_synthetic_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "source.mp4")
            subprocess.run(
                ["ffmpeg", "-v", "error", "-f", "lavfi",
                 "-i", "testsrc=size=320x568:rate=30:duration=2",
                 "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
                 "-shortest", "-y", src], check=True)
            self.assertEqual(ee.probe_fps(src), Fraction(30, 1))


@unittest.skipUnless(shutil.which("melt"),
                     "melt absent: MLT round-trip render NOT run "
                     "(install melt / run the optional CI melt job)")
class MeltRoundTrip(unittest.TestCase):
    def test_melt_renders_exported_mlt_to_expected_duration(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "source.mp4")
            subprocess.run(
                ["ffmpeg", "-v", "error", "-f", "lavfi",
                 "-i", "testsrc=size=320x568:rate=30:duration=30",
                 "-f", "lavfi", "-i", "sine=frequency=440:duration=30",
                 "-shortest", "-y", src], check=True)
            with open(os.path.join(tmp, "synthetic-hook.srt"), "w") as fh:
                fh.write("1\n00:00:00,000 --> 00:00:01,000\nSynthetic.\n")
            tl = make_timeline(fps=30)
            written = ee.write_editor_exports(tl, tmp)
            out = os.path.join(tmp, "roundtrip.mp4")
            subprocess.run(
                ["melt", written["mlt"], "-consumer", "avformat:" + out,
                 "vcodec=libx264", "acodec=aac"],
                check=True, cwd=tmp, timeout=180,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            probe = json.loads(subprocess.check_output(
                ["ffprobe", "-v", "error", "-show_format", "-of", "json", out]))
            duration = float(probe["format"]["duration"])
            self.assertAlmostEqual(duration, tl.duration, delta=0.25)


if __name__ == "__main__":
    unittest.main()
