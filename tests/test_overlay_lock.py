"""Overlay shows "LOCKED" on a locked emergency vehicle (team/LOCK_PLAN.md), and only there."""
import numpy as np

from ai.evd.config import load_config
from ai.evd.types import CONFIRMED, HOLD, FrameResult, VehicleResult
from backend.app import overlay


def _labels(monkeypatch, vehicles):
    drawn = []
    real_text = overlay._text

    def spy(frame, text, *args, **kwargs):
        drawn.append(text)
        return real_text(frame, text, *args, **kwargs)

    monkeypatch.setattr(overlay, "_text", spy)
    frame = np.zeros((360, 640, 3), np.uint8)
    res = FrameResult(frame=0, t=0.0, width=640, height=360, emergency_active=True, vehicles=vehicles)
    overlay.Overlay(load_config()).draw(frame, res)
    return [t for t in drawn if t.startswith("EMERGENCY ") and "ACTIVE" not in t]


def _vehicle(track_id, state, locked=None):
    v = VehicleResult(track_id=track_id, box=(100.0 + 200 * track_id, 150.0, 250.0 + 200 * track_id, 260.0),
                      confidence=0.8, state=state, flash_hz=3.0, colors=["blue"])
    if locked is not None:
        v.locked = locked  # a plain attribute until ai/evd/types.py has the field
    return v


def test_locked_vehicle_says_locked(monkeypatch):
    labels = _labels(monkeypatch, [_vehicle(0, HOLD, locked=True), _vehicle(1, CONFIRMED, locked=False)])
    assert len(labels) == 2
    assert "LOCKED" in labels[0]
    assert "LOCKED" not in labels[1]


def test_vehicle_without_the_field_draws_as_before(monkeypatch):
    labels = _labels(monkeypatch, [_vehicle(0, CONFIRMED)])
    assert labels == ["EMERGENCY 80% | 3.0 Hz blue"]
