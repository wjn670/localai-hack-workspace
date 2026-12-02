#!/usr/bin/env bash
# Intel laptop: the jury run on one video, plus how fast it is on every device. One command:
#
#   bash backend/dlstreamer/demo.sh                      # default clip (fisheye_ny_ems)
#   bash backend/dlstreamer/demo.sh night_ambulance_trafficjam
#   bash backend/dlstreamer/demo.sh /path/to/any.mp4     # e.g. the organisers' video
#
# 1. the jury run: ./run.sh exactly as the jury would start it (DL Streamer, detector on the iGPU)
#    -> annotated MP4 + spec JSONL, checked against the contract (one line per frame, right keys)
# 2. speed: the same video through the DL Streamer pipeline with the detector on CPU, GPU and NPU
#    (CLIP check on the NPU, as configured), and GPU without the CLIP check for comparison
# 3. a table: frames, processing FPS, real-time factor, alert frames, devices
# Report: outputs/demo/<logic>/report.txt. A clip name not in data/clips/ is fetched from the share.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"
ARG="${1:-fisheye_ny_ems}"

if [ -f "$ARG" ]; then
  VIDEO="$(realpath "$ARG")"
else
  VIDEO="$ROOT/data/clips/$ARG.mp4"
  if [ ! -f "$VIDEO" ]; then
    URL="$(grep -s '^EVD_CLIPS_SHARE=' .env | cut -d= -f2-)"
    [ -n "$URL" ] || { echo "no $VIDEO and no EVD_CLIPS_SHARE in .env"; exit 1; }
    token="${URL##*/s/}"; token="${token%%[/?#]*}"
    echo "downloading $ARG.mp4 ..."
    mkdir -p data/clips
    curl -fsS -u "$token:" -o "$VIDEO.part" "${URL%%/s/*}/public.php/webdav/clips/$ARG.mp4" \
      && mv "$VIDEO.part" "$VIDEO" || { echo "cannot download $ARG.mp4"; exit 1; }
  fi
fi
CLIP="$(basename "${VIDEO%.*}")"
LOGIC="$(git rev-parse --short HEAD)"
OUT="outputs/demo/$LOGIC"
mkdir -p "$OUT"
echo "logic $LOGIC ($(git rev-parse --abbrev-ref HEAD)), video $VIDEO"
# The CLIP check (looks.enabled, on by default) needs its model; without it the runs go on without CLIP.
python3 backend/dlstreamer/fetch_clip_model.py || echo "WARNING: no CLIP model, the runs below are WITHOUT the CLIP check"

timed() {  # timed <name> <command...>: runs it, keeps its log and wall time
  local name="$1"; shift
  local start status
  mkdir -p "$OUT/$name"  # before docker, or the container's mount creates it owned by root
  start=$(date +%s%N)
  "$@" > "$OUT/$name.log" 2>&1
  status=$?
  echo "$name $(( ($(date +%s%N) - start) / 1000000 ))" >> "$OUT/times.txt"  # milliseconds
  [ $status -eq 0 ] || echo "   $name failed (exit $status), see $OUT/$name.log"
}
: > "$OUT/times.txt"

echo "=== 1/3 jury run: ./run.sh (DL Streamer, detector on GPU) ==="
timed jury ./run.sh "$VIDEO" "$OUT/jury"

echo "=== 2/3 speed per device ==="
RUNS=(jury)
for dev in CPU GPU NPU; do
  echo "   detector on $dev"
  timed "$dev" env EVD_DEVICE="$dev" EVD_INPUT_DIR="$(dirname "$VIDEO")" EVD_OUTPUT_DIR="$ROOT/$OUT/$dev" \
    bash backend/dlstreamer/docker.sh bash backend/dlstreamer/pipeline.sh "/input/$(basename "$VIDEO")" /output
  RUNS+=("$dev")
done
echo "   detector on GPU, without the CLIP check"
timed GPU_noCLIP env EVD_DEVICE=GPU EVD_CONFIG=backend/dlstreamer/no_clip.yaml \
  EVD_INPUT_DIR="$(dirname "$VIDEO")" EVD_OUTPUT_DIR="$ROOT/$OUT/GPU_noCLIP" \
  bash backend/dlstreamer/docker.sh bash backend/dlstreamer/pipeline.sh "/input/$(basename "$VIDEO")" /output
RUNS+=(GPU_noCLIP)

echo "=== 3/3 results ==="
python3 - "$OUT" "$CLIP" "${RUNS[@]}" <<'EOF' | tee "$OUT/report.txt"
import json, statistics, sys
from pathlib import Path

out, clip, runs = Path(sys.argv[1]), sys.argv[2], sys.argv[3:]
times = {k: int(v) / 1000.0 for k, v in (line.split() for line in (out / "times.txt").read_text().splitlines() if line.strip())}
video = out / "jury" / (clip + ".mp4")
print("clip %s" % clip)
print("%-9s %7s %9s %10s %9s %8s  %s" % ("run", "frames", "proc FPS", "real time", "wall s", "alerts", "devices"))
video_fps = 0.0
for run in runs:
    debug, spec = out / run / (clip + ".debug.jsonl"), out / run / (clip + ".jsonl")
    if not debug.is_file():
        print("%-9s  no output (see %s/%s.log)" % (run, out, run))
        continue
    rows = [json.loads(line) for line in debug.open(encoding="utf-8")]
    fps = [r["fps"] for r in rows if r.get("fps", 0) > 0]
    proc = statistics.median(fps) if fps else 0.0
    if not video_fps and len(rows) > 1 and rows[-1]["t"] > 0:
        video_fps = (len(rows) - 1) / rows[-1]["t"]
    alerts = sum(1 for r in rows if r["emergency_active"])
    devices = ", ".join("%s: %s" % kv for kv in rows[-1].get("devices", {}).items())
    print("%-9s %7d %9.1f %9.1fx %9.1f %8d  %s" % (run, len(rows), proc, proc / video_fps if video_fps else 0.0,
                                                 float(times.get(run, 0)), alerts, devices))
    if run == "jury":
        spec_rows = [json.loads(line) for line in spec.open(encoding="utf-8")] if spec.is_file() else []
        ok = len(spec_rows) == len(rows) and all(set(r) == {"emergency_active", "vehicles"} for r in spec_rows) \
            and all(set(v) <= {"confidence", "box_2d", "lightbar_box_2d"} for r in spec_rows for v in r["vehicles"])
        jury = (len(rows), alerts, ok)
print()
if video_fps:
    print("video %.1f fps; real time = processing FPS / video FPS (1.0x = keeps up live)" % video_fps)
if "jury" in runs and (out / "jury" / (clip + ".debug.jsonl")).is_file():
    n, a, ok = jury
    print("jury run: %d frames, emergency active in %d (%.0f%%), spec JSONL %s" % (n, a, 100.0 * a / max(n, 1),
                                                                               "OK" if ok else "WRONG"))
    print("annotated video: %s" % video)
print("wall s = whole command incl. container start and H.264 writing")
EOF

# Show the jury video right away (EVD_NO_OPEN=1 to skip, e.g. over ssh).
VIDEO_OUT="$OUT/jury/$CLIP.mp4"
if [ -f "$VIDEO_OUT" ] && [ "${EVD_NO_OPEN:-0}" != 1 ] && [ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ] \
    && command -v xdg-open > /dev/null; then
  xdg-open "$VIDEO_OUT" > /dev/null 2>&1 &
fi
