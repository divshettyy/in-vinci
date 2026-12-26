"""Render a synthetic two-cut plan through the user-facing --run command."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from test_export_ffmpeg import ef


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires FFmpeg")
class OfflineRenderTest(unittest.TestCase):
    def test_render_contains_both_cuts_and_an_audio_stream(self):
        self.check_render(30, "30/1", 1.0)

    def test_fractional_rate_keeps_audio_and_both_cuts_in_sync(self):
        self.check_render("30000/1001", "30000/1001", 1.001)

    def check_render(self, fps, expected_rate, duration):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            clips = root / "clips"
            clips.mkdir()
            (root / "download_clips.sh").write_text(
                "[red.mp4]=aaaaaaaa-0000\n[blue.mp4]=bbbbbbbb-0000\n", encoding="utf-8"
            )
            for color in ("red", "blue"):
                subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i",
                                f"color={color}:size=64x96:rate=30:duration=0.6",
                                str(clips / f"{color}.mp4")], check=True)
            subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i",
                            "sine=frequency=440:duration=1.1", str(root / "track.wav")], check=True)
            plan = root / "plan.json"
            plan.write_text(json.dumps({
                "window": "track.wav", "length_s": duration, "total_frames": 30, "fps": fps,
                "video_adds": [{"assetId": asset, "durationInFrames": 15}
                               for asset in ("aaaaaaaa00", "bbbbbbbb00")],
            }), encoding="utf-8")
            output = root / "new" / "render.mp4"
            with patch.object(ef, "ROOT", tmp):
                self.assertEqual(ef.main(["export", str(plan), "--out", str(output), "--run"]), 0)
            probe = json.loads(subprocess.check_output([
                "ffprobe", "-v", "error", "-show_streams", "-of", "json", str(output),
            ]))
            video, = (s for s in probe["streams"] if s["codec_type"] == "video")
            self.assertEqual((video["width"], video["height"], int(video["nb_frames"])),
                             (1080, 1920, 30))
            audio, = (s for s in probe["streams"] if s["codec_type"] == "audio")
            self.assertEqual(video["avg_frame_rate"], expected_rate)
            self.assertAlmostEqual(float(video["duration"]), duration, places=3)
            self.assertLess(abs(float(audio["duration"]) - duration), 1 / 30)
            for timestamp, dominant in (("0.2", 0), ("0.7", 2)):
                rgb = subprocess.check_output([
                    "ffmpeg", "-v", "error", "-ss", timestamp, "-i", str(output),
                    "-vf", "scale=1:1", "-frames:v", "1", "-pix_fmt", "rgb24",
                    "-f", "rawvideo", "pipe:1",
                ])
                self.assertEqual(len(rgb), 3)
                self.assertGreater(rgb[dominant], 180)
