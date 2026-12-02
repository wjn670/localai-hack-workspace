"""Locked vehicles: light features while locked, real (C/D 'emergency') vs the rest. AUC per feature."""
import collections, json, sys
from pathlib import Path
import numpy as np
sys.argv += []
exec(open(Path(__file__).with_name("lock_diff.py")).read().split("def alerted")[0].replace("base_dir, lock_dir, repo = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])", "lock_dir, repo = Path(sys.argv[1]), Path(sys.argv[2])"))
KEYS = ["rel_y", "area", "core", "sharpness", "blobs", "global_corr", "alternating", "lightbar_w", "conf", "type_score", "colors_both", "red_only"]
tracks = collections.defaultdict(lambda: collections.defaultdict(list))
votes = collections.defaultdict(collections.Counter)
for p in sorted(lock_dir.glob("*.debug.jsonl")):
    clip = p.name.split(".")[0]
    for f, line in enumerate(open(p, encoding="utf-8")):
        for v in json.loads(line)["vehicles"]:
            if not v.get("locked"):
                continue
            k = (clip, v["track_id"])
            votes[k][verdict(clip, f, v["box_2d"])] += 1
            lf = v.get("lf", {})
            b, lb = v["box_2d"], v.get("lightbar_box_2d")
            row = {"rel_y": lf.get("rel_y"), "area": lf.get("area"), "core": lf.get("core"), "sharpness": lf.get("sharpness"),
                   "blobs": lf.get("blobs"), "global_corr": lf.get("global_corr"), "alternating": float(bool(lf.get("alternating"))),
                   "lightbar_w": (lb[2] - lb[0]) / max(b[2] - b[0], 1) if lb else None, "conf": v["confidence"],
                   "type_score": v.get("type_score", 0), "colors_both": float(len(v.get("colors", [])) == 2),
                   "red_only": float(v.get("colors") == ["red"])}
            for key, val in row.items():
                if val is not None:
                    tracks[k][key].append(float(val))
rows = []
for k, feats in tracks.items():
    vd = votes[k].most_common(1)[0][0]
    if vd == "unmarked":
        continue
    rows.append((vd == "emergency", {key: np.median(vals) for key, vals in feats.items()}, k, vd))
real = [r for r in rows if r[0]]; false = [r for r in rows if not r[0]]
print("locked vehicles: %d real, %d false" % (len(real), len(false)))
for key in KEYS:
    a = np.array([r[1][key] for r in real if key in r[1]]); b = np.array([r[1][key] for r in false if key in r[1]])
    if len(a) and len(b):
        auc = (a[:, None] > b[None]).mean() + 0.5 * (a[:, None] == b[None]).mean()
        print("  %-12s real median %6.3f  false median %6.3f  AUC %.2f" % (key, np.median(a), np.median(b), auc))
print("\nreal locked:", sorted("%s#%d" % r[2] for r in real))
