#!/usr/bin/env bash
# Intel laptop, one command: does a certainty lock on top of today's logic (CLIP gate on) help?
#
#   bash backend/dlstreamer/clip_lock.sh        # every marked clip
#   bash backend/dlstreamer/clip_lock.sh 5      # only the first 5 marked clips (a quick look)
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

echo "=== 1/3 DL Streamer runs (today's config, CLIP gate on) ==="
EVD_SKIP_BEFORE=1 bash backend/dlstreamer/check.sh "$LIMIT"

LOGIC="$(git rev-parse --short HEAD)"
OUT="outputs/check/$LOGIC"
RUN="$OUT/after"
ls "$RUN"/*.debug.jsonl > /dev/null 2>&1 || { echo "no results in $RUN: see $OUT/*.log"; exit 1; }
grep -q '"looks model"' "$RUN"/*.debug.jsonl \
  || echo "WARNING: the run never used the CLIP model (see $OUT/after.*.log)"

echo "=== 2/3 lock simulation ==="
VARIANTS=("in=0.8,in_s=1.5" "in=0.8,in_s=2.5" "in=0.7,in_s=2.0" "in=0.6,in_s=2.0" "in=0.9,in_s=1.0"
          "in=0.8,in_s=1.5,keep=0.5")
rm -rf "$OUT/sim"
mapfile -t SIMS < <(python3 scratch/lock_sim.py "$RUN" "$OUT/sim" "${VARIANTS[@]}" | tr -d '\r')

echo "=== 3/3 scores ==="
bash backend/dlstreamer/docker.sh python3 backend/check_marks.py "$RUN" "${SIMS[@]}" \
  --marks "$OUT/marks" --against after | tee "$OUT/clip_lock_report.txt"
echo
echo "rows: after = today's logic (CLIP gate on), sim_* = + lock (in = certainty to lock, in_s = seconds"
echo "it must last, keep = certainty below which it unlocks after 1 s)"
echo "report: $OUT/clip_lock_report.txt"
