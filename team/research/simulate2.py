"""Evidence counter per vehicle: +1 per second while its flashing is reported, -decay per second
otherwise (never below 0, capped). Alert from `on` seconds of evidence, keep it down to `off`."""
import json, sys, shutil, tempfile
from pathlib import Path
ROOT, RUN = Path(sys.argv[1]), Path(sys.argv[2])
sys.path.insert(0, str(ROOT))
from ai.tools.truth_score import score
from ai.tools.run_clips import read_excluded, read_label_files
truth = json.loads((ROOT / "data/vehicle_truth.json").read_text())
labels = read_label_files(ROOT / "data/labels"); excl = read_excluded(ROOT / "data/excluded_clips.txt")
clips = {p.name[:-len(".debug.jsonl")]: [json.loads(l) for l in p.open()] for p in RUN.glob("*.debug.jsonl")}

def run(name, on, off, decay, cap=3.0, keep=lambda v: True, weight=lambda v: 1.0):
    tmp = Path(tempfile.mkdtemp())
    for clip, frames in clips.items():
        ev, alerted, last_t = {}, set(), None
        with open(tmp / (clip + ".debug.jsonl"), "w") as f:
            for fr in frames:
                dt = 0.0 if last_t is None else fr["t"] - last_t; last_t = fr["t"]
                seen = {v["track_id"]: v for v in fr["vehicles"] + fr["candidates"]}
                rep = {v["track_id"]: v for v in fr["vehicles"] if keep(v)}
                for tid in list(ev):
                    if tid not in seen: ev.pop(tid); alerted.discard(tid)
                out = []
                for tid in seen:
                    e = ev.get(tid, 0.0)
                    e = min(e + dt * weight(rep[tid]), cap) if tid in rep else max(e - decay * dt, 0.0)
                    ev[tid] = e
                    if e >= on: alerted.add(tid)
                    elif e < off: alerted.discard(tid)
                    if tid in alerted: out.append(seen[tid])
                f.write(json.dumps({"t": fr["t"], "vehicles": out}) + "\n")
    s = score(tmp, truth, labels, excl); shutil.rmtree(tmp)
    print("%-58s caught %4.0f%%  wrong car %4.0f%%  FA %5.0f s/h  P %.2f  F1 %.3f" % (
        name, 100 * s["caught"], 100 * s["wrong_car"], s["false_alarm_s_per_h"], s["precision"], s["f1"]))

notred = lambda v: v["colors"] != ["red"]
for on in (0.5, 0.8, 1.2):
    for decay in (0.25, 0.5, 1.0):
        run("counter: alert at %.1f s, drain %.2f/s" % (on, decay), on, 0.1, decay)
for on in (0.5, 0.8, 1.2):
    for decay in (0.25, 0.5):
        run("counter %.1f s, drain %.2f, red-only ignored" % (on, decay), on, 0.1, decay, keep=notred)
        run("counter %.1f s, drain %.2f, red-only counts half" % (on, decay), on, 0.1, decay,
            weight=lambda v: 0.5 if v["colors"] == ["red"] else 1.0)
        run("counter %.1f s, drain %.2f, big lamp x1.5 small x0.5" % (on, decay), on, 0.1, decay,
            weight=lambda v: (1.5 if v["lf"].get("area", 0) >= 0.1 else 0.5) * (0.5 if v["colors"] == ["red"] else 1.0))
