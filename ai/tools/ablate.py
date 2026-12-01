#!/usr/bin/env python3
"""Which physical "trick" actually helps? Measures each rule on real labelled clips.

    python ai/tools/ablate.py --out outputs/feat          # after: run_clips.py --out outputs/feat

Reads every <clip>.debug.jsonl in --out (written with the light features `lf` per vehicle) and
the exact labels in data/labels/. For every frame we alerted on, it asks each rule: would you
have suppressed this alert? Then it reports, per rule:
    false-alarm frames removed   (good)   vs   true frames lost   (bad)
and the precision / recall / F1 the whole system would get with that rule switched on.
Frames inside a labelled event count as true, everything else as false (exact labels only).
Clips in data/excluded_clips.txt are skipped. Never run this on test clips while tuning.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Callable, Dict, List

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from ai.tools.run_clips import read_excluded, read_label_files  # noqa: E402

# Each rule gets one alerted vehicle (debug JSON entry with its `lf` features) and returns True
# to SUPPRESS that vehicle's alert. Thresholds here are starting points; the report shows the effect.
RULES: Dict[str, Callable[[dict], bool]] = {
    "tail-light pair (2 red lamps, same height, edges, in phase)":
        lambda v: v["lf"].get("pair_taillight", False),
    "red only and low on the vehicle (below roof line)":
        lambda v: v["colors"] == ["red"] and v["lf"].get("rel_y", 0) > 0.35,
    "red only, not alternating":
        lambda v: v["colors"] == ["red"] and not v["lf"].get("alternating", False),
    "no saturated lamp core (diffuse: reflection, shadow)":
        lambda v: v["lf"].get("core", 1.0) < 0.02,
    "soft on/off (not a sharp switch: flicker, shadow)":
        lambda v: v["lf"].get("sharpness", 1.0) < 0.5,
    "follows the brightness of the whole scene (tunnel lamps, exposure)":
        lambda v: v["lf"].get("global_corr", 0.0) > 0.6,
    "flashes in sync with another vehicle (reflection of one source)":
        lambda v: v["lf"].get("synced_with", 0) >= 1 and not v["lf"].get("brightest_of_synced", True),
    "lamp area too big (more than 35% of the analysed region)":
        lambda v: v["lf"].get("area", 0.0) > 0.35,
    "not recognised as an emergency vehicle by the model":
        lambda v: v.get("type_score", 0.0) < 0.3,
    "certainty below 60%":
        lambda v: v["certainty"] < 0.6,
    "certainty below 70%":
        lambda v: v["certainty"] < 0.7,
    "fewer than 5 on/off changes":
        lambda v: _transitions(v) < 5,
    "red only AND (not alternating OR low on the vehicle)":
        lambda v: v["colors"] == ["red"] and (not v["lf"].get("alternating", False) or v["lf"].get("rel_y", 0) > 0.35),
    "red only AND no saturated core":
        lambda v: v["colors"] == ["red"] and v["lf"].get("core", 1.0) < 0.1,
    # D's proposals (2026-12-01):
    "D1 roof/beltline: red only below 30% of box, untyped, not alternating":
        lambda v: v["colors"] == ["red"] and v["lf"].get("rel_y", 0) > 0.30 and v.get("type_score", 0) < 0.3
        and not v["lf"].get("alternating", False),
    "D2 untyped red only: <4 on/off, or <2.3 Hz and not alternating":
        lambda v: v["colors"] == ["red"] and v.get("type_score", 0) < 0.3
        and (_transitions(v) < 4 or (v.get("flash_hz", 0) < 2.3 and not v["lf"].get("alternating", False))),
    "D2b in-phase symmetric pair low on the vehicle":
        lambda v: v["lf"].get("pair_corr", 0) > 0.6 and v["lf"].get("rel_y", 0) > 0.30,
}

# Rules on time, not on a single frame: an alert only counts once it has lasted this long.
DEBOUNCE_S = [0.3, 0.5, 0.8]


def _transitions(v: dict) -> int:
    m = re.search(r"(\d+) on/off", v.get("reason", ""))
    return int(m.group(1)) if m else 0


def load(out: Path) -> List[dict]:
    labels = read_label_files(ROOT / "data" / "labels")
    excluded = read_excluded(ROOT / "data" / "excluded_clips.txt")
    clips = []
    for debug in sorted(out.glob("*.debug.jsonl")):
        name = debug.name[: -len(".debug.jsonl")]
        lab = labels.get(name)
        if name in excluded or lab is None or lab.get("split") != "tune":
            continue
        frames = [json.loads(line) for line in debug.open(encoding="utf-8")]
        clips.append({"name": name, "windows": lab["windows"], "frames": frames})
    return clips


def score(clips: List[dict], suppress: Callable[[dict], bool], debounce_s: float = 0.0) -> dict:
    tp = fp = fn = 0
    for clip in clips:
        since: Dict[int, float] = {}  # track id -> time its (kept) alert started
        for f in clip["frames"]:
            truth = any(a <= f["t"] <= b for a, b in clip["windows"])
            kept = [v for v in f["vehicles"] if "lf" not in v or not suppress(v)]
            ids = {v["track_id"] for v in kept}
            since = {tid: since.get(tid, f["t"]) for tid in ids}
            alert = any(f["t"] - since[tid] >= debounce_s for tid in ids)
            tp += alert and truth
            fp += alert and not truth
            fn += (not alert) and truth
    p = tp / max(tp + fp, 1)
    r = tp / max(tp + fn, 1)
    return {"tp": tp, "fp": fp, "fn": fn, "precision": p, "recall": r, "f1": 2 * p * r / max(p + r, 1e-9)}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=str(ROOT / "outputs" / "feat"))
    args = ap.parse_args()
    clips = load(Path(args.out))
    if not clips:
        print("No labelled tune clips with debug output in %s" % args.out)
        return 1
    base = score(clips, lambda v: False)
    print("%d clips. Now: precision %.2f recall %.2f F1 %.3f (alert frames: %d true, %d false)\n" % (
        len(clips), base["precision"], base["recall"], base["f1"], base["tp"], base["fp"]))
    print("%-70s %9s %9s %6s %6s %6s" % ("rule (suppresses the alert when...)", "FP gone", "TP lost", "prec", "recall", "F1"))
    ranked = []
    for name, rule in RULES.items():
        s = score(clips, rule)
        ranked.append((s["f1"], name, s))
    for f1, name, s in sorted(ranked, reverse=True):
        print("%-70s %8.0f%% %8.0f%% %6.2f %6.2f %6.3f%s" % (
            name[:70], 100 * (base["fp"] - s["fp"]) / max(base["fp"], 1), 100 * (base["tp"] - s["tp"]) / max(base["tp"], 1),
            s["precision"], s["recall"], s["f1"], "  <- helps" if s["f1"] > base["f1"] + 0.005 else ""))
    for d in DEBOUNCE_S:
        s = score(clips, lambda v: False, d)
        print("%-70s %8.0f%% %8.0f%% %6.2f %6.2f %6.3f%s" % (
            ("alert only after it lasted %.1f s" % d)[:70], 100 * (base["fp"] - s["fp"]) / max(base["fp"], 1),
            100 * (base["tp"] - s["tp"]) / max(base["tp"], 1), s["precision"], s["recall"], s["f1"],
            "  <- helps" if s["f1"] > base["f1"] + 0.005 else ""))
    # Greedy combination: add rules while F1 improves.
    chosen: List[str] = []
    best = base["f1"]
    while True:
        trial = None
        for name, rule in RULES.items():
            if name in chosen:
                continue
            combo = [RULES[n] for n in chosen] + [rule]
            s = score(clips, lambda v, combo=combo: any(r(v) for r in combo))
            if s["f1"] > best + 0.005 and (trial is None or s["f1"] > trial[0]):
                trial = (s["f1"], name, s)
        if trial is None:
            break
        best = trial[0]
        chosen.append(trial[1])
        print("\n+ %s -> precision %.2f recall %.2f F1 %.3f" % (trial[1], trial[2]["precision"], trial[2]["recall"], best))
    if not chosen:
        print("\nNo rule improves F1 on these clips.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
