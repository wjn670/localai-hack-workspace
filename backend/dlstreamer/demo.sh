#!/usr/bin/env bash
# Intel laptop: the demo, run exactly as the jury will run it (./run.sh: DL Streamer, YOLO on the iGPU,
# CLIP on the NPU, flash analysis on the CPU), shown LIVE.
#
#   bash backend/dlstreamer/demo.sh                           # like watch.sh: pick a video (data/clips/ or any
#                                                             #   file on this computer) and the switches (SUSPECT,
#                                                             #   LIGHTBAR, CLIP, lock: all on; idle boxes: off),
#                                                             #   watch it live, again and again until Cancel
#   bash backend/dlstreamer/demo.sh [clip|video.mp4]          # one video with the default switches, live
#   bash backend/dlstreamer/demo.sh --bench [clip|video.mp4]  # + the same video with YOLO on CPU, GPU and NPU,
#                                                             #   and without CLIP: FPS per device
#   bash backend/dlstreamer/demo.sh --record [clip ...]       # backup videos for the stage, every clip in
#                                                             #   data/demo_clips.txt (or the ones given), each
#                                                             #   checked against its label
#
# Live: the browser opens http://127.0.0.1:8090/ and shows every annotated frame as soon as it is
# processed (backend/app/live.py), so nobody waits for the end; F = full screen. The tab stays open
# and picks up the next video by itself. EVD_LIVE=0: no live view, the video plays after the run.
# Compiled models stay in outputs/ov_cache/: only the very first run on this laptop compiles them,
# so do one run before the stage. A clip name means data/clips/<name>.mp4 (fetched from the team share
# if missing). Outputs: outputs/demo/<logic>/ (show, bench) and outputs/demo/backup/.
# EVD_NO_OPEN=1 never opens a window, browser or player (e.g. over ssh). Summaries: demo_report.py.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"
MODE=show
case "${1:-}" in
  --bench) MODE=bench; shift ;;
  --record) MODE=record; shift ;;
  -h|--help) sed -n '2,25p' "$0"; exit 0 ;;
esac
LOGIC="$(git rev-parse --short HEAD 2>/dev/null || echo local)"
REPORT=backend/dlstreamer/demo_report.py

demo_clips() { sed 's/#.*//' data/demo_clips.txt | awk 'NF {print $1}'; }

video_of() {  # video_of <clip name or path>: prints the video's path, fetching a clip from the share
  local arg="$1" video
  if [ -f "$arg" ]; then realpath "$arg"; return; fi
  case "$arg" in */*|*.mp4|*.MP4|*.mkv|*.mov|*.MOV|*.avi|*.webm) echo "no such video: $arg" >&2; return 1 ;; esac
  video="$ROOT/data/clips/$arg.mp4"
  if [ ! -f "$video" ]; then
    local url token
    url="$(grep -s '^EVD_CLIPS_SHARE=' .env | cut -d= -f2-)"
    [ -n "$url" ] || { echo "no $video and no EVD_CLIPS_SHARE in .env" >&2; return 1; }
    token="${url##*/s/}"; token="${token%%[/?#]*}"
    echo "downloading $arg.mp4 ..." >&2
    mkdir -p data/clips
    curl -fsS -u "$token:" -o "$video.part" "${url%%/s/*}/public.php/webdav/clips/$arg.mp4" \
      && mv "$video.part" "$video" || { echo "cannot download $arg.mp4" >&2; return 1; }
  fi
  echo "$video"
}

has_screen() { [ "${EVD_NO_OPEN:-0}" != 1 ] && [ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]; }
source backend/dlstreamer/choose.sh  # pick_video, pick_switches, apply_switches (shared with watch.sh)

LIVE_URL="http://127.0.0.1:${EVD_LIVE_PORT:-8090}/"
watching() {  # how many browser tabs watch the live page (fails while the run does not serve it yet)
  python3 -c "import json,sys,urllib.request
print(json.load(urllib.request.urlopen(sys.argv[1] + 'status', timeout=1))['watching'])" "$LIVE_URL" 2>/dev/null
}
open_live() {  # open_live <run pid>: the browser on the live page once the run serves it, unless a tab
  local pid="$1" i n  # from the previous video already reconnected by itself
  for i in $(seq 1 600); do
    kill -0 "$pid" 2>/dev/null || return
    if watching > /dev/null; then
      sleep 2.5  # an open tab polls every second
      n="$(watching)"
      [ "${n:-0}" -gt 0 ] || xdg-open "$LIVE_URL" > /dev/null 2>&1
      return
    fi
    sleep 0.5
  done
}

play() {  # play <video>: a player that waits until it is closed, if there is a screen
  has_screen || return
  if command -v mpv > /dev/null; then mpv --really-quiet "$1"
  elif command -v vlc > /dev/null; then vlc --play-and-exit "$1" 2> /dev/null
  elif command -v xdg-open > /dev/null; then xdg-open "$1" > /dev/null 2>&1 &
  fi
}

jury_run() {  # jury_run <video> <out dir>: ./run.sh with a frame counter; output in <out dir>/<clip>.*
  local video="$1" out="$2" clip pid
  clip="$(basename "${video%.*}")"
  mkdir -p "$out"
  rm -f "$out/$clip.mp4" "$out/$clip.jsonl" "$out/$clip.debug.jsonl"
  EVD_LIVE="$LIVE" ./run.sh "$video" "$out" > "$out/$clip.log" 2>&1 &
  pid=$!
  if [ "$LIVE" = 1 ]; then
    echo "   live: $LIVE_URL (F in the browser = full screen)"
    open_live "$pid" &
  fi
  while kill -0 "$pid" 2>/dev/null; do
    printf "\r   working... %s frames" "$( { wc -l < "$out/$clip.debug.jsonl"; } 2>/dev/null || echo 0)"
    sleep 1
  done
  wait "$pid"
  local status=$?
  printf "\r%40s\r" ""
  [ $status -eq 0 ] && [ -f "$out/$clip.mp4" ] || { echo "   failed, see $out/$clip.log"; return 1; }
}

# The CLIP check (on by default) needs its model; without it everything runs without CLIP.
python3 backend/dlstreamer/fetch_clip_model.py > /dev/null 2>&1 \
  || echo "WARNING: no CLIP model in ai/models/clip_vitb32/: runs are WITHOUT the CLIP check"
echo "logic $LOGIC ($(git rev-parse --abbrev-ref HEAD 2>/dev/null))"
# Live view while processing: on when there is a screen (EVD_LIVE=0 switches it off).
LIVE=0
has_screen && [ "$MODE" != record ] && LIVE="${EVD_LIVE:-1}"
[ -n "$(ls -A outputs/ov_cache 2>/dev/null)" ] \
  || echo "first run on this laptop: compiling the models for GPU / NPU takes a while (only this once)"

if [ "$MODE" = record ]; then
  OUT="outputs/demo/backup"
  apply_switches "$DEFAULT_SWITCHES" "outputs/demo/settings.yaml"
  mapfile -t CLIPS < <( [ $# -gt 0 ] && printf '%s\n' "$@" || demo_clips )
  echo "recording ${#CLIPS[@]} videos into $OUT/"
  for clip in "${CLIPS[@]}"; do
    echo "=== $clip ==="
    video="$(video_of "$clip")" || continue
    jury_run "$video" "$OUT"
  done
  echo
  python3 "$REPORT" record "$OUT" "${CLIPS[@]}" | tee "$OUT/report.txt"
  exit
fi

show() {  # show <video> <switches>: the jury's run, live, then its summary
  local video="$1"
  CLIP="$(basename "${video%.*}")"
  OUT="outputs/demo/$LOGIC"
  apply_switches "$2" "outputs/demo/settings.yaml"
  echo "=== $CLIP  [$2] ==="
  jury_run "$video" "$OUT/jury" || return 1
  python3 "$REPORT" summary "$OUT/jury" "$CLIP"
  echo "   video: $OUT/jury/$CLIP.mp4"
}

if [ "$MODE" = show ] && [ $# -eq 0 ]; then
  # Like watch.sh: pick a video and the switches, watch it, next one; Cancel stops.
  while VIDEO="$(pick_video)"; do
    [ -f "$VIDEO" ] || { echo "no such video: $VIDEO"; continue; }
    show "$VIDEO" "$(pick_switches)"
    [ "$LIVE" = 1 ] || play "$OUT/jury/$CLIP.mp4"
  done
  exit 0
fi

VIDEO="$(video_of "${1:-$(demo_clips | head -n 1)}")" || exit 1
show "$VIDEO" "$DEFAULT_SWITCHES" || exit 1

if [ "$MODE" = bench ]; then
  : > "$OUT/times.txt"
  timed() {  # timed <name> <command...>: its log and wall time (ms)
    local name="$1" start; shift
    mkdir -p "$OUT/$name"  # before docker, or the container's mount creates it owned by root
    start=$(date +%s%N)
    "$@" > "$OUT/$name.log" 2>&1 || echo "   $name failed, see $OUT/$name.log"
    echo "$name $(( ($(date +%s%N) - start) / 1000000 ))" >> "$OUT/times.txt"
  }
  pipeline() {  # pipeline <name> [VAR=value ...]: the DL Streamer pipeline alone on this video
    local name="$1"; shift
    timed "$name" env EVD_LIVE=0 "$@" EVD_INPUT_DIR="$(dirname "$VIDEO")" EVD_OUTPUT_DIR="$ROOT/$OUT/$name" \
      bash backend/dlstreamer/docker.sh bash backend/dlstreamer/pipeline.sh "/input/$(basename "$VIDEO")" /output
  }
  echo "=== speed per device ==="
  for dev in CPU GPU NPU; do echo "   YOLO on $dev"; pipeline "$dev" EVD_DEVICE="$dev"; done
  echo "   YOLO on GPU, without CLIP"; pipeline GPU_noCLIP EVD_DEVICE=GPU EVD_CONFIG=backend/dlstreamer/no_clip.yaml
  echo
  python3 "$REPORT" bench "$OUT" "$CLIP" CPU GPU NPU GPU_noCLIP | tee "$OUT/report.txt"
fi
[ "$LIVE" = 1 ] || play "$OUT/jury/$CLIP.mp4"
