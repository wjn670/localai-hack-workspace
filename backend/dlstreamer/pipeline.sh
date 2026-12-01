#!/usr/bin/env bash
# DL Streamer pipeline: decode -> gvadetect (OpenVINO) -> our logic (gvapython) -> H.264 MP4.
#
#   bash backend/dlstreamer/pipeline.sh <video.mp4> [output_dir]
#   EVD_DEVICE=NPU bash backend/dlstreamer/pipeline.sh <video.mp4>
#
# Runs inside the DL Streamer container (backend/dlstreamer/docker.sh).
# Frames reach gvapython in system memory (format=BGR) because our flash analysis reads
# pixels on the CPU. Keep that when optimising decode.
set -euo pipefail

IN="${1:?usage: pipeline.sh <video.mp4> [output_dir]}"
OUT_DIR="${2:-outputs}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
DEVICE="${EVD_DEVICE:-GPU}"
MODEL="${EVD_MODEL:-$ROOT/ai/models/yolo11n_openvino_model/yolo11n.xml}"
CLIP="$(basename "${IN%.*}")"

mkdir -p "$OUT_DIR"
if [ "$(realpath -m "$OUT_DIR/$CLIP.mp4")" = "$(realpath -m "$IN")" ]; then
  echo "The output video would overwrite the input. Choose another output folder." >&2
  exit 2
fi
export PYTHONPATH="$ROOT:${PYTHONPATH:-}"

if gst-inspect-1.0 vah264enc >/dev/null 2>&1; then
  ENCODER="vah264enc"
else
  ENCODER="x264enc speed-preset=veryfast"
fi

gst-launch-1.0 -e \
  filesrc location="$IN" ! decodebin3 ! videoconvert ! video/x-raw,format=BGR ! \
  gvadetect model="$MODEL" device="$DEVICE" threshold=0.25 ! queue ! \
  gvapython module="$ROOT/backend/dlstreamer/gva_evd.py" class=EvdBridge \
    kwarg="{\"out_dir\": \"$OUT_DIR\", \"clip\": \"$CLIP\", \"detector_device\": \"$DEVICE\"}" ! \
  gvafpscounter ! videoconvert ! $ENCODER ! h264parse ! mp4mux ! \
  filesink location="$OUT_DIR/$CLIP.mp4"

echo "outputs: $OUT_DIR/$CLIP.mp4, $OUT_DIR/$CLIP.jsonl, $OUT_DIR/$CLIP.debug.jsonl"
