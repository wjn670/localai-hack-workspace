# Handoff for a new Claude session (lane A, Wiktor) — 2026-12-01 evening

Read first: AGENTS.md, SPEC.md, team/A_ai.md, team/STORY.md. Then this file.

## Where things are
- Branch `ai` (pushed, commit cee2aee): everything tested, plus ALL of Kacper's `backend` branch merged in.
- Branch `ai-wip` (pushed): on top of `ai`, NOT yet tested with the full test suite:
  lamp-drift rule (flash.py `_drift`), alarm memory hold_s 1.2 s, default detector = YOLO11n
  960 px INT8 (`ai/models/yolo11n_960_int8_openvino_model/`), `config/mac.yaml` (640 FP16 for
  Mac dev), `type_device: NPU`, export_model.py `--name` / `--int8`. Run `python -m pytest` first.
- `main` has D's 36-clip list; it does NOT have A's work yet (Kacper merges `ai` at sync).
- Local only (not in git, live in the repo folder): `data/clips/*.mp4` (31 clips from D's share +
  2 from Wiktor), `datasets/ev_det_v6/` (Roboflow Emergency Vehicles Det v6, CC BY 4.0),
  `runs/ev_v6/` (fine-tuned YOLO11n, classes ambulance_on/off, firetruck_on/off; val mAP50 ~0.94
  on its own val set), `outputs/` (batch results v2/v3). Clip share (D): Nextcloud link in chat.

## Pipeline today (details: ai/evd/*.py, config/default.yaml)
COCO YOLO finds vehicles -> IoU tracker -> per vehicle, a 24x12 grid over the top of the box;
each cell "flashes" if bright, goes dark, >=3 on/off at 1.8-13 Hz, phases >=50 ms, colour moves
with brightness, not next to steady same colour, not on the edge ring -> lamp groups = lightbar
-> state machine NONE/SUSPECT/CONFIRMED/HOLD -> report only certainty >= 0.5 (0.75 if the
optional emergency-vehicle model does not recognise the vehicle). Overlay: one strongest SUSPECT
>= 30%, red box + type + Hz + colours + motion, cyan lightbar, FPS.

## What we measured (tune clips, `python ai/tools/run_clips.py`)
| clip | v1 | v2 (per-lamp) | v3 (>=50%) |
|---|---|---|---|
| fisheye_ny / minneapolis | 91% / 100% | 100% / 100% | 100% / 100% |
| pl_przepuszczanie / pl_nieprzep. | 40% / 30% | 82% / 78% | 56% / 60% |
| day_uk (far) | 23% | 62% | 47% |
| trap_brakelights false alarm | 41 s | 43 s | 31.6 s |
| still_dallas alert outside window | 66 s | 109 s | 80 s |
Detector 960 px finds ~2x more far vehicles than 640; INT8 = FP16 accuracy.

## What did NOT work (don't repeat blindly)
- "Goes dark" measured on colour: reads 100% always (colour gating). On brightness: no separation.
- Rhythm regularity (autocorrelation of the lamp signal): true 0.24-0.34 vs false 0.21-0.34. No separation.
- "Is a light source" (peak brightness / contrast): daylight saturates sky and white surfaces to 255.
- Root cause of most false alarms: SURFACES whose lighting changes (tree shadows on white trucks,
  sun on blue cars, LED tail lights flickering on camera, compression), and lamps of a real
  emergency vehicle spilling into a neighbouring car's region.
- Caveat: "true" frames in these comparisons = any alert inside D's approximate window, so they
  include alerts on wrong vehicles. Per-vehicle ground truth is missing; that limits every analysis.

## Next steps (priority)
1. Ground truth per vehicle (boxes on emergency vehicles in sampled frames) -> honest precision.
2. Domain training data: dashcam frames of ambulance / police / fire truck with lights on/off and
   lightbar boxes (from our tune clips + a real-photo police dataset). The Roboflow set is half toys.
3. Learned temporal check: small classifier on 0.5-1 s sequences of the lamp crop (flashing beacon
   vs flicker/shadow), trained from labelled clips. Heuristics stay as candidate generator + explanation.
4. Flash-first path (ai/evd/flashmap.py, written, untested, not wired) for night / far.
5. Every change: run_clips on tune clips, compare numbers + x-ray by eye. Never tune on test clips
   (day_belfast_far, fisheye_bucharest_rain, us_medicwest_intersection, still_largo_police_overpass,
   lowq_russia_03, trap_polish_police_lights_off).

## Working agreements with Wiktor
- After every change give copy-paste commands to review it visually (x-ray player, arrow keys).
- Don't overwrite Kacper's work: merge his `backend` into `ai`, never push over `backend`.
- Explain logic in plain words before big redesigns; Wiktor reviews the logic.
