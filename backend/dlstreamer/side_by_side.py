#!/usr/bin/env python3
"""Puts the two annotated videos of one clip side by side, to compare them in one window.

    python3 backend/dlstreamer/side_by_side.py outputs/dev/clip.mp4 outputs/gst/clip.mp4 outputs/clip.side.mp4

Left: A (OpenCV runner, backend/run_dev.py). Right: B (DL Streamer pipeline). A label strip
sits above each video so it never hides the overlay.
"""
from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from backend.app.video_io import H264Writer, VideoReader  # noqa: E402

MAX_WIDTH = 960  # per video, keeps the combined file small enough to play smoothly
STRIP = 36


def labelled(frame: np.ndarray, text: str, width: int, height: int) -> np.ndarray:
    frame = cv2.resize(frame, (width, height)) if frame.shape[1] != width else frame
    strip = np.zeros((STRIP, width, 3), np.uint8)
    cv2.putText(strip, text, (10, 25), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2, cv2.LINE_AA)
    return np.vstack([strip, frame])


def main() -> int:
    if len(sys.argv) != 4:
        print(__doc__)
        return 2
    left, right = VideoReader(sys.argv[1]), VideoReader(sys.argv[2])
    width = min(left.width, MAX_WIDTH)
    height = int(round(left.height * width / left.width))
    writer = H264Writer(sys.argv[3], 2 * width, height + STRIP, left.fps)
    frames = 0
    for (_, _, a), (_, _, b) in zip(left, right):
        writer.write(np.hstack([labelled(a, "A: OpenCV (run_dev)", width, height),
                                labelled(b, "B: DL Streamer", width, height)]))
        frames += 1
    writer.close()
    left.close()
    right.close()
    print("side by side: %s (%d frames)" % (sys.argv[3], frames))
    return 0


if __name__ == "__main__":
    sys.exit(main())
