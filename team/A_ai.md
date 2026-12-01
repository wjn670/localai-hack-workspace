# Brief A (Wiktor): AI lane, `ai/` + `config/`, branch `ai`, Claude Code on Mac

You own the brain: detector, flash analysis, fusion. This is ~50 of the 100 points
(innovation 35 + lightbar 15) and most of the KPIs.

## Backbone: DONE (on main). What's next for A is "After the backbone" below.
Known limits to work on: release takes ~1.3 s after the lights stop (`max_gap_s`, `hold_s`);
red-only lights on a red body rely on `noise_rel`; untested on real footage, fisheye, rain, glare.
Tune with: `python backend/run_dev.py clip.mp4 --no-video` + C's `eval/score.py`.

## First: the backbone (one Fable/Opus session, on `main`, before others branch)
Goal: a small, clean skeleton that runs end to end, so every lane has something real to improve.
Not the whole project. Build exactly this (layout in SPEC.md section 7):
- `ai/evd/types.py`: dataclasses `Detection`, `Track`, `VehicleResult`, `FrameResult`.
- `ai/evd/detector.py`: OpenVINO YOLO wrapper (`device` arg: CPU/GPU/NPU/AUTO), letterbox undone,
  boxes in original pixels, COCO vehicle classes for now, model path from config.
- `ai/evd/tracker.py`: simple IoU tracker with stable IDs (replaceable later by gvatrack).
- `ai/evd/flash.py`: per-track ring buffer on real timestamps, red/blue/white HSV energy minus running
  mean divided by global brightness, transition count + dominant frequency, pulsing-pixel lightbar box.
- `ai/evd/fusion.py`: state machine NONE/SUSPECT/CONFIRMED/HOLD, certainty, `emergency_active`,
  simple motion from box area trend.
- `ai/evd/pipeline.py`: `process_frame(frame_bgr, t) -> FrameResult`; no file I/O, no GUI, so DL
  Streamer's gvapython can call it.
- `config/default.yaml`: every threshold.
- `backend/app/` (B takes over after): `io.py` (read MP4 with real timestamps, write H.264), `overlay.py`
  (boxes, lightbar, state, certainty bar, FPS + devices in a corner), `output.py` (spec JSONL exact +
  debug JSONL), `backend/run_dev.py <mp4> [--out outputs/] [--device GPU]`.
- `backend/dlstreamer/pipeline.sh` + `gva_evd.py`: a draft for B (untestable on Mac).
- `run.sh`, `requirements.txt`, a minimal `tests/` for the JSON contract (frame count, empty vehicles
  when inactive, ints in original pixels).
Done when: `python backend/run_dev.py some_clip.mp4` gives an H.264 MP4 + both JSONL files with line
count = frame count, on the Mac CPU.

## After the backbone (PLAN.md tasks 1.1, 1.2, 2.1-2.4, 3.1)
1. Detector on iGPU via OpenVINO; benchmark CPU/GPU/NPU in your Intel-laptop slot after each merge.
2. Flash analysis v1 against D's clips; turn-signal and brake-light rejection.
3. Fine-tune YOLO11n/s: Roboflow emergency vehicle + lightbar sets (check licences) + frames from our
   clips (1-2 fps, auto-label, correct). Augment fisheye, blur, compression, night. Train on Mac (MPS)
   or Colab; export `format=openvino int8=True`.
4. Flash-first path (`ai/evd/flashmap.py`) + fusion.
5. Tune on the **tune** split only, with C's `eval/score.py`. Post before/after numbers to PITCH_NOTES.

## Model use
Backbone: Fable. Routine: Sonnet. Hard (flash tuning, false positives that won't go): Opus/Fable.

## Watch out
Never tune on test clips. Real timestamps, not 30 FPS. `vehicles` empty when inactive. Small far
vehicles: don't set minimum box size too high. Keep `ai/evd` free of file I/O.
