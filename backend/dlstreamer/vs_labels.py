#!/usr/bin/env python3
"""Quick check of one run against D's labels (data/labels/<clip>.json), for testing on the laptop.

    python3 backend/dlstreamer/vs_labels.py outputs/gst/<clip>.debug.jsonl

Prints when the alert came, how much of each labelled event was covered and where the false
alarms are (seconds), so A gets concrete evidence. Full scores (F1, FPR, TTAL) are eval/'s job.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SLACK_S = 0.5  # labels are made by hand: alerts this close to an event still count as on it


def spans(times, gap_s: float):
    """Joins sorted timestamps into [start, end] spans, splitting at gaps longer than gap_s."""
    out = []
    for t in times:
        if out and t - out[-1][1] <= gap_s:
            out[-1][1] = t
        else:
            out.append([t, t])
    return out


def fmt(spans_s) -> str:
    return ", ".join("%.1f-%.1f s" % (a, b) for a, b in spans_s) or "none"


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    debug_path = Path(sys.argv[1])
    clip = debug_path.name.replace(".debug.jsonl", "")
    rows = [json.loads(line) for line in debug_path.open(encoding="utf-8")]
    if not rows:
        print("labels: no frames in %s" % debug_path)
        return 1
    step = (rows[-1]["t"] - rows[0]["t"]) / max(len(rows) - 1, 1) or 1 / 30.0
    alert_t = [r["t"] for r in rows if r["emergency_active"]]
    print("ours:   alerts %s" % fmt(spans(alert_t, 0.5)))

    label_path = ROOT / "data" / "labels" / (clip + ".json")
    if not label_path.exists():
        print("labels: none for %s (data/labels/%s.json)" % (clip, clip))
        return 0
    label = json.loads(label_path.read_text(encoding="utf-8"))
    events = label.get("events", [])
    active = [(e["start_s"], e["end_s"]) for e in events if e["kind"] == "active"]
    others = ["%s %.1f-%.1f s" % (e["kind"], e["start_s"], e["end_s"]) for e in events if e["kind"] != "active"]
    if label.get("no_event_kind"):
        others.append(label["no_event_kind"])
    print("label:  should alert %s%s" % (fmt(active) if active else "never",
                                        ("   (traps: %s)" % ", ".join(others)) if others else ""))

    for start, end in active:
        inside = [t for t in alert_t if start - SLACK_S <= t <= end + SLACK_S]
        if not inside:
            print("  MISSED  event %.1f-%.1f s: no alert at all" % (start, end))
            continue
        covered = len(inside) * step / max(end - start, step)
        print("  event %.1f-%.1f s: first alert after %.1f s, alert on %d%% of it"
              % (start, end, max(inside[0] - start, 0.0), round(min(covered, 1.0) * 100)))

    false_t = [t for t in alert_t if not any(a - SLACK_S <= t <= b + SLACK_S for a, b in active)]
    if false_t:
        print("  FALSE ALARMS %.1f s in total: %s" % (len(false_t) * step, fmt(spans(false_t, 0.5))))
    else:
        print("  no false alarms")
    return 0


if __name__ == "__main__":
    sys.exit(main())
