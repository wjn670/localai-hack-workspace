#!/usr/bin/env python3
"""Honest scores: is the alert on the RIGHT vehicle? Compares one or more runs side by side.

    python ai/tools/truth_score.py outputs/feat outputs/exp_all3 ...

D's labels say WHEN an emergency vehicle flashes, not WHICH vehicle it is, so an alert on the
car next to the ambulance used to count as correct. data/vehicle_truth.json marks the real
emergency vehicle in ~120 frames sampled inside the labelled events. This tool reports:
    caught       share of those frames where the alert is on the emergency vehicle (recall)
    wrong car    share of frames with an alert on a vehicle that is NOT the emergency vehicle
    false alarm  seconds per hour of alerts outside every labelled event (all frames)
    precision    estimated: alerts inside events, split right/wrong by the sampled frames,
                 plus every alert outside events
Tune clips only; clips in data/excluded_clips.txt are skipped.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from ai.evd.tracker import iou, overlap_of_smaller  # noqa: E402
from ai.tools.run_clips import read_excluded, read_label_files  # noqa: E402


def same_vehicle(a, b) -> bool:
    """Boxes of one vehicle in two runs: overlap well, or one sits inside the other at a similar size."""
    if iou(a, b) >= 0.3:
        return True
    area = lambda x: max((x[2] - x[0]) * (x[3] - x[1]), 1.0)
    ratio = max(area(a), area(b)) / min(area(a), area(b))
    return ratio <= 4.0 and overlap_of_smaller(a, b) >= 0.7


def score(out: Path, truth: dict, labels: dict, excluded: set) -> dict:
    by_clip = defaultdict(list)
    for fr in truth["frames"]:
        by_clip[fr["clip"]].append(fr)
    out_frames = alert_out = alert_in = 0
    right = wrong = judged = ev_frames = caught = 0
    clips = 0
    for name, lab in labels.items():
        if name in excluded or lab["split"] != "tune":
            continue
        path = out / (name + ".debug.jsonl")
        if not path.is_file():
            continue
        clips += 1
        frames = [json.loads(line) for line in path.open(encoding="utf-8")]
        for f in frames:
            inside = any(a <= f["t"] <= b for a, b in lab["windows"])
            if inside:
                alert_in += bool(f["vehicles"])
            else:
                out_frames += 1
                alert_out += bool(f["vehicles"])
        for tr in by_clip.get(name, []):
            if tr["frame"] >= len(frames):
                continue
            alerted = [v["box_2d"] for v in frames[tr["frame"]]["vehicles"]]
            hit = any(same_vehicle(a, e) for a in alerted for e in tr["ev_boxes"])
            if tr["ev_boxes"]:
                ev_frames += 1
                caught += hit
            bad = False
            for a in alerted:
                if any(same_vehicle(a, e) for e in tr["ev_boxes"]):
                    continue
                if tr["status"] == "ok" or any(same_vehicle(a, n) for n in tr["not_ev_boxes"]):
                    bad = True
            if alerted and (hit or bad or tr["status"] == "ok"):
                judged += 1
                right += hit
                wrong += bad and not hit
    share_right = right / judged if judged else 0.0
    tp = alert_in * share_right
    fp = alert_in * (1 - share_right) + alert_out
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = caught / ev_frames if ev_frames else 0.0
    return {"clips": clips, "caught": recall, "wrong_car": wrong / max(judged, 1),
            "false_alarm_s_per_h": 3600.0 * alert_out / max(out_frames, 1),
            "precision": precision, "recall": recall,
            "f1": 2 * precision * recall / (precision + recall) if precision + recall else 0.0,
            "sampled": ev_frames}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("runs", nargs="+", help="output folders with <clip>.debug.jsonl")
    args = ap.parse_args()
    truth = json.loads((ROOT / "data" / "vehicle_truth.json").read_text(encoding="utf-8"))
    labels = read_label_files(ROOT / "data" / "labels")
    excluded = read_excluded(ROOT / "data" / "excluded_clips.txt")
    print("%-28s %5s %8s %10s %13s %10s %7s" % ("run", "clips", "caught", "wrong car", "false alarm/h", "precision", "F1"))
    for run in args.runs:
        s = score(Path(run), truth, labels, excluded)
        print("%-28s %5d %7.0f%% %9.0f%% %11.0f s %10.2f %7.3f" % (
            Path(run).name[:28], s["clips"], 100 * s["caught"], 100 * s["wrong_car"], s["false_alarm_s_per_h"],
            s["precision"], s["f1"]))
    print("\ncaught = alert on the real emergency vehicle, in the %d sampled frames where it is boxed"
          " (data/vehicle_truth.json)" % sum(1 for f in truth["frames"] if f["ev_boxes"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
