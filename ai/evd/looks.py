"""Does this vehicle LOOK like an emergency vehicle? (police car, ambulance, fire truck)

The flash analysis sees a few blinking pixels; in daylight the sky and tree shadows on an ordinary
glossy car blink the same way. What gives a real one away is its body: livery, fire-truck shape,
the lightbar hardware. A ready-made image model (OpenCLIP ViT-B/32, no training) compares the
vehicle crop with fixed descriptions ("an ambulance", "a police car", ... vs "a car", "a van", ...)
and returns the share that goes to the emergency descriptions, 0..1.

    looks = LooksModel(cfg)          # None-safe: LooksModel.load(cfg) returns None if switched off
    scores = looks.score(frame_bgr, [box, box, ...])

Model files: ai/models/clip_vitb32/ (made once by ai/tools/export_clip.py; ~170 MB, team share).
"""
from __future__ import annotations

import sys
from typing import List, Optional, Sequence

import cv2
import numpy as np

from .detector import model_cache, pick_device
from .types import Box

SIZE = 224
MEAN = np.array([0.48145466, 0.4578275, 0.40821073], np.float32)  # CLIP's own normalisation
STD = np.array([0.26862954, 0.26130258, 0.27577711], np.float32)


def crop(frame_bgr: np.ndarray, box: Box, margin: float) -> Optional[np.ndarray]:
    """The vehicle with a margin around it (the model needs a little context to see the shape)."""
    height, width = frame_bgr.shape[:2]
    x1, y1, x2, y2 = box
    w, h = x2 - x1, y2 - y1
    c = frame_bgr[max(int(y1 - margin * h), 0):min(int(y2 + margin * h), height),
                  max(int(x1 - margin * w), 0):min(int(x2 + margin * w), width)]
    return c if c.size else None


def prepare(crop_bgr: np.ndarray) -> np.ndarray:
    """Same as OpenCLIP's preprocessing: shorter side to 224, centre crop, CLIP normalisation."""
    h, w = crop_bgr.shape[:2]
    s = SIZE / min(h, w)
    nw, nh = max(SIZE, int(round(w * s))), max(SIZE, int(round(h * s)))
    img = cv2.resize(crop_bgr, (nw, nh), interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_CUBIC)
    x0, y0 = (nw - SIZE) // 2, (nh - SIZE) // 2
    rgb = img[y0:y0 + SIZE, x0:x0 + SIZE, ::-1].astype(np.float32) / 255.0
    return ((rgb - MEAN) / STD).transpose(2, 0, 1)


class LooksModel:
    def __init__(self, model_path, text_path, device: str = "CPU", margin: float = 0.15):
        import openvino as ov

        core = ov.Core()
        model_cache(core)
        model = core.read_model(str(model_path))
        self.device = pick_device(core.available_devices, device)
        if self.device.startswith("NPU"):
            model.reshape({0: [1, 3, SIZE, SIZE]})  # NPU needs a fixed shape: one crop at a time
        try:
            self._compiled = core.compile_model(model, self.device)
        except Exception as exc:
            print("[looks] %s failed (%s), using CPU" % (self.device, exc), file=sys.stderr)
            self.device = "CPU"
            model = core.read_model(str(model_path))
            self._compiled = core.compile_model(model, "CPU")
        self._batch = self.device.startswith("NPU") is False
        text = np.load(text_path)
        self.text = text["vectors"].astype(np.float32)
        self.emergency = int(text["emergency"])
        self.scale = float(text["scale"])
        self.margin = margin

    @classmethod
    def load(cls, cfg: dict) -> Optional["LooksModel"]:
        """The model from config (`looks`), or None when switched off or its files are missing."""
        from .config import resolve_path

        lc = cfg.get("looks") or {}
        if not lc.get("enabled", False):
            return None
        model, text = resolve_path(lc["model"]), resolve_path(lc["text"])
        if not model.is_file() or not text.is_file():
            print("[looks] %s missing: run ai/tools/export_clip.py or copy ai/models/clip_vitb32/ from the "
                  "team share. Running without it." % model.parent, file=sys.stderr)
            return None
        return cls(model, text, lc.get("device", "CPU"), lc.get("margin", 0.15))

    def score(self, frame_bgr: np.ndarray, boxes: Sequence[Box]) -> List[Optional[float]]:
        """Emergency-vehicle look per box, 0..1 (None for a box outside the frame)."""
        crops = [crop(frame_bgr, b, self.margin) for b in boxes]
        idx = [i for i, c in enumerate(crops) if c is not None]
        out: List[Optional[float]] = [None] * len(boxes)
        if not idx:
            return out
        x = np.stack([prepare(crops[i]) for i in idx])
        if self._batch:
            feats = self._compiled(x)[0]
        else:
            feats = np.concatenate([self._compiled(x[i:i + 1])[0] for i in range(len(x))])
        logits = self.scale * feats @ self.text.T
        logits -= logits.max(axis=1, keepdims=True)
        p = np.exp(logits)
        p /= p.sum(axis=1, keepdims=True)
        for i, s in zip(idx, p[:, :self.emergency].sum(axis=1)):
            out[i] = float(s)
        return out
