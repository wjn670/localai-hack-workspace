"""The whole decision for one frame: detect -> track -> flash analysis -> fusion.

Two detectors can run:
  - the vehicle detector (COCO YOLO) finds every vehicle;
  - the optional emergency-vehicle model (our fine-tuned YOLO) says which vehicle is an
    ambulance or fire truck and whether its beacons look lit. A vehicle it recognises needs
    `fusion.min_report_certainty` to be reported; any other vehicle needs the stricter
    `fusion.min_report_certainty_untyped` (much stronger flashing), so ordinary cars with
    flickering lights stay quiet while unmarked police cars with real strobes still count.

No file access and no windows here, so the same code runs from
backend/run_dev.py (OpenCV) and from DL Streamer's gvapython element.
"""
from __future__ import annotations

from collections import deque
from typing import Deque, Dict, List, Optional, Tuple

import numpy as np

from .config import load_config
from .flash import FlashAnalyzer
from .fusion import EvidenceCounter, TrackFusion
from .lock import LockManager
from .looks import LooksModel
from .motion import MotionEstimator
from .tracker import IouTracker, iou, overlap_of_smaller
from .types import ACTIVE_STATES, CONFIRMED, HOLD, NONE, Detection, FrameResult, VehicleResult
from .windscreen import LampAnchor


class _TrackState:
    def __init__(self, cfg: dict):
        self.flash = FlashAnalyzer(cfg["flash"], cfg["fusion"]["alternation_bonus"])
        self.fusion = TrackFusion(cfg["fusion"])
        self.evidence = EvidenceCounter(cfg["fusion"])
        self.motion = MotionEstimator(cfg["motion"]["window_s"], cfg["motion"]["min_span_s"],
                                      cfg["motion"]["rate"])
        self.anchor = LampAnchor(cfg["windscreen"])
        self.last = None  # last FlashFeatures, for inspection
        self.types: Deque[Tuple[float, str, float, float]] = deque()  # (t, family, score, lights_on)
        self.look: Optional[float] = None  # does it look like an emergency vehicle (looks.py), smoothed
        self.look_sure = False  # CLIP was once sure: stays an emergency vehicle
        self.look_t = -1e9
        self.lamp_rel_y: Deque[float] = deque(maxlen=45)  # height of the flashing lamps in the box (0 = top)
        self.beacon_t = -1e9  # last time red/blue lamps flashed like a beacon (confirmed)
        self.boxes: Deque[Tuple[float, float, float, float]] = deque()  # (t, centre x, centre y, width)


def _family(label: str) -> str:
    """'ambulance_on' -> 'ambulance'; 'police' -> 'police'."""
    for suffix in ("_on", "_off"):
        if label.endswith(suffix):
            return label[: -len(suffix)]
    return label


class Pipeline:
    def __init__(self, cfg: Optional[dict] = None, detector=None, type_detector=None):
        """`detector` is anything with detect(frame) -> [Detection] and a `device` name, or None
        when detections come from outside (DL Streamer's gvadetect, or a replay file).
        `type_detector` (optional) is the emergency-vehicle model, same interface."""
        self.cfg = cfg or load_config()
        self.detector = detector
        self.type_detector = type_detector
        self.last_type_detections: List[Detection] = []
        self._last_type_frame = -10 ** 9
        tc = self.cfg["tracker"]
        self.tracker = IouTracker(tc["iou_match"], tc["center_match"], tc["max_age_s"], tc["smooth"])
        self.devices = {"detector": getattr(detector, "device", "external")}
        # "Looks like an emergency vehicle" (looks.py), when switched on in config: it then takes
        # over from the emergency-vehicle detector, which is not run at all.
        self.looks = LooksModel.load(self.cfg)
        if self.looks is not None:
            self.devices["looks model"] = self.looks.device
        elif type_detector is not None:
            self.devices["ev model"] = getattr(type_detector, "device", "external")
        self.last_detections: Optional[List[Detection]] = None  # None = no detector run on this frame
        self._states: Dict[int, _TrackState] = {}
        self._frame = -1
        self._last_det_frame = -10 ** 9
        self._last_t: Optional[float] = None
        self._alert = False
        # Vehicle lock (lock.py): None while switched off.
        self.lock = LockManager(self.cfg) if self.cfg.get("lock", {}).get("enabled", False) else None

    def _not_a_vehicle_ahead(self, vehicle: VehicleResult, follow: Optional[float], width: int,
                             height: int) -> Optional[str]:
        """Why an alerting vehicle can't be an emergency vehicle ahead of us, or None."""
        fc = self.cfg["fusion"]
        x1, y1, x2, y2 = vehicle.box
        if x2 - x1 > fc.get("max_box_width", 9) * width:
            return "box wider than %d%% of the frame (dashcam bonnet)" % (100 * fc["max_box_width"])
        bar = vehicle.lamp_box or vehicle.lightbar_box  # flashing-cell outline (as measured), not the shown bar
        if bar is not None and (bar[1] + bar[3]) / 2 > fc.get("max_lamp_y", 9) * height:
            return "flashing light low in the frame (our bonnet or the road, not a roof)"
        if follow is not None and follow < self.cfg["windscreen"]["anchor_min_follow"]:
            return "flashing light stays put while the vehicle moves (windscreen reflection)"
        recognised = vehicle.type_score >= fc["type_min_score"]
        if self.type_detector is not None and not recognised and \
                (x2 - x1) * (y2 - y1) > fc.get("max_untyped_box_area", 9) * width * height:
            return "huge box the emergency-vehicle model does not recognise (building, wall)"
        return None

    def _resolve_shared_lamps(self, result: FrameResult) -> None:
        """The same flashing lamps can fall inside two overlapping vehicles (an ambulance passing
        in front of a car). They belong to the vehicle where they sit at the top, like a lightbar;
        the other vehicle loses that evidence and goes back to NONE."""
        lit = [v for v in result.vehicles + result.candidates if v.state != NONE and v.lamp_box]
        if len(lit) < 2:
            return
        def fit(v: VehicleResult) -> float:
            b, lb = v.box, v.lamp_box
            rel = ((lb[1] + lb[3]) / 2.0 - b[1]) / max(b[3] - b[1], 1.0)
            return abs(rel - self.cfg["fusion"]["lightbar_rel_y"])
        losers = set()
        for i, a in enumerate(lit):
            for b in lit[i + 1:]:
                if overlap_of_smaller(a.lamp_box, b.lamp_box) < 0.5:
                    continue
                losers.add(id(b) if fit(a) <= fit(b) else id(a))
        if not losers:
            return
        for v in list(result.vehicles):
            if id(v) in losers:
                result.vehicles.remove(v)
                result.candidates.append(v)
        for v in result.candidates:
            if id(v) in losers:
                v.state, v.confidence, v.lightbar_box, v.lamp_box = NONE, 0.0, None, None
                v.reason = "flashing lamps belong to an overlapping vehicle"
                self._states[v.track_id].fusion.reset()

    def _apply_evidence(self, result: FrameResult, dt: float, divs: Optional[Dict[int, float]] = None) -> None:
        """Report only vehicles whose evidence counter is on (fusion.evidence_counter). A vehicle
        the counter keeps while it briefly fails the gate is reported as HOLD. A vehicle that just
        lost shared lamps to an overlapping one keeps its evidence: resetting it measurably dropped
        the real emergency vehicle at the moments it passes another car. `divs`: slower evidence for
        vehicles lit up by a locked emergency vehicle (lock.py)."""
        divs = divs or {}
        passed = {id(v) for v in result.vehicles}
        reported, others = [], []
        for v in result.vehicles + result.candidates:
            st = self._states.get(v.track_id)
            if st is None:
                others.append(v)
                continue
            fcfg = self.cfg["fusion"]
            typed = (v.type_score or 0.0) >= fcfg.get("evidence_typed_score", 9)
            if st.evidence.update(id(v) in passed, v.lf, v.colors, dt, divs.get(v.track_id, 1.0),
                                  fcfg.get("evidence_typed_weight", 0.0) if typed else 0.0):
                if v.state not in ACTIVE_STATES:
                    v.state = HOLD
                reported.append(v)
            else:
                others.append(v)
        result.vehicles, result.candidates = reported, others

    def _sync_features(self, result: FrameResult, signals: Dict[int, Optional[np.ndarray]]) -> None:
        """Lamps on different vehicles that flash in perfect sync are usually ONE source and its
        reflections (beacons lighting up the cars around them). Only the brightest is the source."""
        lit = [v for v in result.vehicles + result.candidates
               if v.state != NONE and signals.get(v.track_id) is not None and signals[v.track_id].size >= 8]
        for v in lit:
            v.lf["synced_with"] = 0
            v.lf["brightest_of_synced"] = True
        for i, a in enumerate(lit):
            for b in lit[i + 1:]:
                sa, sb = signals[a.track_id], signals[b.track_id]
                n = min(sa.size, sb.size)
                x, y = sa[-n:], sb[-n:]
                if x.std() <= 1e-9 or y.std() <= 1e-9:
                    continue
                if float(np.corrcoef(x, y)[0, 1]) > 0.8:
                    a.lf["synced_with"] += 1
                    b.lf["synced_with"] += 1
                    if x.max() >= y.max():
                        b.lf["brightest_of_synced"] = False
                    else:
                        a.lf["brightest_of_synced"] = False

    def _update_looks(self, frame_bgr: np.ndarray, t: float, analysed) -> None:
        """Asks the looks model about every flashing vehicle it has not seen for `looks.every_s`
        (one batch per frame), and smooths each vehicle's answer over time."""
        lc = self.cfg["looks"]
        todo = [(tr, v) for tr, v in analysed
                if v.state != NONE and tr.id in self._states and tr.box[3] - tr.box[1] >= lc["min_box_px"]
                and t - self._states[tr.id].look_t >= lc["every_s"]]
        if not todo:
            return
        scores = self.looks.score(frame_bgr, [tr.box for tr, _ in todo])
        for (tr, _), s in zip(todo, scores):
            if s is None:
                continue
            st = self._states[tr.id]
            st.look = s if st.look is None else lc["memory"] * st.look + (1 - lc["memory"]) * s
            # Once CLIP is sure (an ambulance seen up close), it stays one when it looks smaller again.
            st.look_sure = st.look_sure or st.look >= lc.get("sure_score", 0.8)
            if st.look_sure:
                st.look = max(st.look, lc.get("sure_score", 0.8))
            st.look_t = t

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
        previous_t = self._last_t
        t = self._time(t)
        dt = 0.0 if previous_t is None else t - previous_t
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
        type_dets: Optional[List[Detection]] = None
        if self.type_detector is not None and self.looks is None:
            every = cfg["detector"]["type_every"]
            if self._frame - self._last_type_frame >= every:
                type_dets = [d for d in self.type_detector.detect(frame_bgr) if d.score >= cfg["detector"]["type_conf"]]
                self._last_type_frame = self._frame
                self.last_type_detections = type_dets
            # An emergency vehicle the vehicle detector missed becomes a vehicle too (switched off by
            # default: on real clips the model also boxes buildings, signs and buses as ambulances).
            if type_dets and detections is not None and cfg["detector"].get("type_adds_vehicles", False):
                for d in type_dets:
                    if all(iou(d.box, o.box) < 0.3 for o in detections):
                        detections.append(Detection(d.box, d.score, -1, _family(d.label)))
        self.last_detections = detections

        tracks = self.tracker.update(detections, t)
        alive = {tr.id for tr in tracks}
        for gone in [tid for tid in self._states if tid not in alive]:
            del self._states[gone]

        brightness = float(frame_bgr[::8, ::8].max(axis=2).mean()) / 255.0
        result = FrameResult(frame=self._frame, t=t, width=width, height=height, devices=dict(self.devices))
        by_size = sorted(tracks, key=lambda tr: -(tr.box[2] - tr.box[0]) * (tr.box[3] - tr.box[1]))
        signals: Dict[int, Optional[np.ndarray]] = {}
        analysed: List[Tuple[object, VehicleResult, Optional[float]]] = []
        for rank, tr in enumerate(by_size):
            vehicle = VehicleResult(track_id=tr.id, box=tr.box, confidence=0.0, state=NONE,
                                    det_score=tr.score, reason="not analysed (too many vehicles)")
            follow = None
            if rank < cfg["fusion"]["max_tracks"]:
                st = self._states.setdefault(tr.id, _TrackState(cfg))
                # CLIP is sure it is an ambulance / fire truck / police car: its amber lamps are part of
                # the beacon, not a turn signal (ambulances flash red + amber).
                st.flash.trust_amber = (self.looks is not None and st.look is not None
                                        and st.look >= cfg["looks"].get("amber_ok_score", 0.6)) \
                    or t - st.beacon_t <= cfg["fusion"].get("amber_after_beacon_s", 2.0)
                flash = st.flash.update(frame_bgr, tr.box, t, brightness)
                st.last = flash
                if type_dets is not None:
                    match = max(type_dets, key=lambda d: iou(d.box, tr.box), default=None)
                    if match is not None and iou(match.box, tr.box) >= 0.3:
                        on = match.score if match.label.endswith("_on") else 0.0
                        st.types.append((t, _family(match.label), match.score, on))
                while st.types and t - st.types[0][0] > cfg["detector"]["type_memory_s"]:
                    st.types.popleft()
                if st.types:
                    best = max(st.types, key=lambda x: x[2])
                    vehicle.vehicle_type, vehicle.type_score = best[1], best[2]
                    vehicle.lights_on_score = max(x[3] for x in st.types)
                state, certainty = st.fusion.update(flash, tr.score, t)
                vehicle.state, vehicle.confidence = state, certainty
                vehicle.flash_score, vehicle.flash_hz = flash.score, flash.hz
                vehicle.colors, vehicle.pulse, vehicle.reason = flash.colors, flash.pulse, flash.reason
                vehicle.motion = st.motion.update(tr.box, t)
                vehicle.lf = dict(flash.lf)
                follow = st.anchor.update(t, tr.box, flash.lamp_box)  # cell outline: as measured in ai-static
                if follow is not None:
                    vehicle.lf["lamp_follow"] = round(follow, 3)
                signals[tr.id] = flash.lamp_signal
                if state != NONE:
                    vehicle.lightbar_box, vehicle.lamp_box = flash.lightbar_box, flash.lamp_box
            analysed.append((tr, vehicle, follow))
        if self.looks is not None:
            self._update_looks(frame_bgr, t, [(tr, v) for tr, v, _ in analysed])

        vetoed = set()  # turned down by the CLIP check or a camera rule: the lock must not report them either
        for tr, vehicle, follow in analysed:
            # Only confident emergency vehicles are reported (JSON, overlay). Weaker evidence keeps
            # building up in the background, invisible, until it is strong enough.
            fc = cfg["fusion"]
            blocked = False
            if self.looks is not None:
                lc = cfg["looks"]
                look = self._states[tr.id].look if tr.id in self._states else None
                typed = look is not None and look >= lc["min_score"]
                blocked = look is not None and not typed and lc.get("block_ordinary", False)
                if look is not None:
                    vehicle.vehicle_type, vehicle.type_score = ("emergency" if typed else "ordinary"), look
            else:
                typed = self.type_detector is None or vehicle.type_score >= fc["type_min_score"]
            needed = fc["min_report_certainty"] if typed else fc["min_report_certainty_untyped"]
            reported = vehicle.state in ACTIVE_STATES and vehicle.confidence >= needed
            if blocked:
                vetoed.add(tr.id)
            if reported and blocked:
                reported = False
                vehicle.reason = "flashes, but looks like an ordinary vehicle (%.2f)" % vehicle.type_score
            st = self._states.get(tr.id)
            if st is not None:
                bx1, by1, bx2, by2 = tr.box
                st.boxes.append((t, (bx1 + bx2) / 2, (by1 + by2) / 2, bx2 - bx1))
                while st.boxes and t - st.boxes[0][0] > fc.get("still_s", 2.0):
                    st.boxes.popleft()
            if st is not None and vehicle.colors and "rel_y" in vehicle.lf:
                st.lamp_rel_y.append(float(vehicle.lf["rel_y"]))
                if vehicle.state == CONFIRMED:
                    st.beacon_t = t
            if reported and st is not None and len(st.lamp_rel_y) >= 8:
                # Lamps that keep sitting at headlight height are headlights or reflections in them,
                # not a beacon on the roof (beacons: median ~0.15 of the box height from the top).
                low = sorted(st.lamp_rel_y)[len(st.lamp_rel_y) // 2]
                _, cx0, cy0, w0 = st.boxes[0]
                _, cx1, cy1, w1 = st.boxes[-1]
                still = st.boxes[-1][0] - st.boxes[0][0] >= 0.8 * fc.get("still_s", 2.0) and \
                    max(abs(cx1 - cx0), abs(cy1 - cy0), abs(w1 - w0)) <= fc.get("still_move", 0.15) * max(w1, 1.0)
                st.headlights = getattr(st, "headlights", False) or (low >= fc.get("max_lamp_rel_y", 9) and still)
                if st.headlights:
                    reported = False
                    vehicle.reason = "standing still, flashing lamps at headlight height (%.2f of the box): headlights or reflections" % low
                    vetoed.add(tr.id)
            if reported:
                why_not = self._not_a_vehicle_ahead(vehicle, follow, width, height)
                if why_not:
                    reported, vehicle.reason = False, why_not
                    vetoed.add(tr.id)
            (result.vehicles if reported else result.candidates).append(vehicle)

        self._sync_features(result, signals)
        self._resolve_shared_lamps(result)
        passed = {v.track_id for v in result.vehicles}  # through the report gate this frame
        flashes = {tid: self._states[tid].last for tid in signals}  # analysed in this frame
        divs = self.lock.divisors(result.vehicles + result.candidates, flashes) if self.lock is not None else {}
        if cfg["fusion"].get("evidence_counter", False):
            self._apply_evidence(result, dt, divs)
        if self.lock is not None:
            seen_ago = {tr.id: t - tr.last_seen_t for tr in tracks}
            self.lock.update(result, alive, seen_ago, flashes, passed, divs, dt, vetoed)
        result.emergency_active = bool(result.vehicles)
        self._alert = any(v.state != NONE for v in result.vehicles + result.candidates)
        return result
