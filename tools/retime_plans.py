#!/usr/bin/env python3
"""Remove cumulative frame-rounding drift from cut plans (stdlib only).

Clip lengths were rounded to whole frames one clip at a time, so the error
accumulates: late cuts in a reel could sit up to ~3 frames (100 ms) off the
beat. This re-derives durations from the plan's own beat-aligned
`boundaries_s` by rounding each *cumulative* boundary to a frame once and
differencing, so every cut is within half a frame of its beat and the total
length is unchanged.

Usage: python3 tools/retime_plans.py [--check] [plans_dir]
  --check  report plans that would change, write nothing (exit 1 if any)
"""
import glob
import json
import math
import os
import sys
import tempfile

FPS = 30.0


def retime(plan, fps=FPS):
    """Return new per-clip frame counts, or None if the plan can't be retimed."""
    def finite(value):
        return (type(value) in (int, float) and abs(value) <= sys.float_info.max
                and math.isfinite(value))

    if not isinstance(plan, dict) or not finite(fps) or fps <= 0:
        return None
    bounds = plan.get("boundaries_s")
    adds = plan.get("video_adds") or []
    if not isinstance(adds, list) or not adds or not all(isinstance(a, dict) for a in adds):
        return None
    if not isinstance(bounds, list) or len(bounds) not in (len(adds), len(adds) + 1):
        return None
    total = plan.get("total_frames")
    if total is None:
        lengths = [a.get("durationInFrames") for a in adds]
        if not all(type(d) is int and d > 0 for d in lengths):
            return None
        total = sum(lengths)
    if not finite(total) or total <= 0 or total != int(total):
        return None
    if not all(finite(b) for b in bounds):
        return None
    # The last boundary may be implicit. Check it too when supplied.
    if bounds[0] != 0 or any(a >= b for a, b in zip(bounds, bounds[1:])):
        return None
    ticks = [b * fps for b in bounds[1:len(adds)]]
    if not all(finite(t) for t in ticks):
        return None
    edges = [0] + [round(t) for t in ticks] + [int(total)]
    durs = [edges[i + 1] - edges[i] for i in range(len(adds))]
    if any(d < 1 for d in durs):
        return None
    return durs


def _write_json_atomic(path, data):
    d = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".tmp_", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=1, ensure_ascii=False)
            f.write("\n")
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def main(argv):
    check = "--check" in argv
    args = [a for a in argv[1:] if not a.startswith("--")]
    pdir = args[0] if args else os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "plans")
    changed = 0
    for path in sorted(glob.glob(os.path.join(pdir, "*.json"))):
        if path.endswith("_beats.json"):
            continue
        with open(path, encoding="utf-8") as f:
            plan = json.load(f)
        durs = retime(plan)
        if durs is None:
            continue
        old = [a["durationInFrames"] for a in plan["video_adds"]]
        if durs == old:
            continue
        changed += 1
        print("%s %s: %d clip(s) retimed" % ("would retime" if check else "retimed",
              os.path.basename(path), sum(a != b for a, b in zip(old, durs))))
        if not check:
            for a, d in zip(plan["video_adds"], durs):
                a["durationInFrames"] = d
            _write_json_atomic(path, plan)
    return 1 if (check and changed) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
