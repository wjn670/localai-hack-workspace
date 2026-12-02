"""Flash analysis: finds the lamps that really flash on one tracked vehicle.

A single frame can show an ambulance, but only time shows that its lights are
flashing. The top of the vehicle's box is cut into a grid that moves with the vehicle,
and every cell is judged on its own:

    a cell FLASHES when its coloured light
      - is bright at its peak (`peak_min`),
      - goes almost completely dark between flashes (`depth_min`),
      - does so several times (`min_transitions`) over a real stretch of time
        (`min_cycle_span_s`), at an emergency-light rate (`min_hz`..`max_hz`).

Flashing cells that touch form one lamp group; its tight outline is the lightbar box.
The decision is made on that lamp group, never on the vehicle as a whole.

Why it resists the usual traps:
- brake and tail lights, LED signs, painted stripes: steady, or they only dim
  (LED flicker on camera) instead of going dark -> fail `depth_min`;
- a steady lamp sliding between cells as the box jitters: every cell is read with
  its neighbours (3x3 max), so a shift of one cell changes nothing; a state must also
  last `min_state_s`, so single-frame glitches never count; with `stabilize` on, the
  region is also moved back by the box's measured wobble against the vehicle's body;
- colour that "disappears" because another light outshines it (a turn signal's glow
  turning a blue body orange): a real lamp goes off by getting darker, so the colour
  must rise and fall together with the brightness (`min_bright_corr`);
- turn signals, hazards, work beacons: amber, and slower than `min_hz`;
- exposure changes: every colour is divided by the frame's brightness.

Colours as cameras record emergency LEDs: the centre of a lamp is often overexposed
to white, with the real colour only in its rim; blue comes out cyan, red+blue mixes to
violet. So "blue" spans cyan..violet, and bright white cores count when coloured light
surrounds them.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Deque, Dict, List, Optional, Tuple

import cv2
import numpy as np

from .stabilize import MATCH_PX, estimate_shift

from .types import Box

RED, BLUE, AMBER, BRIGHT, RAWV = 0, 1, 2, 3, 4  # maps: colours, brightness, raw brightness (not normalised)


@dataclass
class FlashFeatures:
    score: float = 0.0  # 0-1, strength of the flashing evidence
    first_flash: bool = False  # a lamp started to flash
    flashing: bool = False  # a lamp flashes like an emergency light
    hz: float = 0.0
    transitions: int = 0
    amplitude: float = 0.0  # peak brightness of the best lamp group
    depth: float = 0.0  # how dark it gets between flashes (1 = fully off)
    colors: List[str] = field(default_factory=list)
    alternating: bool = False
    amber: bool = False
    pulse: float = 0.0  # light of the best lamp group right now (the viewer plots this)
    lightbar_box: Optional[Box] = None
    lamp_box: Optional[Box] = None  # outline of the flashing cells: which vehicle owns shared lamps
    reason: str = "no light activity"
    # For inspection (ai/tools/xray.py), not used by the decision:
    roi: Optional[Tuple[int, int, int, int]] = None  # analysed region in frame pixels
    cells: Optional[np.ndarray] = None  # flash strength per grid cell
    series: Dict[str, np.ndarray] = field(default_factory=dict)  # t, red, blue, left, right
    lf: Dict[str, object] = field(default_factory=dict)  # light features of the lamp group (see _features)
    lamp_signal: Optional[np.ndarray] = None  # light of the lamp group over the window (for cross-vehicle sync)
    # A red/blue cell that flashes like a lamp (not steady paint) was on within the last
    # `lit_recent_s`. None = not judged yet (too little history, vehicle too small). Read by
    # the vehicle lock to notice that the lights were switched off.
    lit: Optional[bool] = None


def light_maps(bgr: np.ndarray, c: dict) -> np.ndarray:
    """(4, h, w) float32: red, blue and amber light energy per pixel, and brightness, 0..1."""
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    hue = hsv[..., 0]
    sat = hsv[..., 1].astype(np.float32)
    val = hsv[..., 2].astype(np.float32)
    soft = float(c["soft"])
    vis = np.clip((val - c["v_min"]) / soft, 0, 1)
    coloured = np.clip((sat - c["s_min"]) / soft, 0, 1) * vis * (sat / 255.0) * (val / 255.0)
    red = np.where((hue >= c["red_h"][0]) | (hue <= c["red_h"][1]), coloured, 0.0)
    blue = np.where((hue >= c["blue_h"][0]) & (hue <= c["blue_h"][1]), coloured, 0.0)
    amber = np.where((hue >= c["amber_h"][0]) & (hue <= c["amber_h"][1]), coloured, 0.0)
    if c.get("white_core", 0) > 0:
        # Overexposed lamp centres: nearly white and very bright. They count for the colour
        # found around them (a small dilation), so a white headlight on its own adds nothing.
        white = np.clip((val - c["white_v_min"]) / max(255.0 - c["white_v_min"], 1.0), 0, 1) * \
            (sat <= c["white_s_max"])
        k = np.ones((5, 5), np.uint8)
        near_red = cv2.dilate((red > 0.05).astype(np.uint8), k).astype(bool)
        near_blue = cv2.dilate((blue > 0.05).astype(np.uint8), k).astype(bool)
        w = float(c["white_core"]) * white
        red = red + np.where(near_red & ~near_blue, w, 0.0)
        blue = blue + np.where(near_blue, w, 0.0)
    return np.stack([red, blue, amber, val / 255.0, val / 255.0]).astype(np.float32)


@dataclass
class _Cells:
    """Per-cell temporal statistics over the window."""
    peak: np.ndarray
    depth: np.ndarray
    transitions: np.ndarray
    hz: np.ndarray
    flashing: np.ndarray  # bool: the cell passes every test
    started: np.ndarray  # bool: bright, deep and at least one clear rise (early warning)


def _cell_arrays(c: _Cells) -> tuple:
    return (c.peak, c.depth, c.transitions, c.hz, c.flashing, c.started)


def _pool_max(m: np.ndarray, gw: int, gh: int) -> np.ndarray:
    """Max per block (a small lamp keeps its brightness), or nearest-neighbour when m is smaller."""
    h, w = m.shape
    if h >= gh and w >= gw:
        gx = np.linspace(0, w, gw + 1).astype(int)
        gy = np.linspace(0, h, gh + 1).astype(int)
        return np.maximum.reduceat(np.maximum.reduceat(m, gy[:-1], axis=0), gx[:-1], axis=1)
    return cv2.resize(m, (gw, gh), interpolation=cv2.INTER_NEAREST)


class FlashAnalyzer:
    """One instance per tracked vehicle."""

    def __init__(self, cfg: dict, alternation_bonus: float = 0.15):
        self.c = cfg
        self.alternation_bonus = alternation_bonus
        self.grid_w, self.grid_h = int(cfg["grid"][0]), int(cfg["grid"][1])
        self._t: Deque[float] = deque()
        self._maps: Deque[np.ndarray] = deque()  # (3, grid_h, grid_w), already 3x3-max-pooled
        # lightbar_mode "cores": red+blue light at a finer size (lightbar_map), not widened, per sample;
        # only kept while this vehicle has flashing cells (it costs time), with their timestamps
        self._pix: Deque[Tuple[float, np.ndarray]] = deque()
        self._pix_until = -1e9  # keep collecting until then (window_s after the last flashing cell)
        self._bar: Optional[np.ndarray] = None  # smoothed lightbar (shown), as fractions of the region
        self._group_bar: Optional[np.ndarray] = None  # smoothed outline of the flashing cells (decisions)
        self._g: Deque[float] = deque()  # global frame brightness, same samples as _t
        # Stabilisation (only with `stabilize`): last raw region at matching size, summed wobble
        # (fractions of the region), last shift (frame pixels) and wobble per sample (grid cells).
        self._prev_small: Optional[np.ndarray] = None
        self._offset = np.zeros(2)
        self._shift_px = 0.0
        self._wobble: Deque[float] = deque()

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

    def _measure(self, crop: np.ndarray, norm: float) -> np.ndarray:
        c = self.c
        longest = max(crop.shape[:2])
        if longest > c["roi_max_px"]:
            scale = c["roi_max_px"] / longest
            crop = cv2.resize(crop, (max(4, int(crop.shape[1] * scale)), max(3, int(crop.shape[0] * scale))),
                              interpolation=cv2.INTER_AREA)
        maps = light_maps(crop, c)
        maps[:RAWV] *= norm  # raw brightness stays unnormalised (to find saturated lamp cores)
        h, w = maps.shape[1:]
        if c.get("lightbar_mode", "cells") == "cores" and self._t and self._t[-1] <= self._pix_until:
            pw, ph = (int(v) for v in c["lightbar_map"])
            self._pix.append((self._t[-1], _pool_max(maps[RED] + maps[BLUE], pw, ph)))
        # Max (not mean) per cell: a small lamp keeps its full brightness instead of being averaged away.
        if h >= self.grid_h and w >= self.grid_w:
            gx = np.linspace(0, w, self.grid_w + 1).astype(int)
            gy = np.linspace(0, h, self.grid_h + 1).astype(int)
            rows = np.maximum.reduceat(maps, gy[:-1], axis=1)
            cells = np.maximum.reduceat(rows, gx[:-1], axis=2)
        else:
            cells = np.stack([cv2.resize(m, (self.grid_w, self.grid_h), interpolation=cv2.INTER_NEAREST)
                              for m in maps])
        # Read every cell together with its neighbours: a lamp that shifts by one cell stays put.
        kernel = np.ones((3, 3), np.uint8)
        return np.stack([cv2.dilate(m, kernel) for m in cells]).astype(np.float32)

    # --------------------------------------------------------------- per cell
    def _cells(self, ts: np.ndarray, x: np.ndarray) -> _Cells:
        """x: (samples, h, w) light energy of one colour group."""
        c = self.c
        n = x.shape[0]
        srt = np.sort(x, axis=0)
        # Second-largest / second-smallest: one noisy frame changes nothing, a 1-frame flash still counts.
        peak = srt[-2] if n >= 6 else srt[-1]
        trough = srt[1] if n >= 6 else srt[0]
        swing = peak - trough
        depth = np.where(peak > 1e-6, swing / np.maximum(peak, 1e-6), 0.0)
        bright = peak >= c["peak_min"]
        deep = depth >= c["depth_min"]
        # Only bright cells that really go dark can flash or start: the on/off count below (a loop
        # over the whole window) runs on those alone, which is most of the analysis time saved.
        grid = x.shape[1:]
        transitions = np.zeros(grid, np.int32)
        rises = np.zeros(grid, np.int32)
        hz = np.zeros(grid)
        recent = np.zeros(grid, bool)
        span = np.zeros(grid)
        live = bright & deep
        if live.any():
            t_, r_, hz_, recent_, span_ = self._on_off(ts, x[:, live], trough[live], swing[live])
            transitions[live], rises[live], hz[live], recent[live], span[live] = t_, r_, hz_, recent_, span_
        flashing = bright & deep & recent & (transitions >= c["min_transitions"]) & \
            (span >= c["min_cycle_span_s"]) & (hz >= c["min_hz"]) & (hz <= c["max_hz"])
        started = bright & deep & recent & (rises >= 1)
        return _Cells(peak, depth, transitions, hz, flashing, started)

    def _on_off(self, ts: np.ndarray, x: np.ndarray, trough: np.ndarray, swing: np.ndarray):
        """On/off switches of each cell over the window. x: (samples, cells)."""
        c = self.c
        n = x.shape[0]
        hi_thr = trough + c["on_level"] * swing
        lo_thr = trough + c["off_level"] * swing
        state = np.where(x >= hi_thr[None], 1, np.where(x <= lo_thr[None], -1, 0)).astype(np.int8)
        # A real lamp stays on or off for a while; a single-frame dropout (an edge flickering as
        # the box jitters, a compression glitch) must not count. A new state counts once it has
        # lasted `min_state_s` (in frames: 1 at 15 fps, 2 at 30 fps, 3 at 60 fps).
        frame_dt = max(float(np.median(np.diff(ts))), 1e-3)
        need = max(1, int(np.ceil(c["min_state_s"] / frame_dt - 1e-6)))
        stable = state[0].copy()
        cand = state[0].copy()
        run = np.ones(x.shape[1:], np.int32)
        transitions = np.zeros(x.shape[1:], np.int32)
        rises = np.zeros(x.shape[1:], np.int32)
        first = np.full(x.shape[1:], np.inf)
        last = np.full(x.shape[1:], -np.inf)
        for i in range(1, n):
            s = state[i]
            s = np.where(s == 0, cand, s)  # in-between level: keep the last clear reading
            run = np.where(s == cand, run + 1, 1)
            cand = s
            switch = (cand != stable) & (cand != 0) & (run >= need)
            counted = switch & (stable != 0)
            # The change happened when the new state began, not when it was confirmed.
            when = ts[max(i - need + 1, 0)]
            transitions += counted
            rises += counted & (cand > 0)
            first = np.where(counted & np.isinf(first), when, first)
            last = np.where(counted, when, last)
            stable = np.where(switch, cand, stable)
        any_change = transitions > 0
        span = np.where(any_change, last - first, 0.0)
        hz = np.where(transitions >= 2, (transitions - 1) / np.maximum(2.0 * span, 1e-6), 0.0)
        recent = (ts[-1] - last) <= c["max_gap_s"]
        return transitions, rises, hz, recent, span

    # -------------------------------------------------------------- features
    def _features(self, series, emergency, red_x, blue_x, group, roi, box) -> Dict[str, object]:
        """Physical description of the lamp group, for rules that tell beacons from car lights."""
        rx1, ry1, rx2, ry2 = roi
        bx1, by1, bx2, by2 = box
        bw, bh = max(bx2 - bx1, 1.0), max(by2 - by1, 1.0)
        cw, ch = (rx2 - rx1) / self.grid_w, (ry2 - ry1) / self.grid_h
        ys, xs = np.nonzero(group)
        lamp_y = ry1 + (ys.mean() + 0.5) * ch
        lf: Dict[str, object] = {"rel_y": round(float((lamp_y - by1) / bh), 3),
                                 "area": round(float(group.sum()) / ((self.grid_w - 2) * (self.grid_h - 2)), 3)}
        # Saturated core: a real lamp burns out the sensor at its peak (raw brightness >= 0.94).
        rawv_peak = series[:, RAWV][:, group].max(axis=0)
        lf["core"] = round(float((rawv_peak >= 0.94).mean()), 3)
        # Sharpness: share of samples NOT stuck between off and on.
        sig = emergency[:, group].max(axis=1)
        lo, hi = float(np.percentile(sig, 5)), float(np.percentile(sig, 95))
        if hi > lo:
            z = (sig - lo) / (hi - lo)
            lf["sharpness"] = round(float(1.0 - ((z > 0.25) & (z < 0.75)).mean()), 3)
        # Does it simply follow the whole scene's brightness?
        g = np.array(self._g)
        if g.size == sig.size and g.std() > 1e-6 and sig.std() > 1e-9:
            lf["global_corr"] = round(float(np.corrcoef(sig, g)[0, 1]), 3)
        # Blobs: separate lamps. Tail/brake-light pair = two red lamps, same height, either side,
        # near the edges, lit together, below the roof line.
        count, labels = cv2.connectedComponents(group.astype(np.uint8), connectivity=8)
        blobs = []
        for label in range(1, count):
            m = labels == label
            yy, xx = np.nonzero(m)
            cx = rx1 + (xx.mean() + 0.5) * cw
            cy = ry1 + (yy.mean() + 0.5) * ch
            red_peak, blue_peak = float(red_x[:, m].max()), float(blue_x[:, m].max())
            blobs.append({"cx": (cx - bx1) / bw, "cy": (cy - by1) / bh, "red": red_peak > 1.5 * blue_peak,
                          "sig": emergency[:, m].max(axis=1), "size": int(m.sum())})
        lf["blobs"] = len(blobs)
        if len(blobs) >= 2:
            a, b = sorted(blobs, key=lambda x: -x["size"])[:2]
            left, right = (a, b) if a["cx"] < b["cx"] else (b, a)
            corr = float(np.corrcoef(left["sig"], right["sig"])[0, 1]) if left["sig"].std() > 0 and right["sig"].std() > 0 else 0.0
            lf["pair_corr"] = round(corr, 3)
            lf["pair_dy"] = round(abs(left["cy"] - right["cy"]), 3)
            lf["pair_taillight"] = bool(left["red"] and right["red"] and abs(left["cy"] - right["cy"]) < 0.12
                                        and left["cx"] < 0.35 and right["cx"] > 0.65
                                        and abs((left["cx"] + right["cx"]) / 2 - 0.5) < 0.12
                                        and corr > 0.5 and (left["cy"] + right["cy"]) / 2 > 0.3)
        return lf

    # ----------------------------------------------------------------- drift
    def _drift(self, emergency: np.ndarray, group: np.ndarray, ts: np.ndarray) -> float:
        """Speed (region widths per second) at which the lit spot of the lamp group moves."""
        ys, xs = np.nonzero(group)
        if xs.size == 0:
            return 0.0
        vals = emergency[:, ys, xs]  # (samples, cells)
        level = vals.max(axis=1)
        on = level >= 0.5 * level.max()
        if on.sum() < 4 or ts[on][-1] - ts[on][0] < self.c["drift_min_span_s"]:
            return 0.0
        w = vals[on]
        total = np.maximum(w.sum(axis=1), 1e-9)
        cx = (w * xs).sum(axis=1) / total / self.grid_w
        cy = (w * ys).sum(axis=1) / total / self.grid_h
        tt = ts[on] - ts[on][0]
        vx = float(np.polyfit(tt, cx, 1)[0])
        vy = float(np.polyfit(tt, cy, 1)[0])
        return float(np.hypot(vx, vy))

    # --------------------------------------------------------------- lightbar
    def _lamp_cores(self, group: np.ndarray) -> Optional[np.ndarray]:
        """Lightbar from the lamps themselves (lightbar_mode "cores"), as fractions of the region.

        The cell grid outlines everything that flickers in the beacon's rhythm: its glow and its
        reflections on the windscreen and bonnet too, so that box came out ~0.35 of the vehicle tall
        (a lightbar is ~0.05-0.10). Here, at a finer size and without widening: a lamp core is a pixel
        whose red/blue light swings at least `lightbar_core_rel` of the strongest swing (glow and
        reflections swing far less), inside the flashing group. The strongest core spot plus the other
        strong spots at its height (lamps taking turns left/right) are the lightbar."""
        c = self.c
        if len(self._pix) < 6:
            return None
        pw, ph = (int(v) for v in c["lightbar_map"])
        x = np.stack([m for _, m in self._pix])
        n = x.shape[0]
        x = np.partition(x, (1, n - 2), axis=0)  # only the 2nd smallest / 2nd largest are needed
        swing = x[n - 2] - x[1]  # one odd frame changes nothing
        if c.get("lightbar_search", "group") == "vehicle":
            # The bar itself often fails the strict rhythm tests (washed out in daylight, sides taking
            # turns) while a chevron edge or a tail lamp passes them: look over the whole vehicle,
            # from just above its roof (the bar sits on it) down, not only in the flashing cells.
            allowed = np.zeros((ph, pw), bool)
            up, side = c["roi_expand_up"], c["roi_expand_side"]
            roof = up / (up + c["roi_top_fraction"])  # the box's top edge, as a share of the region
            y0 = max(int((roof - c["lightbar_above_roof"] / (up + c["roi_top_fraction"])) * ph), 0)
            x0, x1 = int(side / (1 + 2 * side) * pw), int(np.ceil((1 + side) / (1 + 2 * side) * pw))
            allowed[y0:, x0:x1] = True
        else:
            allowed = cv2.resize(group.astype(np.uint8), (pw, ph), interpolation=cv2.INTER_NEAREST).astype(bool)
        swing = np.where(allowed, swing, 0.0)
        top = float(swing.max())
        if top <= 1e-6:
            return None
        core = (swing >= c["lightbar_core_rel"] * top).astype(np.uint8)
        count, labels, stats, _ = cv2.connectedComponentsWithStats(core, connectivity=8)
        spots = []
        for i in range(1, count):
            x0, y0, w, h, _ = stats[i]
            spots.append((float(swing[labels == i].sum()), x0, y0, x0 + w, y0 + h))
        best = max(spots)
        # Vehicle height in map rows: the region spans roi_expand_up + roi_top_fraction of it.
        vehicle_h = ph / (c["roi_expand_up"] + c["roi_top_fraction"])
        centre = (best[2] + best[4]) / 2.0
        band = [s for s in spots if s[0] >= c["lightbar_min_spot"] * best[0]
                and abs((s[2] + s[4]) / 2.0 - centre) <= c["lightbar_band"] * vehicle_h]
        x1, y1 = min(s[1] for s in band), min(s[2] for s in band)
        x2, y2 = max(s[3] for s in band), max(s[4] for s in band)
        # The whole bar: in the bar's rows, weaker lamps count too (the other side, taking turns, is
        # often dimmer on camera), as far left/right as they reach.
        cols = np.nonzero((swing[y1:y2] >= c["lightbar_side_rel"] * top).any(axis=0))[0]
        if cols.size:
            x1, x2 = min(x1, int(cols.min())), max(x2, int(cols.max()) + 1)
        return np.array([x1 / pw, y1 / ph, x2 / pw, y2 / ph], dtype=np.float32)

    # ------------------------------------------------------------ stabilise
    def _stabilized(self, frame_bgr: np.ndarray, roi: Tuple[int, int, int, int]) -> Tuple[int, int, int, int]:
        """The region moved back by the box's wobble, so the vehicle's body stays put in the grid.

        The wobble between this frame and the last is matched on the vehicle's body
        (stabilize.estimate_shift), summed up and faded by `stabilize_decay` per frame: quick
        jitter is undone, while a slow change of the box (the vehicle turning, coming closer)
        is followed. Moving the region instead of the pixels costs nothing extra."""
        c = self.c
        rx1, ry1, rx2, ry2 = roi
        w, h = rx2 - rx1, ry2 - ry1
        scale = min(1.0, MATCH_PX / max(w, h))
        size = (max(1, round(w * scale)), max(1, round(h * scale)))
        if self._prev_small is not None:
            size = (self._prev_small.shape[1], self._prev_small.shape[0])  # the box changes size a little
        crop = frame_bgr[ry1:ry2, rx1:rx2]
        small = crop if (w, h) == size else cv2.resize(crop, size, interpolation=cv2.INTER_AREA)
        step = np.zeros(2)
        if self._prev_small is not None:
            dx, dy, confidence = estimate_shift(self._prev_small, small)
            if confidence >= c["stabilize_min_conf"]:
                step = np.array([dx / size[0], dy / size[1]])
        self._prev_small = small.copy()
        self._offset = self._offset * c["stabilize_decay"] + step
        self._shift_px = float(np.hypot(step[0] * w, step[1] * h))
        self._wobble.append(float(np.hypot(step[0] * self.grid_w, step[1] * self.grid_h)))
        # The content moved by +offset inside the box's region: follow it, staying in the frame.
        height, width = frame_bgr.shape[:2]
        ox = int(np.clip(round(self._offset[0] * w), -rx1, width - rx2))
        oy = int(np.clip(round(self._offset[1] * h), -ry1, height - ry2))
        return rx1 + ox, ry1 + oy, rx2 + ox, ry2 + oy

    # ------------------------------------------------------------------ update
    def update(self, frame_bgr: np.ndarray, box: Box, t: float, global_brightness: float) -> FlashFeatures:
        c = self.c
        f = FlashFeatures()
        roi = self._roi(box, frame_bgr.shape)
        if roi is None:
            f.reason = "vehicle too small or outside the frame"
            return f
        stabilize = bool(c.get("stabilize", False))
        if stabilize:
            roi = self._stabilized(frame_bgr, roi)
        f.roi = roi
        norm = 1.0
        if c["normalize_by_global_brightness"]:
            norm = 1.0 / max(global_brightness, c["global_brightness_floor"])
        self._t.append(t)
        self._g.append(global_brightness)
        self._maps.append(self._measure(frame_bgr[roi[1]:roi[3], roi[0]:roi[2]], norm))
        while self._t and t - self._t[0] > c["window_s"]:
            self._t.popleft()
            self._g.popleft()
            self._maps.popleft()
        while self._pix and t - self._pix[0][0] > c["window_s"]:
            self._pix.popleft()
            if self._wobble:
                self._wobble.popleft()
        if len(self._t) < 4 or self._t[-1] - self._t[0] < c["min_span_s"]:
            f.reason = "collecting history"
            return f

        ts = np.array(self._t)
        series = np.stack(self._maps)  # (n, 3, h, w)
        red_x, blue_x, amber_x = series[:, RED], series[:, BLUE], series[:, AMBER]
        emergency = red_x + blue_x
        # Both colour groups side by side in one pass: every cell is analysed on its own, so this
        # gives the same result as two passes at half the per-frame loop cost.
        both = self._cells(ts, np.concatenate([emergency, amber_x], axis=2))
        w = emergency.shape[2]
        cells = _Cells(*(a[:, :w] for a in _cell_arrays(both)))
        amber_cells = _Cells(*(a[:, w:] for a in _cell_arrays(both)))

        # A real lamp gets darker when it goes off: its colour and brightness move together.
        bright = series[:, BRIGHT]
        e_c = emergency - emergency.mean(axis=0)
        b_c = bright - bright.mean(axis=0)
        denom = np.sqrt((e_c ** 2).sum(axis=0) * (b_c ** 2).sum(axis=0))
        corr = np.where(denom > 1e-9, (e_c * b_c).sum(axis=0) / np.maximum(denom, 1e-9), 0.0)
        lit_together = corr >= c["min_bright_corr"]
        # The outer ring of cells has no neighbour outside the region, so anything sliding in and
        # out at the edge (the next vehicle, a stripe) would look like a flash. The region is
        # widened beyond the vehicle on purpose, so real lamps sit inside the ring.
        inner = np.zeros_like(lit_together)
        inner[1:-1, 1:-1] = True
        # A real lamp has dark housing or other lamps around it, never a steadily lit patch of the
        # same colour. A "flash" right next to steady colour is the edge of a coloured surface
        # (car body, stripe, sign) sliding across the cell as the box moves.
        # "Steady" = lit for most of the window (a flashing lamp is dark at least half the time),
        # so a brake light that came on a moment ago already counts as steady.
        steady = np.percentile(emergency, c["steady_percentile"], axis=0)
        # ...and so does light that stayed on for the whole last moment: a lamp flashing at an
        # emergency rate always goes dark within `recent_steady_s`.
        recent = ts >= ts[-1] - c["recent_steady_s"]
        if recent.sum() >= 3:
            steady = np.maximum(steady, emergency[recent].min(axis=0))
        r = int(c["steady_radius"])
        steady_near = cv2.dilate(steady.astype(np.float32), np.ones((2 * r + 1, 2 * r + 1), np.uint8))
        not_edge = steady_near < c["steady_max_rel"] * cells.peak
        valid = lit_together & inner & not_edge
        cells.flashing &= valid
        cells.started &= valid

        candidates = cells.flashing | cells.started
        if candidates.any():
            self._pix_until = t + c["window_s"]
        # Lights still on: a cell that flashes like a lamp was lit within the last moment. Only those
        # cells count: a steady coloured stripe sliding across the grid as the box moves is no lamp.
        just_now = emergency[ts >= ts[-1] - c["lit_recent_s"]].max(axis=0)
        f.lit = bool((candidates & (just_now >= c["on_level"] * cells.peak)).any())
        strength = np.where(candidates, np.minimum(cells.peak / c["peak_full"], 1.0) * cells.depth, 0.0)
        f.cells = strength
        half = self.grid_w // 2
        f.series = {"t": ts, "red": red_x.max(axis=(1, 2)), "blue": blue_x.max(axis=(1, 2)),
                    "left": emergency[:, :, :half].max(axis=(1, 2)), "right": emergency[:, :, half:].max(axis=(1, 2))}

        # Turn signals, hazards, work beacons: amber lamps flashing, brighter than any red/blue lamp.
        amber_peak = float(np.where(amber_cells.flashing | amber_cells.started, amber_cells.peak, 0.0).max())
        colour_peak = float(np.where(candidates, cells.peak, 0.0).max())
        if amber_peak > 0 and amber_peak >= c["amber_dominance"] * colour_peak:
            f.amber = True
            f.reason = "amber blinker (turn signal, hazard or work beacon)"
            return f

        if not candidates.any():
            bright = cells.peak >= c["peak_min"]
            if (bright & (cells.depth >= c["depth_min"])).any():
                f.reason = "lights changed, but not at an emergency rhythm"
            elif bright.any():
                f.reason = "lights dim but never go dark (steady or LED flicker)"
            else:
                f.reason = "no bright coloured light"
            return f

        # Lamp groups: flashing/starting cells that touch. The best group decides.
        # The lightbar is every strong lamp group together: left and right lamps that take turns
        # don't touch, yet belong to the same bar. Weak groups (noise) are left out.
        count, labels = cv2.connectedComponents(candidates.astype(np.uint8), connectivity=8)
        groups = []
        for label in range(1, count):
            members = labels == label
            groups.append(((int((members & cells.flashing).sum()), float(strength[members].sum())), members))
        groups.sort(key=lambda g: g[0], reverse=True)
        best_flashing, best_strength = groups[0][0]
        group = np.zeros_like(candidates)
        for (n_flashing, total), members in groups:
            if (n_flashing > 0) == (best_flashing > 0) and total >= c["group_rel"] * best_strength:
                group |= members
        flashing_group = group & cells.flashing

        # A lamp is fixed to its vehicle. If the lit spot drifts steadily across this vehicle's
        # region, it belongs to something else passing behind or beside it. (Lamps taking turns
        # left/right jump back and forth, which has no steady direction, so they pass.)
        drift = self._drift(emergency, group, ts)
        if drift > c["max_lamp_drift"]:
            f.reason = "flashing light drifts across this vehicle (%.1f widths/s): not its lamp" % drift
            return f

        f.flashing = bool(flashing_group.any())
        f.first_flash = True
        use = flashing_group if f.flashing else group
        f.transitions = int(cells.transitions[use].max())
        rates = cells.hz[use]
        f.hz = float(np.median(rates[rates > 0])) if (rates > 0).any() else 0.0
        f.amplitude = float(cells.peak[use].max())
        f.depth = float(cells.depth[use].max())
        f.pulse = float(emergency[-1][group].max())

        red_peak = float(red_x[:, group].max())
        blue_peak = float(blue_x[:, group].max())
        top = max(red_peak, blue_peak, 1e-9)
        f.colors = [name for name, v in (("blue", blue_peak), ("red", red_peak)) if v >= 0.35 * top]

        # Lamps taking turns (left/right or red/blue) are typical for a lightbar.
        ys, xs = np.nonzero(group)
        mid = (xs.min() + xs.max()) / 2.0
        columns = np.arange(self.grid_w)[None]
        left_mask, right_mask = group & (columns < mid), group & (columns > mid)
        pairs = []
        if left_mask.any() and right_mask.any():
            pairs.append((emergency[:, left_mask].max(axis=1), emergency[:, right_mask].max(axis=1)))
        if red_peak > 0 and blue_peak > 0:
            pairs.append((red_x[:, group].max(axis=1), blue_x[:, group].max(axis=1)))
        for a, b in pairs:
            if a.std() > 0 and b.std() > 0 and float(np.corrcoef(a, b)[0, 1]) < -0.3:
                f.alternating = True

        score = 0.4 * min(f.amplitude / c["peak_full"], 1.0) * f.depth + \
            0.6 * min(f.transitions / c["full_transitions"], 1.0)
        if f.alternating:
            score += self.alternation_bonus
        if not f.flashing:
            score *= 0.5
        f.score = float(min(max(score, 0.0), 1.0))

        # Lamp group outline: tight box of the flashing cells. Cells were widened by one neighbour,
        # so shrink the outline back by one cell on each side where the group is big enough.
        gx1, gx2 = int(xs.min()), int(xs.max())
        gy1, gy2 = int(ys.min()), int(ys.max())
        if gx2 - gx1 >= 2:
            gx1, gx2 = gx1 + 1, gx2 - 1
        if gy2 - gy1 >= 2:
            gy1, gy2 = gy1 + 1, gy2 - 1
        cells_bar = np.array([gx1 / self.grid_w, gy1 / self.grid_h, (gx2 + 1) / self.grid_w, (gy2 + 1) / self.grid_h],
                             dtype=np.float32)
        a = c["lightbar_smooth"]
        self._group_bar = cells_bar if self._group_bar is None else a * self._group_bar + (1 - a) * cells_bar
        # Shown lightbar: the lamps themselves ("cores"), or the group outline ("cells").
        bar = self._lamp_cores(group) if c.get("lightbar_mode", "cells") == "cores" else None
        if bar is None:
            self._bar = self._group_bar.copy()
        else:
            self._bar = bar if self._bar is None else a * self._bar + (1 - a) * bar
        rx1, ry1, rx2, ry2 = roi
        to_frame = lambda b: (rx1 + b[0] * (rx2 - rx1), ry1 + b[1] * (ry2 - ry1),  # noqa: E731
                              rx1 + b[2] * (rx2 - rx1), ry1 + b[3] * (ry2 - ry1))
        f.lightbar_box = to_frame(self._bar)
        f.lamp_box = to_frame(self._group_bar)

        f.lf = self._features(series, emergency, red_x, blue_x, group, roi, box)
        f.lf["alternating"] = f.alternating
        if stabilize:
            f.lf["shift"] = round(self._shift_px, 2)  # last frame's wobble, frame pixels
            f.lf["wobble"] = round(float(np.mean(self._wobble)), 3)  # mean over the window, grid cells
        f.lamp_signal = emergency[:, group].max(axis=1)
        # The lamp group's left and right half separately: a beacon taking turns keeps one side lit
        # all the time, so only the two halves show its rhythm (vehicle lock: who flashes in sync).
        left = group.copy()
        left[:, half:] = False
        right = group & ~left
        n = emergency.shape[0]
        f.series["lamp_left"] = emergency[:, left].max(axis=1) if left.any() else np.zeros(n)
        f.series["lamp_right"] = emergency[:, right].max(axis=1) if right.any() else np.zeros(n)

        colours = "/".join(f.colors) or "light"
        if f.flashing:
            f.reason = "lamp flashes %d on/off at %.1f Hz, %s, %d%% dark between%s" % (
                f.transitions, f.hz, colours, round(100 * f.depth), ", alternating" if f.alternating else "")
        else:
            f.reason = "lamp started flashing (%s), waiting for a full cycle" % colours
        return f
