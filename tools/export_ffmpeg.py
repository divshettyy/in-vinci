#!/usr/bin/env python3
"""Render a cut plan locally with ffmpeg (stdlib only) — no ChatCut render needed.

Emits an ffmpeg command (as a shell script on stdout, or --run to execute) that
trims every `video_adds` entry from its source clip, applies the plan's 9:16
scale/crop, concatenates them at the plan fps and muxes the track window audio.
Source files are looked up in clips/ via the asset-id prefix table in
download_clips.sh (plans store the first 10 hex chars of each asset UUID).

Usage: python3 tools/export_ffmpeg.py plans/zora.json [--out out/zora.mp4] [--run]
"""
import argparse
from fractions import Fraction
import json
import os
import re
import shlex
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
W, H = 1080, 1920
DEFAULT_FPS = 30
_ROW = re.compile(r"\[([\w.\-]+)\]=([0-9a-f]{8})-([0-9a-f]{4})")


def asset_map(script_path=None):
    """{10-hex asset id prefix: filename} parsed from download_clips.sh."""
    script_path = script_path or os.path.join(ROOT, "download_clips.sh")
    with open(script_path, encoding="utf-8") as f:
        return {a + b[:2]: name for name, a, b in _ROW.findall(f.read())}


def video_filter(add, idx, fps, in_idx=None):
    """Filter-graph chain for one clip -> label [v<idx>], reading input [in_idx:v]."""
    src_idx = idx if in_idx is None else in_idx
    dur = add["durationInFrames"] / float(fps)
    ss = float(add.get("sourceStartFromInSeconds", 0))
    f = "[%d:v]trim=start=%.3f:duration=%.3f,setpts=PTS-STARTPTS," % (src_idx, ss, dur)
    if add.get("width") and add.get("height"):
        # Plan scales the clip to width x height and offsets it by left/top
        # inside the canvas; equivalent to scale then crop at (-left, -top).
        x, y = max(0, -int(add.get("left", 0))), max(0, -int(add.get("top", 0)))
        f += "scale=%d:%d,crop=%d:%d:%d:%d," % (add["width"], add["height"], W, H, x, y)
    else:
        f += "scale=%d:%d:force_original_aspect_ratio=increase,crop=%d:%d," % (W, H, W, H)
    # Time-based trimming is quantized to source frames before conversion.
    # Give the final frame a small rounding allowance, then bound each cut
    # in output frames so a fractional mismatch cannot accumulate over cuts.
    frames = add["durationInFrames"]
    return f + (f"fps={fps},tpad=stop_mode=clone:stop=2,trim=end_frame={frames},"
                f"setpts=N,setsar=1[v{idx}]")


def build_command(plan, clips_dir, out, fps=None, assets=None):
    """Return the ffmpeg argv list for `plan`. Raises KeyError on unknown assets."""
    adds = plan["video_adds"]
    if not adds or any(type(a.get("durationInFrames")) is not int or a["durationInFrames"] < 1
                       for a in adds):
        raise ValueError("every cut must have a positive integer frame count")
    total_frames = sum(a["durationInFrames"] for a in adds)
    if plan.get("total_frames") is not None and plan["total_frames"] != total_frames:
        raise ValueError("total_frames does not match the sum of the cuts")
    # The recorded window can be rounded to centiseconds. Infer an integer
    # rate only for legacy plans with no explicit timebase.
    if fps is None:
        fps = plan.get("fps")
    if fps is None:
        length_s = plan.get("length_s")
        fps = DEFAULT_FPS
        if length_s and float(length_s) > 0 and total_frames:
            fps = round(total_frames / float(length_s)) or DEFAULT_FPS
    try:
        fps = Fraction(str(fps)).limit_denominator(100000)
    except (ValueError, ZeroDivisionError) as exc:
        raise ValueError("invalid frame rate, expected a positive number or ratio") from exc
    if fps <= 0 or fps.numerator > 2**31 - 1:
        raise ValueError("frame rate is outside the supported range")
    if assets is None:
        assets = asset_map()
    file_idx, files, filters = {}, [], []
    for i, a in enumerate(adds):
        path = os.path.join(clips_dir, assets[a["assetId"]])
        if path not in file_idx:
            file_idx[path] = len(files)
            files.append(path)
        filters.append(video_filter(a, i, fps, in_idx=file_idx[path]))
    n = len(adds)
    m = len(files)
    filters.append("".join("[v%d]" % i for i in range(n)) + "concat=n=%d:v=1:a=0[v]" % n)
    cmd = ["ffmpeg", "-y"]
    for f in files:
        cmd += ["-i", f]
    audio = plan.get("audio_add") or {}
    audio_path = os.path.join(ROOT, plan.get("window") or "windows/%s_19s.mp3" % plan.get("slug", "reel"))
    cmd += ["-ss", "%.3f" % float(audio.get("sourceStartFromInSeconds", 0)),
            "-i", audio_path]
    filters_af = []
    if audio.get("loudnorm"):
        # One-pass loudness normalization for social playback (-14 LUFS).
        filters_af.append("loudnorm=I=-14:TP=-1.5:LRA=11")
    fade = float(audio.get("audioFadeOut", 0))
    length = total_frames / float(fps)
    if fade > 0:
        filters_af.append("afade=t=out:st=%.3f:d=%.3f" % (max(0.0, length - fade), fade))
    af = ["-af", ",".join(filters_af)] if filters_af else []
    cmd += ["-filter_complex", ";".join(filters), "-map", "[v]", "-map", "%d:a" % m]
    cmd += af + ["-r", str(fps), "-t", "%.3f" % length, "-c:v", "libx264", "-pix_fmt", "yuv420p",
                 "-crf", "18", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", out]
    return cmd


def _build_parser():
    p = argparse.ArgumentParser(description="Render a cut plan locally with ffmpeg.")
    p.add_argument("plan", help="path to cut plan JSON")
    p.add_argument("--out", default=None, help="output MP4 path (default: out/<slug>.mp4)")
    p.add_argument("--run", action="store_true", help="execute ffmpeg instead of printing script")
    return p


def _parse_args(argv):
    """-> (plan_path, out|None, run) using argparse."""
    ns = _build_parser().parse_args(argv[1:])
    return ns.plan, ns.out, ns.run


def main(argv):
    plan_path, out, run = _parse_args(argv)
    with open(plan_path, encoding="utf-8") as f:
        plan = json.load(f)
    out = out or "out/%s.mp4" % plan.get("slug", "reel")
    clips_dir = os.path.join(ROOT, "clips")
    try:
        cmd = build_command(plan, clips_dir, out)
    except ValueError as exc:
        print("invalid plan: %s" % exc, file=sys.stderr)
        return 1
    except KeyError as e:
        print("unknown asset id %s (not in download_clips.sh)" % e, file=sys.stderr)
        return 1
    if run:
        if not shutil.which("ffmpeg"):
            print("ffmpeg not found on PATH", file=sys.stderr)
            return 1
        inputs = [cmd[i + 1] for i in range(len(cmd) - 1) if cmd[i] == "-i"]
        missing = sorted({p for p in inputs if not os.path.isfile(p)})
        if missing:
            print("missing input files:\n  " + "\n  ".join(missing), file=sys.stderr)
            return 1
        os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
        return subprocess.call(cmd)
    print("#!/usr/bin/env bash\nmkdir -p %s\n%s" % (shlex.quote(os.path.dirname(out) or "."),
                                                    " ".join(shlex.quote(c) for c in cmd)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
