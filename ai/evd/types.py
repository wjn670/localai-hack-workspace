"""Shared data types and the two JSON formats (docs/SPEC.md section 2).

Both runners (backend/run_dev.py and the DL Streamer bridge) serialise through
FrameResult, so they always produce the same JSON.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

Box = Tuple[float, float, float, float]  # x_min, y_min, x_max, y_max in original frame pixels

NONE = "NONE"
SUSPECT = "SUSPECT"
CONFIRMED = "CONFIRMED"
HOLD = "HOLD"
ACTIVE_STATES = (CONFIRMED, HOLD)


@dataclass
class Detection:
    box: Box
    score: float
    class_id: int = -1
    label: str = "vehicle"
    track_id: Optional[int] = None  # set when an external tracker (gvatrack) already assigned IDs


@dataclass
class Track:
    id: int
    box: Box
    score: float
    class_id: int
    label: str
    first_t: float
    last_seen_t: float
    hits: int = 1
    velocity: Tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)  # box change per second


@dataclass
class VehicleResult:
    track_id: int
    box: Box
    confidence: float  # fused certainty, 0-1
    state: str
    lightbar_box: Optional[Box] = None
    lamp_box: Optional[Box] = None  # internal (not in JSON): flashing-cell outline, decides shared lamps
    flash_hz: float = 0.0
    colors: List[str] = field(default_factory=list)
    motion: str = "unknown"
    source: str = "detector+flash"
    det_score: float = 0.0
    flash_score: float = 0.0
    pulse: float = 0.0  # current red+blue light energy in the ROI (the viewer plots this)
    reason: str = ""
    vehicle_type: str = ""  # from the emergency-vehicle model: "ambulance", "firetruck" or ""
    type_score: float = 0.0  # its confidence over the last moment, 0-1
    lights_on_score: float = 0.0  # its single-frame opinion that the beacons are lit, 0-1
    lf: Dict[str, object] = field(default_factory=dict)  # light features (debug JSON, rules)
    locked: bool = False      # this vehicle holds a lock (alerted even without fresh evidence)
    lock_left_s: float = 0.0  # seconds until the lock expires without new evidence (0 when not locked)


def _int_box(box: Box, width: int, height: int) -> List[int]:
    x1, y1, x2, y2 = box
    x1 = int(min(max(round(x1), 0), width - 1))
    y1 = int(min(max(round(y1), 0), height - 1))
    x2 = int(min(max(round(x2), x1 + 1), width))
    y2 = int(min(max(round(y2), y1 + 1), height))
    return [x1, y1, x2, y2]


@dataclass
class FrameResult:
    frame: int
    t: float
    width: int
    height: int
    emergency_active: bool = False
    vehicles: List[VehicleResult] = field(default_factory=list)  # CONFIRMED or HOLD
    candidates: List[VehicleResult] = field(default_factory=list)  # every other tracked vehicle
    fps: float = 0.0
    devices: Dict[str, str] = field(default_factory=dict)

    def to_spec(self) -> dict:
        """The exact per-frame object from the challenge brief."""
        vehicles = []
        if self.emergency_active:
            for v in self.vehicles:
                item = {
                    "confidence": round(float(min(max(v.confidence, 0.0), 1.0)), 3),
                    "box_2d": _int_box(v.box, self.width, self.height),
                }
                if v.lightbar_box is not None:
                    item["lightbar_box_2d"] = _int_box(v.lightbar_box, self.width, self.height)
                vehicles.append(item)
        return {"emergency_active": bool(self.emergency_active and vehicles), "vehicles": vehicles}

    def _debug_vehicle(self, v: VehicleResult) -> dict:
        item = {
            "track_id": v.track_id,
            "confidence": round(float(v.confidence), 3),
            "box_2d": _int_box(v.box, self.width, self.height),
            "state": v.state,
            "certainty": round(float(v.confidence), 3),
            "flash_hz": round(float(v.flash_hz), 2),
            "colors": list(v.colors),
            "motion": v.motion,
            "source": v.source,
            "det_score": round(float(v.det_score), 3),
            "flash_score": round(float(v.flash_score), 3),
            "pulse": round(float(v.pulse), 5),
            "reason": v.reason,
            "vehicle_type": v.vehicle_type,
            "type_score": round(float(v.type_score), 3),
            "lights_on_score": round(float(v.lights_on_score), 3),
            "lf": v.lf,
            "locked": bool(v.locked),
            "lock_left_s": round(float(v.lock_left_s), 2),
        }
        if v.lightbar_box is not None:
            item["lightbar_box_2d"] = _int_box(v.lightbar_box, self.width, self.height)
        return item

    def to_debug(self) -> dict:
        """Our own format: explains every decision. Feeds the viewer and eval."""
        spec = self.to_spec()
        return {
            "frame": self.frame,
            "t": round(float(self.t), 4),
            "fps": round(float(self.fps), 1),
            "devices": dict(self.devices),
            "emergency_active": spec["emergency_active"],
            "vehicles": [self._debug_vehicle(v) for v in self.vehicles] if spec["emergency_active"] else [],
            "candidates": [self._debug_vehicle(v) for v in self.candidates],
        }
