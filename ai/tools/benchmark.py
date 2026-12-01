#!/usr/bin/env python3
"""Detector speed on every OpenVINO device of this machine (CPU, iGPU, NPU).

    python ai/tools/benchmark.py [--frames 200] [--size 1280x720]

Run it on the Intel laptop and paste the table into PITCH_NOTES.md.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ai.evd.config import load_config, resolve_path  # noqa: E402
from ai.evd.detector import Detector  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--frames", type=int, default=200)
    ap.add_argument("--size", default="1280x720")
    args = ap.parse_args()

    import openvino as ov
    cfg = load_config()["detector"]
    width, height = (int(v) for v in args.size.split("x"))
    frame = np.random.default_rng(0).integers(0, 255, (height, width, 3), dtype=np.uint8)

    print("%-8s %10s %12s" % ("device", "FPS", "ms / frame"))
    for device in ov.Core().available_devices:
        try:
            detector = Detector(resolve_path(cfg["model"]), device, cfg["conf"], cfg["iou"], cfg["class_ids"])
            for _ in range(10):  # warm-up
                detector.detect(frame)
            start = time.perf_counter()
            for _ in range(args.frames):
                detector.detect(frame)
            per_frame = (time.perf_counter() - start) / args.frames
            print("%-8s %10.1f %12.2f" % (device, 1.0 / per_frame, per_frame * 1000))
        except Exception as exc:
            print("%-8s failed: %s" % (device, exc))
    return 0


if __name__ == "__main__":
    sys.exit(main())
