#!/usr/bin/env bash
# Intel laptop, for us (not the jury): watch our result on any video, with switches.
#
#   bash backend/dlstreamer/watch.sh                 # pick a video and switches in a window, again and again
#   bash backend/dlstreamer/watch.sh <video.mp4>     # one video, default switches, no window
#
# A window lists data/clips/ (or another video from disk), then switches for what is drawn and
# what runs: SUSPECT boxes, grey boxes on ordinary vehicles, lightbar box, CLIP check, vehicle lock
# (all on but the grey boxes, as the jury sees it). Same windows as demo.sh, which also shows it live.
# The video goes through ./run.sh (DL Streamer, as the jury runs it) and plays when ready;
# close the player to pick the next one. Cancel stops. Without zenity: questions in the terminal.
# Output: outputs/watch/<clip>/<clip>.mp4 (+ .jsonl, .debug.jsonl).
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"
mkdir -p data/clips outputs/watch
source backend/dlstreamer/choose.sh  # pick_video, pick_switches, apply_switches (shared with demo.sh)

# The CLIP check needs its model (ai/models/clip_vitb32/); without it the runs go on without CLIP.
python3 backend/dlstreamer/fetch_clip_model.py > /dev/null 2>&1 \
  || echo "note: no CLIP model in ai/models/clip_vitb32/, the CLIP switch does nothing"

run_one() {
  local video="$1" on=" $2 "
  local clip out
  clip="$(basename "${video%.*}")"
  out="outputs/watch/$clip"
  apply_switches "$2" "outputs/watch/settings.yaml"
  echo "=== $clip  [$2] ==="
  # Same video, switches and code as last time: play the saved result, no new run.
  local key="$(git rev-parse --short HEAD) $2 $(stat -c %s "$video")"
  if [ -f "$out/$clip.mp4" ] && [ "$(cat "$out/key" 2>/dev/null)" = "$key" ]; then
    echo "   same as last time: playing the saved result"
  else
    mkdir -p "$out"
    rm -f "$out/$clip.mp4" "$out/$clip.debug.jsonl" "$out/key"
    ./run.sh "$video" "$out" > "$out.log" 2>&1 &
    local pid=$!
    while kill -0 "$pid" 2>/dev/null; do  # progress: frames written so far
      printf "
   working... %s frames" "$(wc -l < "$out/$clip.debug.jsonl" 2>/dev/null || echo 0)"
      sleep 1
    done
    wait "$pid"; local status=$?
    printf "
%40s
" ""
    if [ $status -ne 0 ] || [ ! -f "$out/$clip.mp4" ]; then
      echo "   failed, see $out.log"
      has_window && zenity --error --text="Run failed, see $out.log" 2>/dev/null
      return
    fi
    echo "$key" > "$out/key"
  fi
  python3 - "$out/$clip.debug.jsonl" <<'EOF'
import json, sys
rows = [json.loads(line) for line in open(sys.argv[1], encoding="utf-8")]
alerts = [r for r in rows if r["emergency_active"]]
fps = sorted(r["fps"] for r in rows if r.get("fps", 0) > 0)
first = "%.1f s" % alerts[0]["t"] if alerts else "never"
print("   %d frames, alert in %d (%.0f%%), first alert %s, %.0f FPS, %s" % (
    len(rows), len(alerts), 100.0 * len(alerts) / max(len(rows), 1), first,
    fps[len(fps) // 2] if fps else 0, ", ".join("%s: %s" % kv for kv in rows[-1].get("devices", {}).items())))
EOF
  echo "   video: $out/$clip.mp4"
  [ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ] || return
  if command -v mpv > /dev/null; then mpv --really-quiet "$out/$clip.mp4"
  elif command -v vlc > /dev/null; then vlc --play-and-exit "$out/$clip.mp4" 2> /dev/null
  elif command -v xdg-open > /dev/null; then xdg-open "$out/$clip.mp4" > /dev/null 2>&1; read -r -p "   Enter = next video " _
  fi
}

if [ $# -ge 1 ]; then
  run_one "$(realpath "$1")" "$DEFAULT_SWITCHES"
  exit 0
fi
while video="$(pick_video)"; do
  [ -f "$video" ] || { echo "no such video: $video"; continue; }
  run_one "$video" "$(pick_switches)"
done
