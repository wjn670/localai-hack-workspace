"""Decision per vehicle: turns flash evidence into a stable state and a certainty.

    NONE -> SUSPECT (first flash) -> CONFIRMED (full on/off cycles) -> HOLD (evidence paused) -> NONE

The alert switches on fast and off slowly, so the output never flickers.

With `evidence_counter` on, a vehicle is only reported once its lamps have flashed for a while
(EvidenceCounter): real beacons keep flashing for seconds, most false ones come in short bursts.
"""
from __future__ import annotations

from typing import Tuple

from .flash import FlashFeatures
from .types import CONFIRMED, HOLD, NONE, SUSPECT


class TrackFusion:
    """One instance per tracked vehicle."""

    def __init__(self, cfg: dict):
        self.c = cfg
        self.state = NONE
        self.certainty = 0.0
        self._since = 0.0
        self._last_confirm_t = -1e9
        self._last_suspect_t = -1e9

    def update(self, flash: FlashFeatures, det_score: float, t: float) -> Tuple[str, float]:
        c = self.c
        if flash.flashing:
            self._last_confirm_t = t
        if flash.first_flash or flash.flashing:
            self._last_suspect_t = t

        if flash.flashing:
            self._enter(CONFIRMED, t)
        elif self.state == NONE:
            if flash.first_flash:
                self._enter(SUSPECT, t)
        elif self.state == SUSPECT:
            if t - self._last_suspect_t > c["suspect_timeout_s"]:
                self._enter(NONE, t)
        elif self.state == CONFIRMED:
            if t - self._last_confirm_t > c["confirm_grace_s"]:
                self._enter(HOLD, t)
        elif self.state == HOLD:
            if t - self._since > c["hold_s"]:
                self._enter(NONE, t)

        target = flash.score * (c["w_flash"] + c["w_det"] * min(max(det_score, 0.0), 1.0))
        rate = c["certainty_up"] if target > self.certainty else c["certainty_down"]
        self.certainty += rate * (target - self.certainty)
        if self.state == NONE and not flash.first_flash:
            self.certainty = min(self.certainty, target)
        return self.state, float(min(max(self.certainty, 0.0), 1.0))

    def reset(self) -> None:
        self.state, self.certainty = NONE, 0.0
        self._last_confirm_t = self._last_suspect_t = -1e9

    def _enter(self, state: str, t: float) -> None:
        if state != self.state:
            self.state = state
            self._since = t


def evidence_weight(c: dict, lf: dict, colors: list) -> float:
    """How much one second of passing the report gate counts: a big lamp group more, a small
    glint or a red-only light (brake lights, traffic lights) less. Shared by EvidenceCounter and
    the vehicle lock (lock.py)."""
    big = lf.get("area", 0.0) >= c["evidence_big_lamp_area"]
    weight = c["evidence_big_lamp_weight"] if big else c["evidence_small_lamp_weight"]
    if colors == ["red"]:
        weight *= c["evidence_red_only_weight"]
    return weight


class EvidenceCounter:
    """Seconds of evidence that this vehicle carries a flashing beacon. One per tracked vehicle.

    Fills while the vehicle passes the report gate, weighted by what its lamps look like (a big
    lamp group counts more, a small glint or a red-only light less), and drains slowly otherwise,
    so a real beacon survives short dropouts (blocked view, a missed detection). The vehicle is
    reported from `evidence_on_s` and stays reported until the level falls below `evidence_off_s`.
    Measured on the tune clips with honest per-vehicle truth (docs/decision-log.md).
    """

    def __init__(self, cfg: dict):
        self.c = cfg
        self.level = 0.0
        self.on = False

    def update(self, passed: bool, lf: dict, colors: list, dt: float, div: float = 1.0, floor: float = 0.0) -> bool:
        """`div` > 1 slows the filling (a vehicle next to a locked emergency vehicle, lit by it)."""
        c = self.c
        if passed:
            weight = max(evidence_weight(c, lf, colors), floor) / div  # floor: CLIP recognises it
            self.level = min(self.level + weight * dt, c["evidence_cap_s"])
        else:
            self.level = max(self.level - c["evidence_drain"] * dt, 0.0)
        if self.level >= c["evidence_on_s"]:
            self.on = True
        elif self.level < c["evidence_off_s"]:
            self.on = False
        return self.on

    def reset(self) -> None:
        self.level, self.on = 0.0, False
