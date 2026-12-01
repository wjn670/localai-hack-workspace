#!/usr/bin/env python3
"""How much do vehicle boxes wobble against the vehicles themselves? Real vs false alerts.

    python ai/tools/measure_wobble.py --clips data/clips --run outputs/replay/base

For every alerted vehicle (and some quiet ones) the crop of each frame is matched with the crop of
the frame before (ai/evd/stabilize.py). The shift is shown in grid cells of the flash analysis:
the analysis tolerates one cell (it reads each cell with its neighbours), more can turn a steady
light into a fake flash.
The "after" column moves the crop back and measures again WITH THE SAME ESTIMATOR, so it mostly
checks that the estimator agrees with itself: it is not proof that the wobble is gone. The honest
checks are tests/test_stabilize.py (known shifts) and replay_sweep (does F1 change).
Real vs false: data/vehicle_truth.json (vehicle marked by eye) and trap clips (every alert false).
"""
from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from ai.evd.config import load_config  # noqa: E402
from ai.evd.stabilize import estimate_shift  # noqa: E402
from ai.tools.run_clips import read_excluded, read_label_files  # noqa: E402
from ai.tools.truth_score import same_vehicle  # noqa: E402

CROP_PX = 192  # crops are compared at this width, like the flash analysis (roi_max_px)


def crop(frame: np.ndarray, box, size):
    h, w = frame.shape[:2]
    x1, y1, x2, y2 = max(int(box[0]), 0), max(int(box[1]), 0), min(int(box[2]), w), min(int(box[3]), h)
    if x2 - x1 < 8 or y2 - y1 < 8:
        return None
    return cv2.resize(frame[y1:y2, x1:x2], size, interpolation=cv2.INTER_AREA)


def measure_clip(job: tuple) -> list:
    clip, video, run, columns = job
    frames = [json.loads(line) for line in (Path(run) / (clip + ".debug.jsonl")).open(encoding="utf-8")]
    rows, previous = [], None
    cap = cv2.VideoCapture(video)
    for index, info in enumerate(frames):
        ok, frame = cap.read()
        if not ok:
            break
        alerted = {v["track_id"] for v in info["vehicles"]}
        quiet = [v["track_id"] for v in info["candidates"]][:max(len(alerted), 1)] if index % 5 == 0 else []
        if previous is not None and (alerted or quiet):
            before = {v["track_id"]: v["box_2d"] for v in frames[index - 1]["vehicles"] + frames[index - 1]["candidates"]}
            now = {v["track_id"]: v["box_2d"] for v in info["vehicles"] + info["candidates"]}
            for tid in alerted | set(quiet):
                if tid not in before or tid not in now:
                    continue
                box = now[tid]
                width, height = box[2] - box[0], box[3] - box[1]
                size = (CROP_PX, max(16, round(CROP_PX * height / max(width, 1))))
                a, b = crop(previous, before[tid], size), crop(frame, box, size)
                if a is None or b is None:
                    continue
                dx, dy, confidence = estimate_shift(a, b)
                cell = size[0] * 1.08 / columns  # one grid column of the region (box + side margins)
                left = None
                if confidence >= 0.1:
                    back = cv2.warpAffine(b, np.float32([[1, 0, -dx], [0, 1, -dy]]), size, borderMode=cv2.BORDER_REFLECT)
                    rx, ry, _ = estimate_shift(a, back)
                    left = float(np.hypot(rx, ry) / cell)
                rows.append({"clip": clip, "frame": index, "track_id": tid, "alert": tid in alerted, "box_w": width,
                             "shift": float(np.hypot(dx, dy) / cell), "left": left, "confidence": confidence})
        previous = frame
    cap.release()
    return rows


def honest_kinds(rows: list, run: Path) -> None:
    truth = json.loads((ROOT / "data" / "vehicle_truth.json").read_text(encoding="utf-8"))
    real, not_real = set(), set()
    for mark in truth["frames"]:
        path = run / (mark["clip"] + ".debug.jsonl")
        if not path.is_file():
            continue
        lines = path.read_text(encoding="utf-8").splitlines()
        if mark["frame"] >= len(lines):
            continue
        info = json.loads(lines[mark["frame"]])
        for v in info["vehicles"] + info["candidates"]:
            key = (mark["clip"], v["track_id"])
            if any(same_vehicle(v["box_2d"], e) for e in mark["ev_boxes"]):
                real.add(key)
            elif mark["status"] == "ok":
                not_real.add(key)
    for r in rows:
        key = (r["clip"], r["track_id"])
        if key in real and key not in not_real:
            r["kind"] = "real emergency"
        elif not r["alert"]:
            r["kind"] = "quiet vehicle"
        elif key in not_real or r["clip"].startswith("trap_"):
            r["kind"] = "false alert"
        else:
            r["kind"] = "alert, unknown"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--clips", default=str(ROOT / "data" / "clips"))
    ap.add_argument("--run", default=str(ROOT / "outputs" / "replay" / "base"),
                    help="folder with <clip>.debug.jsonl (vehicle boxes and alerts)")
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--json", default=None, help="also save every measurement here")
    args = ap.parse_args()
    run = Path(args.run)
    labels = read_label_files(ROOT / "data" / "labels")
    excluded = read_excluded(ROOT / "data" / "excluded_clips.txt")
    columns = int(load_config()["flash"]["grid"][0])
    jobs = [(n, str(Path(args.clips) / (n + ".mp4")), str(run), columns) for n, lab in sorted(labels.items())
            if lab["split"] == "tune" and n not in excluded and (run / (n + ".debug.jsonl")).is_file()
            and (Path(args.clips) / (n + ".mp4")).is_file()]
    if not jobs:
        print("No tune clips with both a video in %s and a run in %s" % (args.clips, run))
        return 1
    with ProcessPoolExecutor(max_workers=args.jobs) as pool:
        rows = [r for part in pool.map(measure_clip, jobs) for r in part]
    honest_kinds(rows, run)
    if args.json:
        Path(args.json).write_text(json.dumps(rows))
    print("%d clips. Shift between consecutive frames, in grid cells (the analysis tolerates 1)\n" % len(jobs))
    print("%-16s %6s %8s %8s %9s %10s %12s" % ("group", "n", "matched", "median", "> 1 cell", "> 2 cells", "after*: > 1"))
    for kind in ("real emergency", "false alert", "alert, unknown", "quiet vehicle"):
        group = [r for r in rows if r["kind"] == kind]
        good = [r for r in group if r["confidence"] >= 0.1]
        if not good:
            continue
        shift = np.array([r["shift"] for r in good])
        left = np.array([r["left"] for r in good])
        print("%-16s %6d %7.0f%% %8.2f %8.0f%% %9.0f%% %11.0f%%" % (
            kind, len(group), 100 * len(good) / len(group), np.median(shift), 100 * (shift > 1).mean(),
            100 * (shift > 2).mean(), 100 * (left > 1).mean()))
    print("\n* same estimator measuring its own correction: a self-consistency check, not proof")
    return 0


if __name__ == "__main__":
    sys.exit(main())
