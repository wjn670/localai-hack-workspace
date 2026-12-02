#!/usr/bin/env python3
"""Learn from C's and D's newest marks in one command: which settings fit them best, and is the
lamp model good enough yet?

    python backend/learn.py              # ~20-40 min, tune clips in data/clips/
    python backend/learn.py --quick      # 3 variants only

1. Settings: every variant in VARIANTS replays the tune clips with the real code (same vehicle
   boxes, ai/tools/replay_sweep.py) and is scored on the marks (backend/check_marks.py), with the
   alert delay on the real vehicles. The best one that keeps every marked real vehicle, has fewer
   false alarms, catches at most 5 points less and is not later than MAX_DELAY_S is written to
   outputs/learn/suggested.yaml. config/default.yaml is not changed: that is A's call.
   Replays show about twice the alerts of a full run, so compare variants, not absolute numbers.
2. Lamp model (ai/tools/lamp_look.py): how well a model trained on the marks tells real beacons
   from false ones (AUC, 0.5 = guessing). From READY_AUC on it is worth adding to the pipeline.
   Run three ways: lamps cut from the video; lamp stacks of C's dataset (datasets/ev_dashcam_v1/,
   from Nextcloud /datasets/, skipped when not unpacked); and the same plus the teacher's labels
   of unmarked tracks at TEACHER_WEIGHT. All are judged only on C's and D's marks.
Report: outputs/learn/report.txt.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ai.tools.run_clips import read_excluded, read_label_files  # noqa: E402
from ai.tools.truth_score import same_vehicle  # noqa: E402
from backend.check_marks import check, marks  # noqa: E402

OUT = ROOT / "outputs" / "learn"
MAX_DELAY_S, READY_AUC, TEACHER_WEIGHT = 0.6, 0.8, 0.5
COUNTER = "fusion.evidence_counter=true"
VARIANTS = {  # name: overrides on top of config/default.yaml (section.key=value, comma separated)
    "today": "",
    "counter": COUNTER,
    "counter_fast": COUNTER + ",fusion.evidence_on_s=0.3,fusion.evidence_cap_s=1.0,fusion.evidence_drain=1.0",
    "counter_fast_big": COUNTER + ",fusion.evidence_on_s=0.3,fusion.evidence_cap_s=1.0,fusion.evidence_drain=1.0,"
                                  "fusion.evidence_big_lamp_weight=2.5",
    "counter_mid": COUNTER + ",fusion.evidence_on_s=0.4,fusion.evidence_cap_s=1.5,fusion.evidence_drain=0.75",
    "counter_fast_red": COUNTER + ",fusion.evidence_on_s=0.3,fusion.evidence_cap_s=1.0,fusion.evidence_drain=1.0,"
                                  "fusion.evidence_red_only_weight=0.25",
    "no_stabilize": "flash.stabilize=false",
}
QUICK = ["today", "counter", "counter_fast"]


def first_alerts(folder: Path, marked: list) -> dict:
    """{marked real vehicle: time of its first alert in this run} (None = never alerted)."""
    out, cache = {}, {}
    for n, (clip, real, frames) in enumerate(marked):
        if not real:
            continue
        if clip not in cache:
            path = folder / (clip + ".debug.jsonl")
            cache[clip] = [json.loads(line) for line in path.open(encoding="utf-8")] if path.is_file() else None
        run = cache[clip]
        if run is None:
            continue
        times = [run[i]["t"] for i, box in sorted(frames.items())
                 if i < len(run) and any(same_vehicle(box, v["box_2d"]) for v in run[i]["vehicles"])]
        out[n] = times[0] if times else None
    return out


def settings(names: list, clips: Path) -> list:
    replay = OUT / "replay"
    cmd = [sys.executable, str(ROOT / "ai" / "tools" / "replay_sweep.py"), "--clips", str(clips),
           "--out", str(replay), "--jobs", "4"]
    for name in names:
        cmd += ["--variant", name + (":" + VARIANTS[name] if VARIANTS[name] else "")]
    print("replaying %d variants (this is the long part) ..." % len(names), flush=True)
    subprocess.run(cmd, cwd=ROOT, check=True, stdout=subprocess.DEVNULL)
    truth = json.loads((ROOT / "data" / "vehicle_truth.json").read_text(encoding="utf-8"))
    labels = read_label_files(ROOT / "data" / "labels")
    excluded = read_excluded(ROOT / "data" / "excluded_clips.txt")
    marked = marks()
    base_first = first_alerts(replay / names[0], marked)
    rows = []
    for name in names:
        s = check(replay / name, marked, truth, labels, excluded)
        first = first_alerts(replay / name, marked)
        delays = [first[n] - base_first[n] for n in first if first[n] is not None and base_first.get(n) is not None]
        s["delay"] = float(np.median(delays)) if delays else 0.0
        s["name"] = name
        rows.append(s)
    return rows


def lamp_auc(extra: list = ()) -> tuple:
    """(real vehicles, AUC) from one lamp_look.py run; extra = more arguments for it."""
    result = subprocess.run([sys.executable, str(ROOT / "ai" / "tools" / "lamp_look.py"), "--clips",
                             str(ROOT / "data" / "clips")] + list(extra), cwd=ROOT, capture_output=True, text=True)
    found = re.search(r"real: (\d+) vehicles.*AUC ([\d.]+)", result.stdout)
    return found.groups() if found else None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--quick", action="store_true", help="only %s" % ", ".join(QUICK))
    ap.add_argument("--clips", type=Path, default=ROOT / "data" / "clips")
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    lines = []
    say = lambda text="": (print(text, flush=True), lines.append(text))

    marked = marks()
    say("marks: %d vehicles, %d real, from C and D" % (len(marked), sum(r for _, r, _ in marked)))
    rows = settings(QUICK if args.quick else list(VARIANTS), args.clips)
    say("\n%-18s %9s %5s %10s %7s %9s %12s %6s %7s" % ("variant", "real kept", "lost", "false left", "caught",
                                                     "wrong car", "false alarm/h", "F1", "delay"))
    for s in rows:
        say("%-18s %8.0f%% %5d %9.0f%% %6.0f%% %8.0f%% %10.0f s %6.3f %+6.2fs" % (
            s["name"], 100 * s["real_kept"], len(s["lost"]), 100 * s["false_left"], 100 * s["caught"],
            100 * s["wrong_car"], s["false_alarm_s_per_h"], s["f1"], s["delay"]))
        if s["lost"]:
            say("   lost in: %s" % ", ".join(sorted(s["lost"])))
    today = rows[0]
    fine = [s for s in rows[1:] if len(s["lost"]) <= len(today["lost"]) and s["caught"] >= today["caught"] - 0.05
            and s["false_alarm_s_per_h"] < today["false_alarm_s_per_h"] and s["delay"] <= MAX_DELAY_S]
    if fine:
        best = min(fine, key=lambda s: s["false_alarm_s_per_h"])
        say("\nbest: %s (false alarm %.0f -> %.0f s/h, F1 %.3f -> %.3f)" % (
            best["name"], today["false_alarm_s_per_h"], best["false_alarm_s_per_h"], today["f1"], best["f1"]))
        overrides = {}
        for item in filter(None, VARIANTS[best["name"]].split(",")):
            key, value = item.split("=")
            section, name = key.split(".")
            overrides.setdefault(section, {})[name] = value
        text = "# Suggested by backend/learn.py from %d marks; check with python -m pytest -q before using.\n" % len(marked)
        for section, values in overrides.items():
            text += "%s:\n" % section + "".join("  %s: %s\n" % kv for kv in values.items())
        (OUT / "suggested.yaml").write_text(text, encoding="utf-8")
        say("written: outputs/learn/suggested.yaml (copy into config/default.yaml if A agrees)")
    else:
        say("\nno variant beats today's settings under the rule (keep vehicles, fewer false alarms, "
            "caught -5 points at most, delay <= %.1f s)" % MAX_DELAY_S)

    say("\nlamp model ...")
    runs = [("from video", [])]
    if (ROOT / "datasets" / "ev_dashcam_v1" / "lamps").is_dir():
        runs += [("C's stacks", ["--stacks"]), ("C's stacks + teacher", ["--stacks", "--teacher", str(TEACHER_WEIGHT)])]
    else:
        say("C's dataset not unpacked in datasets/ev_dashcam_v1/ (Nextcloud /datasets/ev_dashcam_v1_lamps*): skipped")
    for title, extra in runs:
        auc = lamp_auc(extra)
        if not auc:
            say("lamp model %-22s no result" % title)
            continue
        real, value = int(auc[0]), float(auc[1])
        say("lamp model %-22s AUC %.2f on %d real vehicles (0.5 = guessing): %s" % (
            title, value, real, "good enough to try in the pipeline" if value >= READY_AUC
            else "not yet, needs more marked real emergency vehicles"))
    (OUT / "report.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\nreport: outputs/learn/report.txt")
    return 0


if __name__ == "__main__":
    sys.exit(main())
