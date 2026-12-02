# Real-time emergency vehicle detection on the edge

Finds **active** emergency vehicles (police, ambulance, fire: lights flashing) in dashcam video, frame
by frame, entirely on an Intel Core Ultra laptop (CPU + iGPU + NPU, DL Streamer + OpenVINO, no cloud).
For every frame it answers *"is an active emergency vehicle present, and where?"*: a JSON line, plus an
annotated video with the vehicle box, the flashing lightbar box and the processing FPS.

**The pulse, not the picture.** A detector finds vehicles; what makes one an *active* emergency
vehicle is its lights going on and off in a beacon's rhythm, so a temporal flash analysis decides.
A local vision-language model (CLIP, on the NPU) then checks that the flashing vehicle also *looks*
like a police car, ambulance or fire truck, which removes most false alarms from sun glints, brake
lights and signs.

## How it works
```
MP4 -> decode -> YOLO11n (iGPU, finds vehicles) -> IoU tracker
    -> per vehicle: flash analysis over the last ~1 s (CPU, numpy)
         a grid over the top of the vehicle; a cell flashes if bright red/blue light goes dark >= 3 times
         at 1.8-13 Hz, its colour moves with its brightness, and it is not a steady coloured surface
    -> state per vehicle: NONE -> SUSPECT -> CONFIRMED -> HOLD (no flicker), certainty 0-1
    -> evidence counter: reported once its lamps have flashed for a moment (short glints stay quiet)
    -> CLIP check (NPU): does the flashing vehicle look like an emergency vehicle? (gate)
    -> rules against the dashcam's own bonnet, windscreen reflections and huge unrecognised boxes
    -> JSON line + overlay (vehicle box, lightbar box on the lamps, certainty bar, FPS, devices)
```
Every frame is decided only from that frame and the ones before it (no look-ahead), so the
time-to-alert is what a car would get live. Every threshold is in `config/default.yaml`.

| Module | What |
|---|---|
| `ai/evd/pipeline.py` | the whole decision for one frame |
| `ai/evd/detector.py` | YOLO via OpenVINO (any device, falls back to CPU) |
| `ai/evd/tracker.py` | IoU tracker with coasting |
| `ai/evd/flash.py` | flash analysis per vehicle, lightbar box from the lamp cores |
| `ai/evd/fusion.py` | state machine, certainty, evidence counter |
| `ai/evd/looks.py` | CLIP "looks like an emergency vehicle" check (OpenVINO, no training) |
| `ai/evd/windscreen.py` | lamps that stay put while the vehicle moves = reflection on our windscreen |
| `ai/evd/lock.py` | vehicle lock through short gaps (measured, off by default) |
| `backend/run_dev.py` | runner with OpenCV + OpenVINO (any laptop) |
| `backend/dlstreamer/` | DL Streamer pipeline (`gvadetect` + `gvapython` calling `ai/evd`), Docker image, Intel checks |

## Run it
```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt                 # tools and tests: requirements-dev.txt
./run.sh path/to/video.mp4                      # Intel laptop: DL Streamer, falls back to the OpenCV runner
python backend/run_dev.py path/to/video.mp4     # any laptop (add --config config/mac.yaml on a Mac)
```
Outputs in `outputs/`: `<clip>.mp4` (annotated, H.264), `<clip>.jsonl` (one object per frame, the
format below), `<clip>.debug.jsonl` (state, certainty, flash rate, colours, motion per vehicle).

```json
{"emergency_active": true, "vehicles": [{"confidence": 0.89, "box_2d": [813, 361, 1134, 708], "lightbar_box_2d": [833, 428, 1136, 501]}]}
```

**CLIP model** (~170 MB, not in git): `pip install open_clip_torch && python ai/tools/export_clip.py`
makes `ai/models/clip_vitb32/` once (torch is only needed for this export). Without it the pipeline
runs without the CLIP check and says so.

**DL Streamer on the Intel laptop:** `bash backend/dlstreamer/install.sh` builds the image (Intel's
official DL Streamer image + our code), `bash backend/dlstreamer/demo.sh <clip.mp4>` runs a video as
the jury would and plays it (`--bench`: FPS with the detector on CPU / GPU / NPU, `--record`: backup
videos of the demo clips). All demo and test commands: [`docs/intel-laptop.md`](docs/intel-laptop.md).

## Tools
| Command | What |
|---|---|
| `python ai/tools/xray.py <clip.mp4> --start 30` | player: analysed regions, flashing cells, light signals, reasons |
| `python ai/tools/run_clips.py --out outputs/run` | all clips in `data/clips/` against the labels in `data/labels/` |
| `python ai/tools/replay_sweep.py --boxes outputs/run --variant base --variant x:flash.peak_min=0.3` | A/B of settings on the same vehicle boxes |
| `python backend/check_marks.py <run> <run>` | score runs against the team's per-vehicle review marks |
| `python ai/tools/make_synthetic.py --scene day --out day.mp4` | synthetic clip with a known answer |
| `python ai/tools/benchmark.py` | detector speed per device |
| `python -m pytest -q` | tests (alert within 0.6 s of the first flash, off within 1.5 s, traps quiet, JSON contract) |

## Data
- `data/labels/`: when an active emergency vehicle is visible in each clip (frame-exact). Clips are
  split into tune and locked test clips; settings were only tuned on tune clips.
- `results/feedback/`: per-vehicle review marks from the team (real emergency vehicle, reflection,
  brake light, ...) with the vehicle's box on every frame; `backend/label.py` is the labelling app.
- Videos are not in git (YouTube dashcam clips, sources listed with the labels).

## Results (team review marks, full runs)
| | F1 | false alarms | false alerts left |
|---|---|---|---|
| flash analysis only | 0.407 | 640 s per hour | 29% |
| + CLIP gate | **0.502** | **342 s per hour** | **17%** |
| + CLIP gate, day clips | **0.574** | **200 s per hour** | **11%** |

Intel Core Ultra laptop, DL Streamer, CLIP on the NPU: ~40-46 FPS on 30 FPS dashcam video.
Time to alert: ~0.3-0.5 s after the first flash. The full history of what was tried, measured and
kept or dropped is in [`docs/decision-log.md`](docs/decision-log.md); the output contract is in
[`docs/SPEC.md`](docs/SPEC.md).

## Team
wjn670 (AI), k0lpi90 (app, DL Streamer, Intel), robertprogramista (data tools, evaluation),
axon1111 (clips, labels, pitch).
