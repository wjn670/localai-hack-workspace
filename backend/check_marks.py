#!/usr/bin/env python3
"""Is a new version better? Scores runs against C's and D's review marks and A's vehicle truth.

    python backend/check_marks.py <baseline run folder> <new run folder> [...] [--marks <folder>] [--against <run name>]

A run folder holds <clip>.debug.jsonl (any runner: run_dev, DL Streamer, replay). The marks
(results/feedback/ on origin/backend) store boxes, so they are matched by box overlap and stay
valid for every version of the logic (--marks: read the mark files from a folder instead of git,
for a container without git). Per run:
    real kept     share of the alert frames of vehicles marked "real emergency" still alerted
    lost          marked-real vehicles kept on less than a quarter of their alert frames
    false left    share of the alert frames of vehicles marked false still alerted
    caught, wrong car, false alarm/h, F1: ai/tools/truth_score.py (tune clips)
    fps           median processing speed in the run
The last line says whether the newest run is better than the first one.
"""
from __future__ import annotations

import json
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ai.tools.run_clips import read_excluded, read_label_files  # noqa: E402
from ai.tools.truth_score import same_vehicle, score  # noqa: E402

LOST_BELOW = 0.25


def marks(folder: Path = None) -> list:
    """[(clip, is real, {frame: box})] for every marked vehicle, one mark file per clip."""
    if folder:
        files = {p.name.split("__")[0]: p.read_bytes() for p in sorted(folder.glob("*.json"))}
    else:
        git = lambda *a: subprocess.run(["git", "-C", str(ROOT)] + list(a), capture_output=True).stdout
        git("fetch", "-q", "origin", "backend")
        files = {Path(p).name.split("__")[0]: git("show", "origin/backend:" + p)
                 for p in git("ls-tree", "--name-only", "origin/backend", "results/feedback/").decode().split()
                 if p.endswith(".json")}
    out = []
    for clip, text in files.items():
        data = json.loads(text)
        for m in data["marks"]:
            frames = {f["frame"]: f["box_2d"] for f in m.get("frames", []) if f["alert"]}
            if frames:
                out.append((clip, m["verdict"] == "emergency", frames))
    return out


def alerts(folder: Path, clip: str):
    path = folder / (clip + ".debug.jsonl")
    if not path.is_file():
        return None
    frames = [json.loads(line) for line in path.open(encoding="utf-8")]
    return [[v["box_2d"] for v in f["vehicles"]] for f in frames], [f.get("fps", 0.0) for f in frames]


def check(folder: Path, marked: list, truth: dict, labels: dict, excluded: set) -> dict:
    kept = {True: [0, 0], False: [0, 0]}
    lost, fps, cache = [], [], {}
    for clip, real, frames in marked:
        if clip not in cache:
            cache[clip] = alerts(folder, clip)
            if cache[clip]:
                fps += [f for f in cache[clip][1] if f > 0]
        run = cache[clip]
        if run is None:
            continue
        boxes = run[0]
        hit = sum(1 for i, box in frames.items() if i < len(boxes) and any(same_vehicle(box, b) for b in boxes[i]))
        kept[real][0] += hit
        kept[real][1] += len(frames)
        if real and hit < LOST_BELOW * len(frames):
            lost.append(clip)
    s = score(folder, truth, labels, excluded)
    s.update(real_kept=kept[True][0] / max(kept[True][1], 1), false_left=kept[False][0] / max(kept[False][1], 1),
             lost=lost, clips=sum(1 for v in cache.values() if v), fps=float(np.median(fps)) if fps else 0.0)
    return s


def main() -> int:
    args = sys.argv[1:]
    folder = None
    if "--marks" in args:
        at = args.index("--marks")
        folder = Path(args[at + 1])
        del args[at:at + 2]
    against = None  # --against <run name>: every later row gets its own verdict against that row
    if "--against" in args:
        at = args.index("--against")
        against = args[at + 1]
        del args[at:at + 2]
    runs = [Path(p) for p in args]
    if not runs:
        print(__doc__)
        return 2
    truth = json.loads((ROOT / "data" / "vehicle_truth.json").read_text(encoding="utf-8"))
    labels = read_label_files(ROOT / "data" / "labels")
    excluded = read_excluded(ROOT / "data" / "excluded_clips.txt")
    marked = marks(folder)
    print("%d marked vehicles (%d real) from C and D" % (len(marked), sum(r for _, r, _ in marked)))
    print("%-22s %5s %9s %5s %10s %7s %9s %12s %6s %5s" % ("run", "clips", "real kept", "lost", "false left",
                                                          "caught", "wrong car", "false alarm/h", "F1", "fps"))
    results = []
    for run in runs:
        s = check(run, marked, truth, labels, excluded)
        results.append(s)
        print("%-22s %5d %8.0f%% %5d %9.0f%% %6.0f%% %8.0f%% %10.0f s %6.3f %5.1f" % (
            run.name[:22], s["clips"], 100 * s["real_kept"], len(s["lost"]), 100 * s["false_left"],
            100 * s["caught"], 100 * s["wrong_car"], s["false_alarm_s_per_h"], s["f1"], s["fps"]))
        if s["lost"]:
            print("   lost: %s" % ", ".join(sorted(set(s["lost"]))))
    def better(old: dict, new: dict) -> bool:
        return (len(new["lost"]) <= len(old["lost"]) and new["false_alarm_s_per_h"] < old["false_alarm_s_per_h"]
                and new["caught"] >= old["caught"] - 0.05)

    rule = "  (needs: no more lost vehicles, fewer false alarms, caught at most 5 points lower)"
    names = [r.name for r in runs]
    if against is not None and against in names:
        ref = names.index(against)
        print()
        for i in range(ref + 1, len(runs)):
            good = better(results[ref], results[i])
            print("%s: %s vs %s" % ("BETTER" if good else "NOT BETTER", names[i], against) + ("" if good else rule))
    elif len(results) > 1:
        # The verdict compares the last two rows (before and after on the SAME clips). The first row
        # can be an earlier check on other clips, shown for reference only.
        good = better(results[-2], results[-1])
        print("\n%s: %s" % ("BETTER" if good else "NOT BETTER", runs[-1].name) + ("" if good else rule))
    return 0


if __name__ == "__main__":
    sys.exit(main())
