#!/usr/bin/env python3
"""Fast A/B test of flash-analysis settings: same video, same vehicle boxes, no detector.

    python ai/tools/replay_sweep.py --clips data/clips \
        --variant base --variant drift03:flash.max_lamp_drift=0.3 --variant both:flash.max_lamp_drift=0.3,flash.drift_min_span_s=0.5

The vehicle boxes come from a finished run (ai/tools/run_clips.py --out <folder>: <clip>.debug.jsonl, or any
folder with <clip>.debug.jsonl via --boxes), so every variant sees exactly the same detections and
the differences are only the settings. Each clip's video is decoded once for all variants.
Writes outputs/replay/<variant>/<clip>.debug.jsonl and prints ai/tools/truth_score.py's table.

A variant is `name` (the defaults) or `name:section.key=value,section.key=value`.
Tune clips only (like truth_score); clips in data/excluded_clips.txt are skipped.

Fair comparisons, not true scores: the old run's TRACKED boxes are fed back as if they were fresh
detections (every frame, all labelled "vehicle"), and the emergency-vehicle model is not replayed.
So variants can be ranked against each other; the absolute numbers are not those of a real run.
It uses config/default.yaml plus the variant (mac.yaml only changes the detector, not replayed).
"""
from __future__ import annotations

import argparse
import gzip
import json
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Dict, List, Optional

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from ai.evd.config import load_config  # noqa: E402
from ai.evd.pipeline import Pipeline  # noqa: E402
from ai.evd.types import Detection  # noqa: E402
from ai.tools.run_clips import read_excluded, read_label_files  # noqa: E402
from ai.tools.truth_score import score  # noqa: E402
from backend.app.video_io import VideoReader  # noqa: E402


def parse_variant(text: str) -> tuple:
    name, _, rest = text.partition(":")
    overrides: dict = {}
    for item in filter(None, rest.split(",")):
        key, _, value = item.partition("=")
        node = overrides
        *path, leaf = key.strip().split(".")
        for part in path:
            node = node.setdefault(part, {})
        node[leaf] = yaml.safe_load(value)
    return name.strip(), overrides


def load_boxes(folder: Path, clip: str) -> Optional[List[List[Detection]]]:
    """The vehicles of a finished run, per frame, as detections."""
    plain, packed = folder / (clip + ".debug.jsonl"), folder / (clip + ".debug.jsonl.gz")
    if plain.is_file():
        lines = plain.open(encoding="utf-8")
    elif packed.is_file():
        lines = gzip.open(packed, "rt", encoding="utf-8")
    else:
        return None
    frames = []
    for line in lines:
        frame = json.loads(line)
        frames.append([Detection(tuple(float(c) for c in v["box_2d"]), float(v["det_score"]), -1, "vehicle")
                       for v in frame["vehicles"] + frame["candidates"]])
    return frames


def run_clip(job: tuple) -> str:
    clip, video, boxes_dir, variants, out = job
    boxes = load_boxes(Path(boxes_dir), clip)
    if boxes is None:
        return "%s: no boxes in %s" % (clip, boxes_dir)
    reader = VideoReader(video)
    pipelines: Dict[str, Pipeline] = {name: Pipeline(load_config(overrides=ov)) for name, ov in variants}
    files = {}
    for name, _ in variants:
        folder = Path(out) / name
        folder.mkdir(parents=True, exist_ok=True)
        files[name] = (folder / (clip + ".debug.jsonl")).open("w", encoding="utf-8")
    started = time.perf_counter()
    frames = 0
    for index, t, frame in reader:
        detections = boxes[index] if index < len(boxes) else []
        for name, pipeline in pipelines.items():
            result = pipeline.process_frame(frame, t, list(detections))
            files[name].write(json.dumps(result.to_debug(), separators=(",", ":")) + "\n")
        frames += 1
    reader.close()
    for f in files.values():
        f.close()
    return "%s: %d frames, %.0f s" % (clip, frames, time.perf_counter() - started)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--clips", default=str(ROOT / "data" / "clips"), help="folder with <clip>.mp4")
    ap.add_argument("--boxes", required=True, help="folder with <clip>.debug.jsonl(.gz) of a finished run")
    ap.add_argument("--variant", action="append", default=[], help="name[:section.key=value,...] (repeatable)")
    ap.add_argument("--out", default=str(ROOT / "outputs" / "replay"))
    ap.add_argument("--only", default=None, help="only clips whose name contains this text")
    ap.add_argument("--list", default=None, help="file with clip names to replay (instead of the labelled tune clips)")
    ap.add_argument("--jobs", type=int, default=3, help="clips processed at the same time")
    ap.add_argument("--score-only", action="store_true", help="do not run, just score existing outputs")
    args = ap.parse_args()
    variants = [parse_variant(v) for v in (args.variant or ["base"])]

    labels = read_label_files(ROOT / "data" / "labels")
    excluded = read_excluded(ROOT / "data" / "excluded_clips.txt")
    if args.list:
        # Clips named in a file (also ones without labels, e.g. new clips that only have review
        # marks); locked test clips and excluded clips are still skipped.
        names = Path(args.list).read_text().split()
        clips = [n for n in names if labels.get(n, {}).get("split", "tune") != "test" and n not in excluded
                 and (Path(args.clips) / (n + ".mp4")).is_file()]
    else:
        clips = [n for n, lab in sorted(labels.items())
                 if lab["split"] == "tune" and n not in excluded and (not args.only or args.only in n)
                 and (Path(args.clips) / (n + ".mp4")).is_file()]
    if not args.score_only:
        if not clips:
            print("No tune clips with a video in %s" % args.clips)
            return 1
        jobs = [(n, str(Path(args.clips) / (n + ".mp4")), args.boxes, variants, args.out) for n in clips]
        print("%d clips x %d variants, %d at a time" % (len(clips), len(variants), args.jobs), flush=True)
        with ProcessPoolExecutor(max_workers=args.jobs) as pool:
            for line in pool.map(run_clip, jobs):
                print("  " + line, flush=True)

    truth = json.loads((ROOT / "data" / "vehicle_truth.json").read_text(encoding="utf-8"))
    print("\nReplay: rank the variants against each other; absolute numbers are not a real run.")
    print("%-26s %7s %10s %13s %10s %7s" % ("variant", "caught", "wrong car", "false alarm/h", "precision", "F1"))
    for name, _ in variants:
        s = score(Path(args.out) / name, truth, labels, excluded)
        print("%-26s %6.0f%% %9.0f%% %11.0f s %10.2f %7.3f" % (
            name[:26], 100 * s["caught"], 100 * s["wrong_car"], s["false_alarm_s_per_h"], s["precision"], s["f1"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
