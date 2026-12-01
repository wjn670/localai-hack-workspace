#!/usr/bin/env python3
"""Mark what the detector got right and wrong on one clip; the marks become training data.

    python3 backend/dlstreamer/review.py <clip.mp4> <clip.debug.jsonl> <out.json> [--logic <version>]

Opens a local page (review.html) with the clip and our boxes. "Save" writes <out.json> and ends
the program; "Skip" ends it without writing. With a queue of clips (backend/label.py) the same
page moves on to the next one instead. Opening the same <out.json> again continues from the saved marks. Standard library only.

Each mark carries the vehicle's boxes on every frame, so it stays usable for training even when a
newer version of the logic gives that vehicle another track ID.
Exit code: 0 = saved, 1 = skipped (button or Ctrl+C).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PAGE = Path(__file__).with_name("review.html")


def read_tracks(debug: Path) -> dict:
    """{"times": [t per frame], "tracks": {id: {"alerted": bool, "frames": [[frame index, box, alert, lightbar]]}}}"""
    times, tracks = [], {}
    with debug.open(encoding="utf-8") as lines:
        for index, line in enumerate(lines):
            frame = json.loads(line)
            times.append(frame["t"])
            for alert, group in ((1, frame["vehicles"]), (0, frame["candidates"])):
                for v in group:
                    track = tracks.setdefault(str(v["track_id"]), {"alerted": False, "frames": []})
                    track["alerted"] = track["alerted"] or bool(alert)
                    track["frames"].append([index, v["box_2d"], alert, v.get("lightbar_box_2d")])
    return {"times": times, "tracks": tracks}


def build_record(clip: str, logic: str, data: dict, answer: dict) -> dict:
    """The saved file: the user's marks, each with the boxes and times they refer to."""
    times, marks = data["times"], []
    for mark in answer.get("marks", []):
        track = data["tracks"].get(str(mark.get("track_id")))
        if track:
            mark["frames"] = [{"frame": i, "t": times[i], "box_2d": box, "alert": bool(alert), "lightbar_box_2d": bar}
                              for i, box, alert, bar in track["frames"]]
        marks.append(mark)
    return {"clip": clip, "logic": logic, "note": answer.get("note", ""), "marks": marks}


class Review(ThreadingHTTPServer):
    """`after(saved)` (optional) is called when the user saves or skips a clip. It returns the next
    one as (video, debug, out, logic, title, seed), or None when there is nothing left.
    `seed` (optional): marks the page starts with when <out> does not exist yet, e.g. suggested
    from an earlier round; the user checks them and saves."""

    def __init__(self, video: Path, debug: Path, out: Path, logic: str, title: str = "", seed: list = None,
                 after=None, port: int = 0):
        try:
            super().__init__(("127.0.0.1", port), Handler)  # this computer only; port 0 = any free one
        except OSError:
            super().__init__(("127.0.0.1", 0), Handler)
        self.visited = False
        self.after = after
        self.saved = False
        self.load(video, debug, out, logic, title, seed)

    def load(self, video: Path, debug: Path, out: Path, logic: str, title: str = "", seed: list = None):
        self.video, self.out, self.logic, self.title = video, out, logic, title or video.stem
        self.seed = seed or []
        self.data = read_tracks(debug)

    def page_data(self) -> dict:
        previous = (json.loads(self.out.read_text(encoding="utf-8")) if self.out.exists()
                    else {"marks": self.seed})
        marks = [{k: v for k, v in m.items() if k != "frames"} for m in previous.get("marks", [])]
        return dict(self.data, clip=self.video.stem, title=self.title, note=previous.get("note", ""), marks=marks)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # keep the terminal quiet
        pass

    def _send(self, body: bytes, kind: str):
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")  # the same addresses serve the next clip
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.server.visited = True
        if self.path == "/":
            self._send(PAGE.read_bytes(), "text/html; charset=utf-8")
        elif self.path == "/data":
            self._send(json.dumps(self.server.page_data()).encode(), "application/json")
        elif self.path == "/video":
            self._video()
        else:
            self.send_error(404)

    def _video(self):
        """With byte ranges, which the browser needs to jump around in the video."""
        size = self.server.video.stat().st_size
        start, end = 0, size - 1
        wanted = re.match(r"bytes=(\d+)-(\d*)", self.headers.get("Range", ""))
        if wanted:
            start = int(wanted.group(1))
            end = min(int(wanted.group(2) or end), end)
        if start > end:
            self.send_error(416)
            return
        self.send_response(206 if wanted else 200)
        self.send_header("Content-Type", "video/mp4")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(end - start + 1))
        if wanted:
            self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
        self.end_headers()
        with self.server.video.open("rb") as f:
            f.seek(start)
            left = end - start + 1
            try:
                while left > 0:
                    block = f.read(min(left, 1 << 16))
                    if not block:
                        break
                    self.wfile.write(block)
                    left -= len(block)
            except (BrokenPipeError, ConnectionError):  # the browser jumped elsewhere
                pass

    def do_POST(self):
        # Only our own page may write: another website cannot send this content type unasked.
        if self.path not in ("/save", "/skip") or self.headers.get("Content-Type") != "application/json":
            self.send_error(403)
            return
        answer = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        saved = self.path == "/save"
        if saved:
            record = build_record(self.server.video.stem, self.server.logic, self.server.data, answer)
            self.server.out.parent.mkdir(parents=True, exist_ok=True)
            self.server.out.write_text(json.dumps(record, separators=(",", ":")), encoding="utf-8")
            self.server.saved = True
        following = self.server.after(saved) if self.server.after else None
        if following:
            self.server.load(*following)
        self._send(json.dumps({"next": bool(following)}).encode(), "application/json")
        if not following:
            threading.Thread(target=self.server.shutdown).start()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video", type=Path)
    ap.add_argument("debug", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--logic", default="", help="version of the detection logic that made the debug file")
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--port", type=int, default=0, help="fixed port, so an open tab picks up the next clip")
    args = ap.parse_args()
    for path in (args.video, args.debug):
        if not path.is_file():
            print("review: not found: %s" % path)
            return 1

    server = Review(args.video, args.debug, args.out, args.logic, port=args.port)
    url = "http://127.0.0.1:%d/" % server.server_address[1]
    print("review: %s   (press Save or Skip in the page)" % url, flush=True)
    if not args.no_browser:
        # With a fixed port, a tab left from the last clip reloads by itself: open one only if none does.
        opener = threading.Timer(3.0 if args.port else 0.0, lambda: server.visited or webbrowser.open(url))
        opener.daemon = True
        opener.start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    server.server_close()
    print("review: saved %s" % args.out if server.saved else "review: nothing saved")
    return 0 if server.saved else 1


if __name__ == "__main__":
    sys.exit(main())
