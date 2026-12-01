"""The whole decision for one frame: detect -> track -> flash analysis -> fusion.

No file access and no windows here, so the same code runs from
backend/run_dev.py (OpenCV) and from DL Streamer's gvapython element.
"""
from __future__ import annotations

from typing import Dict, List, Optional

import numpy as np

from .config import load_config
from .flash import FlashAnalyzer
from .fusion import TrackFusion
from .motion import MotionEstimator
from .tracker import IouTracker
from .types import ACTIVE_STATES, NONE, Detection, FrameResult, VehicleResult


class _TrackState:
    def __init__(self, cfg: dict):
        self.flash = FlashAnalyzer(cfg["flash"], cfg["fusion"]["alternation_bonus"])
        self.fusion = TrackFusion(cfg["fusion"])
        self.motion = MotionEstimator(cfg["motion"]["window_s"], cfg["motion"]["min_span_s"],
                                      cfg["motion"]["rate"])
        self.last = None  # last FlashFeatures, for inspection


class Pipeline:
    def __init__(self, cfg: Optional[dict] = None, detector=None):
        """`detector` is anything with detect(frame) -> [Detection] and a `device` name, or None
        when detections come from outside (DL Streamer's gvadetect, or a replay file)."""
        self.cfg = cfg or load_config()
        self.detector = detector
        tc = self.cfg["tracker"]
        self.tracker = IouTracker(tc["iou_match"], tc["center_match"], tc["max_age_s"], tc["smooth"])
        self.devices = {"detector": getattr(detector, "device", "external")}
        self.last_detections: Optional[List[Detection]] = None  # None = no detector run on this frame
        self._states: Dict[int, _TrackState] = {}
        self._frame = -1
        self._last_det_frame = -10 ** 9
        self._last_t: Optional[float] = None
        self._alert = False

    def flash_details(self) -> Dict[int, object]:
        """Last flash analysis per track ID (region, pulsing cells, signals). For debugging tools."""
        return {tid: st.last for tid, st in self._states.items() if st.last is not None}

    def _time(self, t: Optional[float]) -> float:
        step = 1.0 / self.cfg["runtime"]["fallback_fps"]
        if t is None:
            t = 0.0 if self._last_t is None else self._last_t + step
        elif self._last_t is not None and t <= self._last_t:
            t = self._last_t + 1e-3  # timestamps must move forward
        self._last_t = t
        return t

    def process_frame(self, frame_bgr: np.ndarray, t: Optional[float] = None,
                      detections: Optional[List[Detection]] = None) -> FrameResult:
        """`t` is the frame's timestamp in seconds. Pass `detections` to skip our own detector."""
        cfg = self.cfg
        self._frame += 1
        t = self._time(t)
        height, width = frame_bgr.shape[:2]

        if detections is None and self.detector is not None:
            every = cfg["detector"]["every_active"] if self._alert else cfg["detector"]["every_idle"]
            if self._frame - self._last_det_frame >= every:
                detections = self.detector.detect(frame_bgr)
                self._last_det_frame = self._frame
        if detections is not None:
            small = cfg["detector"]["min_box_px"]
            detections = [d for d in detections
                          if d.box[2] - d.box[0] >= small and d.box[3] - d.box[1] >= small]
        self.last_detections = detections

        tracks = self.tracker.update(detections, t)
        alive = {tr.id for tr in tracks}
        for gone in [tid for tid in self._states if tid not in alive]:
            del self._states[gone]

        brightness = float(frame_bgr[::8, ::8].max(axis=2).mean()) / 255.0
        result = FrameResult(frame=self._frame, t=t, width=width, height=height, devices=dict(self.devices))
        by_size = sorted(tracks, key=lambda tr: -(tr.box[2] - tr.box[0]) * (tr.box[3] - tr.box[1]))
        for rank, tr in enumerate(by_size):
            vehicle = VehicleResult(track_id=tr.id, box=tr.box, confidence=0.0, state=NONE,
                                    det_score=tr.score, reason="not analysed (too many vehicles)")
            if rank < cfg["fusion"]["max_tracks"]:
                st = self._states.setdefault(tr.id, _TrackState(cfg))
                flash = st.flash.update(frame_bgr, tr.box, t, brightness)
                st.last = flash
                state, certainty = st.fusion.update(flash, tr.score, t)
                vehicle.state, vehicle.confidence = state, certainty
                vehicle.flash_score, vehicle.flash_hz = flash.score, flash.hz
                vehicle.colors, vehicle.pulse, vehicle.reason = flash.colors, flash.pulse, flash.reason
                vehicle.motion = st.motion.update(tr.box, t)
                if state != NONE:
                    vehicle.lightbar_box = flash.lightbar_box
            (result.vehicles if vehicle.state in ACTIVE_STATES else result.candidates).append(vehicle)

        result.emergency_active = bool(result.vehicles)
        self._alert = any(v.state != NONE for v in result.vehicles + result.candidates)
        return result
