"""Video input and output for the OpenCV runner.

Reading: frames with their real timestamps (the jury video's FPS is unknown).
Writing: H.264 MP4, because browsers cannot play OpenCV's default `mp4v` codec.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from typing import Iterator, Optional, Tuple

import cv2
import numpy as np


class VideoReader:
    def __init__(self, path: str, fallback_fps: float = 30.0):
        self.cap = cv2.VideoCapture(path)
        if not self.cap.isOpened():
            raise IOError("Cannot open video: %s" % path)
        fps = self.cap.get(cv2.CAP_PROP_FPS)
        self.fps = float(fps) if fps and 1.0 <= fps <= 240.0 else fallback_fps
        self.width = int(self.cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        self.height = int(self.cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        self.frame_count = int(self.cap.get(cv2.CAP_PROP_FRAME_COUNT))

    def __iter__(self) -> Iterator[Tuple[int, float, np.ndarray]]:
        """Yields (frame index, timestamp in seconds, BGR frame)."""
        index, last_t = 0, -1.0
        while True:
            ok, frame = self.cap.read()
            if not ok or frame is None:
                break
            t = self.cap.get(cv2.CAP_PROP_POS_MSEC) / 1000.0
            if not (t > last_t):  # container without usable timestamps
                t = index / self.fps if index / self.fps > last_t else last_t + 1.0 / self.fps
            last_t = t
            yield index, t, frame
            index += 1

    def close(self) -> None:
        self.cap.release()


def find_ffmpeg() -> Optional[str]:
    path = os.environ.get("EVD_FFMPEG") or shutil.which("ffmpeg")
    if path:
        return path
    try:  # optional: `pip install imageio-ffmpeg` brings its own ffmpeg binary
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


class H264Writer:
    """Pipes frames to ffmpeg (libx264). Falls back to OpenCV when ffmpeg is missing."""

    def __init__(self, path: str, width: int, height: int, fps: float):
        self.path, self.width, self.height = path, width, height
        self._proc = None
        self._cv = None
        self.codec = "h264"
        ffmpeg = find_ffmpeg()
        if ffmpeg:
            cmd = [ffmpeg, "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgr24",
                   "-s", "%dx%d" % (width, height), "-r", "%.6f" % fps, "-i", "-", "-an",
                   "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                   "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2", "-pix_fmt", "yuv420p",
                   "-movflags", "+faststart", path]
            self._proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
            return
        for fourcc in ("avc1", "mp4v"):
            writer = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*fourcc), fps, (width, height))
            if writer.isOpened():
                self._cv, self.codec = writer, fourcc
                break
        if self._cv is None:
            raise IOError("Cannot create the output video: %s" % path)
        if self.codec != "avc1":
            print("[video] ffmpeg not found: output is %s, which browsers cannot play. "
                  "Install ffmpeg or `pip install imageio-ffmpeg`." % self.codec, file=sys.stderr)

    def write(self, frame: np.ndarray) -> None:
        if frame.shape[1] != self.width or frame.shape[0] != self.height:
            frame = cv2.resize(frame, (self.width, self.height))
        if self._proc is not None:
            try:
                self._proc.stdin.write(np.ascontiguousarray(frame).tobytes())
            except BrokenPipeError:
                raise IOError("ffmpeg stopped: %s" % self._proc.stderr.read().decode(errors="replace"))
        else:
            self._cv.write(frame)

    def close(self) -> None:
        if self._proc is not None:
            self._proc.stdin.close()
            err = self._proc.stderr.read().decode(errors="replace")
            if self._proc.wait() != 0:
                raise IOError("ffmpeg failed: %s" % err)
            self._proc = None
        if self._cv is not None:
            self._cv.release()
            self._cv = None
