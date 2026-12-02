"""The "looks like an emergency vehicle" check (ai/evd/looks.py) and how the pipeline uses it."""
import numpy as np
import pytest

from ai.evd import pipeline as pipeline_module
from ai.evd.config import load_config, resolve_path
from ai.evd.looks import LooksModel, crop, prepare
from ai.evd.pipeline import Pipeline
from ai.evd.types import Detection
from ai.tools.make_synthetic import render

T_ON, T_OFF = 2.0, 5.5


def test_prepare_gives_one_clip_input():
    for h, w in [(40, 90), (300, 120), (224, 224)]:
        x = prepare(np.random.default_rng(0).integers(0, 255, (h, w, 3), dtype=np.uint8))
        assert x.shape == (3, 224, 224) and x.dtype == np.float32


def test_crop_adds_margin_and_stays_in_frame():
    frame = np.zeros((100, 200, 3), np.uint8)
    assert crop(frame, (10, 10, 50, 40), 0.15).shape[:2] == (39, 52)
    assert crop(frame, (190, 90, 260, 140), 0.15).shape[:2] == (18, 21)  # clipped at the frame edge


def test_switched_off_or_missing_model_means_no_looks():
    assert LooksModel.load(load_config(overrides={"looks": {"enabled": False}})) is None  # switched off
    cfg = load_config(overrides={"looks": {"enabled": True, "model": "ai/models/nope.xml"}})
    assert LooksModel.load(cfg) is None
    assert Pipeline(cfg).looks is None


class FakeLooks:
    device = "fake"

    def __init__(self, value):
        self.value, self.calls = value, 0

    def score(self, frame, boxes):
        self.calls += 1
        return [self.value] * len(boxes)


def run(value, block, monkeypatch):
    fake = FakeLooks(value)
    monkeypatch.setattr(pipeline_module.LooksModel, "load", classmethod(lambda cls, cfg: fake))
    p = Pipeline(load_config(overrides={"looks": {"enabled": True, "block_ordinary": block}}))
    on = []
    for t, frame, truth in render("day", 30.0, 7.0, (640, 360), T_ON, T_OFF):
        dets = [Detection(tuple(g["det_box"]), 0.9, 2, g["kind"]) for g in truth]
        if p.process_frame(frame, t, dets).emergency_active:
            on.append(t)
    return on, fake


def test_looks_like_an_ambulance_alerts_on_time(monkeypatch):
    on, fake = run(0.9, True, monkeypatch)
    assert on and on[0] - T_ON <= 0.6 and min(on) >= T_ON
    assert 0 < fake.calls < 7.0 * 30 / 5  # only flashing vehicles, not every frame


def test_looks_ordinary_is_blocked_in_gate_mode(monkeypatch):
    on, _ = run(0.01, True, monkeypatch)
    assert not on


@pytest.mark.skipif(not resolve_path("ai/models/clip_vitb32/clip_image.xml").is_file(),
                    reason="looks model not exported here (ai/tools/export_clip.py)")
def test_real_model_scores_every_vehicle():
    looks = LooksModel.load(load_config(overrides={"looks": {"enabled": True, "device": "CPU"}}))
    frame, truth = next((f, g) for t, f, g in render("day", 30.0, 3.0, (1280, 720), 0.5, 2.5) if t >= 1.0)
    scores = looks.score(frame, [tuple(g["box"]) for g in truth] + [(5000, 5000, 5100, 5100)])
    assert all(0.0 <= s <= 1.0 for s in scores[:-1]) and scores[-1] is None  # outside the frame: no answer


def test_fast_lane_alerts_sooner_and_still_releases_in_time(monkeypatch):
    fake = FakeLooks(0.9)
    monkeypatch.setattr(pipeline_module.LooksModel, "load", classmethod(lambda cls, cfg: fake))
    p = Pipeline(load_config(overrides={"looks": {"enabled": True, "block_ordinary": True, "fast_score": 0.5}}))
    on = []
    for t, frame, truth in render("day", 30.0, 8.0, (640, 360), T_ON, T_OFF):
        dets = [Detection(tuple(g["det_box"]), 0.9, 2, g["kind"]) for g in truth]
        if p.process_frame(frame, t, dets).emergency_active:
            on.append(t)
    assert on and min(on) >= T_ON and min(on) - T_ON <= 0.45  # sooner than the 0.6 s limit
    assert max(on) - T_OFF <= 1.5  # the fast lane only applies while the lamps flash
