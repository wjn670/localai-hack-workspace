"""Flash-first path: finds pulsing emergency lights anywhere in the frame, without a vehicle box.

At night, far away, or in glare the detector often sees no vehicle at all, while the
lights are the brightest thing in the picture. This path watches the whole frame at low
resolution: every cell keeps its own steady colour level, and a cell "pulses" when its
red/blue/violet light rises clearly above that level and drops again, several times, at
an emergency-light rate. Neighbouring pulsing cells form a blob; each blob is a candidate
emergency light with its own on/off count and frequency.

Stricter than the vehicle path on purpose (no vehicle to back it up):
- it needs saturated colour (red, blue, violet); white-only pulses are ignored, so
  tunnel lamps and passing street lights don't count;
- it needs more on/off changes (`min_transitions`);
- the cells are coarse (max-pooled), so a light that drifts a little stays in one cell,
  while steady lights sweeping across the image don't repeat in the same cell.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Deque, List, Tuple

import cv2
import numpy as np

from .types import Box


@dataclass
class LightBlob:
    box: Box  # pulsing lights, frame pixels
    vehicle_box: Box  # estimated vehicle under the lights
    transitions: int
    hz: float
    strength: float  # 0-1
    colors: List[str] = field(default_factory=list)


def emergency_light_maps(hsv: np.ndarray, c: dict) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Per-pixel light energy: (red, blue, white cores, amber), each 0-1-ish, float32.

    Real emergency LEDs on video: red and blue in the centre of the glow are often
    overexposed to white with a cyan, violet or pink rim. So:
    - red  = hues around red and pink/violet-red,
    - blue = hues from cyan through blue to violet,
    - white cores = very bright, weakly saturated pixels (counted separately),
    - amber = turn signals, hazards, work beacons (used to reject).
    """
    hue, sat, val = hsv[..., 0], hsv[..., 1].astype(np.float32), hsv[..., 2].astype(np.float32)
    soft = float(c["soft"])
    colour_lit = np.clip((sat - c["s_min"]) / soft, 0, 1) * np.clip((val - c["v_min"]) / soft, 0, 1)
    weight = colour_lit * sat * val / 65025.0
    red = np.where((hue >= c["red_h"][0]) | (hue <= c["red_h"][1]), weight, 0.0)
    blue = np.where((hue >= c["blue_h"][0]) & (hue <= c["blue_h"][1]), weight, 0.0)
    amber = np.where((hue >= c["amber_h"][0]) & (hue <= c["amber_h"][1]), weight, 0.0)
    white = np.clip((val - c["white_v_min"]) / max(255.0 - c["white_v_min"], 1.0), 0, 1) * \
        np.clip((c["white_s_max"] - sat) / max(float(c["white_s_max"]), 1.0), 0, 1)
    return red.astype(np.float32), blue.astype(np.float32), white.astype(np.float32), amber.astype(np.float32)


class FlashMap:
    def __init__(self, cfg: dict, colour_cfg: dict):
        self.c = cfg
        self.colour = colour_cfg
        self._t: Deque[float] = deque()
        self._maps: Deque[np.ndarray] = deque()  # (3, h, w): red, blue, amber per cell
        self._shape: Tuple[int, int] = (0, 0)

    def update(self, frame_bgr: np.ndarray, t: float, global_norm: float) -> List[LightBlob]:
        c = self.c
        height, width = frame_bgr.shape[:2]
        work_w = int(c["work_width"])
        work_h = max(8, int(round(height * work_w / width)))
        small = cv2.resize(frame_bgr, (work_w, work_h), interpolation=cv2.INTER_AREA)
        red, blue, _, amber = emergency_light_maps(cv2.cvtColor(small, cv2.COLOR_BGR2HSV), self.colour)
        pool = int(c["pool"])
        cell_w, cell_h = max(1, work_w // pool), max(1, work_h // pool)
        stack = np.stack([red, blue, amber]) * global_norm
        # Max-pool into coarse cells: a small light that drifts a few pixels stays in its cell.
        cells = stack[:, :cell_h * pool, :cell_w * pool].reshape(3, cell_h, pool, cell_w, pool).max(axis=(2, 4))

        if self._shape != (cell_h, cell_w):
            self._t.clear()
            self._maps.clear()
            self._shape = (cell_h, cell_w)
        self._t.append(t)
        self._maps.append(cells)
        while self._t and t - self._t[0] > c["window_s"]:
            self._t.popleft()
            self._maps.popleft()
        if len(self._t) < 6 or self._t[-1] - self._t[0] < c["min_span_s"]:
            return []

        series = np.stack(self._maps)  # (n, 3, h, w)
        ts = np.array(self._t)
        # Steady level per cell, widened by one cell so slow drift does not count as a pulse.
        steady = series.min(axis=0)
        steady = np.stack([cv2.dilate(m, np.ones((3, 3), np.uint8)) for m in steady])
        pulsing = np.clip(series - (steady * (1 + c["rise_rel"]) + c["floor"])[None], 0, None)
        light = pulsing[:, 0] + pulsing[:, 1]  # (n, h, w)
        amber_light = pulsing[:, 2]

        swing = light.max(axis=0)
        active = swing >= c["amp_min"]
        if not active.any():
            return []
        # On/off per cell: above half of its own swing = on.
        on = light >= 0.5 * swing[None]
        changes = (on[1:] != on[:-1]) & active[None]
        transitions = changes.sum(axis=0)
        # Amber-dominated cells are turn signals or beacons, never emergency blobs.
        amber_cells = amber_light.max(axis=0) >= c["amber_dominance"] * swing
        candidate = (transitions >= c["min_transitions"]) & active & ~amber_cells
        if not candidate.any():
            return []

        count, labels, stats, _ = cv2.connectedComponentsWithStats(
            cv2.dilate(candidate.astype(np.uint8), np.ones((3, 3), np.uint8)), connectivity=8)
        blobs: List[LightBlob] = []
        sx, sy = width / float(cell_w), height / float(cell_h)
        for label in range(1, count):
            members = (labels == label) & candidate
            if not members.any():
                continue
            ys, xs = np.nonzero(members)
            # Times of the on/off changes of the blob's strongest cell -> frequency.
            strongest = np.argmax(np.where(members, swing, -1))
            cy, cx = np.unravel_index(strongest, members.shape)
            idx = np.nonzero(changes[:, cy, cx])[0]
            n = int(idx.size)
            hz = float((n - 1) / (2.0 * (ts[idx[-1] + 1] - ts[idx[0] + 1]))) if n >= 2 and ts[idx[-1] + 1] > ts[idx[0] + 1] else 0.0
            span = float(ts[idx[-1] + 1] - ts[idx[0] + 1]) if n >= 2 else 0.0
            if not (c["min_hz"] <= hz <= c["max_hz"]) or span < c["min_cycle_span_s"]:
                continue
            x1, y1 = xs.min() * sx, ys.min() * sy
            x2, y2 = (xs.max() + 1) * sx, (ys.max() + 1) * sy
            bw = x2 - x1
            vw = max(bw * c["vehicle_width_factor"], c["min_vehicle_px"])
            vcx = (x1 + x2) / 2.0
            vehicle = (max(vcx - vw / 2, 0.0), max(y1 - 0.1 * vw, 0.0),
                       min(vcx + vw / 2, float(width)), min(y1 + c["vehicle_height_factor"] * vw, float(height)))
            red_peak = float(pulsing[:, 0][:, members].max())
            blue_peak = float(pulsing[:, 1][:, members].max())
            top = max(red_peak, blue_peak, 1e-9)
            colors = [name for name, v in (("blue", blue_peak), ("red", red_peak)) if v >= 0.35 * top]
            strength = min(float(swing[members].max()) / c["amp_full"], 1.0) * min(n / c["full_transitions"], 1.0)
            blobs.append(LightBlob((x1, y1, x2, y2), vehicle, n, hz, strength, colors))
        return blobs
