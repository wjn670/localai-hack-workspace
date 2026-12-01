#!/usr/bin/env bash
# Try clips one after another on the Intel laptop: pick a video in a window, run both runners
# (OpenCV and DL Streamer) and compare them, then watch the annotated video.
#
#   bash backend/dlstreamer/try.sh              # pick videos in a window, one after another
#   bash backend/dlstreamer/try.sh <video.mp4>  # one video, no window
#
# The report of each run is saved as outputs/<clip>.compare.txt.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"
mkdir -p clips outputs

pick() {
  if command -v zenity >/dev/null 2>&1; then
    zenity --file-selection --title="Pick a dashcam video" --filename="$HOME/Downloads/" \
      --file-filter="Videos | *.mp4 *.MP4 *.mov *.MOV *.mkv *.avi" 2>/dev/null
  else
    read -r -p "Path to the video: " path && echo "$path"
  fi
}

play() {
  if command -v vlc >/dev/null 2>&1; then
    vlc --play-and-exit "$1" >/dev/null 2>&1 &
  else
    firefox "$1" >/dev/null 2>&1 &
  fi
}

run_one() {
  local src="$1"
  [ -f "$src" ] || { echo "No such file: $src" >&2; return 1; }
  # Simple name without spaces: the clip name becomes the output file names.
  local name
  name="$(basename "${src%.*}" | tr -c 'A-Za-z0-9_\n-' '_')"
  local clip="clips/$name.mp4"
  if [ "$(realpath -m "$src")" != "$(realpath -m "$clip")" ]; then
    cp "$src" "$clip"
  fi

  echo "=== $name ==="
  # compare.sh exits with 1 when the runners differ: still show the video.
  bash backend/dlstreamer/docker.sh bash backend/dlstreamer/compare.sh "$clip" 2>&1 \
    | tee "outputs/$name.compare.txt"
  echo
  echo "report: outputs/$name.compare.txt   video: outputs/gst/$name.mp4"
  [ -f "outputs/gst/$name.mp4" ] && play "outputs/gst/$name.mp4"
}

if [ $# -gt 0 ]; then
  run_one "$1"
  exit
fi

while true; do
  video="$(pick)"
  [ -n "$video" ] || break
  run_one "$video"
  if command -v zenity >/dev/null 2>&1; then
    zenity --question --text="Try another video?" 2>/dev/null || break
  else
    read -r -p "Try another video? [y/N] " again
    [ "$again" = "y" ] || break
  fi
done
