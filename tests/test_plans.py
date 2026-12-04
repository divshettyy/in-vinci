import contextlib, glob, io, json, os, sys, tempfile, unittest
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import validate_plans as v
import retime_plans as r
import align_drop as ad
import snap_drop as sd


class CommittedPlans(unittest.TestCase):
    def test_every_plan_is_beat_synced(self):
        for p in glob.glob(os.path.join(ROOT, "plans", "*.json")):
            if p.endswith("_beats.json"):
                continue
            with open(p, encoding="utf-8") as f:
                plan = json.load(f)
            with open(p[:-5] + "_beats.json", encoding="utf-8") as f:
                beats = json.load(f)
            self.assertEqual(v.check_plan(plan, beats), [], os.path.basename(p))


    def test_every_plan_has_a_cut_on_the_drop_beat(self):
        """A phonk edit must land a hard cut on the drop (or its nearest beat)."""
        tol = 1000 * v.TOLERANCE_FRAMES / v.FPS
        for p in glob.glob(os.path.join(ROOT, "plans", "*.json")):
            if p.endswith("_beats.json"):
                continue
            with open(p, encoding="utf-8") as f:
                plan = json.load(f)
            with open(p[:-5] + "_beats.json", encoding="utf-8") as f:
                beats = json.load(f)
            if beats.get("drop_time") is None:
                continue
            da = v.drop_alignment_ms(plan, beats)
            if da is not None and abs(da) <= tol:
                continue
            ba = v.drop_beat_alignment_ms(plan, beats)
            self.assertTrue(ba is not None and abs(ba[1]) <= tol,
                            "%s: no cut on the drop or its nearest beat" % os.path.basename(p))


class SnapDrop(unittest.TestCase):
    def test_snaps_to_nearest_beat(self):
        self.assertEqual(sd.snap({"drop_time": 2.6, "beats": [1.0, 2.0, 3.0]}), 3.0)
        self.assertEqual(sd.snap({"drop_time": 2.4, "beats": [1.0, 2.0, 3.0]}), 2.0)

    def test_none_when_missing(self):
        self.assertIsNone(sd.snap({"beats": [1.0]}))
        self.assertIsNone(sd.snap({"drop_time": 1.0, "beats": []}))

    def test_committed_maps_are_snapped(self):
        for p in glob.glob(os.path.join(ROOT, "plans", "*_beats.json")):
            with open(p, encoding="utf-8") as f:
                b = json.load(f)
            self.assertEqual(b.get("drop_time_beat"), sd.snap(b), os.path.basename(p))


class Retime(unittest.TestCase):
    def test_drift_is_removed_and_total_preserved(self):
        # 0.4s = 12 frames per clip is exact; naive rounding of 0.43s gives drift
        bounds = [0.0, 0.43, 0.86, 1.29, 1.72]
        plan = {"boundaries_s": bounds, "total_frames": 52,
                "video_adds": [{"durationInFrames": 13}] * 4}
        d = r.retime(plan)
        self.assertEqual(sum(d), 52)
        acc = 0
        for i, x in enumerate(d[:-1]):
            acc += x
            self.assertLessEqual(abs(acc / 30 - bounds[i + 1]), 0.5 / 30 + 1e-9)

    def test_missing_boundaries_returns_none(self):
        self.assertIsNone(r.retime({"video_adds": [{"durationInFrames": 5}]}))


class ValidatorNegatives(unittest.TestCase):
    BEATS = {"beats": [0.0, 0.5, 1.0, 1.5]}

    def plan(self, durs, **kw):
        p = {"video_adds": [{"durationInFrames": d} for d in durs],
             "total_frames": sum(durs), "cut_count": len(durs), "phase": 0.0}
        p.update(kw)
        return p

    def test_good_plan_passes(self):
        self.assertEqual(v.check_plan(self.plan([15, 15, 15]), self.BEATS), [])

    def test_off_beat_cut_is_reported(self):
        errs = v.check_plan(self.plan([20, 10, 15]), self.BEATS)
        self.assertTrue(any("off the nearest beat" in e for e in errs))

    def test_flicker_clip_is_reported(self):
        errs = v.check_plan(self.plan([15, 2, 13, 15]), self.BEATS)
        self.assertTrue(any("flicker" in e for e in errs))

    def test_total_and_count_mismatch(self):
        errs = v.check_plan(self.plan([15, 15], total_frames=99, cut_count=5), self.BEATS)
        self.assertEqual(len([e for e in errs if "!=" in e]), 2)

    def test_empty_beat_map(self):
        self.assertIn("beat map has no beats", v.check_plan(self.plan([15, 15]), {"beats": []}))

class OffsetReport(unittest.TestCase):
    PLAN = {"video_adds": [{"durationInFrames": 30}, {"durationInFrames": 31}, {"durationInFrames": 30}]}

    def test_signed_offsets(self):
        # cuts at 1.000s and 2.0333s; beats at 1.0 and 2.0
        offs = v.cut_offsets_ms(self.PLAN, {"beats": [1.0, 2.0]})
        self.assertEqual(offs, [0.0, 33.3])

    def test_audio_offset_is_applied(self):
        plan = dict(self.PLAN, audio_add={"sourceStartFromInSeconds": 5.0})
        self.assertEqual(v.cut_offsets_ms(plan, {"beats": [6.0, 7.0]}), [0.0, 33.3])

    def test_no_beats_gives_empty(self):
        self.assertEqual(v.cut_offsets_ms(self.PLAN, {"beats": []}), [])

    def test_summarize(self):
        self.assertEqual(v.summarize_offsets([-10.0, 20.0]), (15.0, 20.0))
        self.assertEqual(v.summarize_offsets([]), (0.0, 0.0))

class DropAlignment(unittest.TestCase):
    PLAN = {"audio_add": {"sourceStartFromInSeconds": 1.0},
            "video_adds": [{"durationInFrames": 30}] * 4}   # cuts at 1s, 2s, 3s

    def test_cut_on_drop_is_zero(self):
        self.assertEqual(v.drop_alignment_ms(self.PLAN, {"drop_time": 3.0}), 0.0)  # 3.0-1.0=2.0s

    def test_signed_offset(self):
        # drop at plan-time 2.1s -> nearest cut 2.0s is 100 ms early
        self.assertEqual(v.drop_alignment_ms(self.PLAN, {"drop_time": 3.1}), -100.0)

    def test_missing_drop_or_cuts(self):
        self.assertIsNone(v.drop_alignment_ms(self.PLAN, {}))
        self.assertIsNone(v.drop_alignment_ms({"video_adds": [{"durationInFrames": 30}]}, {"drop_time": 1}))


class AlignDrop(unittest.TestCase):
    def _plan(self, durs):
        return {"phase": 0.0, "video_adds": [{"durationInFrames": d} for d in durs],
                "boundaries_s": [0.0] + [round(sum(durs[:i + 1]) / 30, 3) for i in range(len(durs) - 1)] + [round(sum(durs) / 30, 3)]}

    def test_moves_nearest_cut_onto_drop_beat_preserving_total(self):
        plan = self._plan([30, 30, 30, 30])           # cuts at frames 30, 60, 90
        beats = {"beats": [1.0, 2.0, 2.4, 3.0], "drop_time": 2.4}   # beat @ frame 72
        new, info = ad.align(plan, beats)
        self.assertEqual(info["to"], 72)
        self.assertEqual(sum(new), 120)
        self.assertEqual(new, [30, 42, 18, 30])
        ad.apply(plan, new)
        self.assertEqual(plan["boundaries_s"][2], 2.4)

    def test_noop_when_already_on_drop_or_too_far(self):
        plan = self._plan([30, 30, 30, 30])
        self.assertIsNone(ad.align(plan, {"beats": [2.0], "drop_time": 2.0}))
        self.assertIsNone(ad.align(plan, {"beats": [3.9], "drop_time": 3.9}, max_shift=5))
        self.assertIsNone(ad.align(plan, {"beats": [2.0]}))

    def test_refuses_to_create_flicker_clip(self):
        plan = self._plan([30, 5, 30])                # cuts at 30, 35
        beat = 32 / 30.0                              # moving cut 1 -> 32 leaves a 3-frame clip
        self.assertIsNone(ad.align(plan, {"beats": [beat], "drop_time": beat}))


class DropBeatAlignment(unittest.TestCase):
    PLAN = {"audio_add": {"sourceStartFromInSeconds": 1.0},
            "video_adds": [{"durationInFrames": 30}] * 4}   # cuts at 1s, 2s, 3s

    def test_cut_on_nearest_beat(self):
        # drop at plan-time 2.12s; nearest beat 2.0s (-120 ms); cut sits on it
        r = v.drop_beat_alignment_ms(self.PLAN, {"drop_time": 3.12, "beats": [2.0, 3.0, 4.0]})
        self.assertEqual(r, (-120.0, 0.0))

    def test_missing(self):
        self.assertIsNone(v.drop_beat_alignment_ms(self.PLAN, {"drop_time": 3.0}))
        self.assertIsNone(v.drop_beat_alignment_ms(self.PLAN, {"beats": [1.0]}))


class Pacing(unittest.TestCase):
    @staticmethod
    def plan(durs):
        return {"video_adds": [{"durationInFrames": d} for d in durs]}

    def test_accelerating(self):
        p = v.pacing(self.plan([30, 30, 20, 10, 8, 6]))
        self.assertTrue(p["accelerates"]); self.assertFalse(p["monotone"])
        self.assertEqual((p["clips"], p["min_s"], p["max_s"]), (6, 0.2, 1.0))

    def test_monotone_and_decelerating(self):
        p = v.pacing(self.plan([15, 15, 15, 15]))
        self.assertTrue(p["monotone"]); self.assertFalse(p["accelerates"])
        self.assertFalse(v.pacing(self.plan([6, 8, 20, 30]))["accelerates"])

    def test_too_few_clips(self):
        self.assertIsNone(v.pacing(self.plan([30])))
        self.assertIsNone(v.pacing({}))


class SourceReuse(unittest.TestCase):
    def _add(self, asset, start, frames):
        return {"assetId": asset, "sourceStartFromInSeconds": start, "durationInFrames": frames}

    def test_detects_overlap_same_asset(self):
        plan = {"video_adds": [self._add("a", 0, 30), self._add("a", 0.5, 30), self._add("b", 0, 30)]}
        self.assertEqual(v.source_reuse(plan), [2])

    def test_adjacent_ranges_not_reuse(self):
        plan = {"video_adds": [self._add("a", 0, 30), self._add("a", 1.0, 30)]}
        self.assertEqual(v.source_reuse(plan), [])


class AudioWindowAndSourceChecks(unittest.TestCase):
    def _plan(self, frames, start=0):
        return {"video_adds": [{"durationInFrames": f, "sourceStartFromInSeconds": start} for f in frames],
                "audio_add": {"sourceStartFromInSeconds": 0.0}}

    def test_reel_longer_than_audio_window_fails(self):
        errs = v.check_plan(self._plan([30, 30, 30]), {"beats": [1.0, 2.0], "duration": 2.0})
        self.assertTrue(any("audio remains" in e for e in errs))

    def test_reel_within_window_ok(self):
        errs = v.check_plan(self._plan([30, 30, 30]), {"beats": [1.0, 2.0], "duration": 3.0})
        self.assertFalse(any("audio remains" in e for e in errs))

    def test_negative_source_start_fails(self):
        errs = v.check_plan(self._plan([30, 30], start=-1), {"beats": [1.0]})
        self.assertTrue(any("negative" in e for e in errs))

    def test_zero_audio_duration_fails(self):
        errs = v.check_plan(self._plan([30, 30]), {"beats": [1.0], "duration": 0})
        self.assertTrue(any("audio remains" in e for e in errs))

    def test_source_reuse_ignores_missing_asset_id(self):
        plan = {"video_adds": [{"durationInFrames": 30}, {"durationInFrames": 30}]}
        self.assertEqual(v.source_reuse(plan), [])


class ToolCliAndAtomicWrites(unittest.TestCase):
    def test_align_drop_cli_check_and_atomic_write(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "demo.json")
            bp = os.path.join(d, "demo_beats.json")
            with open(p, "w", encoding="utf-8") as f:
                json.dump({"phase": 0.0, "video_adds": [{"durationInFrames": 30}] * 4,
                           "boundaries_s": [0.0, 1.0, 2.0, 3.0, 4.0]}, f)
            with open(bp, "w", encoding="utf-8") as f:
                json.dump({"beats": [1.0, 2.0, 2.4, 3.0], "drop_time": 2.4}, f)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ad.main(["align_drop.py", "--check", "--max-shift", "15", d]), 1)
                self.assertEqual(ad.main(["align_drop.py", "--max-shift", "15", d]), 0)
                self.assertEqual(ad.main(["align_drop.py", "--check", d]), 0)
            with open(p, encoding="utf-8") as f:
                updated = json.load(f)
            self.assertEqual([a["durationInFrames"] for a in updated["video_adds"]], [30, 42, 18, 30])
            self.assertEqual(sorted(os.listdir(d)), ["demo.json", "demo_beats.json"])

    def test_align_drop_argparse_rejects_bad_flag(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            ad.main(["align_drop.py", "--max-shift"])

    def test_retime_plans_cli_check_and_atomic_write(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "demo.json")
            with open(p, "w", encoding="utf-8") as f:
                json.dump({"boundaries_s": [0.0, 0.43, 0.86, 1.29, 1.72], "total_frames": 52,
                           "video_adds": [{"durationInFrames": x} for x in (14, 12, 14, 12)]}, f)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(r.main(["retime_plans.py", "--check", d]), 1)
                self.assertEqual(r.main(["retime_plans.py", d]), 0)
                self.assertEqual(r.main(["retime_plans.py", "--check", d]), 0)
            with open(p, encoding="utf-8") as f:
                updated = json.load(f)
            self.assertEqual([a["durationInFrames"] for a in updated["video_adds"]], [13, 13, 13, 13])
            self.assertEqual(os.listdir(d), ["demo.json"])


if __name__ == "__main__":
    unittest.main()
