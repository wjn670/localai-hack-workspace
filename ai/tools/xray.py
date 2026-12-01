#!/usr/bin/env python3
"""X-ray view: watch the pipeline think, live, on any clip.

    python ai/tools/xray.py data/clips/pl_przepuszczanie_karetki.mp4
    python ai/tools/xray.py clip.mp4 --start 12 --end 26          # only that part (seconds)
    python ai/tools/xray.py clip.mp4 --save outputs/clip.xray.mp4 --no-window

On top of the normal overlay it shows:
  - every detector box, including weak ones below the threshold (purple, with score):
    "no box at all" means the detector missed the vehicle;
  - the analysed region of each vehicle (white) and its grid cells that pulse (heat map);
  - per vehicle: state, on/off changes, flash rate and the reason for the decision;
  - bottom right: red, blue, left and right light signals of the most suspicious vehicle.

Keys in the window: space = pause/play, n or . = one frame (when paused), x = x-ray on/off,
s = save a screenshot to outputs/, q or Esc = quit.
The detector runs on every frame here, so the timing differs slightly from run_dev.py.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ai.evd.config import load_config, resolve_path  # noqa: E402
from ai.evd.detector import Detector  # noqa: E402
from ai.evd.pipeline import Pipeline  # noqa: E402
from ai.evd.types import NONE  # noqa: E402
from backend.app.overlay import Overlay  # noqa: E402
from backend.app.video_io import H264Writer, VideoReader  # noqa: E402

PURPLE, WHITE, GREY, CYAN = (220, 80, 200), (255, 255, 255), (160, 160, 160), (255, 220, 0)
SIGNALS = (("red", (60, 60, 255)), ("blue", (255, 140, 40)), ("left", (120, 255, 120)), ("right", (0, 220, 255)))
FONT = cv2.FONT_HERSHEY_SIMPLEX


def put(frame, text, org, scale, colour, thick=1):
    x, y = int(org[0]), int(org[1])
    cv2.putText(frame, text, (x, y), FONT, scale, (0, 0, 0), thick + 2, cv2.LINE_AA)
    cv2.putText(frame, text, (x, y), FONT, scale, colour, thick, cv2.LINE_AA)


def draw_xray(frame, result, details, weak, k):
    for d in weak:  # detector boxes below the threshold: the pipeline ignores them
        x1, y1, x2, y2 = (int(v) for v in d.box)
        cv2.rectangle(frame, (x1, y1), (x2, y2), PURPLE, 1)
        put(frame, "%.2f" % d.score, (x1 + 2, y1 + int(12 * k)), 0.38 * k, PURPLE)

    everyone = result.vehicles + result.candidates
    # Text only for the vehicles worth reading: anything not NONE, plus the 3 with most flash evidence.
    ranked = sorted(everyone, key=lambda v: (v.state != NONE, v.flash_score), reverse=True)
    labelled = {v.track_id for v in ranked[:3]} | {v.track_id for v in everyone if v.state != NONE}
    for v in everyone:
        f = details.get(v.track_id)
        if f is None or f.roi is None:
            continue
        rx1, ry1, rx2, ry2 = f.roi
        if f.cells is not None and f.cells.max() > 0 and rx2 > rx1 and ry2 > ry1:
            heat = np.clip(f.cells / max(float(f.cells.max()), 0.05), 0, 1)
            heat = cv2.resize((heat * 255).astype(np.uint8), (rx2 - rx1, ry2 - ry1), interpolation=cv2.INTER_NEAREST)
            coloured = cv2.applyColorMap(heat, cv2.COLORMAP_INFERNO)
            region = frame[ry1:ry2, rx1:rx2]
            mask = (heat > 20)[..., None]
            frame[ry1:ry2, rx1:rx2] = np.where(mask, cv2.addWeighted(region, 0.35, coloured, 0.65, 0), region)
        cv2.rectangle(frame, (rx1, ry1), (rx2, ry2), WHITE, 1)
        if v.track_id not in labelled:
            continue
        x1, _, _, y2 = (int(c) for c in v.box)
        line1 = "#%d %s  det %.2f  %d on/off  %.1f Hz" % (v.track_id, v.state, v.det_score, f.transitions, f.hz)
        put(frame, line1, (x1, y2 + int(16 * k)), 0.45 * k, WHITE if v.state == NONE else CYAN)
        put(frame, v.reason[:60], (x1, y2 + int(32 * k)), 0.42 * k, GREY)


def draw_signals(frame, result, details, k):
    """Light signals of the most suspicious vehicle, bottom right."""
    everyone = result.vehicles + result.candidates
    if not everyone:
        return
    focus = max(everyone, key=lambda v: (v.state != NONE, v.confidence, v.flash_score))
    f = details.get(focus.track_id)
    if f is None or not f.series:
        return
    h, w = frame.shape[:2]
    pw, ph, m = int(360 * k), int(130 * k), int(16 * k)
    x0, y0 = w - pw - m, h - ph - m
    panel = frame[y0:y0 + ph, x0:x0 + pw]
    cv2.addWeighted(panel, 0.3, np.full_like(panel, 15), 0.7, 0, panel)
    put(frame, "signals #%d (last %.1f s)" % (focus.track_id, f.series["t"][-1] - f.series["t"][0]),
        (x0 + 8 * k, y0 + 18 * k), 0.45 * k, GREY)
    top, bottom = y0 + int(28 * k), y0 + ph - int(10 * k)
    peak = max(max(float(f.series[name].max()) for name, _ in SIGNALS), 1e-6)
    ts = f.series["t"]
    span = max(ts[-1] - ts[0], 1e-6)
    for i, (name, colour) in enumerate(SIGNALS):
        values = f.series[name]
        xs = x0 + 8 * k + (ts - ts[0]) / span * (pw - 16 * k)
        ys = bottom - values / peak * (bottom - top)
        pts = np.stack([xs, ys], axis=1).astype(np.int32).reshape(-1, 1, 2)
        cv2.polylines(frame, [pts], False, colour, max(1, int(1.5 * k)), cv2.LINE_AA)
        put(frame, name, (x0 + pw - int(52 * k), y0 + int((18 + 14 * i) * k)), 0.4 * k, colour)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video")
    ap.add_argument("--start", type=float, default=0.0, help="first second to show (history starts 3 s earlier)")
    ap.add_argument("--end", type=float, default=0.0, help="last second to show (0 = until the end)")
    ap.add_argument("--config", default=None)
    ap.add_argument("--device", default=None)
    ap.add_argument("--weak", type=float, default=0.08, help="show detector boxes down to this score")
    ap.add_argument("--save", default=None, help="also write the x-ray video here (H.264)")
    ap.add_argument("--no-window", action="store_true", help="no live window (use with --save)")
    ap.add_argument("--width", type=int, default=1280, help="window width")
    args = ap.parse_args()

    cfg = load_config(args.config)
    if args.device:
        cfg["detector"]["device"] = args.device
    dc = cfg["detector"]
    detector = Detector(resolve_path(dc["model"]), dc["device"], min(args.weak, dc["conf"]), dc["iou"], dc["class_ids"])
    pipeline = Pipeline(cfg, detector=None)
    pipeline.devices["detector"] = detector.device
    overlay = Overlay(cfg)
    reader = VideoReader(args.video, cfg["runtime"]["fallback_fps"])
    writer = H264Writer(args.save, reader.width, reader.height, reader.fps) if args.save else None
    window = None if args.no_window else "x-ray: " + Path(args.video).name
    if window:
        cv2.namedWindow(window, cv2.WINDOW_NORMAL)
        cv2.resizeWindow(window, args.width, int(args.width * reader.height / max(reader.width, 1)))

    k = max(reader.height / 720.0, 0.5)
    paused, show_xray, fps, last = False, True, 0.0, time.perf_counter()
    shot = 0
    frames = iter(reader)
    try:
        while True:
            if window and paused:
                key = cv2.waitKey(30) & 0xFF
                if key in (ord("q"), 27):
                    break
                if key == ord(" "):
                    paused = False
                elif key == ord("x"):
                    show_xray = not show_xray
                elif key not in (ord("n"), ord(".")):
                    continue
            item = next(frames, None)
            if item is None:
                break
            index, t, frame = item
            if args.end and t > args.end:
                break
            if t < args.start - 3.0:
                continue
            raw = detector.detect(frame)
            strong = [d for d in raw if d.score >= dc["conf"]]
            weak = [d for d in raw if d.score < dc["conf"]]
            result = pipeline.process_frame(frame, t, strong)
            now = time.perf_counter()
            fps = 1.0 / max(now - last, 1e-6) if fps == 0 else 0.9 * fps + 0.1 / max(now - last, 1e-6)
            last = now
            result.fps = fps
            if t < args.start:
                continue
            overlay.draw(frame, result)
            if show_xray:
                details = pipeline.flash_details()
                draw_xray(frame, result, details, weak, k)
                draw_signals(frame, result, details, k)
            put(frame, "t %.2f s  frame %d" % (t, index), (16 * k, reader.height - 140 * k), 0.55 * k, WHITE)
            if writer:
                writer.write(frame)
            if window:
                cv2.imshow(window, frame)
                key = cv2.waitKey(1) & 0xFF
                if key in (ord("q"), 27):
                    break
                if key == ord(" "):
                    paused = True
                elif key == ord("x"):
                    show_xray = not show_xray
                elif key == ord("s"):
                    path = ROOT / "outputs" / ("%s_%04d.png" % (Path(args.video).stem, index))
                    path.parent.mkdir(exist_ok=True)
                    cv2.imwrite(str(path), frame)
                    shot += 1
                    print("saved %s" % path)
    finally:
        reader.close()
        if writer:
            writer.close()
        if window:
            cv2.destroyAllWindows()
    return 0


if __name__ == "__main__":
    sys.exit(main())
