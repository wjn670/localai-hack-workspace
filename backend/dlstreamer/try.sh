#!/usr/bin/env bash
# Try clips one after another on the Intel laptop.
# Pick a clip from the team's shared folder (downloaded once into data/clips/) or from disk,
# run both runners (OpenCV and DL Streamer), see the alert times next to D's expected result
# (data/clips.md), and watch both annotated videos (A = OpenCV, B = DL Streamer).
#
#   bash backend/dlstreamer/try.sh              # pick clips in a window, one after another
#   bash backend/dlstreamer/try.sh <video.mp4>  # one video, no window
#
# The shared folder's link is asked once and kept in .env (never in git).
# The report of each run is saved as outputs/<clip>.compare.txt.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"
mkdir -p data/clips outputs
OTHER="(another video from this computer...)"

has_window() { command -v zenity >/dev/null 2>&1; }

share_url() {
  local url
  url="$(grep -s '^EVD_CLIPS_SHARE=' .env | cut -d= -f2-)"
  if [ -z "$url" ]; then
    if has_window; then
      url="$(zenity --entry --title="Shared clips" --width=500 \
        --text="Link to the shared clips folder (https://.../s/...):" 2>/dev/null)"
    else
      read -r -p "Link to the shared clips folder (https://.../s/...): " url
    fi
    [ -n "$url" ] && echo "EVD_CLIPS_SHARE=$url" >> .env
  fi
  echo "$url"
}

# Nextcloud public share -> WebDAV address and login (the share token, empty password).
webdav() { echo "${1%%/s/*}/public.php/webdav/clips"; }
token() { local t="${1##*/s/}"; echo "${t%%[/?#]*}"; }

remote_clips() {
  local url="$1"
  curl -s -m 20 -X PROPFIND -H "Depth: 1" -u "$(token "$url"):" "$(webdav "$url")/" \
    | grep -o '<d:href>[^<]*\.mp4</d:href>' | sed 's#.*/##; s#\.mp4</d:href>##' | sort
}

# D's table in data/clips.md: | Name | URL | What happens | Expected result | Split |
expected() {
  awk -F'|' -v n="$1" '{gsub(/^ +| +$/, "", $2)} $2 == n {gsub(/^ +| +$/, "", $5); gsub(/^ +| +$/, "", $6); print $5 " [" $6 "]"; exit}' \
    data/clips.md
}

pick() {
  local url="$1" names=() rows=() name
  [ -n "$url" ] && mapfile -t names < <(remote_clips "$url")
  if ! has_window; then
    printf '%s\n' "${names[@]}"
    read -r -p "Clip name from the list, or a path to a video: " name
    echo "$name"
    return
  fi
  rows+=("" "$OTHER" "" "")
  for name in "${names[@]}"; do
    rows+=("$([ -f "data/clips/$name.mp4" ] && echo yes)" "$name" "$(expected "$name")" "")
  done
  zenity --list --title="Pick a clip" --width=1100 --height=700 \
    --column="Here" --column="Clip" --column="Expected (data/clips.md)" --column="" \
    --print-column=2 "${rows[@]}" 2>/dev/null
}

pick_file() {
  zenity --file-selection --title="Pick a video" --filename="$HOME/Downloads/" \
    --file-filter="Videos | *.mp4 *.MP4 *.mov *.MOV *.mkv *.avi" 2>/dev/null
}

# Echoes the local clip path, downloading or copying it into data/clips/ first.
fetch() {
  local choice="$1" url="$2" name
  if [ -f "$choice" ]; then
    name="$(basename "${choice%.*}" | tr -c 'A-Za-z0-9_\n-' '_')"
    [ "$(realpath -m "$choice")" = "$(realpath -m "data/clips/$name.mp4")" ] || cp "$choice" "data/clips/$name.mp4"
  else
    name="$choice"
    if [ ! -f "data/clips/$name.mp4" ]; then
      echo "Downloading $name.mp4 ..." >&2
      curl -f -# -u "$(token "$url"):" -o "data/clips/$name.part" "$(webdav "$url")/$name.mp4" \
        && mv "data/clips/$name.part" "data/clips/$name.mp4" \
        || { rm -f "data/clips/$name.part"; echo "Download failed: $name" >&2; return 1; }
    fi
  fi
  echo "data/clips/$name.mp4"
}

# Each video in its own window, so A and B can be watched side by side.
play() {
  local video
  for video in "$@"; do
    [ -f "$video" ] || continue
    if command -v vlc >/dev/null 2>&1; then
      vlc --no-one-instance --play-and-exit --video-title="$video" "$video" >/dev/null 2>&1 &
    else
      firefox --new-window "$video" >/dev/null 2>&1 &
    fi
  done
}

# Runs both runners on one clip; echoes a short summary for the window.
run_one() {
  local clip="$1" name report want
  name="$(basename "${clip%.*}")"
  report="outputs/$name.compare.txt"
  want="$(expected "$name")"
  echo "=== $name ===   expected: ${want:-not in data/clips.md}"
  # compare.sh exits with 1 when the runners differ: still show the video.
  bash backend/dlstreamer/docker.sh bash backend/dlstreamer/compare.sh "$clip" 2>&1 | tee "$report"
  echo "report: $report"
  echo "videos: outputs/dev/$name.mp4 (A, OpenCV)   outputs/gst/$name.mp4 (B, DL Streamer)"
  play "outputs/dev/$name.mp4" "outputs/gst/$name.mp4"
  SUMMARY="$name
Expected:  ${want:-not in data/clips.md}
$(grep -E '^(alerts [AB]|SAME|DIFFERENT)' "$report")"
}

if [ $# -gt 0 ]; then
  clip="$(fetch "$1" "")" && run_one "$clip"
  exit
fi

URL="$(share_url)"
while true; do
  choice="$(pick "$URL")"
  [ -n "$choice" ] || break
  [ "$choice" = "$OTHER" ] && { choice="$(pick_file)"; [ -n "$choice" ] || continue; }
  clip="$(fetch "$choice" "$URL")" || continue
  SUMMARY=""
  run_one "$clip"
  if has_window; then
    zenity --question --width=600 --title="Result" --ok-label="Next clip" --cancel-label="Quit" \
      --text="$SUMMARY" 2>/dev/null || break
  else
    echo "$SUMMARY"
    read -r -p "Next clip? [y/N] " again
    [ "$again" = "y" ] || break
  fi
done
