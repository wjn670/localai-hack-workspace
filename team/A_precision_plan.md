# Precision plan (lane A, 2026-12-01): stop alerting on ordinary cars, no new datasets

## Why
The detector "marks almost everything": on the tune clips about a third of all non-emergency
time has an alert. Wiktor chose: honest measuring first, then physical filters, no new training data.

## What we learned (evidence, not guesses)
- D's labels say WHEN, not WHICH vehicle. `data/vehicle_truth.json` now marks the real
  emergency vehicle in 119 sampled event frames; `python ai/tools/truth_score.py <runs>` scores
  "alert on the right vehicle". Baseline (commit 27ea49a, Mac 640): caught 67%, wrong car 27%,
  false alarm 1118 s/h, precision 0.22 (not 0.31), F1 0.336.
- With honest labels, features DO separate real from false (they did not with the old labels):
  longest continuous alert 4.4 s vs 1.1 s, lamp area 0.17 vs 0.08, lightbar width 0.53 vs 0.21
  of the box, red-only 1% vs 23% of alert frames.
- Crops of the worst false alerts: tiny glints (edges, windows, mirrors), background above the
  roof (traffic lights, bus LED signs, billboards), blue/red car bodies, blue number plates, the
  dashcam's own bonnet boxed as a vehicle, track IDs jumping to a neighbour.
- The emergency-vehicle model (ev_v6) barely helps (typed 53% of real vs 43% of false tracks).

## Goals / non-goals / anti-goals
- Goal: false alarms down a lot, honest F1 up, real vehicles still caught.
- Non-goals: new datasets or training; JSON contract changes; DL Streamer changes (Kacper merges after).
- Anti-goals: losing the emergency vehicle in demo clips; alert later than ~1 s after the lights
  are clearly visible; flicker on screen; slower than real time.

## Approach (chosen: honest truth + physical filters)
Each change behind a config switch, measured alone with truth_score + run_clips, kept only if
honest F1 rises and "caught" drops by at most 5 points. Then x-ray by eye on 4 clips.

1. Evidence counter per vehicle (fusion): fills 1 s per second while its lamps flash, weighted
   (lamp area >= 0.1 x1.5, smaller x0.5, red-only x0.5), drains 0.5 s per second; alert at 0.8 s,
   keep until it falls below 0.1 s. Simulated on the baseline: F1 0.336 -> 0.42, false alarm
   1118 -> 631 s/h, caught 67% -> 58%, wrong car 27% -> 17%. Costs ~0.5 s of alert delay.
2. Colour/brightness (config only) MEASURED AND DROPPED as a bundle: v_min 200 + s_min 110 +
   night multiplier cap (floor 0.4) + roof band 0.08 together: false alarm 1118 -> 799 s/h but
   caught 67% -> 45%, F1 0.336 -> 0.326 (with the counter on top: 0.37, worse than counter alone).
   The trap clips barely changed. Single-switch runs (exp_emitter, exp_nightcap, exp_roofband)
   decide whether any one is worth keeping alone; emitter alone: caught 43%, F1 0.332 (no).
3. Bonnet boxes ignored: box in the bottom 45% touching the bottom and wider than half the frame,
   or wider than 85% of the frame (simulated: small extra gain).
4. Track continuity: a track that re-matched by centre distance (a jump) starts its flash history
   and evidence from zero, so a neighbour never inherits the ambulance's state; but a new track
   that overlaps a lost track's last box well takes over its evidence (the counter loses most
   real detections at ID switches of far, flickering vehicles).
5. Traffic-light zones: keep COCO class 9 (traffic light) boxes from the same detector run;
   flashing cells inside them (20% margin) are ignored.
6. Stand-out test: a vehicle's flash strength must clearly exceed the scene's background flicker
   (median of the other analysed vehicles over the last 2 s); busy night streets raise the bar.

Order: 1 (biggest measured gain), 3, 4, 5, 6. Stop when out of time; each step is a finished state.
Honest ceiling seen so far with rules on today's flash detector: F1 ~0.43. The next lever beyond
that is a ready-made ImageNet classifier on suspected vehicles (ambulance / fire engine / police
van vs school bus, snowplow, tow truck, cab), which needs one model download.

## Left to the builder
Exact thresholds for 1, 5, 6 (pick from tune clips with truth_score); naming of config keys;
overlay text for the counter (e.g. certainty bar = counter level).
