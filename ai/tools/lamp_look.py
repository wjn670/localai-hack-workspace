#!/usr/bin/env python3
"""Learn from C's and D's marks what a real flashing beacon looks like, from the lamp alone.

    python ai/tools/lamp_look.py [--clips data/clips]

vehicle_look.py looked at the whole car and could not tell lights on from lights off. Here only
the lamp region (the alert's lightbar box) is watched over the last WINDOW frames (it follows the
vehicle's box). From those small crops come ~20 numbers about the light itself: how deep and how
regular it pulses, at what rate, its colour, how much of the region lights up, whether left and
right alternate. A logistic regression learns from the marks which numbers mean "real beacon";
every clip is judged by a regression that never saw it. Then, as in vehicle_look.py: certainty x
(1 + k * lamp score), alert only at T or more. Numbers are cached in outputs/lamp_look/.
"""
from __future__ import annotations

import argparse
import itertools
import json
import sys
from collections import defaultdict
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from ai.tools.feedback_filter import from_truth, marks, runs, train  # noqa: E402
from ai.tools.tune_counter import GROUPS, best, load, measure, show, total  # noqa: E402
from ai.tools.vehicle_type import EVERY, GRID, MEMORY  # noqa: E402

WINDOW, SIZE = 24, 16  # frames watched (~0.8 s at 30 fps), crop size in pixels
CACHE = ROOT / "outputs" / "lamp_look"
DATASET = ROOT / "datasets" / "ev_dashcam_v1"  # C's dataset (eval/build_ev_dashcam_v1.py), unpacked from Nextcloud
MANIFEST = ROOT / "eval" / "ev_dashcam_v1_manifest.jsonl"
NAMES = ["depth", "depth_top", "regular", "rate", "duty", "flips", "lit_share", "hot_share", "pixel_pulse",
         "blue", "red", "amber", "white", "saturation", "alternate", "color_swap", "mean_v", "min_v",
         "steady_part", "lamp_w"]


def describe_window(crops: np.ndarray, fps: float) -> np.ndarray:
    """crops: WINDOW x SIZE x SIZE x 3 (BGR, uint8) of one lamp region -> NAMES."""
    hsv = cv2.cvtColor(crops.reshape(-1, SIZE, 3), cv2.COLOR_BGR2HSV).reshape(crops.shape).astype(np.float32)
    v, s, h = hsv[..., 2] / 255, hsv[..., 1] / 255, hsv[..., 0]
    flat = v.reshape(len(v), -1)
    top = np.sort(flat, 1)[:, -max(flat.shape[1] // 10, 1):].mean(1)  # brightest 10% per frame
    mean = flat.mean(1)
    depth = (mean.max() - mean.min()) / (mean.max() + 1e-3)
    depth_top = (top.max() - top.min()) / (top.max() + 1e-3)
    centred = top - top.mean()
    spectrum = np.abs(np.fft.rfft(centred * np.hanning(len(centred)))) ** 2
    freqs = np.fft.rfftfreq(len(centred), 1 / fps)
    band = (freqs >= 1.0) & (freqs <= 8.0)
    regular = spectrum[band].max() / (spectrum[1:].sum() + 1e-9) if band.any() else 0.0
    rate = freqs[band][spectrum[band].argmax()] if band.any() else 0.0
    on = top > (top.min() + top.max()) / 2
    lit = v > 0.6
    hot = lit & (s > 0.35)
    bright_h, bright_s = h[hot], s[hot]
    share = lambda m: float(m.mean()) if bright_h.size else 0.0
    per_pixel = v.std(0)
    half = SIZE // 2
    left, right = v[:, :, :half].reshape(len(v), -1).mean(1), v[:, :, half:].reshape(len(v), -1).mean(1)
    alternate = -np.corrcoef(left, right)[0, 1] if left.std() > 1e-4 and right.std() > 1e-4 else 0.0
    blue_t = [((h[i] >= 95) & (h[i] <= 135) & hot[i]).mean() for i in range(len(v))]
    red_t = [(((h[i] <= 10) | (h[i] >= 165)) & hot[i]).mean() for i in range(len(v))]
    swap = -np.corrcoef(blue_t, red_t)[0, 1] if np.std(blue_t) > 1e-4 and np.std(red_t) > 1e-4 else 0.0
    return np.array([
        depth, depth_top, regular, rate, on.mean(), np.abs(np.diff(on.astype(int))).sum() / len(on),
        lit.mean(), hot.mean(), per_pixel.max() / (per_pixel.mean() + 1e-3),
        share((bright_h >= 95) & (bright_h <= 135)), share((bright_h <= 10) | (bright_h >= 165)),
        share((bright_h > 10) & (bright_h < 35)), float((lit & (s < 0.2)).mean()),
        float(bright_s.mean()) if bright_s.size else 0.0, alternate, swap,
        mean.mean(), mean.min(), float((per_pixel < 0.03).mean()), 0.0], np.float32)


def describe(clip: str, frames: list, video: Path):
    """(frame, track id) per sample and one row of NAMES per sample."""
    cache = CACHE / (clip + ".npz")
    if cache.exists():
        data = np.load(cache)
        return [tuple(k) for k in data["keys"]], data["rows"]
    times = [f["t"] for f in frames]
    fps = 1 / max(float(np.median(np.diff(times))), 1e-3) if len(times) > 1 else 30.0
    box_at = defaultdict(dict)  # track -> frame -> box
    for i, f in enumerate(frames):
        for v in f["vehicles"] + f["candidates"]:
            box_at[v["track_id"]][i] = v["box_2d"]
    targets, count = [], defaultdict(int)  # (frame, track, lamp rect relative to the box)
    for i, f in enumerate(frames):
        for v in f["vehicles"]:
            bar = v.get("lightbar_box_2d")
            if bar and count[v["track_id"]] % EVERY == 0 and i >= WINDOW:
                x0, y0, x1, y1 = v["box_2d"]
                bw, bh = max(x1 - x0, 1), max(y1 - y0, 1)
                targets.append((i, v["track_id"], ((bar[0] - x0) / bw, (bar[1] - y0) / bh,
                                                   (bar[2] - x0) / bw, (bar[3] - y0) / bh), bar[2] - bar[0]))
            count[v["track_id"]] += 1
    needed = defaultdict(list)  # frame -> (target index, slot, rect)
    for n, (i, tid, rel, _) in enumerate(targets):
        for slot, j in enumerate(range(i - WINDOW + 1, i + 1)):
            box = box_at[tid].get(j) or box_at[tid][i]
            x0, y0, x1, y1 = box
            bw, bh = x1 - x0, y1 - y0
            needed[j].append((n, slot, (x0 + rel[0] * bw, y0 + rel[1] * bh, x0 + rel[2] * bw, y0 + rel[3] * bh)))
    stacks = np.zeros((len(targets), WINDOW, SIZE, SIZE, 3), np.uint8)
    cap = cv2.VideoCapture(str(video))
    last = max(needed) if needed else -1
    for j in range(last + 1):
        ok, image = cap.read()
        if not ok:
            break
        h, w = image.shape[:2]
        for n, slot, (a, b, c, d) in needed.get(j, []):
            a, b = int(max(a, 0)), int(max(b, 0))
            c, d = int(min(max(c, a + 2), w)), int(min(max(d, b + 2), h))
            crop = image[b:d, a:c]
            if crop.size:
                stacks[n, slot] = cv2.resize(crop, (SIZE, SIZE), interpolation=cv2.INTER_AREA)
    rows = np.array([describe_window(st, fps) for st in stacks], np.float32).reshape(-1, len(NAMES))
    if len(rows):
        rows[:, -1] = np.log1p([t[3] for t in targets])
    keys = np.array([(i, tid) for i, tid, _, _ in targets], int).reshape(-1, 2)
    CACHE.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(cache, keys=keys, rows=rows)
    return [tuple(k) for k in keys], rows


def dataset_rows(stacks: Path) -> dict:
    """{clip: manifest rows that have a lamp stack} from C's dataset; {} when it is not unpacked."""
    if not MANIFEST.is_file() or not stacks.is_dir():
        return {}
    out = defaultdict(list)
    for line in MANIFEST.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        if row["lamp"] and (stacks / row["lamp"]).is_file():
            out[row["clip"]].append(row)
    return out


def describe_stacks(clip: str, rows: list, stacks: Path):
    """Like describe(), from C's ready-made 24x16x16 lamp stacks: no video is decoded."""
    cache = CACHE / (clip + ".stacks.npz")
    if cache.exists():
        data = np.load(cache)
        return [tuple(k) for k in data["keys"]], data["rows"]
    keys, out = [], []
    for row in rows:
        z = np.load(stacks / row["lamp"])
        keys.append((row["frame"], row["track_id"]))
        box = row["lightbar_box"] or row["box"]
        out.append(describe_window(z["crops"], float(z["fps"])))
        out[-1][-1] = np.log1p(box[2] - box[0])
    CACHE.mkdir(parents=True, exist_ok=True)
    keys_arr, rows_arr = np.array(keys, int).reshape(-1, 2), np.array(out, np.float32).reshape(-1, len(NAMES))
    np.savez_compressed(cache, keys=keys_arr, rows=rows_arr)
    return [tuple(k) for k in keys_arr], rows_arr


def teacher_labels(rows_by_clip: dict) -> dict:
    """{(clip, track id): real beacon} for tracks only the teacher labelled (nobody marked them)."""
    out = {}
    for clip, rows in rows_by_clip.items():
        for row in rows:
            if row["source"] == "teacher":
                out[clip, row["track_id"]] = row["class"] == "ev_on"
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--clips", type=Path, default=ROOT / "data" / "clips")
    ap.add_argument("--stacks", type=Path, nargs="?", const=DATASET,
                    help="read lamp stacks from C's dataset folder (default %s) instead of decoding video" % DATASET)
    ap.add_argument("--teacher", type=float, default=0.0, metavar="WEIGHT",
                    help="also train on the teacher's labels of unmarked tracks, with this weight (needs --stacks)")
    args = ap.parse_args()
    all_runs, human = runs(), marks()
    label = dict(from_truth(all_runs))
    label.update(human)
    clips = load()
    samples = {}
    ds = dataset_rows(args.stacks) if args.stacks else {}
    if args.stacks and not ds:
        print("no lamp stacks in %s: unpack the Nextcloud /datasets/ev_dashcam_v1_lamps archives there" % args.stacks)
        return 1
    teacher = {k: v for k, v in teacher_labels(ds).items() if k not in label} if args.teacher > 0 else {}
    for c in clips:
        video = args.clips / (c["name"] + ".mp4")
        if args.stacks:
            if c["name"] in ds:
                print("reading lamp stacks of %s" % c["name"], flush=True)
                samples[c["name"]] = describe_stacks(c["name"], ds[c["name"]], args.stacks)
        elif video.exists():
            print("watching lamps in %s" % c["name"], flush=True)
            samples[c["name"]] = describe(c["name"], all_runs[c["name"]], video)

    prob, weights = {}, []
    for name, (keys, rows) in samples.items():
        x, y, w = [], [], []
        for other, (okeys, orows) in samples.items():
            if other == name:
                continue
            per_track = defaultdict(int)
            for _, tid in okeys:
                per_track[tid] += 1
            for (_, tid), row in zip(okeys, orows):
                known = label.get((other, tid))
                scale = 1.0
                if known is None and (other, tid) in teacher:
                    known, scale = teacher[other, tid], args.teacher
                if known is not None:
                    x.append(row)
                    y.append(known)
                    w.append(scale / np.sqrt(per_track[tid]))
        x, y, w = np.nan_to_num(np.array(x)), np.array(y, float), np.array(w)
        w = np.where(y == 1, w / w[y == 1].sum(), w / w[y == 0].sum())
        model_fn = train(x, y, w / w.mean())
        prob[name] = dict(zip(keys, model_fn(np.nan_to_num(rows)))) if len(rows) else {}

    print("\nvehicles marked by C and D (mean probability of 'real beacon', from a model that never saw the clip)")
    groups = {True: [], False: []}
    for (clip, tid), real in sorted(human.items()):
        p = [v for (i, t), v in prob.get(clip, {}).items() if t == tid]
        if p:
            groups[real].append(float(np.mean(p)))
            if real:
                print("   real  %-34s %.2f (%d samples)" % ("%s #%d" % (clip, tid), np.mean(p), len(p)))
    pos, neg = np.array(groups[True]), np.array(groups[False])
    auc = np.mean([(a > b) + 0.5 * (a == b) for a in pos for b in neg])
    print("   real: %d vehicles, median %.2f | false: %d vehicles, median %.2f | AUC %.2f (0.5 = useless)"
          % (len(pos), np.median(pos), len(neg), np.median(neg), auc))

    scores = {}
    for name, p in prob.items():
        level, scores[name] = {}, {}
        for (i, tid), v in sorted(p.items()):
            s = 2 * v - 1
            level[tid] = s if tid not in level else MEMORY * level[tid] + (1 - MEMORY) * s
            scores[name][i, tid] = level[tid]
    certainty = {c["name"]: {(i, v["track_id"]): v["certainty"] for i, f in enumerate(all_runs[c["name"]])
                             for v in f["vehicles"]} for c in clips}

    def kept(clip: dict, k: float, t: float) -> set:
        out, last = set(), {}
        for (i, tid), cert in sorted(certainty[clip["name"]].items()):
            last[tid] = scores.get(clip["name"], {}).get((i, tid), last.get(tid, 0.0))
            if cert * (1 + k * last[tid]) >= t:
                out.add((i, tid))
        return out

    settings = [dict(zip(GRID, v)) for v in itertools.product(*GRID.values())]
    today = [measure(c, None) for c in clips]
    table = [[measure(c, kept(c, p["k"], p["T"])) for c in clips] for p in settings]
    print("\n%-28s %7s %10s %12s %9s %6s   %s" % ("", "caught", "wrong car", "false alarm/h", "precision", "F1",
                                                 "marked vehicles nearly lost"))
    show("today", total(today))
    order = sorted(range(len(clips)), key=lambda i: (-len(clips[i]["real"]), clips[i]["name"]))
    for strict, title in ((False, "lamp: no marked vehicle lost"), (True, "+ caught within 5 points")):
        n = best(table, today, list(range(len(clips))), strict)
        if n is None:
            print("%-28s no setting obeys the rule" % title)
            continue
        show(title, total(table[n]))
        unseen = []
        for part in (order[g::GROUPS] for g in range(GROUPS)):
            m = best(table, today, [i for i in range(len(clips)) if i not in part], strict)
            unseen += [(today if m is None else table[m])[i] for i in part]
        show("  same, on unseen clips", total(unseen))
        print("  settings: %s" % settings[n])
    return 0


if __name__ == "__main__":
    sys.exit(main())
