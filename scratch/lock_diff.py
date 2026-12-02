"""Which vehicles did the lock add alert frames to (or take them from), and how did C/D mark them?
Usage: python lock_diff.py <base run> <lock run> <repo>"""
import collections, glob, json, sys
from pathlib import Path

base_dir, lock_dir, repo = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])


def iou(a, b):
    x1, y1, x2, y2 = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    inter = max(0, x2 - x1) * max(0, y2 - y1)
    return inter / max((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter, 1)


marks = collections.defaultdict(list)  # clip -> [(verdict, {frame: box})]
for f in sorted(glob.glob(str(repo / "results/feedback/*.json"))):
    d = json.load(open(f, encoding="utf-8"))
    for m in d["marks"]:
        frames = {x["frame"]: x["box_2d"] for x in m.get("frames", [])}
        if frames:
            marks[d["clip"]].append((m["verdict"], frames))


def verdict(clip, frame, box):
    best, name = 0.3, "unmarked"
    for v, frames in marks.get(clip, []):
        b = frames.get(frame)
        if b is not None and iou(b, box) > best:
            best, name = iou(b, box), v
    return name


def alerted(path):
    out = {}
    for i, line in enumerate(open(path, encoding="utf-8")):
        d = json.loads(line)
        out[i] = {v["track_id"]: v for v in d["vehicles"]}
    return out


added = collections.Counter()   # verdict -> frames the lock added
removed = collections.Counter()
per_track = collections.Counter()
fps = 30.0
for p in sorted(lock_dir.glob("*.debug.jsonl")):
    clip = p.name.split(".")[0]
    b, l = alerted(base_dir / p.name), alerted(p)
    for f in l:
        for tid, v in l[f].items():
            if tid not in b.get(f, {}):
                vd = verdict(clip, f, v["box_2d"])
                added[vd] += 1
                per_track[(clip, tid, vd, v.get("locked", False))] += 1
        for tid, v in b.get(f, {}).items():
            if tid not in l[f]:
                removed[verdict(clip, f, v["box_2d"])] += 1

print("alert frames ADDED by the lock, by C/D verdict:", dict(added.most_common()))
print("alert frames REMOVED by the lock, by C/D verdict:", dict(removed.most_common()))
print("\nvehicles with most added frames (clip, track, verdict, locked):")
for k, n in per_track.most_common(15):
    print("  %4d  %s" % (n, k))
