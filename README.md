# in-vinci — beat-synced phonk moto reel maker

[![Validate](https://github.com/divshettyy/in-vinci/actions/workflows/validate.yml/badge.svg)](https://github.com/divshettyy/in-vinci/actions/workflows/validate.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/)

Turns slowed-phonk tracks + vertical moto footage into 9:16 Instagram reels,
with every cut landing on a detected beat.

Preview the included cut plans with `python3 tools/preview_timeline.py`. Open `timeline.html` to inspect clip boundaries, beat markers and the drop before rendering any footage.

**One click:** `python3 tools/one_click.py --demo` generates synthetic demo
media (click track + test-pattern clips, no copyrighted material) and runs
the whole pipeline as a dry run — beat/drop detection, clip ranking, cut
plan, the other three styles as alternates, caption suggestion, and the
exact ffmpeg render command (with loudness normalization) in `render.sh`.
Add `--render` to produce the 9:16 MP4. For your own media:
`python3 tools/one_click.py --track track.mp3 --clips clips/ --style phonk --render`
(only use tracks/clips you own or have rights to). Batch mode
(`tools/batch.py`) runs one clip pool against many tracks/styles,
resumable and capped; smart-crop geometry + text safe zones live in
`tools/smart_crop.py` — see `docs/batch-smart-crop.md`.

## Pipeline

```
track.mp3 ──▶ engine/reel_engine.py beats ──▶ beats/*.json (tempo + beat times)
                                              │
source clips ──▶ engine/reel_engine.py analyze ──▶ clip_analysis/clips.json
      (shot splits, quality, slow-mo flags)   │
                                              ▼
                     engine/reel_engine.py plan ──▶ beat-aligned cut plan
                                              │
                                              ▼
                     tools/export_ffmpeg.py ──▶ final 9:16 .mp4 (local ffmpeg)
```

1. **Beat detection** — `engine/reel_engine.py beats` analyses each track
   (librosa when installed, with an FFT spectral-flux fallback); tempo + beat
   timestamps are saved to `beats/` (raw) and `plans/<slug>_beats.json`
   (per-track; see also the `beats_santafe.json` sample at repo root).
2. **Clip analysis** — `engine/reel_engine.py analyze` profiles source moto
   clips (duration, fps, rotation, shot boundaries, slow-mo, sharpness /
   motion / exposure quality gate) into `clip_analysis/clips.json`.
   OpenCV and PySceneDetect improve this step when installed; without them
   the engine falls back to ffmpeg frame sampling and whole-clip shots.
3. **Cut plan** — `engine/reel_engine.py plan` builds a hook-first,
   beat-locked plan in phonk / cinematic / lofi / balanced styles.
   The committed `plans/<slug>.json` files describe each edit as a list of
   `video_adds`: source asset id, in-point (`sourceStartFromInSeconds`),
   clip duration in frames, and 9:16 crop/offset
   (`width`/`height`/`left`/`top`).
4. **Render** — `tools/export_ffmpeg.py` renders a cut plan locally with
   ffmpeg (trim + 9:16 scale/crop + concat + track-window audio). No
   ChatCut render is needed for this path.

**What's actually in this repo:** the engine (`engine/reel_engine.py`,
`engine/contact_sheet.py`), the plan tools (`tools/validate_plans.py`,
`retime_plans.py`, `preview_timeline.py`, `export_ffmpeg.py`,
`snap_drop.py`, `align_drop.py`), tests, and the data outputs (`beats/`,
`plans/`, `clip_analysis/`) are committed. Media is **not**: there is no
`windows/` or `clips/` directory in a fresh clone (both are gitignored and
the old sample media was purged from history). Seven plans reference a
`windows/<slug>_19s.mp3` track window that you must supply locally;
`diabolica` has no window at all and has never been rendered.
`download_clips.sh` is a legacy helper that re-fetches the original
17-clip pool from ChatCut using a scraped session cookie and hardcoded
project/asset IDs — it is not the default path, and removing that
dependence is on the roadmap.

## Features

- Automatic tempo + beat-grid extraction from any phonk/slowed track
- Beat-aligned cut timing — no manual scrubbing to find the drop
- Per-clip shot-boundary and slow-motion detection to avoid cutting mid-shot
- 9:16 crop/offset baked into each plan for Instagram Reels / TikTok framing
- Clip audio auto-muted so only the soundtrack plays
- 8 tracks planned, 7 previously rendered, reusable against a 17-clip moto
  footage pool (media itself does not ship — see below)
- Local ffmpeg render and an HTML timeline preview; no cloud render needed

## Tech stack

- **Engine:** Python (`engine/reel_engine.py`) + `numpy` (required);
  [`librosa`](https://librosa.org/), OpenCV and `scenedetect` are optional
  accelerators with documented fallbacks
- **Plan tools:** Python standard library only (`tools/`)
- **Render / media:** `ffmpeg` / `ffprobe` system binaries
- **Legacy source fetch:** `bash` + `curl` (`download_clips.sh`, ChatCut
  cookie + hardcoded asset IDs — not the default path)

## Prerequisites

- Python 3.11+, `ffmpeg` and `ffprobe` on PATH
- `pip install -r requirements.txt` (numpy; optional accelerators are
  listed, commented, in that file)
- Your own track windows and clips for rendering (not committed — see
  [Media & copyright](#media--copyright)). A ChatCut account is only
  needed if you use the legacy `download_clips.sh` clip fetch.

## Install & run

```bash
git clone https://github.com/divshettyy/in-vinci.git
cd in-vinci
pip install -r requirements.txt

# Inspect the committed plans without any media:
python3 tools/validate_plans.py --report
python3 tools/preview_timeline.py        # writes timeline.html

# One click (dry run by default; --render writes the MP4):
python3 tools/one_click.py --demo
python3 tools/one_click.py --track track.mp3 --clips clips/ --style phonk --render

# Analyse your own clips + track and build a plan:
python3 engine/reel_engine.py all --clips clips/ --audio track.mp3 \
    --length 18 --style phonk --out-dir out/

# Render a committed plan locally (needs clips/ + windows/<slug>_19s.mp3):
python3 tools/export_ffmpeg.py plans/zora.json --run
```

On a fresh clone the render step will report the exact missing input
files, because `clips/` and `windows/*.mp3` do not ship with the repo.
Supply media you own or have rights to, or use the legacy
`download_clips.sh` (ChatCut session cookie in a gitignored `cookie.txt`)
to re-fetch the original 17-clip pool.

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
engine/reel_engine.py   analyze / beats / plan / all (offline, local)
engine/contact_sheet.py timestamped frame sheets for visual review
tools/                  one_click / batch / smart_crop / validate / retime / preview / export_ffmpeg / snap / align
tests/                  plan, preview and offline-render tests
beats/                  raw beat tracks (tempo + beat timestamps)
plans/                  per-track cut plans (<slug>.json) + beat maps (<slug>_beats.json)
clip_analysis/clips.json  source clip profiles (shots, rotation, slow-mo)
windows/                NOT in repo — supply windows/<slug>_19s.mp3 locally
clips/                  NOT in repo — supply your own clips (gitignored)
out/                    scratch render output (gitignored)
download_clips.sh       legacy: fetches the 17 source clips from ChatCut
beats_santafe.json      standalone sample beat map
requirements.txt        numpy (required) + optional accelerators
```

## Status

8 tracks planned (santafe, diabolica, funkcriminal, funkpower, semcontrole,
shinigami, zora, addiction); 7 previously rendered, `diabolica` never
rendered and has no track window. Committed plans measure a mean
cut-to-beat offset of about 7–10 ms (`tools/validate_plans.py --report`);
the drop detector itself was 116–348 ms off-grid on four plans, which is
why `tools/snap_drop.py` / `align_drop.py` exist. A fresh clone can
validate and preview plans immediately, but cannot render until you
supply `clips/` and `windows/*.mp3`. See `CHANGELOG.md` for history.

## Media & copyright

Audio and video media are **not committed** to this repo. The pipeline expects
third-party slowed-phonk tracks (referenced by name in `plans/*.json`) and moto
footage to be supplied locally by whoever owns or has rights to them. Audio
windows (`windows/*.mp3`), rendered reels (`*.mp4`), and the source clip pool
(`clips/`) are all gitignored. None of that third-party media is released under
the MIT license below — supply your own tracks and footage to run the pipeline.

## Tools

- `python3 tools/validate_plans.py [--report]` — verifies every cut lands on a beat (≤2 frames) and frame totals/boundaries agree; `--report` prints mean/max cut-to-beat offset and pacing per plan.
- `python3 tools/retime_plans.py [--check]` — removes cumulative frame-rounding drift (was up to ~100 ms late in a reel) by re-deriving clip lengths from the beat-aligned boundaries.
- `python3 tools/preview_timeline.py` — HTML/SVG timeline of every plan (clips, beat grid, drop marker, per-cut offset).
- `python3 tools/export_ffmpeg.py plans/<slug>.json [--run]` — local ffmpeg render; without `--run` it prints the ffmpeg script, with `--run` it first lists any missing input files.
- `python3 engine/reel_engine.py analyze|beats|plan|all` — clip analysis, beat/drop detection and style-based plan generation for your own media.
- `python3 tools/one_click.py --demo|--track T --clips DIR [--style S] [--render]` — one-click pipeline: analysis + beats + plan + 3 alternate styles + caption suggestion; dry-run by default, `--render` writes the loudness-normalized 9:16 MP4 locally (no ChatCut/cookies).
- `python3 tools/batch.py` — batch mode: one clip pool x many tracks/styles, resumable and capped (`docs/batch-smart-crop.md`).
- `tools/smart_crop.py` — smart-crop geometry (keeps an off-centre subject in the 9:16 frame; subject detection not claimed) + text safe zones (overlay burn-in not wired).

## Roadmap

- [x] Commit the beat-detection and clip-analysis engine itself
      (`engine/reel_engine.py`), not just its outputs
- [x] Local ffmpeg render path (`tools/export_ffmpeg.py`) so ChatCut is
      not required to render
- [x] Synthetic demo track/clips generated locally (`tools/one_click.py
      --demo`) so a fresh clone runs end-to-end with zero setup
- [ ] Remove the ChatCut-cookie dependence in `download_clips.sh`
      (official API key via environment, or local clips only) and
      parameterize its hardcoded project id / 17 asset UUIDs
- [x] Test/CI stub (plan-schema validation, beat-map sanity checks) —
      `tools/validate_plans.py` + `tests/`
- [x] Batch mode (resumable, capped) — `tools/batch.py`
- [x] Smart-crop geometry + text safe zones — `tools/smart_crop.py`
      (subject detection / overlay burn-in not claimed)

## License

Code and pipeline data: [MIT](LICENSE). Third-party media you supply
locally is not covered — see [Media & copyright](#media--copyright) above.
