# RFC for A (Wiktor): Dashcam EV Dataset Auto-Labeled by Multimodal Teacher (Variant B)

From C -> A. Per SPEC.md §6 (*"Training may use cloud/Colab; inference never does"*, *"auto-labelled then corrected"*), C can generate a clean, **100% real-dashcam** training set from our `tune` + `label-pool` + `round3` clips (**0 clips from locked `test`**) to replace the toy-heavy Roboflow `ev_v6` set (`AUC 0.55`).

## How C Generates High-Precision Labels (No Pixel Guessing)
1. Local COCO YOLO (`yolo11n` 960) + tracker provides exact pixel `box_2d` (and candidate `lightbar_box_2d`) across frames.
2. For each tracked vehicle, C's script builds a **temporal contact sheet** (`4-6` consecutive crops spaced `~0.12 s` apart + zoomed roof/grille strip) so active strobes visibly alternate/pulse across frames while static paint, brake lights, and tree-shadow glints are obvious.
3. Multimodal inspection labels each `(clip, track_id, frame_span)` with human spot-check by C on low-confidence edge cases.
4. Train/val split is **grouped strictly by clip** (zero same-clip frame leakage; locked `test` split never touched).

## Two Export Formats From One Pass (Pick 1 or Both)
- **Format B1 — Ultralytics YOLO Detection (`ev_v7`, zero-code drop-in for `ev_v6.xml` on NPU):**
  Full dashcam frames (`images/{train,val}/*.jpg`, `labels/{train,val}/*.txt`) with exact `box_2d` + classes matching `ai/evd/pipeline.py` (`label.endswith("_on")` / `_family()`):
  - `ambulance_on`, `ambulance_off`, `firetruck_on`, `firetruck_off`, `police_on`, `police_off`
  - Hard-negative frames (red pickups, blue vans, school buses, amber tow/work trucks, brake-light traffic, billboards) included as **empty-label background images** (or explicit negative classes if you prefer) so NPU `type_model` stops false-typing civilian cars.
- **Format B2 — Crop Classifier / Sequence Set (for `yolo11n-cls` INT8 on NPU, `vehicle_look.py`, or `lamp_look.py`):**
  `224x224` vehicle crops (`+10%` margin) + `24x16x16` lamp stacks grouped into:
  `ev_marked_on`, `ev_unmarked_on`, `ev_lights_off`, `amber_work_truck`, `school_bus`, `civilian_reflection`, `civilian_brake_tail`.

## 3 Quick Questions for A (reply in `DECISIONS.md` or chat)
1. **Target model:** Do you want **B1** (full-frame YOLO `ev_v7` to replace `ev_v6` on NPU), **B2** (crop classifier / `vehicle_look` + `lamp_look`), or **both** exported from the same manifest?
2. **Classes:** Keep `ambulance_{on,off}`, `firetruck_{on,off}`, `police_{on,off}` + civilian hard-negatives as background, or add explicit `amber_work` / `lightbar_on` classes?
3. **Delivery:** Tarball on Nextcloud `/datasets/ev_dashcam_v1.tar.gz` + manifest JSONL in git OK?
