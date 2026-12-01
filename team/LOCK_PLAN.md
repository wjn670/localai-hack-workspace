# Vehicle lock: plan and contract (A + B, 2026-12-02)

Goal: no alerts on ordinary cars, while a real emergency vehicle stays alerted through short gaps.
A vehicle that flashed like a beacon for long enough gets LOCKED: it stays alerted for a while even
without fresh evidence, and the cars around it (lit up by its beacons) need much more evidence.
Everything sits behind `lock.enabled` (default false) until measured. Cost: a few numbers per vehicle.

## Behaviour (agreed with Kacper)
1. **Lock on** after long flashing: the existing evidence counter idea, but a separate lock level
   that needs `lock.on_s` of weighted evidence (default 1.5 s; real beacons flash 4.4 s on average,
   false alerts 1.1 s). Extra signals only make it faster, never block it: big lamp, alternating
   lamps, emergency-vehicle model sure of the type. Unmarked police still locks, just later.
   Never locks: a vehicle whose lamps flash in sync with a brighter vehicle (a reflection,
   `lf.synced_with` / `lf.brightest_of_synced`), a box wider than `fusion.max_box_width`.
2. **While locked and visible:** reported (CONFIRMED or HOLD) for `lock.hold_s` (default 3 s) after
   its last evidence; certainty rises while it flashes and falls slowly (`lock.certainty_down`).
   Lights clearly switched off (visible, no bright coloured light at all for `lock.dark_s`,
   default 1.0 s): unlock early, so the "lights off" trap still goes quiet.
3. **Track lost (occluded, missed):** the alert goes off at once (no alert in the air). The lock
   is kept as a ghost (last box) for `lock.ghost_s` (default 3 s). A new or re-found track that
   overlaps the ghost (`lock.ghost_iou`, or centre within `lock.ghost_center` box widths) takes the
   lock over and is reported again at once. A ghost touching the frame edge is dropped.
4. **Other vehicles while a lock exists:**
   - near the locked one (centre within `lock.near_widths` box widths) AND in sync with it
     (lamp signal correlation > `lock.sync_corr`): evidence weight divided by `lock.near_synced_div` (3);
   - near, own rhythm (second ambulance in a convoy): `lock.near_div` (default 1 = normal);
   - far: `lock.far_div` (default 1 = normal).
5. **Display:** normal red alert plus "LOCKED" in the label; certainty bar as today.

## Contract (both sides code against this; do not change without telling the other)
`ai/evd/types.py`, VehicleResult (A adds):
```python
locked: bool = False      # this vehicle holds a lock (alerted even without fresh evidence)
lock_left_s: float = 0.0  # seconds until the lock expires without new evidence (0 when not locked)
```
Debug JSONL, per vehicle (A adds to `_debug_vehicle`): `"locked": bool, "lock_left_s": float (2 dp)`.
Spec JSONL: unchanged. A locked vehicle is simply in `vehicles` (emergency_active true).
States: unchanged (NONE / SUSPECT / CONFIRMED / HOLD). A locked vehicle without fresh evidence is HOLD.
Overlay (B) reads `getattr(v, "locked", False)`, so either side can merge first.

`config/default.yaml` (A adds, new top-level section; keys may be renamed by A, then tell B):
```yaml
lock:
  enabled: false
  on_s: 1.5
  hold_s: 3.0
  dark_s: 1.0
  certainty_down: 0.05
  ghost_s: 3.0
  ghost_iou: 0.3
  ghost_center: 0.6
  big_lamp_weight: 1.5
  alternating_weight: 1.5
  typed_weight: 1.5
  sync_corr: 0.8
  near_widths: 1.5
  near_synced_div: 3.0
  near_div: 1.0
  far_div: 1.0
```

## Who does what
| # | Task | Who | Files |
|---|---|---|---|
| A1 | `ai/evd/lock.py` (LockManager: lock levels, ghosts, penalties) + contract fields + config | A | `ai/`, `config/` |
| A2 | Hook into `Pipeline.process_frame` after the evidence counter | A | `ai/evd/pipeline.py` |
| A3 | Tests: occlusion resume, lights off, reflection never locks, two ambulances both alerted | A | `tests/test_lock.py` |
| A4 | Measure variants (replay_sweep + check_marks, then full run_clips with ev_v6) | A | `outputs/` |
| B1 | This contract, branch `lock` | B | `team/LOCK_PLAN.md` |
| B2 | Overlay: "LOCKED" in the label, test with a fake FrameResult | B | `backend/app/overlay.py`, `tests/test_overlay_lock.py` |
| B3 | Intel check with the lock on: `check.sh` takes an "after" config (`lock_on.yaml`), `before.yaml` turns the lock off | B | `backend/dlstreamer/` |
| B4 | Merge `ai-lock` + `backend-lock` into `lock`, run tests, Intel check (F1 + FPS), then main | B | |

## Branches
`lock` (from backend at b468ecb = main + newest review marks) holds this file.
A: `git fetch && git checkout -b ai-lock origin/lock`, pushes `ai-lock`.
B: `backend-lock` from `lock`. Nobody edits the other's files. B merges both into `lock`, then main.

## Acceptance (same rule as always)
`python backend/check_marks.py` against today's main on the same clips: no more real vehicles lost,
fewer false alerts, caught at most 5 points lower; `python -m pytest -q` passes; Intel FPS not lower
than 1 FPS. Report the numbers in DECISIONS.md and in the commit message.
