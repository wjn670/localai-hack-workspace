#!/usr/bin/env python3
"""Runs the whole pipeline on one MP4 with OpenCV + OpenVINO (Mac, Windows, Ubuntu).

    python backend/run_dev.py path/to/video.mp4

Writes to outputs/:
    <clip>.mp4          annotated video (H.264) with the pipeline FPS in the corner
    <clip>.jsonl        one JSON object per frame, exactly as the challenge asks
    <clip>.debug.jsonl  our extra per-frame details (state, certainty, flash rate, motion)

The DL Streamer version (backend/dlstreamer/) calls the same ai/evd code.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import traceback
from pathlib import Path
from typing import List, Optional

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ai.evd.config import load_config, resolve_path  # noqa: E402
from ai.evd.pipeline import Pipeline  # noqa: E402
from ai.evd.types import Detection, FrameResult  # noqa: E402
from backend.app.output import ResultWriters  # noqa: E402
from backend.app.live import LiveView  # noqa: E402
from backend.app.overlay import Overlay  # noqa: E402
from backend.app.video_io import H264Writer, VideoReader  # noqa: E402


def load_detections(path: str) -> List[Optional[List[Detection]]]:
    """A file written by --save-detections or by ai/tools/make_synthetic.py."""
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    frames: List[Optional[List[Detection]]] = []
    for items in data["frames"]:
        if items is None:
            frames.append(None)
            continue
        frames.append([Detection(tuple(d.get("det_box") or d["box"]), float(d.get("score", 0.9)),
                                 int(d.get("class_id", -1)), d.get("label", "vehicle")) for d in items])
    return frames


def _alert_intervals(times: List[float], active: List[bool]) -> List[str]:
    spans, start = [], None
    for t, on in zip(times, active):
        if on and start is None:
            start = t
        if not on and start is not None:
            spans.append("%.2f-%.2f s" % (start, t))
            start = None
    if start is not None:
        spans.append("%.2f-%.2f s" % (start, times[-1]))
    return spans


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Emergency vehicle detection on one MP4.")
    ap.add_argument("video", help="path to the input MP4")
    ap.add_argument("--out", default="outputs", help="output folder (default: outputs)")
    ap.add_argument("--config", default=None, help="YAML with overrides for config/default.yaml")
    ap.add_argument("--device", default=None, help="detector device: AUTO, CPU, GPU or NPU")
    ap.add_argument("--max-frames", type=int, default=0, help="stop after this many frames")
    ap.add_argument("--no-video", action="store_true", help="skip the annotated video (faster tuning)")
    ap.add_argument("--no-type-model", action="store_true", help="switch off the emergency-vehicle model")
    ap.add_argument("--save-detections", default=None, help="write the detector's boxes to this JSON file")
    ap.add_argument("--load-detections", default=None,
                    help="replay boxes from a JSON file instead of running the detector")
    args = ap.parse_args(argv)

    video_path = Path(args.video)
    if not video_path.is_file():
        print("Video not found: %s" % video_path, file=sys.stderr)
        return 2
    cfg = load_config(args.config)
    if args.device:
        cfg["detector"]["device"] = args.device

    replay = load_detections(args.load_detections) if args.load_detections else None
    detector = None
    if replay is None:
        model_path = resolve_path(cfg["detector"]["model"])
        if not model_path.is_file():
            print("Detector model not found: %s\nCreate it with: python ai/tools/export_model.py" % model_path,
                  file=sys.stderr)
            return 2
        from ai.evd.detector import Detector
        dc = cfg["detector"]
        detector = Detector(model_path, dc["device"], dc["conf"], dc["iou"], dc["class_ids"])

    from ai.evd.detector import load_type_detector
    type_detector = None if args.no_type_model else load_type_detector(cfg)
    pipeline = Pipeline(cfg, detector, type_detector)
    if replay is not None:
        pipeline.devices["detector"] = "replay"
    reader = VideoReader(str(video_path), cfg["runtime"]["fallback_fps"])
    clip = video_path.stem
    writers = ResultWriters(args.out, clip)
    out_video = str(Path(args.out) / (clip + ".mp4"))
    if not args.no_video and Path(out_video).resolve() == video_path.resolve():
        print("The output video would overwrite the input. Choose another --out folder.", file=sys.stderr)
        return 2
    video = None if args.no_video else H264Writer(out_video, reader.width, reader.height, reader.fps)
    overlay = Overlay(cfg, reader.fps)
    live = None if video is None else LiveView.from_env(clip)  # EVD_LIVE=1: frames in the browser too

    saved: List[Optional[list]] = []
    times: List[float] = []
    active: List[bool] = []
    failed = 0
    fps = 0.0
    started = last = time.perf_counter()
    try:
        for index, t, frame in reader:
            if args.max_frames and index >= args.max_frames:
                break
            try:
                detections = None
                if replay is not None:
                    detections = replay[index] if index < len(replay) else None
                result = pipeline.process_frame(frame, t, detections)
            except Exception:  # one bad frame must never stop the run
                failed += 1
                traceback.print_exc()
                result = FrameResult(frame=index, t=t, width=frame.shape[1], height=frame.shape[0],
                                     devices=dict(pipeline.devices))
            result.fps = fps
            if video is not None:
                try:
                    overlay.draw(frame, result)
                except Exception:
                    traceback.print_exc()
                video.write(frame)
                if live is not None:
                    live.push(frame)
            writers.write(result)
            times.append(t)
            active.append(result.to_spec()["emergency_active"])
            if args.save_detections:
                dets = pipeline.last_detections
                saved.append(None if dets is None else [
                    {"box": [round(v, 1) for v in d.box], "score": round(d.score, 3),
                     "class_id": d.class_id, "label": d.label} for d in dets])
            # FPS of the whole pipeline (decode -> detect -> analyse -> draw -> encode), smoothed.
            now = time.perf_counter()
            instant = 1.0 / max(now - last, 1e-6)
            fps = instant if fps == 0.0 else 0.9 * fps + 0.1 * instant
            last = now
    finally:
        reader.close()
        writers.close()
        if video is not None:
            video.close()

    frames = len(times)
    elapsed = time.perf_counter() - started
    if args.save_detections:
        with open(args.save_detections, "w", encoding="utf-8") as f:
            json.dump({"fps": reader.fps, "frames": saved}, f)
    spans = _alert_intervals(times, active)
    print("%s: %d frames, %dx%d @ %.2f fps video" % (clip, frames, reader.width, reader.height, reader.fps))
    print("pipeline: %.1f FPS average on %s%s" % (frames / max(elapsed, 1e-6), pipeline.devices["detector"],
                                                  ", %d failed frame(s)" % failed if failed else ""))
    print("alerts: %s" % (", ".join(spans) if spans else "none"))
    print("outputs: %s, %s%s" % (writers.spec_path, writers.debug_path, "" if video is None else ", " + out_video))
    return 0


if __name__ == "__main__":
    sys.exit(main())
