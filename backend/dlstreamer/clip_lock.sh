#!/usr/bin/env bash
# Intel laptop, one command: does A's CLIP gate plus a certainty lock beat today's logic?
#
#   git fetch -q origin && git checkout lock && git pull --ff-only -q && bash backend/dlstreamer/clip_lock.sh
#   bash backend/dlstreamer/clip_lock.sh 5      # only the first 5 marked clips (a quick look)
#
# 1. copies the CLIP model from the team share if it is missing (fetch_clip_model.py)
# 2. DL Streamer on every marked clip: "after" (today's config) and "after_clip_gate" (clip_gate.yaml),
#    via check.sh, without the "before" run; videos missing here come from the share
# 3. simulates a certainty lock on the gate run (scratch/lock_sim.py): lock after a long high
#    certainty, unlock only after a long low one; the gate's hard rules always win
# 4. scores everything against C's and D's marks, each row judged against the gate run
# Report: outputs/check/<logic>/clip_lock_report.txt. Runs already done are skipped on a rerun.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"
LIMIT="${1:-0}"

echo "=== 1/4 CLIP model ==="
python3 backend/dlstreamer/fetch_clip_model.py || exit 1

echo "=== 2/4 DL Streamer runs (today's config and the CLIP gate) ==="
EVD_SKIP_BEFORE=1 bash backend/dlstreamer/check.sh "$LIMIT" backend/dlstreamer/clip_gate.yaml

LOGIC="$(git rev-parse --short HEAD)"
OUT="outputs/check/$LOGIC"
GATE="$OUT/after_clip_gate"
ls "$GATE"/*.debug.jsonl > /dev/null 2>&1 || { echo "no gate results in $GATE: see $OUT/*.log"; exit 1; }
grep -q '"looks model"' "$GATE"/*.debug.jsonl \
  || echo "WARNING: the gate run never used the CLIP model (see $OUT/after_clip_gate.*.log)"

echo "=== 3/4 lock simulation on the gate run ==="
VARIANTS=("in=0.8,in_s=1.5" "in=0.8,in_s=2.5" "in=0.7,in_s=2.0" "in=0.6,in_s=2.0" "in=0.9,in_s=1.0"
          "in=0.8,in_s=1.5,keep=0.5")
rm -rf "$OUT/sim"
mapfile -t SIMS < <(python3 scratch/lock_sim.py "$GATE" "$OUT/sim" "${VARIANTS[@]}" | tr -d '\r')

echo "=== 4/4 scores ==="
bash backend/dlstreamer/docker.sh python3 backend/check_marks.py "$OUT/after" "$GATE" "${SIMS[@]}" \
  --marks "$OUT/marks" --against after_clip_gate | tee "$OUT/clip_lock_report.txt"
echo
echo "rows: after = today's logic, after_clip_gate = CLIP gate, sim_* = gate + lock (in = certainty"
echo "to lock, in_s = seconds it must last, keep = certainty below which it unlocks after 1 s)"
echo "report: $OUT/clip_lock_report.txt"
