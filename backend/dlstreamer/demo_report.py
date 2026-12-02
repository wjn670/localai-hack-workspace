#!/usr/bin/env python3
"""Summaries for backend/dlstreamer/demo.sh, from the runs' JSONL files (standard library only).

    python3 backend/dlstreamer/demo_report.py summary <run dir> <clip>
    python3 backend/dlstreamer/demo_report.py bench <out dir> <clip> <run> [<run> ...]
    python3 backend/dlstreamer/demo_report.py record <out dir> <clip> [<clip> ...]

summary: one video: frames, alert share, first alert, processing FPS, devices, spec JSONL check.
bench:   one video, several runs (devices): FPS, real-time factor, wall time (<out dir>/times.txt).
record:  several videos: what each should do (data/labels/<clip>.json) against what it did.
"""
from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPEC_KEYS = {"emergency_active", "vehicles"}
VEHICLE_KEYS = {"confidence", "box_2d", "lightbar_box_2d"}


def load(run: Path, clip: str):
    """(debug rows, spec rows) of one run, or (None, None) when it has no output."""
    debug, spec = run / (clip + ".debug.jsonl"), run / (clip + ".jsonl")
    if not debug.is_file():
        return None, None
    rows = [json.loads(line) for line in debug.open(encoding="utf-8") if line.strip()]
    specs = [json.loads(line) for line in spec.open(encoding="utf-8") if line.strip()] if spec.is_file() else []
    return rows, specs


def spec_ok(rows: list, specs: list) -> bool:
    """The jury's format: one object per frame, only the agreed keys."""
    return (len(specs) == len(rows) and all(set(s) == SPEC_KEYS for s in specs)
            and all(set(v) <= VEHICLE_KEYS and "box_2d" in v for s in specs for v in s["vehicles"]))


def stats(rows: list) -> dict:
    alerts = [r for r in rows if r["emergency_active"]]
    fps = [r["fps"] for r in rows if r.get("fps", 0) > 0]
    video_fps = (len(rows) - 1) / rows[-1]["t"] if len(rows) > 1 and rows[-1]["t"] > 0 else 0.0
    return {"frames": len(rows), "alerts": len(alerts), "share": len(alerts) / max(len(rows), 1),
            "first": alerts[0]["t"] if alerts else None, "fps": statistics.median(fps) if fps else 0.0,
            "video_fps": video_fps,
            "devices": ", ".join("%s: %s" % kv for kv in rows[-1].get("devices", {}).items()) if rows else ""}


def expected(clip: str):
    """True = an active emergency vehicle should be alerted, False = must stay quiet, None = no label."""
    path = ROOT / "data" / "labels" / (clip + ".json")
    if not path.is_file():
        return None
    label = json.loads(path.read_text(encoding="utf-8"))
    return not label.get("no_event", False) and any(e.get("kind") == "active" for e in label.get("events", []))


def summary(run: Path, clip: str) -> int:
    rows, specs = load(run, clip)
    if rows is None:
        print("   no output in %s" % run)
        return 1
    s = stats(rows)
    first = "%.1f s" % s["first"] if s["first"] is not None else "never"
    print("   %d frames, emergency active in %d (%.0f%%), first alert %s" % (s["frames"], s["alerts"],
                                                                         100 * s["share"], first))
    print("   %.0f FPS (video %.0f fps), %s" % (s["fps"], s["video_fps"], s["devices"]))
    print("   jury JSONL: %s" % ("OK" if spec_ok(rows, specs) else "WRONG FORMAT"))
    return 0


def bench(out: Path, clip: str, runs: list) -> int:
    times_file = out / "times.txt"
    times = {}
    if times_file.is_file():
        times = {k: int(v) / 1000.0 for k, v in (line.split() for line in times_file.read_text().splitlines()
                                                    if line.strip())}
    print("clip %s" % clip)
    print("%-11s %7s %9s %10s %8s %8s  %s" % ("run", "frames", "proc FPS", "real time", "wall s", "alerts", "devices"))
    video_fps = 0.0
    for run in runs:
        rows, _ = load(out / run, clip)
        if rows is None:
            print("%-11s  no output (see %s/%s.log)" % (run, out, run))
            continue
        s = stats(rows)
        video_fps = video_fps or s["video_fps"]
        print("%-11s %7d %9.1f %9.1fx %8.1f %8d  %s" % (run, s["frames"], s["fps"],
                                                       s["fps"] / s["video_fps"] if s["video_fps"] else 0.0,
                                                       times.get(run, 0.0), s["alerts"], s["devices"]))
    print()
    if video_fps:
        print("video %.1f fps; real time = processing FPS / video FPS (1.0x = keeps up live)" % video_fps)
    print("wall s = whole command incl. container start and H.264 writing")
    return 0


def record(out: Path, clips: list) -> int:
    print("%-34s %-9s %8s %10s %6s %6s  %s" % ("clip", "should", "alerted", "first", "FPS", "JSONL", "verdict"))
    bad = 0
    for clip in clips:
        rows, specs = load(out, clip)
        should = expected(clip)
        want = {True: "alert", False: "quiet", None: "?"}[should]
        if rows is None:
            print("%-34s %-9s  no output (see %s/%s.log)" % (clip, want, out, clip))
            bad += 1
            continue
        s = stats(rows)
        if should is True:
            verdict = "OK" if s["alerts"] else "CHECK: never alerted"
        elif should is False:
            verdict = "OK" if not s["alerts"] else "CHECK: %d alert frames on a trap" % s["alerts"]
        else:
            verdict = "no label: watch it"
        ok = spec_ok(rows, specs)
        bad += verdict != "OK" or not ok
        print("%-34s %-9s %7.0f%% %10s %6.0f %6s  %s" % (
            clip, want, 100 * s["share"], "%.1f s" % s["first"] if s["first"] is not None else "-",
            s["fps"], "OK" if ok else "WRONG", verdict))
    print()
    print("videos: %s/<clip>.mp4 (backup for the stage)" % out)
    return 1 if bad else 0


def main() -> int:
    if len(sys.argv) < 4 or sys.argv[1] not in ("summary", "bench", "record"):
        print(__doc__)
        return 2
    mode, out = sys.argv[1], Path(sys.argv[2])
    if mode == "summary":
        return summary(out, sys.argv[3])
    if mode == "bench":
        return bench(out, sys.argv[3], sys.argv[4:])
    return record(out, sys.argv[3:])


if __name__ == "__main__":
    sys.exit(main())
