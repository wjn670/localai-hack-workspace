#!/usr/bin/env bash
# DL Streamer pipeline: decode -> gvadetect (OpenVINO) -> our logic (gvapython) -> H.264 MP4.
#
#   bash backend/dlstreamer/pipeline.sh <video.mp4> [output_dir]
#   EVD_DEVICE=NPU bash backend/dlstreamer/pipeline.sh <video.mp4>
#   EVD_LIVE=1 bash backend/dlstreamer/pipeline.sh <video.mp4>   # + a window with the annotated video
#                                                                 #   while it is processed (needs a screen)
#
# Runs inside the DL Streamer container (backend/dlstreamer/docker.sh).
# Frames reach gvapython in system memory (format=BGR) because our flash analysis reads
# pixels on the CPU. Keep that when optimising decode.
set -euo pipefail

IN="${1:?usage: pipeline.sh <video.mp4> [output_dir]}"
OUT_DIR="${2:-outputs}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
DEVICE="${EVD_DEVICE:-GPU}"
export PYTHONPATH="$ROOT:${PYTHONPATH:-}"
# The detector from config (the one every measurement used: 960 px INT8 finds ~2x more far
# vehicles), unless EVD_MODEL names another; the 640 px model if that file is missing.
MODEL="${EVD_MODEL:-$ROOT/$(python3 -c 'import os; from ai.evd.config import load_config
print(load_config(os.environ.get("EVD_CONFIG") or None)["detector"]["model"])')}"
[ -f "$MODEL" ] || MODEL="$ROOT/ai/models/yolo11n_openvino_model/yolo11n.xml"
echo "detector: ${MODEL#"$ROOT"/}"
CLIP="$(basename "${IN%.*}")"

mkdir -p "$OUT_DIR"
if [ "$(realpath -m "$OUT_DIR/$CLIP.mp4")" = "$(realpath -m "$IN")" ]; then
  echo "The output video would overwrite the input. Choose another output folder." >&2
  exit 2
fi

if gst-inspect-1.0 vah264enc >/dev/null 2>&1; then
  ENCODER="vah264enc"
else
  ENCODER="x264enc speed-preset=veryfast"
fi

# Compiled models stay in outputs/ov_cache/: only the first run on this laptop compiles YOLO for
# the GPU / NPU (the CLIP side does the same in ai/evd/detector.py: model_cache).
CACHE=""
if [ "${EVD_OV_CACHE:-}" != 0 ] && gst-inspect-1.0 gvadetect 2>/dev/null | grep "ie-config" >/dev/null; then
  CACHE_DIR="${EVD_OV_CACHE:-$ROOT/outputs/ov_cache}"
  # (no spaces allowed in a gst-launch property: in the container the path is /work/outputs/ov_cache)
  [[ "$CACHE_DIR" != *" "* ]] && mkdir -p "$CACHE_DIR" 2>/dev/null && CACHE="ie-config=CACHE_DIR=$CACHE_DIR"
fi

# Live view: the annotated frames also go to a window as soon as they are done, so nobody waits for
# the whole video. A leaky queue: the window never slows the processing down. sync=false: frames
# show at processing speed, so the FPS on screen stays the real one.
LIVE=""
if [ "${EVD_LIVE:-0}" = 1 ]; then
  SINK=""
  for s in xvimagesink ximagesink glimagesink autovideosink; do
    if gst-inspect-1.0 "$s" >/dev/null 2>&1 \
       && timeout 10 gst-launch-1.0 -q videotestsrc num-buffers=1 ! videoconvert ! "$s" >/dev/null 2>&1; then
      SINK="$s"; break
    fi
  done
  if [ -n "$SINK" ]; then
    echo "live view: $SINK"
    LIVE="t. ! queue leaky=downstream max-size-buffers=2 ! videoconvert ! $SINK sync=false"
  else
    echo "live view: no window possible here (no screen in the container?): the video is saved as usual" >&2
  fi
fi

# GStreamer's own messages go to a log file; the terminal gets a one-line summary.
LOG="$OUT_DIR/$CLIP.gst.log"
START=$(date +%s.%N)
STATUS=0
# Show that it is working: the frames written so far, every few seconds.
rm -f "$OUT_DIR/$CLIP.jsonl"
echo "processing $CLIP ..."
(while sleep 3; do
  [ -f "$OUT_DIR/$CLIP.jsonl" ] && echo "  $(wc -l < "$OUT_DIR/$CLIP.jsonl") frames done"
done) &
PROGRESS=$!
run() {  # run [live branch]: the whole pipeline once
  gst-launch-1.0 -e \
    filesrc location="$IN" ! decodebin3 ! videoconvert ! video/x-raw,format=BGR ! \
    gvadetect model="$MODEL" device="$DEVICE" threshold=0.25 $CACHE ! queue ! \
    gvapython module="$ROOT/backend/dlstreamer/gva_evd.py" class=EvdBridge \
      kwarg="{\"out_dir\": \"$OUT_DIR\", \"clip\": \"$CLIP\", \"detector_device\": \"$DEVICE\"}" ! \
    tee name=t ! queue ! videoconvert ! $ENCODER ! h264parse ! mp4mux ! \
    filesink location="$OUT_DIR/$CLIP.mp4" $1 >"$LOG" 2>&1
}
run "$LIVE" || STATUS=$?
if [ "$STATUS" -ne 0 ] && [ -n "$LIVE" ] && ! grep -qi "window was closed" "$LOG"; then
  # The window itself broke the run: once more without it, rather than falling back to the OpenCV runner.
  echo "live view failed (see $LOG): running again without the window"
  cp "$LOG" "$LOG.live"
  LIVE=""; STATUS=0
  run "" || STATUS=$?
fi
END=$(date +%s.%N)
kill "$PROGRESS" 2>/dev/null || true
FRAMES=$(wc -l < "$OUT_DIR/$CLIP.jsonl" 2>/dev/null || echo 0)

grep -h "^gva_evd:" "$LOG" || true
awk -v f="$FRAMES" -v a="$START" -v b="$END" -v d="$DEVICE" 'BEGIN {
  s = b - a; printf "DL Streamer: %d frames in %.1f s = %.1f FPS (detector on %s, start-up included)\n", f, s, f / (s > 0 ? s : 1), d }'
if [ "$STATUS" -ne 0 ] && [ -n "$LIVE" ] && grep -qi "window was closed" "$LOG"; then
  echo "stopped: the live window was closed (the saved video may be cut short)"
  STATUS=0
fi
if [ "$STATUS" -ne 0 ]; then
  echo "GStreamer stopped with an error (full log: $LOG):" >&2
  tail -n 25 "$LOG" >&2
  exit "$STATUS"
fi
echo "outputs: $OUT_DIR/$CLIP.mp4, $OUT_DIR/$CLIP.jsonl, $OUT_DIR/$CLIP.debug.jsonl (log: $LOG)"
