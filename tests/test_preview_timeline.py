import os, sys, tempfile, unittest
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import preview_timeline as pt


class Timeline(unittest.TestCase):
    PLAN = {"video_adds": [{"durationInFrames": 30}, {"durationInFrames": 30}, {"durationInFrames": 30}]}
    BEATS = {"beats": [0.0, 1.0, 2.0, 3.0], "drop_time": 2.0}

    def test_model_offsets(self):
        m = pt.timeline_model(self.PLAN, self.BEATS)
        self.assertEqual(m["total"], 3.0)
        self.assertEqual([c["off_ms"] for c in m["cuts"]], [0.0, 0.0])
        self.assertEqual(m["drop"], 2.0)

    def test_summary_reports_off_beat_cuts(self):
        ok = pt.render_plan("a", pt.timeline_model(self.PLAN, self.BEATS))
        self.assertIn("all cuts on beat", ok)
        bad = pt.render_plan("b", pt.timeline_model(self.PLAN, {"beats": [0.0, 1.3, 2.4, 3.0]}))
        self.assertIn("2 cuts off beat", bad)

    def test_missing_beats_have_no_measured_offset(self):
        page = pt.render_plan("no beats", pt.timeline_model(self.PLAN, {"beats": []}))
        self.assertIn("cut: no beat reference", page)
        self.assertNotIn("cut +0.0 ms", page)

    def test_two_frame_tolerance_uses_the_plan_frame_rate(self):
        plan = {"video_adds": [{"durationInFrames": 60}] * 2}
        model = pt.timeline_model(plan, {"beats": [1.05]}, fps=60)
        self.assertIn("1 cut off beat", pt.render_plan("60fps", model))

    def test_page_is_mobile_friendly(self):
        self.assertIn("viewport", pt.build(os.path.join(ROOT, "plans")))

    def test_build_renders_committed_plans(self):
        html = pt.build(os.path.join(ROOT, "plans"))
        self.assertIn("<svg", html)
        self.assertIn("zora", html)

    def test_main_writes_file(self):
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "t.html")
            pt.main([os.path.join(ROOT, "plans"), "-o", out])
            self.assertTrue(os.path.getsize(out) > 500)


if __name__ == "__main__":
    unittest.main()
