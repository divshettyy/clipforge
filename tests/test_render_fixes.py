"""Regression tests for ClipForge UI, render, subtitle, security, and cross-platform fixes."""
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import config  # noqa: E402
import llm  # noqa: E402
from pipeline import render, subtitles  # noqa: E402
from resolve import bridge_server  # noqa: E402


def _make_job(tmpdir, with_transcript=True):
    """Create a minimal temporary job directory with a dummy source.mp4."""
    with open(os.path.join(tmpdir, "source.mp4"), "wb") as f:
        f.write(b"dummy")
    if with_transcript:
        transcript = {
            "segments": [
                {
                    "start": 0.0,
                    "end": 10.0,
                    "text": "Never give up on money",
                    "words": [
                        {"s": 0.0, "e": 1.0, "w": "Never"},
                        {"s": 1.0, "e": 2.0, "w": "give"},
                        {"s": 2.0, "e": 3.0, "w": "up"},
                        {"s": 3.0, "e": 4.0, "w": "money"},
                    ],
                }
            ]
        }
        with open(os.path.join(tmpdir, "transcript.json"), "w", encoding="utf-8") as f:
            json.dump(transcript, f)


class TestAudioNormalizeAndSlowSpeed(unittest.TestCase):
    def test_boolean_true_audio_normalizes_to_enhance(self):
        with tempfile.TemporaryDirectory() as d:
            _make_job(d, with_transcript=False)
            clip = {"start": 0.0, "end": 10.0, "slug": "aud", "render": {"audio": True}}
            captured = []

            def fake_run(cmd, **kwargs):
                captured.append(cmd)
                # Create expected output file so render_clip succeeds.
                with open(cmd[-1], "wb") as f:
                    f.write(b"mp4")
                return mock.Mock(returncode=0, stderr=b"")

            with mock.patch("pipeline.render.subprocess.run", side_effect=fake_run):
                render.render_clip(d, clip, 1)

            fc = captured[0][captured[0].index("-filter_complex") + 1]
            self.assertIn("highpass=f=90", fc)
            self.assertIn("loudnorm=", fc)

    def test_raw_audio_does_not_enhance(self):
        with tempfile.TemporaryDirectory() as d:
            _make_job(d, with_transcript=False)
            clip = {"start": 0.0, "end": 10.0, "slug": "raw", "render": {"audio": "raw"}}
            captured = []

            def fake_run(cmd, **kwargs):
                captured.append(cmd)
                with open(cmd[-1], "wb") as f:
                    f.write(b"mp4")
                return mock.Mock(returncode=0, stderr=b"")

            with mock.patch("pipeline.render.subprocess.run", side_effect=fake_run):
                render.render_clip(d, clip, 1)

            fc = captured[0][captured[0].index("-filter_complex") + 1]
            self.assertNotIn("highpass=f=90", fc)

    def test_slow_speed_scales_output_duration(self):
        with tempfile.TemporaryDirectory() as d:
            _make_job(d, with_transcript=False)
            clip = {"start": 0.0, "end": 10.0, "slug": "slow", "render": {"speed": 0.5}}
            captured = []

            def fake_run(cmd, **kwargs):
                captured.append(cmd)
                with open(cmd[-1], "wb") as f:
                    f.write(b"mp4")
                return mock.Mock(returncode=0, stderr=b"")

            with mock.patch("pipeline.render.subprocess.run", side_effect=fake_run):
                render.render_clip(d, clip, 1)

            cmd = captured[0]
            # Input -t (before -i) stays 10s, output -t (after -filter_complex) is 10 / 0.5 = 20s.
            fc_idx = cmd.index("-filter_complex")
            out_t_idx = cmd.index("-t", fc_idx)
            self.assertEqual(cmd[out_t_idx + 1], "20")


class TestVariantAssIsolationAndFinallyCleanup(unittest.TestCase):
    def test_ass_path_isolated_per_name_suffix_and_cleaned_on_exception(self):
        with tempfile.TemporaryDirectory() as d:
            _make_job(d, with_transcript=True)
            clip = {
                "start": 0.0,
                "end": 5.0,
                "slug": "v",
                "render": {"captions": True},
            }
            seen_ass = []

            def failing_run(cmd, **kwargs):
                fc = cmd[cmd.index("-filter_complex") + 1]
                seen_ass.append(fc)
                # Confirm the variant-specific .ass exists during ffmpeg execution.
                ass_file = os.path.join(d, "clips", ".captions_01__4x5.ass")
                self.assertTrue(os.path.isfile(ass_file))
                raise OSError("simulated ffmpeg crash")

            with mock.patch("pipeline.render.config.fonts_dir", return_value=d), \
                 mock.patch("pipeline.render.subprocess.run", side_effect=failing_run):
                with self.assertRaises(OSError):
                    render.render_clip(d, clip, 1, name_suffix="__4x5")

            self.assertIn(".captions_01__4x5.ass", seen_ass[0])
            # Even after exception, temp .ass file was removed by finally.
            self.assertFalse(os.path.exists(os.path.join(d, "clips", ".captions_01__4x5.ass")))


class TestThumbnailEscaping(unittest.TestCase):
    def test_make_thumbnail_escapes_percent_and_quotes(self):
        with tempfile.TemporaryDirectory() as d:
            _make_job(d, with_transcript=False)
            clip = {"start": 0.0, "end": 10.0, "slug": "th"}
            captured = []

            def fake_run(cmd, **kwargs):
                captured.append(cmd)
                with open(cmd[-1], "wb") as f:
                    f.write(b"jpg")
                return mock.Mock(returncode=0, stderr=b"")

            with mock.patch("pipeline.render.config.fonts_dir", return_value=d), \
                 mock.patch("pipeline.render.subprocess.run", side_effect=fake_run):
                render.make_thumbnail(d, clip, 1, text='100% "win": it\'s wild')

            vf = captured[0][captured[0].index("-vf") + 1]
            self.assertIn(r"100\% win\: it’s wild", vf)


class TestSubtitlesWriteAss(unittest.TestCase):
    def test_write_ass_honors_render_options(self):
        with tempfile.TemporaryDirectory() as d:
            _make_job(d, with_transcript=True)
            clip = {
                "start": 0.0,
                "end": 5.0,
                "slug": "styled",
                "render": {
                    "caption_style": "hormozi",
                    "caption_emphasis": True,
                    "caption_emoji": True,
                },
            }
            out_path = subtitles.write_ass(d, clip, index=1)
            with open(out_path, "r", encoding="utf-8") as f:
                ass = f.read()

            self.assertIn("Style: Hormozi,", ass)
            # "Never" is a power word -> inline emphasis color tag
            self.assertIn(render._EMPH, ass)
            # "money" triggers keyword emoji
            self.assertIn("\U0001F4B0", ass)


class TestUiStaticFixes(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(ROOT, "static", "index.html"), "r", encoding="utf-8") as f:
            self.html = f.read()

    def test_enhance_audio_checkbox_not_checked_for_raw_and_sends_string(self):
        self.assertNotIn("if(r.audio) audCb.checked=true;", self.html)
        self.assertIn('if(r.audio==="enhance"||r.audio===true) audCb.checked=true;', self.html)
        self.assertIn('audio: audCb.checked ? "enhance" : "raw"', self.html)
        self.assertIn('(render.audio==="enhance"||render.audio===true?" · enhanced":"")', self.html)

    def test_stage_text_does_not_inject_job_error_via_innerhtml(self):
        self.assertNotIn('$("#stageText").innerHTML', self.html)
        self.assertIn('stageText.textContent = "Error: "+(extra||"");', self.html)


class _DummyHandler(bridge_server.BridgeHandler):
    """Minimal BridgeHandler harness using in-memory streams (no network socket)."""

    def __init__(self, path, headers, body=b""):
        self.path = path
        self.headers = headers
        self.rfile = io.BytesIO(body)
        self.wfile = io.BytesIO()
        self.responses = []

    def send_response(self, code, message=None):
        self.responses.append(code)

    def send_header(self, keyword, value):
        pass

    def end_headers(self):
        pass

    def address_string(self):
        return "127.0.0.1"


class TestBridgeServerSecurity(unittest.TestCase):
    def test_rejects_oversized_body_with_413(self):
        handler = _DummyHandler(
            "/import",
            {"Content-Length": str(bridge_server.MAX_BODY_BYTES + 1),
             "X-ClipForge-Token": "test-token"},
        )
        with mock.patch.object(bridge_server, "BRIDGE_TOKEN", "test-token"):
            handler.do_POST()
        self.assertEqual(handler.responses, [413])
        payload = json.loads(handler.wfile.getvalue().decode("utf-8"))
        self.assertFalse(payload["ok"])

    def test_do_import_rejects_directories(self):
        with tempfile.TemporaryDirectory() as d:
            res = bridge_server.do_import([d], "ClipForge")
        self.assertFalse(res["ok"])
        self.assertIn("none of the given paths", res["error"])


class TestLlmAndConfigAndPackaging(unittest.TestCase):
    def test_llm_cli_passes_prompt_on_stdin_not_argv(self):
        big_prompt = "x" * 40_000
        seen = {}

        def fake_run(cmd, **kwargs):
            seen["cmd"] = cmd
            seen["kwargs"] = kwargs
            return mock.Mock(
                returncode=0,
                stdout=json.dumps({"result": "ok"}).encode("utf-8"),
                stderr=b"",
            )

        with mock.patch("llm.shutil.which", return_value="/usr/bin/claude"), \
             mock.patch("llm.os.path.exists", return_value=True), \
             mock.patch("llm.subprocess.run", side_effect=fake_run):
            out = llm._complete_cli(big_prompt, system="sys")

        self.assertEqual(out, "ok")
        self.assertNotIn(big_prompt, seen["cmd"])
        self.assertEqual(seen["kwargs"]["input"], big_prompt.encode("utf-8"))

    def test_config_preserves_require_tool_clipforge_python_and_utf8_dotenv(self):
        self.assertTrue(callable(config.require_tool))
        self.assertTrue(shutil.which("python3") is None or config.require_tool("python3"))
        with self.assertRaises(RuntimeError):
            config.require_tool("definitely_missing_clipforge_tool_xyz")

        with tempfile.TemporaryDirectory() as d:
            env_path = os.path.join(d, ".env")
            with open(env_path, "w", encoding="utf-8") as f:
                f.write('CLIPFORGE_TEST_UTF8="héllo — 🎉"\n')
            with mock.patch.object(config, "ROOT", d), \
                 mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("CLIPFORGE_TEST_UTF8", None)
                config._load_dotenv()
                self.assertEqual(os.environ.get("CLIPFORGE_TEST_UTF8"), "héllo — 🎉")
                os.environ.pop("CLIPFORGE_TEST_UTF8", None)

        with mock.patch.dict(os.environ, {"CLIPFORGE_PYTHON": "/custom/py"}):
            self.assertEqual(config._default_venv_py(), "/custom/py")

        with tempfile.TemporaryDirectory() as d, \
             mock.patch.object(config, "ROOT", d), \
             mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("CLIPFORGE_PYTHON", None)
            self.assertEqual(config._default_venv_py(), sys.executable)

    def test_requirements_and_ci_updated(self):
        with open(os.path.join(ROOT, "requirements.txt"), "r", encoding="utf-8") as f:
            reqs = f.read()
        self.assertIn("onnxruntime>=1.17", reqs)
        with open(os.path.join(ROOT, ".github", "workflows", "ci.yml"), "r", encoding="utf-8") as f:
            ci = f.read()
        self.assertIn("unittest", ci)


if __name__ == "__main__":
    unittest.main()
