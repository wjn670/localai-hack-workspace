#!/usr/bin/env bash
# Intel laptop: is the newest logic better, and fast enough? One command, no clicking.
#
#   bash backend/dlstreamer/check.sh       # every clip C or D marked that is in data/clips/
#   bash backend/dlstreamer/check.sh 3     # only the first 3 clips (a quick look)
#   bash backend/dlstreamer/check.sh backend/dlstreamer/lock_on.yaml      # also a third run with
#                                          # these settings on top of today's config, judged against "after"
#   EVD_SKIP_BEFORE=1 bash backend/dlstreamer/check.sh ...                # without the "before" run
#
# Pulls the newest code, runs the DL Streamer pipeline (iGPU) twice per clip: "before" with the
# review-mark changes and the CLIP check undone (before.yaml) and "after" with today's config, then scores both against
# C's and D's marks (backend/check_marks.py): real vehicles kept, false alerts left, FPS.
# Missing videos are downloaded from the team share (link in .env, asked once).
# Results: outputs/check/<logic>/{before,after}/ and report.txt; runs already done are skipped.
# The table also shows the previous check (an older logic version) as its first row.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"
LIMIT=0
EXTRA=""  # settings file for a third run ("after_<name>"), e.g. backend/dlstreamer/lock_on.yaml
for arg in "$@"; do
  case "$arg" in
    *.yaml) [ -f "$arg" ] || { echo "no such settings file: $arg"; exit 1; }; EXTRA="$arg" ;;
    *) LIMIT="$arg" ;;
  esac
done
RUNS=(before after)
[ "${EVD_SKIP_BEFORE:-0}" = 1 ] && RUNS=(after)  # EVD_SKIP_BEFORE=1: no "before" run (saves a third of the time)
[ -n "$EXTRA" ] && RUNS+=("after_$(basename "$EXTRA" .yaml)")

git pull --ff-only -q || echo "git pull failed: testing the code that is here"
git fetch -q origin backend
# The CLIP check (looks.enabled, on by default) needs its model; without it "after" runs without CLIP.
python3 backend/dlstreamer/fetch_clip_model.py || echo "WARNING: no CLIP model, runs are WITHOUT the CLIP check"
LOGIC="$(git rev-parse --short HEAD)"
OUT="outputs/check/$LOGIC"
mkdir -p "$OUT/marks" data/clips

# The marks (newest file per clip) from the backend branch, for the container (which has no git).
git ls-tree --name-only origin/backend results/feedback/ | grep '\.json$' | while read -r path; do
  git show "origin/backend:$path" > "$OUT/marks/$(basename "$path")"
done
mapfile -t CLIPS < <(ls "$OUT/marks" | sed 's/__.*//' | sort -u)
[ "$LIMIT" -gt 0 ] && CLIPS=("${CLIPS[@]:0:$LIMIT}")

URL="$(grep -s '^EVD_CLIPS_SHARE=' .env | cut -d= -f2-)"
download() {  # Nextcloud public share: WebDAV with the share token as login
  [ -n "$URL" ] || { read -r -p "Link to the shared clips folder (https://.../s/...): " URL
                     echo "EVD_CLIPS_SHARE=$URL" >> .env; }
  local token="${URL##*/s/}"
  token="${token%%[/?#]*}"
  echo "downloading $1.mp4 ..."
  curl -fsS -u "$token:" -o "data/clips/$1.part" "${URL%%/s/*}/public.php/webdav/clips/$1.mp4" \
    && mv "data/clips/$1.part" "data/clips/$1.mp4"
}

echo "logic $LOGIC, ${#CLIPS[@]} clips"
n=0
for clip in "${CLIPS[@]}"; do
  n=$((n + 1))
  video="data/clips/$clip.mp4"
  [ -f "$video" ] || download "$clip" || { echo "skip $clip: no video"; continue; }
  for run in "${RUNS[@]}"; do
    [ -f "$OUT/$run/$clip.debug.jsonl" ] && continue
    echo "=== $n/${#CLIPS[@]} $clip ($run) ==="
    case "$run" in
      before) EVD_CONFIG=backend/dlstreamer/before.yaml ./run.sh "$video" "$OUT/$run" ;;
      after) ./run.sh "$video" "$OUT/$run" ;;
      *) EVD_CONFIG="$EXTRA" ./run.sh "$video" "$OUT/$run" ;;
    esac > "$OUT/$run.$clip.log" 2>&1 || echo "   failed, see $OUT/$run.$clip.log"
  done
done

# The previous check (another logic version) is shown first, so the table also shows what changed since.
PREVIOUS="$(ls -dt outputs/check/*/after 2>/dev/null | grep -v "^$OUT/" | head -1)"
bash backend/dlstreamer/docker.sh python3 backend/check_marks.py $PREVIOUS "${RUNS[@]/#/$OUT/}" \
  --marks "$OUT/marks" | tee "$OUT/report.txt"
[ -n "$EXTRA" ] && echo "verdict = ${RUNS[-1]} ($EXTRA on top of today's config) against today's after"
[ -n "$PREVIOUS" ] && echo "first row = the previous check ($PREVIOUS)"
echo
echo "report: $OUT/report.txt   videos: $OUT/after/<clip>.mp4"
