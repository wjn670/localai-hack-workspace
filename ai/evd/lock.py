"""Vehicle lock: a vehicle that flashed like a beacon long enough stays alerted through short gaps.

Real beacons flash for seconds (longest continuous alert 4.4 s on average), false ones in short
bursts (1.1 s). Once a vehicle has `lock.on_s` of weighted flash evidence it is LOCKED:
  - while visible it is reported (CONFIRMED, or HOLD without fresh evidence) until `lock.hold_s`
    after its last evidence; its lights clearly switched off (`FlashFeatures.lit` False for
    `lock.dark_s`) unlock it early, so the "lights off" trap still goes quiet;
  - while the tracker does not really see it (`lock.unseen_s` since the last detection) nothing is
    reported: no alert hanging in the air;
  - when its track is dropped, the lock waits as a ghost (last box) for `lock.ghost_s`; a new track
    on the same spot takes it over and is reported at once. A ghost at the frame edge is dropped
    (the vehicle drove out);
  - vehicles near a locked one whose lamps flash in its rhythm (its beacon lighting them up) collect
    evidence `lock.near_synced_div` times slower; other vehicles `near_div` / `far_div`.
Never locks: a reflection (lamps in sync with a brighter vehicle) or a box wider than
`fusion.max_box_width` (the dashcam's own bonnet). Penalties use the locks of the previous frame.
Contract with the overlay and viewers: team/LOCK_PLAN.md.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Set

import numpy as np

from .flash import FlashFeatures
from .fusion import evidence_weight
from .tracker import iou
from .types import CONFIRMED, HOLD, Box, FrameResult, VehicleResult


@dataclass
class _Lock:
    level: float = 0.0  # seconds of weighted flash evidence
    locked: bool = False
    last_evidence_t: float = -1e9
    dark_since: Optional[float] = None
    last_box: Optional[Box] = None
    conf: float = 0.0  # certainty shown while locked
    signal: Optional[np.ndarray] = None  # last lamp signal, for the sync test of its neighbours


@dataclass
class _Ghost:
    lock: _Lock
    box: Box
    expire_t: float


def _centre_distance(a: Box, b: Box) -> float:
    """Centre distance in widths of box b."""
    dx = (a[0] + a[2] - b[0] - b[2]) / 2.0
    dy = (a[1] + a[3] - b[1] - b[3]) / 2.0
    return float(np.hypot(dx, dy)) / max(b[2] - b[0], 1.0)


def _synced(a: Optional[np.ndarray], b: Optional[np.ndarray], limit: float) -> bool:
    """Same test as Pipeline._sync_features: the two lamp signals rise and fall together."""
    if a is None or b is None:
        return False
    n = min(a.size, b.size)
    if n < 8:
        return False
    x, y = a[-n:], b[-n:]
    if x.std() <= 1e-9 or y.std() <= 1e-9:
        return False
    return float(np.corrcoef(x, y)[0, 1]) > limit


class LockManager:
    def __init__(self, cfg: dict):
        self.c = cfg["lock"]
        self.fc = cfg["fusion"]
        self._locks: Dict[int, _Lock] = {}
        self._ghosts: List[_Ghost] = []
        self._prev: Dict[int, _Lock] = {}  # locks of the previous frame (penalties)

    def divisors(self, vehicles: List[VehicleResult], signals: Dict[int, Optional[np.ndarray]]) -> Dict[int, float]:
        """How much slower each vehicle collects evidence because of the locks of the previous frame."""
        c, out = self.c, {}
        if not self._prev:
            return out
        for v in vehicles:
            div = 1.0
            for tid, lk in self._prev.items():
                if tid == v.track_id or lk.last_box is None:
                    continue
                if _centre_distance(v.box, lk.last_box) <= c["near_widths"]:
                    lock_signal = signals.get(tid) if signals.get(tid) is not None else lk.signal
                    near = c["near_synced_div"] if _synced(signals.get(v.track_id), lock_signal, c["sync_corr"]) \
                        else c["near_div"]
                    div = max(div, near)
                else:
                    div = max(div, c["far_div"])
            if div != 1.0:
                out[v.track_id] = div
        return out

    def _take_over(self, box: Box) -> Optional[_Lock]:
        """A ghost on this spot hands its lock to the new track (one ghost, one track)."""
        c = self.c
        for g in self._ghosts:
            if iou(box, g.box) >= c["ghost_iou"] or _centre_distance(box, g.box) <= c["ghost_center"]:
                self._ghosts.remove(g)
                return g.lock
        return None

    def update(self, result: FrameResult, alive: Set[int], seen_ago: Dict[int, float], flashes: Dict[int, FlashFeatures],
               passed: Set[int], divs: Dict[int, float], dt: float) -> None:
        c, fc, t = self.c, self.fc, result.t
        width, height = result.width, result.height
        # Dropped tracks: a lock waits as a ghost, unless the vehicle left at the frame edge.
        for tid in [tid for tid in self._locks if tid not in alive]:
            lk = self._locks.pop(tid)
            if lk.locked and lk.last_box is not None:
                x1, y1, x2, y2 = lk.last_box
                if x1 > 2 and y1 > 2 and x2 < width - 2 and y2 < height - 2:
                    self._ghosts.append(_Ghost(lk, lk.last_box, t + c["ghost_s"]))
        self._ghosts = [g for g in self._ghosts if g.expire_t >= t]

        for v in list(result.vehicles) + list(result.candidates):
            flash = flashes.get(v.track_id)
            if flash is None:  # not analysed this frame (too many vehicles)
                continue
            lk = self._locks.get(v.track_id)
            if lk is None:
                lk = self._take_over(v.box) or _Lock()
                self._locks[v.track_id] = lk
            visible = seen_ago.get(v.track_id, 1e9) <= c["unseen_s"]
            evidence = visible and (v.track_id in passed or flash.flashing)
            if evidence:
                weight = evidence_weight(fc, v.lf, v.colors)
                if v.lf.get("area", 0.0) >= fc["evidence_big_lamp_area"]:
                    weight = max(weight, c["big_lamp_weight"])
                if v.lf.get("alternating"):
                    weight = max(weight, c["alternating_weight"])
                if v.type_score >= fc["type_min_score"]:
                    weight = max(weight, c["typed_weight"])
                lk.level = min(lk.level + weight * dt / divs.get(v.track_id, 1.0), 2.0 * c["on_s"])
                lk.last_evidence_t = t
                lk.conf = max(lk.conf, v.confidence)
            elif not lk.locked:
                lk.level = max(lk.level - fc["evidence_drain"] * dt, 0.0)
            reflection = int(v.lf.get("synced_with", 0) or 0) > 0 and v.lf.get("brightest_of_synced") is False
            too_wide = v.box[2] - v.box[0] > fc.get("max_box_width", 9) * width
            if not lk.locked and lk.level >= c["on_s"] and not reflection and not too_wide:
                lk.locked, lk.dark_since = True, None
            if lk.locked:
                if visible and flash.lit is False:
                    lk.dark_since = t if lk.dark_since is None else lk.dark_since
                else:
                    lk.dark_since = None
                if t - lk.last_evidence_t > c["hold_s"] or \
                        (lk.dark_since is not None and t - lk.dark_since >= c["dark_s"]):
                    self._locks[v.track_id] = lk = _Lock()
            lk.last_box = v.box
            if flash.lamp_signal is not None:
                lk.signal = flash.lamp_signal

            # Reporting: only what the tracker really sees; a visible locked vehicle always.
            if not visible:
                if v in result.vehicles:
                    result.vehicles.remove(v)
                    result.candidates.append(v)
                continue
            if lk.locked:
                lk.conf = max(v.confidence, lk.conf - c["certainty_down"] * dt)
                v.locked, v.confidence = True, lk.conf
                v.lock_left_s = max(c["hold_s"] - (t - lk.last_evidence_t), 0.0)
                if v.state != CONFIRMED:
                    v.state = HOLD
                if v in result.candidates:
                    result.candidates.remove(v)
                    result.vehicles.append(v)
        self._prev = {tid: lk for tid, lk in self._locks.items() if lk.locked}
