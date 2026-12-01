#!/usr/bin/env python3
"""X-ray player: watch the pipeline think, on any clip, and move through it with the arrow keys.

    python ai/tools/xray.py data/clips/pl_przepuszczanie_karetki.mp4
    python ai/tools/xray.py clip.mp4 --start 14                      # open at 0:14
    python ai/tools/xray.py clip.mp4 --save outputs/clip.xray.mp4 --no-window   # file for QuickTime

On top of the normal overlay it shows:
  - every detector box, including weak ones below the threshold (purple, with score):
    "no box at all" means the detector missed the vehicle;
  - the analysed region of each vehicle (white) and its cells that flash (heat map);
  - per vehicle: state, on/off changes, flash rate and the reason for the decision;
  - bottom right: red, blue, left and right light signals of the most suspicious vehicle.

Controls in the window (click the picture first):
  space               pause / play
  right arrow or d    paused: next frame          playing: forward 1 s
  left arrow or a     back 1 s
  up / down arrow     forward / back 5 s (also l / j)
  x                   x-ray on / off              s   screenshot to outputs/
  q or Esc            quit

By default only alerted vehicles are drawn. Add --all for the full debug view: every vehicle,
suspects, weak detector boxes and every analysed region.

Our analysis needs ~1.5 s of history, so after a jump it quietly replays the 1.5 s before the
new position first (a short pause). The detector runs on every frame here, so the timing can
differ slightly from run_dev.py.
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
from ai.evd.detector import Detector, load_type_detector  # noqa: E402
from ai.evd.pipeline import Pipeline  # noqa: E402
from ai.evd.types import NONE  # noqa: E402
from backend.app.overlay import Overlay  # noqa: E402
from backend.app.video_io import H264Writer  # noqa: E402

PURPLE, WHITE, GREY, CYAN = (220, 80, 200), (255, 255, 255), (160, 160, 160), (255, 220, 0)
SIGNALS = (("red", (60, 60, 255)), ("blue", (255, 140, 40)), ("left", (120, 255, 120)), ("right", (0, 220, 255)))
FONT = cv2.FONT_HERSHEY_SIMPLEX


def put(frame, text, org, scale, colour, thick=1):
    x, y = int(org[0]), int(org[1])
    cv2.putText(frame, text, (x, y), FONT, scale, (0, 0, 0), thick + 2, cv2.LINE_AA)
    cv2.putText(frame, text, (x, y), FONT, scale, colour, thick, cv2.LINE_AA)


def draw_xray(frame, result, details, weak, k, show_all=False):
    """Default: only the alerted vehicles. show_all: every vehicle, weak boxes, all regions."""
    if not show_all:
        weak = []
    for d in weak:  # detector boxes below the threshold: the pipeline ignores them
        x1, y1, x2, y2 = (int(v) for v in d.box)
        cv2.rectangle(frame, (x1, y1), (x2, y2), PURPLE, 1)
        put(frame, "%.2f" % d.score, (x1 + 2, y1 + int(12 * k)), 0.38 * k, PURPLE)

    everyone = result.vehicles + result.candidates if show_all else list(result.vehicles)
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
        kind = " %s %.2f" % (v.vehicle_type, v.type_score) if v.vehicle_type else " type ?"
        line1 = "#%d %s%s  det %.2f  %d on/off  %.1f Hz" % (v.track_id, v.state, kind, v.det_score, f.transitions, f.hz)
        put(frame, line1, (x1, y2 + int(16 * k)), 0.45 * k, WHITE if v.state == NONE else CYAN)
        put(frame, v.reason[:60], (x1, y2 + int(32 * k)), 0.42 * k, GREY)


def draw_signals(frame, result, details, k, show_all=False):
    """Light signals of the alerted vehicle (or, with show_all, the most suspicious one), bottom right."""
    everyone = result.vehicles + result.candidates if show_all else list(result.vehicles)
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


WARMUP_S = 1.5  # history replayed after a jump, so flash analysis has something to look at
KEYS_BACK_1 = {ord("a"), 2424832, 65361, 63234}  # a, left arrow (Windows / Linux / macOS)
KEYS_FWD_1 = {ord("d"), 2555904, 65363, 63235}  # d, right arrow
KEYS_FWD_5 = {ord("l"), 2490368, 65362, 63232}  # l, up arrow
KEYS_BACK_5 = {ord("j"), 2621440, 65364, 63233}  # j, down arrow


class Player:
    """Reads frames by index so the slider can jump; rebuilds the pipeline after every jump."""

    def __init__(self, path: str, cfg: dict, detector, weak: float):
        self.cap = cv2.VideoCapture(path)
        if not self.cap.isOpened():
            raise IOError("Cannot open video: %s" % path)
        fps = self.cap.get(cv2.CAP_PROP_FPS)
        self.fps = float(fps) if fps and 1.0 <= fps <= 240.0 else cfg["runtime"]["fallback_fps"]
        self.count = int(self.cap.get(cv2.CAP_PROP_FRAME_COUNT))
        self.width = int(self.cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        self.height = int(self.cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        self.cfg, self.detector, self.weak = cfg, detector, weak
        self.type_detector = load_type_detector(cfg)
        self.index = 0
        self.pipeline = None
        self.overlay = Overlay(cfg)

    @property
    def duration(self) -> float:
        return self.count / self.fps

    def _new_pipeline(self):
        self.pipeline = Pipeline(self.cfg, detector=None, type_detector=self.type_detector)
        self.pipeline.devices["detector"] = self.detector.device
        self.overlay = Overlay(self.cfg)

    def _step(self, frame, index):
        """Runs the pipeline on one frame. Returns (result, weak detections)."""
        t = index / self.fps
        conf = self.cfg["detector"]["conf"]
        raw = self.detector.detect(frame)
        result = self.pipeline.process_frame(frame, t, [d for d in raw if d.score >= conf])
        return result, [d for d in raw if d.score < conf], t

    def seek(self, target_s: float, show=None):
        """Jump to `target_s`, replaying WARMUP_S before it without drawing."""
        target = int(min(max(target_s, 0.0), max(self.duration - 1.0 / self.fps, 0.0)) * self.fps)
        start = max(0, target - int(WARMUP_S * self.fps))
        self._new_pipeline()
        self.cap.set(cv2.CAP_PROP_POS_FRAMES, start)
        for i in range(start, target):
            ok, frame = self.cap.read()
            if not ok:
                break
            self._step(frame, i)
            if show and (i - start) % 10 == 0:
                show("loading %.1f s ..." % (target / self.fps))
        self.index = target

    def next(self):
        """Reads, analyses and returns the next frame with everything drawn, or None at the end."""
        if self.pipeline is None:
            self._new_pipeline()
        ok, frame = self.cap.read()
        if not ok:
            return None
        result, weak, t = self._step(frame, self.index)
        self.index += 1
        return frame, result, weak, t


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video")
    ap.add_argument("--start", type=float, default=0.0, help="open at this second")
    ap.add_argument("--end", type=float, default=0.0, help="stop at this second (0 = end); for --save")
    ap.add_argument("--config", default=None)
    ap.add_argument("--device", default=None)
    ap.add_argument("--weak", type=float, default=0.08, help="with --all: show detector boxes down to this score")
    ap.add_argument("--all", action="store_true",
                    help="debug view: every vehicle, suspects, weak detector boxes and all analysed regions")
    ap.add_argument("--save", default=None, help="write the x-ray video here (H.264) instead of / besides the window")
    ap.add_argument("--no-window", action="store_true", help="no window (use with --save)")
    ap.add_argument("--width", type=int, default=1280, help="window width")
    args = ap.parse_args()

    cfg = load_config(args.config)
    if args.device:
        cfg["detector"]["device"] = args.device
    dc = cfg["detector"]
    detector = Detector(resolve_path(dc["model"]), dc["device"], min(args.weak, dc["conf"]), dc["iou"], dc["class_ids"])
    player = Player(args.video, cfg, detector, args.weak)
    k = max(player.height / 720.0, 0.5)
    writer = H264Writer(args.save, player.width, player.height, player.fps) if args.save else None
    window = None if args.no_window else "x-ray: " + Path(args.video).name

    def show_text(text):
        if window:
            canvas = np.zeros((player.height, player.width, 3), np.uint8)
            put(canvas, text, (40 * k, player.height / 2), 1.0 * k, WHITE, 2)
            cv2.imshow(window, canvas)
            cv2.waitKey(1)

    if window:
        cv2.namedWindow(window, cv2.WINDOW_NORMAL)
        cv2.resizeWindow(window, args.width, int(args.width * player.height / max(player.width, 1)))

    player.seek(args.start, show_text)
    paused, show_xray, shot = False, True, 0
    fps, last = 0.0, time.perf_counter()
    frame_shown = None
    end_s = args.end if args.end else player.duration
    next_report = 0

    try:
        while True:
            key = -1
            if window:
                key = cv2.waitKeyEx(30 if paused else 1)
            if key in (ord("q"), 27):
                break
            jump = None
            if key == ord(" "):
                paused = not paused
            elif key == ord("x"):
                show_xray = not show_xray
                paused = False if frame_shown is None else paused
            elif key in KEYS_BACK_1:
                jump = player.index / player.fps - 1.0 - 1.0 / player.fps
            elif key in KEYS_FWD_1 and not paused:
                jump = player.index / player.fps + 1.0
            elif key in KEYS_FWD_5:
                jump = player.index / player.fps + 5.0
            elif key in KEYS_BACK_5:
                jump = player.index / player.fps - 5.0
            elif key == ord("s") and frame_shown is not None:
                out = ROOT / "outputs" / ("%s_%05d.png" % (Path(args.video).stem, player.index))
                out.parent.mkdir(exist_ok=True)
                cv2.imwrite(str(out), frame_shown)
                print("saved %s" % out)
            if jump is not None:
                player.seek(jump, show_text)
                fps, last = 0.0, time.perf_counter()
                step = True
            else:
                step = not paused or key in (ord("n"), ord(".")) or key in KEYS_FWD_1
            if not step:
                continue

            item = player.next()
            if item is None or (args.end and item[3] > args.end):
                if window and item is None:
                    paused = True
                    continue
                break
            frame, result, weak, t = item
            now = time.perf_counter()
            fps = 1.0 / max(now - last, 1e-6) if fps == 0 else 0.9 * fps + 0.1 / max(now - last, 1e-6)
            last = now
            result.fps = fps
            player.overlay.draw(frame, result)
            if show_xray:
                details = player.pipeline.flash_details()
                draw_xray(frame, result, details, weak, k, args.all)
                draw_signals(frame, result, details, k, args.all)
            put(frame, "t %.2f s / %.1f s  frame %d%s" % (t, player.duration, player.index - 1,
                                                        "  PAUSED" if paused else ""),
                (16 * k, player.height - 140 * k), 0.55 * k, WHITE)
            frame_shown = frame
            if writer:
                writer.write(frame)
                done = int(100 * (t - args.start) / max(end_s - args.start, 1e-6))
                if not window and done >= next_report:
                    print("saving x-ray video: %d%% (%.0f / %.0f s)" % (min(done, 100), t, end_s), flush=True)
                    next_report = done + 10
            if window:
                cv2.imshow(window, frame)
    finally:
        player.cap.release()
        if writer:
            writer.close()
            print("Ready: %s   (open it with:  open \"%s\")" % (args.save, args.save))
        if window:
            cv2.destroyAllWindows()
    return 0


if __name__ == "__main__":
    sys.exit(main())
