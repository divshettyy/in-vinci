"""Batch planning/resume + smart crop / safe zones. Synthetic files only;
the batch runner is injected, so no ffmpeg, engine or media is executed.
Subject detection itself is not claimed or tested -- geometry only.
"""
import importlib.util
import json
import os
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, rel))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


batch = _load("batch", "tools/batch.py")
smart = _load("smart_crop", "tools/smart_crop.py")


class SmartCropTest(unittest.TestCase):
    def test_centre_crop_without_subject_is_honest(self):
        crop = smart.smart_crop(1920, 1080)
        self.assertFalse(crop["subject_used"])
        self.assertEqual((crop["width"], crop["height"]), (3414, 1920))
        self.assertEqual(crop["left"], -crop["crop_x"])
        self.assertAlmostEqual(crop["subject_canvas_xy"][0], 540, delta=2)

    def test_offcentre_subject_stays_in_frame(self):
        # Rider at far left of a landscape frame: centre crop would lose
        # them; smart crop pins the window to the left edge instead.
        crop = smart.smart_crop(1920, 1080, {"x": 0.08, "y": 0.5})
        self.assertTrue(crop["subject_used"])
        self.assertEqual(crop["crop_x"], 0)
        self.assertTrue(0 <= crop["subject_canvas_xy"][0] <= 1080)
        right = smart.smart_crop(1920, 1080, {"x": 0.95, "y": 0.5})
        self.assertEqual(right["crop_x"], right["width"] - 1080)
        self.assertTrue(0 <= right["subject_canvas_xy"][0] <= 1080)

    def test_bbox_subject_and_portrait_source(self):
        crop = smart.smart_crop(1080, 1920,
                                {"x": 0.4, "y": 0.3, "w": 0.2, "h": 0.4})
        self.assertEqual((crop["width"], crop["height"]), (1080, 1920))
        self.assertEqual((crop["left"], crop["top"]), (0, 0))

    def test_invalid_geometry_rejected(self):
        for args in [(0, 1080), (1920, -1)]:
            with self.assertRaises(ValueError):
                smart.smart_crop(*args)
        with self.assertRaises(ValueError):
            smart.smart_crop(1920, 1080, {"x": 1.5, "y": 0.5})
        with self.assertRaises(ValueError):
            smart.smart_crop(1920, 1080, {"left": 3})


class SafeZoneTest(unittest.TestCase):
    def test_zone_avoids_platform_ui(self):
        zone = smart.safe_zone()
        self.assertGreater(zone["x"], 0)
        self.assertGreater(zone["y"], 0)
        self.assertLess(zone["right"], 1080)    # action rail
        self.assertLess(zone["bottom"], 1920)   # caption / CTA block

    def test_place_overlay_inside_zone(self):
        for position in ("top", "center", "bottom"):
            box = smart.place_overlay(600, 120, position)
            self.assertTrue(smart.overlay_inside_safe_zone(
                box["x"], box["y"], box["width"], box["height"]), position)

    def test_oversize_overlay_refused_not_buried(self):
        with self.assertRaises(ValueError):
            smart.place_overlay(2000, 120, "bottom")
        with self.assertRaises(ValueError):
            smart.place_overlay(600, 120, "middle")
        self.assertFalse(smart.overlay_inside_safe_zone(0, 1800, 600, 120))


def _media(tmp):
    clips = os.path.join(tmp, "clips")
    os.makedirs(clips)
    open(os.path.join(clips, "a.mp4"), "w").close()
    tracks = []
    for name in ("Song One.mp3", "song-two.wav"):
        path = os.path.join(tmp, name)
        open(path, "w").close()
        tracks.append(path)
    return clips, tracks


class BatchPlanTest(unittest.TestCase):
    def test_one_pool_many_tracks_styles(self):
        with tempfile.TemporaryDirectory() as tmp:
            clips, tracks = _media(tmp)
            plan = batch.plan_batch(tracks, clips,
                                    styles=("phonk", "lofi"),
                                    out_dir=os.path.join(tmp, "out"))
            self.assertEqual(plan["errors"], [])
            self.assertEqual(len(plan["jobs"]), 4)
            self.assertEqual(len({j["id"] for j in plan["jobs"]}), 4)
            self.assertTrue(all(j["clips"] == clips for j in plan["jobs"]))

    def test_missing_inputs_named_valid_jobs_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            clips, tracks = _media(tmp)
            plan = batch.plan_batch(tracks + [os.path.join(tmp, "nope.mp3")],
                                    clips, styles=("phonk", "bogus"))
            self.assertEqual(len(plan["jobs"]), 2)
            self.assertTrue(any("nope.mp3" in e for e in plan["errors"]))
            self.assertTrue(any("bogus" in e for e in plan["errors"]))

    def test_max_jobs_caps_with_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            clips, tracks = _media(tmp)
            plan = batch.plan_batch(tracks, clips,
                                    styles=("phonk", "lofi", "balanced"),
                                    max_jobs=4)
            self.assertEqual(len(plan["jobs"]), 4)
            self.assertEqual(plan["capped"], 2)

    def test_collect_tracks_dir_sorted_deduped(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("b.mp3", "a.wav", "notes.txt"):
                open(os.path.join(tmp, name), "w").close()
            found = batch.collect_tracks([os.path.join(tmp, "a.wav")], tmp)
            self.assertEqual([os.path.basename(p) for p in found],
                             ["a.wav", "b.mp3"])


class BatchRunTest(unittest.TestCase):
    def test_failure_isolated_and_resume_skips_done(self):
        with tempfile.TemporaryDirectory() as tmp:
            clips, tracks = _media(tmp)
            plan = batch.plan_batch(tracks, clips, styles=("phonk",),
                                    out_dir=os.path.join(tmp, "out"))
            calls = []

            def runner(job, render):
                calls.append(job["id"])
                if "two" in job["id"]:
                    raise RuntimeError("engine exploded")
                os.makedirs(job["out_dir"], exist_ok=True)
                with open(os.path.join(job["out_dir"], "report.json"),
                          "w", encoding="utf-8") as fh:
                    json.dump({"rendered": render}, fh)
                return True, "ok"

            summary = batch.run_batch(plan, runner=runner)
            self.assertEqual((summary["done"], summary["failed"]), (1, 1))
            # Resume: finished job skipped, failed job retried.
            summary = batch.run_batch(plan, runner=runner)
            self.assertEqual((summary["done"], summary["failed"],
                              summary["skipped"]), (0, 1, 1))
            # Force re-runs everything.
            summary = batch.run_batch(plan, force=True, runner=runner)
            self.assertEqual(summary["skipped"], 0)


if __name__ == "__main__":
    unittest.main()
