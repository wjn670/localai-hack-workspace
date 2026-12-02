#!/usr/bin/env bash
# Runs a command inside our DL Streamer container, with the GPU, the NPU and this repo (as /work).
#
#   bash backend/dlstreamer/docker.sh gst-inspect-1.0 gvadetect
#
# EVD_INPUT_DIR / EVD_OUTPUT_DIR (optional, absolute): extra folders seen as /input (read-only)
# and /output, for videos outside the repo (run.sh uses them).
# EVD_LIVE=1: the live view's port (EVD_LIVE_PORT, default 8090) is published on 127.0.0.1.
# EVD_DEVICE, EVD_OVERLAY, EVD_CONFIG are handed over with their values written out: `-e NAME`
# alone reads them from docker's own environment, which `sudo docker` empties.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
DOCKER="docker"
$DOCKER info >/dev/null 2>&1 || DOCKER="sudo docker"

# Live view (backend/app/live.py): the browser on this laptop reaches the stream in the container.
LIVE_PORT=()
if [ "${EVD_LIVE:-0}" = 1 ]; then
  LIVE_PORT=(-p "127.0.0.1:${EVD_LIVE_PORT:-8090}:${EVD_LIVE_PORT:-8090}")
fi

exec $DOCKER run --rm \
  --device /dev/dri --device /dev/accel \
  --group-add "$(stat -c %g /dev/dri/renderD128)" \
  --group-add "$(stat -c %g /dev/accel/accel0)" \
  --user "$(id -u):$(id -g)" -e HOME=/tmp \
  -e "EVD_DEVICE=${EVD_DEVICE:-}" -e "EVD_OVERLAY=${EVD_OVERLAY:-}" -e "EVD_CONFIG=${EVD_CONFIG:-}" \
  -e "EVD_LIVE=${EVD_LIVE:-0}" -e "EVD_LIVE_PORT=${EVD_LIVE_PORT:-8090}" -e "EVD_OV_CACHE=${EVD_OV_CACHE:-}" \
  ${LIVE_PORT[@]+"${LIVE_PORT[@]}"} \
  -v "$ROOT:/work" -w /work \
  ${EVD_INPUT_DIR:+-v "$EVD_INPUT_DIR:/input:ro"} \
  ${EVD_OUTPUT_DIR:+-v "$EVD_OUTPUT_DIR:/output"} \
  evd-dlstreamer "$@"
