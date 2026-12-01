# SPEC: Edge AI Challenge, Emergency Vehicle Detection

**DRAFT, not final: the team can still add and change things.**
Changes after kickoff only when A and B agree. Tasks and ideas live in PLAN.md.

## Task
Input: a dashcam MP4. For **every frame** we answer: *"Is an active emergency vehicle present, and where is it?"*
Output: an **annotated video with pipeline FPS** + **per-frame JSON**.
Inference runs **locally on Intel CPU / iGPU / NPU**. No cloud.

## Output contract (keep field names exact)
```json
{
  "emergency_active": true,
  "vehicles": [
    { "confidence": 0.87, "box_2d": [x_min, y_min, x_max, y_max],
      "lightbar_box_2d": [x_min, y_min, x_max, y_max] }
  ]
}
```
- `emergency_active` is true **only with active, flashing lights**. A parked ambulance with its lights off means false.
- `vehicles` is empty when `emergency_active` is false.
- Boxes in pixels, confidence 0-1. `lightbar_box_2d` is the stretch goal.

## Requirements
- **Exactly one JSON line per frame**, including frames with nothing detected.
- Boxes in **original frame pixels** (watch out for resize/letterbox in the detector).
- FPS on screen = **whole pipeline** (decode to encode), not just the model.
- The app takes the **path to the MP4** as an argument. No hardcoded paths.

## Judging criteria (100 pts)
| Criterion | Pts | What it means for us |
|---|---|---|
| Innovation & creativity | **35** | Biggest chunk. A plain YOLO won't cut it; we need our own algorithm. |
| KPIs on the jury video | 25 | Judged **by eye**, so a clear visualisation matters a lot. |
| Bonuses | 20 | `lightbar_box_2d` = 15, DL Streamer + OpenVINO = 5. Go for all of it. |
| Quality & robustness | 10 | No crashes, no flickering output, clean code. |
| Teamwork & presentation | 10 | Numbers, charts, a smooth demo. |

KPIs: **TTAL** (first visible flash to alert, minimize), **FPS** (maximize), **F1** (maximize),
**false positive rate** on normal car lights (minimize).

## Key insight
**"Flashing" is a temporal property, not a single-frame one.** A detector can say "this is an ambulance"
but not "its lights are on". So the core of our solution is **analysing light intensity over time**,
and the neural net only tells us where to look.

That one module gives us:
- the innovation points (our own algorithm),
- low FPR (a parked ambulance or brake lights don't blink periodically),
- `lightbar_box_2d` for free (the pixels that blink = the lightbar), i.e. +15 pts.

## Pipeline
```
MP4 -> decode -> vehicle detector (YOLO, OpenVINO INT8, GPU/NPU)
    -> tracker (IDs across frames)
    -> flash analysis per tracked vehicle   <- our module
    -> decision (fusion + hysteresis)
    -> annotated video (boxes, lightbar, ALERT, FPS) + JSON per frame
```

### Flash analysis (per tracked vehicle)
1. ROI = upper part of the vehicle box (start with the top 50%, tune later).
2. Masks of bright, saturated **red** and **blue** pixels (HSV) + bright **white** strobes.
3. Use the **difference vs a running mean** instead of raw brightness, which works better in daylight.
4. Ring buffer ~0.5-1 s of per-colour intensity.
5. Periodicity score: FFT / autocorrelation peak in **~1-8 Hz**, count of on/off transitions, **red/blue alternation**.
6. Bounding box of the pixels that actually blink = `lightbar_box_2d`.

### Decision
- `confidence` = fusion of the vehicle class score and the flash score.
- **Hysteresis**: fast ON (good TTAL), slower OFF, so the alert doesn't flicker.
- Two levels: an early **pre-alert** after 1-2 strong flashes, then **confirmed** after ~2 cycles.
- The trade-off: a longer window means fewer false alarms but a slower alert. Tune it on our clips.

## Non-goals (we will NOT build)
- Cloud inference
- Anything slow (VLM, big models) on the critical path
