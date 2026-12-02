# PLAN

Status: todo / doing / done / cut. Tasks of 15-60 min, each with a "done when" check.
Agents update the status at the end of every task. Contract: SPEC.md. Roles and context: `team/`.
Hours are from the start of the hackathon (assumes ~24 h; adjust when we know the deadline).

## Team
| Who | Role | Machine | Brief |
|---|---|---|---|
| A (Wiktor) | AI: detector, flash analysis, fusion | Mac | `team/A_ai.md` |
| B (Kacper) | App lead: pipeline, DL Streamer, Intel laptop, merges + jury repo | Windows + Intel laptop | `team/B_app.md` |
| C | Data tools, eval, demo viewer | Mac, Gemini/Antigravity | `team/C_frontend.md` |
| D | Clips, labels, "jury eye", pitch | Gemini/Antigravity, no code | `team/D_pitch.md` |
Story and psychology for everyone: `team/STORY.md`.

## Rhythm
- Sync every ~2 h: B merges lanes into main, runs `./run.sh` on a test clip, publishes to the jury repo;
  A (`run_clips.py --video`) and B upload annotated `outputs/<clip>.mp4` (+ `.jsonl` / `.debug.jsonl`) to the shared Nextcloud `/outputs/` folder (via WebDAV using `EVD_CLIPS_SHARE`, same as `try.sh`); D reviews them by eye and writes findings here.
- After each merge: 15 min Intel-laptop slot for A (FPS per device).
- Feature freeze at **H-4**, demo freeze at **H-2** (`git tag demo`, backup video recorded).
- Sleep in shifts: C/D keep labeling and checking while A or B rests.
- Model use: backbone by Fable/Opus once; routine tasks Sonnet; hard bugs Opus/Fable.

## Gate 0: start (H0-H3), everyone in parallel
| # | Task | Who | Status | Done when |
|---|---|---|---|---|
| 0.1 | Backbone: `ai/evd`, `backend/app`, `run_dev.py`, config, naive flash, spec+debug JSONL, overlay | A (Fable) | done | `python backend/run_dev.py clip.mp4` writes H.264 MP4 + 2 JSONL files with line count = frame count |
| 0.2 | DL Streamer env on the Intel laptop (or WSL2 Docker first), check `gst-inspect-1.0 gvadetect gvapython` | B | done | a sample DL Streamer pipeline runs on CPU and GPU |
| 0.3 | Mock outputs (`frontend/mock/`) + labeling tool | C | done | D can label a clip and save CSV rows |
| 0.4 | 15-20 clips in Drive, listed in `data/clips.md` with expected result | D | done (36 H.264 MP4 clips in Nextcloud `/clips/` + listed in `data/clips.md`: 24 tune / 12 test) | list includes day, night, far, fisheye, blue-only, red/white, all traps |
| 0.5 | Answer the open questions below | B | todo | all checked |

## Gate 1: MVP end-to-end on the Intel laptop (H3-H8), TOP PRIORITY
| # | Task | Who | Status | Done when |
|---|---|---|---|---|
| 1.1 | YOLO through OpenVINO on iGPU (COCO vehicles first), boxes in original pixels | A | todo | boxes correct on a fisheye frame |
| 1.2 | Flash analysis v1 per track + `lightbar_box_2d` + hysteresis | A | todo | alerts on a flashing clip, not on a turn-signal clip |
| 1.3 | DL Streamer pipeline calling `ai/evd` via `gvapython`, FPS overlay, H.264 out | B | doing (runs on GPU ~110-130 FPS; alerts close to run_dev on 2 clips, not identical; testing more clips with backend/dlstreamer/try.sh) | same JSONL as `run_dev.py` on one clip |
| 1.4 | `./run.sh <mp4>` on the Intel laptop, never crashes on a bad frame | B | doing (run.sh = DL Streamer in our container, any video/output folder, falls back to OpenCV; to run on 3 clips) | runs on 3 different clips |
| 1.5 | Labels for all clips, tune/test split | D | done (38 clips in `data/labels.csv` + `data/labels/<clip>.json`: 26 tune / 12 locked test) | `data/labels.csv` complete |
| 1.6 | `eval/score.py`: F1, FPR, TTAL per clip and total, tune vs test | C | done | prints a table for 3 clips (CLI + static app eval/app/index.html) |
| 1.7 | Demo viewer v1: video + JSON timeline + alert bar | C | done (`frontend/viewer/index.html` + `serve.py`: GlowAI branding, `#F04826` accent, Turret Road telemetry, Neuton `◌Emergency active`, multi-box + pulse sparkline) | plays a mock and a real output |

## Gate 2: quality + innovation (H8-H16)
| # | Task | Who | Status | Done when |
|---|---|---|---|---|
| 2.1 | Fine-tuned detector / B2 crop+lamp classifier (`ev_dashcam_v1`), INT8 | A (+ C data) | doing — **C's B2 dataset ready for A:** Nextcloud `/datasets/ev_dashcam_v1_crops.tar.gz` + `ev_dashcam_v1_lamps.tar.gz` + `eval/ev_dashcam_v1_manifest.jsonl` (8,095 crops + 7,045 lamp stacks, 46 clips: 36 train / 10 val, 0 test; C spot-checking >=10% teacher labels via `eval/spotcheck_v1.html`) | better precision/F1 in eval |
| 2.2 | Flash-first path (pulse map) + fusion | A | todo | night clip alerts earlier than with path 1 only |
| 2.3 | States SUSPECT/CONFIRMED/HOLD, certainty bar, motion approaching/stationary/receding | A | todo | visible in overlay and debug JSONL |
| 2.4 | Tune thresholds on the tune split only | A + C | todo | before/after table in PITCH_NOTES |
| 2.5 | Speed: VA-API decode, detect every N frames, async, NPU classifier | B | todo | FPS table CPU / iGPU / NPU |
| 2.6 | Overlay v2: state labels, certainty bar, pulse sparkline, FPS + devices | B (C designs) | todo | D understands it without explanation |
| 2.7 | Viewer v2: pulse chart per vehicle, trap gallery mode | C | todo | gallery shows ≥4 traps |
| 2.9 | Vehicle lock, B side (team/LOCK_PLAN.md): "LOCKED" in the overlay, `check.sh <settings.yaml>` third run judged against today's after, merge `ai-lock` + `backend-lock` | B | doing (merged on `lock`; lock measured, stays off; CLIP gate + lock simulation for the Intel laptop) | Intel check with lock_on.yaml: BETTER, FPS -1 at most |
| 2.8 | Vehicle lock (A1-A4, team/LOCK_PLAN.md): code + tests on ai-lock, measured, stays off | A | done, off (replay: no variant passes the rule) | check_marks better than main |
| 2.8 | Jury-eye review after every sync | D | doing (reviewing Nextcloud `/outputs/`) | findings listed below |

## Gate 3: polish + extras (H16-H20), then feature freeze at H-4
| # | Task | Who | Status | Done when |
|---|---|---|---|---|
| 3.1 | "Stopped while we drive": compare with background motion | A | todo | parked-with-lights clip says stationary |
| 3.2 | Optional siren audio score (only adds confidence) | A or B | todo | no change when the clip has no audio |
| 3.3 | Synthetic test clips: paste a pulsing lightbar on vehicles | A or C | todo | 3 synthetic clips in eval |
| 3.4 | Results page with final numbers on the **test** split | C | todo | numbers match `eval/score.py` |
| 3.5 | Clean jury repo README, run instructions, architecture image | B | todo | a stranger runs it from the README |

## Gate 4: demo (H20-H24)
| # | Task | Who | Status | Done when |
|---|---|---|---|---|
| 4.1 | Backup demo video recorded, slides final | D + C | todo | file on 2 laptops + Drive |
| 4.2 | Two full rehearsals with the live run | all | todo | under time, everyone knows their part |

## Jury-eye findings (D adds; owner fixes)
| Time | Clip @ second | What went wrong | Lane | Status |
|---|---|---|---|---|
| 17:02 | `day_uk_ambulance_overtake` @ 0:03, 0:05, 0:07, 0:09+ | Constant false alarms on almost every normal passing car before the ambulance ever appears (dappled tree shadows on red paint & sky-blue windshield glare crossing `v_min=140` -> fake `100% dark between, 2-6 Hz blue/red`; tested on logic `ff378bd` without `ev_v6`) | ai | todo |

## Open questions
- [ ] Deadline / exact duration:
- [x] DL Streamer preinstalled on the Intel laptop? No. Runs from Docker image intel/dlstreamer:2026.2.0-ubuntu24 (`backend/dlstreamer/install.sh`).
- [x] Python version on the laptop; can we pip install / use Docker? Host: Ubuntu 26.04, Python 3.14.4; Docker works (sudo). Container: Python 3.12.3.
- [ ] Internet during the event (datasets, models)?
- [ ] Any sample video from the organisers? Its FPS / resolution?
- [ ] One Intel laptop for the team, or more?
