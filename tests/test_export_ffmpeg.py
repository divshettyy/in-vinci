import contextlib
import glob
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import export_ffmpeg as ef


class Export(unittest.TestCase):
    def test_asset_map_has_all_clips(self):
        m = ef.asset_map()
        self.assertEqual(len(m), 17)
        self.assertEqual(m["f8fa989cdb"], "d_chase_vert.mp4")

    def test_every_plan_resolves_and_cuts_match(self):
        m = ef.asset_map()
        for p in glob.glob(os.path.join(ROOT, "plans", "*.json")):
            with open(p, encoding="utf-8") as f:
                plan = json.load(f)
            if "video_adds" not in plan:
                continue
            cmd = ef.build_command(plan, "clips", "o.mp4", assets=m)
            fc = cmd[cmd.index("-filter_complex") + 1]
            self.assertIn("concat=n=%d" % len(plan["video_adds"]), fc, p)

    def test_crop_and_trim(self):
        f = ef.video_filter({"durationInFrames": 30, "sourceStartFromInSeconds": 2.0,
                             "width": 1166, "height": 2074, "left": -43, "top": -77}, 0, 30)
        self.assertIn("trim=start=2.000:duration=1.000", f)
        self.assertIn("scale=1166:2074,crop=1080:1920:43:77", f)

    def test_frame_totals_and_cut_lengths_are_checked_before_encoding(self):
        for value in (0, -1, 1.5, False, "30", None):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "integer frame"):
                ef.build_command({"video_adds": [{"assetId": "a", "durationInFrames": value}]},
                                 "clips", "out.mp4", assets={"a": "a.mp4"})
        with self.assertRaisesRegex(ValueError, "sum of the cuts"):
            ef.build_command({"total_frames": 50,
                              "video_adds": [{"assetId": "a", "durationInFrames": 49}]},
                             "clips", "out.mp4", assets={"a": "a.mp4"})

    def test_muse_loudnorm_and_fade_remain_composed(self):
        plan = {"fps": 30, "video_adds": [{"assetId": "a", "durationInFrames": 60}],
                "audio_add": {"loudnorm": True, "audioFadeOut": 0.5}}
        command = ef.build_command(plan, "clips", "out.mp4", assets={"a": "a.mp4"})
        self.assertEqual(command[command.index("-af") + 1],
                         "loudnorm=I=-14:TP=-1.5:LRA=11,afade=t=out:st=1.500:d=0.500")
        self.assertEqual(command[command.index("-r") + 1], "30")

    def test_unknown_asset(self):
        plan = {"video_adds": [{"assetId": "zzzz", "durationInFrames": 3}], "total_frames": 3,
                "length_s": 0.1, "window": "w.mp3"}
        with self.assertRaises(KeyError):
            ef.build_command(plan, "clips", "o.mp4", assets={})

    def test_zero_and_missing_length_s_fall_back_to_default_fps(self):
        assets = {"aaaa": "clip_a.mp4"}
        for extra in ({}, {"length_s": 0}, {"length_s": 0.0, "total_frames": 30}):
            plan = {"video_adds": [{"assetId": "aaaa", "durationInFrames": 30}], "window": "w.mp3"}
            plan.update(extra)
            cmd = ef.build_command(plan, "clips", "o.mp4", assets=assets)
            fc = cmd[cmd.index("-filter_complex") + 1]
            self.assertIn("fps=30,", fc)
            self.assertEqual(cmd[cmd.index("-t") + 1], "1.000")

    def test_explicit_rate_takes_priority_over_rounded_window(self):
        for rate in (30000 / 1001, "30000/1001"):
            plan = {"video_adds": [{"assetId": "a", "durationInFrames": 3000}],
                    "length_s": 100.1, "fps": rate}
            cmd = ef.build_command(plan, "clips", "o.mp4", assets={"a": "a.mp4"})
            self.assertIn("fps=30000/1001,", cmd[cmd.index("-filter_complex") + 1])
            self.assertEqual(cmd[cmd.index("-t") + 1], "100.100")
            forced = ef.build_command(plan, "clips", "o.mp4", fps=25, assets={"a": "a.mp4"})
            self.assertEqual(forced[forced.index("-t") + 1], "120.000")

    def test_invalid_explicit_rate_is_rejected(self):
        for rate in (False, 0, -3, "0/1", "25/0", "nan", float("inf"), "bad"):
            with self.subTest(rate=rate), self.assertRaisesRegex(ValueError, "frame rate"):
                ef.build_command({"video_adds": [{"assetId": "a", "durationInFrames": 2}],
                                  "length_s": 1, "fps": rate}, "clips", "o.mp4",
                                 assets={"a": "a.mp4"})

    def test_deduplicates_repeated_source_inputs(self):
        assets = {"aaaa": "a.mp4", "bbbb": "b.mp4"}
        plan = {
            "video_adds": [
                {"assetId": "aaaa", "durationInFrames": 15, "sourceStartFromInSeconds": 0.0},
                {"assetId": "bbbb", "durationInFrames": 15, "sourceStartFromInSeconds": 1.0},
                {"assetId": "aaaa", "durationInFrames": 15, "sourceStartFromInSeconds": 2.0},
            ],
            "total_frames": 45,
            "length_s": 1.5,
            "window": "w.mp3",
        }
        cmd = ef.build_command(plan, "clips", "o.mp4", assets=assets)
        inputs = [cmd[i + 1] for i in range(len(cmd) - 1) if cmd[i] == "-i"]
        self.assertEqual(inputs, [os.path.join("clips", "a.mp4"), os.path.join("clips", "b.mp4"),
                                  os.path.join(ef.ROOT, "w.mp3")])
        fc = cmd[cmd.index("-filter_complex") + 1]
        self.assertIn("[0:v]trim=start=0.000", fc)
        self.assertIn("[1:v]trim=start=1.000", fc)
        self.assertIn("[0:v]trim=start=2.000", fc)
        self.assertIn("[v2]concat=n=3", fc)
        self.assertIn("2:a", cmd)

    def test_run_checks_ffmpeg_and_input_files(self):
        with tempfile.TemporaryDirectory() as d:
            plan_path = os.path.join(d, "p.json")
            with open(plan_path, "w", encoding="utf-8") as f:
                json.dump({"video_adds": [{"assetId": "f8fa989cdb", "durationInFrames": 15}],
                           "total_frames": 15, "length_s": 0.5, "window": "missing.mp3"}, f)
            with contextlib.redirect_stderr(io.StringIO()):
                with mock.patch("shutil.which", return_value=None), \
                     mock.patch("subprocess.call") as sub_call:
                    self.assertEqual(ef.main(["x", plan_path, "--run"]), 1)
                    sub_call.assert_not_called()
                with mock.patch("shutil.which", return_value="/usr/bin/ffmpeg"), \
                     mock.patch("subprocess.call") as sub_call:
                    self.assertEqual(ef.main(["x", plan_path, "--run"]), 1)
                    sub_call.assert_not_called()


class ParseArgsTests(unittest.TestCase):
    def test_out_before_plan_is_not_taken_as_plan(self):
        self.assertEqual(ef._parse_args(["x", "--out", "o.mp4", "plans/a.json"]),
                         ("plans/a.json", "o.mp4", False))
        self.assertEqual(ef._parse_args(["x", "plans/a.json", "--run"]), ("plans/a.json", None, True))
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                ef._parse_args(["x", "plans/a.json", "--out"])
            with self.assertRaises(SystemExit):
                ef._parse_args(["x"])
            with self.assertRaises(SystemExit):
                ef._parse_args(["x", "plans/a.json", "--bogus"])


if __name__ == "__main__":
    unittest.main()
