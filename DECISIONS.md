# DECISIONS

One line each, newest at the bottom: `HH:MM  lane  decision. why.`

10:01  A  Sync test: if you see this line in your Claude's team-sync report, hooks work. Reply by adding your own test line below.
10:03  B  Sync test reply: B saw the line from A in team-sync, hooks work.
11:01  B  Draft plan for emergency vehicle detection added to SPEC/PLAN; lanes unchanged for now. Open for team edits.
12:30  A  Approach C agreed: vehicle-first (YOLO + tracker + per-track flash analysis) in Gate 1, flash-first pulse map in Gate 2, fused per track. Night/far vehicles need the second path; innovation story.
12:30  A  Roles: A Wiktor (AI, Mac), B Kacper (app + DL Streamer + Intel laptop, Windows), C data tools/eval/viewer (Mac, Gemini), D clips/labels/jury eye/pitch. Briefs in team/.
12:30  A  Detector trained on images (Roboflow + our clip frames); flash logic designed and tuned, not trained. Clips split tune/test; pitch numbers only from test.
12:30  A  Outputs: H.264 MP4 + exact spec JSONL + debug JSONL. Videos never in git (Drive).
12:30  A  Backbone built once by Fable on main; routine tasks Sonnet, hard problems Opus/Fable.
12:55  D  First 18 clips listed in data/clips.md (12 tune, 6 test), URLs found by agent, expected results to be confirmed by eye. Videos go to Drive only.
13:40  A  Backbone on main: ai/evd (detector, tracker, flash, fusion, motion, pipeline), backend/app (video I/O, overlay, JSON), run_dev.py, DL Streamer draft, 17 tests.
13:40  A  Flash = light above each grid cell's own steady level, counted on/off at 2-13 Hz. Steady paint, brake lights, jitter on coloured bodies don't count. Turn signals: amber + <2 Hz.
13:40  A  Synthetic clips (ai/tools/make_synthetic.py) with known answer + replayed boxes = tests without data. Real clips still needed for tuning.
13:40  A  OpenVINO yolo11n model committed (5 MB) so B and C can run without installing torch. Tagged model_type yolo_v11 for gvadetect.
13:44  D  Expanded data/clips.md to 24 verified clips (16 tune, 8 test) covering all required traps (hazards, amber beacons, night billboards, traffic lights, brake lights, lights-off) + fire engine + stationary ambulance.
14:30  B  Intel laptop is Ubuntu 26.04 + Python 3.14.4 with GPU/NPU drivers; install DL Streamer from Intel apt repos (backend/dlstreamer/install.sh), Docker image as fallback.
14:45  B  Intel apt repo for DL Streamer on Ubuntu 26 returns 403: use the Docker image intel/dlstreamer:2026.2.0-ubuntu24 (final release, not an rc).
14:50  B  Clips for testing come from the team share into data/clips/ (same folder as A's run_clips.py); share link kept in .env, not in git. try.sh = pick clip, run both runners, compare with data/clips.md.
15:40  B  Merged ai into backend before main so the Intel laptop tests A's newest logic; overlay switches (EVD_OVERLAY) for testing reuse A's suspect_min_certainty.
16:04  D  Task 1.5 done: ground-truth labels for all 38 clips (26 tune, 12 locked test) in data/labels.csv, data/labels.json, and data/labels/<clip>.json + .csv with exact MP4 frame indices.
16:17  D  Output videos convention: whenever A or B tests/benchmarks a model on clips, render annotated MP4s (`run_clips.py --video` / `./run.sh`) into local `outputs/` and upload `<clip>.mp4` + `.jsonl` + `.debug.jsonl` to Nextcloud `/outputs/` (WebDAV `/public.php/webdav/outputs/` via `EVD_CLIPS_SHARE`) so D and C always have the latest outputs for jury-eye review.
 20:45  A  Labelling app: 21 new YouTube dashcam clips (13 emergency, 8 traps) added for C and D. Videos in share clips/, detector results at logic 27ea49a on branch label-pool (results/label_pool/, sources in SOURCES.md). uk_red_light_emergency + us_preemption_traffic_signal uploaded to the share too. Not in labels.csv/clips.md yet (D).
16:20  B  run.sh runs DL Streamer by default (the jury path) and falls back to the OpenCV runner if it fails, so there is always an output. try.sh tests DL Streamer only by default (A/B parity already shown) and checks runs against D's labels.
16:40  B  DL Streamer test results (<clip>.jsonl + .debug.jsonl) are committed to results/dlstreamer/ by try.sh, so C scores them: python3 eval/score.py --outputs results/dlstreamer. Not published to the jury repo.
17:00  B  DL Streamer uploads go to the share's /outputs/dlstreamer/ (A's Mac runs use /outputs/ with the same clip names and would overwrite them). Git: results/dlstreamer/ (B) next to results/latest/ (A).
17:45  B  try.sh opens a review page after each clip (backend/dlstreamer/review.py): mark each alert real/false + why, and missed vehicles. Marks with per-frame boxes go to results/feedback/<clip>__<logic>.json: per-vehicle training data for A.
18:05  B  C and D mark alerts on their own laptops: python backend/label.py C|D (team/C_D_labeling.md), on A's saved results f404bd0, fixed split of the tune clips, marks pushed to results/feedback/.
16:04  D  Task 1.5 done: ground-truth labels for all 38 clips (26 tune, 12 locked test) in data/labels.csv, data/labels.json, and data/labels/<clip>.json + .csv with exact MP4 frame indices.
17:40  A  Excluded us_chp_highway_pullover + pl_policja_nieoznakowane_bmw from scoring: clips.md says ALERT, label files say no event (D please recheck). Honest scoring added: data/vehicle_truth.json marks the real emergency vehicle in 119 event frames; ai/tools/truth_score.py counts an alert only if it is on that vehicle. Baseline honest precision 0.22 (not 0.31), F1 0.336.
17:55  A  Research for B committed: team/A_research_for_B.md (honest numbers, what false alarms are, plan, lane rules, asks for B). Colour-threshold tuning measured useless; next is an evidence counter per vehicle.
19:40  B  Branch ai-drift (for A to merge): ai/evd/stabilize.py estimate_shift (box wobble on the vehicle body, lights masked; >1 grid cell in 11-20% of frames, 2-3% after correction, ~0.26 ms per vehicle), ai/tools/replay_sweep.py (A/B of settings on the same video + boxes, no detector), ai/tools/measure_wobble.py. Tighter max_lamp_drift alone does not help (0.6->0.15: false alarm -4%, caught -12 pts).
