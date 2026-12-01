"""Per alerted TRACK (not per frame): which long-term features separate true emergency vehicles
from false ones? Weighted by alert frames, AUC per feature (0.5 = useless, 1 or 0 = perfect)."""
import json, sys
from collections import defaultdict
from pathlib import Path
import numpy as np
ROOT = Path(sys.argv[1]); OUT = ROOT / "outputs/feat"
sys.path.insert(0, str(ROOT))
from ai.tools.run_clips import read_excluded, read_label_files
labels = read_label_files(ROOT / "data/labels"); excl = read_excluded(ROOT / "data/excluded_clips.txt")
rows = []
for dbg in sorted(OUT.glob("*.debug.jsonl")):
    clip = dbg.name[:-len(".debug.jsonl")]
    lab = labels.get(clip)
    if clip in excl or not lab or lab.get("split") != "tune": continue
    win = lab["windows"]
    frames = [json.loads(l) for l in dbg.open()]
    dt = float(np.median(np.diff([f["t"] for f in frames])))
    life = defaultdict(list)   # every appearance (vehicle or candidate)
    alert = defaultdict(list)
    for f in frames:
        truth = any(a <= f["t"] <= b for a, b in win)
        for v in f["vehicles"]:
            alert[v["track_id"]].append((f["t"], truth, v))
        for v in f["vehicles"] + f["candidates"]:
            life[v["track_id"]].append((f["t"], v))
    W = max(f["width"] if "width" in f else 0 for f in frames[:1]) or 1
    for tid, al in alert.items():
        ts = np.array([a[0] for a in al]); truth = np.array([a[1] for a in al]); vs = [a[2] for a in al]
        lt = [x[0] for x in life[tid]]
        lifetime = max(lt) - min(lt) + dt
        gaps = np.diff(ts) > 3 * dt
        episodes = int(gaps.sum()) + 1
        seg_lens, start = [], ts[0]
        for i, g in enumerate(gaps):
            if g: seg_lens.append(ts[i] - start + dt); start = ts[i + 1]
        seg_lens.append(ts[-1] - start + dt)
        # whole-life flashing share: frames with state CONFIRMED/HOLD or SUSPECT among all frames seen
        states = [x[1]["state"] for x in life[tid]]
        flashing_share = np.mean([s in ("CONFIRMED", "HOLD") for s in states])
        hz = np.array([v["flash_hz"] for v in vs if v["flash_hz"] > 0]) if any(v["flash_hz"] > 0 for v in vs) else np.array([0.0])
        def lb_rel(v):
            b, l = v["box_2d"], v.get("lightbar_box_2d")
            if not l: return None
            bw, bh = max(b[2]-b[0], 1), max(b[3]-b[1], 1)
            return ((l[0]+l[2])/2 - b[0]) / bw, ((l[1]+l[3])/2 - b[1]) / bh, (l[2]-l[0]) / bw
        rel = np.array([r for r in (lb_rel(v) for v in vs) if r is not None]) if vs else np.zeros((0, 3))
        blue = np.mean(["blue" in v["colors"] for v in vs])
        red_only = np.mean([v["colors"] == ["red"] for v in vs])
        bw = np.median([v["box_2d"][2] - v["box_2d"][0] for v in vs])
        typed = np.mean([v["type_score"] >= 0.3 for v in vs])
        lights_on = np.mean([v["lights_on_score"] > 0 for v in vs])
        cert = np.mean([v["certainty"] for v in vs])
        lf = lambda k: float(np.mean([float(v["lf"].get(k, 0) or 0) for v in vs]))
        rows.append(dict(clip=clip, tid=tid, n=len(vs), tp=int(truth.sum()), fp=int((~truth).sum()),
            alert_s=len(vs) * dt, lifetime=lifetime, alert_share=len(vs) * dt / lifetime, flashing_share=flashing_share,
            episodes_per_10s=episodes / max(lifetime, 1) * 10, longest_seg=max(seg_lens), hz_med=float(np.median(hz)),
            hz_iqr=float(np.subtract(*np.percentile(hz, [75, 25]))), lb_x_std=float(rel[:, 0].std()) if len(rel) > 1 else 0,
            lb_y_std=float(rel[:, 1].std()) if len(rel) > 1 else 0, lb_y=float(np.median(rel[:, 1])) if len(rel) else 0,
            lb_w=float(np.median(rel[:, 2])) if len(rel) else 0, blue=blue, red_only=red_only, box_w=bw, typed=typed,
            lights_on=lights_on, certainty=cert, core=lf("core"), sharpness=lf("sharpness"), gcorr=lf("global_corr"),
            area=lf("area"), alternating=lf("alternating"), synced=lf("synced_with"), color_switch=np.mean([vs[i]["colors"] != vs[i-1]["colors"] for i in range(1, len(vs))]) if len(vs) > 1 else 0))
# A track is "true" if most of its alert frames are inside an event.
y = np.array([r["tp"] > r["fp"] for r in rows]); w = np.array([r["n"] for r in rows], float)
print("alerted tracks: %d true (%.0f alert s), %d false (%.0f alert s)" % (y.sum(), sum(r["alert_s"] for r, t in zip(rows, y) if t), (~y).sum(), sum(r["alert_s"] for r, t in zip(rows, y) if not t)))
def wauc(x, y, w):
    pos, neg = x[y], x[~y]; wp, wn = w[y], w[~y]
    tot = 0.0
    for xi, wi in zip(pos, wp):
        tot += wi * (wn[neg < xi].sum() + 0.5 * wn[neg == xi].sum())
    return tot / (wp.sum() * wn.sum())
def wmed(x, w):
    o = np.argsort(x); c = np.cumsum(w[o]); return x[o][np.searchsorted(c, c[-1] / 2)]
print("%-18s %8s %8s %6s" % ("feature", "true", "false", "AUC"))
res = []
for k in [k for k in rows[0] if k not in ("clip", "tid", "n", "tp", "fp")]:
    x = np.array([float(r[k]) for r in rows])
    res.append((abs(wauc(x, y, w) - 0.5), k, wmed(x[y], w[y]), wmed(x[~y], w[~y]), wauc(x, y, w)))
for _, k, a, b, auc in sorted(res, reverse=True):
    print("%-18s %8.3f %8.3f %6.2f" % (k, a, b, auc))
json.dump(rows, open(Path(sys.argv[2]), "w"), default=float)
