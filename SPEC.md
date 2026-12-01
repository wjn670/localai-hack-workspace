# SPEC: Edge AI Challenge, Real-Time Emergency Vehicle Detection

Agreed by A and B. Changes only after A and B agree. Tasks live in PLAN.md, roles in `team/`.

## 1. Task (from the brief + the jury's spoken notes)
- **Input:** path to an unknown dashcam **MP4, ~40 s**. Resolution, FPS, day/night, audio: unknown.
- **Question for every frame:** "Is an **active** (flashing) emergency vehicle present, and where is it?"
- **Output:** annotated video (boxes + **pipeline FPS as a number in a corner**) + per-frame JSON.
- **Hardware at judging:** Intel **Core Ultra Series 1** laptop, **Ubuntu**, CPU (slow) + **iGPU** + **NPU**.
  Inference 100% local. We develop on Mac and Windows, it must run on that laptop.
- **DL Streamer + OpenVINO: a must for us** (bonus 5). **`lightbar_box_2d`: a must** (stretch goal, 15).
- **Real-time is the target:** a 15 FPS video should process at ≥15 FPS. Faster alert = better.
- **Use case (pitch):** give approaching emergency vehicles a green wave at traffic lights. Local = no
  compute cost, privacy, works offline. Sound is optional, never required.

## 2. Output contract (field names exact)
`outputs/<clip>.jsonl`: one JSON object per frame, in frame order, **also for empty frames**:
```json
{"emergency_active": true,
 "vehicles": [{"confidence": 0.87, "box_2d": [x_min, y_min, x_max, y_max],
               "lightbar_box_2d": [x_min, y_min, x_max, y_max]}]}
```
- `emergency_active` true **only with active, flashing lights**. Lights off or parked dark = false.
- `vehicles` empty when `emergency_active` is false. Integer pixels in **original frame coordinates**.

`outputs/<clip>.debug.jsonl` (ours, explains every decision; feeds the viewer and eval):
```json
{"frame": 42, "t": 1.40, "fps": 31.2, "devices": {"detector": "GPU", "classifier": "NPU"},
 "emergency_active": true,
 "vehicles": [{"track_id": 3, "confidence": 0.87, "box_2d": [...], "lightbar_box_2d": [...],
               "state": "CONFIRMED", "certainty": 0.82, "flash_hz": 4.1, "colors": ["blue","red"],
               "motion": "approaching", "source": "detector+flash"}],
 "candidates": [{"track_id": 7, "state": "SUSPECT", "certainty": 0.31, "reason": "1 flash, no cycle yet"}]}
```
`outputs/<clip>.mp4`: **H.264** (browsers can't play OpenCV's default `mp4v`).

## 3. Judging
| Criterion | Pts | For us |
|---|---|---|
| Innovation & creativity | **35** | Our own temporal "pulse" algorithm, two fused paths, states, motion. |
| KPIs on the jury video | 25 | Judged **by eye**: the overlay must make every decision obvious. |
| Bonuses | 20 | `lightbar_box_2d` 15 + DL Streamer/OpenVINO 5. Both are musts. |
| Quality & robustness | 10 | No crash, no flicker, any FPS/resolution, clean code. |
| Teamwork & presentation | 10 | Story, trap gallery, honest numbers on held-out clips. |

KPIs: **TTAL** (first visible flash to `emergency_active: true`, min), **FPS** (max), **F1** (max),
**FPR** on non-emergency lights (min).

## 4. Key insight: "the pulse, not the picture"
A single frame shows an ambulance; only **time** shows its lights are flashing. The network says
**where to look**; our signal analysis decides **whether it is an emergency**. That gives innovation
points, low FPR (brake lights, billboards and parked ambulances don't pulse at 1-8 Hz in red/blue), and
`lightbar_box_2d` for free (the pixels that pulse = the lightbar).

## 5. Architecture: two paths, fused per track (approach C)
```
MP4 -> decode (VA-API on iGPU)
    -> Path 1 vehicle-first: YOLO (OpenVINO INT8, iGPU) -> tracker -> flash analysis in each track's ROI
    -> Path 2 flash-first (Gate 2): pulse map of the whole frame -> blinking red/blue/white blobs
    -> fusion per track: certainty, state machine, motion
    -> overlay (boxes, lightbar, state, certainty, FPS + devices) -> H.264 MP4
    -> spec JSONL + debug JSONL
Optional: NPU classifier "lights active?" per track crop; siren audio score. Both only add evidence.
```
Device plan: decode + detector on **iGPU**, classifier on **NPU**, our numpy logic on **CPU**.
Detector runs every N frames when nothing is suspected, every frame once something is.

### Flash analysis (per track, path 1)
1. ROI: upper part of the vehicle box (start top 50%), tracked with the box, so ego motion cancels out.
2. Masks: bright + saturated **red**, **blue**, and bright **white** strobes (HSV). Poland = blue only,
   North America = red/white/blue: handle all.
3. Signal = ROI colour energy **minus a running mean**, divided by the **global frame brightness**
   (exposure changes, tunnels, sun don't look like flashes).
4. Ring buffer of ~1 s using **real timestamps** (video FPS unknown; never assume 30).
5. Score: on/off transitions, dominant frequency 1-8 Hz (FFT/autocorrelation), red/blue or left/right
   alternation.
6. `lightbar_box_2d` = bounding box of pixels whose intensity actually pulses.

### Flash-first (path 2)
Per-pixel temporal difference at low resolution -> blobs that pulse in red/blue/white at 1-8 Hz for
≥2 cycles. Inside a vehicle box: strong evidence. Without a box: stricter rules, vehicle box
estimated by extending the lightbar box down. Catches night and far-away vehicles before YOLO does.

### Rejection rules (false positives the jury named)
| Trap | Rule |
|---|---|
| Turn signals / hazards | amber, ~1-2 Hz, low corners of a car, both sides in sync -> reject |
| Brake lights, traffic lights | steady red, no pulse -> reject |
| Red/blue billboards, ads | static in the scene, not on a tracked vehicle, wrong temporal pattern |
| Reflections, glare | must persist on the same track and pass the frequency check |
| Ambulance with lights off | detected vehicle, no pulse -> `emergency_active` false |
| Low quality, fisheye | augmentation in training, temporal smoothing, generous ROI |

### Fusion, states, motion
- States per track: `NONE -> SUSPECT` (first strong flash) `-> CONFIRMED` (≥2 cycles) `-> HOLD` (lights
  briefly lost, keep ~0.7 s) `-> NONE`. `emergency_active` = any track CONFIRMED (or SUSPECT with very
  high certainty: tune for TTAL vs FPR).
- `confidence` / `certainty` = fusion of detector score, flash score, cycle count, path agreement.
- Motion from box area and position trend: `approaching` / `stationary` / `receding` (relative to us).
  Gate 3: compare with background motion to tell "ambulance stopped while we drive".

## 6. Training strategy
- We do **not** train on videos. The detector learns from **images** (Roboflow emergency vehicle /
  lightbar sets + frames from our clips at 1-2 fps, auto-labelled then corrected). Augment fisheye,
  blur, compression, night.
- The flash logic is **designed, not trained**: ~10 thresholds in `config/default.yaml`, tuned on clips.
- Clips split by D in `data/labels.csv`: **tune** (~12) vs **test** (~6, locked). Pitch numbers come
  only from the test split.
- Training may use cloud/Colab; **inference never** does.

## 7. Code layout and lanes
| Path | Owner | What |
|---|---|---|
| `ai/evd/` | A | types, detector wrapper, tracker, flash, flashmap, fusion, motion |
| `ai/models/`, `ai/train/` | A | OpenVINO models (big files gitignored), training notebooks/scripts |
| `config/default.yaml` | A | every threshold, one place |
| `backend/app/` | B | CLI, video I/O, overlay, JSON writers |
| `backend/run_dev.py` | B | OpenCV + OpenVINO runner (Mac/Windows/Ubuntu) |
| `backend/dlstreamer/` | B | `pipeline.sh` + `gva_evd.py` (gvapython bridge calling `ai/evd`) |
| `run.sh` | B | `./run.sh <video.mp4>` on the Intel laptop |
| `eval/` | C | `score.py`: F1, FPR, TTAL per clip from `data/labels.csv` |
| `frontend/` | C | labeling tool, demo viewer, results page (static HTML/JS) |
| `data/labels.csv`, `data/clips.md` | D | clip list + labels. Video files stay in the shared Drive, never git |
| `pitch/` | D | story, slides, script |

`ai/evd` has no OpenCV GUI or file I/O, so both runners (dev and DL Streamer) share it unchanged.

## 8. Non-goals
Cloud inference. Anything slow (VLM, big models) on the critical path. Training end-to-end on video.
