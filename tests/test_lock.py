"""Vehicle lock (ai/evd/lock.py, team/LOCK_PLAN.md) on synthetic scenes with a known answer."""
import json

from ai.evd.config import load_config
from ai.evd.pipeline import Pipeline
from ai.evd.types import Detection
from ai.tools.make_synthetic import render

T_ON, T_OFF, DURATION = 2.0, 5.5, 8.0


def run(cfg, **kwargs):
    pipeline = Pipeline(cfg)
    rows = []
    for t, frame, truth in render("day", 30.0, DURATION, (640, 360), T_ON, T_OFF, **kwargs):
        dets = [Detection(tuple(g["det_box"]), 0.9, 2, g["kind"]) for g in truth]
        rows.append((t, pipeline.process_frame(frame, t, dets), truth))
    return pipeline, rows


def test_lock_off_is_todays_behaviour():
    pipeline, rows = run(load_config())
    assert pipeline.lock is None
    for _, result, _ in rows:
        for v in json.loads(json.dumps(result.to_debug()))["vehicles"]:
            assert v["locked"] is False and v["lock_left_s"] == 0.0
        assert set(result.to_spec()) == {"emergency_active", "vehicles"}  # spec JSONL unchanged
