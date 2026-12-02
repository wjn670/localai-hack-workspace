"""Live view: the annotated frames, while they are processed, in a web browser.

    EVD_LIVE=1 ./run.sh video.mp4      then open http://127.0.0.1:8090/  (demo.sh opens it)

The runner (DL Streamer's gvapython or run_dev) hands every drawn frame to LiveView.push(); a small
HTTP server sends the newest one to the browser as an MJPEG stream. No window from inside the
container (X11 / Wayland), no extra program on the laptop: any browser shows it. Frames are only
copied and encoded while a browser is watching, on a separate thread, so the run is not slowed.
EVD_LIVE_PORT: another port (default 8090).
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Optional

import cv2
import numpy as np

DEFAULT_PORT = 8090
MAX_WIDTH = 1280  # bigger frames are scaled down for the browser (the saved video keeps its size)

PAGE = """<!doctype html>
<html lang="pl"><head><meta charset="utf-8"><title>Pulse · live</title>
<style>
  html, body { margin: 0; height: 100%; background: #0f1012; color: #8d9097;
               font: 16px -apple-system, "Segoe UI", Ubuntu, sans-serif; }
  #wrap { position: fixed; inset: 0; display: flex; align-items: center; justify-content: center; }
  img { max-width: 100vw; max-height: 100vh; display: none; }
  #msg { position: fixed; left: 24px; bottom: 20px; letter-spacing: .04em; }
  #msg b { color: #f3f2ef; font-weight: 600; }
</style></head>
<body><div id="wrap"><img id="v" alt=""></div><div id="msg"><b>Pulse</b> · uruchamianie…</div>
<script>
  const img = document.getElementById('v'), msg = document.getElementById('msg');
  let running = false;
  function connect() { img.src = '/stream?' + Date.now(); }
  img.onload = () => { img.style.display = 'block'; };
  async function poll() {
    try {
      const s = await (await fetch('/status', {cache: 'no-store'})).json();
      if (!running) { running = true; connect(); }
      msg.innerHTML = '<b>Pulse</b> · ' + s.clip + ' · klatka ' + s.frames
        + (s.frames ? '' : ' · ładowanie modeli…') + ' · F = pełny ekran';
    } catch (e) {
      if (running) msg.innerHTML = '<b>Pulse</b> · koniec nagrania · wynik zapisany';
      running = false;
    }
  }
  setInterval(poll, 1000); poll();
  document.addEventListener('keydown', e => {
    if (e.key === 'f' || e.key === 'F') document.fullscreenElement ? document.exitFullscreen()
                                                                   : document.documentElement.requestFullscreen();
  });
</script></body></html>
"""


class LiveView:
    def __init__(self, port: int = DEFAULT_PORT, clip: str = ""):
        self.clip = clip
        self.frames = 0
        self._cond = threading.Condition()
        self._raw: Optional[np.ndarray] = None  # newest drawn frame, waiting to be encoded
        self._jpeg: Optional[bytes] = None
        self._jpeg_id = 0
        self._clients = 0
        view = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):  # no line per request in the run's log
                pass

            def do_GET(self):
                path = self.path.split("?")[0]
                if path == "/":
                    self._send(200, "text/html; charset=utf-8", PAGE.encode("utf-8"))
                elif path == "/status":
                    self._send(200, "application/json", json.dumps({"clip": view.clip, "frames": view.frames, "watching": view._clients}).encode())
                elif path == "/stream":
                    view._stream(self)
                else:
                    self._send(404, "text/plain", b"not found")

            def _send(self, code, kind, body):
                self.send_response(code)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

        self._server = ThreadingHTTPServer(("0.0.0.0", port), Handler)  # 0.0.0.0: reachable through docker -p
        self._server.daemon_threads = True
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        threading.Thread(target=self._encode_loop, daemon=True).start()

    @classmethod
    def from_env(cls, clip: str = "") -> Optional["LiveView"]:
        """A live view when EVD_LIVE=1, else None. Never stops a run: a busy port only prints why."""
        if os.environ.get("EVD_LIVE", "0") != "1":
            return None
        port = int(os.environ.get("EVD_LIVE_PORT") or DEFAULT_PORT)
        try:
            view = cls(port, clip)
        except OSError as exc:
            print("live view: cannot use port %d (%s), running without it" % (port, exc), file=sys.stderr)
            return None
        print("live view: http://127.0.0.1:%d/" % port, file=sys.stderr)
        return view

    def push(self, frame_bgr: np.ndarray) -> None:
        """Called with every drawn frame. Copies it only while someone is watching."""
        self.frames += 1
        if self._clients == 0:
            return
        with self._cond:
            self._raw = frame_bgr.copy()
            self._cond.notify_all()

    def _encode_loop(self) -> None:
        while True:
            with self._cond:
                self._cond.wait_for(lambda: self._raw is not None)
                frame, self._raw = self._raw, None
            if frame.shape[1] > MAX_WIDTH:
                frame = cv2.resize(frame, (MAX_WIDTH, int(frame.shape[0] * MAX_WIDTH / frame.shape[1])),
                                   interpolation=cv2.INTER_AREA)
            ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
            if ok:
                with self._cond:
                    self._jpeg, self._jpeg_id = buf.tobytes(), self._jpeg_id + 1
                    self._cond.notify_all()

    def _stream(self, handler: BaseHTTPRequestHandler) -> None:
        handler.send_response(200)
        handler.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
        handler.send_header("Cache-Control", "no-store")
        handler.end_headers()
        with self._cond:
            self._clients += 1
        last = -1
        try:
            while True:
                with self._cond:
                    self._cond.wait_for(lambda: self._jpeg_id != last, timeout=1.0)
                    if self._jpeg_id == last or self._jpeg is None:
                        continue
                    jpeg, last = self._jpeg, self._jpeg_id
                handler.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n" % len(jpeg))
                handler.wfile.write(jpeg)
                handler.wfile.write(b"\r\n")
                handler.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass  # the browser tab was closed
        finally:
            with self._cond:
                self._clients -= 1

    def close(self) -> None:
        self._server.shutdown()


if __name__ == "__main__":  # quick look without a video: python -m backend.app.live
    os.environ["EVD_LIVE"] = "1"
    view = LiveView.from_env("test pattern")
    i = 0
    while True:
        img = np.zeros((720, 1280, 3), np.uint8)
        cv2.putText(img, "frame %d" % i, (60, 380), cv2.FONT_HERSHEY_SIMPLEX, 3, (255, 255, 255), 6)
        view.push(img)
        i += 1
        time.sleep(1 / 30)
