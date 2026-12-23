"""Local beat-aligned motorcycle editor. Run python -m tools.ride_edit --help."""
import argparse
import json
import math
import subprocess
import tempfile
from pathlib import Path

from .ride_trends import STYLES, difference, frames, live, reference
from .validate_plans import check_plan

FPS = 30


def boundaries(grid, trend):
    times = grid["beats"]
    if len(times) < 3 or not all(math.isfinite(t) and 0 <= t <= grid["duration"]
                                 for t in times) or any(a >= b for a,b in zip(times,times[1:])):
        raise ValueError("Need increasing beat times inside the audio window")
    ticks = [round((t-times[0])*FPS) for t in times]
    if min(b-a for a,b in zip(ticks,ticks[1:])) < 4:
        raise ValueError("Beat grid is too dense")
    drop = min(range(len(times)), key=lambda i: abs(times[i]-grid.get("drop_time_beat", times[0])))
    pattern = STYLES[trend["style"]]
    cuts = [0]
    i = 0
    while i < len(ticks)-1:
        k = len(cuts)-1
        if "shots" in trend:
            duration = trend["shots"][k % len(trend["shots"])]
            target = ticks[i] + FPS*min(4, max(.4, duration))
            j = min(range(i+1, len(ticks)), key=lambda n: abs(ticks[n]-target))
        else:
            j = min(i+pattern[k % len(pattern)], len(ticks)-1)
        i = drop if i < drop < j else j
        cuts.append(ticks[i])
    return cuts


def candidates(paths):
    for path in paths:
        # Cheap temporal samples. Prefer movement with detail, penalize flashes.
        sample = frames(path, 4, 120)
        for i in range(1, len(sample)):
            f = sample[i]
            light = sum(f)/len(f)
            if not 24 < light < 232:
                continue
            motion = difference(sample[i-1], f)
            detail = difference(f[:-1], f[1:])
            score = min(detail, 26) + min(motion, 32) - max(0, motion-45)
            yield score, path, i/4, (len(sample)-1)/4


def plan(paths, grid, trend):
    cuts = boundaries(grid, trend)
    pool = list(candidates(paths))
    used = []
    adds = []
    for a,b in zip(cuts, cuts[1:]):
        length = (b-a)/FPS
        options = []
        for score, path, center, duration in pool:
            start = max(0, min(center-length/2, duration-length))
            if duration < length or any(p == path and start < end and start+length > begin
                                        for p,begin,end in used):
                continue
            penalty = 20 if used and used[-1][0] == path else 0
            options.append((score-penalty, path, start))
        if not options:
            raise ValueError("No unused shot fits. Add more footage or shorten the beat map.")
        _, path, start = max(options)
        used.append((path, start, start+length))
        adds.append(dict(type="video", assetId=path.name, trackId="V1", alignTo="track-end",
                         sourceStartFromInSeconds=start, durationInFrames=b-a, decibelAdjustment=-60))
    result = dict(slug="ride", video_adds=adds, cut_count=len(adds), total_frames=cuts[-1],
                  boundaries_s=[t/FPS for t in cuts], trend=trend,
                  audio_add=dict(type="audio", sourceStartFromInSeconds=grid["beats"][0],
                                 durationInFrames=cuts[-1], fromFrame=0))
    errors = check_plan(result, grid)
    if errors:
        raise ValueError("; ".join(errors))
    return result


def ff(*args):
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-n", *map(str,args)], check=True)


def render(edit, folder, music, out):
    trend = edit["trend"]
    wide = trend.get("wide", trend["style"] == "cinematic")
    height = 744 if wide else 1920
    total = edit["total_frames"]
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        root = Path(tmp)
        lines = []
        frame = 0
        for i, shot in enumerate(edit["video_adds"]):
            length = shot["durationInFrames"]
            grade = "eq=contrast=1.045:saturation=1.07"
            if trend["style"] == "cinematic":
                if frame < total*.22:
                    grade = "colorbalance=rm=.13:bm=-.15:rh=.065:bh=-.10"
                elif frame < total*.49:
                    grade = "hue=s=0,eq=contrast=1.10"
            vf = (f"fps=30,scale=1080:{height}:force_original_aspect_ratio=increase,"
                  f"crop=1080:{height},setsar=1,{grade},pad=1080:1920:0:(oh-ih)/2,"
                  "format=yuv420p")
            name = f"{i}.mp4"
            ff("-ss", shot["sourceStartFromInSeconds"], "-i", folder/shot["assetId"],
               "-an", "-vf", vf, "-frames:v", length, "-c:v", "libx264", "-preset", "veryfast",
               "-crf", 16, "-video_track_timescale", 90000, root/name)
            lines.append("file " + name)
            frame += length
        manifest = root/"list.txt"
        manifest.write_text("\n".join(lines)+"\n")
        movie = root/"ride.mp4"
        ff("-f","concat","-i",manifest,"-ss",edit["audio_add"]["sourceStartFromInSeconds"],
           "-i",music,"-map","0:v","-map","1:a:0","-t",total/FPS,"-c:v","copy",
           "-c:a","aac","-b:a","256k","-movflags","+faststart",movie)
        streams = json.loads(subprocess.check_output([
            "ffprobe","-v","error","-show_streams","-of","json",movie]))["streams"]
        if int(streams[0]["nb_frames"]) != total or abs(float(streams[1]["duration"])-total/FPS) > .06:
            raise ValueError("Incomplete render. Check soundtrack length and footage.")
        movie.rename(out/movie.name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("beats", type=Path)
    parser.add_argument("output", type=Path, help="New directory")
    parser.add_argument("--music", type=Path, help="Matching audio window. Omit for plan only.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--reference", type=Path)
    mode.add_argument("--live", action="store_true")
    mode.add_argument("--style", choices=STYLES, default="phonk")
    parser.add_argument("--query", default="motorcycle offroad edit #shorts")
    parser.add_argument("--region", default="IN")
    args = parser.parse_args()
    try:
        grid = json.loads(args.beats.read_text())
        folder = args.folder.resolve()
        paths = sorted(p for p in folder.iterdir() if p.suffix.lower() in {".mp4",".mov",".mkv"}
                       and p.is_file() and p.resolve() not in
                       [x.resolve() for x in (args.reference,args.music) if x])
        if not paths or args.output.exists():
            parser.error("Supply a folder of footage and a fresh output path")
        trend = dict(style=args.style, source="preset")
        if args.live:
            trend = live(args.query, args.region)
        elif args.reference:
            trend = reference(args.reference)
        print(json.dumps(trend, indent=2))
        edit = plan(paths, grid, trend)
        args.output.mkdir(parents=True)
        for name, data in (("ride",edit), ("ride_beats",grid)):
            (args.output/(name+".json")).write_text(json.dumps(data, indent=2)+"\n")
        if args.music:
            render(edit, folder, args.music.resolve(), args.output)
    except (ValueError, KeyError, OSError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
