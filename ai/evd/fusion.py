"""Decision per vehicle: turns flash evidence into a stable state and a certainty.

    NONE -> SUSPECT (first flash) -> CONFIRMED (full on/off cycles) -> HOLD (evidence paused) -> NONE

The alert switches on fast and off slowly, so the output never flickers.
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
