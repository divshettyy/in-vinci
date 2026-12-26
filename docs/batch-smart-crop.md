# Batch mode, smart crop, and text safe zones

## Batch: one clip pool × many tracks

```bash
# Dry run (default): validates inputs, writes batch_manifest.json,
# writes a plan/report per job, renders nothing.
python3 tools/batch.py --clips clips/ --tracks a.mp3 b.mp3 --styles phonk lofi
python3 tools/batch.py --clips clips/ --tracks-dir tracks/ --render
```

- Jobs run sequentially through `tools/one_click.py` (local ffmpeg,
  loudness-normalised); one failure never kills the batch and the
  summary reports done/failed/skipped per job.
- **Resumable:** a job whose `report.json` already exists is skipped on
  re-run (`--force` overrides), so an interrupted overnight batch
  continues instead of restarting.
- `--max-jobs` (default 24) caps the queue; jobs beyond the cap are
  counted in the manifest, never silently queued.
- Missing tracks, wrong extensions, unknown styles and an empty clips
  folder are named exactly; valid jobs still plan.
- Only use tracks/clips you own or have rights to; nothing is fetched
  or published.

## Smart crop (geometry, not detection)

`tools/smart_crop.py:smart_crop(source_w, source_h, subject)` computes
the 9:16 cover-crop window centred on the subject instead of blindly
centre-cropping. `subject` is a normalised centre `{x, y}` or bbox
`{x, y, w, h}` from clip analysis or a tracker. The result carries the
plan fields the exporter already renders (`width`/`height`/`left`/
`top`), so `tools/one_click.py` applies it automatically when an engine
cut provides `subject` + `source_width`/`source_height`. Without a
subject hint the centre crop is returned with `subject_used: false` —
no tracking is claimed that did not happen. Subject *detection* is not
implemented in this module.

## Text safe zones

Reels/TikTok UI covers the top, the bottom caption/CTA block and the
right action rail. `safe_zone()` returns the conservative rectangle
text must stay inside (6% left, 14% right, 10% top, 22% bottom
margins); `place_overlay(w, h, "top"|"center"|"bottom")` centres a
text box in that zone and refuses boxes that cannot fit, rather than
burying text under platform UI. Overlay *burn-in* is not wired into
the exporter yet; placement is validated geometry for the plan/UI.
