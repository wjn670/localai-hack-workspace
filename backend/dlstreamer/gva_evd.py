"""DL Streamer bridge: a gvapython element that runs our ai/evd logic on every frame.

gvadetect (OpenVINO, iGPU/NPU) finds the vehicles. This element takes those boxes,
runs tracking + flash analysis + fusion (the same code as backend/run_dev.py), draws
our overlay into the frame, and writes both JSONL files.
"""
from __future__ import annotations

import time
import traceback

import numpy as np

# No __file__ here: gvapython does not define it. pipeline.sh puts the repo on PYTHONPATH.
from ai.evd.config import load_config
from ai.evd.detector import nms
from ai.evd.pipeline import Pipeline
from ai.evd.types import Detection, FrameResult
from backend.app.output import ResultWriters
from backend.app.overlay import Overlay


class GvaDetector:
    """Hands gvadetect's boxes to our Pipeline as if it were our own detector.

    The Pipeline then picks the frames to "detect" on (every_idle / every_active) and we
    post-process the boxes like ai/evd/detector.py: class filter + class-agnostic NMS.
    This keeps the JSONL the same as backend/run_dev.py.
    """

    def __init__(self, cfg: dict, device: str):
        self.device = device
        self.class_ids = cfg["detector"]["class_ids"]
        self.iou = cfg["detector"]["iou"]
        self.frame = None  # the current DL Streamer frame, set by EvdBridge

    def detect(self, _frame_bgr) -> list:
        found = []
        for roi in self.frame.regions():
            if self.class_ids is not None and roi.label_id() not in self.class_ids:
                continue
            r = roi.rect()
            found.append(Detection((r.x, r.y, r.x + r.w, r.y + r.h), roi.confidence(),
                                   roi.label_id(), roi.label()))
        if not found:
            return []
        boxes = np.array([d.box for d in found], dtype=np.float32)
        scores = np.array([d.score for d in found], dtype=np.float32)
        return [found[i] for i in nms(boxes, scores, self.iou)]


class EvdBridge:
    def __init__(self, out_dir: str = "outputs", clip: str = "clip", config: str = None,
                 detector_device: str = "GPU", draw: bool = True):
        self.cfg = load_config(config)
        self.detector = GvaDetector(self.cfg, detector_device)
        self.pipeline = Pipeline(self.cfg, detector=self.detector)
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

    def process_frame(self, frame) -> bool:
        t = self._timestamp(frame)
        result = None
        try:
            # pipeline.sh forces video/x-raw,format=BGR, so `mat` is HxWx3 and writable.
            with frame.data() as mat:
                try:
                    self.detector.frame = frame
                    result = self.pipeline.process_frame(mat, t)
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
