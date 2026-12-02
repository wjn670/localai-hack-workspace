#!/usr/bin/env bash
# Runs a command inside our DL Streamer container, with the GPU, the NPU and this repo (as /work).
#
#   bash backend/dlstreamer/docker.sh gst-inspect-1.0 gvadetect
#
# EVD_INPUT_DIR / EVD_OUTPUT_DIR (optional, absolute): extra folders seen as /input (read-only)
# and /output, for videos outside the repo (run.sh uses them).
# EVD_LIVE=1 with a screen: the container may open windows on it (the live view in pipeline.sh).
# EVD_DEVICE, EVD_OVERLAY, EVD_CONFIG are handed over with their values written out: `-e NAME`
# alone reads them from docker's own environment, which `sudo docker` empties.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
DOCKER="docker"
$DOCKER info >/dev/null 2>&1 || DOCKER="sudo docker"

# Live view: let the container (same user id as us) draw on our X / XWayland screen.
SCREEN=()
if [ "${EVD_LIVE:-0}" = 1 ] && [ -n "${DISPLAY:-}" ] && [ -d /tmp/.X11-unix ]; then
  command -v xhost >/dev/null 2>&1 && xhost "+SI:localuser:$(id -un)" >/dev/null 2>&1 || true
  SCREEN=(-e "DISPLAY=$DISPLAY" -v /tmp/.X11-unix:/tmp/.X11-unix:ro)
  if [ -n "${XAUTHORITY:-}" ] && [ -f "$XAUTHORITY" ]; then
    SCREEN+=(-v "$XAUTHORITY:/tmp/.Xauthority:ro" -e XAUTHORITY=/tmp/.Xauthority)
  fi
fi

exec $DOCKER run --rm \
  --device /dev/dri --device /dev/accel \
  --group-add "$(stat -c %g /dev/dri/renderD128)" \
  --group-add "$(stat -c %g /dev/accel/accel0)" \
  --user "$(id -u):$(id -g)" -e HOME=/tmp \
  -e "EVD_DEVICE=${EVD_DEVICE:-}" -e "EVD_OVERLAY=${EVD_OVERLAY:-}" -e "EVD_CONFIG=${EVD_CONFIG:-}" \
  -e "EVD_LIVE=${EVD_LIVE:-0}" -e "EVD_OV_CACHE=${EVD_OV_CACHE:-}" ${SCREEN[@]+"${SCREEN[@]}"} \
  -v "$ROOT:/work" -w /work \
  ${EVD_INPUT_DIR:+-v "$EVD_INPUT_DIR:/input:ro"} \
  ${EVD_OUTPUT_DIR:+-v "$EVD_OUTPUT_DIR:/output"} \
  evd-dlstreamer "$@"
