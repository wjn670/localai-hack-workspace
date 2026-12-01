#!/usr/bin/env python3
"""Huge boxes (the dashcam's own bonnet, a building, a wall): how many false alerts, and which rule
removes them without losing a vehicle C or D marked as real.

    python ai/tools/big_boxes.py [--clips data/clips] [--sheet out.jpg]

A box is described by its share of the frame: width, height, whether it touches the bottom edge,
and how big it already was when its track appeared (a real vehicle grows as it comes closer, a
bonnet or a building is huge from its first frame). Rules are measured like tune_counter.py.
--sheet draws the biggest false-alert boxes, to check by eye what they are.
"""
from __future__ import annotations

import argparse
import itertools
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from ai.tools.feedback_filter import marks, runs  # noqa: E402
from ai.tools.tune_counter import GROUPS, MAX_DROP, best, load, measure, show, total  # noqa: E402

GRID = {"max_w": (0.5, 0.6, 0.7, 0.85, 9), "bottom_w": (0.3, 0.4, 0.5, 9), "born_w": (0.25, 0.35, 0.5, 9)}


def frame_size(clip: str, clips: Path, frames: list):
    cap = cv2.VideoCapture(str(clips / (clip + ".mp4")))
    w, h = cap.get(cv2.CAP_PROP_FRAME_WIDTH), cap.get(cv2.CAP_PROP_FRAME_HEIGHT)
    if w and h:
        return w, h
    boxes = [v["box_2d"] for f in frames for v in f["vehicles"] + f["candidates"]]
    return max(b[2] for b in boxes), max(b[3] for b in boxes)  # no video: the boxes' extent


def boxes(frames: list, w: float, h: float) -> dict:
    """{(frame, track id): (width share, height share, touches bottom, width share at birth)}"""
    born, out = {}, {}
    for i, f in enumerate(frames):
        for alert, group in ((True, f["vehicles"]), (False, f["candidates"])):
            for v in group:
                x0, y0, x1, y1 = v["box_2d"]
                share = (x1 - x0) / w
                born.setdefault(v["track_id"], share)
                if alert:
                    out[i, v["track_id"]] = (share, (y1 - y0) / h, y1 >= 0.97 * h, born[v["track_id"]])
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--clips", type=Path, default=ROOT / "data" / "clips")
    ap.add_argument("--sheet", type=Path)
    args = ap.parse_args()
    all_runs, human = runs(), marks()
    clips = load()
    info = {c["name"]: boxes(all_runs[c["name"]], *frame_size(c["name"], args.clips, all_runs[c["name"]]))
            for c in clips}

    print("alert frames on vehicles C and D marked (share of each group)")
    print("%-34s %8s %8s" % ("", "real", "false"))
    for title, test in (("box wider than half the frame", lambda b: b[0] > 0.5),
                        ("touches the bottom edge", lambda b: b[2]),
                        ("touches bottom and wider than 0.4", lambda b: b[2] and b[0] > 0.4),
                        ("track born wider than 0.35", lambda b: b[3] > 0.35)):
        share = {}
        for real in (True, False):
            rows = [b for c in info for (i, t), b in info[c].items() if human.get((c, t)) is real]
            share[real] = np.mean([bool(test(b)) for b in rows])
        print("%-34s %7.0f%% %7.0f%%" % (title, 100 * share[True], 100 * share[False]))

    def kept(clip: dict, p: dict) -> set:
        return {k for k, (w, _h, bottom, born) in info[clip["name"]].items()
                if w <= p["max_w"] and not (bottom and w > p["bottom_w"]) and born <= p["born_w"]}

    settings = [dict(zip(GRID, v)) for v in itertools.product(*GRID.values())]
    today = [measure(c, None) for c in clips]
    table = [[measure(c, kept(c, p)) for c in clips] for p in settings]
    print("\n%-28s %7s %10s %12s %9s %6s   %s" % ("", "caught", "wrong car", "false alarm/h", "precision", "F1",
                                                 "marked vehicles nearly lost"))
    show("today", total(today))
    order = sorted(range(len(clips)), key=lambda i: (-len(clips[i]["real"]), clips[i]["name"]))
    groups = [order[g::GROUPS] for g in range(GROUPS)]
    for strict, title in ((False, "no marked vehicle lost"), (True, "+ caught within 5 points")):
        n = best(table, today, list(range(len(clips))), strict)
        if n is None:
            print("%-28s no setting obeys the rule" % title)
            continue
        show(title, total(table[n]))
        unseen = []
        for group in groups:
            m = best(table, today, [i for i in range(len(clips)) if i not in group], strict)
            unseen += [(today if m is None else table[m])[i] for i in group]
        show("  same, on unseen clips", total(unseen))
        print("  settings (9 = off): %s" % settings[n])

    if args.sheet:
        worst = {}
        for c in info:
            for (i, t), b in info[c].items():
                if human.get((c, t)) is False and b[0] > worst.get((c, t), (0, 0))[0]:
                    worst[c, t] = (b[0], i)
        tiles = []
        for (c, t), (share, i) in sorted(worst.items(), key=lambda x: -x[1][0])[:12]:
            cap = cv2.VideoCapture(str(args.clips / (c + ".mp4")))
            cap.set(cv2.CAP_PROP_POS_FRAMES, i)
            ok, img = cap.read()
            if not ok:
                continue
            box = next(v["box_2d"] for v in all_runs[c][i]["vehicles"] if v["track_id"] == t)
            cv2.rectangle(img, tuple(map(int, box[:2])), tuple(map(int, box[2:])), (0, 0, 255), max(img.shape[1] // 250, 2))
            img = cv2.resize(img, (480, 270))
            cv2.putText(img, "%s #%d  w=%.2f" % (c[:24], t, share), (6, 20), 0, 0.55, (0, 255, 255), 2)
            tiles.append(img)
        while len(tiles) % 3:
            tiles.append(np.zeros_like(tiles[0]))
        cv2.imwrite(str(args.sheet), np.vstack([np.hstack(tiles[k:k + 3]) for k in range(0, len(tiles), 3)]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
