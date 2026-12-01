"""DL Streamer bridge: a gvapython element that runs our ai/evd logic on every frame.

gvadetect (OpenVINO, iGPU/NPU) finds the vehicles. This element takes those boxes,
runs tracking + flash analysis + fusion (the same code as backend/run_dev.py), draws
our overlay into the frame, and writes both JSONL files.
"""
from __future__ import annotations

import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ai.evd.config import load_config  # noqa: E402
from ai.evd.pipeline import Pipeline  # noqa: E402
from ai.evd.types import Detection, FrameResult  # noqa: E402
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
        self._first_pts = None
        self._fps = 0.0
        self._last = time.perf_counter()

    def _timestamp(self, frame) -> float:
        """Seconds since the first frame, from the buffer's own timestamp (any or variable FPS)."""
        # DL Streamer's VideoFrame has no public accessor for the buffer timestamp.
        buffer = getattr(frame, "_VideoFrame__buffer", None)
        pts = getattr(buffer, "pts", None)
        if pts is not None and pts < 2 ** 63:  # larger = GST_CLOCK_TIME_NONE
            if self._first_pts is None:
                self._first_pts = pts
            return (pts - self._first_pts) / 1e9
        info = frame.video_info()
        fps = info.fps_n / info.fps_d if info.fps_d and info.fps_n else self.cfg["runtime"]["fallback_fps"]
        return self._index / fps

    def _detections(self, frame):
        detections = []
        for roi in frame.regions():
            if self.class_ids is not None and roi.label_id() not in self.class_ids:
                continue
            r = roi.rect()
            detections.append(Detection((r.x, r.y, r.x + r.w, r.y + r.h), roi.confidence(),
                                        roi.label_id(), roi.label()))
        return detections

    def process_frame(self, frame) -> bool:
        t = self._timestamp(frame)
        result = None
        try:
            # pipeline.sh forces video/x-raw,format=BGR, so `mat` is HxWx3 and writable.
            with frame.data() as mat:
                try:
                    result = self.pipeline.process_frame(mat, t, self._detections(frame))
                except Exception:  # one bad frame must never stop the run
                    traceback.print_exc()
                    result = FrameResult(frame=self._index, t=t, width=mat.shape[1], height=mat.shape[0],
                                         devices=dict(self.pipeline.devices))
                result.fps = self._fps
                if self.overlay is not None:
                    self.overlay.draw(mat, result)
        except Exception:
            traceback.print_exc()
        if result is None:  # the frame could not even be mapped: keep one JSON line per frame
            info = frame.video_info()
            result = FrameResult(frame=self._index, t=t, width=info.width, height=info.height,
                                 devices=dict(self.pipeline.devices))
        self.writers.write(result)
        self.writers.flush()  # gvapython gives no end-of-stream hook

        now = time.perf_counter()
        instant = 1.0 / max(now - self._last, 1e-6)
        self._fps = instant if self._fps == 0.0 else 0.9 * self._fps + 0.1 * instant
        self._last = now
        self._index += 1
        return True
