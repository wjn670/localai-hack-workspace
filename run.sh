#!/usr/bin/env bash
# Runs emergency vehicle detection on one video, on the Intel laptop:
#
#   ./run.sh <video.mp4> [output_dir]
#
# Writes <clip>.mp4 (annotated H.264), <clip>.jsonl (spec) and <clip>.debug.jsonl to output_dir
# (default: outputs/). The video and the output folder can be anywhere.
#
# Default: the DL Streamer pipeline (OpenVINO on iGPU) in our container. If it cannot run, the
# OpenCV + OpenVINO runner takes over, so there is always a result.
#   EVD_RUNNER=opencv ./run.sh <video>   only the OpenCV runner
#   EVD_DEVICE=NPU ./run.sh <video>      detector on CPU, GPU (default) or NPU
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
[ $# -ge 1 ] || { echo "usage: ./run.sh <video.mp4> [output_dir]"; exit 2; }
VIDEO="$(realpath -e "$1" 2>/dev/null)" || { echo "No such video: $1" >&2; exit 2; }
OUT_DIR="$(realpath -m "${2:-$ROOT/outputs}")"
CLIP="$(basename "${VIDEO%.*}")"
mkdir -p "$OUT_DIR"

# The container sees the video's folder as /input and the output folder as /output.
in_container() {
  EVD_INPUT_DIR="$(dirname "$VIDEO")" EVD_OUTPUT_DIR="$OUT_DIR" \
    bash "$ROOT/backend/dlstreamer/docker.sh" "$@"
}

dlstreamer() {
  in_container bash backend/dlstreamer/pipeline.sh "/input/$(basename "$VIDEO")" /output
}

opencv() {
  if command -v docker >/dev/null 2>&1; then
    in_container python3 backend/run_dev.py "/input/$(basename "$VIDEO")" --out /output
  else
    local python="$ROOT/.venv/bin/python"
    [ -x "$python" ] || python="python3"
    "$python" "$ROOT/backend/run_dev.py" "$VIDEO" --out "$OUT_DIR"
  fi
}

if [ "${EVD_RUNNER:-dlstreamer}" = "opencv" ]; then
  opencv
  exit
fi

if dlstreamer && [ -s "$OUT_DIR/$CLIP.jsonl" ]; then
  exit 0
fi
echo "DL Streamer did not finish: running the OpenCV runner instead, so there is a result." >&2
opencv
