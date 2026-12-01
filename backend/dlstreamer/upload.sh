#!/usr/bin/env bash
# Uploads one clip's results to the team share's /outputs/ folder, where C's scorer and D's review
# pick them up (team convention, DECISIONS.md 16:17). Videos never go in git.
#
#   bash backend/dlstreamer/upload.sh <output_dir> <clip>
#   bash backend/dlstreamer/upload.sh outputs/gst day_belfast_far      # after try.sh
#   bash backend/dlstreamer/upload.sh outputs day_belfast_far          # after ./run.sh
#
# Sends <clip>.mp4, <clip>.jsonl and <clip>.debug.jsonl (same names overwrite older uploads).
# The share link comes from EVD_CLIPS_SHARE in .env (try.sh asks for it once).
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
DIR="${1:?usage: upload.sh <output_dir> <clip>}"
CLIP="${2:?usage: upload.sh <output_dir> <clip>}"
URL="${EVD_CLIPS_SHARE:-$(grep -s '^EVD_CLIPS_SHARE=' "$ROOT/.env" | cut -d= -f2-)}"
[ -n "$URL" ] || { echo "upload: no share link (EVD_CLIPS_SHARE in .env); run try.sh once" >&2; exit 2; }

TOKEN="${URL##*/s/}"
TOKEN="${TOKEN%%[/?#]*}"
DAV="${URL%%/s/*}/public.php/webdav/outputs"

failed=0
for ext in mp4 jsonl debug.jsonl; do
  file="$DIR/$CLIP.$ext"
  [ -f "$file" ] || { echo "upload: missing $file" >&2; failed=1; continue; }
  if curl -sf -m 600 -u "$TOKEN:" -T "$file" "$DAV/$CLIP.$ext" -o /dev/null; then
    echo "uploaded $file -> share /outputs/$CLIP.$ext"
  else
    echo "upload: failed for $file" >&2
    failed=1
  fi
done
exit $failed
