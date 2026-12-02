"""Light reflected in our own windscreen is never on the vehicle behind it.

A reflection in the glass moves with the camera: it stays on the same pixels while the vehicles
ahead slide across the frame. So if a vehicle's box travels while its flashing lamps stay put,
those lamps are a reflection laid over it, not its own.
"""
from __future__ import annotations

from collections import deque
from typing import Deque, Optional, Tuple

import numpy as np

from .types import Box


class LampAnchor:
    """Does this vehicle's lightbar travel with the vehicle, or stay on the same frame pixels?"""

    def __init__(self, c: dict):
        self.c = c
        self._hist: Deque[Tuple[float, float, float, float, float, float]] = deque()  # t, box cx, cy, w, lamp cx, cy

    def update(self, t: float, box: Box, lightbar: Optional[Box]) -> Optional[float]:
        """How far the lamps moved compared with the box (1 = together, 0 = lamps stood still),
        over the last `anchor_window_s`. None while the box has not moved enough to tell."""
        c = self.c
        while self._hist and t - self._hist[0][0] > c["anchor_window_s"]:
            self._hist.popleft()
        if lightbar is not None:
            self._hist.append((t, (box[0] + box[2]) / 2, (box[1] + box[3]) / 2, max(box[2] - box[0], 1.0),
                               (lightbar[0] + lightbar[2]) / 2, (lightbar[1] + lightbar[3]) / 2))
        if len(self._hist) < 6 or self._hist[-1][0] - self._hist[0][0] < c["anchor_min_span_s"]:
            return None
        h = np.array(self._hist)
        tt = h[:, 0] - h[:, 0].mean()
        span = h[-1, 0] - h[0, 0]
        width = float(h[:, 3].mean())

        def travel(x: np.ndarray, y: np.ndarray) -> float:  # straight-line movement over the window, box widths
            return float(np.hypot(np.polyfit(tt, x, 1)[0], np.polyfit(tt, y, 1)[0])) * span / width

        box_move = travel(h[:, 1], h[:, 2])
        if box_move < c["anchor_min_move"]:
            return None
        return travel(h[:, 4], h[:, 5]) / box_move
