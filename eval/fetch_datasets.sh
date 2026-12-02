#!/usr/bin/env bash
# Download and unpack training datasets from this GitHub repo's `datasets-v1` Release into `datasets/`.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
mkdir -p "$ROOT/datasets"

echo "Downloading datasets-v1 from GitHub Release into datasets/..."
gh release download datasets-v1 --repo wjn670/localai-hack-workspace -D "$ROOT/datasets" --clobber

echo "Unpacking archives into datasets/..."
tar xzf "$ROOT/datasets/ev_dashcam_v1_crops.tar.gz" -C "$ROOT/datasets"
tar xzf "$ROOT/datasets/ev_dashcam_v1_lamps.tar.gz" -C "$ROOT/datasets"
tar xzf "$ROOT/datasets/ev_external_v1.tar.gz" -C "$ROOT/datasets"

echo "Done! Ready in:"
echo "  $ROOT/datasets/ev_dashcam_v1"
echo "  $ROOT/datasets/ev_external_v1"
