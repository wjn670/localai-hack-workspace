#!/usr/bin/env python3
"""Local server for the scorer app: pulls labels from git and outputs from the Nextcloud share.

    python3 eval/app/serve.py            # then open http://localhost:8765

Labels:  `git fetch`, then data/labels.json from origin/pitch (fallback origin/main, then local file).
Outputs: <clip>.jsonl / <clip>.debug.jsonl from the public Nextcloud share (folder /outputs).
Stdlib only. Nothing is uploaded anywhere.
"""
import argparse
import json
import re
import ssl
import subprocess
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP = Path(__file__).resolve().parent / "index.html"
def _share() -> tuple:
    """Team share from EVD_CLIPS_SHARE (environment or .env, never in git): WebDAV root and token."""
    import os
    link = os.environ.get("EVD_CLIPS_SHARE", "")
    env = Path(__file__).resolve().parents[2] / ".env"
    if not link and env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if line.startswith("EVD_CLIPS_SHARE="):
                link = line.split("=", 1)[1].strip()
    if "/s/" not in link:
        raise SystemExit("Set EVD_CLIPS_SHARE=https://<host>/s/<token> in .env")
    base, token = link.split("/s/", 1)
    return base + "/public.php/webdav/", token.split("/")[0].split("?")[0].split("#")[0]


DAV, TOKEN = _share()
UA = {"User-Agent": "Mozilla/5.0"}
AUTH = "Basic " + __import__("base64").b64encode(f"{TOKEN}:".encode()).decode()
try:
    import certifi
    CTX = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    CTX = ssl.create_default_context()


def dav(path, method="GET", headers=None):
    req = urllib.request.Request(DAV + path, method=method,
                                 headers={**UA, "Authorization": AUTH, **(headers or {})})
    return urllib.request.urlopen(req, timeout=120, context=CTX)


def get_labels():
    subprocess.run(["git", "fetch", "origin"], cwd=ROOT, capture_output=True)
    for ref in ("origin/pitch", "origin/main"):
        r = subprocess.run(["git", "show", f"{ref}:data/labels.json"], cwd=ROOT, capture_output=True)
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout, ref
    p = ROOT / "data" / "labels.json"
    if p.is_file():
        return p.read_bytes(), "local"
    return None, None


def list_outputs():
    body = dav("outputs/", "PROPFIND", {"Depth": "1"}).read().decode()
    return sorted(m for m in re.findall(r"/webdav/outputs/([^<]+\.jsonl)<", body))


class H(BaseHTTPRequestHandler):
    def send(self, code, data, ctype="application/json", extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        try:
            if self.path in ("/", "/index.html"):
                self.send(200, APP.read_bytes(), "text/html; charset=utf-8")
            elif self.path == "/api/labels":
                data, src = get_labels()
                if data is None:
                    self.send(404, b'{"error":"data/labels.json not found on origin/pitch, origin/main or locally"}')
                else:
                    self.send(200, data, extra={"X-Source": src})
            elif self.path == "/api/outputs":
                self.send(200, json.dumps(list_outputs()).encode())
            elif self.path.startswith("/api/out/"):
                name = self.path[len("/api/out/"):]
                if not re.fullmatch(r"[\w.\-]+\.jsonl", name):
                    return self.send(400, b'{"error":"bad name"}')
                self.send(200, dav("outputs/" + name).read(), "application/x-ndjson")
            else:
                self.send(404, b"{}")
        except Exception as e:  # report to the UI instead of a stack trace
            self.send(502, json.dumps({"error": str(e)}).encode())

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    port = ap.parse_args().port
    print(f"Scorer: http://localhost:{port}  (Ctrl+C to stop)")
    server = ThreadingHTTPServer(("127.0.0.1", port), H)
    __import__("webbrowser").open(f"http://localhost:{port}")
    server.serve_forever()
