"""Vehicle lock (ai/evd/lock.py, team/LOCK_PLAN.md) on synthetic scenes with a known answer."""
import json

from ai.evd.config import load_config
from ai.evd.pipeline import Pipeline
from ai.evd.tracker import iou
from ai.evd.types import Detection
from ai.tools.make_synthetic import BLUE, RED, Lamp, Vehicle, moving_box, render

T_ON, T_OFF, DURATION, FPS = 2.0, 5.5, 8.0, 30.0
LOCK_ON = {"lock": {"enabled": True}}


def run(cfg, hide=None, **kwargs):
    """hide(t, truth_item) -> True drops that vehicle's detection (occlusion, missed detection)."""
    pipeline = Pipeline(cfg)
    rows = []
    for t, frame, truth in render("day", FPS, DURATION, (640, 360), T_ON, T_OFF, **kwargs):
        dets = [Detection(tuple(g["det_box"]), 0.9, 2, g["kind"]) for g in truth if not (hide and hide(t, g))]
        rows.append((t, pipeline.process_frame(frame, t, dets), truth))
    return pipeline, rows


def on_vehicle(result, box, locked_only=False):
    return [v for v in result.vehicles if iou(v.box, box) > 0.3 and (v.locked or not locked_only)]


def bar(hz, phase=0.0, colours=(BLUE, RED)):
    return [Lamp((0.12, -0.09, 0.32, 0.09), colours[0], hz, phase, 0.5, T_ON, T_OFF),
            Lamp((0.56, -0.09, 0.32, 0.09), colours[1], hz, phase + 0.5, 0.5, T_ON, T_OFF)]


def test_lock_is_on_by_default():
    assert Pipeline(load_config()).lock is not None


def test_lock_off_changes_nothing_in_the_output():
    pipeline, rows = run(load_config(overrides={"lock": {"enabled": False}}))
    assert pipeline.lock is None
    for _, result, _ in rows:
        for v in json.loads(json.dumps(result.to_debug()))["vehicles"]:
            assert v["locked"] is False and v["lock_left_s"] == 0.0
        assert set(result.to_spec()) == {"emergency_active", "vehicles"}  # spec JSONL unchanged


def test_occlusion_alert_off_while_hidden_and_back_at_once():
    cfg = load_config(overrides=LOCK_ON)
    hide_from, hide_to = 4.2, 5.2
    _, rows = run(cfg, hide=lambda t, g: g["kind"] == "ambulance" and hide_from <= t < hide_to)
    amb = lambda truth: next(g["box"] for g in truth if g["kind"] == "ambulance")  # noqa: E731
    assert any(on_vehicle(r, amb(tr), locked_only=True) for t, r, tr in rows if t < hide_from), "never locked"
    unseen = cfg["lock"]["unseen_s"] + 1.0 / FPS + 1e-6
    late = [t for t, r, tr in rows if hide_from + unseen < t < hide_to and on_vehicle(r, amb(tr))]
    assert not late, "alert hangs in the air while the ambulance is hidden: %s" % late[:3]
    back = next(r for t, r, tr in rows if t >= hide_to)
    assert on_vehicle(back, amb(rows[[t for t, _, _ in rows].index(next(t for t, _, _ in rows if t >= hide_to))][2])), \
        "not alerted in the first frame after it is seen again"


def test_lights_off_goes_quiet():
    cfg = load_config(overrides=LOCK_ON)
    _, rows = run(cfg)
    assert any(r.vehicles and r.vehicles[0].locked for t, r, _ in rows if t < T_OFF)
    late = [t for t, r, _ in rows if r.emergency_active and t > T_OFF + cfg["lock"]["dark_s"] + 0.5]
    assert not late, "still alerted %.2f s after the lights went off" % (late[-1] - T_OFF)


def _with_neighbour(width, height, duration, t_on, t_off, hz, blue_only):
    """The ambulance and a car right beside it whose body reflects the beacon: same rhythm, dimmer."""
    dim_blue, dim_red = tuple(int(c * 0.3) for c in BLUE), tuple(int(c * 0.3) for c in RED)
    return [
        Vehicle(1, "ambulance", (235, 235, 235), moving_box(width, height, duration, 0.45, 0.80, 0.22, 0.45, 0.82, 0.24),
                bar(hz), emergency=True, stripe=(30, 30, 200)),
        Vehicle(2, "reflecting_car", (90, 90, 95), moving_box(width, height, duration, 0.75, 0.80, 0.20, 0.75, 0.82, 0.21),
                [Lamp((0.05, 0.15, 0.30, 0.20), dim_blue, hz, 0.0, 0.5, t_on, t_off),
                 Lamp((0.60, 0.15, 0.30, 0.20), dim_red, hz, 0.5, 0.5, t_on, t_off)]),
    ]


def test_reflection_never_locks_nor_alerts_after_the_lock():
    _, rows = run(load_config(overrides=LOCK_ON), vehicles=_with_neighbour)
    first_lock = None
    for t, r, truth in rows:
        car = next(g["box"] for g in truth if g["kind"] == "reflecting_car")
        amb = next(g["box"] for g in truth if g["kind"] == "ambulance")
        assert not on_vehicle(r, car, locked_only=True), "the reflecting car was locked at %.2f s" % t
        if first_lock is not None and t > first_lock + 0.5 / FPS:  # penalties use the previous frame's locks
            assert not on_vehicle(r, car), "the reflecting car alerted at %.2f s, after the ambulance locked" % t
        if first_lock is None and on_vehicle(r, amb, locked_only=True):
            first_lock = t
    assert first_lock is not None



def _convoy(width, height, duration, t_on, t_off, hz, blue_only):
    """Two ambulances side by side, each with its own rhythm."""
    return [
        Vehicle(1, "ambulance", (235, 235, 235), moving_box(width, height, duration, 0.30, 0.80, 0.20, 0.30, 0.82, 0.22),
                bar(hz), emergency=True, stripe=(30, 30, 200)),
        Vehicle(2, "ambulance2", (235, 235, 235), moving_box(width, height, duration, 0.70, 0.80, 0.20, 0.70, 0.82, 0.22),
                bar(2.7, 0.25), emergency=True, stripe=(30, 30, 200)),
    ]


def test_convoy_both_ambulances_alerted():
    _, rows = run(load_config(overrides=LOCK_ON), vehicles=_convoy)
    both = 0
    for t, r, truth in rows:
        boxes = [g["box"] for g in truth]
        if T_ON + 1.5 <= t < T_OFF and all(on_vehicle(r, b) for b in boxes):
            both += 1
    assert both >= 0.7 * (T_OFF - T_ON - 1.5) * FPS, "both ambulances alerted in only %d frames" % both


def test_ordinary_cars_never_lock():
    _, rows = run(load_config(overrides=LOCK_ON))
    for t, r, truth in rows:
        for g in truth:
            if g["kind"] != "ambulance":
                assert not on_vehicle(r, g["box"], locked_only=True), "%s locked at %.2f s" % (g["kind"], t)


def test_box_on_the_locked_vehicle_is_not_a_neighbour():
    """A second track on the locked vehicle itself is never slowed; a car beside it is (when in its rhythm)."""
    from ai.evd.lock import LockManager, _Lock, _same_vehicle
    from ai.evd.types import VehicleResult
    cfg = load_config(overrides=LOCK_ON)
    manager = LockManager(cfg)
    lock = _Lock()
    lock.locked, lock.last_box = True, (100.0, 100.0, 300.0, 250.0)
    manager._prev = {1: lock}
    same_overlap = manager.c["same_overlap"]
    twin = (110.0, 105.0, 290.0, 245.0)
    assert _same_vehicle(twin, lock.last_box, same_overlap)
    assert _same_vehicle((0.0, 0.0, 600.0, 400.0), lock.last_box, same_overlap)  # a box holding the locked one
    assert not _same_vehicle((330.0, 100.0, 520.0, 250.0), lock.last_box, same_overlap)  # a car beside it
    vehicle = VehicleResult(track_id=2, box=twin, confidence=0.5, state="SUSPECT")
    assert manager.divisors([vehicle], {}) == {}  # not slowed
