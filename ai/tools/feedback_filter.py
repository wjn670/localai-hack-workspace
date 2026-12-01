#!/usr/bin/env python3
"""Learn which alerts are junk from the team's review marks, and measure what a filter would do.

    python ai/tools/feedback_filter.py            # reads git only: no video, no detector

Alerts and their numbers: A's saved run (RESULTS). Right/wrong: results/feedback/ on origin/backend
(C and D), plus data/vehicle_truth.json. The filter is a small logistic regression that only looks
at a vehicle's past, so it could run live. Compared with it: the evidence counter of
team/A_precision_plan.md, alone and as one more number for the regression. Every clip is judged by a model that never saw it.
A mark means "flashing or not": an ambulance with its lights off is a false alert, also where
vehicle_truth.json (which only says which vehicle it is) lists it. Prints truth_score for each variant with that correction; writes the runs to outputs/filter/<variant>/.
"""
from __future__ import annotations

import gzip
import json
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from ai.tools.run_clips import read_excluded, read_label_files  # noqa: E402
from ai.tools.truth_score import same_vehicle, score as truth_score  # noqa: E402

RESULTS = "f404bd0"  # logic 27ea49a: the run the marks were made on
LOGIC = "27ea49a"
KEEP = 0.95  # share of real emergency alert frames the threshold keeps on the training clips
NAMES = ["alert_s", "alert_share", "lamp_area", "bar_width", "red_only", "blue", "box_width",
         "certainty", "flash_hz", "lights_on", "counter"]
# Evidence counter (team/A_precision_plan.md): seconds of flashing, weighted; drains when it stops.
FILL_BIG, FILL_SMALL, BIG_LAMP, RED_ONLY, DRAIN, ON, OFF = 1.5, 0.5, 0.1, 0.5, 0.5, 0.8, 0.1


def git(*args: str) -> bytes:
    return subprocess.run(["git", "-C", str(ROOT)] + list(args), capture_output=True, check=True).stdout


def runs() -> dict:
    out = {}
    for path in git("ls-tree", "--name-only", RESULTS, "results/latest/clips/").decode().split():
        if path.endswith(".debug.jsonl.gz"):
            text = gzip.decompress(git("show", "%s:%s" % (RESULTS, path))).decode()
            out[Path(path).name[:-len(".debug.jsonl.gz")]] = [json.loads(line) for line in text.splitlines()]
    return out


def features(frames: list) -> list:
    """One row per alert: (frame index, track id, what is known about this vehicle up to now,
    whether the evidence counter alone would show it)."""
    rows, seen = [], {}
    for i, frame in enumerate(frames):
        for alert, group in ((True, frame["vehicles"]), (False, frame["candidates"])):
            for v in group:
                s = seen.setdefault(v["track_id"], {"first": frame["t"], "last": frame["t"], "alert_s": 0.0,
                                                    "n": 0, "sum": np.zeros(len(NAMES) - 3),
                                                    "counter": 0.0, "on": False})
                gap = frame["t"] - s["last"]
                step = min(gap, 0.2)
                s["last"] = frame["t"]
                if not alert:
                    s["counter"] = max(s["counter"] - DRAIN * gap, 0.0)
                    s["on"] = s["on"] and s["counter"] >= OFF
                    continue
                box, bar = v["box_2d"], v.get("lightbar_box_2d")
                width = max(box[2] - box[0], 1)
                weight = FILL_BIG if float(v["lf"].get("area", 0) or 0) >= BIG_LAMP else FILL_SMALL
                if v["colors"] == ["red"]:
                    weight *= RED_ONLY
                # frames the vehicle was not seen at all drain it too
                s["counter"] = min(max(s["counter"] - DRAIN * (gap - step), 0.0) + weight * step, 3.0)
                s["on"] = s["counter"] >= (OFF if s["on"] else ON)
                s["alert_s"] += step
                s["n"] += 1
                s["sum"] += [float(v["lf"].get("area", 0) or 0), (bar[2] - bar[0]) / width if bar else 0.0,
                             v["colors"] == ["red"], "blue" in v["colors"], np.log(width),
                             v["certainty"], v["flash_hz"], v.get("lights_on_score", 0.0)]
                life = max(frame["t"] - s["first"], 0.2)
                rows.append((i, v["track_id"], np.concatenate(
                    [[np.log1p(s["alert_s"]), min(s["alert_s"] / life, 1.0)], s["sum"] / s["n"],
                     [s["counter"]]]), s["on"]))
    return rows


def marks() -> dict:
    """{(clip, track id): is it a real emergency vehicle} from C's and D's saved marks."""
    out = {}
    for path in git("ls-tree", "--name-only", "origin/backend", "results/feedback/").decode().split():
        if path.endswith("__%s.json" % LOGIC):
            data = json.loads(git("show", "origin/backend:" + path))
            for m in data["marks"]:
                if m.get("track_id") is not None:
                    out[data["clip"], m["track_id"]] = m["verdict"] == "emergency"
    return out


def from_truth(all_runs: dict) -> dict:
    """The same answers derived from data/vehicle_truth.json (sampled frames)."""
    truth = json.loads((ROOT / "data" / "vehicle_truth.json").read_text(encoding="utf-8"))
    out = {}
    for fr in truth["frames"]:
        frames = all_runs.get(fr["clip"], [])
        if fr["frame"] >= len(frames):
            continue
        for v in frames[fr["frame"]]["vehicles"]:
            key = fr["clip"], v["track_id"]
            if any(same_vehicle(v["box_2d"], e) for e in fr["ev_boxes"]):
                out[key] = True
            elif fr["status"] == "ok" or any(same_vehicle(v["box_2d"], n) for n in fr["not_ev_boxes"]):
                out.setdefault(key, False)
    return out


def corrected_truth(all_runs: dict, human: dict) -> dict:
    """vehicle_truth.json with the vehicles marked as false moved from "emergency" to "not"."""
    truth = json.loads((ROOT / "data" / "vehicle_truth.json").read_text(encoding="utf-8"))
    for fr in truth["frames"]:
        frames = all_runs.get(fr["clip"], [])
        if fr["frame"] >= len(frames):
            continue
        off = [v["box_2d"] for v in frames[fr["frame"]]["vehicles"]
               if human.get((fr["clip"], v["track_id"])) is False]
        dark = [e for e in fr["ev_boxes"] if any(same_vehicle(e, b) for b in off)]
        fr["ev_boxes"] = [e for e in fr["ev_boxes"] if e not in dark]
        fr["not_ev_boxes"] = fr["not_ev_boxes"] + dark
    return truth


def train(x: np.ndarray, y: np.ndarray, w: np.ndarray):
    mean, std = x.mean(0), x.std(0) + 1e-6
    z = np.c_[(x - mean) / std, np.ones(len(x))]
    beta = np.zeros(z.shape[1])
    for _ in range(2000):
        p = 1 / (1 + np.exp(-z @ beta))
        beta -= 0.3 * (z.T @ (w * (p - y)) / w.sum() + 0.02 * np.r_[beta[:-1], 0])
    return lambda new: 1 / (1 + np.exp(-np.c_[(new - mean) / std, np.ones(len(new))] @ beta))


def learned(rows: dict, label: dict, n: int) -> dict:
    """{clip: pass/fail per alert}, from a regression on the first n numbers trained on the other clips."""
    out = {}
    for clip, clip_rows in rows.items():
        x, y, w = [], [], []
        for other, other_rows in rows.items():
            if other == clip:
                continue
            count = defaultdict(int)
            for _, tid, _f, _on in other_rows:
                count[tid] += 1
            for _, tid, f, _on in other_rows:
                if (other, tid) in label:
                    x.append(f[:n])
                    y.append(label[other, tid])
                    w.append(1 / np.sqrt(count[tid]))  # long tracks count more, but not 100x more
        x, y, w = np.array(x), np.array(y, float), np.array(w)
        w = np.where(y == 1, w / w[y == 1].sum(), w / w[y == 0].sum())  # both answers weigh the same
        model = train(x, y, w / w.mean())
        threshold = np.quantile(model(x[y == 1]), 1 - KEEP)
        out[clip] = list(model(np.array([r[2][:n] for r in clip_rows])) >= threshold) if clip_rows else []
    return out


def main() -> int:
    all_runs = runs()
    rows = {clip: features(frames) for clip, frames in all_runs.items()}
    human, sampled = marks(), from_truth(all_runs)
    label = dict(sampled)
    label.update(human)  # a person's mark on the whole track wins over sampled frames
    real = sum(label.values())
    print("labelled vehicles: %d real, %d false (%d from marks)" % (real, len(label) - real, len(human)))

    variants = {"counter": {clip: [r[3] for r in clip_rows] for clip, clip_rows in rows.items()},
                "filter": learned(rows, label, len(NAMES) - 1),
                "filter+counter": learned(rows, label, len(NAMES))}
    kept = {"before": {clip: {(i, tid) for i, tid, _, _ in clip_rows} for clip, clip_rows in rows.items()}}
    print()
    print("%-15s %14s %12s %s" % ("variant", "false removed", "real kept", "real vehicles lost completely"))
    for name, passes in variants.items():
        kept[name] = {}
        totals = np.zeros((2, 2))  # [false, real] x [alert frames, kept]
        passed = set()
        for clip, clip_rows in rows.items():
            kept[name][clip] = set()
            for (i, tid, _, _), ok in zip(clip_rows, passes[clip]):
                if ok:
                    kept[name][clip].add((i, tid))
                    passed.add((clip, tid))
                if (clip, tid) in label:
                    totals[int(label[clip, tid])] += (1, ok)
        lost = ["%s #%d" % key for key, is_real in sorted(label.items()) if is_real and key not in passed]
        print("%-15s %13d%% %11d%% %d of %d: %s" % (name, round(100 * (1 - totals[0, 1] / totals[0, 0])),
                                               round(100 * totals[1, 1] / totals[1, 0]), len(lost), real,
                                               ", ".join(lost)))

    for name in kept:
        folder = ROOT / "outputs" / "filter" / name
        folder.mkdir(parents=True, exist_ok=True)
        for clip, frames in all_runs.items():
            with (folder / (clip + ".debug.jsonl")).open("w", encoding="utf-8") as out:
                for i, frame in enumerate(frames):
                    if name != "before":
                        frame = dict(frame, vehicles=[v for v in frame["vehicles"]
                                                      if (i, v["track_id"]) in kept[name][clip]])
                    out.write(json.dumps(frame, separators=(",", ":")) + "\n")
    truth = corrected_truth(all_runs, human)
    windows = read_label_files(ROOT / "data" / "labels")
    excluded = read_excluded(ROOT / "data" / "excluded_clips.txt")
    print()
    print("%-15s %8s %10s %14s %10s %6s" % ("run", "caught", "wrong car", "false alarm/h", "precision", "F1"))
    for name in kept:
        r = truth_score(ROOT / "outputs" / "filter" / name, truth, windows, excluded)
        print("%-15s %7.0f%% %9.0f%% %12.0f s %10.2f %6.3f" % (name, 100 * r["caught"], 100 * r["wrong_car"],
                                                             r["false_alarm_s_per_h"], r["precision"], r["f1"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
