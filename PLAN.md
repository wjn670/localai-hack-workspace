# PLAN

**DRAFT, not final: add tasks, owners and ideas. Task split and estimates are a first proposal.**
Status: todo / doing / done / cut. Each task 15-30 min, with a "done when" check.
Agents update the status line at the end of every task. Task description and output contract: SPEC.md.

## Team split (proposal; lanes and branches in AGENTS.md are unchanged for now)
| Who | Area |
|---|---|
| Kacper | Integration: pipeline, CLI, video/JSON output, DL Streamer |
| ? | Detector: model choice, OpenVINO export, INT8, FPS benchmark per device |
| ? | Flash analysis + decision logic (the innovation core) |
| ? | Data: clips (incl. hard negatives), labels, eval script, presentation |

Stand-up every 2-3 h: what works, what's blocked, what's next.

## Gate 1: MVP end-to-end (pure Python + OpenCV + OpenVINO). Ugly is fine. TOP PRIORITY
| # | Task | Area | Status | Done when |
|---|---|---|---|---|
| 1 | CLI reads the MP4 path, writes video with FPS + one JSON line per frame | integration | todo | line count equals frame count |
| 2 | Vehicle detector through OpenVINO | detector | todo | boxes in original pixels on a sample frame |
| 3 | Naive flash check | flash | todo | flags a clip with flashing lights |
| 4 | Collect clips, incl. hard negatives and daytime | data | todo | clips listed with expected result |

## Gate 2: quality and numbers, then feature freeze (~4 h before the deadline)
| # | Task | Area | Status | Done when |
|---|---|---|---|---|
| 5 | Tracker with IDs across frames | integration | todo | same vehicle keeps its ID |
| 6 | Proper flash analysis + `lightbar_box_2d` + hysteresis | flash | todo | no flicker, lightbar box drawn |
| 7 | Hand labels (start/end frame of each alert) + evaluation script | data | todo | prints F1, FPR, TTAL |
| 8 | Tune thresholds on those numbers (all thresholds in one config file) | flash | todo | before/after numbers noted |
| 9 | INT8, best device, async inference, detect every N frames | detector | todo | FPS table CPU / GPU / NPU |
| 10 | DL Streamer pipeline, our logic via `gvapython` (bonus) | integration | todo | same JSON from the DL Streamer run |

## Gate 3: demo freeze, `git tag demo`, backup video recorded
| # | Task | Area | Status | Done when |
|---|---|---|---|---|
| 11 | Backup demo video, results, slides | data | todo | video saved, pitch rehearsed twice |

## Watch out for
- Hard negatives: brake lights, turn signals, hazards, traffic lights, **amber beacons** (tow trucks,
  road works), reflections on glass, LED billboards, police/ambulance with lights **off**, night glare.
- The example frame in the brief is **daytime, fisheye, ambulance small and far**. Daytime flashes have
  low contrast. **Test on daytime footage**, not only night.
- A small, distant vehicle means few pixels in the ROI. Don't set the minimum box size too high.
- Camera motion: brightness changes from motion can look like flashing. Tracker + per-track analysis
  helps; consider normalising ROI brightness.
- Jury video FPS is unknown. Frequency analysis must use **real timestamps / video FPS**, not assume 30.
- `vehicles` must be empty when `emergency_active` is false. Easy to break.
- One bad frame must not crash the run: log it and continue.
- Every threshold lives in one config file. Keep `main` runnable at all times.
- Nothing slow (VLM, big models) on the critical path: async only, as extra evidence.

## Later (only if everything above is done): extra innovation points
- **Siren detection from audio** (e.g. YAMNet via OpenVINO). Only a boost, never required: the jury video may have no audio.
- **Async VLM verifier** on single frames: good for the presentation, never on the critical path.
- **Fine-tuned detector** with emergency-vehicle classes (Intel Geti or Ultralytics, then OpenVINO).
- **Heterogeneous compute**: detector on NPU, rest on GPU/CPU, with a table showing the gain.
- **Adaptive compute**: full detection every N frames, tracking in between, higher rate once something is suspected.

## Open questions (fill in)
- [ ] Hardware: CPU model, is there an NPU? OS?
- [ ] Deadline / time left:
- [ ] Is DL Streamer installed on the provided machines?
- [ ] Internet available (for models, datasets)?
- [ ] Will we get any sample video from the organisers?

## Quick start
```bash
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install openvino opencv-python numpy ultralytics nncf

# Which Intel devices do we have?
python -c "import openvino as ov; print(ov.Core().available_devices)"

# Detector -> OpenVINO INT8 (COCO: car=2, motorcycle=3, bus=5, truck=7)
yolo export model=yolo11n.pt format=openvino int8=True
```
DL Streamer works best on Ubuntu / Intel's Docker image. Check element names with `gst-inspect-1.0`
on the installed version.
