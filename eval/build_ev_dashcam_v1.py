#!/usr/bin/env python3
"""Build B2 dashcam dataset `ev_dashcam_v1` per A's spec (DECISIONS.md 23:55).

Outputs:
  1. `datasets/ev_dashcam_v1/` (packed into `datasets/ev_dashcam_v1.tar.gz` and uploaded to Nextcloud `/datasets/`):
       - `crops/<split>/<class>/<clip>__t<tid>__f<frame>.jpg`  (224x224 BGR JPEG, +10% box margin)
       - `lamps/<split>/<class>/<clip>__t<tid>__f<frame>.npz`  (crops: uint8 24x16x16x3 BGR, fps: float32)
       - `manifest.jsonl` + `README.md`
  2. `eval/ev_dashcam_v1_manifest.jsonl` (committed to git)
  3. `eval/spotcheck_v1.html` (self-contained HTML page for C to spot-check >=10% of `source=teacher` tracks)

Rules enforced:
  - 0 clips from the locked `test` split (hard assertion).
  - Stratified 80/20 `train` / `val` split grouped strictly by clip.
  - C/D marks in `origin/backend:results/feedback/` are ground truth (`source="human"`).
  - Multimodal teacher (`eval/teacher_labels_v1.json`) ONLY labels unmarked tracks (`source="teacher"`).
  - Classes with <50 crops are merged into their family (`ev_on`, `ev_off`, `amber_work`, `civilian`),
    keeping the fine-grained subtype in `tag`.
"""
from __future__ import annotations

import base64
import collections
import csv
import gzip
import hashlib
import json
import subprocess
import tarfile
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
DATASET_DIR = ROOT / "datasets" / "ev_dashcam_v1"
TAR_PATH = ROOT / "datasets" / "ev_dashcam_v1.tar.gz"
MANIFEST_GIT = ROOT / "eval" / "ev_dashcam_v1_manifest.jsonl"
TEACHER_JSON = ROOT / "eval" / "teacher_labels_v1.json"
SPOTCHECK_HTML = ROOT / "eval" / "spotcheck_v1.html"

CROP_SIZE = 224
MARGIN = 0.10
MIN_WIDTH = 32
LAMP_WINDOW = 24
LAMP_SIZE = 16
MIN_CLASS_EXAMPLES = 50

VERDICT_TO_TAG = {
    "emergency": "ev_marked_on",
    "turn_hazard": "amber_turn_hazard",
    "reflection": "civilian_reflection",
    "brake_tail_light": "civilian_brake_tail",
    "neighbour_light": "civilian_neighbour_light",
    "sign_streetlight": "civilian_sign_streetlight",
    "false_other": "civilian_other",
}

TAG_TO_FAMILY = {
    "ev_marked_on": "ev_on",
    "ev_unmarked_on": "ev_on",
    "ev_marked_off": "ev_off",
    "ev_unmarked_off": "ev_off",
    "amber_work_truck": "amber_work",
    "amber_turn_hazard": "amber_work",
    "school_bus": "civilian",
    "civilian_reflection": "civilian",
    "civilian_brake_tail": "civilian",
    "civilian_neighbour_light": "civilian",
    "civilian_sign_streetlight": "civilian",
    "civilian_other": "civilian",
    "civilian_car": "civilian",
}


def iou(a: List[int], b: List[int]) -> float:
    ix1, iy1 = max(a[0], b[0]), max(a[1], b[1])
    ix2, iy2 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0, ix2 - ix1) * max(0, iy2 - iy1)
    if inter <= 0:
        return 0.0
    ua = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / max(ua, 1e-6)


def load_locked_test_clips() -> set:
    test_clips = set()
    with (ROOT / "data" / "labels.csv").open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if (r.get("split") or "").strip() == "test":
                test_clips.add(r["clip"].strip())
    for p in (ROOT / "data" / "labels").glob("*.json"):
        d = json.loads(p.read_text(encoding="utf-8"))
        if d.get("split") == "test":
            test_clips.add(d["clip"])
    return test_clips


def load_active_windows() -> Dict[str, List[Tuple[float, float]]]:
    out: Dict[str, List[Tuple[float, float]]] = {}
    for p in (ROOT / "data" / "labels").glob("*.json"):
        d = json.loads(p.read_text(encoding="utf-8"))
        clip = d.get("clip")
        if not clip:
            continue
        evs = [(float(e["start_s"]), float(e["end_s"])) for e in d.get("events", []) if e.get("kind") == "active" and e.get("start_s") is not None]
        if evs:
            out[clip] = evs
    return out


def load_human_marks(scope_clips: set) -> Tuple[Dict[str, Dict[int, str]], Dict[str, List[Tuple[str, Dict[int, List[int]]]]]]:
    fb_paths = subprocess.check_output(
        ["git", "-C", str(ROOT), "ls-tree", "-r", "--name-only", "origin/backend", "results/feedback"]
    ).decode().splitlines()
    fb_27: Dict[str, Dict[int, str]] = collections.defaultdict(dict)
    fb_other: Dict[str, List[Tuple[str, Dict[int, List[int]]]]] = collections.defaultdict(list)
    for p in fb_paths:
        d = json.loads(subprocess.check_output(["git", "-C", str(ROOT), "show", f"origin/backend:{p}"]).decode())
        c = d["clip"]
        if c not in scope_clips:
            continue
        if d.get("logic") == "27ea49a":
            for m in d.get("marks", []):
                if m.get("track_id") is not None:
                    fb_27[c][int(m["track_id"])] = m["verdict"]
        else:
            for m in d.get("marks", []):
                fmap = {int(fr["frame"]): fr["box_2d"] for fr in m.get("frames", []) if fr.get("box_2d")}
                if fmap:
                    fb_other[c].append((m["verdict"], fmap))
    return fb_27, fb_other


def assign_clip_splits(clips_meta: Dict[str, str]) -> Dict[str, str]:
    """Deterministic stratified 80% train / 20% val split by clip (grouped by primary clip category)."""
    buckets: Dict[str, List[str]] = collections.defaultdict(list)
    for clip, cat in sorted(clips_meta.items()):
        # Deterministic sort using hash so alphabetical prefixes (pl_, us_, trap_) mix evenly
        buckets[cat].append(clip)
    splits: Dict[str, str] = {}
    for cat, clist in buckets.items():
        clist.sort(key=lambda c: hashlib.md5(c.encode()).hexdigest())
        n_val = max(1, round(0.20 * len(clist))) if len(clist) >= 3 else (1 if len(clist) == 2 else 0)
        for idx, c in enumerate(clist):
            splits[c] = "val" if idx < n_val else "train"
    return splits


def select_track_frames(
    clip: str,
    recs: list,
    family: str,
    active_windows: Dict[str, List[Tuple[float, float]]],
) -> List[Tuple[int, float, List[int], Optional[List[int]]]]:
    """Return sampled `(frame_idx, t, box_2d, lightbar_box_2d)` for one labeled track."""
    valid = [r for r in recs if (r[3]["box_2d"][2] - r[3]["box_2d"][0]) >= MIN_WIDTH]
    if not valid:
        return []

    if family == "ev_on":
        # Keep only frames where emergency lights are genuinely active
        alert_frames = [r[0] for r in valid if r[2]]
        wins = active_windows.get(clip)
        filtered = []
        for r in valid:
            fi, t, is_alert, v = r
            in_win = any(s - 0.15 <= t <= e + 0.15 for s, e in wins) if wins else True
            if not in_win and not is_alert:
                continue
            if is_alert or v.get("state") in ("SUSPECT", "CONFIRMED", "HOLD"):
                filtered.append(r)
            elif alert_frames and (min(alert_frames) - 6 <= fi <= max(alert_frames) + 6) and in_win:
                filtered.append(r)
        pool = filtered if filtered else [r for r in valid if r[2]]
        step, max_samples = 4, 32
    elif family in ("ev_off", "amber_work"):
        # Prefer alert/suspect hard frames + evenly spaced frames across the vehicle's pass
        step, max_samples = 4, 28
        pool = valid
    else:
        # Civilian: focus on the exact frames that fooled/challenged the flash detector
        hard = [r for r in valid if r[2] or r[3].get("state") != "NONE"]
        pool = hard if len(hard) >= 3 else valid
        step, max_samples = 5, 8

    if not pool:
        return []
    sampled = pool[::step]
    if len(sampled) > max_samples:
        idxs = np.linspace(0, len(sampled) - 1, max_samples).round().astype(int)
        sampled = [sampled[k] for k in sorted(set(idxs))]
    return [(r[0], round(r[1], 4), r[3]["box_2d"], r[3].get("lightbar_box_2d")) for r in sampled]


def main() -> int:
    test_clips = load_locked_test_clips()
    latest = {p.name[:-len(".debug.jsonl.gz")]: ("tune", p) for p in (ROOT / "results/latest/clips").glob("*.debug.jsonl.gz")}
    lpool = {p.name[:-len(".debug.jsonl.gz")]: ("label_pool", p) for p in (ROOT / "results/label_pool").glob("*.debug.jsonl.gz")}
    runs_map = {**latest, **lpool}
    overlap_test = set(runs_map) & test_clips
    assert not overlap_test, f"FATAL: locked test clips in scope: {overlap_test}"

    active_windows = load_active_windows()
    fb_27, fb_other = load_human_marks(set(runs_map))

    teacher_map: Dict[Tuple[str, int], dict] = {}
    if TEACHER_JSON.is_file():
        for entry in json.loads(TEACHER_JSON.read_text(encoding="utf-8")):
            if entry.get("tag") and entry.get("tag") != "skip":
                teacher_map[(entry["clip"], int(entry["track_id"]))] = entry

    # First pass: collect all labeled tracks & planned samples per clip
    planned_by_clip: Dict[str, List[dict]] = collections.defaultdict(list)
    clip_dominant_cat: Dict[str, str] = {}
    raw_tag_counts: collections.Counter = collections.Counter()

    for clip in sorted(runs_map):
        origin, gz_path = runs_map[clip]
        frames = [json.loads(l) for l in gzip.open(gz_path, "rt", encoding="utf-8")]
        times = [float(f["t"]) for f in frames]
        fps = 1.0 / max(float(np.median(np.diff(times))), 1e-3) if len(times) > 1 else 30.0

        tracks = collections.defaultdict(list)
        all_boxes_by_track: Dict[int, Dict[int, List[int]]] = collections.defaultdict(dict)
        for i, fr in enumerate(frames):
            h_f = fr.get("height") or 720
            w_f = fr.get("width") or 1280
            for alert_flag, grp in ((True, fr["vehicles"]), (False, fr["candidates"])):
                for v in grp:
                    b = v["box_2d"]
                    tid = int(v["track_id"])
                    all_boxes_by_track[tid][i] = b
                    bw = b[2] - b[0]
                    if bw > 0.82 * w_f or (b[3] >= 0.96 * h_f and b[1] >= 0.55 * h_f and bw > 0.5 * w_f):
                        continue
                    tracks[tid].append((i, float(fr["t"]), alert_flag, v))

        has_ev_on = has_ev_off = has_amber = False
        for tid, recs in tracks.items():
            verdict = fb_27[clip].get(tid)
            if verdict is None and fb_other[clip]:
                t_boxes = {r[0]: r[3]["box_2d"] for r in recs}
                for ov_verdict, fmap in fb_other[clip]:
                    shared = [iou(t_boxes[fi], box) for fi, box in fmap.items() if fi in t_boxes]
                    if len(shared) >= 5 and np.mean([x >= 0.5 for x in shared]) >= 0.5:
                        verdict = ov_verdict
                        break

            if verdict is not None:
                source = "human"
                tag = VERDICT_TO_TAG[verdict]
                if tag == "ev_marked_on" and "nieoznakowane" in clip:
                    tag = "ev_unmarked_on"
            elif (clip, tid) in teacher_map:
                source = "teacher"
                tag = teacher_map[(clip, tid)]["tag"]
            else:
                continue

            family = TAG_TO_FAMILY[tag]
            samples = select_track_frames(clip, recs, family, active_windows)
            if not samples:
                continue

            if family == "ev_on":
                has_ev_on = True
            elif family == "ev_off":
                has_ev_off = True
            elif family == "amber_work":
                has_amber = True

            raw_tag_counts[tag] += len(samples)
            planned_by_clip[clip].append({
                "clip": clip,
                "origin": origin,
                "fps": round(fps, 3),
                "track_id": tid,
                "source": source,
                "tag": tag,
                "family": family,
                "samples": samples,
                "box_history": all_boxes_by_track[tid],
            })

        clip_dominant_cat[clip] = (
            "ev_on" if has_ev_on else ("ev_off" if has_ev_off else ("amber_work" if has_amber else "civilian"))
        )

    # Enforce A's Rule #3: merge any class with <50 examples into its family (ev_on, ev_off, amber_work, civilian);
    # families themselves are the 4 canonical B2 classes (and if any family <50, merge ev_off/amber_work -> civilian).
    family_counts = collections.Counter()
    for items in planned_by_clip.values():
        for it in items:
            family_counts[it["family"]] += len(it["samples"])
    print("Raw tag crop counts:", dict(raw_tag_counts))
    print("Family crop counts before <50 check:", dict(family_counts))

    def final_class(family: str) -> str:
        if family_counts[family] >= MIN_CLASS_EXAMPLES:
            return family
        return "civilian" if family != "ev_on" else "ev_on"

    clip_splits = assign_clip_splits(clip_dominant_cat)
    assert not (
        {c for c, s in clip_splits.items() if s == "train"} & {c for c, s in clip_splits.items() if s == "val"}
    )

    if DATASET_DIR.exists():
        import shutil
        shutil.rmtree(DATASET_DIR)
    DATASET_DIR.mkdir(parents=True, exist_ok=True)

    manifest_rows: List[dict] = []
    spotcheck_tracks: List[dict] = []

    # Second pass: open each MP4 once and extract 224x224 crops + 24x16x16x3 lamp stacks
    for clip in sorted(planned_by_clip):
        items = planned_by_clip[clip]
        vpath = ROOT / "data" / "clips" / f"{clip}.mp4"
        if not vpath.is_file():
            raise FileNotFoundError(f"Missing video: {vpath}")
        split = clip_splits[clip]

        # Determine every video frame index needed for either a 224x224 crop or a 24-frame lamp stack
        crop_requests = collections.defaultdict(list)  # frame -> [(item, sample_tuple)]
        lamp_requests = collections.defaultdict(list)  # frame -> [(lamp_id, slot, rect)]
        lamp_buffers: Dict[str, np.ndarray] = {}
        lamp_meta: Dict[str, Tuple[Path, float]] = {}

        for it in items:
            cls = final_class(it["family"])
            tid = it["track_id"]
            bhist = it["box_history"]
            for (fi, t, box, bar) in it["samples"]:
                stem = f"{clip}__t{tid}__f{fi:05d}"
                crop_rel = f"crops/{split}/{cls}/{stem}.jpg"
                lamp_rel: Optional[str] = None
                if fi >= LAMP_WINDOW - 1:
                    # Check track coverage over [fi - 23 .. fi]
                    present = sum(1 for j in range(fi - LAMP_WINDOW + 1, fi + 1) if j in bhist)
                    if present >= 16:
                        lamp_rel = f"lamps/{split}/{cls}/{stem}.npz"
                        lamp_buffers[stem] = np.zeros((LAMP_WINDOW, LAMP_SIZE, LAMP_SIZE, 3), dtype=np.uint8)
                        lamp_dst = DATASET_DIR / lamp_rel
                        lamp_dst.parent.mkdir(parents=True, exist_ok=True)
                        lamp_meta[stem] = (lamp_dst, it["fps"])
                        x0, y0, x1, y1 = box
                        bw, bh = max(x1 - x0, 1), max(y1 - y0, 1)
                        if bar and len(bar) == 4:
                            rel = ((bar[0] - x0) / bw, (bar[1] - y0) / bh, (bar[2] - x0) / bw, (bar[3] - y0) / bh)
                        else:
                            rel = (0.05, -0.12, 0.95, 0.35)
                        last_known = box
                        # Fill nearest known box for each slot in [fi - 23 .. fi]
                        for slot, j in enumerate(range(fi - LAMP_WINDOW + 1, fi + 1)):
                            jb = bhist.get(j)
                            if jb is None:
                                # nearest neighbor in bhist
                                nearest_k = min(bhist.keys(), key=lambda k: abs(k - j))
                                jb = bhist[nearest_k]
                            jx0, jy0, jx1, jy1 = jb
                            jbw, jbh = jx1 - jx0, jy1 - jy0
                            rect = (
                                jx0 + rel[0] * jbw,
                                jy0 + rel[1] * jbh,
                                jx0 + rel[2] * jbw,
                                jy0 + rel[3] * jbh,
                            )
                            lamp_requests[j].append((stem, slot, rect))

                crop_requests[fi].append((it, cls, fi, t, box, bar, crop_rel, lamp_rel, stem))

        max_needed = max(
            max(crop_requests.keys(), default=-1),
            max(lamp_requests.keys(), default=-1),
        )
        if max_needed < 0:
            continue

        cap = cv2.VideoCapture(str(vpath))
        teacher_thumbs: Dict[int, List[str]] = collections.defaultdict(list)

        for j in range(max_needed + 1):
            ok, img = cap.read()
            if not ok:
                break
            if j not in crop_requests and j not in lamp_requests:
                continue
            h, w = img.shape[:2]

            for stem, slot, (ra, rb, rc, rd) in lamp_requests.get(j, []):
                a, b_y = int(max(ra, 0)), int(max(rb, 0))
                c_x, d_y = int(min(max(rc, a + 2), w)), int(min(max(rd, b_y + 2), h))
                lcrop = img[b_y:d_y, a:c_x]
                if lcrop.size:
                    lamp_buffers[stem][slot] = cv2.resize(lcrop, (LAMP_SIZE, LAMP_SIZE), interpolation=cv2.INTER_AREA)

            for (it, cls, fi, t, box, bar, crop_rel, lamp_rel, stem) in crop_requests.get(j, []):
                x0, y0, x1, y1 = box
                bw, bh = x1 - x0, y1 - y0
                mx, my = MARGIN * bw, MARGIN * bh
                cx0, cy0 = max(int(x0 - mx), 0), max(int(y0 - my), 0)
                cx1, cy1 = min(int(x1 + mx), w), min(int(y1 + my), h)
                vcrop = img[cy0:cy1, cx0:cx1]
                if not vcrop.size:
                    continue
                vcrop_224 = cv2.resize(vcrop, (CROP_SIZE, CROP_SIZE), interpolation=cv2.INTER_AREA)
                dst = DATASET_DIR / crop_rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                cv2.imwrite(str(dst), vcrop_224, [cv2.IMWRITE_JPEG_QUALITY, 92])

                if it["source"] == "teacher" and len(teacher_thumbs[it["track_id"]]) < 3:
                    small = cv2.resize(vcrop_224, (112, 112), interpolation=cv2.INTER_AREA)
                    ok_enc, buf = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, 80])
                    if ok_enc:
                        teacher_thumbs[it["track_id"]].append("data:image/jpeg;base64," + base64.b64encode(buf.tobytes()).decode())

                manifest_rows.append({
                    "clip": clip,
                    "frame": fi,
                    "t": t,
                    "track_id": it["track_id"],
                    "box": box,
                    "lightbar_box": bar,
                    "class": cls,
                    "tag": it["tag"],
                    "source": it["source"],
                    "split": split,
                    "origin": it["origin"],
                    "crop": crop_rel,
                    "lamp": lamp_rel,
                })

        cap.release()

        for stem, arr in lamp_buffers.items():
            dst_npz, fps_val = lamp_meta[stem]
            np.savez_compressed(dst_npz, crops=arr, fps=np.float32(fps_val))

        for it in items:
            if it["source"] == "teacher" and teacher_thumbs.get(it["track_id"]):
                spotcheck_tracks.append({
                    "clip": clip,
                    "track_id": it["track_id"],
                    "class": final_class(it["family"]),
                    "tag": it["tag"],
                    "split": split,
                    "n_crops": len(it["samples"]),
                    "thumbs": teacher_thumbs[it["track_id"]],
                })

        print(f"  processed {clip} ({split}): {len(items)} tracks", flush=True)

    manifest_rows.sort(key=lambda r: (r["split"], r["clip"], r["track_id"], r["frame"]))
    manifest_text = "\n".join(json.dumps(r, separators=(",", ":")) for r in manifest_rows) + "\n"
    (DATASET_DIR / "manifest.jsonl").write_text(manifest_text, encoding="utf-8")
    MANIFEST_GIT.write_text(manifest_text, encoding="utf-8")

    # Summary stats
    by_cls = collections.Counter(r["class"] for r in manifest_rows)
    by_src = collections.Counter(r["source"] for r in manifest_rows)
    by_split = collections.Counter(r["split"] for r in manifest_rows)
    by_cls_split = collections.Counter((r["split"], r["class"]) for r in manifest_rows)
    n_lamps = sum(1 for r in manifest_rows if r["lamp"])

    readme = f"""# ev_dashcam_v1 (Format B2 — Real Dashcam Vehicle Crops + Lamp Stacks)

Generated per A's specification (`DECISIONS.md` 23:55). **0 test clips touched.**

## Summary
- Total samples: **{len(manifest_rows)}** (`224x224` JPEG vehicle crops with `+10%` margin)
- Lamp stacks (`24x16x16x3` BGR uint8 `.npz`): **{n_lamps}**
- Clips: **{len(planned_by_clip)}** (`train`: {sum(1 for s in clip_splits.values() if s=='train')} clips / {by_split['train']} crops, `val`: {sum(1 for s in clip_splits.values() if s=='val')} clips / {by_split['val']} crops)
- Sources: `human` = **{by_src['human']}** crops (from C/D `results/feedback`), `teacher` = **{by_src['teacher']}** crops (unmarked tracks only)
- Classes (`>=50` rule applied): {dict(by_cls)}
- Per `(split, class)`: { {f"{k[0]}:{k[1]}": v for k, v in sorted(by_cls_split.items())} }

## Quick Loader
```python
import json, cv2, numpy as np
from pathlib import Path

root = Path("datasets/ev_dashcam_v1")
rows = [json.loads(line) for line in (root / "manifest.jsonl").open()]
img = cv2.imread(str(root / rows[0]["crop"]))          # (224, 224, 3) BGR uint8
if rows[0]["lamp"]:
    z = np.load(root / rows[0]["lamp"])
    lamp_stack, fps = z["crops"], float(z["fps"])      # (24, 16, 16, 3) BGR uint8
```
"""
    (DATASET_DIR / "README.md").write_text(readme, encoding="utf-8")

    # Build spot-check HTML for C (shows all teacher-labeled tracks, with a 15% priority sample highlighted at top)
    build_spotcheck_html(spotcheck_tracks)

    # Pack tar.gz
    print("Packing tar.gz...", flush=True)
    with tarfile.open(TAR_PATH, "w:gz") as tar:
        tar.add(DATASET_DIR, arcname="ev_dashcam_v1")
    print(f"Done! {TAR_PATH} ({TAR_PATH.stat().st_size / 1e6:.1f} MB), rows={len(manifest_rows)}, teacher_tracks={len(spotcheck_tracks)}")
    return 0


def build_spotcheck_html(tracks: List[dict]) -> None:
    # Deterministic shuffle so top 20% is a clean random sample across clips/classes (>=10% rule)
    ordered = sorted(tracks, key=lambda x: hashlib.md5(f"{x['clip']}:{x['track_id']}".encode()).hexdigest())
    min_check = max(1, round(0.15 * len(ordered)))
    cards_json = json.dumps(ordered)
    html = f"""<!doctype html>
<html lang="pl"><head><meta charset="utf-8"><title>Spot-check etykiet Teacher (ev_dashcam_v1)</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>
:root{{--bg:#0f1218;--card:#181d27;--line:#2a3140;--tx:#e8ecf3;--mut:#9aa4b5;--acc:#ffb020;--ok:#4cd08a;--bad:#ff5c5c}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--tx);font:18px/1.45 system-ui,sans-serif;padding:24px}}
h1{{margin:0 0 6px;font-size:28px}}.sub{{color:var(--mut);margin-bottom:16px}}
.bar{{position:sticky;top:0;z-index:5;background:#131822;border:1px solid var(--line);border-radius:12px;padding:14px 18px;margin-bottom:18px;display:flex;gap:16px;align-items:center;flex-wrap:wrap}}
button{{background:var(--acc);color:#111;border:0;border-radius:8px;padding:10px 18px;font:600 17px system-ui;cursor:pointer}}
button.sec{{background:transparent;color:var(--tx);border:1px solid var(--line)}}
.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(410px,1fr));gap:14px}}
.card{{background:var(--card);border:2px solid var(--line);border-radius:12px;padding:14px}}
.card.req{{border-color:#4b5c7a}}.card.ok{{border-color:var(--ok)}}.card.fix{{border-color:var(--bad)}}
.imgs{{display:flex;gap:8px;margin:10px 0}}img{{width:112px;height:112px;object-fit:cover;border-radius:6px;border:1px solid var(--line)}}
.pill{{display:inline-block;padding:2px 10px;border-radius:99px;font-size:15px;font-weight:700;background:#252d3d}}
.pill.ev_on{{background:#5c1a1a;color:#ff9e9e}}.pill.ev_off{{background:#2d3c5a;color:#a8c7ff}}.pill.amber_work{{background:#5a4214;color:#ffd27d}}
select{{background:#0f1218;color:var(--tx);border:1px solid var(--line);border-radius:6px;padding:6px 10px;font-size:16px}}
</style></head><body>
<h1>Spot-check Teacher Labels · ev_dashcam_v1</h1>
<div class="sub">Wiktor poprosił o sprawdzenie min. 10% ścieżek oznaczonych przez model-nauczyciela (łącznie {len(ordered)} ścieżek; pierwsze <b>{min_check}</b> to losowa próbka 15%). Kliknij <b>OK</b> albo zmień klasę, a na końcu kliknij <b>Zapisz wynik sprawdzenia</b>.</div>
<div class="bar">
  <span id="stat">Sprawdzono: 0 / min. {min_check} (z {len(ordered)})</span>
  <button id="allok" class="sec">Oznacz widoczne 15% jako OK</button>
  <button id="save">Zapisz spotcheck_result.json</button>
</div>
<div class="grid" id="g"></div>
<script>
const ITEMS={cards_json}, MIN_REQ={min_check};
const state={{}};
function render(){{
  const g=document.getElementById('g');
  g.innerHTML=ITEMS.map((it,i)=>{{
    const st=state[i];
    const cls=st?(st.changed?'card fix':'card ok'):(i<MIN_REQ?'card req':'card');
    return `<div class="${{cls}}" id="c${{i}}">
      <div><b>#${{i+1}} ${{i<MIN_REQ?'[PRÓBKA 15%]':''}}</b> ${{it.clip}} · tid=${{it.track_id}} <span style="color:var(--mut)">(${{it.n_crops}} wycinków)</span></div>
      <div style="margin-top:4px">Klasa Teacher: <span class="pill ${{it.class}}">${{it.class}}</span> <span style="color:var(--mut);font-size:15px">(${{it.tag}})</span></div>
      <div class="imgs">${{it.thumbs.map(s=>`<img src="${{s}}">`).join('')}}</div>
      <div style="display:flex;gap:8px;align-items:center">
        <button onclick="markOk(${{i}})">✓ OK</button>
        <select onchange="markFix(${{i}},this.value)">
          <option value="">Zmień klasę…</option>
          <option value="ev_on">ev_on (uprzywilejowany WŁ.)</option>
          <option value="ev_off">ev_off (uprzywilejowany WYŁ.)</option>
          <option value="amber_work">amber_work (pomarańczowy/roboczy)</option>
          <option value="civilian">civilian (zwykłe auto/odbicie)</option>
          <option value="drop">usuń ze zbioru</option>
        </select>
        <span style="font-size:15px;color:var(--mut)">${{st?(st.changed?'Zmieniono -> '+st.new_class:'Potwierdzono OK'):''}}</span>
      </div>
    </div>`;
  }}).join('');
  const done=Object.keys(state).length, fixes=Object.values(state).filter(x=>x.changed).length;
  document.getElementById('stat').textContent=`Sprawdzono: ${{done}} / min. ${{MIN_REQ}} (poprawek: ${{fixes}})`;
}}
window.markOk=i=>{{state[i]={{clip:ITEMS[i].clip,track_id:ITEMS[i].track_id,orig:ITEMS[i].class,new_class:ITEMS[i].class,changed:false}};render()}};
window.markFix=(i,v)=>{{if(!v)return;state[i]={{clip:ITEMS[i].clip,track_id:ITEMS[i].track_id,orig:ITEMS[i].class,new_class:v,changed:v!==ITEMS[i].class}};render()}};
document.getElementById('allok').onclick=()=>{{for(let i=0;i<MIN_REQ;i++)if(!state[i])state[i]={{clip:ITEMS[i].clip,track_id:ITEMS[i].track_id,orig:ITEMS[i].class,new_class:ITEMS[i].class,changed:false}};render()}};
document.getElementById('save').onclick=()=>{{
  const out={{checked_at:new Date().toISOString(),total_teacher_tracks:ITEMS.length,checked_count:Object.keys(state).length,overrides:Object.values(state).filter(x=>x.changed),decisions:Object.values(state)}};
  const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([JSON.stringify(out,null,2)],{{type:'application/json'}}));a.download='spotcheck_result.json';a.click();
}};
render();
</script></body></html>
"""
    SPOTCHECK_HTML.write_text(html, encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
