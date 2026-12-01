#!/usr/bin/env bash
# Runs one clip through both runners (OpenCV and DL Streamer) and compares their JSONL.
# The clip must be inside the repo folder.
#
#   bash backend/dlstreamer/docker.sh bash backend/dlstreamer/compare.sh clips/<name>.mp4
set -euo pipefail

IN="${1:?usage: compare.sh <video.mp4>}"
DEVICE="${EVD_DEVICE:-GPU}"
CLIP="$(basename "${IN%.*}")"

echo "== OpenCV runner =="
python3 backend/run_dev.py "$IN" --out outputs/dev --device "$DEVICE" --no-video
echo "== DL Streamer pipeline =="
EVD_DEVICE="$DEVICE" bash backend/dlstreamer/pipeline.sh "$IN" outputs/gst
echo "== compare =="
python3 backend/dlstreamer/compare.py "outputs/dev/$CLIP.jsonl" "outputs/gst/$CLIP.jsonl"
