#!/usr/bin/env python3
"""Try many settings of the evidence counter and keep the one with the fewest false alarms.

    python ai/tools/tune_counter.py            # same data as feedback_filter.py: no video needed

Rule: no vehicle that C or D marked as real may (nearly) disappear: it keeps at least MIN_KEPT of
its alert frames. A second search also keeps "caught" within MAX_DROP of today's value.
Honest check: settings are chosen without one group of clips and measured on that group.
"""
from __future__ import annotations

import itertools
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from ai.tools.feedback_filter import corrected_truth, marks, runs  # noqa: E402
from ai.tools.run_clips import read_excluded, read_label_files  # noqa: E402
from ai.tools.truth_score import same_vehicle  # noqa: E402

MIN_KEPT, MAX_DROP, GROUPS = 0.25, 0.05, 5
GRID = {"on": (0.2, 0.4, 0.6, 0.8, 1.0), "off": (0.05, 0.1, 0.3), "drain": (0.1, 0.25, 0.5, 1.0),
        "fill_big": (1.0, 1.5, 2.5), "fill_small": (0.5, 1.0), "big_lamp": (0.05, 0.1), "red": (0.5, 1.0)}
PLAN = {"on": 0.8, "off": 0.1, "drain": 0.5, "fill_big": 1.5, "fill_small": 0.5, "big_lamp": 0.1, "red": 0.5}
# per clip, additive: the numbers truth_score is built from, then one pair per marked-real vehicle
SUMS = ["alert_in", "alert_out", "out_frames", "right", "wrong", "judged", "ev_frames", "caught"]


def load():
    all_runs, human = runs(), marks()
    truth = corrected_truth(all_runs, human)
    labels = read_label_files(ROOT / "data" / "labels")
    excluded = read_excluded(ROOT / "data" / "excluded_clips.txt")
    clips = []
    for name, lab in labels.items():
        if name in excluded or lab["split"] != "tune" or name not in all_runs:
            continue
        frames = all_runs[name]
        alerting = {v["track_id"] for f in frames for v in f["vehicles"]}
        tracks = defaultdict(list)  # id -> [(frame, alert, gap, lamp area, red only, box width / frame width)]
        frame_w = max([v["box_2d"][2] for f in frames for v in f["vehicles"] + f["candidates"]] + [1])
        last = {}
        for i, f in enumerate(frames):
            for alert, group in ((True, f["vehicles"]), (False, f["candidates"])):
                for v in group:
                    tid = v["track_id"]
                    gap = f["t"] - last.get(tid, f["t"])
                    last[tid] = f["t"]
                    if tid in alerting:
                        tracks[tid].append((i, alert, gap, float(v["lf"].get("area", 0) or 0) if alert else 0.0,
                                            alert and v["colors"] == ["red"],
                                            (v["box_2d"][2] - v["box_2d"][0]) / frame_w))
        sampled = []
        for tr in (t for t in truth["frames"] if t["clip"] == name and t["frame"] < len(frames)):
            sampled.append((tr, [(v["track_id"], any(same_vehicle(v["box_2d"], e) for e in tr["ev_boxes"]),
                                  tr["status"] == "ok" or any(same_vehicle(v["box_2d"], n)
                                                              for n in tr["not_ev_boxes"]))
                                 for v in frames[tr["frame"]]["vehicles"]]))
        inside = [any(a <= f["t"] <= b for a, b in lab["windows"]) for f in frames]
        real = [tid for (c, tid), is_real in human.items() if c == name and is_real and tid in alerting]
        clips.append({"name": name, "n": len(frames), "tracks": tracks, "sampled": sampled,
                      "inside": inside, "real": real})
    return clips


def shown(clip: dict, p: dict) -> set:
    """{(frame, track id)} the counter shows. With "big_w" / "big_area": a vehicle that wide (share of
    the frame) or with that big a lamp skips the counter and keeps today's alert."""
    out = set()
    for tid, events in clip["tracks"].items():
        level, on = 0.0, False
        for i, alert, gap, area, red, width in events:
            if not alert:
                level = max(level - p["drain"] * gap, 0.0)
                on = on and level >= p["off"]
                continue
            step = min(gap, 0.2)
            weight = p["fill_big"] if area >= p["big_lamp"] else p["fill_small"]
            if red:
                weight *= p["red"]
            level = min(max(level - p["drain"] * (gap - step), 0.0) + weight * step, 3.0)
            on = level >= (p["off"] if on else p["on"])
            if on or width >= p.get("big_w", 9) or area >= p.get("big_area", 9):
                out.add((i, tid))
    return out


def measure(clip: dict, keep) -> dict:
    """keep = None means today's alerts."""
    alerts = {(i, tid) for tid, ev in clip["tracks"].items() for i, alert, *_ in ev if alert}
    keep = alerts if keep is None else keep
    frames = {i for i, _ in keep}
    s = dict.fromkeys(SUMS, 0)
    for i in range(clip["n"]):
        if clip["inside"][i]:
            s["alert_in"] += i in frames
        else:
            s["out_frames"] += 1
            s["alert_out"] += i in frames
    for tr, vehicles in clip["sampled"]:
        here = [(is_ev, is_not) for tid, is_ev, is_not in vehicles if (tr["frame"], tid) in keep]
        hit = any(is_ev for is_ev, _ in here)
        bad = any(is_not and not is_ev for is_ev, is_not in here)
        if tr["ev_boxes"]:
            s["ev_frames"] += 1
            s["caught"] += hit
        if here and (hit or bad or tr["status"] == "ok"):
            s["judged"] += 1
            s["right"] += hit
            s["wrong"] += bad and not hit
    s["real"] = {"%s #%d" % (clip["name"], t): sum((i, t) in keep for i, a in alerts if a == t)
                 / max(sum(a == t for _, a in alerts), 1) for t in clip["real"]}
    return s


def total(parts: list) -> dict:
    s = {k: sum(p[k] for p in parts) for k in SUMS}
    right = s["right"] / max(s["judged"], 1)
    tp = s["alert_in"] * right
    fp = s["alert_in"] * (1 - right) + s["alert_out"]
    precision = tp / max(tp + fp, 1e-9)
    recall = s["caught"] / max(s["ev_frames"], 1)
    return {"caught": recall, "wrong": s["wrong"] / max(s["judged"], 1), "fp": fp,
            "false_h": 3600 * s["alert_out"] / max(s["out_frames"], 1), "precision": precision,
            "f1": 2 * precision * recall / max(precision + recall, 1e-9),
            "real": {k: v for p in parts for k, v in p["real"].items()}}


def best(table: list, today: list, use: list, strict: bool):
    """Index of the setting with the fewest false alarms on the clips `use` that obeys the rule."""
    floor = total([today[i] for i in use])["caught"] - MAX_DROP if strict else 0.0
    chosen, fewest = None, None
    for n, per_clip in enumerate(table):
        r = total([per_clip[i] for i in use])
        if r["caught"] >= floor and all(v >= MIN_KEPT for v in r["real"].values()):
            if fewest is None or r["fp"] < fewest:
                chosen, fewest = n, r["fp"]
    return chosen


def show(name: str, r: dict):
    lost = [k for k, v in r["real"].items() if v < MIN_KEPT]
    print("%-28s %6.0f%% %9.0f%% %10.0f s %9.2f %6.3f   %d of %d %s" % (
        name, 100 * r["caught"], 100 * r["wrong"], r["false_h"], r["precision"], r["f1"], len(lost),
        len(r["real"]), ", ".join(lost)))


def main() -> int:
    clips = load()
    settings = [dict(zip(GRID, values)) for values in itertools.product(*GRID.values())]
    settings = [p for p in settings if p["off"] <= p["on"]]
    print("%d clips, %d settings" % (len(clips), len(settings)), flush=True)
    today = [measure(c, None) for c in clips]
    table = []
    for n, p in enumerate(settings):
        table.append([measure(c, shown(c, p)) for c in clips])
        if n % 500 == 499:
            print("  tried %d" % (n + 1), flush=True)

    print("\n%-28s %7s %10s %12s %9s %6s   %s" % ("", "caught", "wrong car", "false alarm/h", "precision", "F1",
                                                 "marked vehicles nearly lost"))
    show("today", total(today))
    show("counter, plan's numbers", total([measure(c, shown(c, PLAN)) for c in clips]))
    # clips with marked vehicles are spread over the groups
    order = sorted(range(len(clips)), key=lambda i: (-len(clips[i]["real"]), clips[i]["name"]))
    groups = [order[g::GROUPS] for g in range(GROUPS)]
    for strict, title in ((False, "no marked vehicle lost"), (True, "+ caught within 5 points")):
        n = best(table, today, list(range(len(clips))), strict)
        if n is None:
            print("%-28s no setting obeys the rule" % title)
            continue
        show(title, total(table[n]))
        unseen = []
        for group in groups:
            m = best(table, today, [i for i in range(len(clips)) if i not in group], strict)
            unseen += [(today if m is None else table[m])[i] for i in group]
        show("  same, on unseen clips", total(unseen))
        print("  settings: %s" % settings[n])
    return 0


if __name__ == "__main__":
    sys.exit(main())
