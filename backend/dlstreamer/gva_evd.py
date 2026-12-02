"""DL Streamer bridge: a gvapython element that runs our ai/evd logic on every frame.

gvadetect (OpenVINO, iGPU/NPU) finds the vehicles. This element takes those boxes,
runs tracking + flash analysis + fusion (the same code as backend/run_dev.py), draws
our overlay into the frame, and writes both JSONL files.
"""
from __future__ import annotations

import os
import sys
import time
import traceback
from contextlib import contextmanager

import gi
import numpy as np

gi.require_version("Gst", "1.0")
gi.require_version("GstVideo", "1.0")
from gi.repository import Gst, GstVideo  # noqa: E402
from gstgva.util import gst_buffer_data  # noqa: E402

# No __file__ here: gvapython does not define it. pipeline.sh puts the repo on PYTHONPATH.
from ai.evd.config import load_config
from ai.evd.detector import load_type_detector, nms
from ai.evd.pipeline import Pipeline
from ai.evd.types import Detection, FrameResult
from backend.app.live import LiveView
from backend.app.output import ResultWriters
from backend.app.overlay import Overlay


@contextmanager
def bgr_pixels(frame, log: bool = False):
    """The frame as an HxWx3 BGR array over the buffer memory (we draw into it).

    Same as DL Streamer's VideoFrame.data(), but it takes the row layout (offset, stride) from
    the buffer's own video meta. VideoFrame.data() rejects every frame as "Corrupted buffer" when
    that layout differs from the caps, which happens at some resolutions.
    """
    info = frame.video_info()
    width, height = info.width, info.height
    buffer = frame._VideoFrame__buffer  # no public accessor
    meta = GstVideo.buffer_get_video_meta(buffer)
    offset, stride = (meta.offset[0], meta.stride[0]) if meta else (info.offset[0], info.stride[0])
    with gst_buffer_data(buffer, Gst.MapFlags.READ) as data:
        if log:
            print("gva_evd: frames %dx%d BGR, row stride %d, offset %d, buffer %d bytes, video meta %s"
                  % (width, height, stride, offset, len(data), "yes" if meta else "no"), file=sys.stderr)
        if offset + stride * (height - 1) + width * 3 > len(data):
            raise RuntimeError("buffer of %d bytes is too small for %dx%d BGR with stride %d"
                               % (len(data), width, height, stride))
        yield np.ndarray((height, width, 3), dtype=np.uint8, buffer=data, offset=offset,
                         strides=(stride, 3, 1))


MAX_PRINTED_ERRORS = 5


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
        # First, so the browser page is up while the models still load (EVD_LIVE=1, backend/app/live.py).
        self.live = LiveView.from_env(clip) if draw else None
        self.cfg = load_config(config or os.environ.get("EVD_CONFIG") or None)  # EVD_CONFIG: extra settings file
        self.detector = GvaDetector(self.cfg, detector_device)
        # The optional emergency-vehicle model runs like in run_dev (OpenVINO on the frame); None if missing.
        self.pipeline = Pipeline(self.cfg, detector=self.detector, type_detector=load_type_detector(self.cfg))
        self.writers = ResultWriters(out_dir, clip)
        self.overlay = Overlay(self.cfg) if draw else None
        self._index = 0
        self._errors = 0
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

    def _report_error(self) -> None:
        """Prints the first few errors in full, then only counts them (no terminal flood)."""
        self._errors += 1
        if self._errors <= MAX_PRINTED_ERRORS:
            print("gva_evd: error on frame %d (the run goes on):" % self._index, file=sys.stderr)
            traceback.print_exc()
        elif self._errors == MAX_PRINTED_ERRORS + 1:
            print("gva_evd: more errors, not printed (the run goes on)", file=sys.stderr)

    def process_frame(self, frame) -> bool:
        t = self._timestamp(frame)
        result = None
        try:
            # pipeline.sh forces video/x-raw,format=BGR, so `mat` is HxWx3 and writable.
            with bgr_pixels(frame, log=self._index == 0) as mat:
                try:
                    self.detector.frame = frame
                    result = self.pipeline.process_frame(mat, t)
                except Exception:  # one bad frame must never stop the run
                    self._report_error()
                    result = FrameResult(frame=self._index, t=t, width=mat.shape[1], height=mat.shape[0],
                                         devices=dict(self.pipeline.devices))
                result.fps = self._fps
                if self.overlay is not None:
                    if not self.overlay.video_fps:
                        info = frame.video_info()
                        self.overlay.video_fps = info.fps_n / info.fps_d if info.fps_d else 0.0
                    self.overlay.draw(mat, result)
                    if self.live is not None:
                        self.live.push(mat)
        except Exception:
            self._report_error()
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
