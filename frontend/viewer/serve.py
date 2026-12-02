#!/usr/bin/env python3
"""Local bridge server for the GlowAI Viewer (`frontend/viewer/index.html`).

    python3 frontend/viewer/serve.py          # opens http://localhost:8780

Features:
  - Preloads OpenVINO models once at startup (`config/mac.yaml` on macOS, `config/default.yaml` on Linux/Windows)
    so newly dropped clips start analyzing immediately with zero cold-compile delay.
  - Cancels any previous in-flight analysis job the moment a new clip is uploaded (100% CPU/iGPU/NPU on current clip).
  - Streams incremental `.debug.jsonl` frames via `GET /api/job/<job_id>?from=<idx>` so the browser starts playing
    with live Local AI telemetry after ~1-2 seconds instead of waiting for the entire video to finish.
"""
from __future__ import annotations

import argparse
import json
import mimetypes
import re
import sys
import threading
import time
import traceback
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Dict, List, Optional

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

VIEWER_DIR = Path(__file__).resolve().parent
MOCK_DIR = ROOT / "frontend" / "mock"
OUT_DIR = ROOT / "outputs"
UPLOAD_DIR = OUT_DIR / "_uploads"

JOBS_LOCK = threading.Lock()
JOBS: Dict[str, dict] = {}
ACTIVE_CANCEL: Optional[threading.Event] = None
ACTIVE_THREAD: Optional[threading.Thread] = None

MODELS_LOCK = threading.Lock()
CACHED_MODELS: Optional[tuple] = None


def get_models():
    """Load and compile OpenVINO detector(s) once and reuse across all uploaded clips."""
    global CACHED_MODELS
    with MODELS_LOCK:
        if CACHED_MODELS is not None:
            return CACHED_MODELS
        from ai.evd.config import load_config, resolve_path
        from ai.evd.detector import Detector, load_type_detector

        cfg_path = str(ROOT / "config" / "mac.yaml") if (
            sys.platform == "darwin" and (ROOT / "config" / "mac.yaml").is_file()
        ) else None
        cfg = load_config(cfg_path)
        dc = cfg["detector"]
        model_path = resolve_path(dc["model"])
        detector = Detector(model_path, dc["device"], dc["conf"], dc["iou"], dc["class_ids"])
        type_detector = load_type_detector(cfg)
        CACHED_MODELS = (cfg, detector, type_detector)
        return CACHED_MODELS


def probe_frame_count(mp4_path: Path) -> int:
    try:
        import cv2
        cap = cv2.VideoCapture(str(mp4_path))
        n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        cap.release()
        return max(0, n)
    except Exception:
        return 0


def resolve_clip_file(rel: str) -> Path | None:
    if ".." in rel or rel.startswith("/"):
        return None
    if rel.startswith("mock/"):
        p = MOCK_DIR / rel[len("mock/"):]
        return p if p.is_file() else None
    if rel.startswith("outputs/"):
        sub = rel[len("outputs/"):]
        p = OUT_DIR / sub
        if p.is_file():
            return p
        # Fallback to raw uploaded video when live streaming skipped H.264 re-encoding
        if sub.endswith(".mp4"):
            stem = Path(sub).stem
            for cand in UPLOAD_DIR.glob(f"{stem}.*"):
                if cand.is_file():
                    return cand
    return None


def run_job_streaming(job_id: str, in_mp4: Path, cancel_ev: threading.Event) -> None:
    from ai.evd.pipeline import Pipeline
    from ai.evd.types import FrameResult
    from backend.app.output import ResultWriters
    from backend.app.video_io import VideoReader

    writers = None
    reader = None
    try:
        cfg, detector, type_detector = get_models()
        if cancel_ev.is_set():
            with JOBS_LOCK:
                if job_id in JOBS:
                    JOBS[job_id]["status"] = "cancelled"
            return

        pipeline = Pipeline(cfg, detector, type_detector)
        reader = VideoReader(str(in_mp4), cfg["runtime"]["fallback_fps"])
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        writers = ResultWriters(str(OUT_DIR), job_id)

        fps = 0.0
        last = time.perf_counter()
        for index, t, frame in reader:
            if cancel_ev.is_set():
                with JOBS_LOCK:
                    if job_id in JOBS:
                        JOBS[job_id]["status"] = "cancelled"
                return
            try:
                result = pipeline.process_frame(frame, t, None)
            except Exception:
                traceback.print_exc()
                result = FrameResult(
                    frame=index, t=t, width=frame.shape[1], height=frame.shape[0],
                    devices=dict(pipeline.devices),
                )
            now = time.perf_counter()
            instant = 1.0 / max(now - last, 1e-6)
            fps = instant if fps == 0.0 else 0.9 * fps + 0.1 * instant
            last = now
            result.fps = fps

            dbg_obj = result.to_debug()
            writers.write(result)
            if index % 5 == 0:
                writers.flush()

            with JOBS_LOCK:
                job = JOBS.get(job_id)
                if job is not None:
                    job["frames"].append(dbg_obj)
                    job["done_frames"] = len(job["frames"])

        if writers is not None:
            writers.flush()
        with JOBS_LOCK:
            if job_id in JOBS and not cancel_ev.is_set():
                JOBS[job_id]["status"] = "done"
    except Exception as exc:
        traceback.print_exc()
        with JOBS_LOCK:
            if job_id in JOBS:
                JOBS[job_id]["status"] = "error"
                JOBS[job_id]["error"] = str(exc)
    finally:
        if reader is not None:
            try:
                reader.close()
            except Exception:
                pass
        if writers is not None:
            try:
                writers.close()
            except Exception:
                pass


class Handler(BaseHTTPRequestHandler):
    def add_cors(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Filename, Range")
        self.send_header("Access-Control-Expose-Headers", "Content-Length, Content-Range, Accept-Ranges")

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self.add_cors()
        self.end_headers()

    def send_json(self, code: int, obj: dict) -> None:
        raw = json.dumps(obj, separators=(",", ":")).encode("utf-8")
        self.send_response(code)
        self.add_cors()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def serve_file(self, path: Path) -> None:
        ctype, _ = mimetypes.guess_type(str(path))
        if path.name.endswith(".jsonl"):
            ctype = "application/x-ndjson; charset=utf-8"
        ctype = ctype or "application/octet-stream"
        size = path.stat().st_size
        rng = self.headers.get("Range")
        if rng and rng.startswith("bytes="):
            m = re.match(r"bytes=(\d*)-(\d*)", rng)
            if m:
                start = int(m.group(1)) if m.group(1) else 0
                end = int(m.group(2)) if m.group(2) else size - 1
                end = min(end, size - 1)
                if start <= end:
                    length = end - start + 1
                    self.send_response(206)
                    self.add_cors()
                    self.send_header("Content-Type", ctype)
                    self.send_header("Accept-Ranges", "bytes")
                    self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
                    self.send_header("Content-Length", str(length))
                    self.end_headers()
                    with path.open("rb") as f:
                        f.seek(start)
                        self.wfile.write(f.read(length))
                    return
        self.send_response(200)
        self.add_cors()
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(size))
        self.end_headers()
        with path.open("rb") as f:
            self.wfile.write(f.read())

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        p = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)

        if p in ("/", "/index.html"):
            return self.serve_file(VIEWER_DIR / "index.html")
        if p == "/logo.png" and (VIEWER_DIR / "logo.png").is_file():
            return self.serve_file(VIEWER_DIR / "logo.png")
        if p == "/api/clips":
            clips = []
            if MOCK_DIR.is_dir():
                for mp4 in sorted(MOCK_DIR.glob("*.mp4")):
                    if (MOCK_DIR / f"{mp4.stem}.debug.jsonl").is_file():
                        clips.append({"id": f"mock/{mp4.stem}", "name": mp4.stem, "group": "Mock", "annotated": False})
            if OUT_DIR.is_dir():
                seen = set()
                for dbg in sorted(OUT_DIR.glob("*.debug.jsonl")):
                    stem = dbg.name[: -len(".debug.jsonl")]
                    has_ann = (OUT_DIR / f"{stem}.mp4").is_file()
                    has_raw = any(UPLOAD_DIR.glob(f"{stem}.*")) if UPLOAD_DIR.is_dir() else False
                    if (has_ann or has_raw) and stem not in seen:
                        seen.add(stem)
                        clips.append({
                            "id": f"outputs/{stem}",
                            "name": stem,
                            "group": "Outputs",
                            "annotated": has_ann,
                        })
            return self.send_json(200, {"clips": clips, "can_run_ai": True})

        if p.startswith("/api/job/"):
            job_id = urllib.parse.unquote(p[len("/api/job/"):])
            from_idx = max(0, int((qs.get("from") or ["0"])[0]))
            with JOBS_LOCK:
                job = JOBS.get(job_id)
                if not job:
                    return self.send_json(404, {"error": "Unknown job"})
                frames_slice: List[dict] = job["frames"][from_idx:]
                resp = {
                    "job_id": job["job_id"],
                    "status": job["status"],
                    "total_frames": job["total_frames"],
                    "done_frames": job["done_frames"],
                    "elapsed_s": round(time.time() - job["started_at"], 1),
                    "new_frames": frames_slice,
                    "from": from_idx,
                    "error": job.get("error"),
                }
            return self.send_json(200, resp)

        if p.startswith("/api/clip/"):
            rel = urllib.parse.unquote(p[len("/api/clip/"):])
            target = resolve_clip_file(rel)
            if target is None:
                return self.send_json(404, {"error": f"Clip asset not found: {rel}"})
            return self.serve_file(target)

        self.send_json(404, {"error": "Not found"})

    def do_POST(self) -> None:
        global ACTIVE_CANCEL, ACTIVE_THREAD
        if self.path != "/api/analyze":
            return self.send_json(404, {"error": "Not found"})
        try:
            # Cancel any previous running clip immediately so 100% of CPU/iGPU goes to the new clip
            if ACTIVE_CANCEL is not None:
                ACTIVE_CANCEL.set()
            if ACTIVE_THREAD is not None and ACTIVE_THREAD.is_alive():
                ACTIVE_THREAD.join(timeout=1.5)

            length = int(self.headers.get("Content-Length") or 0)
            raw_name = urllib.parse.unquote(self.headers.get("X-Filename") or "input.mp4")
            safe_stem = re.sub(r"[^A-Za-z0-9_.-]", "_", Path(raw_name).stem) or "clip"
            ext = Path(raw_name).suffix.lower()
            if ext not in (".mp4", ".mov", ".m4v", ".webm", ".avi"):
                ext = ".mp4"
            UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
            OUT_DIR.mkdir(parents=True, exist_ok=True)
            in_mp4 = UPLOAD_DIR / f"{safe_stem}{ext}"
            in_mp4.write_bytes(self.rfile.read(length))

            total_frames = probe_frame_count(in_mp4)
            cancel_ev = threading.Event()
            ACTIVE_CANCEL = cancel_ev

            with JOBS_LOCK:
                JOBS[safe_stem] = {
                    "job_id": safe_stem,
                    "status": "running",
                    "total_frames": total_frames,
                    "done_frames": 0,
                    "frames": [],
                    "started_at": time.time(),
                }
            t = threading.Thread(target=run_job_streaming, args=(safe_stem, in_mp4, cancel_ev), daemon=True)
            ACTIVE_THREAD = t
            t.start()
            return self.send_json(202, {"job_id": safe_stem, "total_frames": total_frames})
        except Exception as e:
            return self.send_json(500, {"error": str(e)})

    def log_message(self, *args) -> None:
        pass


class ReusableHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8780)
    ap.add_argument("--no-open", action="store_true")
    args = ap.parse_args()

    # Warm up OpenVINO models in the background right on server startup
    threading.Thread(target=get_models, daemon=True).start()

    url = f"http://localhost:{args.port}"
    print(f"GlowAI Viewer running at {url}  (Ctrl+C to stop)", flush=True)
    server = ReusableHTTPServer(("127.0.0.1", args.port), Handler)
    if not args.no_open:
        webbrowser.open(url)
    server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
