"""Is the vehicle coming towards us, standing still (relative to us) or leaving?

Read from how fast its box grows or shrinks. This is what a traffic system needs:
approaching = clear the way, stationary = warn only, receding = back to normal.
"""
from __future__ import annotations

from collections import deque
from typing import Deque, Tuple

import numpy as np

from .types import Box


class MotionEstimator:
    def __init__(self, window_s: float = 1.5, min_span_s: float = 0.5, rate: float = 0.15):
        self.window_s = window_s
        self.min_span_s = min_span_s
        self.rate = rate
        self._hist: Deque[Tuple[float, float]] = deque()

    def update(self, box: Box, t: float) -> str:
        area = max((box[2] - box[0]) * (box[3] - box[1]), 1.0)
        self._hist.append((t, float(np.log(area))))
        while self._hist and t - self._hist[0][0] > self.window_s:
            self._hist.popleft()
        if len(self._hist) < 4 or self._hist[-1][0] - self._hist[0][0] < self.min_span_s:
            return "unknown"
        ts = np.array([h[0] for h in self._hist])
        ys = np.array([h[1] for h in self._hist])
        slope = float(np.polyfit(ts - ts[0], ys, 1)[0])  # relative area growth per second
        if slope > self.rate:
            return "approaching"
        if slope < -self.rate:
            return "receding"
        return "stationary"
