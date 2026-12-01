"""End to end through files: MP4 in, annotated MP4 + two JSONL files out."""
import json

import cv2

from ai.tools.make_synthetic import render
from backend import run_dev
from backend.app.video_io import H264Writer, VideoReader

FPS, DURATION, SIZE = 30.0, 4.0, (640, 360)


def _make_clip(folder):
    clip = folder / "clip.mp4"
    writer = H264Writer(str(clip), SIZE[0], SIZE[1], FPS)
    frames = []
    for _, frame, truth in render("day", FPS, DURATION, SIZE, t_on=1.0, t_off=3.0):
        writer.write(frame)
        frames.append([{"det_box": list(g["det_box"]), "box": list(g["box"]), "label": g["kind"]} for g in truth])
    writer.close()
    truth_path = folder / "clip.gt.json"
    truth_path.write_text(json.dumps({"fps": FPS, "frames": frames}))
    return clip, truth_path, len(frames)


def test_one_json_line_per_frame_and_a_video(tmp_path):
    clip, truth, frame_count = _make_clip(tmp_path)
    out = tmp_path / "out"
    assert run_dev.main([str(clip), "--out", str(out), "--load-detections", str(truth)]) == 0

    spec_lines = (out / "clip.jsonl").read_text().splitlines()
    debug_lines = (out / "clip.debug.jsonl").read_text().splitlines()
    assert len(spec_lines) == len(debug_lines) == frame_count

    specs = [json.loads(line) for line in spec_lines]
    assert any(s["emergency_active"] for s in specs), "the flashing ambulance was missed after H.264 compression"
    assert not any(s["emergency_active"] for s in specs[:int(0.9 * FPS)]), "false alarm before the lights came on"
    assert all(s["vehicles"] == [] for s in specs if not s["emergency_active"])
    debug = json.loads(debug_lines[-1])
    assert {"frame", "t", "fps", "devices", "emergency_active", "vehicles", "candidates"} <= set(debug)

    video = VideoReader(str(out / "clip.mp4"))
    assert (video.width, video.height) == SIZE
    assert sum(1 for _ in video) == frame_count
    video.close()


def test_reader_gives_increasing_timestamps(tmp_path):
    clip, _, frame_count = _make_clip(tmp_path)
    reader = VideoReader(str(clip))
    times = [t for _, t, _ in reader]
    reader.close()
    assert len(times) == frame_count
    assert all(b > a for a, b in zip(times, times[1:]))
    assert abs((times[-1] - times[0]) - (frame_count - 1) / FPS) < 0.1


def test_missing_video_is_an_error_not_a_crash(tmp_path):
    assert run_dev.main([str(tmp_path / "nope.mp4"), "--out", str(tmp_path)]) == 2
    assert cv2.__version__
