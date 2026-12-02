"""Vehicle detector: a YOLO model run with OpenVINO on CPU, iGPU or NPU.

It only answers "where are the vehicles". Whether one is an active emergency
vehicle is decided by the flash analysis, not here.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence

import cv2
import numpy as np
import yaml

from .types import Detection


def pick_device(available: Sequence[str], requested: Optional[str]) -> str:
    """AUTO prefers the integrated GPU. An unavailable device falls back to CPU."""
    req = (requested or "AUTO").upper()
    if req == "AUTO":
        return "GPU" if any(d.startswith("GPU") for d in available) else "CPU"
    if any(d.startswith(req.split(".")[0]) for d in available):
        return req
    print("[detector] device %s not available (found: %s), using CPU" % (req, ", ".join(available)),
          file=sys.stderr)
    return "CPU"


def model_cache(core) -> None:
    """Keeps compiled models on disk (outputs/ov_cache/, or EVD_OV_CACHE), so only the first run on a
    laptop pays for compiling on the GPU / NPU; later runs start in seconds. EVD_OV_CACHE=0: off."""
    where = os.environ.get("EVD_OV_CACHE") or str(Path(__file__).resolve().parents[2] / "outputs" / "ov_cache")
    if where == "0":
        return
    try:
        os.makedirs(where, exist_ok=True)
        core.set_property({"CACHE_DIR": where})
    except Exception as exc:  # a read-only disk or an old OpenVINO: compile every time, as before
        print("[detector] no model cache (%s)" % exc, file=sys.stderr)


def nms(boxes: np.ndarray, scores: np.ndarray, iou_thr: float) -> List[int]:
    """Class-agnostic non-maximum suppression. boxes: (n, 4) as x1, y1, x2, y2."""
    order = scores.argsort()[::-1]
    area = (boxes[:, 2] - boxes[:, 0]) * (boxes[:, 3] - boxes[:, 1])
    keep: List[int] = []
    while order.size:
        i = int(order[0])
        keep.append(i)
        rest = order[1:]
        if not rest.size:
            break
        ix1 = np.maximum(boxes[i, 0], boxes[rest, 0])
        iy1 = np.maximum(boxes[i, 1], boxes[rest, 1])
        ix2 = np.minimum(boxes[i, 2], boxes[rest, 2])
        iy2 = np.minimum(boxes[i, 3], boxes[rest, 3])
        inter = np.clip(ix2 - ix1, 0, None) * np.clip(iy2 - iy1, 0, None)
        overlap = inter / np.maximum(area[i] + area[rest] - inter, 1e-9)
        order = rest[overlap <= iou_thr]
    return keep


def _read_labels(model_path: Path) -> Dict[int, str]:
    meta = model_path.parent / "metadata.yaml"  # written by the Ultralytics exporter
    if meta.exists():
        with open(meta, "r", encoding="utf-8") as f:
            names = (yaml.safe_load(f) or {}).get("names") or {}
        return {int(k): str(v) for k, v in names.items()}
    return {}


class Detector:
    def __init__(self, model_path, device: str = "AUTO", conf: float = 0.25, iou: float = 0.5,
                 class_ids: Optional[Sequence[int]] = None):
        import openvino as ov  # imported here so the rest of ai/evd works without OpenVINO

        model_path = Path(model_path)
        core = ov.Core()
        model_cache(core)
        model = core.read_model(str(model_path))
        if model.input(0).partial_shape.is_dynamic:
            model.reshape({0: [1, 3, 640, 640]})  # NPU needs a fixed shape
        _, _, self.in_h, self.in_w = (int(d) for d in model.input(0).shape)

        self.device = pick_device(core.available_devices, device)
        try:
            compiled = core.compile_model(model, self.device, {"PERFORMANCE_HINT": "LATENCY"})
        except Exception as exc:  # e.g. a driver problem on GPU/NPU: keep running on CPU
            print("[detector] %s failed (%s), using CPU" % (self.device, exc), file=sys.stderr)
            self.device = "CPU"
            compiled = core.compile_model(model, "CPU", {"PERFORMANCE_HINT": "LATENCY"})
        self._request = compiled.create_infer_request()
        self.conf, self.iou = conf, iou
        self.class_ids = list(class_ids) if class_ids is not None else None
        self.labels = _read_labels(model_path)

    def _letterbox(self, frame: np.ndarray):
        h, w = frame.shape[:2]
        r = min(self.in_w / w, self.in_h / h)
        nw, nh = max(1, int(round(w * r))), max(1, int(round(h * r)))
        canvas = np.full((self.in_h, self.in_w, 3), 114, np.uint8)
        dx, dy = (self.in_w - nw) // 2, (self.in_h - nh) // 2
        canvas[dy:dy + nh, dx:dx + nw] = cv2.resize(frame, (nw, nh), interpolation=cv2.INTER_LINEAR)
        blob = canvas[:, :, ::-1].transpose(2, 0, 1)[None].astype(np.float32) / 255.0
        return np.ascontiguousarray(blob), r, dx, dy

    def detect(self, frame_bgr: np.ndarray) -> List[Detection]:
        """Returns boxes in the pixels of the original frame."""
        height, width = frame_bgr.shape[:2]
        blob, r, dx, dy = self._letterbox(frame_bgr)
        self._request.infer({0: blob})
        pred = self._request.get_output_tensor(0).data[0]

        if pred.ndim == 2 and pred.shape[1] == 6 and pred.shape[0] <= 300:
            # NMS-free export: rows of x1, y1, x2, y2, score, class
            boxes, scores, classes = pred[:, :4].copy(), pred[:, 4], pred[:, 5].astype(int)
            keep = scores >= self.conf
            if self.class_ids is not None:
                keep &= np.isin(classes, self.class_ids)
            boxes, scores, classes = boxes[keep], scores[keep], classes[keep]
        else:
            if pred.shape[0] < pred.shape[1]:
                pred = pred.T  # -> (candidates, 4 + classes)
            class_scores = pred[:, 4:]
            if self.class_ids is not None:
                cols = np.array([c for c in self.class_ids if c < class_scores.shape[1]], dtype=int)
                if not cols.size:
                    return []
                sub = class_scores[:, cols]
                classes, scores = cols[sub.argmax(axis=1)], sub.max(axis=1)
            else:
                classes, scores = class_scores.argmax(axis=1), class_scores.max(axis=1)
            keep = scores >= self.conf
            xywh, scores, classes = pred[keep, :4], scores[keep], classes[keep]
            boxes = np.empty_like(xywh)
            boxes[:, 0] = xywh[:, 0] - xywh[:, 2] / 2
            boxes[:, 1] = xywh[:, 1] - xywh[:, 3] / 2
            boxes[:, 2] = xywh[:, 0] + xywh[:, 2] / 2
            boxes[:, 3] = xywh[:, 1] + xywh[:, 3] / 2

        if not len(boxes):
            return []
        boxes[:, [0, 2]] = np.clip((boxes[:, [0, 2]] - dx) / r, 0, width)
        boxes[:, [1, 3]] = np.clip((boxes[:, [1, 3]] - dy) / r, 0, height)
        result = []
        for i in nms(boxes, scores, self.iou):
            cid = int(classes[i])
            result.append(Detection(tuple(float(v) for v in boxes[i]), float(scores[i]), cid,
                                    self.labels.get(cid, "vehicle")))
        return result


def load_type_detector(cfg: dict):
    """The emergency-vehicle model from config (detector.type_model), or None if the file is missing."""
    from .config import resolve_path
    dc = cfg["detector"]
    path = resolve_path(dc.get("type_model") or "")
    if not dc.get("type_model") or not path.is_file():
        return None
    return Detector(path, dc.get("type_device", "AUTO"), dc["type_conf"], dc["iou"], None)
