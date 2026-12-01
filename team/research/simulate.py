"""Apply candidate rules to an existing run's debug output (per vehicle, per track), write the
filtered run to a temp folder, score it with the honest scorer."""
import json, sys, shutil, tempfile
from pathlib import Path
ROOT, RUN = Path(sys.argv[1]), Path(sys.argv[2])
sys.path.insert(0, str(ROOT))
from ai.tools.truth_score import score
from ai.tools.run_clips import read_excluded, read_label_files
truth = json.loads((ROOT / "data/vehicle_truth.json").read_text())
labels = read_label_files(ROOT / "data/labels"); excl = read_excluded(ROOT / "data/excluded_clips.txt")
clips = {p.name[:-len(".debug.jsonl")]: [json.loads(l) for l in p.open()] for p in RUN.glob("*.debug.jsonl")}

def lb_w(v):
    l, b = v.get("lightbar_box_2d"), v["box_2d"]
    return (l[2] - l[0]) / max(b[2] - b[0], 1) if l else 0.0

def run(name, keep, persist=0.0):
    tmp = Path(tempfile.mkdtemp())
    for clip, frames in clips.items():
        since = {}
        with open(tmp / (clip + ".debug.jsonl"), "w") as f:
            for fr in frames:
                vs = [v for v in fr["vehicles"] if keep(v)]
                ids = {v["track_id"] for v in vs}
                since = {i: since.get(i, fr["t"]) for i in ids}
                vs = [v for v in vs if fr["t"] - since[v["track_id"]] >= persist]
                f.write(json.dumps({"t": fr["t"], "vehicles": vs}) + "\n")
    s = score(tmp, truth, labels, excl); shutil.rmtree(tmp)
    print("%-52s caught %4.0f%%  wrong car %4.0f%%  FA %5.0f s/h  P %.2f  F1 %.3f" % (
        name, 100 * s["caught"], 100 * s["wrong_car"], s["false_alarm_s_per_h"], s["precision"], s["f1"]))

ALL = lambda v: True
run("baseline", ALL)
for p in (0.3, 0.5, 0.8, 1.0, 1.5):
    run("keeps flashing >= %.1f s (same vehicle)" % p, ALL, p)
for a in (0.06, 0.08, 0.10, 0.12, 0.15):
    run("lamp area >= %.2f" % a, lambda v, a=a: v["lf"].get("area", 0) >= a)
for w in (0.2, 0.3, 0.4):
    run("lightbar width >= %.1f of box" % w, lambda v, w=w: lb_w(v) >= w)
run("not red-only", lambda v: v["colors"] != ["red"])
run("not red-only unless ev model sees lights on", lambda v: v["colors"] != ["red"] or v.get("lights_on_score", 0) > 0)
for a, p in ((0.08, 0.5), (0.08, 0.8), (0.10, 0.5), (0.10, 0.8), (0.08, 1.0), (0.10, 1.0)):
    run("area >= %.2f AND keeps flashing >= %.1f s" % (a, p), lambda v, a=a: v["lf"].get("area", 0) >= a, p)
    run("area >= %.2f AND not red-only AND >= %.1f s" % (a, p), lambda v, a=a: v["lf"].get("area", 0) >= a and v["colors"] != ["red"], p)
