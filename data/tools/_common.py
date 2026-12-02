"""Shared helpers for offline data-preparation tools in data/tools/.

Never imported by the runtime detection pipeline (ai/, backend/).
"""
from __future__ import annotations

import csv
import json
import os
import subprocess
from pathlib import Path
from typing import Dict, Optional, Set

ROOT = Path(__file__).resolve().parents[2]


def load_env(key: str) -> Optional[str]:
    """Read a key from the process environment or the local .env file (never committed)."""
    val = os.environ.get(key)
    if val:
        return val.strip()
    env_path = ROOT / ".env"
    if not env_path.exists():
        return None
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        if k.strip() == key:
            v = v.strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
                v = v[1:-1]
            return v
    return None


def locked_test_clips() -> Set[str]:
    """Clips with split == 'test' in data/labels.csv: never processed by offline data tools."""
    path = ROOT / "data" / "labels.csv"
    if not path.exists():
        return set()
    locked: Set[str] = set()
    with path.open(encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            clip = (row.get("clip") or "").strip()
            split = (row.get("split") or "").strip().lower()
            if clip and split == "test":
                locked.add(clip)
    return locked


def _parse_frac(text: str) -> float:
    if not text or text in ("0/0", "N/A"):
        return 0.0
    if "/" in text:
        num, den = text.split("/", 1)
        den_f = float(den)
        return float(num) / den_f if den_f else 0.0
    return float(text)


def probe_video(path: Path) -> Dict[str, object]:
    """Return fps, frame_count, duration_s, variable_frame_rate using ffprobe."""
    proc = subprocess.run(
        [
            "ffprobe", "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=r_frame_rate,avg_frame_rate,nb_frames,duration",
            "-show_entries", "format=duration",
            "-of", "json", str(path),
        ],
        capture_output=True, text=True, check=True,
    )
    info = json.loads(proc.stdout)
    streams = info.get("streams") or []
    if not streams:
        raise RuntimeError(f"ffprobe found no video stream in {path}")
    st = streams[0]
    r_fps = _parse_frac(str(st.get("r_frame_rate") or ""))
    avg_fps = _parse_frac(str(st.get("avg_frame_rate") or ""))
    fps = avg_fps if avg_fps > 0 else r_fps
    if fps <= 0:
        raise RuntimeError(f"ffprobe could not determine FPS for {path}")

    dur_raw = st.get("duration") or (info.get("format") or {}).get("duration")
    duration_s = float(dur_raw) if dur_raw not in (None, "", "N/A") else 0.0

    nb_raw = st.get("nb_frames")
    if nb_raw not in (None, "", "N/A"):
        frame_count = int(nb_raw)
    else:
        pkt = subprocess.run(
            [
                "ffprobe", "-v", "error", "-select_streams", "v:0",
                "-count_packets", "-show_entries", "stream=nb_read_packets",
                "-of", "csv=p=0", str(path),
            ],
            capture_output=True, text=True,
        )
        pkt_txt = pkt.stdout.strip().rstrip(",")
        if pkt.returncode == 0 and pkt_txt.isdigit():
            frame_count = int(pkt_txt)
        else:
            frame_count = max(1, int(round(duration_s * fps)))

    if duration_s <= 0 and frame_count > 0:
        duration_s = frame_count / fps

    vfr = bool(r_fps > 0 and avg_fps > 0 and abs(r_fps - avg_fps) / max(r_fps, avg_fps) > 0.01)
    return {
        "fps": round(fps, 4),
        "frame_count": frame_count,
        "duration_s": round(duration_s, 4),
        "variable_frame_rate": vfr,
    }
