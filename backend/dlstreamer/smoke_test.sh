#!/usr/bin/env bash
# Runs inside the container: checks elements and devices, then a sample pipeline on each device.
#
#   bash backend/dlstreamer/docker.sh bash backend/dlstreamer/smoke_test.sh
set -uo pipefail

MODEL="ai/models/yolo11n_openvino_model/yolo11n.xml"

for element in gvadetect gvatrack gvapython gvawatermark gvafpscounter vah264dec vah264enc; do
  if gst-inspect-1.0 "$element" >/dev/null 2>&1; then echo "ok      $element"; else echo "MISSING $element"; fi
done
python3 -c "import openvino as ov, numpy, cv2, yaml; print('OpenVINO devices:', ov.Core().available_devices)"

for device in CPU GPU NPU; do
  echo
  echo "== sample pipeline on $device =="
  if log=$(gst-launch-1.0 videotestsrc num-buffers=300 ! \
      video/x-raw,format=BGR,width=1280,height=720,framerate=30/1 ! \
      gvadetect model="$MODEL" device="$device" ! gvafpscounter ! fakesink sync=false 2>&1); then
    echo "ok      $device"
    grep FpsCounter <<<"$log" | tail -n 1
  else
    echo "FAILED  $device"
    grep -iE 'error|exception' <<<"$log" | head -n 5
  fi
done
