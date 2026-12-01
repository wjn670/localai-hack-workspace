#!/usr/bin/env python3
"""Compares the spec JSONL of two runners on the same clip.

    python3 backend/dlstreamer/compare.py outputs/dev/clip.jsonl outputs/gst/clip.jsonl

Both must have one line per frame and the same `emergency_active`. Boxes may differ by a few
pixels, because OpenCV and DL Streamer decode and resize frames differently.
"""
from __future__ import annotations

import json
import sys

MIN_IOU = 0.8


def iou(a, b) -> float:
    w = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    h = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - w * h
    return w * h / union if union > 0 else 0.0


def load(path):
    with open(path, "r", encoding="utf-8") as f:
        return [json.loads(line) for line in f]


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__)
        return 2
    a, b = load(sys.argv[1]), load(sys.argv[2])
    flags = [i for i, (x, y) in enumerate(zip(a, b)) if x["emergency_active"] != y["emergency_active"]]
    boxes = []
    for i, (x, y) in enumerate(zip(a, b)):
        vx, vy = x["vehicles"], y["vehicles"]
        if len(vx) != len(vy) or any(max((iou(v["box_2d"], w["box_2d"]) for w in vy), default=0) < MIN_IOU
                                     for v in vx):
            boxes.append(i)
    print("frames: %d vs %d" % (len(a), len(b)))
    print("frames with alert: %d vs %d" % (sum(x["emergency_active"] for x in a),
                                           sum(y["emergency_active"] for y in b)))
    print("different emergency_active: %d %s" % (len(flags), flags[:10]))
    print("different vehicles (count or IoU < %.1f): %d %s" % (MIN_IOU, len(boxes), boxes[:10]))
    same = bool(a) and len(a) == len(b) and not flags and not boxes
    print("SAME" if same else "DIFFERENT")
    if not same and (flags or boxes):
        first = min(flags[:1] + boxes[:1])
        print("\nframes around the first difference (%d):" % first)
        for i in range(max(first - 1, 0), min(first + 3, len(a), len(b))):
            for name, row in (("A", a[i]), ("B", b[i])):
                print(" %d %s alert=%s %s" % (i, name, row["emergency_active"],
                                             json.dumps(row["vehicles"], separators=(",", ":"))))
    return 0 if same else 1


if __name__ == "__main__":
    sys.exit(main())
