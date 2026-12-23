# in-vinci — beat-synced phonk moto reel maker

[![Validate](https://github.com/divshettyy/in-vinci/actions/workflows/validate.yml/badge.svg)](https://github.com/divshettyy/in-vinci/actions/workflows/validate.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/)

Turns slowed-phonk tracks + vertical moto footage into 9:16 Instagram reels,
with every cut landing on a detected beat.

Preview the included cut plans with `python3 tools/preview_timeline.py`. Open `timeline.html` to inspect clip boundaries, beat markers and the drop before rendering any footage.

## Local trend-aware ride editor

Run from the repository root with Python 3.11+, FFmpeg and FFprobe. Supply
your own footage and a soundtrack window matching its beat map. Each command
uses a **new output directory**. Keep personal files and results outside Git.

```sh
# Learn framing and pacing from an example you can use
python -m tools.ride_edit ../ride-clips plans/zora_beats.json ../ride-cut \
  --reference ../reference.mp4 --music ../zora_19s.mp3

# Refresh YouTube signals before editing (set YOUTUBE_API_KEY in the environment)
python -m tools.ride_edit ../ride-clips plans/zora_beats.json ../current-cut \
  --live --region IN --query "motorcycle offroad edit #shorts" --music ../zora_19s.mp3

# Offline plan only
python -m tools.ride_edit ../ride-clips plans/zora_beats.json ../preview --style phonk
python tools/validate_plans.py --report ../preview
python tools/preview_timeline.py ../preview -o ../preview/timeline.html
```

- **Reference** samples the first 90 seconds at 10 fps and estimates shot lengths
  and letterboxing. It snaps those lengths to your beat grid and forces a cut at
  the mapped drop beat. Fast camera moves can look like scene changes.
- **Live** queries YouTube Data API v3 on each invocation. It samples up to 50
  recent results from the last 14 days, filters to 6–90 seconds and scores
  title cues by views per day and recency, with one vote per channel.
  At least three channels and a winning share above 45% are required.
  Weak evidence selects phonk and records fallback=true in ride.json.
  Missing credentials or a failed request stop the run. Enable the API for
  your key and allow quota for search.list and videos.list. Only the query,
  region and API requests go online. This is a title-based popularity proxy,
  not an Instagram feed, audio recognition or a guarantee of virality.
- **Styles** include fast phonk, longer POV takes and a cinematic wide strip
  with warm, monochrome and natural colour sections. Override with --style
  instead of --live or --reference. Use a local export for an Instagram reference.
- **Footage** is sampled at 4 fps for the first two minutes per MP4, MOV or
  MKV. Motion, detail and exposure guide selection. The editor discourages
  consecutive takes from one file and excludes overlapping intervals.
  Use separate raw takes. Review centre crops and story continuity by eye.
- **Outputs** are ride.json with trend evidence, ride_beats.json, and ride.mp4
  (1080×1920 at 30 fps) when --music is given. The final beat ends the cut.
  Music is supplied separately, source camera audio is muted and no audio
  is downloaded. Use the beat map for the exact window you supply. A map needs
  duration and increasing beats in seconds, with optional drop_time_beat.

## Original ChatCut pipeline

```
track.mp3 ──▶ beat detection (librosa) ──▶ beats/*.json (tempo + beat times)
                                              │
                                              ▼
                                  19s hook window ──▶ windows/*_19s.mp3
                                              │
source clips ──▶ clip profiling ──▶ clip_analysis/clips.json
      (shot splits, rotation, slow-mo flags)  │
                                              ▼
                              beat-aligned cut plan ──▶ plans/<slug>.json
                                              │
                                              ▼
                        render (ChatCut composite) ──▶ final 9:16 .mp4
```

1. **Beat detection** — `librosa` analyses each track; tempo + beat
   timestamps are saved to `beats/` (raw) and `plans/<slug>_beats.json`
   (per-track; see also the `beats_santafe.json` sample at repo root).
2. **Window cut** — a ~19s hook window of each track is exported to
   `windows/<slug>_19s.mp3`.
3. **Clip analysis** — source moto clips are profiled (duration, fps,
   rotation, shot boundaries, slow-mo detection) into
   `clip_analysis/clips.json`.
4. **Cut plan** — `plans/<slug>.json` describes the edit as a list of
   `video_adds`: source asset id, in-point (`sourceStartFromInSeconds`),
   clip duration in frames, 9:16 crop/offset (`width`/`height`/`left`/`top`),
   and the clip's own audio muted to `-60dB` so only the track plays.
5. **Render** — the cut plan + track window are composited into the final
   vertical reel (`Reel5_Phonk_v2.mp4` is a sample output).

**What's actually in this repo:** the beat-detection and render steps run via
external tooling (a local `librosa` script and a ChatCut composite job) that
are *not* committed here — only their data outputs (`beats/`, `plans/`,
`windows/`, `clip_analysis/`) are. The original source retrieval script is
`download_clips.sh`, which re-fetches the source clips referenced by the cut
plans.

## Features

- Automatic tempo + beat-grid extraction from any phonk/slowed track
- Beat-aligned cut timing — no manual scrubbing to find the drop
- Per-clip shot-boundary and slow-motion detection to avoid cutting mid-shot
- 9:16 crop/offset baked into each plan for Instagram Reels / TikTok framing
- Clip audio auto-muted so only the soundtrack plays
- 8 tracks planned, 7 rendered, reusable against a 17-clip moto footage pool

## Tech stack

- **Beat detection:** Python + [`librosa`](https://librosa.org/) (external,
  not committed — see note above)
- **Clip analysis:** Python + OpenCV / `scenedetect` (external; outputs
  committed as `clip_analysis/clips.json`)
- **Render / composite:** [ChatCut](https://chatcut.io) API
- **Source fetch:** `bash` + `curl` (`download_clips.sh`)
- **Media:** `ffmpeg` (implied by any local re-render of the window/clip
  audio-video; not directly invoked by committed scripts)

## Prerequisites

- `bash`, `curl`
- A ChatCut account with access to the source project (for `download_clips.sh`
  and for re-rendering plans)
- For re-running beat detection / clip analysis yourself (scripts not
  included): Python 3, `librosa`, `opencv-python`, `scenedetect`, `ffmpeg`

## Install & run

Clone, then re-fetch the source clips (not committed — see
[Media & copyright](#media--copyright)):

```bash
git clone https://github.com/divshettyy/in-vinci.git
cd in-vinci

# one-time: get your ChatCut session cookie
#   DevTools (F12) -> Network -> any request to api.chatcut.io
#   -> Request Headers -> copy the whole `cookie:` value
echo 'PASTE_CHATCUT_COOKIE' > cookie.txt   # one line, gitignored, never committed

bash download_clips.sh   # pulls the 17 source clips into clips/
```

`download_clips.sh` resolves `clips/` and `cookie.txt` relative to its own
location, so it works from any checkout path. It prints `ok`/`FAIL` per clip;
a `FAIL` usually means the cookie expired — re-copy it and re-run.

Beat detection, clip analysis, and the final render are run externally
against this data (see the pipeline diagram above); the JSON outputs in
`beats/`, `plans/`, `windows/`, and `clip_analysis/` are what those external
steps produced and are checked in so a plan can be inspected or re-rendered
without re-running analysis from scratch.

## Config

- `download_clips.sh` hardcodes the ChatCut project id and the 17
  `name -> asset UUID` pairs for the source clip pool. Swap these to point at
  a different ChatCut project/clip set.
- Each `plans/<slug>.json` is self-contained: track filename, detected
  `tempo`/`phase`, cut count, and the full `video_adds` list. Edit a plan
  directly to tweak crop offsets or swap a clip's asset id.

No secrets or environment variables are required beyond the gitignored
`cookie.txt` consumed by `download_clips.sh` (see Install & run above).

## Layout

```
beats/                  raw librosa beat tracks (tempo + beat timestamps)
plans/                  per-track cut plans (<slug>.json) + beat maps (<slug>_beats.json)
windows/                19s hook-window renders of each track
clip_analysis/clips.json  source clip profiles (shots, rotation, slow-mo)
clips/                  source moto clips (gitignored — re-fetch with download_clips.sh)
out/                    scratch render output (gitignored)
download_clips.sh       fetches the 17 source clips from ChatCut
beats_santafe.json      standalone sample beat map
track_santafe_19s.mp3   standalone sample track window
Reel5_Phonk_v2.mp4      sample rendered reel
```

## Status

8 tracks planned (santafe, diabolica, funkcriminal, funkpower, semcontrole,
shinigami, zora, addiction); 7 rendered. `clips/` must be re-downloaded
before a fresh render. See `CHANGELOG.md` for history.

## Media & copyright

Audio and video media are **not committed** to this repo. The pipeline expects
third-party slowed-phonk tracks (referenced by name in `plans/*.json`) and moto
footage to be supplied locally by whoever owns or has rights to them. Audio
windows (`windows/*.mp3`), rendered reels (`*.mp4`), and the source clip pool
(`clips/`) are all gitignored. None of that third-party media is released under
the MIT license below — supply your own tracks and footage to run the pipeline.

## Tools

- `python3 tools/validate_plans.py` — verifies every cut lands on a beat (≤2 frames) and frame totals/boundaries agree.
- `python3 tools/retime_plans.py [--check]` — removes cumulative frame-rounding drift (was up to ~100 ms late in a reel) by re-deriving clip lengths from the beat-aligned boundaries.

## Roadmap

- [ ] Commit the beat-detection and clip-analysis scripts themselves (not
      just their outputs) so the pipeline is fully reproducible from this repo
- [ ] Swap the ChatCut-cookie flow in `download_clips.sh` for a proper API
      token / OAuth flow
- [x] Add a minimal test/CI stub (plan-schema validation, beat-map sanity
      checks) — `tools/validate_plans.py` + `tests/`
- [ ] Parameterize `download_clips.sh`'s project id / asset list instead of
      hardcoding them

## License

Code and pipeline data: [MIT](LICENSE). Committed sample media is excluded —
see [Media & copyright](#media--copyright) above.
