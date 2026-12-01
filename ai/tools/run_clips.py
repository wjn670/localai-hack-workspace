#!/usr/bin/env python3
"""Runs the pipeline on every clip in data/clips/ and compares with D's expected results.

    python ai/tools/run_clips.py                 # tune clips only (default)
    python ai/tools/run_clips.py --split test    # the locked test clips: final check only, never tune on them
    python ai/tools/run_clips.py --only pl_      # clips whose name contains "pl_"

Expected results: exact labels from data/labels/<clip>.json (the Pulse labeller's files) when they
exist, otherwise D's approximate table in data/clips.md. Exact scores come from eval/score.py.
Per-frame outputs go to outputs/ (<clip>.jsonl + <clip>.debug.jsonl), ready for the viewer.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[2]
TIME = r"(\d+):(\d{2})"
MARGIN_S = 2.0  # D's timestamps are approximate: alerts this close to the window count as inside


def read_expectations(path: Path) -> Dict[str, dict]:
    """Name -> {"expected": text, "split": tune/test, "windows": [(start, end)], "alert": bool or None}."""
    rows = {}
    if not path.exists():
        return rows
    for line in path.read_text(encoding="utf-8").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 5 or cells[0] in ("Name", "") or set(cells[0]) <= set("-: "):
            continue
        name, expected, split = cells[0], cells[3], cells[4].lower()
        windows = [(int(a) * 60 + int(b), int(c) * 60 + int(d))
                   for a, b, c, d in re.findall(TIME + r"\s*-\s*" + TIME, expected)]
        upper = expected.upper()
        alert: Optional[bool] = None
        if upper.startswith("NO ALERT"):
            alert = False
        elif upper.startswith("ALERT"):
            alert = True
        rows[name] = {"expected": expected, "split": split, "windows": windows, "alert": alert}
    return rows


def read_label_files(folder: Path) -> Dict[str, dict]:
    """Exact labels written by the labeller: data/labels/<clip>.json."""
    rows = {}
    for path in sorted(folder.glob("*.json")):
        try:
            d = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        events = [e for e in d.get("events", []) if e.get("kind", "active") == "active"]
        windows = [(float(e["start_s"]), float(e["end_s"])) for e in events]
        name = d.get("clip") or path.stem
        rows[name] = {"expected": "exact labels: " + (", ".join("%.1f-%.1f s" % w for w in windows) or "no event"),
                      "split": str(d.get("split", "tune")).lower(), "windows": windows,
                      "alert": bool(windows) and not d.get("no_event", False), "exact": True}
    return rows


def intervals(times: List[float], flags: List[bool]) -> List[Tuple[float, float]]:
    spans, start = [], None
    for t, on in zip(times, flags):
        if on and start is None:
            start = t
        if not on and start is not None:
            spans.append((start, t))
            start = None
    if start is not None:
        spans.append((start, times[-1]))
    return spans


def summarise(name: str, debug_path: Path, exp: Optional[dict]) -> dict:
    times, active, detected, states = [], [], 0, Counter()
    reasons = Counter()
    best = 0.0
    for line in debug_path.open(encoding="utf-8"):
        d = json.loads(line)
        times.append(d["t"])
        active.append(d["emergency_active"])
        everyone = d["vehicles"] + d["candidates"]
        detected += bool(everyone)
        for v in everyone:
            states[v["state"]] += 1
            best = max(best, v["certainty"])
            if v["state"] == "NONE":
                reasons[v["reason"].split(",")[0][:40]] += 1
    dt = (times[-1] - times[0]) / max(len(times) - 1, 1) if len(times) > 1 else 0.0
    spans = intervals(times, active)
    alert_s = sum(active) * dt
    result = {"clip": name, "frames": len(times), "duration": times[-1] if times else 0.0,
              "spans": spans, "alert_s": alert_s, "with_vehicles": detected / max(len(times), 1),
              "best_certainty": best, "states": dict(states), "top_reasons": reasons.most_common(3)}
    if exp:
        result.update(expected=exp["expected"], split=exp["split"])
        margin = 0.0 if exp.get("exact") else MARGIN_S
        inside = [False] * len(times)
        for i, t in enumerate(times):
            inside[i] = any(a - margin <= t <= b + margin for a, b in exp["windows"])
        if exp["alert"] is False:
            result["verdict"] = "OK (quiet)" if alert_s == 0 else "FALSE ALARM %.1f s" % alert_s
        elif exp["alert"] is True and exp["windows"]:
            core = [i for i, t in enumerate(times) if any(a <= t <= b for a, b in exp["windows"])]
            hit = sum(active[i] for i in core) / max(len(core), 1)
            outside = sum(1 for i, on in enumerate(active) if on and not inside[i]) * dt
            first = next((times[i] for i in core if active[i]), None)
            start = exp["windows"][0][0]
            result["coverage"] = hit
            result["outside_s"] = outside
            result["verdict"] = ("MISSED" if hit == 0 else "covered %d%%" % round(100 * hit)) + \
                ("" if first is None else ", first alert %+.1f s vs D's start" % (first - start)) + \
                ("" if outside < 0.5 else ", %.1f s alert outside the window" % outside)
        elif exp["alert"] is True:
            result["verdict"] = "alerted %.1f s (no window in clips.md)" % alert_s if alert_s else "MISSED"
        else:
            result["verdict"] = "check by eye (%.1f s alert)" % alert_s
    return result


def run_one(clip: Path, out: Path, video: bool, extra: List[str]) -> Tuple[Path, float, str]:
    cmd = [sys.executable, str(ROOT / "backend" / "run_dev.py"), str(clip), "--out", str(out)] + extra
    if not video:
        cmd.append("--no-video")
    start = time.perf_counter()
    proc = subprocess.run(cmd, capture_output=True, text=True)
    return clip, time.perf_counter() - start, (proc.stdout + proc.stderr) if proc.returncode else ""


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--clips", default=str(ROOT / "data" / "clips"))
    ap.add_argument("--out", default=str(ROOT / "outputs"))
    ap.add_argument("--split", default="tune", help="tune, test or all")
    ap.add_argument("--only", default=None, help="only clips whose name contains this text")
    ap.add_argument("--video", action="store_true", help="also write annotated videos (slower)")
    ap.add_argument("--jobs", type=int, default=3, help="clips processed at the same time")
    ap.add_argument("--summary-only", action="store_true", help="don't run, just summarise existing outputs")
    ap.add_argument("--json", default=None, help="also write the summary to this JSON file")
    args, extra = ap.parse_known_args()

    expectations = read_expectations(ROOT / "data" / "clips.md")
    expectations.update(read_label_files(ROOT / "data" / "labels"))  # exact labels win
    clips = sorted(Path(args.clips).glob("*.mp4"))
    chosen = []
    for clip in clips:
        exp = expectations.get(clip.stem)
        split = exp["split"] if exp else "unknown"
        if args.split != "all" and split != args.split and not (split == "unknown" and args.split == "tune"):
            continue
        if args.only and args.only not in clip.stem:
            continue
        chosen.append(clip)
    if not chosen:
        print("No clips selected in %s (split=%s)." % (args.clips, args.split))
        return 1

    out = Path(args.out)
    if not args.summary_only:
        print("Running %d clip(s), %d at a time..." % (len(chosen), args.jobs), flush=True)
        with ThreadPoolExecutor(max_workers=args.jobs) as pool:
            for clip, seconds, error in pool.map(lambda c: run_one(c, out, args.video, extra), chosen):
                print("  %-34s %5.0f s%s" % (clip.stem, seconds, "  ERROR:\n" + error if error else ""), flush=True)

    results = []
    for clip in chosen:
        debug = out / (clip.stem + ".debug.jsonl")
        if debug.exists():
            results.append(summarise(clip.stem, debug, expectations.get(clip.stem)))

    print()
    for r in results:
        spans = ", ".join("%.1f-%.1f" % s for s in r["spans"][:6]) + (" ..." if len(r["spans"]) > 6 else "")
        print("%s  [%s]" % (r["clip"], r.get("split", "?")))
        print("   expected: %s" % r.get("expected", "(not in clips.md)"))
        print("   ours:     %s" % (spans or "no alert"))
        print("   verdict:  %s" % r.get("verdict", "-"))
        print("   vehicles in %d%% of frames, best certainty %.2f, idle reasons: %s" % (
            round(100 * r["with_vehicles"]), r["best_certainty"],
            "; ".join("%s (%d)" % kv for kv in r["top_reasons"])))
    if args.json:
        Path(args.json).write_text(json.dumps(results, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
