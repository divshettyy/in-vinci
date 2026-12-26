#!/usr/bin/env python3
"""Batch mode: one clip pool x many tracks (x styles), overnight-safe.

    python3 tools/batch.py --clips clips/ --tracks a.mp3 b.mp3 --styles phonk
    python3 tools/batch.py --clips clips/ --tracks-dir tracks/ --render

Default is a dry run: validate every input, write batch_manifest.json
with the exact job list, run nothing. --render runs jobs sequentially
through tools/one_click.py (local ffmpeg, loudness-normalised), one
failure never kills the batch, and a summary reports done/failed/skipped
per job. Re-running resumes: jobs whose report.json already exists are
skipped unless --force, so an interrupted overnight batch continues
where it stopped instead of starting over. --max-jobs caps the batch
(default 24) so a huge tracks folder cannot queue unbounded renders.

Only use tracks/clips you own or have rights to. Nothing here fetches
media, uses cookies, or publishes anything.
"""
import argparse
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STYLES = ("phonk", "cinematic", "lofi", "balanced")
AUDIO_EXT = (".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg")
VIDEO_EXT = (".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi")
DEFAULT_MAX_JOBS = 24


def slugify(text, fallback="track"):
    slug = re.sub(r"[^a-z0-9]+", "-", str(text or "").lower()).strip("-")
    return slug[:60] or fallback


def collect_tracks(tracks=(), tracks_dir=None):
    """Sorted, de-duplicated track paths from explicit files and/or a dir."""
    found = []
    for track in tracks or ():
        if track not in found:
            found.append(track)
    if tracks_dir:
        if not os.path.isdir(tracks_dir):
            raise ValueError("tracks folder not found: %s" % tracks_dir)
        for name in sorted(os.listdir(tracks_dir)):
            if os.path.splitext(name)[1].lower() in AUDIO_EXT:
                path = os.path.join(tracks_dir, name)
                if path not in found:
                    found.append(path)
    return found


def plan_batch(tracks, clips_dir, styles=("phonk",), out_dir="out/batch",
               max_jobs=DEFAULT_MAX_JOBS):
    """Build the job list. Pure planning: reads the filesystem, runs nothing.

    Returns {jobs, errors, capped}. Each job: {id, track, clips, style,
    out_dir}. Invalid tracks/styles and a missing/empty clips folder are
    named in errors; valid jobs are still planned. Jobs beyond max_jobs
    are counted in `capped`, never silently queued.
    """
    errors, jobs = [], []
    styles = tuple(styles or ())
    for style in styles:
        if style not in STYLES:
            errors.append("unknown style %r (choose from %s)"
                          % (style, ", ".join(STYLES)))
    styles = tuple(s for s in styles if s in STYLES)
    if not styles:
        errors.append("no valid style given")
    if not clips_dir or not os.path.isdir(clips_dir):
        errors.append("clips folder not found: %s" % (clips_dir or "(none)"))
    elif not [f for f in os.listdir(clips_dir)
              if os.path.splitext(f)[1].lower() in VIDEO_EXT]:
        errors.append("no video clips %s in clips folder: %s"
                      % (VIDEO_EXT, clips_dir))
    if not tracks:
        errors.append("no tracks given")
    seen_ids = set()
    for track in tracks or ():
        if not os.path.isfile(track):
            errors.append("track file not found: %s" % track)
            continue
        if os.path.splitext(track)[1].lower() not in AUDIO_EXT:
            errors.append("track must be an audio file %s: %s"
                          % (AUDIO_EXT, track))
            continue
        base = slugify(os.path.splitext(os.path.basename(track))[0])
        for style in styles:
            job_id, n = "%s-%s" % (base, style), 2
            while job_id in seen_ids:
                job_id = "%s-%s-%d" % (base, style, n)
                n += 1
            seen_ids.add(job_id)
            jobs.append({"id": job_id, "track": track, "clips": clips_dir,
                         "style": style,
                         "out_dir": os.path.join(out_dir, job_id)})
    capped = 0
    if max_jobs is not None and len(jobs) > int(max_jobs):
        capped = len(jobs) - int(max_jobs)
        jobs = jobs[:int(max_jobs)]
    return {"jobs": jobs, "errors": errors, "capped": capped}


def _default_runner(job, render):
    """Run one job through one_click.py. Returns (ok, detail)."""
    cmd = [sys.executable, os.path.join(ROOT, "tools", "one_click.py"),
           "--track", job["track"], "--clips", job["clips"],
           "--style", job["style"], "--out-dir", job["out_dir"]]
    if render:
        cmd.append("--render")
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        return False, (proc.stderr or proc.stdout).strip()[-500:]
    return True, "ok"


def run_batch(plan, render=False, force=False, runner=None):
    """Execute a planned batch sequentially; resume-aware, failure-isolated.

    A job with an existing report.json in its out_dir is skipped (already
    done) unless force. Returns {done, failed, skipped, results[]}.
    """
    runner = runner or _default_runner
    results = []
    for job in plan["jobs"]:
        report = os.path.join(job["out_dir"], "report.json")
        if not force and os.path.isfile(report):
            results.append(dict(job, status="skipped",
                                detail="report.json exists (use --force)"))
            continue
        try:
            ok, detail = runner(job, render)
        except Exception as exc:  # one job must not kill the batch
            ok, detail = False, str(exc)
        results.append(dict(job, status="done" if ok else "failed",
                            detail=detail))
    summary = {key: sum(1 for r in results if r["status"] == key)
               for key in ("done", "failed", "skipped")}
    summary["results"] = results
    return summary


def main(argv=None):
    p = argparse.ArgumentParser(
        description="Batch: one clip pool x many tracks/styles. Dry run "
                    "by default; --render renders locally, resumable.")
    p.add_argument("--clips", required=True, help="folder of source clips")
    p.add_argument("--tracks", nargs="*", default=[],
                   help="track files you own or have rights to")
    p.add_argument("--tracks-dir", help="folder of track files")
    p.add_argument("--styles", nargs="+", default=["phonk"], choices=STYLES)
    p.add_argument("--out-dir", default="out/batch")
    p.add_argument("--max-jobs", type=int, default=DEFAULT_MAX_JOBS)
    p.add_argument("--render", action="store_true",
                   help="render MP4s (default: dry run, manifest only)")
    p.add_argument("--force", action="store_true",
                   help="re-run jobs even if report.json exists")
    args = p.parse_args(argv)
    try:
        tracks = collect_tracks(args.tracks, args.tracks_dir)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    plan = plan_batch(tracks, args.clips, args.styles, args.out_dir,
                      max_jobs=args.max_jobs)
    os.makedirs(args.out_dir, exist_ok=True)
    manifest = dict(plan, render=args.render,
                    note="only post tracks/clips you own or have rights to")
    manifest_path = os.path.join(args.out_dir, "batch_manifest.json")
    with open(manifest_path, "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2)
    for error in plan["errors"]:
        print("warning: %s" % error, file=sys.stderr)
    if plan["capped"]:
        print("capped: %d job(s) beyond --max-jobs=%d not queued"
              % (plan["capped"], args.max_jobs), file=sys.stderr)
    if not plan["jobs"]:
        print("no jobs to run; see %s" % manifest_path, file=sys.stderr)
        return 1
    print("Reminder: only post tracks/clips you own or have rights to; "
          "consider licensed/royalty-free sources.", file=sys.stderr)
    summary = run_batch(plan, render=args.render, force=args.force)
    print(json.dumps({k: summary[k] for k in ("done", "failed", "skipped")},
                     indent=2))
    for result in summary["results"]:
        print("%-8s %s" % (result["status"], result["id"]))
    if not args.render:
        print("Dry run only - plans/reports written, nothing rendered. "
              "Re-run with --render.", file=sys.stderr)
    return 1 if summary["failed"] else 0


if __name__ == "__main__":
    sys.exit(main())
