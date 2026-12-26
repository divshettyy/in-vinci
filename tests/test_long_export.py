"""Count actual cut boundaries in a 100.1 s synthetic, alternating-color edit."""
import itertools
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_export_ffmpeg import ef


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "needs media tools")
class LongExport(unittest.TestCase):
    def test_mixed_source_rates_and_nonuniform_cuts(self):
        # A 150-frame phrase repeated twenty times. Vary source offsets too.
        durations = [17, 23, 31, 19, 34, 26] * 20
        expected = list(itertools.accumulate(durations))
        assets = {"red": "red.mp4", "blue": "blue.mp4"}
        plan = {
            "window": "tone.wav", "total_frames": 3000, "length_s": 100.1, "fps": "30000/1001",
            "video_adds": [
                {"assetId": "red" if i % 2 == 0 else "blue",
                 "sourceStartFromInSeconds": (i % 7) * 0.073, "durationInFrames": frames}
                for i, frames in enumerate(durations)
            ],
        }
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for color, rate in [("red", 24), ("blue", 25)]:
                subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i",
                                f"color={color}:size=64x96:rate={rate}:duration=2",
                                str(root / assets[color])], check=True, timeout=30)
            subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i",
                            "sine=frequency=440:duration=101", str(root / "tone.wav")],
                           check=True, timeout=30)
            output = str(root / "movie.mp4")
            # Small frames keep the integration test inexpensive on CI workers.
            with patch.multiple(ef, ROOT=directory, W=64, H=96):
                cmd = ef.build_command(plan, directory, output, assets=assets)
            subprocess.run([*cmd[:1], "-loglevel", "error", "-filter_complex_threads", "1",
                            *cmd[1:]], check=True, timeout=90)
            frames = subprocess.check_output([
                "ffmpeg", "-v", "error", "-i", output, "-an", "-vsync", "0", "-vf", "scale=1:1",
                "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1",
            ], timeout=60)
            colors = [frames[i] > frames[i+2] for i in range(0, len(frames), 3)]
            actual = [i for i in range(1, len(colors)) if colors[i] != colors[i-1]] + [len(colors)]
            self.assertTrue(colors[0])
            self.assertEqual(len(actual), len(expected))
            self.assertEqual(actual, expected)
            info = json.loads(subprocess.check_output(
                ["ffprobe", "-v", "error", "-show_streams", "-of", "json", output], timeout=15))
            video, = (s for s in info["streams"] if s["codec_type"] == "video")
            audio, = (s for s in info["streams"] if s["codec_type"] == "audio")
            self.assertEqual(int(video["nb_frames"]), 3000)
            self.assertLess(abs(float(audio["duration"]) - float(video["duration"])), 1 / 30)
