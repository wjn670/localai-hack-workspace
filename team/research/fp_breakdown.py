"""Where do false-alarm frames come from? Per clip, per alerted track: time span, colours, Hz,
position, type, features. Also: is the FP track the same one that alerts inside the event?"""
import json, sys
from collections import defaultdict
from pathlib import Path
ROOT = Path(sys.argv[1]); OUT = ROOT / "outputs/feat"
sys.path.insert(0, str(ROOT))
from ai.tools.run_clips import read_excluded, read_label_files
labels = read_label_files(ROOT / "data/labels"); excl = read_excluded(ROOT / "data/excluded_clips.txt")
allrows = []
for dbg in sorted(OUT.glob("*.debug.jsonl")):
    clip = dbg.name[:-len(".debug.jsonl")]
    lab = labels.get(clip)
    if clip in excl or not lab or lab.get("split") != "tune": continue
    win = lab["windows"]
    frames = [json.loads(l) for l in dbg.open()]
    dt = (frames[-1]["t"] - frames[0]["t"]) / max(len(frames) - 1, 1)
    tracks = defaultdict(lambda: {"fp": 0, "tp": 0, "t": [], "rows": []})
    for f in frames:
        truth = any(a <= f["t"] <= b for a, b in win)
        for v in f["vehicles"]:
            tr = tracks[v["track_id"]]
            tr["tp" if truth else "fp"] += 1
            tr["t"].append(f["t"])
            tr["rows"].append((truth, v, f["t"], f.get("candidates", [])))
    tp_tracks = {tid for tid, tr in tracks.items() if tr["tp"] > 0}
    fp_total = sum(tr["fp"] for tr in tracks.values())
    if fp_total == 0: continue
    print("\n== %s  windows=%s  FP %.1f s" % (clip, [(round(a,1), round(b,1)) for a, b in win], fp_total * dt))
    for tid, tr in sorted(tracks.items(), key=lambda kv: -kv[1]["fp"])[:5]:
        if tr["fp"] == 0: continue
        fps = [v for truth, v, t, _ in tr["rows"] if not truth]
        ts = [t for truth, v, t, _ in tr["rows"] if not truth]
        cols = defaultdict(int)
        for v in fps: cols["/".join(v["colors"])] += 1
        mean = lambda k: sum(v["lf"].get(k, 0) or 0 for v in fps) / len(fps)
        hz = sorted(v["flash_hz"] for v in fps)[len(fps)//2]
        bw = sorted(v["box_2d"][2]-v["box_2d"][0] for v in fps)[len(fps)//2]
        typ = defaultdict(int)
        for v in fps: typ[v["vehicle_type"] or "-"] += 1
        print("  track %3d: FP %5.1f s (%.1f-%.1f s) TP %5.1f s %s | colours %s | Hz %.1f | box w %dpx | rel_y %.2f area %.2f core %.2f sharp %.2f gcorr %.2f alt %.0f%% | type %s | motion %s" % (
            tid, tr["fp"]*dt, min(ts), max(ts), tr["tp"]*dt, "(also true track)" if tid in tp_tracks else "",
            dict(cols), hz, bw, mean("rel_y"), mean("area"), mean("core"), mean("sharpness"), mean("global_corr"),
            100*sum(1 for v in fps if v["lf"].get("alternating"))/len(fps), dict(typ),
            max(set(v["motion"] for v in fps), key=[v["motion"] for v in fps].count)))
        allrows.append((clip, tid, tr["fp"]*dt, tid in tp_tracks))
tot = sum(r[2] for r in allrows)
same = sum(r[2] for r in allrows if r[3])
print("\nFP seconds in top tracks: %.1f, of which on a track that ALSO alerts inside the event: %.1f (%.0f%%)" % (tot, same, 100*same/max(tot,1e-9)))
