#!/usr/bin/env bash
# Read-only: finds where DL Streamer and OpenVINO are installed on the Ubuntu laptop.
# Usage: bash check_env.sh 2>&1 | tee env_report.txt
section() { printf '\n== %s ==\n' "$1"; }
ROOTS="/opt /usr /usr/local /home /srv /snap"
search() { find $ROOTS -xdev \( "$@" \) -print 2>/dev/null | head -n 25; }

section "system"
grep PRETTY_NAME /etc/os-release
uname -r
python3 --version
id -nG   # 'render' is needed to use the GPU and NPU
ls -l /dev/dri /dev/accel

section "setup scripts"
search -name setupvars.sh -o -name 'setup_dls_env.sh' -o -name 'setup_env.sh' -path '*dlstreamer*'

section "DL Streamer plugin files"
search -name 'libgstvideoanalytics*' -o -name 'libgstgva*' -o -name 'libgstpython*'

section "OpenVINO libraries and Python packages"
search -name 'libopenvino.so*' -o -type d -name openvino -path '*-packages/openvino'

section "Python environments"
search -name pyvenv.cfg -o -name conda -type f

section "apt packages"
dpkg -l 2>/dev/null | grep -Ei 'dlstreamer|openvino|gstreamer1.0-(tools|vaapi|plugins-bad)|intel-(opencl|media|level-zero)|npu' | awk '{print $2, $3}'

section "docker"
command -v docker && docker images

section "shell config mentioning them"
grep -HnEi 'openvino|dlstreamer|GST_PLUGIN' ~/.bashrc ~/.profile /etc/environment /etc/profile.d/*.sh 2>/dev/null

section "end"
