#!/usr/bin/env python3
"""Does a ready-made ImageNet classifier tell emergency vehicles from ordinary ones on our alerts?

    python ai/tools/vehicle_type.py --model yolo11n-cls.pt [--clips data/clips]

Every EVERY-th alert frame of a vehicle is cut out and classified; between those the last answer
holds, so it could run live. type score = P(ambulance, fire engine, police van) - P(ordinary
vehicle classes), averaged over the vehicle's recent crops. The certainty is then multiplied by
(1 + k * type score) and the alert stays only while it is at least T.
k and T are chosen like tune_counter.py: no vehicle C or D marked as real may nearly disappear,
and the check runs on clips left out of the choice. Answers are cached in outputs/vehicle_type/.
"""
from __future__ import annotations

import argparse
import itertools
import json
import sys
from collections import defaultdict
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from ai.tools.feedback_filter import marks, runs  # noqa: E402
from ai.tools.tune_counter import GROUPS, MIN_KEPT, best, load, measure, show, total  # noqa: E402

EVERY, MIN_WIDTH, MARGIN, MEMORY = 5, 32, 0.1, 0.5
EMERGENCY = {407: "ambulance", 555: "fire engine", 734: "police van"}
ORDINARY = {468: "cab", 817: "sports car", 436: "estate car", 511: "convertible", 609: "jeep",
            627: "limousine", 717: "pickup", 751: "racer", 656: "minivan", 779: "school bus",
            874: "trolleybus", 829: "tram", 569: "garbage truck", 864: "tow truck", 867: "lorry"}
# moving van, minibus and camper are left out: ambulances are often called that
GRID = {"k": (0.5, 1.0, 2.0, 4.0), "T": (0.1, 0.2, 0.3, 0.4, 0.5, 0.6)}
CACHE = ROOT / "outputs" / "vehicle_type"


def classify(clip: str, frames: list, video: Path, model) -> dict:
    """{track id: [(frame, emergency prob, ordinary prob, top class name)]}"""
    cache = CACHE / (clip + ".json")
    if cache.exists():
        return {int(k): v for k, v in json.loads(cache.read_text(encoding="utf-8")).items()}
    wanted, count = defaultdict(list), defaultdict(int)
    for i, f in enumerate(frames):
        for v in f["vehicles"]:
            if count[v["track_id"]] % EVERY == 0:
                wanted[i].append(v)
            count[v["track_id"]] += 1
    out = defaultdict(list)
    cap = cv2.VideoCapture(str(video))
    for i in range(len(frames)):
        ok, image = cap.read()
        if not ok:
            break
        crops, who = [], []
        for v in wanted.get(i, []):
            x0, y0, x1, y1 = v["box_2d"]
            if x1 - x0 < MIN_WIDTH:
                continue
            mx, my = MARGIN * (x1 - x0), MARGIN * (y1 - y0)
            h, w = image.shape[:2]
            crop = image[max(int(y0 - my), 0):min(int(y1 + my), h), max(int(x0 - mx), 0):min(int(x1 + mx), w)]
            if crop.size:
                crops.append(crop)
                who.append(v["track_id"])
        if crops:
            for tid, result in zip(who, model.predict(crops, imgsz=224, verbose=False)):
                p = result.probs.data.cpu().numpy()
                out[tid].append((i, float(p[list(EMERGENCY)].sum()), float(p[list(ORDINARY)].sum()),
                                 model.names[int(p.argmax())]))
    CACHE.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(out), encoding="utf-8")
    return out


def type_scores(answers: dict) -> dict:
    """{(frame, track id): type score known at that frame}, averaged over recent crops."""
    out = {}
    for tid, rows in answers.items():
        level = None
        for i, p_ev, p_ord, _ in rows:
            level = p_ev - p_ord if level is None else MEMORY * level + (1 - MEMORY) * (p_ev - p_ord)
            out[i, tid] = level
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", required=True)
    ap.add_argument("--clips", type=Path, default=ROOT / "data" / "clips")
    args = ap.parse_args()
    from ultralytics import YOLO
    model = YOLO(args.model)

    all_runs, human = runs(), marks()
    clips = load()
    answers, missing = {}, []
    for c in clips:
        video = args.clips / (c["name"] + ".mp4")
        if not video.exists():
            missing.append(c["name"])
            continue
        print("classifying %s" % c["name"], flush=True)
        answers[c["name"]] = classify(c["name"], all_runs[c["name"]], video, model)
    if missing:
        print("no video, left unchanged: %s" % ", ".join(missing))

    # 1. Does it separate at all? Per marked vehicle: mean type score and most common answer.
    print("\nvehicles marked by C and D (mean type score: + = emergency-like, - = ordinary-like)")
    groups = {True: [], False: []}
    for (clip, tid), real in sorted(human.items()):
        rows = answers.get(clip, {}).get(tid)
        if rows:
            score = float(np.mean([e - o for _, e, o, _ in rows]))
            top = max(set(r[3] for r in rows), key=[r[3] for r in rows].count)
            groups[real].append(score)
            if real:
                print("   real  %-34s %+.2f  mostly %s (%d crops)" % ("%s #%d" % (clip, tid), score, top, len(rows)))
    pos, neg = np.array(groups[True]), np.array(groups[False])
    auc = np.mean([(p > n) + 0.5 * (p == n) for p in pos for n in neg]) if len(pos) and len(neg) else float("nan")
    print("   real: %d vehicles, median %+.2f | false: %d vehicles, median %+.2f | AUC %.2f (0.5 = useless)"
          % (len(pos), np.median(pos), len(neg), np.median(neg), auc))

    # 2. Certainty times (1 + k * type score); the alert stays only at T or more.
    certainty = {c["name"]: {(i, v["track_id"]): v["certainty"] for i, f in enumerate(all_runs[c["name"]])
                             for v in f["vehicles"]} for c in clips}
    scores = {name: type_scores(a) for name, a in answers.items()}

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
    order = sorted(range(len(clips)), key=lambda i: (-len(clips[i]["real"]), clips[i]["name"]))
    parts = [order[g::GROUPS] for g in range(GROUPS)]
    n = best(table, today, list(range(len(clips))), False)
    if n is None:
        print("no setting keeps every marked vehicle (at least %d%% of its alert frames)" % (100 * MIN_KEPT))
        return 0
    show("type changes certainty", total(table[n]))
    unseen = []
    for part in parts:
        m = best(table, today, [i for i in range(len(clips)) if i not in part], False)
        unseen += [(today if m is None else table[m])[i] for i in part]
    show("  same, on unseen clips", total(unseen))
    print("  settings: %s" % settings[n])
    return 0


if __name__ == "__main__":
    sys.exit(main())
