#!/usr/bin/env python3
"""Synthetic test clips with a known answer.

We know exactly when the lights start and stop flashing, so the alert time and the
false alarms can be checked without labelling anything.

    python ai/tools/make_synthetic.py --scene day    --out data/synthetic/day.mp4
    python ai/tools/make_synthetic.py --scene night  --out data/synthetic/night.mp4
    python ai/tools/make_synthetic.py --scene photo  --image bus.jpg --box 22,231,805,756 \
        --out data/synthetic/photo.mp4

Scenes "day" and "night" are drawn (boxes for vehicles), so the real detector cannot see
them: replay the boxes with  python backend/run_dev.py <clip> --load-detections <clip>.gt.json
Scene "photo" pastes a flashing lightbar on a real photo of a vehicle, so the real detector works.

What is in the drawn scenes:
    A  ambulance, approaching, lightbar flashes blue/red at 4 Hz between --on and --off  -> ALERT
    B  blue car with an amber turn signal at 1.5 Hz                                      -> no alert
    C  car whose red brake lights come on and stay on                                    -> no alert
    D  ambulance with its lights off                                                     -> no alert
    plus a red/blue billboard that is not on any vehicle                                 -> no alert
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterator, List, Optional, Tuple

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

BoxF = Tuple[float, float, float, float]
BLUE, RED, AMBER, WHITE = (255, 40, 10), (20, 20, 255), (0, 150, 255), (255, 255, 255)  # BGR


@dataclass
class Lamp:
    rel: BoxF  # x, y, w, h as fractions of the vehicle box (y < 0 is above the roof)
    color: Tuple[int, int, int]
    hz: float = 0.0  # 0 = steady
    phase: float = 0.0  # 0.5 = opposite to phase 0
    duty: float = 0.5
    t_on: float = 0.0
    t_off: float = 1e9

    def lit(self, t: float) -> bool:
        if not (self.t_on <= t < self.t_off):
            return False
        if self.hz <= 0:
            return True
        return ((t - self.t_on) * self.hz + self.phase) % 1.0 < self.duty


@dataclass
class Vehicle:
    id: int
    kind: str
    body: Tuple[int, int, int]
    path: Callable[[float], BoxF]  # t -> box in pixels
    lamps: List[Lamp] = field(default_factory=list)
    emergency: bool = False  # True for the vehicle whose flashing lamps define the answer
    stripe: Optional[Tuple[int, int, int]] = None


def _lamp_box(box: BoxF, rel: BoxF) -> BoxF:
    x1, y1, x2, y2 = box
    w, h = x2 - x1, y2 - y1
    return (x1 + rel[0] * w, y1 + rel[1] * h, x1 + (rel[0] + rel[2]) * w, y1 + (rel[1] + rel[3]) * h)


def _union(boxes: List[BoxF]) -> BoxF:
    return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))


def _draw_vehicle(frame: np.ndarray, v: Vehicle, box: BoxF, dim: float) -> None:
    x1, y1, x2, y2 = (int(round(c)) for c in box)
    w, h = x2 - x1, y2 - y1
    body = tuple(int(c * dim) for c in v.body)
    cv2.rectangle(frame, (x1, y1), (x2, y2), body, -1)
    cv2.rectangle(frame, (x1 + int(0.12 * w), y1 + int(0.10 * h)), (x2 - int(0.12 * w), y1 + int(0.36 * h)),
                  tuple(int(c * dim) for c in (70, 60, 50)), -1)  # windscreen
    if v.stripe is not None:
        cv2.rectangle(frame, (x1, y1 + int(0.46 * h)), (x2, y1 + int(0.53 * h)),
                      tuple(int(c * dim) for c in v.stripe), -1)
    for wx in (0.08, 0.74):  # wheels
        cv2.rectangle(frame, (x1 + int(wx * w), y2 - int(0.10 * h)), (x1 + int((wx + 0.18) * w), y2 + int(0.04 * h)),
                      (15, 15, 15), -1)


def _draw_lamps(frame: np.ndarray, lamps: List[Tuple[BoxF, Tuple[int, int, int], bool]], glow: float) -> None:
    """Lit lamps are emissive: drawn on a light layer, blurred into a glow, then added to the frame."""
    layer = np.zeros_like(frame)
    largest = 1.0
    for box, color, lit in lamps:
        x1, y1, x2, y2 = (int(round(c)) for c in box)
        x2, y2 = max(x2, x1 + 1), max(y2, y1 + 1)
        if lit:
            cv2.rectangle(layer, (x1, y1), (x2, y2), color, -1)
            largest = max(largest, x2 - x1, y2 - y1)
        else:
            cv2.rectangle(frame, (x1, y1), (x2, y2), (45, 45, 45), -1)
    if layer.any():
        k = max(3, int(largest * glow) | 1)
        halo = cv2.GaussianBlur(layer, (k, k), 0)
        cv2.add(frame, cv2.addWeighted(layer, 1.0, halo, 0.8, 0), dst=frame)


def _background(width: int, height: int, t: float, night: bool) -> np.ndarray:
    frame = np.empty((height, width, 3), np.uint8)
    horizon = int(0.45 * height)
    sky_top, sky_low = ((235, 170, 110), (240, 215, 190)) if not night else ((28, 14, 8), (38, 24, 18))
    ramp = np.linspace(0.0, 1.0, horizon, dtype=np.float32)[:, None, None]
    frame[:horizon] = (np.array(sky_top, np.float32) * (1 - ramp) + np.array(sky_low, np.float32) * ramp)
    road = (95, 95, 95) if not night else (22, 22, 22)
    frame[horizon:] = road
    # Lane markings that slide towards us: our own car is moving.
    offset = int((t * 0.9 * height) % (0.16 * height))
    mark = (210, 210, 210) if not night else (70, 70, 70)
    for y in range(horizon + offset - int(0.16 * height), height, int(0.16 * height)):
        if y + int(0.05 * height) > horizon:
            cv2.rectangle(frame, (int(0.495 * width), max(y, horizon)),
                          (int(0.505 * width), y + int(0.05 * height)), mark, -1)
    # Billboard: saturated red and blue, but static and not on a vehicle.
    bx, by, bw, bh = int(0.04 * width), int(0.10 * height), int(0.13 * width), int(0.14 * height)
    dim = 1.0 if not night else 0.8
    cv2.rectangle(frame, (bx, by), (bx + bw // 2, by + bh), tuple(int(c * dim) for c in RED), -1)
    cv2.rectangle(frame, (bx + bw // 2, by), (bx + bw, by + bh), tuple(int(c * dim) for c in BLUE), -1)
    return frame


def _linear(a: BoxF, b: BoxF, duration: float) -> Callable[[float], BoxF]:
    """Box from centre-x, bottom-y, width (fractions of the frame) moving from a to b. Height = 0.85 width."""
    def path(t: float) -> BoxF:
        u = min(max(t / duration, 0.0), 1.0)
        return tuple(x + (y - x) * u for x, y in zip(a, b))  # type: ignore
    return path


def moving_box(width: int, height: int, duration: float, cx0, by0, w0, cx1, by1, w1) -> Callable[[float], BoxF]:
    """Vehicle box path: centre-x, bottom-y and width as fractions of the frame, from start to end."""
    raw = _linear((cx0, by0, w0, 0.0), (cx1, by1, w1, 0.0), duration)

    def path(t: float) -> BoxF:
        cx, by, w, _ = raw(t)
        pw, ph = w * width, 0.85 * w * width
        return (cx * width - pw / 2, by * height - ph, cx * width + pw / 2, by * height)
    return path


def _drawn_vehicles(width: int, height: int, duration: float, t_on: float, t_off: float,
                    hz: float, blue_only: bool) -> List[Vehicle]:
    def box_path(cx0, by0, w0, cx1, by1, w1):
        return moving_box(width, height, duration, cx0, by0, w0, cx1, by1, w1)

    right = BLUE if blue_only else RED
    bar = [Lamp((0.12, -0.09, 0.32, 0.09), BLUE, hz, 0.0, 0.5, t_on, t_off),
           Lamp((0.56, -0.09, 0.32, 0.09), right, hz, 0.5, 0.5, t_on, t_off)]
    dark_bar = [Lamp((0.12, -0.09, 0.32, 0.09), BLUE, 0, t_on=1e9), Lamp((0.56, -0.09, 0.32, 0.09), right, 0, t_on=1e9)]
    return [
        Vehicle(1, "ambulance", (235, 235, 235), box_path(0.62, 0.62, 0.08, 0.52, 0.86, 0.26), bar,
                emergency=True, stripe=(30, 30, 200)),
        Vehicle(2, "turn_signal_car", (200, 90, 25), box_path(0.22, 0.80, 0.17, 0.20, 0.80, 0.17),
                [Lamp((0.04, 0.36, 0.14, 0.12), AMBER, 1.5)]),
        Vehicle(3, "braking_car", (120, 120, 125), box_path(0.80, 0.84, 0.20, 0.74, 0.70, 0.12),
                [Lamp((0.04, 0.38, 0.15, 0.11), RED, 0, t_on=0.35 * duration),
                 Lamp((0.81, 0.38, 0.15, 0.11), RED, 0, t_on=0.35 * duration)]),
        Vehicle(4, "ambulance_lights_off", (235, 235, 235), box_path(0.40, 0.60, 0.07, 0.40, 0.60, 0.07),
                dark_bar, stripe=(30, 30, 200)),
    ]


def render(scene: str = "day", fps: float = 30.0, duration: float = 12.0, size: Tuple[int, int] = (1280, 720),
           t_on: float = 3.0, t_off: float = 9.0, hz: float = 4.0, blue_only: bool = False,
           image: Optional[np.ndarray] = None, image_box: Optional[BoxF] = None,
           jitter: float = 0.01, seed: int = 0,
           vehicles: Optional[Callable[..., List[Vehicle]]] = None) -> Iterator[Tuple[float, np.ndarray, List[dict]]]:
    """Yields (timestamp, BGR frame, ground truth) for every frame.

    `vehicles` (optional) builds a custom drawn scene instead of the standard one; it is called like
    _drawn_vehicles(width, height, duration, t_on, t_off, hz, blue_only).

    Ground truth per vehicle: id, kind, box (exact), det_box (box with detector-like jitter),
    active (lights flashing right now), lightbar_box.
    """
    width, height = size
    rng = np.random.default_rng(seed)
    night = scene == "night"
    dim, glow = (0.22, 1.6) if night else (1.0, 0.7)

    if scene == "photo":
        if image is None or image_box is None:
            raise ValueError("scene 'photo' needs an image and the vehicle box in it")
        scene_vehicles: List[Vehicle] = []
    else:
        scene_vehicles = (vehicles or _drawn_vehicles)(width, height, duration, t_on, t_off, hz, blue_only)

    for index in range(int(round(duration * fps))):
        t = index / fps
        truth: List[dict] = []
        if scene == "photo":
            frame = np.full((height, width, 3), 105, np.uint8)
            ih, iw = image.shape[:2]
            zoom = (0.55 + 0.40 * t / duration) * height / ih  # the vehicle comes closer
            nw, nh = int(iw * zoom), int(ih * zoom)
            ox, oy = (width - nw) // 2 + int(0.03 * width * np.sin(0.8 * t)), (height - nh) // 2
            scaled = cv2.resize(image, (nw, nh), interpolation=cv2.INTER_AREA)
            sx1, sy1 = max(ox, 0), max(oy, 0)
            sx2, sy2 = min(ox + nw, width), min(oy + nh, height)
            frame[sy1:sy2, sx1:sx2] = scaled[sy1 - oy:sy2 - oy, sx1 - ox:sx2 - ox]
            box = (ox + image_box[0] * zoom, oy + image_box[1] * zoom,
                   ox + image_box[2] * zoom, oy + image_box[3] * zoom)
            lamps = [Lamp((0.16, 0.0, 0.28, 0.07), BLUE, hz, 0.0, 0.5, t_on, t_off),
                     Lamp((0.56, 0.0, 0.28, 0.07), BLUE if blue_only else RED, hz, 0.5, 0.5, t_on, t_off)]
            placed = [(_lamp_box(box, lamp.rel), lamp.color, lamp.lit(t)) for lamp in lamps]
            _draw_lamps(frame, [p for p in placed if p[2]], glow)
            truth.append({"id": 1, "kind": "photo_vehicle", "box": box, "active": t_on <= t < t_off,
                          "lightbar_box": _union([p[0] for p in placed])})
        else:
            frame = _background(width, height, t, night)
            order = sorted(scene_vehicles, key=lambda v: v.path(t)[3])  # far vehicles first
            for v in order:
                box = v.path(t)
                _draw_vehicle(frame, v, box, dim)
                placed = [(_lamp_box(box, lamp.rel), lamp.color, lamp.lit(t)) for lamp in v.lamps]
                _draw_lamps(frame, placed, glow)
                flashing = [lamp for lamp in v.lamps if lamp.hz > 0]
                truth.append({"id": v.id, "kind": v.kind, "box": box,
                              "active": v.emergency and any(lamp.t_on <= t < lamp.t_off for lamp in flashing),
                              "lightbar_box": _union([p[0] for p in placed]) if v.emergency else None})

        # Camera effects: slow exposure drift and sensor noise.
        gain = 1.0 + 0.03 * np.sin(2 * np.pi * 0.7 * t)
        noisy = frame.astype(np.float32) * gain + rng.normal(0, 2.5, frame.shape).astype(np.float32)
        frame = np.clip(noisy, 0, 255).astype(np.uint8)

        for item in truth:
            x1, y1, x2, y2 = item["box"]
            w, h = x2 - x1, y2 - y1
            dx1, dy1, dx2, dy2 = rng.normal(0, jitter, 4)
            item["det_box"] = (x1 + dx1 * w, y1 + dy1 * h, x2 + dx2 * w, y2 + dy2 * h)
        yield t, frame, truth


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--scene", choices=["day", "night", "photo"], default="day")
    ap.add_argument("--out", default="data/synthetic/day.mp4")
    ap.add_argument("--fps", type=float, default=30.0)
    ap.add_argument("--duration", type=float, default=12.0)
    ap.add_argument("--size", default="1280x720")
    ap.add_argument("--on", type=float, default=3.0, help="second the lights start flashing")
    ap.add_argument("--off", type=float, default=9.0, help="second the lights stop flashing")
    ap.add_argument("--hz", type=float, default=4.0, help="flash rate of the lightbar")
    ap.add_argument("--blue-only", action="store_true", help="European style: both lamps blue")
    ap.add_argument("--image", default=None, help="photo of a vehicle (scene photo)")
    ap.add_argument("--box", default=None, help="vehicle box in the photo: x1,y1,x2,y2")
    args = ap.parse_args()

    from backend.app.video_io import H264Writer

    width, height = (int(v) for v in args.size.split("x"))
    image = cv2.imread(args.image) if args.image else None
    if args.image and image is None:
        print("Cannot read image: %s" % args.image, file=sys.stderr)
        return 2
    image_box = tuple(float(v) for v in args.box.split(",")) if args.box else None

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    writer = H264Writer(str(out), width, height, args.fps)
    frames = []
    for _, frame, truth in render(args.scene, args.fps, args.duration, (width, height), args.on, args.off,
                                  args.hz, args.blue_only, image, image_box):
        writer.write(frame)
        frames.append([{**item, "box": [round(v, 1) for v in item["box"]],
                        "det_box": [round(v, 1) for v in item["det_box"]],
                        "lightbar_box": None if item["lightbar_box"] is None
                        else [round(v, 1) for v in item["lightbar_box"]],
                        "score": 0.9, "class_id": 2, "label": item["kind"]} for item in truth])
    writer.close()
    truth_path = out.with_suffix(".gt.json")
    with open(truth_path, "w", encoding="utf-8") as f:
        json.dump({"fps": args.fps, "events": [{"start_s": args.on, "end_s": args.off, "kind": "active"}],
                   "frames": frames}, f)
    print("clip:   %s (%d frames, %dx%d @ %g fps)" % (out, len(frames), width, height, args.fps))
    print("truth:  %s" % truth_path)
    print("labels: %s,synthetic,%.2f,%.2f,active,synthetic %s scene" % (out.name, args.on, args.off, args.scene))
    return 0


if __name__ == "__main__":
    sys.exit(main())
