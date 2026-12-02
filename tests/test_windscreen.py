"""Light fixed to our own camera (windscreen reflection, bonnet) never alerts."""
from ai.evd.config import load_config
from ai.evd.pipeline import Pipeline
from ai.evd.types import VehicleResult
from ai.evd.windscreen import LampAnchor

CFG = load_config()["windscreen"]


def run_anchor(lamp_moves: bool, box_speed: float = 200.0):
    anchor, follow = LampAnchor(CFG), None
    for i in range(45):  # 1.5 s at 30 fps
        t = i / 30.0
        x = 100.0 + box_speed * t
        box = (x, 100.0, x + 100.0, 180.0)
        lx = x + 40.0 if lamp_moves else 140.0
        follow = anchor.update(t, box, (lx, 100.0, lx + 20.0, 110.0))
    return follow


def test_lamps_on_the_vehicle_follow_it():
    assert run_anchor(lamp_moves=True) > 0.9


def test_lamps_standing_still_while_the_vehicle_moves_are_a_reflection():
    assert run_anchor(lamp_moves=False) < CFG["anchor_min_follow"]


def test_no_verdict_while_the_vehicle_hardly_moves():
    assert run_anchor(lamp_moves=False, box_speed=5.0) is None


def vehicle(box, bar, type_score=0.0):
    return VehicleResult(track_id=1, box=box, confidence=0.9, state="CONFIRMED", det_score=0.8,
                         lightbar_box=bar, type_score=type_score)


def test_low_lamps_bonnet_and_huge_unrecognised_boxes_never_alert():
    p = Pipeline(load_config(overrides={"looks": {"enabled": False}}), type_detector=object())
    w, h = 1280, 720
    roof = vehicle((500, 300, 700, 450), (560, 300, 640, 320))
    assert p._not_a_vehicle_ahead(roof, None, w, h) is None
    bonnet_glint = vehicle((300, 400, 900, 715), (580, 660, 620, 680))
    assert "low in the frame" in p._not_a_vehicle_ahead(bonnet_glint, None, w, h)
    assert "windscreen" in p._not_a_vehicle_ahead(roof, 0.1, w, h)
    building = vehicle((0, 0, 800, 500), (300, 100, 400, 140))
    assert "building" in p._not_a_vehicle_ahead(building, None, w, h)
    big_ambulance = vehicle((0, 0, 800, 500), (300, 100, 400, 140), type_score=0.8)
    assert p._not_a_vehicle_ahead(big_ambulance, None, w, h) is None
