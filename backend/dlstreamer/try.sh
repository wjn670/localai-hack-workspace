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
# Each run is checked against D's labels (vs_labels.py) and scored by C's eval/score.py; its JSON
# + score.json are pushed to results/dlstreamer/ and the video can go to the shared /outputs/.
# "Mark errors" in the result window opens review.py: click what was wrong or missed; the marks are
# saved to results/feedback/ (training data for A) and pushed with the results.
# Reports: outputs/<clip>.compare.txt, all results: outputs/feedback.md, C's table: outputs/score.txt.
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
# Test clips measure the final result: they must never become training data.
is_test() { [ "$(clip_field "$1" 5)" = "test" ]; }
kind() {
  case "$(clip_field "$1" 4)" in
    "NO ALERT"*) echo "trap" ;;
    ALERT*) echo "ALERT" ;;
    "") echo "?" ;;
    *) echo "unsure" ;;
  esac
}

pick() {
  local names=("${NAMES[@]}") rows=() name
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

# The clip after this one in the list (empty after the last one).
next_clip() {
  local i
  for ((i = 0; i + 1 < ${#NAMES[@]}; i++)); do
    [ "${NAMES[i]}" = "$1" ] && { echo "${NAMES[i + 1]}"; return; }
  done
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
  # The review page shows the video itself; without it (or on a test clip) open the player.
  { [ "$REVIEW" = 1 ] && ! is_test "$name"; } || play "$video"
  score_results "$name" 2>&1 | tee -a "$report"
  [ "$PUSH" = 1 ] && push_results "$name" 2>&1 | tee -a "$report"
  if [ "$UPLOAD" = 1 ]; then  # videos for D's review: shared /outputs/dlstreamer/, never git
    bash backend/dlstreamer/upload.sh outputs/gst "$name" > "outputs/$name.upload.log" 2>&1 &
    echo "upload: running in the background, log: outputs/$name.upload.log"
  fi
  RESULT="$(printf '%s   (logic %s)\nExpected:  %s\n%s\n%s\n%s' "$name" "${LOGIC%%,*}" "${want:-not in data/clips.md}" \
    "$(grep -E '^(DL Streamer: |alerts [AB]|SAME|DIFFERENT)' "$report")" \
    "$(sed -n '/^ours:/,/^  \(no false alarms\|FALSE ALARMS\)/p' "$report")" \
    "$(grep -E '^C scorer' "$report")")"
}

# Every run's JSON goes to results/dlstreamer/, the folder C's scorer reads:
#   python3 eval/score.py --outputs results/dlstreamer --out results/dlstreamer/score.json
# Its newest version (C's frontend branch) scores all clips tested so far, so the numbers are C's.
RESULTS=results/dlstreamer
score_results() {
  local name="$1" scorer=outputs/eval_score.py row
  mkdir -p "$RESULTS"
  cp "outputs/gst/$name.jsonl" "outputs/gst/$name.debug.jsonl" "$RESULTS/" || return
  git fetch -q origin frontend 2>/dev/null
  if ! git show origin/frontend:eval/score.py > "$scorer" 2>/dev/null; then
    echo "C scorer: not available (eval/score.py on C's frontend branch)"
    return
  fi
  python3 "$scorer" --outputs "$RESULTS" --labels data/labels.csv --labels-dir data/labels \
    --out "$RESULTS/score.json" > outputs/score.txt 2>&1 || { echo "C scorer: failed, see outputs/score.txt"; return; }
  # Row: Clip Split Kind Frames Prec Rec F1 FPR TTAL(value unit) FPS
  row="$(awk -v n="$name" '$1 == n {printf "precision %s, recall %s, F1 %s, false-positive rate %s, alert delay %s %s", $5, $6, $7, $8, $9, $10; exit}' outputs/score.txt)"
  echo "C scorer: ${row:-no row for $name}   (all clips so far: outputs/score.txt)"
}

# Commits only this clip's JSON + C's score.json, with the logic version in the message.
push_results() {
  local name="$1" files
  files=("$RESULTS/$name.jsonl" "$RESULTS/$name.debug.jsonl")
  [ -f "$RESULTS/score.json" ] && files+=("$RESULTS/score.json")
  git add "${files[@]}" || return
  if git diff --cached --quiet -- "${files[@]}"; then
    echo "results: unchanged, nothing to push"
    return
  fi
  git commit -q -m "B: DL Streamer results for $name (logic ${LOGIC%%,*})" -- "${files[@]}" \
    && git pull --rebase -q && git push -q \
    && echo "results: pushed $RESULTS/$name.jsonl (+ .debug.jsonl, score.json)" \
    || echo "results: commit or push failed, files are in $RESULTS/ (push them later with git push)" >&2
}

# The review page: what was right, wrong or missed on this clip, as training data for A.
# One file per clip and logic version; opening it again continues from the saved marks.
review_clip() {
  local name="$1" video="$2" logic="${LOGIC%%,*}" out
  out="results/feedback/${name}__$logic.json"
  if is_test "$name"; then
    echo "review: $name is a locked test clip, watch only (no marking)"
    return 0
  fi
  python3 backend/dlstreamer/review.py "$video" "outputs/gst/$name.debug.jsonl" "$out" --logic "$logic" || return 0
  python3 -c 'import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
print("    MARKS: " + (", ".join("%s %s" % ("#%s" % m["track_id"] if m["track_id"] else "drawn box", m["verdict"]) for m in d["marks"]) or "none"))
if d["note"]:
    print("    NOTE: " + " ".join(d["note"].split()))
print()' "$out" >> outputs/feedback.md
  [ "$PUSH" = 1 ] || return 0
  git add "$out" || return 0
  git diff --cached --quiet -- "$out" && return 0
  git commit -q -m "B: review marks for $name (logic $logic)" -- "$out" && git pull --rebase -q && git push -q     && echo "review: pushed $out"     || echo "review: commit or push failed, the file is $out (push it later with git push)" >&2
}

# Keeps every result in outputs/feedback.md.
log_result() {
  echo "## $(date '+%d.%m %H:%M')  $RESULT" | sed '2,$s/^/    /' >> outputs/feedback.md
  echo >> outputs/feedback.md
}

# Always test the newest code of this branch (A's logic arrives here through main).
git pull --ff-only -q 2>/dev/null || echo "git pull failed: testing the code already on this laptop" >&2
LOGIC="$(git log -1 --date=format:'%d.%m %H:%M' --format='%h, %cd: %s' -- ai config)"
echo "logic (ai/ + config/): $LOGIC"
COMPARE="$(grep -s '^EVD_TRY_COMPARE=' .env | cut -d= -f2-)"
COMPARE="${COMPARE:-0}"
UPLOAD="$(grep -s '^EVD_TRY_UPLOAD=' .env | cut -d= -f2-)"
UPLOAD="${UPLOAD:-1}"
REVIEW="$(grep -s '^EVD_TRY_REVIEW=' .env | cut -d= -f2-)"
REVIEW="${REVIEW:-1}"
PUSH="$(grep -s '^EVD_TRY_PUSH=' .env | cut -d= -f2-)"
PUSH="${PUSH:-1}"
EVD_OVERLAY="$(grep -s '^EVD_OVERLAY=' .env | cut -d= -f2-)"
export EVD_OVERLAY

if [ $# -gt 0 ]; then
  clip="$(fetch "$1" "")" || exit 1
  run_one "$clip"
  log_result
  read -r -p "Mark errors on this clip? [y/N] " mark
  [ "$mark" = "y" ] && review_clip "$(basename "${clip%.*}")" "$clip"
  exit
fi

# What the annotated videos show (read by backend/app/overlay.py). Asked once, remembered in .env.
overlay_options() {
  local saved on suspect=FALSE idle=FALSE lightbar=TRUE compare=FALSE upload=FALSE push=FALSE review=FALSE chosen rc min=30
  [ "$REVIEW" = 1 ] && review=TRUE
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
    chosen="$(zenity --list --checklist --title="Options" --width=700 --height=360 \
      --text="Red EMERGENCY boxes are always drawn. Switch the rest on or off:" \
      --column="On" --column="key" --column="What" --hide-column=2 --print-column=2 --separator=, \
      "$review" review "Open the review page after each clip (instead of the video player)" \
      "$suspect" suspect "SUSPECT boxes (amber: maybe a flashing light, not yet confirmed)" \
      "$idle" idle "Grey boxes on every vehicle the detector sees" \
      "$lightbar" lightbar "Lightbar box (cyan) and the light pulse graph" \
      "$compare" compare "Also run the OpenCV version and compare (about 2x slower)" \
      "$push" push "Push the JSON results to git, results/dlstreamer/ (for C's scorer)" \
      "$upload" upload "Upload the videos + JSON to the shared /outputs/dlstreamer/ folder (for D's review)" 2>/dev/null)"
    rc=$?
    if [ $rc -eq 0 ]; then
      suspect=FALSE; idle=FALSE; lightbar=FALSE; compare=FALSE; upload=FALSE; push=FALSE; review=FALSE
      [[ ",$chosen," == *",review,"* ]] && review=TRUE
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
  REVIEW="$([ $review = TRUE ] && echo 1 || echo 0)"
  export EVD_OVERLAY
  { grep -sv '^EVD_OVERLAY=\|^EVD_TRY_COMPARE=\|^EVD_TRY_UPLOAD=\|^EVD_TRY_PUSH=\|^EVD_TRY_REVIEW=' .env
    echo "EVD_OVERLAY=$EVD_OVERLAY"; echo "EVD_TRY_COMPARE=$COMPARE"
    echo "EVD_TRY_UPLOAD=$UPLOAD"; echo "EVD_TRY_PUSH=$PUSH"
    echo "EVD_TRY_REVIEW=$REVIEW"; } > .env.tmp && mv .env.tmp .env
  echo "overlay: $EVD_OVERLAY   compare: $COMPARE   push JSON: $PUSH   upload to share: $UPLOAD"
}

overlay_options
URL="$(share_url)"
NAMES=()
[ -n "$URL" ] && mapfile -t NAMES < <(remote_clips "$URL")
NEXT="" PREFETCH=""
while true; do
  choice="${NEXT:-$(pick)}"
  NEXT=""
  [ -n "$choice" ] || break
  [ "$choice" = "$OTHER" ] && { choice="$(pick_file)"; [ -n "$choice" ] || continue; }
  [ -n "$PREFETCH" ] && wait "$PREFETCH" 2>/dev/null
  clip="$(fetch "$choice" "$URL")" || continue
  # Download the following clip while this one runs.
  following="$(next_clip "$choice")"
  PREFETCH=""
  [ -n "$following" ] && { fetch "$following" "$URL" >/dev/null 2>&1 & PREFETCH=$!; }
  RESULT=""
  run_one "$clip"
  log_result
  name="$(basename "${clip%.*}")"
  [ "$REVIEW" = 1 ] && review_clip "$name" "$clip"
  if has_window; then
    # "Next clip" runs the following one in the list. An extra button prints its label.
    quit=0
    buttons=(--extra-button="Pick another")
    is_test "$name" || buttons+=(--extra-button="Mark errors")
    echo "waiting for your choice in the Result window"
    while true; do
      # zenity reads the text as markup: escape &, < and >.
      answer="$(zenity --question --width=750 --title="Result" --cancel-label="Quit" \
        --ok-label="Next clip${following:+: $following}" "${buttons[@]}" \
        --text="$(sed 's/&/\&amp;/g; s/</\&lt;/g; s/>/\&gt;/g' <<< "$RESULT")" 2>/dev/null)"
      rc=$?
      case "$answer" in
        "Mark errors") review_clip "$name" "$clip" ;;
        "Pick another") break ;;
        *) if [ $rc -eq 0 ]; then NEXT="$following"; else quit=1; fi; break ;;
      esac
    done
    [ $quit -eq 0 ] || break
  else
    echo "$RESULT"
    if [ "$REVIEW" != 1 ]; then
      read -r -p "Mark errors on this clip? [y/N] " mark
      [ "$mark" = "y" ] && review_clip "$name" "$clip"
    fi
    read -r -p "Next clip? [y/N] " again
    [ "$again" = "y" ] || break
  fi
done
wait  # background uploads and downloads
echo "All results: outputs/feedback.md   C's scores: outputs/score.txt"
