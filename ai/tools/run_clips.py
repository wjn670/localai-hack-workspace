#!/usr/bin/env python3
"""Runs the pipeline on every clip in data/clips/ and compares with D's expected results.

    python ai/tools/run_clips.py                 # tune clips only (default)
    python ai/tools/run_clips.py --split test    # the locked test clips: final check only, never tune on them
    python ai/tools/run_clips.py --only pl_      # clips whose name contains "pl_"
    python ai/tools/run_clips.py --publish --name "lamp geometry rules"   # + commit results for C and D

--upload sends <clip>.mp4 (with --video), .jsonl and .debug.jsonl to the team Nextcloud /outputs/
folder (link from EVD_CLIPS_SHARE in the environment or .env, same as backend/dlstreamer/try.sh),
so C and D can review the newest outputs:
    python ai/tools/run_clips.py --video --upload --publish --name "what changed"

--publish writes results/latest/ (summary, per-clip JSON for the viewer and eval/score.py),
appends one line to results/history.csv, then commits and pushes the current branch.
Clips listed in data/excluded_clips.txt are never run.

Expected results: exact labels from data/labels/<clip>.json (the Pulse labeller's files) when they
exist, otherwise D's approximate table in data/clips.md. Exact scores come from eval/score.py.
Per-frame outputs go to outputs/ (<clip>.jsonl + <clip>.debug.jsonl), ready for the viewer.
"""
from __future__ import annotations

import argparse
import csv
import datetime
import gzip
import json
import os
import shutil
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
    if exp and exp.get("exact"):
        # Frame counts against exact labels, for the totals (precision, recall, false alarms per hour).
        truth = [any(a <= t <= b for a, b in exp["windows"]) for t in times]
        result["tp"] = sum(1 for on, y in zip(active, truth) if on and y)
        result["fp"] = sum(1 for on, y in zip(active, truth) if on and not y)
        result["fn"] = sum(1 for on, y in zip(active, truth) if not on and y)
        result["dt"] = dt
        result["neg_s"] = sum(1 for y in truth if not y) * dt
        result["false_alarm_events"] = sum(1 for a, b in spans if not any(a < e1 and b > e0 for e0, e1 in exp["windows"]))
        delays = []
        for e0, e1 in exp["windows"]:
            first = next((t for t, on in zip(times, active) if on and e0 <= t <= e1), None)
            delays.append(None if first is None else first - e0)
        result["alert_delays"] = delays
    return result


def read_excluded(path: Path) -> Dict[str, str]:
    """data/excluded_clips.txt: 'name # reason' per line."""
    found = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            name, _, reason = line.partition("#")
            if name.strip():
                found[name.strip()] = reason.strip()
    return found


def totals(results: List[dict]) -> Optional[dict]:
    exact = [r for r in results if "tp" in r]
    if not exact:
        return None
    tp = sum(r["tp"] for r in exact); fp = sum(r["fp"] for r in exact); fn = sum(r["fn"] for r in exact)
    precision = tp / max(tp + fp, 1); recall = tp / max(tp + fn, 1)
    delays = [d for r in exact for d in r["alert_delays"]]
    caught = sorted(d for d in delays if d is not None)
    neg_h = sum(r["neg_s"] for r in exact) / 3600.0
    fa_s = sum(r["fp"] * r["dt"] for r in exact)
    fa_events = sum(r["false_alarm_events"] for r in exact)
    return {"clips": len(exact), "precision": precision, "recall": recall,
            "f1": 2 * precision * recall / max(precision + recall, 1e-9),
            "false_alarm_s": fa_s, "minutes_without_emergency": neg_h * 60,
            "false_alarm_s_per_hour": fa_s / max(neg_h, 1e-9), "false_alarms": fa_events,
            "false_alarms_per_hour": fa_events / max(neg_h, 1e-9),
            "events": len(delays), "events_caught": len(caught),
            "alert_delay_median_s": caught[len(caught) // 2] if caught else None}


def publish(results: List[dict], tot: Optional[dict], out: Path, name: str, split: str, extra: List[str],
            summary_text: str) -> None:
    """Results into the repo for C (viewer, eval) and D (pitch numbers), then commit and push."""
    def git(*a):
        return subprocess.run(["git", "-C", str(ROOT)] + list(a), capture_output=True, text=True)
    commit = git("rev-parse", "--short", "HEAD").stdout.strip()
    branch = git("rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    latest = ROOT / "results" / "latest"
    shutil.rmtree(latest, ignore_errors=True)
    (latest / "clips").mkdir(parents=True)
    meta = {"name": name, "when": now, "code_commit": commit, "branch": branch, "split": split,
            "options": " ".join(extra), "totals": tot, "clips": results}
    (latest / "summary.json").write_text(json.dumps(meta, indent=1, default=str))
    (latest / "summary.txt").write_text("%s | %s | code %s (%s) | %s\n\n%s" % (name, now, commit, branch, " ".join(extra), summary_text))
    for r in results:
        src = out / (r["clip"] + ".jsonl")
        if src.exists():
            shutil.copy(src, latest / "clips" / src.name)
        dbg = out / (r["clip"] + ".debug.jsonl")
        if dbg.exists():
            with open(dbg, "rb") as f_in, gzip.open(latest / "clips" / (dbg.name + ".gz"), "wb") as f_out:
                shutil.copyfileobj(f_in, f_out)
    history = ROOT / "results" / "history.csv"
    new = not history.exists()
    with open(history, "a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["when", "name", "code_commit", "branch", "split", "options", "clips", "precision", "recall",
                        "f1", "false_alarm_s_per_hour", "false_alarms_per_hour", "events_caught", "events",
                        "alert_delay_median_s"])
        t = tot or {}
        w.writerow([now, name, commit, branch, split, " ".join(extra), t.get("clips"),
                    "%.3f" % t.get("precision", 0), "%.3f" % t.get("recall", 0), "%.3f" % t.get("f1", 0),
                    "%.0f" % t.get("false_alarm_s_per_hour", 0), "%.0f" % t.get("false_alarms_per_hour", 0),
                    t.get("events_caught"), t.get("events"),
                    "" if t.get("alert_delay_median_s") is None else "%.2f" % t["alert_delay_median_s"]])
    git("add", "results")
    msg = "Results: %s (code %s, %s clips)\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" % (
        name, commit, split)
    c = git("commit", "-m", msg)
    p = git("push", "-q", "origin", branch)
    print("\npublished to results/latest + results/history.csv, pushed to %s: %s" % (
        branch, "ok" if p.returncode == 0 else (c.stdout + c.stderr + p.stderr).strip()[:300]))


def share_url() -> str:
    """Team Nextcloud share link: EVD_CLIPS_SHARE from the environment, else from .env."""
    url = os.environ.get("EVD_CLIPS_SHARE", "")
    env = ROOT / ".env"
    if not url and env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if line.startswith("EVD_CLIPS_SHARE="):
                url = line.split("=", 1)[1].strip()
    return url


def upload(results: List[dict], out: Path, video: bool) -> None:
    """PUT each clip's outputs into /outputs/ of the public share (token = login, empty password)."""
    url = share_url()
    if "/s/" not in url:
        print("upload skipped: set EVD_CLIPS_SHARE=https://.../s/<token> in .env (same link as try.sh)")
        return
    base = url.split("/s/")[0] + "/public.php/webdav/outputs"
    token = url.split("/s/")[1].split("/")[0].split("?")[0].split("#")[0]
    auth = ["-u", token + ":"]
    subprocess.run(["curl", "-s", "-m", "20", "-X", "MKCOL"] + auth + [base + "/"], capture_output=True)
    sent, failed = 0, []
    for r in results:
        names = [r["clip"] + ".jsonl", r["clip"] + ".debug.jsonl"] + ([r["clip"] + ".mp4"] if video else [])
        for name in names:
            path = out / name
            if not path.exists():
                continue
            ok = subprocess.run(["curl", "-s", "-f", "-m", "600", "-T", str(path)] + auth + [base + "/" + name],
                                capture_output=True).returncode == 0
            sent += ok
            if not ok:
                failed.append(name)
    print("uploaded %d file(s) to the share's /outputs/%s" % (sent, "" if not failed else "; FAILED: " + ", ".join(failed)))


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
    ap.add_argument("--upload", action="store_true", help="upload outputs to the team Nextcloud /outputs/ folder")
    ap.add_argument("--publish", action="store_true", help="save results to results/ and commit + push them")
    ap.add_argument("--name", default="test run", help="short description of what changed (for --publish)")
    args, extra = ap.parse_known_args()

    expectations = read_expectations(ROOT / "data" / "clips.md")
    expectations.update(read_label_files(ROOT / "data" / "labels"))  # exact labels win
    excluded = read_excluded(ROOT / "data" / "excluded_clips.txt")
    clips = sorted(Path(args.clips).glob("*.mp4"))
    chosen = []
    for clip in clips:
        if clip.stem in excluded:
            continue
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
    tot = totals(results)
    lines = []
    if tot:
        lines.append("TOTAL over %d clips with exact labels (frames):" % tot["clips"])
        lines.append("   precision %.2f   recall %.2f   F1 %.2f" % (tot["precision"], tot["recall"], tot["f1"]))
        lines.append("   false alarm: %.0f s over %.1f min without emergency = %.0f s per hour, %d separate false alarms (%.0f per hour)" % (
            tot["false_alarm_s"], tot["minutes_without_emergency"], tot["false_alarm_s_per_hour"],
            tot["false_alarms"], tot["false_alarms_per_hour"]))
        if tot["events"]:
            lines.append("   events caught %d / %d, alert delay median %s (from the labelled first flash)" % (
                tot["events_caught"], tot["events"],
                "-" if tot["alert_delay_median_s"] is None else "%.2f s" % tot["alert_delay_median_s"]))
        print("\n" + "\n".join(lines))
    if excluded:
        print("excluded: %s" % ", ".join(sorted(excluded)))
    per_clip = "\n".join("%-34s %s" % (r["clip"], r.get("verdict", "-")) for r in results)
    if args.upload:
        upload(results, out, args.video)
    if args.publish:
        publish(results, tot, out, args.name, args.split, extra, "\n".join(lines) + "\n\n" + per_clip + "\n")
    if args.json:
        Path(args.json).write_text(json.dumps(results, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
