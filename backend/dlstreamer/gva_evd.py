"""DL Streamer bridge: a gvapython element that runs our ai/evd logic on every frame.

DRAFT. Written on a Mac, where DL Streamer cannot run. B verifies it on the Intel laptop
(PLAN.md task 1.3). Things to check there are marked CHECK.

gvadetect (OpenVINO, iGPU/NPU) finds the vehicles. This element takes those boxes,
runs tracking + flash analysis + fusion (the same code as backend/run_dev.py), draws
our overlay into the frame, and writes both JSONL files.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ai.evd.config import load_config  # noqa: E402
from ai.evd.pipeline import Pipeline  # noqa: E402
from ai.evd.types import Detection  # noqa: E402
from backend.app.output import ResultWriters  # noqa: E402
from backend.app.overlay import Overlay  # noqa: E402


class EvdBridge:
    def __init__(self, out_dir: str = "outputs", clip: str = "clip", config: str = None,
                 detector_device: str = "GPU", draw: bool = True):
        self.cfg = load_config(config)
        self.pipeline = Pipeline(self.cfg, detector=None)  # detections come from gvadetect
        self.pipeline.devices["detector"] = detector_device
        self.class_ids = self.cfg["detector"]["class_ids"]
        self.writers = ResultWriters(out_dir, clip)
        self.overlay = Overlay(self.cfg) if draw else None
        self._index = 0
        self._fps = 0.0
        self._last = time.perf_counter()

    def _timestamp(self, frame) -> float:
        """Real timestamp of the frame in seconds."""
        info = frame.video_info()
        fps = info.fps_n / info.fps_d if info.fps_d and info.fps_n else self.cfg["runtime"]["fallback_fps"]
        # CHECK: if the buffer PTS is reachable in this DL Streamer version, prefer it for
        # variable-frame-rate videos, e.g. frame._VideoFrame__buffer.pts / 1e9.
        return self._index / fps

    def process_frame(self, frame) -> bool:
        detections = []
        for roi in frame.regions():
            if self.class_ids is not None and roi.label_id() not in self.class_ids:
                continue
            r = roi.rect()
            detections.append(Detection((r.x, r.y, r.x + r.w, r.y + r.h), roi.confidence(),
                                        roi.label_id(), roi.label()))
        # CHECK: caps before this element must be video/x-raw,format=BGR so `mat` is HxWx3
        # and writable (pipeline.sh forces it with videoconvert).
        with frame.data() as mat:
            result = self.pipeline.process_frame(mat, self._timestamp(frame), detections)
            result.fps = self._fps
            if self.overlay is not None:
                self.overlay.draw(mat, result)
        self.writers.write(result)
        self.writers._spec.flush()
        self.writers._debug.flush()

        now = time.perf_counter()
        instant = 1.0 / max(now - self._last, 1e-6)
        self._fps = instant if self._fps == 0.0 else 0.9 * self._fps + 0.1 * instant
        self._last = now
        self._index += 1
        return True
