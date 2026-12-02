"""Writes the two per-frame JSON files (docs/SPEC.md section 2), one line per frame."""
from __future__ import annotations

import json
import os

from ai.evd.types import FrameResult


class ResultWriters:
    def __init__(self, out_dir: str, clip: str):
        os.makedirs(out_dir, exist_ok=True)
        self.spec_path = os.path.join(out_dir, clip + ".jsonl")
        self.debug_path = os.path.join(out_dir, clip + ".debug.jsonl")
        self._spec = open(self.spec_path, "w", encoding="utf-8")
        self._debug = open(self.debug_path, "w", encoding="utf-8")

    def write(self, result: FrameResult) -> None:
        self._spec.write(json.dumps(result.to_spec(), separators=(",", ":")) + "\n")
        self._debug.write(json.dumps(result.to_debug(), separators=(",", ":")) + "\n")

    def flush(self) -> None:
        self._spec.flush()
        self._debug.flush()

    def close(self) -> None:
        self._spec.close()
        self._debug.close()
