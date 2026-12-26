#!/usr/bin/env python3
"""One-click pipeline: track + clips folder -> reel plan (+ render).

    python3 tools/one_click.py --track track.mp3 --clips clips/ --style phonk
    python3 tools/one_click.py --demo            # synthetic media, zero setup
    python3 tools/one_click.py --demo --render   # ... and render the MP4

Default is a dry run: it analyses the clips, detects beats/drop, builds the
cut plan (plus the other three styles as alternates), writes plan.json /
report.json / render.sh into --out-dir, and prints the exact ffmpeg command
without executing it. --render executes that command locally. No network,
no ChatCut, no cookies: the engine and the ffmpeg exporter are both local.

Only use tracks/clips you own or have rights to; nothing here bundles or
fetches third-party media. --demo generates its own synthetic click track
and moving test-pattern clips with ffmpeg, so a fresh clone works end to end.
"""
import argparse
import json
import math
import os
import shlex
import shutil
import struct
import subprocess
import sys
import wave

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import export_ffmpeg  # noqa: E402
import smart_crop  # noqa: E402

STYLES = ("phonk", "cinematic", "lofi", "balanced")
VIDEO_EXT = (".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi")
AUDIO_EXT = (".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg")


def validate_inputs(track, clips_dir):
    """Exact, plain-language list of what is missing (empty list = good)."""
    errors = []
    if not track or not os.path.isfile(track):
        errors.append(f"track file not found: {track or '(none given)'}")
    elif os.path.splitext(track)[1].lower() not in AUDIO_EXT:
        errors.append(f"track must be an audio file {AUDIO_EXT}: {track}")
    if not clips_dir or not os.path.isdir(clips_dir):
        errors.append(f"clips folder not found: {clips_dir or '(none given)'}")
    elif not [f for f in os.listdir(clips_dir)
              if os.path.splitext(f)[1].lower() in VIDEO_EXT]:
        errors.append(f"no video clips {VIDEO_EXT} in clips folder: {clips_dir}")
    return errors


def convert_engine_plan(engine_plan, track_path):
    """Engine plan (cuts by clip filename) -> exporter plan (video_adds).

    The exporter looks clips up through an asset map; here the asset id IS
    the clip filename, so no ChatCut asset table is involved.
    """
    fps = int(engine_plan.get("timeline_fps") or 30)
    adds = []
    for cut in engine_plan.get("cuts", []):
        add = {
            "assetId": cut["clip"],
            "sourceStartFromInSeconds": float(cut.get("source_start_s", 0)),
            "durationInFrames": int(cut["duration_frames"]),
        }
        # Smart crop: only when the cut carries a subject hint and source
        # size; geometry only (no subject detection claimed). A bad hint
        # keeps the centre crop and is named, never fails the plan.
        if cut.get("subject") and cut.get("source_width") and cut.get("source_height"):
            try:
                crop = smart_crop.smart_crop(
                    cut["source_width"], cut["source_height"], cut["subject"])
                for key in ("width", "height", "left", "top"):
                    add[key] = crop[key]
            except ValueError as exc:
                add["smart_crop_error"] = str(exc)
        adds.append(add)
    if not adds:
        raise ValueError("engine plan has no cuts")
    total = sum(a["durationInFrames"] for a in adds)
    plan = {
        "slug": "one-click",
        "style": engine_plan.get("style"),
        "window": os.path.abspath(track_path),
        "fps": fps,
        "length_s": round(total / fps, 3),
        "total_frames": total,
        "video_adds": adds,
        "audio_add": {"sourceStartFromInSeconds": 0, "loudnorm": True},
    }
    assets = {a["assetId"]: a["assetId"] for a in adds}
    return plan, assets


def caption_suggestion(style, tempo):
    return {
        "title": f"{style} beat-sync reel ({tempo:.0f} BPM)" if tempo else f"{style} reel",
        "caption": "Every cut on the beat. #reels #beatsync",
        "note": "suggestion only - check track rights before posting",
    }


def _click_track(path, seconds=12, bpm=120, sr=22050):
    """Synthetic demo track: a click + low sine pulse on every beat."""
    period = 60.0 / bpm
    frames = []
    for i in range(int(seconds * sr)):
        t = i / sr
        phase = t % period
        click = math.exp(-phase * 90) * math.sin(2 * math.pi * 1800 * phase)
        bass = 0.5 * math.exp(-phase * 6) * math.sin(2 * math.pi * 55 * t)
        sample = max(-1.0, min(1.0, click + bass))
        frames.append(struct.pack("<h", int(sample * 32767)))
    with wave.open(path, "wb") as fh:
        fh.setnchannels(1)
        fh.setsampwidth(2)
        fh.setframerate(sr)
        fh.writeframes(b"".join(frames))


def make_demo(out_dir):
    """Generate synthetic demo media (no copyrighted material). Returns
    (track_path, clips_dir). Requires ffmpeg."""
    if not shutil.which("ffmpeg"):
        raise RuntimeError("ffmpeg not found on PATH (needed for --demo and --render)")
    clips_dir = os.path.join(out_dir, "demo_clips")
    os.makedirs(clips_dir, exist_ok=True)
    track = os.path.join(out_dir, "demo_track.wav")
    _click_track(track)
    for idx, hue in enumerate((0, 90, 180)):
        clip = os.path.join(clips_dir, f"demo_clip_{idx}.mp4")
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi",
             "-i", "testsrc2=size=360x640:rate=30:duration=6",
             "-vf", f"hue=h={hue}", "-c:v", "libx264", "-pix_fmt", "yuv420p", clip],
            check=True)
    return track, clips_dir


def _run_engine(args, out_dir):
    engine = os.path.join(ROOT, "engine", "reel_engine.py")
    cmd = [sys.executable, engine, "all", "--clips", args.clips,
           "--audio", args.track, "--length", str(args.length),
           "--style", args.style, "--out-dir", out_dir]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(
            "engine failed (is numpy installed? pip install -r requirements.txt):\n"
            + (proc.stderr or proc.stdout).strip())
    return proc.stderr.strip()


def _alternate_plans(args, out_dir):
    """The other three styles as alternate cuts, reusing clips/beats JSON."""
    engine = os.path.join(ROOT, "engine", "reel_engine.py")
    alternates = []
    for style in STYLES:
        if style == args.style:
            continue
        out = os.path.join(out_dir, f"plan_{style}.json")
        proc = subprocess.run(
            [sys.executable, engine, "plan",
             "--clips", os.path.join(out_dir, "clips.json"),
             "--beats", os.path.join(out_dir, "beats.json"),
             "--length", str(args.length), "--style", style, "--out", out],
            capture_output=True, text=True)
        if proc.returncode == 0 and os.path.isfile(out):
            with open(out, encoding="utf-8") as fh:
                doc = json.load(fh)
            alternates.append({"style": style, "plan": out,
                               "cuts": doc.get("cut_count"),
                               "planned_length_s": doc.get("planned_length_s")})
    return alternates


def run(args):
    os.makedirs(args.out_dir, exist_ok=True)
    if args.demo:
        args.track, args.clips = make_demo(args.out_dir)
    errors = validate_inputs(args.track, args.clips)
    if errors:
        print("Cannot start - missing inputs:\n  " + "\n  ".join(errors)
              + "\nSupply media you own or have rights to, or run with --demo.",
              file=sys.stderr)
        return 1
    print("Reminder: only post tracks/clips you own or have rights to; "
          "consider licensed/royalty-free sources.", file=sys.stderr)
    try:
        _run_engine(args, args.out_dir)
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    with open(os.path.join(args.out_dir, "plan.json"), encoding="utf-8") as fh:
        engine_plan = json.load(fh)
    plan, assets = convert_engine_plan(engine_plan, args.track)
    export_plan_path = os.path.join(args.out_dir, "export_plan.json")
    with open(export_plan_path, "w", encoding="utf-8") as fh:
        json.dump(plan, fh, indent=2)
    out_mp4 = os.path.join(args.out_dir, "reel.mp4")
    cmd = export_ffmpeg.build_command(
        plan, os.path.abspath(args.clips), out_mp4, assets=assets)
    script_path = os.path.join(args.out_dir, "render.sh")
    with open(script_path, "w", encoding="utf-8") as fh:
        fh.write("#!/usr/bin/env bash\n" + " ".join(shlex.quote(c) for c in cmd) + "\n")
    report = {
        "style": args.style,
        "tempo_bpm": engine_plan.get("tempo"),
        "drop_time_s": engine_plan.get("drop_time"),
        "cuts": engine_plan.get("cut_count"),
        "planned_length_s": engine_plan.get("planned_length_s"),
        "rejected_windows": len(engine_plan.get("rejected", [])),
        "export_plan": export_plan_path,
        "render_script": script_path,
        "output_mp4": out_mp4,
        "rendered": False,
        "safe_zone": smart_crop.safe_zone(),
        "overlay_bottom": smart_crop.place_overlay(600, 120, "bottom"),
        "alternates": _alternate_plans(args, args.out_dir),
        **caption_suggestion(args.style, engine_plan.get("tempo") or 0),
    }
    if args.render:
        if not shutil.which("ffmpeg"):
            print("ffmpeg not found on PATH", file=sys.stderr)
            return 1
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            print("ffmpeg render failed:\n" + proc.stderr[-2000:], file=sys.stderr)
            return 1
        report["rendered"] = True
    with open(os.path.join(args.out_dir, "report.json"), "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2)
    print(json.dumps(report, indent=2))
    if not args.render:
        print("\nDry run only - nothing rendered. Re-run with --render, or run "
              f"{script_path}", file=sys.stderr)
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(
        description="One click: track + clips -> beat-synced 9:16 reel plan/render.")
    p.add_argument("--track", help="audio track file (mp3/wav/...)")
    p.add_argument("--clips", help="folder of source video clips")
    p.add_argument("--demo", action="store_true",
                   help="generate synthetic demo track/clips (no copyrighted media)")
    p.add_argument("--style", default="phonk", choices=STYLES)
    p.add_argument("--length", type=float, default=18.0, help="reel length seconds")
    p.add_argument("--out-dir", default="out/one-click")
    p.add_argument("--render", action="store_true",
                   help="render the MP4 with ffmpeg (default: dry run)")
    args = p.parse_args(argv)
    if args.demo and args.length == 18.0:
        args.length = 8.0  # demo track is 12s; keep the reel inside it
    if not args.demo and not (args.track and args.clips):
        p.error("give --track and --clips, or --demo")
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
