"""One-click pipeline: input validation, plan conversion, synthetic demo."""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, rel))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


oc = _load("one_click", "tools/one_click.py")
ef = _load("export_ffmpeg_oc", "tools/export_ffmpeg.py")


class ValidateInputsTest(unittest.TestCase):
    def test_missing_inputs_are_named_exactly(self):
        with tempfile.TemporaryDirectory() as tmp:
            empty = os.path.join(tmp, "clips")
            os.makedirs(empty)
            errors = oc.validate_inputs(os.path.join(tmp, "nope.mp3"), empty)
            self.assertEqual(len(errors), 2)
            self.assertIn("nope.mp3", errors[0])
            self.assertIn("no video clips", errors[1])

    def test_wrong_track_extension_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            track = os.path.join(tmp, "track.txt")
            open(track, "w").close()
            clips = os.path.join(tmp, "clips")
            os.makedirs(clips)
            open(os.path.join(clips, "a.mp4"), "w").close()
            self.assertIn("audio file", oc.validate_inputs(track, clips)[0])


class ConvertPlanTest(unittest.TestCase):
    def test_engine_cuts_become_exporter_video_adds(self):
        engine_plan = {"style": "phonk", "timeline_fps": 30, "cuts": [
            {"clip": "a.mp4", "source_start_s": 1.5, "duration_frames": 15},
            {"clip": "b.mp4", "source_start_s": 0.0, "duration_frames": 30},
        ]}
        plan, assets = oc.convert_engine_plan(engine_plan, "/tmp/track.wav")
        self.assertEqual(plan["total_frames"], 45)
        self.assertEqual(plan["length_s"], 1.5)
        self.assertEqual(assets, {"a.mp4": "a.mp4", "b.mp4": "b.mp4"})
        cmd = ef.build_command(plan, "/tmp/clips", "/tmp/out.mp4", assets=assets)
        joined = " ".join(cmd)
        self.assertIn("/tmp/clips/a.mp4", joined)
        self.assertIn("loudnorm=I=-14", joined)  # loudness normalization on
        self.assertNotIn("download_clips", joined)

    def test_empty_plan_rejected(self):
        with self.assertRaises(ValueError):
            oc.convert_engine_plan({"cuts": []}, "/tmp/track.wav")


class NoCookieDependenceTest(unittest.TestCase):
    def test_one_click_has_no_chatcut_or_cookie_route(self):
        with open(os.path.join(ROOT, "tools", "one_click.py"), encoding="utf-8") as fh:
            src = fh.read()
        for banned in ("cookie.txt", "download_clips", "chatcut.com"):
            self.assertNotIn(banned, src)


@unittest.skipUnless(shutil.which("ffmpeg"), "requires FFmpeg")
class DemoFixtureTest(unittest.TestCase):
    def test_demo_media_is_synthetic_and_complete(self):
        with tempfile.TemporaryDirectory() as tmp:
            track, clips = oc.make_demo(tmp)
            self.assertTrue(os.path.isfile(track))
            self.assertEqual(
                sorted(os.listdir(clips)),
                ["demo_clip_0.mp4", "demo_clip_1.mp4", "demo_clip_2.mp4"])
            self.assertEqual(oc.validate_inputs(track, clips), [])


@unittest.skipUnless(shutil.which("ffmpeg"), "requires FFmpeg")
class OneClickDryRunTest(unittest.TestCase):
    def test_demo_dry_run_writes_plan_report_and_alternates(self):
        try:
            import numpy  # noqa: F401
        except ImportError:
            self.skipTest("requires numpy")
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "out")
            proc = subprocess.run(
                [sys.executable, os.path.join(ROOT, "tools", "one_click.py"),
                 "--demo", "--out-dir", out],
                capture_output=True, text=True, timeout=300)
            self.assertEqual(proc.returncode, 0, proc.stderr[-2000:])
            with open(os.path.join(out, "report.json"), encoding="utf-8") as fh:
                report = json.load(fh)
            self.assertFalse(report["rendered"])  # dry run renders nothing
            self.assertFalse(os.path.exists(os.path.join(out, "reel.mp4")))
            self.assertGreater(report["cuts"], 0)
            # Synthetic click track is exactly 120 BPM; detection must land close.
            self.assertAlmostEqual(report["tempo_bpm"], 120, delta=5)
            self.assertEqual(len(report["alternates"]), 3)
            with open(os.path.join(out, "render.sh"), encoding="utf-8") as fh:
                script = fh.read()
            self.assertIn("ffmpeg", script)
            self.assertIn("loudnorm", script)


if __name__ == "__main__":
    unittest.main()
