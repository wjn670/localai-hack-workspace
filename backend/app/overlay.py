"""Draws the decision on the frame so the jury can read it by eye.

Confident emergency vehicles get a red box and a cyan lightbar, plus "LOCKED" once the vehicle
holds a lock (alerted through short gaps, ai/evd/lock.py). At most one suspect (the
strongest, from overlay.suspect_min_certainty up) gets an amber box, so the jury sees one
vehicle go SUSPECT -> EMERGENCY. Ordinary vehicles stay invisible (overlay.draw_idle_tracks).
For testing, the EVD_OVERLAY environment variable switches these without editing config
(see env_switches): e.g. EVD_OVERLAY="suspect=0" or "suspect_min=0.5,idle=1".
"""
from __future__ import annotations

import os
from collections import deque
from typing import Deque, Dict, Tuple

import cv2
import numpy as np

from ai.evd.types import NONE, FrameResult, VehicleResult

RED = (40, 40, 230)  # BGR
AMBER = (0, 170, 255)
CYAN = (255, 220, 0)
GREY = (170, 170, 170)
GREEN = (90, 200, 90)
DARK = (25, 25, 25)
WHITE = (255, 255, 255)
FONT = cv2.FONT_HERSHEY_SIMPLEX


def _text(frame, text: str, org: Tuple[int, int], scale: float, fg=WHITE, bg=DARK, thick: int = 1) -> int:
    """Text on a filled background, anchored at its top-left corner. Returns the box height."""
    (w, h), base = cv2.getTextSize(text, FONT, scale, thick)
    pad = max(3, int(h * 0.35))
    x = int(min(max(org[0], 0), max(frame.shape[1] - w - 2 * pad, 0)))
    y = int(min(max(org[1], 0), max(frame.shape[0] - h - 2 * pad - base, 0)))
    cv2.rectangle(frame, (x, y), (x + w + 2 * pad, y + h + base + 2 * pad), bg, -1)
    cv2.putText(frame, text, (x + pad, y + pad + h), FONT, scale, fg, thick, cv2.LINE_AA)
    return h + base + 2 * pad


def _box(frame, box, colour, thick: int) -> Tuple[int, int, int, int]:
    x1, y1, x2, y2 = (int(round(v)) for v in box)
    cv2.rectangle(frame, (x1, y1), (x2, y2), colour, thick)
    return x1, y1, x2, y2


# Switches for testing, without editing config: EVD_OVERLAY="suspect=1,suspect_min=0.3,idle=0,lightbar=1"
ENV_SWITCHES = {"suspect": "draw_suspect", "suspect_min": "suspect_min", "idle": "draw_idle_tracks",
                "lightbar": "draw_lightbar"}


def env_switches(text: str) -> dict:
    """EVD_OVERLAY text -> overlay config keys. `lightbar` also switches the pulse sparkline."""
    found = {}
    for item in filter(None, (part.strip() for part in text.split(","))):
        name, _, value = item.partition("=")
        key = ENV_SWITCHES.get(name.strip())
        if key == "suspect_min":
            found[key] = float(value)
        elif key:
            found[key] = value.strip().lower() in ("1", "true", "yes", "on")
            if key == "draw_lightbar":
                found["sparkline"] = found[key]
    return found


class Overlay:
    def __init__(self, cfg: dict, video_fps: float = 0.0):
        """`video_fps` is the clip's own frame rate, shown next to our processing speed."""
        self.cfg = dict(cfg.get("overlay", {}))
        self.cfg.update(env_switches(os.environ.get("EVD_OVERLAY", "")))
        self.video_fps = video_fps
        self._pulse: Dict[int, Deque[float]] = {}

    def draw(self, frame: np.ndarray, res: FrameResult) -> np.ndarray:
        """Draws in place and returns the frame."""
        height, width = frame.shape[:2]
        k = max(height / 720.0, 0.5)
        thin, thick = max(1, int(round(k))), max(2, int(round(3 * k)))

        everyone = res.vehicles + res.candidates
        for v in everyone:
            self._pulse.setdefault(v.track_id, deque(maxlen=60)).append(v.pulse)
        for gone in [tid for tid in self._pulse if tid not in {v.track_id for v in everyone}]:
            del self._pulse[gone]

        for v in res.candidates:
            if v.state == NONE and self.cfg.get("draw_idle_tracks", False):
                _box(frame, v.box, GREY, thin)
        # At most a few suspects, the strongest, and only above a certainty: the demo shows one
        # vehicle going SUSPECT -> EMERGENCY instead of a screen full of amber boxes. A vehicle
        # whose lamps already flash but whose certainty is still under the report threshold
        # counts as a suspect too. EVD_OVERLAY's suspect_min overrides the config value.
        if self.cfg.get("draw_suspect", False):
            floor = self.cfg.get("suspect_min", self.cfg.get("suspect_min_certainty", 0.3))
            suspects = sorted((v for v in res.candidates if v.state != NONE and v.confidence >= floor
                               and getattr(v, "vehicle_type", "") != "ordinary"),
                              key=lambda v: -v.confidence)[:int(self.cfg.get("max_suspects", 1))]
            for v in suspects:
                self._vehicle(frame, v, AMBER, "SUSPECT %d%%" % round(v.confidence * 100), k, thick)
        for v in res.vehicles:
            name = "EMERGENCY"  # the vehicle type stays in the debug JSON only, not on the video
            detail = "%s %d%%" % (name, round(v.confidence * 100))
            # Locked (ai/evd/lock.py): alerted through short gaps; getattr until ai/ has the field.
            if getattr(v, "locked", False):
                detail += " | LOCKED"
            if v.flash_hz > 0:
                detail += " | %.1f Hz %s" % (v.flash_hz, "/".join(v.colors))
            # Motion (approaching / stationary / receding) is relative to our own car, so it misleads
            # on screen; it stays in the debug JSON only.
            self._vehicle(frame, v, RED, detail, k, thick)

        if res.emergency_active:
            _text(frame, "EMERGENCY VEHICLE ACTIVE", (int(16 * k), int(14 * k)), 0.95 * k, WHITE, RED,
                  max(2, int(2 * k)))
        else:
            _text(frame, "No active emergency vehicle", (int(16 * k), int(14 * k)), 0.7 * k, GREEN, DARK,
                  max(1, int(2 * k)))

        fps_text = "processing %.0f FPS" % res.fps
        (fw, _), _ = cv2.getTextSize(fps_text, FONT, 0.95 * k, max(2, int(2 * k)))
        used = _text(frame, fps_text, (width - fw - int(40 * k), int(14 * k)), 0.95 * k, WHITE, DARK,
                     max(2, int(2 * k)))
        device_text = " | ".join(["video %.0f fps" % self.video_fps] if self.video_fps else []
                                 + ["%s: %s" % (name, dev) for name, dev in res.devices.items()])
        (dw, _), _ = cv2.getTextSize(device_text, FONT, 0.5 * k, thin)
        _text(frame, device_text, (width - dw - int(40 * k), int(14 * k) + used + 2), 0.5 * k, GREY, DARK, thin)

        if self.cfg.get("sparkline", True):
            focus = res.vehicles
            if focus:
                self._sparkline(frame, focus[0], k)
        return frame

    def _vehicle(self, frame, v: VehicleResult, colour, label: str, k: float, thick: int) -> None:
        x1, y1, x2, _ = _box(frame, v.box, colour, thick)
        if v.lightbar_box is not None and self.cfg.get("draw_lightbar", True):
            lx1, ly1, _, _ = _box(frame, v.lightbar_box, CYAN, max(2, thick - 1))
            cv2.putText(frame, "LIGHTBAR", (lx1, max(ly1 - int(5 * k), int(12 * k))), FONT, 0.45 * k, CYAN,
                        max(1, int(k)), cv2.LINE_AA)
        bar_h = max(4, int(6 * k))
        label_h = int(34 * k)
        top = y1 - label_h - bar_h - int(16 * k)
        if top < int(60 * k):  # no room above the box: put the label under its top edge
            top = y1 + int(6 * k)
        used = _text(frame, label, (x1, top), 0.6 * k, WHITE, colour, max(1, int(2 * k)))
        bar_w = max(x2 - x1, int(120 * k))
        bx = int(min(max(x1, 0), max(frame.shape[1] - bar_w, 0)))
        by = top + used + 2
        cv2.rectangle(frame, (bx, by), (bx + bar_w, by + bar_h), DARK, -1)
        cv2.rectangle(frame, (bx, by), (bx + int(bar_w * min(max(v.confidence, 0.0), 1.0)), by + bar_h), colour, -1)

    def _sparkline(self, frame, v: VehicleResult, k: float) -> None:
        """The light pulse of the vehicle over the last ~2 seconds: the evidence behind the alert."""
        values = np.array(self._pulse.get(v.track_id, []), dtype=np.float32)
        if values.size < 3:
            return
        height = frame.shape[0]
        w, h, margin = int(280 * k), int(84 * k), int(16 * k)
        x0, y0 = margin, height - h - margin
        panel = frame[y0:y0 + h, x0:x0 + w]
        cv2.addWeighted(panel, 0.35, np.full_like(panel, 20), 0.65, 0, panel)
        cv2.putText(frame, "light pulse  #%d" % v.track_id, (x0 + int(8 * k), y0 + int(18 * k)), FONT, 0.45 * k,
                    GREY, max(1, int(k)), cv2.LINE_AA)
        top, bottom = y0 + int(28 * k), y0 + h - int(8 * k)
        peak = max(float(values.max()), 1e-6)
        xs = np.linspace(x0 + int(8 * k), x0 + w - int(8 * k), values.size)
        ys = bottom - (values / peak) * (bottom - top)
        points = np.stack([xs, ys], axis=1).astype(np.int32).reshape(-1, 1, 2)
        cv2.polylines(frame, [points], False, CYAN, max(1, int(2 * k)), cv2.LINE_AA)
