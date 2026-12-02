#!/usr/bin/env python3
"""Local bridge server for the GlowAI Viewer (`frontend/viewer/index.html`).

    python3 frontend/viewer/serve.py          # opens http://localhost:8780

Features:
  - Serves `frontend/viewer/` with HTTP Range support for smooth MP4 frame-stepping in Safari/Chrome.
  - Lists ready clips from `frontend/mock/` and `outputs/` (`GET /api/clips`).
  - Runs `backend/run_dev.py` locally on an uploaded/dropped MP4 (`POST /api/analyze`) and returns
    the annotated H.264 MP4 + `.debug.jsonl` straight to the UI.
"""
from __future__ import annotations

import argparse
import json
import mimetypes
import re
import subprocess
import sys
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
VIEWER_DIR = Path(__file__).resolve().parent
MOCK_DIR = ROOT / "frontend" / "mock"
OUT_DIR = ROOT / "outputs"
UPLOAD_DIR = OUT_DIR / "_uploads"


def find_python() -> str:
    venv_py = ROOT / ".venv" / "bin" / "python"
    return str(venv_py) if venv_py.is_file() else sys.executable


def resolve_clip_file(rel: str) -> Path | None:
    # rel looks like `mock/mock_active.mp4` or `outputs/day_uk.debug.jsonl`
    if ".." in rel or rel.startswith("/"):
        return None
    if rel.startswith("mock/"):
        p = MOCK_DIR / rel[len("mock/"):]
    elif rel.startswith("outputs/"):
        p = OUT_DIR / rel[len("outputs/"):]
    else:
        return None
    return p if p.is_file() else None


class Handler(BaseHTTPRequestHandler):
    def send_json(self, code: int, obj: dict) -> None:
        raw = json.dumps(obj).encode("utf-8")
        self.send_response(code)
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
            UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
            OUT_DIR.mkdir(parents=True, exist_ok=True)
            in_mp4 = UPLOAD_DIR / f"{safe_stem}.mp4"
            in_mp4.write_bytes(self.rfile.read(length))

            cmd = [find_python(), str(ROOT / "backend" / "run_dev.py"), str(in_mp4), "--out", str(OUT_DIR)]
            proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
            if proc.returncode != 0:
                return self.send_json(500, {"error": (proc.stderr or proc.stdout or "run_dev.py failed")[-400:]})
            return self.send_json(200, {"clip_id": f"outputs/{safe_stem}"})
        except Exception as e:
            return self.send_json(500, {"error": str(e)})

    def log_message(self, *args) -> None:
        pass


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8780)
    ap.add_argument("--no-open", action="store_true")
    args = ap.parse_args()
    url = f"http://localhost:{args.port}"
    print(f"GlowAI Viewer running at {url}  (Ctrl+C to stop)")
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    if not args.no_open:
        webbrowser.open(url)
    server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
