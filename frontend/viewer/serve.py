#!/usr/bin/env python3
"""Local bridge server for the GlowAI Viewer (`frontend/viewer/index.html`).

    python3 frontend/viewer/serve.py          # opens http://localhost:8780

Features:
  - Serves `frontend/viewer/` with HTTP Range support & CORS (works even if index.html is opened via file://).
  - Lists ready clips from `frontend/mock/` and `outputs/` (`GET /api/clips`).
  - Runs `backend/run_dev.py` locally as a background job on any dropped/selected MP4 (`POST /api/analyze`)
    and streams live frame progress via `GET /api/job/<job_id>`.
"""
from __future__ import annotations

import argparse
import json
import mimetypes
import re
import subprocess
import sys
import threading
import time
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Dict

ROOT = Path(__file__).resolve().parents[2]
VIEWER_DIR = Path(__file__).resolve().parent
MOCK_DIR = ROOT / "frontend" / "mock"
OUT_DIR = ROOT / "outputs"
UPLOAD_DIR = OUT_DIR / "_uploads"

JOBS_LOCK = threading.Lock()
JOBS: Dict[str, dict] = {}


def find_python() -> str:
    venv_py = ROOT / ".venv" / "bin" / "python"
    return str(venv_py) if venv_py.is_file() else sys.executable


def probe_frame_count(py_exe: str, mp4_path: Path) -> int:
    try:
        out = subprocess.check_output(
            [py_exe, "-c", "import cv2,sys;c=cv2.VideoCapture(sys.argv[1]);print(int(c.get(cv2.CAP_PROP_FRAME_COUNT) or 0))", str(mp4_path)],
            cwd=ROOT,
            timeout=10,
        ).decode().strip()
        return max(0, int(out))
    except Exception:
        return 0


def resolve_clip_file(rel: str) -> Path | None:
    if ".." in rel or rel.startswith("/"):
        return None
    if rel.startswith("mock/"):
        p = MOCK_DIR / rel[len("mock/"):]
    elif rel.startswith("outputs/"):
        p = OUT_DIR / rel[len("outputs/"):]
    else:
        return None
    return p if p.is_file() else None


def run_job(job_id: str, in_mp4: Path, total_frames: int) -> None:
    py_exe = find_python()
    dbg_path = OUT_DIR / f"{job_id}.debug.jsonl"
    spec_path = OUT_DIR / f"{job_id}.jsonl"
    out_mp4 = OUT_DIR / f"{job_id}.mp4"
    for stale in (dbg_path, spec_path, out_mp4):
        if stale.is_file():
            try:
                stale.unlink()
            except OSError:
                pass

    runner_code = (
        "import sys; sys.path.insert(0, '.'); "
        "from backend.app.output import ResultWriters; "
        "_w = ResultWriters.write; "
        "ResultWriters.write = lambda s, r: (_w(s, r), s.flush()); "
        "from backend.run_dev import main; raise SystemExit(main())"
    )
    cmd = [py_exe, "-u", "-c", runner_code, str(in_mp4), "--out", str(OUT_DIR)]
    if sys.platform == "darwin" and (ROOT / "config" / "mac.yaml").is_file():
        cmd += ["--config", str(ROOT / "config" / "mac.yaml")]

    proc = subprocess.Popen(cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    with JOBS_LOCK:
        JOBS[job_id]["pid"] = proc.pid

    out_log, _ = proc.communicate()
    with JOBS_LOCK:
        if proc.returncode == 0 and dbg_path.is_file() and out_mp4.is_file():
            JOBS[job_id]["status"] = "done"
            JOBS[job_id]["log"] = out_log[-600:]
        else:
            JOBS[job_id]["status"] = "error"
            JOBS[job_id]["error"] = (out_log or "run_dev.py failed")[-500:]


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
        raw = json.dumps(obj).encode("utf-8")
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
        if p in ("/", "/index.html"):
            return self.serve_file(VIEWER_DIR / "index.html")
        if p == "/logo.png" and (VIEWER_DIR / "logo.png").is_file():
            return self.serve_file(VIEWER_DIR / "logo.png")
        if p == "/api/clips":
            clips = []
            if MOCK_DIR.is_dir():
                for mp4 in sorted(MOCK_DIR.glob("*.mp4")):
                    if (MOCK_DIR / f"{mp4.stem}.debug.jsonl").is_file():
                        clips.append({"id": f"mock/{mp4.stem}", "name": mp4.stem, "group": "Mock"})
            if OUT_DIR.is_dir():
                for mp4 in sorted(OUT_DIR.glob("*.mp4")):
                    if (OUT_DIR / f"{mp4.stem}.debug.jsonl").is_file():
                        clips.append({"id": f"outputs/{mp4.stem}", "name": mp4.stem, "group": "Outputs"})
            return self.send_json(200, {"clips": clips, "can_run_ai": (ROOT / "backend" / "run_dev.py").is_file()})
        if p.startswith("/api/job/"):
            job_id = urllib.parse.unquote(p[len("/api/job/"):])
            with JOBS_LOCK:
                job = dict(JOBS.get(job_id) or {})
            if not job:
                return self.send_json(404, {"error": "Unknown job"})
            dbg_path = OUT_DIR / f"{job_id}.debug.jsonl"
            done_frames = 0
            if dbg_path.is_file():
                try:
                    with dbg_path.open("rb") as f:
                        done_frames = sum(1 for _ in f)
                except OSError:
                    pass
            job["done_frames"] = done_frames
            job["elapsed_s"] = round(time.time() - job.get("started_at", time.time()), 1)
            job["clip_id"] = f"outputs/{job_id}"
            return self.send_json(200, job)
        if p.startswith("/api/clip/"):
            rel = urllib.parse.unquote(p[len("/api/clip/"):])
            target = resolve_clip_file(rel)
            if target is None:
                return self.send_json(404, {"error": f"Clip asset not found: {rel}"})
            return self.serve_file(target)
        self.send_json(404, {"error": "Not found"})

    def do_POST(self) -> None:
        if self.path != "/api/analyze":
            return self.send_json(404, {"error": "Not found"})
        try:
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

            py_exe = find_python()
            total_frames = probe_frame_count(py_exe, in_mp4)
            with JOBS_LOCK:
                JOBS[safe_stem] = {
                    "job_id": safe_stem,
                    "status": "running",
                    "total_frames": total_frames,
                    "done_frames": 0,
                    "started_at": time.time(),
                }
            t = threading.Thread(target=run_job, args=(safe_stem, in_mp4, total_frames), daemon=True)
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
    url = f"http://localhost:{args.port}"
    print(f"GlowAI Viewer running at {url}  (Ctrl+C to stop)", flush=True)
    server = ReusableHTTPServer(("127.0.0.1", args.port), Handler)
    if not args.no_open:
        webbrowser.open(url)
    server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
