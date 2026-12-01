#!/usr/bin/env python3
"""Learn what OUR real emergency vehicles look like, from C's and D's marks, on top of ImageNet's eyes.

    python ai/tools/vehicle_look.py --model yolo11n-cls.pt [--clips data/clips]

vehicle_type.py used ImageNet's class names and they were useless (police car = "sports car").
Here the classifier only describes each crop as numbers (its last layer before the names), and a
small logistic regression learns from the marks which descriptions belong to a real emergency
vehicle with its lights on. Every clip is judged by a regression that never saw that clip.
Then, as in vehicle_type.py: certainty x (1 + k * look score), alert only at T or more.
Descriptions are cached in outputs/vehicle_look/.
"""
from __future__ import annotations

import argparse
import itertools
import sys
from collections import defaultdict
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from ai.tools.feedback_filter import from_truth, marks, runs, train  # noqa: E402
from ai.tools.tune_counter import GROUPS, best, load, measure, show, total  # noqa: E402
from ai.tools.vehicle_type import EVERY, GRID, MARGIN, MEMORY, MIN_WIDTH  # noqa: E402

CACHE = ROOT / "outputs" / "vehicle_look"


def describe(clip: str, frames: list, video: Path, model):
    """(frame, track id) per crop and one row of numbers per crop."""
    cache = CACHE / (clip + ".npz")
    if cache.exists():
        data = np.load(cache)
        return [tuple(k) for k in data["keys"]], data["rows"]
    wanted, count = defaultdict(list), defaultdict(int)
    for i, f in enumerate(frames):
        for v in f["vehicles"]:
            if count[v["track_id"]] % EVERY == 0:
                wanted[i].append(v)
            count[v["track_id"]] += 1
    keys, rows = [], []
    cap = cv2.VideoCapture(str(video))
    for i in range(len(frames)):
        ok, image = cap.read()
        if not ok:
            break
        crops, who = [], []
        h, w = image.shape[:2]
        for v in wanted.get(i, []):
            x0, y0, x1, y1 = v["box_2d"]
            if x1 - x0 < MIN_WIDTH:
                continue
            mx, my = MARGIN * (x1 - x0), MARGIN * (y1 - y0)
            crop = image[max(int(y0 - my), 0):min(int(y1 + my), h), max(int(x0 - mx), 0):min(int(x1 + mx), w)]
            if crop.size:
                crops.append(crop)
                who.append((i, v["track_id"]))
        if crops:
            for key, emb in zip(who, model.embed(crops, imgsz=224, verbose=False)):
                keys.append(key)
                rows.append(emb.cpu().numpy().ravel())
    keys = np.array(keys, int).reshape(-1, 2)
    rows = np.array(rows, np.float32)
    CACHE.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(cache, keys=keys, rows=rows)
    return [tuple(k) for k in keys], rows


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", required=True)
    ap.add_argument("--clips", type=Path, default=ROOT / "data" / "clips")
    args = ap.parse_args()
    from ultralytics import YOLO
    model = YOLO(args.model)

    all_runs, human = runs(), marks()
    label = dict(from_truth(all_runs))
    label.update(human)  # a person's mark (lights on or not) wins
    clips = load()
    crops = {}
    for c in clips:
        video = args.clips / (c["name"] + ".mp4")
        if video.exists():
            print("describing %s" % c["name"], flush=True)
            crops[c["name"]] = describe(c["name"], all_runs[c["name"]], video, model)

    # Each clip: regression trained on the other clips' labelled crops, one probability per crop.
    prob = {}
    for name, (keys, rows) in crops.items():
        x, y, w = [], [], []
        for other, (okeys, orows) in crops.items():
            if other == name:
                continue
            per_track = defaultdict(int)
            for _, tid in okeys:
                per_track[tid] += 1
            for (_, tid), row in zip(okeys, orows):
                if (other, tid) in label:
                    x.append(row)
                    y.append(label[other, tid])
                    w.append(1 / np.sqrt(per_track[tid]))
        x, y, w = np.array(x), np.array(y, float), np.array(w)
        w = np.where(y == 1, w / w[y == 1].sum(), w / w[y == 0].sum())
        model_fn = train(x, y, w / w.mean())
        prob[name] = dict(zip(keys, model_fn(rows))) if len(rows) else {}

    print("\nvehicles marked by C and D (mean probability of 'real, lights on', from a model that never saw the clip)")
    groups = {True: [], False: []}
    for (clip, tid), real in sorted(human.items()):
        p = [v for (i, t), v in prob.get(clip, {}).items() if t == tid]
        if p:
            groups[real].append(float(np.mean(p)))
            if real:
                print("   real  %-34s %.2f (%d crops)" % ("%s #%d" % (clip, tid), np.mean(p), len(p)))
    pos, neg = np.array(groups[True]), np.array(groups[False])
    auc = np.mean([(a > b) + 0.5 * (a == b) for a in pos for b in neg])
    print("   real: %d vehicles, median %.2f | false: %d vehicles, median %.2f | AUC %.2f (0.5 = useless)"
          % (len(pos), np.median(pos), len(neg), np.median(neg), auc))

    scores = {}
    for name, p in prob.items():
        level, scores[name] = {}, {}
        for (i, tid), v in sorted(p.items()):
            s = 2 * v - 1
            level[tid] = s if tid not in level else MEMORY * level[tid] + (1 - MEMORY) * s
            scores[name][i, tid] = level[tid]
    certainty = {c["name"]: {(i, v["track_id"]): v["certainty"] for i, f in enumerate(all_runs[c["name"]])
                             for v in f["vehicles"]} for c in clips}

    def kept(clip: dict, k: float, t: float) -> set:
        out, last = set(), {}
        for (i, tid), cert in sorted(certainty[clip["name"]].items()):
            last[tid] = scores.get(clip["name"], {}).get((i, tid), last.get(tid, 0.0))
            if cert * (1 + k * last[tid]) >= t:
                out.add((i, tid))
        return out

    settings = [dict(zip(GRID, v)) for v in itertools.product(*GRID.values())]
    today = [measure(c, None) for c in clips]
    table = [[measure(c, kept(c, p["k"], p["T"])) for c in clips] for p in settings]
    print("\n%-28s %7s %10s %12s %9s %6s   %s" % ("", "caught", "wrong car", "false alarm/h", "precision", "F1",
                                                 "marked vehicles nearly lost"))
    show("today", total(today))
    n = best(table, today, list(range(len(clips))), False)
    if n is None:
        print("no setting keeps every marked vehicle")
        return 0
    show("look changes certainty", total(table[n]))
    order = sorted(range(len(clips)), key=lambda i: (-len(clips[i]["real"]), clips[i]["name"]))
    unseen = []
    for part in (order[g::GROUPS] for g in range(GROUPS)):
        m = best(table, today, [i for i in range(len(clips)) if i not in part], False)
        unseen += [(today if m is None else table[m])[i] for i in part]
    show("  same, on unseen clips", total(unseen))
    print("  settings: %s" % settings[n])
    return 0


if __name__ == "__main__":
    sys.exit(main())
