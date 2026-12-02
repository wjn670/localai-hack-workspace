"""Simulates a certainty-hysteresis lock on finished runs, without touching ai/ (Kacper's idea).

A vehicle LOCKS once its certainty stayed >= --in for --in-s seconds (short dips only pause the
count, a dip longer than --gap-s resets it). A locked vehicle is reported while it is seen and its
certainty stays above --keep; it unlocks after --release-s below --keep, or when its track is gone
(no alert in the air). Everything the run already reported stays reported; the pipeline's hard rules
(HARD: looks like an ordinary vehicle, bonnet, windscreen, building) always win over the lock.

    python scratch/lock_sim.py <run folder> <out root> in=0.8,in_s=1.5 in=0.6,in_s=2.0,keep=0.2 ...
    python backend/check_marks.py <run folder> <out root>/<variant> ...

Writes <out root>/<variant>/<clip>.debug.jsonl (+ .jsonl copied). Variant name = its settings.
"""
import json
import shutil
import sys
from pathlib import Path

DEFAULTS = {"in": 0.8, "in_s": 1.5, "gap_s": 0.3, "keep": 0.3, "release_s": 1.0}
# Hard rules of the pipeline (looks gate, bonnet, windscreen, building): a vehicle they reject in a
# frame never counts towards a lock and is never reported by it in that frame.
HARD = ("flashes, but looks like an ordinary", "box wider than", "flashing light low in the frame",
        "flashing light stays put", "huge box")


def simulate(lines, p):
    state = {}  # track_id -> dict(acc, below, locked, last_hi_t, last_t)
    out, prev_t = [], None
    for line in lines:
        d = json.loads(line)
        t = d["t"]
        dt = 0.0 if prev_t is None else max(t - prev_t, 0.0)
        prev_t = t
        present = {v["track_id"]: v for v in d["vehicles"] + d["candidates"]}
        for tid in [tid for tid in state if tid not in present]:
            del state[tid]  # track gone: no alert in the air
        reported = {v["track_id"] for v in d["vehicles"]}
        for tid, v in present.items():
            s = state.setdefault(tid, {"acc": 0.0, "below": 0.0, "locked": False, "last_hi_t": -1e9})
            hard = str(v.get("reason", "")).startswith(HARD)
            c = 0.0 if hard else v["confidence"]
            if c >= p["in"]:
                s["acc"] += dt
                s["last_hi_t"] = t
            elif t - s["last_hi_t"] > p["gap_s"]:
                s["acc"] = 0.0
            if not s["locked"] and s["acc"] >= p["in_s"]:
                s["locked"], s["below"] = True, 0.0
            if s["locked"]:
                s["below"] = s["below"] + dt if c < p["keep"] else 0.0
                if s["below"] >= p["release_s"]:
                    s.update(locked=False, acc=0.0, below=0.0)
            if s["locked"] and not hard and tid not in reported:
                d["candidates"] = [x for x in d["candidates"] if x["track_id"] != tid]
                v["locked"] = True
                d["vehicles"].append(v)
        d["emergency_active"] = bool(d["vehicles"])
        out.append(json.dumps(d, separators=(",", ":")))
    return out


def main():
    run, root = Path(sys.argv[1]), Path(sys.argv[2])
    for spec in sys.argv[3:]:
        p = dict(DEFAULTS)
        for item in filter(None, spec.split(",")):
            k, _, val = item.partition("=")
            p[k.strip()] = float(val)
        name = "sim_" + spec.replace("=", "").replace(",", "_")
        dest = root / name
        dest.mkdir(parents=True, exist_ok=True)
        for f in sorted(run.glob("*.debug.jsonl")):
            lines = f.read_text(encoding="utf-8").splitlines()
            (dest / f.name).write_text("\n".join(simulate(lines, p)) + "\n", encoding="utf-8")
            spec_file = f.with_name(f.name.replace(".debug.jsonl", ".jsonl"))
            if spec_file.is_file():
                shutil.copy(spec_file, dest / spec_file.name)
        print(dest.as_posix())


if __name__ == "__main__":
    main()
