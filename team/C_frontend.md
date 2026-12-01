# Brief C: data tools + eval + demo viewer, `frontend/` + `eval/`, branch `frontend`, Gemini in Antigravity on Mac

You make our results visible and measurable. Two things only you build: the **numbers** (eval) and
the **screen we present from** (viewer). Everything runs on your Mac; you never need the Intel laptop.

## How you work without waiting for others
- The output format is fixed in SPEC.md section 2. Start from **mock files** in `frontend/mock/`
  (a short MP4 + matching `.jsonl` and `.debug.jsonl` with made-up boxes). Swap in real outputs later.
- Real outputs: run `python backend/run_dev.py <clip.mp4>` yourself once the backbone is on main
  (slower on Mac, same format), or take them from the shared Drive after each sync.
- Static HTML/JS (no build step needed). Videos must be H.264 to play in the browser.

Real example outputs: `python ai/tools/make_synthetic.py --scene day --out data/synthetic/day.mp4` then
`python backend/run_dev.py data/synthetic/day.mp4 --load-detections data/synthetic/day.gt.json`
gives `outputs/day.mp4`, `day.jsonl`, `day.debug.jsonl` in the real format (needs `pip install -r requirements.txt`).

## Tasks in order (PLAN.md 0.3, 1.6, 1.7, 2.6, 2.7, 3.4)
1. **Mock outputs** (`frontend/mock/`).
2. **Labeling tool** (`frontend/labeler/index.html`): open a local MP4, play/pause, frame step, keys
   L = lights start flashing, O = lights stop, N = note. Exports rows for `data/labels.csv`:
   `clip,split,event_start_s,event_end_s,kind,notes` (kind: active / trap-billboard / trap-turn-signal /
   trap-brake / lights-off / ...; a clip with no event gets one row with empty times).
3. **`eval/score.py`**: reads `outputs/<clip>.jsonl` + `data/labels.csv`. Per clip and total, separately
   for `tune` and `test`: frame-level precision/recall/**F1**, **FPR** (alert frames on non-active
   frames), **TTAL** (first alert time - event start). Prints a table and writes `eval/results.json`.
4. **Demo viewer** (`frontend/viewer/index.html`): video + timeline under it (alert bar, per-track
   state colours) synced to the debug JSONL; a chart of each vehicle's pulse signal / certainty;
   FPS + devices. This is what we put on the projector.
5. **Overlay design** for B: a sketch of what the video overlay should look like (state label,
   certainty bar, lightbar box colour, motion arrow, FPS corner). Readable on a projector at 1280x720.
6. **Trap gallery + results page**: side-by-side clips with "no alert" / "alert after X s", charts from
   `eval/results.json`, FPS table. Feeds D's slides.

## Rules
Edit only `frontend/` and `eval/` (+ PLAN/DECISIONS/PITCH_NOTES). Need a change elsewhere? Write it in
PLAN.md for that lane. Design: calm, finished, high contrast, one accent colour, big text. Read
`frontend/AGENTS.md`.
