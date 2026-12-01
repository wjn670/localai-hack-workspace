#!/usr/bin/env bash
# Runs a command inside our DL Streamer container, with the GPU, the NPU and this repo (as /work).
#
#   bash backend/dlstreamer/docker.sh gst-inspect-1.0 gvadetect
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
DOCKER="docker"
$DOCKER info >/dev/null 2>&1 || DOCKER="sudo docker"

exec $DOCKER run --rm \
  --device /dev/dri --device /dev/accel \
  --group-add "$(stat -c %g /dev/dri/renderD128)" \
  --group-add "$(stat -c %g /dev/accel/accel0)" \
  --user "$(id -u):$(id -g)" -e HOME=/tmp \
  -e EVD_DEVICE -e EVD_OVERLAY \
  -v "$ROOT:/work" -w /work \
  evd-dlstreamer "$@"
