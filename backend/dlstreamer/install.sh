#!/usr/bin/env bash
# Sets up DL Streamer on Ubuntu 26.04 as a Docker image built on Intel's official one (brings
# OpenVINO and GStreamer), then runs the smoke test. GPU and NPU drivers must be on the host.
#
#   bash backend/dlstreamer/install.sh
#
# Intel's apt repo for Ubuntu 26 is not published (HTTP 403), so we use the container.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BASE="${EVD_BASE_IMAGE:-intel/dlstreamer:2026.2.0-ubuntu24}"

# Left over from the apt attempt: a broken source makes every `apt update` fail.
sudo rm -f /etc/apt/sources.list.d/intel-dlstreamer.list /etc/apt/sources.list.d/intel-openvino.list

if ! command -v docker >/dev/null; then
  sudo apt update
  sudo apt-get install -y docker.io
fi

sudo docker pull "$BASE"   # about 1 GB download
sudo docker build -t evd-dlstreamer \
  --build-arg BASE="$BASE" \
  --build-arg BASE_USER="$(sudo docker image inspect -f '{{.Config.User}}' "$BASE")" \
  -f "$HERE/Dockerfile" "$HERE"

bash "$HERE/docker.sh" bash backend/dlstreamer/smoke_test.sh
