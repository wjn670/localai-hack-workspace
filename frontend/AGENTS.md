# Frontend + eval rules (read with the root AGENTS.md and team/C_frontend.md)

The viewer is the screen we present from. The jury judges by eye in seconds, so every decision the
system makes must be visible: state, certainty, lightbar, motion, FPS, devices.

## Build order
1. Mock files in `frontend/mock/` matching SPEC.md section 2 exactly. Build everything against them.
2. Swap in real outputs (`outputs/` from `backend/run_dev.py` or the shared Drive). Keep the mocks.
3. Only then polish.

## Tech
- Static HTML + JS + CSS, no build step, opens from disk or `python -m http.server`.
- A charts library from a CDN is fine (pin the version). Videos must be H.264.
- `eval/score.py`: Python 3 + standard library (+ numpy if needed). Prints a table, writes `eval/results.json`.

## Design rules
- Projector-safe: test at 1280x720. Body text 18px+, headings 32px+, strong contrast, no thin grey text.
- One accent colour, one font family (e.g. Inter), generous spacing. Nothing bouncing.
- Fixed colours everyone uses: CONFIRMED red, SUSPECT amber, lightbar cyan, no-alert grey/green.
- Persistent badge: "Runs on this laptop · iGPU + NPU · 0 bytes to the cloud" + live FPS.
- Every state designed: no file loaded, loading, playing, error (friendly line, never a stack trace).
- Real demo data only. Contrasts win: "naive detector vs ours" and the trap gallery.

## Working with the team
- Only edit `frontend/` and `eval/`. Need a backend or AI change? Write it in PLAN.md for that lane.
- After any visible change: screenshot, and a PITCH_NOTES.md line if the jury will see it.
