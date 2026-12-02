"""Tests judge our flash logic on drawn scenes, so the real CLIP check (looks.py, on by default) stays
out of every Pipeline here, also on a laptop that has the model. test_looks.py swaps in its own fake
model, and its real-model test calls LooksModel directly."""
import pytest

from ai.evd import pipeline as pipeline_module


class _NoLooks:
    @classmethod
    def load(cls, cfg):
        return None


@pytest.fixture(autouse=True)
def _no_real_clip_model(monkeypatch):
    monkeypatch.setattr(pipeline_module, "LooksModel", _NoLooks)
