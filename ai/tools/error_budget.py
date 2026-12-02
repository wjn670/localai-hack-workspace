#!/usr/bin/env python3
"""Where do the remaining errors come from? Per-frame error budget of a finished run.

    python ai/tools/error_budget.py outputs/run                     # all clips with review marks
    python ai/tools/error_budget.py outputs/run --clips day.txt     # only the clips listed in a file

Truth: the team's review marks (results/feedback/ on origin/backend, newest file per clip), matched
to the run's vehicles by box overlap on every frame (same as backend/check_marks.py).
1. For every frame in which a vehicle marked as a real emergency vehicle is on screen: alerted, or
   why not (no box, not analysed, no flash and the flash analysis' reason, flashing but held back by
   the report gate / evidence counter, blocked as ordinary-looking by CLIP, ...).
2. For every alert on a vehicle marked false: what it is (reflection, brake light, ...), and the
   clips with the most.
--real clip#track,... counts marks known to be wrong (a real emergency vehicle marked false) as real.
"""
from __future__ import annotations

import argparse
import collections
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def git(*args: str) -> str:
    return subprocess.run(["git", "-C", str(ROOT)] + list(args), capture_output=True, text=True).stdout


def iou(a, b) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    return inter / max((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter, 1e-9)


def why_missed(v) -> str:
    """Why a real emergency vehicle is not alerted in this frame, from the run's debug output."""
    if v is None:
        return "no box (detector/tracker)"
    r = v["reason"]
    if r.startswith("not analysed"):
        return "not analysed (too many vehicles)"
    if "too small" in r:
        return "too small / outside the frame"
    if "ordinary vehicle" in r:
        return "flashes, CLIP says ordinary (gate)"
    if v["state"] != "NONE":
        return "flashes, held back (certainty / evidence counter)" if "box wider" not in r and "low in the frame" not in r \
            and "stays put" not in r and "huge box" not in r else "flashes, a camera/bonnet rule blocks it"
    for key, name in (("collecting", "first moment (collecting history)"), ("amber", "no flash: amber rule"),
                      ("no bright", "no flash: lights not bright/coloured enough"),
                      ("not at an emergency", "no flash: rhythm/depth tests"), ("never go dark", "no flash: rhythm/depth tests"),
                      ("drift", "no flash: drift rule"), ("belong to an overlapping", "no flash: lamps given to an overlapping car")):
        if key in r:
            return name
    return "no flash: other"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("run", help="folder with <clip>.debug.jsonl")
    ap.add_argument("--clips", default=None, help="file with one clip name per line (default: every clip with marks)")
    ap.add_argument("--real", default="", help="clip#track,... marked false but actually real emergency vehicles")
    args = ap.parse_args()
    run = Path(args.run)
    only = set(Path(args.clips).read_text().split()) if args.clips else None
    fix = {(x.split("#")[0], int(x.split("#")[1])) for x in args.real.split(",") if "#" in x}
    by = collections.defaultdict(list)
    for name in git("ls-tree", "--name-only", "origin/backend", "results/feedback/").split():
        by[Path(name).name.split("__")[0]].append(name)
    hit, miss, false_alerts, worst = 0, collections.Counter(), collections.Counter(), collections.Counter()
    for clip in sorted(by):
        dbg = run / (clip + ".debug.jsonl")
        if (only is not None and clip not in only) or not dbg.exists():
            continue
        frames = [json.loads(line) for line in dbg.open(encoding="utf-8")]
        for mark in json.loads(git("show", "origin/backend:" + sorted(by[clip])[-1]))["marks"]:
            if not mark.get("frames") or mark.get("verdict") is None:
                continue
            real = mark["verdict"] == "emergency" or (clip, mark["track_id"]) in fix
            for f in mark["frames"]:
                if f["frame"] >= len(frames):
                    continue
                d = frames[f["frame"]]
                v = max(d["vehicles"] + d["candidates"], key=lambda x: iou(x["box_2d"], f["box_2d"]), default=None)
                v = v if v is not None and iou(v["box_2d"], f["box_2d"]) >= 0.3 else None
                alerted = v is not None and any(x is v for x in d["vehicles"])
                if real:
                    if alerted:
                        hit += 1
                    else:
                        miss[why_missed(v)] += 1
                elif alerted:
                    false_alerts[mark["verdict"]] += 1
                    worst[clip] += 1
    total = hit + sum(miss.values())
    if not total:
        print("no marked real emergency vehicle frames in %s" % run)
        return 1
    print("Real emergency-vehicle frames: %d, alerted %d (%.1f%%)" % (total, hit, 100.0 * hit / total))
    for name, n in miss.most_common():
        print("  not alerted: %-52s %6d  (%4.1f%%)" % (name, n, 100.0 * n / total))
    fa = sum(false_alerts.values())
    print("Alerted frames on vehicles marked false: %d" % fa)
    for name, n in false_alerts.most_common():
        print("  %-20s %6d  (%2.0f%%)" % (name, n, 100.0 * n / max(fa, 1)))
    print("  worst clips: " + ", ".join("%s %d" % x for x in worst.most_common(8)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
