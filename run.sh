#!/usr/bin/env bash
# Runs emergency vehicle detection on one video:
#
#   ./run.sh <video.mp4> [output_dir]
#
# Writes <clip>.mp4 (annotated, with FPS), <clip>.jsonl and <clip>.debug.jsonl to the output folder.
# Default: the OpenCV + OpenVINO runner. With EVD_DLSTREAMER=1: the DL Streamer pipeline.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
[ $# -ge 1 ] || { echo "usage: ./run.sh <video.mp4> [output_dir]"; exit 2; }
VIDEO="$1"
OUT_DIR="${2:-outputs}"

if [ "${EVD_DLSTREAMER:-0}" = "1" ]; then
  exec bash "$ROOT/backend/dlstreamer/pipeline.sh" "$VIDEO" "$OUT_DIR"
fi

PYTHON="$ROOT/.venv/bin/python"
[ -x "$PYTHON" ] || PYTHON="python3"
exec "$PYTHON" "$ROOT/backend/run_dev.py" "$VIDEO" --out "$OUT_DIR"
