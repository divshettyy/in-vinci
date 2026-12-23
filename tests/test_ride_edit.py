from datetime import datetime, timezone
from pathlib import Path
import unittest
from unittest.mock import patch

from tools import ride_edit as editor
from tools.ride_trends import live, reference

GRID = dict(duration=5, beats=[.1+i*.5 for i in range(10)], drop_time_beat=1.6)


class RideEditTest(unittest.TestCase):
    def test_drop_and_endpoint(self):
        cuts = editor.boundaries(GRID, dict(style="pov"))
        self.assertIn(45, cuts)
        self.assertEqual(cuts[-1], 135)
        self.assertNotEqual(cuts, editor.boundaries(GRID, dict(style="phonk")))

    def test_invalid_grid(self):
        with self.assertRaises(ValueError):
            editor.boundaries(dict(GRID, beats=[0, .1, .1]), dict(style="phonk"))

    def test_wide_reference(self):
        def wide(value):
            return bytes(720)+bytes([value])*864+bytes(720)
        with patch("tools.ride_trends.frames", return_value=[wide(90)]*8+[wide(150)]*11):
            profile = reference(Path("example.mp4"))
        self.assertTrue(profile["wide"])
        self.assertEqual(profile["shots"], [.8, 1.1])

    def test_trends(self):
        now = datetime(2026, 1, 21, tzinfo=timezone.utc)
        videos = []
        def api(resource, **params):
            if resource == "videos":
                return videos
            return [dict(id=dict(videoId=v["id"])) for v in videos]
        for i in range(5):
            videos.append(dict(id=str(i), statistics=dict(viewCount="400"),
                contentDetails=dict(duration="PT24S"), snippet=dict(channelId=str(i),
                publishedAt="2026-01-19T10:00:00Z", title="Cinematic bike")))
        videos[3]["snippet"]["publishedAt"] = "2025-10-01T00:00:00Z"
        videos[4]["contentDetails"]["duration"] = "PT2M"
        result = live("ride", "IN", api, now)
        self.assertEqual(result["style"], "cinematic")
        self.assertEqual(len(result["evidence"]), 3)
        videos[2]["snippet"]["channelId"] = "1"
        self.assertTrue(live("ride", "IN", api, now)["fallback"])

    def test_no_overlap(self):
        path = Path("test.mp4")
        samples = [(10, path, t/4, 16) for t in range(64)]
        with patch.object(editor, "candidates", return_value=samples):
            plan = editor.plan([path], GRID, dict(style="phonk"))
        self.assertFalse(editor.check_plan(plan, GRID))
        intervals = sorted((s["sourceStartFromInSeconds"], s["durationInFrames"]/30)
                           for s in plan["video_adds"])
        self.assertTrue(all(a+d <= b for (a,d),(b,_) in zip(intervals,intervals[1:])))

    def test_short_footage(self):
        with patch.object(editor, "candidates", return_value=[]):
            with self.assertRaises(ValueError):
                editor.plan([], GRID, dict(style="pov"))
