#!/usr/bin/env bash
# Intel laptop, one command: does a certainty lock on top of today's logic (CLIP gate on) help?
#
#   bash backend/dlstreamer/clip_lock.sh        # every marked clip
#   bash backend/dlstreamer/clip_lock.sh 5      # only the first 5 marked clips (a quick look)
#   EVD_REUSE=79ea5c4 bash backend/dlstreamer/clip_lock.sh   # no new runs: simulate on outputs/check/79ea5c4/
#
# 1. DL Streamer on the marked clips with today's config ("after", CLIP gate on), via check.sh,
#    without the "before" run; the CLIP model and missing videos come from the team share
# 2. simulates a certainty lock on that run (scratch/lock_sim.py): lock after a long high
#    certainty, unlock only after a long low one; the hard rules (CLIP "ordinary", bonnet...) always win
# 3. scores everything against C's and D's marks, each lock variant judged against "after"
# Report: outputs/check/<logic>/clip_lock_report.txt. Runs already done are skipped on a rerun.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"
LIMIT="${1:-0}"

if [ -n "${EVD_REUSE:-}" ]; then
  echo "=== 1/3 reusing the runs in outputs/check/$EVD_REUSE ==="
  OUT="outputs/check/$EVD_REUSE"
else
  echo "=== 1/3 DL Streamer runs (today's config, CLIP gate on) ==="
  EVD_SKIP_BEFORE=1 bash backend/dlstreamer/check.sh "$LIMIT"
  OUT="outputs/check/$(git rev-parse --short HEAD)"
fi
RUN="$OUT/after"
ls "$RUN"/*.debug.jsonl > /dev/null 2>&1 || { echo "no results in $RUN: see $OUT/*.log"; exit 1; }
grep -q '"looks model"' "$RUN"/*.debug.jsonl \
  || echo "WARNING: the run never used the CLIP model (see $OUT/after.*.log)"

echo "=== 2/3 lock simulation ==="
# clip_mem = CLIP memory (s): once CLIP saw an emergency vehicle, it is not blocked as "ordinary" for
# that long; in=1.1 = no certainty lock (memory alone)
VARIANTS=("in=1.1,clip_mem=3" "in=1.1,clip_mem=10" "in=1.1,clip_mem=1e9"
          "in=0.8,in_s=1.5" "in=0.8,in_s=1.5,clip_mem=10" "in=0.8,in_s=1.5,clip_mem=1e9")
rm -rf "$OUT/sim"
mapfile -t SIMS < <(python3 scratch/lock_sim.py "$RUN" "$OUT/sim" "${VARIANTS[@]}" | tr -d '\r')

echo "=== 3/3 scores ==="
bash backend/dlstreamer/docker.sh python3 backend/check_marks.py "$RUN" "${SIMS[@]}" \
  --marks "$OUT/marks" --against after | tee "$OUT/clip_lock_report.txt"
echo
echo "rows: after = today's logic (CLIP gate on), sim_* = + lock (in = certainty to lock, in_s = seconds"
echo "it must last, keep = certainty below which it unlocks after 1 s, clip_mem = seconds a vehicle"
echo "CLIP once called an emergency vehicle is not blocked as ordinary; 1e9 = for its whole life)"
echo "report: $OUT/clip_lock_report.txt"
