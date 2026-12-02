#!/usr/bin/env bash
cd "$(dirname "$0")/../.." || exit 1
pkill -f "frontend/viewer/serve.py" 2>/dev/null || true
sleep 0.2
if [ -x ".venv/bin/python" ]; then
  exec .venv/bin/python frontend/viewer/serve.py "$@"
else
  exec python3 frontend/viewer/serve.py "$@"
fi
