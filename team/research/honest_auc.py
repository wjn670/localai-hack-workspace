"""Per alerted track, honest label from the by-eye truth: EV track (matched an EV box) vs not.
Then AUC per feature (weighted by alert frames)."""
import json, sys
from collections import defaultdict
import numpy as np
S = sys.argv[1]
rows = json.load(open(S + "/tracks.json"))
index = {e["tile"]: e for e in json.load(open(S + "/truth/index.json"))}
ev_t, not_t = defaultdict(set), defaultdict(set)
for line in open(S + "/truth_marks.txt"):
    if not line.strip() or line.startswith("#"): continue
    tile, status, ev, wrong = line.split(); e = index[int(tile)]
    by_n = {b["n"]: b["track_id"] for b in e["boxes"]}
    evs = set() if ev == "-" else {by_n[int(n)] for n in ev.split(",")}
    ev_t[e["clip"]] |= evs
    if wrong != "-": not_t[e["clip"]] |= {by_n[int(n)] for n in wrong.split(",")}
    if status == "ok": not_t[e["clip"]] |= {b["track_id"] for b in e["boxes"]} - evs
lab = []
for r in rows:
    if r["tid"] in ev_t[r["clip"]] and r["tid"] not in not_t[r["clip"]]: lab.append(1)
    elif r["tid"] in not_t[r["clip"]] or r["tp"] == 0: lab.append(0)   # never alerted inside an event = not the EV
    else: lab.append(-1)
lab = np.array(lab); keep = lab >= 0
R = [r for r, k in zip(rows, keep) if k]; y = lab[keep] == 1; w = np.array([r["n"] for r in R], float)
print("honest tracks: %d EV (%.0f alert s), %d not EV (%.0f alert s), %d unknown" % (y.sum(), sum(r["alert_s"] for r, t in zip(R, y) if t), (~y).sum(), sum(r["alert_s"] for r, t in zip(R, y) if not t), (lab < 0).sum()))
def wauc(x):
    pos, neg, wp, wn = x[y], x[~y], w[y], w[~y]
    return sum(wi * (wn[neg < xi].sum() + 0.5 * wn[neg == xi].sum()) for xi, wi in zip(pos, wp)) / (wp.sum() * wn.sum())
def wmed(x, ww):
    o = np.argsort(x); c = np.cumsum(ww[o]); return x[o][np.searchsorted(c, c[-1] / 2)]
res = []
for k in [k for k in R[0] if k not in ("clip", "tid", "n", "tp", "fp")]:
    x = np.array([float(r[k]) for r in R]); a = wauc(x)
    res.append((abs(a - .5), k, wmed(x[y], w[y]), wmed(x[~y], w[~y]), a))
print("%-18s %8s %8s %6s" % ("feature", "EV", "not EV", "AUC"))
for _, k, a, b, auc in sorted(res, reverse=True): print("%-18s %8.3f %8.3f %6.2f" % (k, a, b, auc))
print("\nEV tracks:", sorted((r["clip"][:18], r["tid"], round(r["alert_s"], 1)) for r, t in zip(R, y) if t)[:40])
