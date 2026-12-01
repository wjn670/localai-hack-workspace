#!/usr/bin/env python3
"""Compares the spec JSONL of two runners on the same clip.

    python3 backend/dlstreamer/compare.py outputs/dev/clip.jsonl outputs/gst/clip.jsonl [--details]

--details lists every tracked vehicle (from the .debug.jsonl files) around the first difference.

Both must have one line per frame and the same `emergency_active`. Boxes may differ by a few
pixels, because OpenCV and DL Streamer decode and resize frames differently.
"""
from __future__ import annotations

import json
import os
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


def load_debug(path):
    """The runner's .debug.jsonl next to the spec JSONL (every track, with reasons), if present."""
    debug = path[:-len(".jsonl")] + ".debug.jsonl" if path.endswith(".jsonl") else None
    return load(debug) if debug and os.path.exists(debug) else None


def alert_times(debug, gap_s: float = 0.5) -> str:
    """Alert intervals in seconds, e.g. "5.8-7.5, 9.5-10.3". Gaps shorter than gap_s are joined."""
    if not debug:
        return "?"
    spans = []
    for row in debug:
        if not row["emergency_active"]:
            continue
        if spans and row["t"] - spans[-1][1] <= gap_s:
            spans[-1][1] = row["t"]
        else:
            spans.append([row["t"], row["t"]])
    return ", ".join("%.1f-%.1f s" % (s, e) for s, e in spans) or "none"


def main() -> int:
    args = [x for x in sys.argv[1:] if x != "--details"]
    if len(args) != 2:
        print(__doc__)
        return 2
    a, b = load(args[0]), load(args[1])
    da, db = load_debug(args[0]), load_debug(args[1])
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
    print("alerts A (OpenCV):      %s" % alert_times(da))
    print("alerts B (DL Streamer): %s" % alert_times(db))
    print("different emergency_active: %d %s" % (len(flags), flags[:10]))
    print("different vehicles (count or IoU < %.1f): %d %s" % (MIN_IOU, len(boxes), boxes[:10]))
    same = bool(a) and len(a) == len(b) and not flags and not boxes
    print("SAME" if same else "DIFFERENT")
    if not same and (flags or boxes) and "--details" in sys.argv:
        first = min(flags[:1] + boxes[:1])
        print("\nframes around the first difference (%d), every tracked vehicle:" % first)
        for i in sorted({max(first - k, 0) for k in (30, 15, 5, 1, 0)} | {first + 2}):
            if i >= min(len(a), len(b)):
                continue
            for name, rows, debug in (("A", a, da), ("B", b, db)):
                if debug and i < len(debug):
                    tracks = ["#%s %s box=%s det=%s flash=%s hz=%s %s" % (
                        v["track_id"], v["state"], v["box_2d"], v["det_score"], v["flash_score"],
                        v["flash_hz"], v["reason"]) for v in debug[i]["vehicles"] + debug[i]["candidates"]]
                else:
                    tracks = [json.dumps(v, separators=(",", ":")) for v in rows[i]["vehicles"]]
                print(" %d %s alert=%s" % (i, name, rows[i]["emergency_active"]))
                for line in tracks:
                    print("      " + line)
    return 0 if same else 1


if __name__ == "__main__":
    sys.exit(main())
