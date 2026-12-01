#!/usr/bin/env bash
# Installs DL Streamer (brings OpenVINO and GStreamer) from Intel's apt repos on Ubuntu 26.04.
# GPU and NPU drivers must already be installed.
#
#   bash backend/dlstreamer/install.sh
#
# Source: docs.openedgeplatform.intel.com, DL Streamer "Install Guide Ubuntu".
set -euo pipefail

KEYS=/usr/share/keyrings
INTEL=https://apt.repos.intel.com

wget -qO- "$INTEL/intel-gpg-keys/GPG-PUB-KEY-INTEL-SW-PRODUCTS.PUB" |
  gpg --dearmor | sudo tee "$KEYS/intel-gpg-archive-keyring.gpg" >/dev/null
wget -qO- "$INTEL/edgeai/dlstreamer/GPG-PUB-KEY-INTEL-DLS.gpg" |
  sudo tee "$KEYS/dls-archive-keyring.gpg" >/dev/null

echo "deb [signed-by=$KEYS/dls-archive-keyring.gpg] $INTEL/edgeai/dlstreamer/ubuntu26 ubuntu26 main" |
  sudo tee /etc/apt/sources.list.d/intel-dlstreamer.list
echo "deb [signed-by=$KEYS/intel-gpg-archive-keyring.gpg] $INTEL/openvino ubuntu26 main" |
  sudo tee /etc/apt/sources.list.d/intel-openvino.list

sudo apt update
sudo apt-get install intel-dlstreamer   # asks before installing; check the size

echo
echo "== check =="
set +u
source /opt/intel/dlstreamer/scripts/setup_dls_env.sh
for element in gvadetect gvatrack gvapython gvawatermark gvafpscounter vah264dec vah264enc; do
  if gst-inspect-1.0 "$element" >/dev/null 2>&1; then echo "ok      $element"; else echo "MISSING $element"; fi
done
