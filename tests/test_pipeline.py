"""Behaviour of the decision logic on synthetic scenes with a known answer.

The scenes hold one flashing ambulance and four traps (turn signal, brake lights,
ambulance with lights off, billboard). Vehicle boxes come from the scene itself, with
detector-like jitter, so these tests need no model.
"""
import json

import numpy as np
import pytest

from ai.evd.config import load_config
from ai.evd.pipeline import Pipeline
from ai.evd.tracker import iou
from ai.evd.types import Detection
from ai.tools.make_synthetic import render

T_ON, T_OFF, DURATION = 2.0, 5.5, 8.0
MAX_ALERT_DELAY_S = 0.6  # time from the first flash to emergency_active
MAX_RELEASE_S = 1.5  # time from the last flash to emergency_active going false


def run_scene(scene="day", fps=30.0, size=(640, 360), lock=False, **kwargs):
    """Runs the pipeline on a synthetic scene with the scene's own boxes as detections.
    `lock`: with the vehicle lock (ai/evd/lock.py) switched on; every behaviour test runs both ways."""
    # Drawn scenes: CLIP (ai/evd/looks.py) cannot recognise a drawn rectangle as an ambulance, so it is off
    # here; tests/test_looks.py covers it.
    pipeline = Pipeline(load_config(overrides={"lock": {"enabled": lock}, "looks": {"enabled": False}}), detector=None)
    rows = []
    for t, frame, truth in render(scene, fps, DURATION, size, T_ON, T_OFF, **kwargs):
        detections = [Detection(tuple(g["det_box"]), 0.9, 2, g["kind"]) for g in truth]
        rows.append((t, pipeline.process_frame(frame, t, detections), truth))
    return rows


@pytest.fixture(scope="module", params=[False, True], ids=["lock_off", "lock_on"])
def day(request):
    return run_scene("day", lock=request.param)


def test_json_contract(day):
    for _, result, _ in day:
        spec = result.to_spec()
        json.dumps(spec)
        assert set(spec) == {"emergency_active", "vehicles"}
        assert isinstance(spec["emergency_active"], bool)
        if not spec["emergency_active"]:
            assert spec["vehicles"] == []
            continue
        assert spec["vehicles"]
        for vehicle in spec["vehicles"]:
            assert set(vehicle) <= {"confidence", "box_2d", "lightbar_box_2d"}
            assert 0.0 <= vehicle["confidence"] <= 1.0
            for key in ("box_2d", "lightbar_box_2d"):
                if key in vehicle:
                    x1, y1, x2, y2 = vehicle[key]
                    assert all(isinstance(v, int) for v in vehicle[key])
                    assert 0 <= x1 < x2 <= result.width and 0 <= y1 < y2 <= result.height


def test_debug_json_matches_spec(day):
    for _, result, _ in day:
        debug = result.to_debug()
        json.dumps(debug)
        assert debug["emergency_active"] == result.to_spec()["emergency_active"]
        assert len(debug["vehicles"]) == len(result.to_spec()["vehicles"])


@pytest.mark.parametrize("lock", [False, True], ids=["lock_off", "lock_on"])
@pytest.mark.parametrize("scene,fps,blue_only,size", [
    ("day", 30.0, False, (640, 360)),
    ("day", 15.0, False, (640, 360)),
    ("day", 25.0, True, (640, 360)),
    ("day", 60.0, False, (640, 360)),
    ("day", 30.0, False, (1280, 720)),
    ("night", 30.0, False, (640, 360)),
    ("night", 15.0, True, (640, 360)),
    ("night", 25.0, True, (1280, 720)),
])
def test_alert_timing_and_traps(scene, fps, blue_only, size, lock):
    rows = run_scene(scene, fps, size, lock=lock, blue_only=blue_only)
    active = [(t, result.emergency_active) for t, result, _ in rows]

    false_alarms = [t for t, on in active if on and t < T_ON]
    assert not false_alarms, "alert before any light flashed (traps): %s" % false_alarms[:5]

    first = next((t for t, on in active if on), None)
    assert first is not None, "the flashing ambulance was never detected"
    assert first - T_ON <= MAX_ALERT_DELAY_S, "alert came %.2f s after the first flash" % (first - T_ON)

    dropped = [t for t, on in active if not on and first <= t < T_OFF]
    assert not dropped, "alert flickered off while the lights were flashing: %s" % dropped[:5]

    late = [t for t, on in active if on and t > T_OFF + MAX_RELEASE_S]
    assert not late, "alert still on %.2f s after the lights stopped" % (late[-1] - T_OFF)


def test_alert_is_on_the_ambulance_only(day):
    for _, result, truth in day:
        ambulance = next(g for g in truth if g["kind"] == "ambulance")
        for vehicle in result.vehicles:
            assert iou(vehicle.box, ambulance["box"]) > 0.5, "alert on the wrong vehicle"


def test_lightbar_box_covers_the_lamps(day):
    overlaps = []
    for t, result, truth in day:
        if T_ON + 1.0 <= t <= T_OFF - 0.2:
            ambulance = next(g for g in truth if g["kind"] == "ambulance")
            assert result.vehicles and result.vehicles[0].lightbar_box is not None
            overlaps.append(iou(result.vehicles[0].lightbar_box, ambulance["lightbar_box"]))
    assert np.median(overlaps) > 0.4, "lightbar box is off: median IoU %.2f" % np.median(overlaps)


def test_details_for_the_viewer(day):
    """Flash rate, colours, motion and one stable track ID for the ambulance."""
    confirmed = [result.vehicles[0] for t, result, _ in day if T_ON + 1.0 <= t <= T_OFF - 0.2]
    assert len({v.track_id for v in confirmed}) == 1
    assert 3.0 <= np.median([v.flash_hz for v in confirmed]) <= 5.0  # the scene flashes at 4 Hz
    assert set(confirmed[-1].colors) == {"blue", "red"}
    assert confirmed[-1].motion == "approaching"
    assert confirmed[-1].confidence > 0.6


def test_no_vehicles_no_alert():
    pipeline = Pipeline(load_config(overrides={"looks": {"enabled": False}}), detector=None)
    frame = np.zeros((90, 160, 3), np.uint8)
    for i in range(10):
        result = pipeline.process_frame(frame, i / 30.0, [])
        assert result.to_spec() == {"emergency_active": False, "vehicles": []}
