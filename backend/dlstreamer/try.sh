#!/usr/bin/env bash
# Try clips one after another on the Intel laptop.
# Pick a clip from the team's shared folder (downloaded once into data/clips/) or from disk,
# run both runners (OpenCV and DL Streamer), see the alert times next to D's expected result
# (data/clips.md), and watch both annotated videos side by side (left A = OpenCV, right B = DL Streamer).
#
#   bash backend/dlstreamer/try.sh              # pick clips in a window, one after another
#   bash backend/dlstreamer/try.sh <video.mp4>  # one video, no window
#
# The shared folder's link is asked once and kept in .env (never in git).
# Default: only the DL Streamer pipeline (fast); the options window can add the OpenCV comparison.
# Each run is checked against D's labels (vs_labels.py). The report of each run is saved as
# outputs/<clip>.compare.txt, and every result with your note goes to outputs/feedback.md for A.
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
    | grep -oi '<d:href>[^<]*\.mp4</d:href>' | sed -E 's#</d:href>$##I; s#.*/##; s#\.mp4$##' | sort
}

# D's table in data/clips.md: | Name | URL | What happens | Expected result | Split |
# clip_field <name> <3 = what happens | 4 = expected | 5 = split>
clip_field() {
  awk -F'|' -v n="$1" -v f="$(( $2 + 1 ))" \
    '{gsub(/^ +| +$/, "", $2)} $2 == n {gsub(/^ +| +$/, "", $f); print $f; exit}' data/clips.md
}
expected() {
  local want
  want="$(clip_field "$1" 4)"
  [ -n "$want" ] && echo "$want [$(clip_field "$1" 5)]"
}
kind() {
  case "$(clip_field "$1" 4)" in
    "NO ALERT"*) echo "trap" ;;
    ALERT*) echo "ALERT" ;;
    "") echo "?" ;;
    *) echo "unsure" ;;
  esac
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
  rows+=("" "" "$OTHER" "" "")
  for name in "${names[@]}"; do
    rows+=("$([ -f "data/clips/$name.mp4" ] && echo yes)" "$(kind "$name")" "$name"
           "$(clip_field "$name" 3)" "$(expected "$name")")
  done
  zenity --list --title="Pick a clip   (logic: $LOGIC)" --width=1400 --height=750 \
    --text="ALERT = an emergency vehicle should be detected. trap = nothing should be detected. Click a column title to sort." \
    --column="Here" --column="Type" --column="Clip" --column="What happens" --column="Expected" \
    --print-column=3 "${rows[@]}" 2>/dev/null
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

play() {
  [ -f "$1" ] || return
  if command -v vlc >/dev/null 2>&1; then
    vlc --play-and-exit "$1" >/dev/null 2>&1 &
  else
    firefox "$1" >/dev/null 2>&1 &
  fi
}

# Runs both runners on one clip; echoes a short summary for the window.
run_one() {
  local clip="$1" name report want
  name="$(basename "${clip%.*}")"
  report="outputs/$name.compare.txt"
  want="$(expected "$name")"
  echo "=== $name ===   expected: ${want:-not in data/clips.md}"
  if [ "$COMPARE" = 1 ]; then
    # Both runners + side-by-side video. compare.sh exits with 1 when they differ: go on anyway.
    bash backend/dlstreamer/docker.sh bash backend/dlstreamer/compare.sh "$clip" 2>&1 | tee "$report"
    video="outputs/$name.side.mp4"
  else
    # Fast: only DL Streamer, the pipeline the jury sees.
    bash backend/dlstreamer/docker.sh bash backend/dlstreamer/pipeline.sh "$clip" outputs/gst 2>&1 | tee "$report"
    video="outputs/gst/$name.mp4"
  fi
  python3 backend/dlstreamer/vs_labels.py "outputs/gst/$name.debug.jsonl" 2>&1 | tee -a "$report"
  echo "report: $report   video: $video"
  play "$video"
  [ "$PUSH" = 1 ] && push_results "$name" 2>&1 | tee -a "$report"
  if [ "$UPLOAD" = 1 ]; then  # videos for D's review: shared /outputs/ folder, never git
    bash backend/dlstreamer/upload.sh outputs/gst "$name" 2>&1 | tee -a "$report"
  fi
  RESULT="$(printf '%s   (logic %s)\nExpected:  %s\n%s\n%s' "$name" "${LOGIC%%,*}" "${want:-not in data/clips.md}" \
    "$(grep -E '^(DL Streamer: |alerts [AB]|SAME|DIFFERENT)' "$report")" \
    "$(sed -n '/^ours:/,$p' "$report")")"
}

# The JSON results go into git (results/dlstreamer/) so C's scorer can read them:
#   python3 eval/score.py --outputs results/dlstreamer
# Only these two files are committed; the commit names the logic version they came from.
push_results() {
  local name="$1" dir=results/dlstreamer
  mkdir -p "$dir"
  cp "outputs/gst/$name.jsonl" "outputs/gst/$name.debug.jsonl" "$dir/" || return
  git add "$dir/$name.jsonl" "$dir/$name.debug.jsonl"
  if git diff --cached --quiet -- "$dir"; then
    echo "results: unchanged, nothing to push"
    return
  fi
  git commit -q -m "B: DL Streamer results for $name (logic ${LOGIC%%,*})" -- "$dir/$name.jsonl" "$dir/$name.debug.jsonl" \
    && git pull --rebase -q && git push -q \
    && echo "results: pushed $dir/$name.jsonl (+ .debug.jsonl)" \
    || echo "results: commit or push failed, files are in $dir/ (push them later with git push)" >&2
}

# Keeps every result + your note in outputs/feedback.md: send that file to A.
note_result() {
  local note="$1"
  {
    echo "## $(date '+%d.%m %H:%M')  $RESULT" | sed '2,$s/^/    /'
    [ -n "$note" ] && echo "    NOTE: $note"
    echo
  } >> outputs/feedback.md
}

# Always test the newest code of this branch (A's logic arrives here through main).
git pull --ff-only -q 2>/dev/null || echo "git pull failed: testing the code already on this laptop" >&2
LOGIC="$(git log -1 --date=format:'%d.%m %H:%M' --format='%h, %cd: %s' -- ai config)"
echo "logic (ai/ + config/): $LOGIC"
COMPARE="$(grep -s '^EVD_TRY_COMPARE=' .env | cut -d= -f2-)"
COMPARE="${COMPARE:-0}"
UPLOAD="$(grep -s '^EVD_TRY_UPLOAD=' .env | cut -d= -f2-)"
UPLOAD="${UPLOAD:-1}"
PUSH="$(grep -s '^EVD_TRY_PUSH=' .env | cut -d= -f2-)"
PUSH="${PUSH:-1}"
EVD_OVERLAY="$(grep -s '^EVD_OVERLAY=' .env | cut -d= -f2-)"
export EVD_OVERLAY

if [ $# -gt 0 ]; then
  clip="$(fetch "$1" "")" || exit 1
  run_one "$clip"
  note_result ""
  exit
fi

# What the annotated videos show (read by backend/app/overlay.py). Asked once, remembered in .env.
overlay_options() {
  local saved on suspect=FALSE idle=FALSE lightbar=TRUE compare=FALSE upload=FALSE push=FALSE chosen rc min=30
  [ "$COMPARE" = 1 ] && compare=TRUE
  [ "$UPLOAD" = 1 ] && upload=TRUE
  [ "$PUSH" = 1 ] && push=TRUE
  saved="$(grep -s '^EVD_OVERLAY=' .env | cut -d= -f2-)"
  if [ -n "$saved" ]; then
    [[ ",$saved," == *",suspect=1,"* ]] && suspect=TRUE
    [[ ",$saved," == *",idle=1,"* ]] && idle=TRUE
    [[ ",$saved," == *",lightbar=0,"* ]] && lightbar=FALSE
    on="$(sed -n 's/.*suspect_min=\([0-9.]*\).*/\1/p' <<< "$saved")"
    [ -n "$on" ] && min="$(awk -v v="$on" 'BEGIN {printf "%d", v * 100}')"
  fi
  if has_window; then
    chosen="$(zenity --list --checklist --title="Options" --width=700 --height=330 \
      --text="Red EMERGENCY boxes are always drawn. Switch the rest on or off:" \
      --column="On" --column="key" --column="What" --hide-column=2 --print-column=2 --separator=, \
      "$suspect" suspect "SUSPECT boxes (amber: maybe a flashing light, not yet confirmed)" \
      "$idle" idle "Grey boxes on every vehicle the detector sees" \
      "$lightbar" lightbar "Lightbar box (cyan) and the light pulse graph" \
      "$compare" compare "Also run the OpenCV version and compare (about 2x slower)" \
      "$push" push "Push the JSON results to git, results/dlstreamer/ (for C's scorer)" \
      "$upload" upload "Upload the videos + JSON to the shared /outputs/ folder (for D's review)" 2>/dev/null)"
    rc=$?
    if [ $rc -eq 0 ]; then
      suspect=FALSE; idle=FALSE; lightbar=FALSE; compare=FALSE; upload=FALSE; push=FALSE
      [[ ",$chosen," == *",upload,"* ]] && upload=TRUE
      [[ ",$chosen," == *",push,"* ]] && push=TRUE
      [[ ",$chosen," == *",suspect,"* ]] && suspect=TRUE
      [[ ",$chosen," == *",idle,"* ]] && idle=TRUE
      [[ ",$chosen," == *",lightbar,"* ]] && lightbar=TRUE
      [[ ",$chosen," == *",compare,"* ]] && compare=TRUE
      if [ "$suspect" = TRUE ]; then
        min="$(zenity --scale --title="SUSPECT boxes" --text="Draw SUSPECT boxes from this certainty (%):" \
          --min-value=0 --max-value=100 --step=5 --value="$min" 2>/dev/null || echo "$min")"
      fi
    fi
  fi
  EVD_OVERLAY="suspect=$([ $suspect = TRUE ] && echo 1 || echo 0),suspect_min=$(awk -v v="$min" 'BEGIN {printf "%.2f", v / 100}'),idle=$([ $idle = TRUE ] && echo 1 || echo 0),lightbar=$([ $lightbar = TRUE ] && echo 1 || echo 0)"
  COMPARE="$([ $compare = TRUE ] && echo 1 || echo 0)"
  UPLOAD="$([ $upload = TRUE ] && echo 1 || echo 0)"
  PUSH="$([ $push = TRUE ] && echo 1 || echo 0)"
  export EVD_OVERLAY
  { grep -sv '^EVD_OVERLAY=\|^EVD_TRY_COMPARE=\|^EVD_TRY_UPLOAD=\|^EVD_TRY_PUSH=' .env
    echo "EVD_OVERLAY=$EVD_OVERLAY"; echo "EVD_TRY_COMPARE=$COMPARE"
    echo "EVD_TRY_UPLOAD=$UPLOAD"; echo "EVD_TRY_PUSH=$PUSH"; } > .env.tmp && mv .env.tmp .env
  echo "overlay: $EVD_OVERLAY   compare: $COMPARE   push JSON: $PUSH   upload to share: $UPLOAD"
}

overlay_options
URL="$(share_url)"
while true; do
  choice="$(pick "$URL")"
  [ -n "$choice" ] || break
  [ "$choice" = "$OTHER" ] && { choice="$(pick_file)"; [ -n "$choice" ] || continue; }
  clip="$(fetch "$choice" "$URL")" || continue
  RESULT=""
  run_one "$clip"
  if has_window; then
    # zenity reads the text as markup: escape &, < and >.
    note="$(zenity --entry --width=750 --title="Result" --ok-label="Save + next clip" --cancel-label="Quit (result saved, note not)" \
      --text="$(sed 's/&/\&amp;/g; s/</\&lt;/g; s/>/\&gt;/g' <<< "$RESULT")

What did you see? (optional, goes to outputs/feedback.md for A)" 2>/dev/null)"
    rc=$?
    note_result "$note"
    [ $rc -eq 0 ] || break
  else
    echo "$RESULT"
    read -r -p "What did you see? (optional, for A): " note
    note_result "$note"
    read -r -p "Next clip? [y/N] " again
    [ "$again" = "y" ] || break
  fi
done
echo "All results and notes: outputs/feedback.md (send it to A)"
