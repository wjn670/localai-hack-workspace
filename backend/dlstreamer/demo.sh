#!/usr/bin/env bash
# Intel laptop: the demo, run exactly as the jury will run it (./run.sh: DL Streamer, YOLO on the iGPU,
# CLIP on the NPU, flash analysis on the CPU).
#
#   bash backend/dlstreamer/demo.sh                           # pick ANY video from this computer (window or
#                                                             #   terminal), then show it as below
#   bash backend/dlstreamer/demo.sh [clip|video.mp4]          # show one video: the annotated frames appear in a
#                                                             #   window LIVE while it is processed, then the summary
#   bash backend/dlstreamer/demo.sh --bench [clip|video.mp4]  # + the same video with YOLO on CPU, GPU and NPU,
#                                                             #   and without CLIP: FPS per device
#   bash backend/dlstreamer/demo.sh --record [clip ...]       # backup videos for the stage, every clip in
#                                                             #   data/demo_clips.txt (or the ones given), each
#                                                             #   checked against its label
#
# A clip name means data/clips/<name>.mp4 (fetched from the team share if missing); default = the first
# clip in data/demo_clips.txt. Outputs: outputs/demo/<logic>/ (show, bench) and outputs/demo/backup/.
# No waiting on stage: the live window shows each frame as soon as it is done (EVD_LIVE=0: off, the
# video plays after the run as before), and compiled models stay in outputs/ov_cache/, so only the
# very first run on this laptop compiles them: do one run before the stage.
# EVD_NO_OPEN=1 never opens a window or player (e.g. over ssh). Summaries: backend/dlstreamer/demo_report.py.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"
MODE=show
case "${1:-}" in
  --bench) MODE=bench; shift ;;
  --record) MODE=record; shift ;;
  -h|--help) sed -n '2,21p' "$0"; exit 0 ;;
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

pick_video() {  # pick_video: any video from this computer; prints its path (empty = the default demo clip)
  local default ans
  default="$(demo_clips | head -n 1)"
  if has_screen && command -v zenity > /dev/null; then
    zenity --file-selection --title="Video for the demo (Cancel = $default)" \
      --filename="$HOME/" --file-filter="video | *.mp4 *.MP4 *.mkv *.mov *.MOV *.avi *.webm" 2>/dev/null
    return 0
  fi
  echo "Which video? A path to any video file (drag it into this terminal), or Enter for $default." >&2
  read -r -p "video: " ans
  ans="${ans%\'}"; ans="${ans#\'}"; ans="${ans%\"}"; ans="${ans#\"}"  # a dragged file comes in quotes
  echo "$ans"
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
# Live window while processing: on when there is a screen (EVD_LIVE=0 switches it off).
LIVE=0
has_screen && [ "$MODE" != record ] && LIVE="${EVD_LIVE:-1}"
[ -n "$(ls -A outputs/ov_cache 2>/dev/null)" ] \
  || echo "first run on this laptop: compiling the models for GPU / NPU takes a while (only this once)"

if [ "$MODE" = record ]; then
  OUT="outputs/demo/backup"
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

CHOICE="${1:-}"
[ -n "$CHOICE" ] || CHOICE="$(pick_video)"
VIDEO="$(video_of "${CHOICE:-$(demo_clips | head -n 1)}")" || exit 1
CLIP="$(basename "${VIDEO%.*}")"
OUT="outputs/demo/$LOGIC"
echo "=== $CLIP: jury run (./run.sh) ==="
jury_run "$VIDEO" "$OUT/jury" || exit 1
python3 "$REPORT" summary "$OUT/jury" "$CLIP"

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

echo "   video: $OUT/jury/$CLIP.mp4"
# Shown live already: no second playback (unless the window could not open).
{ grep -q "^live view: " "$OUT/jury/$CLIP.log" && ! grep -q "^live view failed" "$OUT/jury/$CLIP.log"; } 2>/dev/null \
  || play "$OUT/jury/$CLIP.mp4"
