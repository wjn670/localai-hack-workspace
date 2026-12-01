#!/usr/bin/env bash
# Sets up DL Streamer on Ubuntu 26.04 as Intel's official Docker image (brings OpenVINO and GStreamer),
# then checks the elements and devices we need. GPU and NPU drivers must already be on the host.
#
#   bash backend/dlstreamer/install.sh
#
# Intel's apt repo for Ubuntu 26 is not published (HTTP 403), so we use the container.
set -euo pipefail

IMAGE="${EVD_IMAGE:-intel/dlstreamer:2026.2.0-ubuntu24}"

# Left over from the apt attempt: a broken source makes every `apt update` fail.
sudo rm -f /etc/apt/sources.list.d/intel-dlstreamer.list /etc/apt/sources.list.d/intel-openvino.list

if ! command -v docker >/dev/null; then
  sudo apt update
  sudo apt-get install -y docker.io
fi

sudo docker pull "$IMAGE"   # about 1 GB download

echo
echo "== check inside the container =="
sudo docker run --rm \
  --device /dev/dri --device /dev/accel \
  --group-add "$(stat -c %g /dev/dri/renderD128)" \
  --group-add "$(stat -c %g /dev/accel/accel0)" \
  "$IMAGE" bash -c '
    for element in gvadetect gvatrack gvapython gvawatermark gvafpscounter vah264dec vah264enc; do
      if gst-inspect-1.0 "$element" >/dev/null 2>&1; then echo "ok      $element"; else echo "MISSING $element"; fi
    done
    python3 --version
    python3 -c "import openvino as ov; print(\"OpenVINO devices:\", ov.Core().available_devices)"
    python3 -c "import numpy, cv2, yaml; print(\"numpy, cv2, yaml ok\")"
  '
