"""lamp_look reads C's ready-made lamp stacks (ev_dashcam_v1) and the teacher's labels."""
import json

import numpy as np

from ai.tools import lamp_look


def make_dataset(tmp_path, monkeypatch):
    rows = []
    for n, (source, cls) in enumerate([("human", "ev_on"), ("teacher", "ev_on"), ("teacher", "civilian"),
                                       ("human", "civilian")]):
        stack = np.zeros((24, 16, 16, 3), np.uint8)
        stack[::2] = 255  # a light going on and off
        rel = "lamps/train/%s/clip__t%d__f%05d.npz" % (cls, n, 30 + n)
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(tmp_path / rel, crops=stack, fps=np.float32(30))
        rows.append({"clip": "clip", "frame": 30 + n, "track_id": n, "box": [0, 0, 100, 80], "lightbar_box": None,
                     "class": cls, "source": source, "lamp": rel})
    rows.append({"clip": "clip", "frame": 5, "track_id": 9, "box": [0, 0, 1, 1], "lightbar_box": None,
                 "class": "civilian", "source": "human", "lamp": None})
    manifest = tmp_path / "manifest.jsonl"
    manifest.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    monkeypatch.setattr(lamp_look, "MANIFEST", manifest)
    monkeypatch.setattr(lamp_look, "CACHE", tmp_path / "cache")


def test_rows_with_stacks_only(tmp_path, monkeypatch):
    make_dataset(tmp_path, monkeypatch)
    assert len(lamp_look.dataset_rows(tmp_path)["clip"]) == 4
    assert lamp_look.dataset_rows(tmp_path / "missing") == {}


def test_stacks_become_numbers_and_are_cached(tmp_path, monkeypatch):
    make_dataset(tmp_path, monkeypatch)
    rows = lamp_look.dataset_rows(tmp_path)
    keys, numbers = lamp_look.describe_stacks("clip", rows["clip"], tmp_path)
    assert keys == [(30, 0), (31, 1), (32, 2), (33, 3)]
    assert numbers.shape == (4, len(lamp_look.NAMES))
    assert numbers[0, lamp_look.NAMES.index("depth")] > 0.9  # the light pulses fully
    again = lamp_look.describe_stacks("clip", [], tmp_path)  # second call comes from the cache
    assert again[0] == keys and np.allclose(again[1], numbers)


def test_teacher_labels_only_for_teacher_rows(tmp_path, monkeypatch):
    make_dataset(tmp_path, monkeypatch)
    assert lamp_look.teacher_labels(lamp_look.dataset_rows(tmp_path)) == {("clip", 1): True, ("clip", 2): False}
