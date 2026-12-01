"""Flash analysis: reads the pulse of the lights on one tracked vehicle.

A single frame can show an ambulance, but only time shows that its lights are
flashing. The top of the vehicle's box is cut into a small grid that moves with the
vehicle. Each cell remembers its own steady colour level; only light that rises
clearly above that level counts as "pulsing". We then count the on/off changes of
the pulsing light.

Why it resists the usual traps:
- brake lights, traffic lights, a red or blue car body, the stripes of a parked
  ambulance: steady, so they become each cell's own baseline and disappear;
- a jittery box sliding over a coloured body (a blue bus, a red fire engine, police
  livery): a cell is compared with the steady level of its neighbours too, the outer
  ring of cells is ignored, and the swing must stand out from the steady colour (`noise_rel`);
- a light that comes on and stays on, or only wobbles in brightness: a flash must drop
  back to (almost) nothing between pulses (`min_depth`);
- turn signals and hazards: amber, and slower than `min_hz`;
- exposure changes: every colour is divided by the frame's brightness;
- our own car moving: the grid is cut relative to the tracked box.

The cells that pulse give the lightbar box.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Deque, Dict, List, Optional, Tuple

import cv2
import numpy as np

from .types import Box

RED, BLUE, AMBER = 0, 1, 2  # colour maps


@dataclass
class FlashFeatures:
    score: float = 0.0  # 0-1, strength of the flashing evidence
    first_flash: bool = False  # at least one clear flash in red or blue
    flashing: bool = False  # enough on/off changes at an emergency-light rate
    hz: float = 0.0
    transitions: int = 0
    amplitude: float = 0.0
    colors: List[str] = field(default_factory=list)
    alternating: bool = False
    amber: bool = False
    pulse: float = 0.0  # pulsing red+blue light right now (the viewer plots this)
    lightbar_box: Optional[Box] = None
    reason: str = "no light activity"
    # For inspection (ai/tools/inspect.py), not used by the decision:
    roi: Optional[Tuple[int, int, int, int]] = None  # analysed region in frame pixels
    cells: Optional[np.ndarray] = None  # pulsing red+blue light per grid cell, latest frame
    series: Dict[str, np.ndarray] = field(default_factory=dict)  # t, red, blue, left, right over the window


@dataclass
class _Channel:
    amplitude: float = 0.0
    ok: bool = False  # the swing is large enough to mean something
    transitions: int = 0
    hz: float = 0.0
    last_change_t: float = -1e9
    rises: int = 0


class FlashAnalyzer:
    """One instance per tracked vehicle."""

    def __init__(self, cfg: dict, alternation_bonus: float = 0.15):
        self.c = cfg
        self.alternation_bonus = alternation_bonus
        self.grid_w, self.grid_h = int(cfg["grid"][0]), int(cfg["grid"][1])
        self._t: Deque[float] = deque()
        self._maps: Deque[np.ndarray] = deque()  # (3, grid_h, grid_w): red, blue, amber energy
        self._steady: Deque[np.ndarray] = deque()  # the same maps, widened to forgive small shifts
        self._bar: Optional[np.ndarray] = None  # smoothed lightbar, as fractions of the region

    # ------------------------------------------------------------------ region
    def _roi(self, box: Box, shape: Tuple[int, ...]) -> Optional[Tuple[int, int, int, int]]:
        height, width = shape[:2]
        x1, y1, x2, y2 = box
        w, h = x2 - x1, y2 - y1
        rx1 = int(round(x1 - self.c["roi_expand_side"] * w))
        rx2 = int(round(x2 + self.c["roi_expand_side"] * w))
        ry1 = int(round(y1 - self.c["roi_expand_up"] * h))
        ry2 = int(round(y1 + self.c["roi_top_fraction"] * h))
        rx1, ry1 = max(rx1, 0), max(ry1, 0)
        rx2, ry2 = min(rx2, width), min(ry2, height)
        if rx2 - rx1 < 4 or ry2 - ry1 < 3:
            return None
        return rx1, ry1, rx2, ry2

    # --------------------------------------------------------------- one frame
    def _measure(self, crop: np.ndarray, norm: float) -> Tuple[np.ndarray, np.ndarray]:
        """Colour energy of the region on the grid, and its shift-tolerant version."""
        c = self.c
        longest = max(crop.shape[:2])
        if longest > c["roi_max_px"]:
            scale = c["roi_max_px"] / longest
            crop = cv2.resize(crop, (max(4, int(crop.shape[1] * scale)), max(3, int(crop.shape[0] * scale))),
                              interpolation=cv2.INTER_AREA)
        hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
        hue, sat, val = hsv[..., 0], hsv[..., 1], hsv[..., 2]
        sat_f, val_f = sat.astype(np.float32), val.astype(np.float32)
        # Soft thresholds: a pixel near the limit fades in instead of flickering on and off.
        lit = np.clip((sat_f - c["s_min"]) / c["soft"], 0.0, 1.0) * np.clip((val_f - c["v_min"]) / c["soft"], 0.0, 1.0)
        weight = lit * sat_f * val_f * (norm / 65025.0)
        masks = (
            (hue >= c["red_h"][0]) | (hue <= c["red_h"][1]),
            (hue >= c["blue_h"][0]) & (hue <= c["blue_h"][1]),
            (hue >= c["amber_h"][0]) & (hue <= c["amber_h"][1]),
        )
        size = (self.grid_w, self.grid_h)
        maps = np.stack([cv2.resize(np.where(m, weight, 0.0).astype(np.float32), size,
                                    interpolation=cv2.INTER_AREA) for m in masks])
        # A cell is later compared with the steady level of its neighbourhood, at least one
        # source pixel wide, so a box that jitters over a coloured edge does not look like a flash.
        kx = 2 * int(np.ceil(self.grid_w / crop.shape[1])) + 1
        ky = 2 * int(np.ceil(self.grid_h / crop.shape[0])) + 1
        kernel = np.ones((ky, kx), np.uint8)
        steady = np.stack([cv2.dilate(m, kernel) for m in maps])
        return maps, steady

    # ------------------------------------------------------------ one channel
    def _channel(self, ts: np.ndarray, x: np.ndarray, steady: float) -> _Channel:
        """`x`: pulsing light over time. `steady`: how much of that colour is always there."""
        c = self.c
        ch = _Channel()
        # Second-largest and second-smallest value: a real flash can be a single frame long,
        # while one noisy frame is ignored.
        robust = x.size >= 8
        hi = float(np.partition(x, -2)[-2]) if robust else float(x.max())
        lo = float(np.partition(x, 1)[1]) if robust else float(x.min())
        ch.amplitude = max(hi - lo, 0.0)
        # A flash goes dark between pulses. A steady light that only wobbles does not.
        # It must also stand out from the steady colour, whose edges shimmer when the box jitters.
        ch.ok = ch.amplitude >= max(c["amp_min"], c["noise_rel"] * steady) and \
            ch.amplitude >= c["min_depth"] * hi
        if not ch.ok:
            return ch
        mid, band = (hi + lo) / 2.0, c["hysteresis"] * ch.amplitude
        sign = np.where(x > mid + band, 1, np.where(x < mid - band, -1, 0))
        idx = np.nonzero(sign)[0]
        if idx.size < 2:
            return ch
        s = sign[idx]
        change = np.nonzero(s[1:] != s[:-1])[0] + 1
        ch.transitions = int(change.size)
        if ch.transitions:
            times = ts[idx[change]]
            ch.last_change_t = float(times[-1])
            ch.rises = int((s[change] > 0).sum())
            if ch.transitions >= 2 and times[-1] > times[0]:
                ch.hz = float((ch.transitions - 1) / (2.0 * (times[-1] - times[0])))
        return ch

    # ------------------------------------------------------------ lightbar box
    def _lightbar(self, pulsing: np.ndarray, roi: Tuple[int, int, int, int]) -> Optional[Box]:
        """`pulsing`: (samples, grid_h, grid_w) red+blue light above each cell's steady level."""
        c = self.c
        swing = pulsing.max(axis=0)
        peak = float(swing.max())
        if peak < c["cell_amp_min"]:
            return None
        ys, xs = np.nonzero(swing >= max(c["cell_rel"] * peak, c["cell_amp_min"]))
        bar = np.array([xs.min() / self.grid_w, ys.min() / self.grid_h,
                        (xs.max() + 1) / self.grid_w, (ys.max() + 1) / self.grid_h], dtype=np.float32)
        a = c["lightbar_smooth"]
        self._bar = bar if self._bar is None else a * self._bar + (1 - a) * bar
        rx1, ry1, rx2, ry2 = roi
        w, h = rx2 - rx1, ry2 - ry1
        b = self._bar
        return (rx1 + b[0] * w, ry1 + b[1] * h, rx1 + b[2] * w, ry1 + b[3] * h)

    # ------------------------------------------------------------------ update
    def update(self, frame_bgr: np.ndarray, box: Box, t: float, global_brightness: float) -> FlashFeatures:
        c = self.c
        f = FlashFeatures()
        roi = self._roi(box, frame_bgr.shape)
        if roi is None:
            f.reason = "vehicle too small or outside the frame"
            return f
        f.roi = roi
        norm = 1.0
        if c["normalize_by_global_brightness"]:
            norm = 1.0 / max(global_brightness, c["global_brightness_floor"])
        maps, steady = self._measure(frame_bgr[roi[1]:roi[3], roi[0]:roi[2]], norm)

        self._t.append(t)
        self._maps.append(maps)
        self._steady.append(steady)
        while self._t and t - self._t[0] > c["window_s"]:
            self._t.popleft()
            self._maps.popleft()
            self._steady.popleft()
        if len(self._t) < 4 or self._t[-1] - self._t[0] < c["min_span_s"]:
            f.reason = "collecting history"
            return f

        # Light above each cell's own steady level, for the whole window: (samples, colour, h, w).
        steady = np.stack(self._steady).min(axis=0)
        baseline = steady * (1.0 + c["cell_rise_rel"]) + c["cell_floor"]
        pulsing = np.clip(np.stack(self._maps) - baseline[None], 0.0, None)
        # Ignore the outer ring: colour sliding in from outside the region has no baseline yet.
        pulsing[:, :, [0, -1], :] = 0.0
        pulsing[:, :, :, [0, -1]] = 0.0
        emergency = pulsing[:, RED] + pulsing[:, BLUE]
        steady_emergency = steady[RED] + steady[BLUE]
        half = self.grid_w // 2
        cells = float(self.grid_w * self.grid_h)

        ts = np.array(self._t)
        red = self._channel(ts, pulsing[:, RED].mean(axis=(1, 2)), float(steady[RED].mean()))
        blue = self._channel(ts, pulsing[:, BLUE].mean(axis=(1, 2)), float(steady[BLUE].mean()))
        amber = self._channel(ts, pulsing[:, AMBER].mean(axis=(1, 2)), float(steady[AMBER].mean()))
        left_series = emergency[:, :, :half].sum(axis=(1, 2)) / cells
        right_series = emergency[:, :, half:].sum(axis=(1, 2)) / cells
        left = self._channel(ts, left_series, float(steady_emergency[:, :half].sum() / cells))
        right = self._channel(ts, right_series, float(steady_emergency[:, half:].sum() / cells))

        # Turn signals, hazards, tow trucks: the amber swing dominates the red/blue one.
        colour_amp = max(red.amplitude, blue.amplitude)
        f.amber = amber.ok and amber.transitions >= 1 and amber.amplitude >= c["amber_dominance"] * colour_amp

        def strength(k: _Channel) -> float:
            if not k.ok:
                return 0.0
            return min(k.amplitude / c["amp_full"], 1.0) * min(k.transitions / c["full_transitions"], 1.0)

        red_series, blue_series = pulsing[:, RED].mean(axis=(1, 2)), pulsing[:, BLUE].mean(axis=(1, 2))
        channels = ((red, red_series), (blue, blue_series), (left, left_series), (right, right_series))
        best, best_series = max(channels, key=lambda ks: (strength(ks[0]), ks[0].amplitude))
        f.amplitude, f.transitions, f.hz = best.amplitude, best.transitions, best.hz
        f.pulse = float(best_series[-1])  # the viewer plots the strongest pulsing channel
        f.cells = emergency[-1]
        f.series = {"t": ts, "red": red_series, "blue": blue_series, "left": left_series, "right": right_series}

        # Left/right or red/blue taking turns is typical for a lightbar, never for shadows.
        for (a, a_series), (b, b_series) in (((left, left_series), (right, right_series)),
                                             ((red, red_series), (blue, blue_series))):
            if a.ok and b.ok and a_series.std() > 0 and b_series.std() > 0:
                if float(np.corrcoef(a_series, b_series)[0, 1]) < -0.3:
                    f.alternating = True

        # Colours of the light that pulses. Read from its amount, not its swing: two blue lamps
        # taking turns keep the total blue constant, yet the lightbar is clearly blue.
        peak = {"blue": float(blue_series.max()), "red": float(red_series.max())}
        f.colors = [name for name, value in peak.items() if value > 0 and value >= 0.35 * max(peak.values())]

        if f.amber:
            f.reason = "amber blinker (turn signal, hazard or service vehicle)"
            return f
        if not best.ok:
            f.reason = "lights steady or absent"
            return f

        in_band = c["min_hz"] <= best.hz <= c["max_hz"]
        recent = t - best.last_change_t <= c["max_gap_s"]
        f.first_flash = best.rises >= 1 and recent
        f.flashing = best.transitions >= c["min_transitions"] and in_band and recent

        score = 0.5 * min(best.amplitude / c["amp_full"], 1.0) + \
            0.5 * min(best.transitions / c["full_transitions"], 1.0)
        if f.alternating:
            score += self.alternation_bonus
        if best.transitions >= 2 and not in_band:
            score *= 0.4
        if not recent:
            score *= 0.3
        f.score = float(min(max(score, 0.0), 1.0))

        f.lightbar_box = self._lightbar(emergency, roi) if (f.first_flash or f.flashing) else None

        colours = "/".join(f.colors) or "light"
        if f.flashing:
            f.reason = "%d on/off changes at %.1f Hz, %s%s" % (
                best.transitions, best.hz, colours, ", alternating" if f.alternating else "")
        elif best.transitions >= c["min_transitions"] and not in_band:
            f.reason = "blinks at %.1f Hz, outside the emergency range" % best.hz
        elif f.first_flash:
            f.reason = "%d flash(es) in %s, no full cycle yet" % (best.rises, colours)
        else:
            f.reason = "lights stopped changing"
        return f
