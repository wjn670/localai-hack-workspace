# STORY: what wins (read by everyone)

Judging is by people, by eye, in a few minutes. A working project gets us in the race; the story and
how obviously smart the output looks wins it. Build everything so the jury *sees* the system think.

## The one line
**"A parked ambulance is not an emergency. A flashing one is. The difference is in time, not in a
picture."** Every other team runs a detector on single frames. We read the **pulse** of the lights.
Working product name (D decides): *Pulse*.

## Six things that make it feel unique and valuable
1. **The pulse, not the picture.** Our own temporal algorithm is the hero; YOLO is just "where to look".
2. **Certainty you can watch.** Each vehicle goes SUSPECT -> CONFIRMED with a certainty bar and the
   measured flash frequency (e.g. "4.1 Hz blue/red"). No popping boxes: decisions grow and hold.
3. **Detection becomes a decision.** Motion per vehicle: *approaching* (turn the lights green),
   *stationary* (lights on at an accident: warn drivers, don't change the city's lights),
   *receding* (back to normal). This is what a traffic system actually needs.
4. **Explains every decision.** The required JSON stays exact; our debug JSON and the viewer show why:
   frequency, colours, state, motion, which path found it.
5. **"We tried to break it."** A trap gallery: billboard, turn signal, brake lights, traffic lights,
   ambulance with lights off -> no alert. Far away at night -> alert after X s. Real numbers.
6. **Heterogeneous edge AI.** Decode + detector on iGPU, classifier on NPU, our logic on CPU, live FPS.
   No cloud, no cost per camera, no video leaves the device: privacy by design.

## Pitch arc (D leads, ~3-5 min)
1. **Story (30 s):** an ambulance stuck at a red light; seconds lost per intersection (real sourced
   figures only, never invented).
2. **Insight (30 s):** the pulse, not the picture.
3. **Live demo (90 s):** the jury video or our clip on the Intel laptop; point at state, certainty,
   lightbar box, motion, FPS.
4. **Proof (60 s):** trap gallery + F1 / FPR / TTAL on clips we never tuned on + FPS table per device.
5. **Vision (30 s):** every intersection, existing cameras, no cloud, no cost, privacy.
Pre-empt questions: no audio? (vision only, audio just adds). Night? (flash-first path). Unknown FPS?
(real timestamps). Different countries? (red, blue, white).

## Rules
- Only real numbers, from `eval/score.py` on the **test** split. Say how many clips.
- Always a recorded backup video. Never demo something that hasn't run that day.
- Every visible change -> one line in PITCH_NOTES.md.
