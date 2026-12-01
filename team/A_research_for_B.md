# For Kacper (B) and his Claude: precision research, results, plan, how we work together

Written by A (Wiktor + Claude), 2026-12-01 evening, branch `ai-wip`. Read this, then
`team/A_precision_plan.md` (the short design) and `team/A_handoff.md` (pipeline state).

## TL;DR
- The detector "marks almost everything": ~1/3 of all non-emergency time has an alert.
- Our old scores were too kind. D's labels say WHEN an emergency vehicle flashes, not WHICH
  vehicle, so an alert on the car next to the ambulance counted as correct. With honest
  per-vehicle truth, precision is **0.22, not 0.31** (F1 0.336).
- With honest labels we finally see what separates real beacons from junk: **real beacons are
  big and keep flashing for seconds; false ones are small and come in short bursts.**
- Colour/brightness threshold tuning does NOT help (measured): it kills real vehicles as fast
  as false ones. Stop tuning colours.
- Plan: evidence counter per vehicle (simulated F1 0.34 -> 0.42, false alarms almost halved),
  then bonnet boxes, track continuity, traffic-light zones, then a ready-made ImageNet classifier.
- Your laptop runs logic `ff378bd`, older than everything here. Please merge `ai-wip`.

## 1. Honest measuring (new)
- `data/vehicle_truth.json`: in 119 frames sampled inside D's events (tune clips) the real
  emergency vehicle is marked (boxes, original pixels). `status: ok` = every other vehicle is
  NOT the emergency vehicle; `unsure` = only listed boxes are known.
- `python ai/tools/truth_score.py <run folder> [<run folder> ...]` prints, side by side:
  caught (alert on the real vehicle), wrong car, false alarm s/h outside events, precision, F1.
  Matches runs by box overlap, so it works for any logic version and for your DL Streamer runs
  (`results/dlstreamer/` once they cover tune clips).
- Your `review.py` marks are the same idea, scaled up. **Proposal:** truth_score also reads the
  review marks (A writes that reader; tell us where marks are saved/pushed). Every clip C or D
  reviews then makes the score more honest automatically.
- Excluded from scoring (data/excluded_clips.txt): `us_minneapolis_code3`, `us_chp_highway_pullover`,
  `pl_policja_nieoznakowane_bmw`: clips.md says ALERT but the label files say no event. D rechecks.

## 2. What the false alarms actually are
Contact sheets of the 36 worst false-alert vehicles (ON frame | OFF frame, green = vehicle box,
yellow = analysed region, cyan = "lightbar"): `team/research/false_alerts_1.jpg` ... `_4.jpg`.
Almost none is a flashing lamp:
- tiny 1-2 cell glints on car edges, windows, mirrors, silver bodywork;
- background in the band above the roof: green traffic lights (read as "blue"), red traffic
  lights, bus LED destination signs, billboards, street lamps;
- coloured surfaces: blue cars, red pickups, a light-blue truck, blue Chinese number plates
  (matches D's jury-eye finding on day_uk: tree shadows on red paint, windscreen glare);
- the dashcam's own bonnet detected as a vehicle (box ~1900 px wide) -> whole scene = its lamps;
- tracker ID switches: the ambulance's track ID jumps to the neighbouring van, which inherits
  the flashing state.
Also: in event clips, cars around the ambulance light up from its beacons and get alerted
(night_ambulance_trafficjam: the car behind us, plate 747-21-901, is alerted for seconds).

## 3. Numbers (tune clips, Mac 640 FP16 + ev_v6, commit 27ea49a, `outputs/feat`)
Old window-based scoring: precision 0.31, recall 0.59, F1 0.41, 1118 s false alarm per hour.

Per alerted vehicle, honest labels (18 real-EV tracks vs 428 others), weighted AUC (0.5 = useless):
| feature | real EV | false | AUC |
|---|---|---|---|
| longest continuous alert | 4.4 s | 1.1 s | **0.88** |
| share of its life alerted | 69% | 27% | 0.83 |
| lamp area (share of analysed region) | 0.17 | 0.08 | 0.80 |
| lightbar width / box width | 0.53 | 0.21 | 0.77 |
| red-only alert frames | 1% | 23% | 0.34 (inverse 0.66) |
| ev_v6 "lights on" | 0.52 | 0.06 | 0.60 |
| ev_v6 recognised the type | 53% | 43% | 0.55 (nearly useless) |
| flash frequency | 2.8 Hz | 2.7 Hz | 0.53 (useless) |
With the OLD labels none of these separated (best 0.66): every earlier "trick didn't work"
conclusion was blinded by mixed labels.

Measured experiments (`python ai/tools/truth_score.py outputs/feat outputs/exp_*`):
| run | caught | wrong car | false alarm/h | precision | F1 |
|---|---|---|---|---|---|
| baseline (feat) | 67% | 27% | 1118 s | 0.22 | 0.336 |
| v_min 200 + s_min 110 + night cap + roof band 0.08 | 45% | 23% | 799 s | 0.26 | 0.326 |
| v_min 200 + s_min 110 only ("emitter") | 43% | 22% | 762 s | 0.27 | 0.332 |
| night multiplier cap only (floor 0.4) | 67% | 27% | 1114 s | 0.23 | 0.337 |
| roof band 0.08 only (was 0.25) | 64% | 25% | 1120 s | 0.23 | 0.342 |
Traps barely move with colour thresholds (brakelights 29 s, billboards 35 s, hazards 14 s).

Simulated on the baseline outputs (suppressing alerts afterwards, scripts in `team/research/`):
| rule | caught | wrong car | false alarm/h | precision | F1 |
|---|---|---|---|---|---|
| alert only after 1.5 s continuous (resets on gaps) | 22% | 13% | 79 s | 0.55 | 0.31 |
| lamp area >= 0.08 per frame | 37% | 28% | 555 s | 0.27 | 0.31 |
| ignore red-only | 57% | 21% | 726 s | 0.28 | 0.37 |
| **evidence counter: alert at 0.8 s, drain 0.5/s, big lamp x1.5, small x0.5, red-only x0.5** | 58% | 17% | 631 s | 0.33 | **0.42** |
| same + ignore bonnet boxes | 58% | 17% | 605 s | 0.34 | 0.43 |
Hard per-frame cut-offs lose real vehicles because detection on them drops out briefly and
at ID switches; a counter that drains slowly survives the gaps.

Other checks: keyframes every ~5 s (not a compression rhythm); night global-brightness
normalisation multiplies colour up to 6.7x (but capping it didn't help in the bundle).

## 4. Plan (A's lane: ai/evd + config). Each step: measured, kept only if honest F1 rises
1. Evidence counter per vehicle in fusion (certainty bar = counter level, nice for the demo).
2. Ignore bonnet / frame-wide boxes.
3. Track continuity: a jump to another vehicle resets its evidence; a new ID on the same
   vehicle inherits it.
4. Traffic-light zones from the detector's own COCO class 9, same inference, no cost.
5. "Stands out from the scene's flicker" test (CFAR, radar idea).
6. Ready-made ImageNet classifier (YOLO11n-cls, one ~6 MB download, no training) on suspected
   vehicles: ambulance / fire engine / police van -> easier; school bus / snowplow / tow truck /
   cab -> block. Likely the step that stops ordinary cars from qualifying at all.
Honest ceiling of rules on today's flash detector looks like F1 ~0.43; step 6 is the next lever.

## 5. Asks for B (your lane, your call)
1. Merge `origin/ai-wip` into `backend` (keep all your backend files; `ai/` + `config/` from ai-wip).
2. `pipeline.sh`: take the detector model from config (default is 960 INT8 now), not a hardcoded
   yolo11n 640; consider gvadetect `inference-interval=2` (the bridge only uses every 2nd frame
   while idle, so the iGPU does double work today).
3. Tell A where review marks land (path in git or Nextcloud) so truth_score can read them.
4. Review on tune clips first (they drive tuning); test clips stay locked, as you already did.

## 6. How we avoid chaos
- One owner per folder: A = `ai/`, `config/`; B = `backend/`, `run.sh`. Need a change in the
  other lane? Write it in PLAN.md / message; the owner makes it.
- Merge direction: B merges `ai-wip` into `backend`. A merges `backend` into `ai-wip` only at
  agreed syncs. Never force-push, never edit the other lane's files inside a merge.
- New behaviour = new config keys with safe defaults. Overlay test switches stay in `EVD_OVERLAY`.
- Every result names its logic commit (your results already say "logic ff378bd"; run_clips
  --publish records it). Review marks store boxes, so they stay valid across versions; only
  scores go stale.
- A pushes only kept improvements (one DECISIONS.md line each). Experiments stay in outputs/.
- PLAN.md / DECISIONS.md: append lines only, never rewrite others' lines.

## 7. Reproduce
```
source .venv/bin/activate
python ai/tools/truth_score.py outputs/feat                  # needs a run_clips output folder
python ai/tools/run_clips.py --out outputs/feat --config config/mac.yaml   # Mac; Intel: drop --config
python ai/tools/xray.py data/clips/fisheye_ny_ems.mp4 --start 9 --config config/mac.yaml
```
Analysis scripts used above: `team/research/*.py` (fp_breakdown, track_features, honest_auc,
simulate, simulate2). They expect `outputs/feat` and the scratch paths in their arguments.

## 8. Update 2026-12-01 late: A1 + A3 measured on all 21 tune clips (branch ai-drift)
`replay_sweep.py` (same boxes, no ev_v6 model, so numbers are lower than a full run; compare rows):
| variant | caught | wrong car | false alarm/h | precision | F1 |
|---|---|---|---|---|---|
| base | 68% | 32% | 1578 s | 0.19 | 0.298 |
| stab (flash.stabilize) | 63% | 33% | 1539 s | 0.19 | 0.291 |
| counter, on 0.8 s | 60% | 28% | 1175 s | 0.23 | 0.336 |
| counter, on 0.5 s | 64% | 29% | 1375 s | 0.22 | 0.328 |
| counter 0.5 s + stab | 65% | 27% | 1341 s | 0.23 | **0.342** |
| counter 0.8 s + stab | 62% | 29% | 1085 s | 0.25 | 0.353 (caught -6: over the limit) |
- Stabilisation alone helped on 3 clips (F1 0.391 -> 0.433) but not on all 21 (0.298 -> 0.291);
  together with the counter it adds about +0.015. B3 decides with the full table.
- The live counter matches the simulation exactly once a vehicle that loses shared lamps to an
  overlapping one KEEPS its evidence (resetting it dropped caught to 43%).
- Defaults stay off (`fusion.evidence_counter: false`, `flash.stabilize: false`); evidence_on_s = 0.5.
