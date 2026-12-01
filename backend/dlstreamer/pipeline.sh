#!/usr/bin/env bash
# DL Streamer pipeline: decode -> gvadetect (OpenVINO) -> our logic (gvapython) -> H.264 MP4.
#
#   bash backend/dlstreamer/pipeline.sh <video.mp4> [output_dir]
#   EVD_DEVICE=NPU bash backend/dlstreamer/pipeline.sh <video.mp4>
#
# DRAFT. Written on a Mac, where DL Streamer cannot run. B verifies it on the Intel laptop
# (PLAN.md task 1.3) and compares its JSONL with `python backend/run_dev.py` on the same clip.
# To check on the laptop:
#   - gst-inspect-1.0 gvadetect gvapython gvafpscounter vah264enc
#   - gvadetect must accept the YOLO11 model. ai/tools/export_model.py writes the
#     model_type DL Streamer expects into the model; if gvadetect still refuses it, use
#     DL Streamer's own samples/download_public_models.sh for yolo11n.
#   - Frames reach gvapython in system memory (format=BGR) because our flash analysis reads
#     pixels on the CPU. Keep that when optimising decode (vah264dec is fine before videoconvert).
set -euo pipefail

IN="${1:?usage: pipeline.sh <video.mp4> [output_dir]}"
OUT_DIR="${2:-outputs}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
DEVICE="${EVD_DEVICE:-GPU}"
MODEL="${EVD_MODEL:-$ROOT/ai/models/yolo11n_openvino_model/yolo11n.xml}"
CLIP="$(basename "${IN%.*}")"

mkdir -p "$OUT_DIR"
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
