"""Generate the mock outputs in frontend/mock/ (SPEC.md section 2).

Two made-up clips, no real detector involved:
  mock_active  a vehicle drives toward us, its lightbar flashes blue/red 2.0-6.0 s -> alert
  mock_trap    a car with a turn signal (amber, 1.5 Hz) -> never an alert

Writes <clip>.mp4 (H.264), <clip>.jsonl (spec) and <clip>.debug.jsonl, plus labels.csv for eval.
Needs: pip install numpy imageio-ffmpeg   (only to render the MP4; JSON works without video)
Run:   python3 frontend/mock/make_mock.py
"""
import json
import subprocess
from pathlib import Path

import numpy as np

W, H, FPS, SECONDS = 1280, 720, 15, 8
OUT = Path(__file__).parent


def lerp(a, b, k):
    return a + (b - a) * k


def car_box(t):
    """Approaching vehicle: box grows and moves down/right as t goes 0..SECONDS."""
    k = t / SECONDS
    w = lerp(150, 420, k)
    h = w * 0.62
    cx = lerp(700, 760, k)
    bottom = lerp(380, 600, k)
    return [int(cx - w / 2), int(bottom - h), int(cx + w / 2), int(bottom)]


def lightbar_box(box):
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    return [int(x0 + w * 0.3), int(y0 + h * 0.02), int(x1 - w * 0.3), int(y0 + h * 0.14)]


def flash_on(t, hz):
    return int(t * hz * 2) % 2 == 0  # on for half of each cycle


def active_state(t):
    """Returns (state, certainty) for mock_active."""
    if t < 2.0:
        return "NONE", 0.0
    if t < 2.5:
        return "SUSPECT", round(lerp(0.2, 0.6, (t - 2.0) / 0.5), 2)
    if t < 6.0:
        return "CONFIRMED", round(min(0.95, lerp(0.7, 0.95, (t - 2.5) / 1.5)), 2)
    if t < 6.7:
        return "HOLD", 0.6
    return "NONE", 0.0


def record_active(i):
    t = round(i / FPS, 3)
    box = car_box(t)
    lb = lightbar_box(box)
    state, cert = active_state(t)
    active = state in ("CONFIRMED", "HOLD")
    motion = "approaching"
    spec = {"emergency_active": active,
            "vehicles": [{"confidence": 0.87, "box_2d": box, "lightbar_box_2d": lb}] if active else []}
    debug = {"frame": i, "t": t, "fps": round(31.2 + 0.8 * np.sin(i / 7), 1),
             "devices": {"detector": "GPU", "classifier": "NPU"},
             "emergency_active": active,
             "vehicles": [{"track_id": 3, "confidence": 0.87, "box_2d": box, "lightbar_box_2d": lb,
                           "state": state, "certainty": cert, "flash_hz": 4.0,
                           "colors": ["blue", "red"], "motion": motion,
                           "source": "detector+flash"}] if active else [],
             "candidates": [{"track_id": 3, "state": "SUSPECT", "certainty": cert,
                             "reason": "1 flash, no cycle yet"}] if state == "SUSPECT" else []}
    return spec, debug


def record_trap(i):
    t = round(i / FPS, 3)
    # a turn signal makes the tracker briefly curious, then flash analysis rejects it
    cands = []
    if 1.0 <= t < 3.0:
        cands = [{"track_id": 5, "state": "SUSPECT", "certainty": 0.12,
                  "reason": "amber 1.5 Hz, low corner: turn signal"}]
    spec = {"emergency_active": False, "vehicles": []}
    debug = {"frame": i, "t": t, "fps": round(33.0 + 0.6 * np.cos(i / 5), 1),
             "devices": {"detector": "GPU", "classifier": "NPU"},
             "emergency_active": False, "vehicles": [], "candidates": cands}
    return spec, debug


def draw(i, kind):
    t = i / FPS
    img = np.zeros((H, W, 3), np.uint8)
    img[:360] = (150, 120, 90)       # sky (BGR-agnostic, we write RGB below)
    img[360:] = (70, 70, 75)         # road
    img[:360, :, 0] = np.linspace(110, 170, 360)[:, None]
    box = car_box(t)
    x0, y0, x1, y1 = box
    img[y0:y1, x0:x1] = (225, 225, 230) if kind == "active" else (60, 70, 120)
    if kind == "active":
        lx0, ly0, lx1, ly1 = lightbar_box(box)
        if 2.0 <= t < 6.0 and flash_on(t, 4.0):
            blue = int(t * 8) % 2 == 0
            img[ly0:ly1, lx0:(lx0 + lx1) // 2] = (40, 80, 255) if blue else (60, 60, 70)
            img[ly0:ly1, (lx0 + lx1) // 2:lx1] = (60, 60, 70) if blue else (255, 40, 40)
    else:
        if flash_on(t, 1.5):
            for cx in (x0 + 6, x1 - 26):
                img[y1 - 40:y1 - 20, cx:cx + 20] = (255, 170, 0)
    return img


def write_clip(name, kind, recorder):
    from imageio_ffmpeg import get_ffmpeg_exe
    n = FPS * SECONDS
    cmd = [get_ffmpeg_exe(), "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
           "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-pix_fmt", "yuv420p",
           "-preset", "fast", "-crf", "30", "-movflags", "+faststart", str(OUT / f"{name}.mp4")]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    spec_lines, debug_lines = [], []
    for i in range(n):
        proc.stdin.write(draw(i, kind).tobytes())
        s, d = recorder(i)
        spec_lines.append(json.dumps(s))
        debug_lines.append(json.dumps(d))
    proc.stdin.close()
    proc.wait()
    (OUT / f"{name}.jsonl").write_text("\n".join(spec_lines) + "\n")
    (OUT / f"{name}.debug.jsonl").write_text("\n".join(debug_lines) + "\n")


def write_json_only(name, recorder):
    n = FPS * SECONDS
    recs = [recorder(i) for i in range(n)]
    (OUT / f"{name}.jsonl").write_text("\n".join(json.dumps(s) for s, _ in recs) + "\n")
    (OUT / f"{name}.debug.jsonl").write_text("\n".join(json.dumps(d) for _, d in recs) + "\n")


if __name__ == "__main__":
    try:
        write_clip("mock_active", "active", record_active)
        write_clip("mock_trap", "trap", record_trap)
    except ImportError:
        print("imageio-ffmpeg missing: writing JSON only")
        write_json_only("mock_active", record_active)
        write_json_only("mock_trap", record_trap)
    (OUT / "labels.csv").write_text(
        "clip,split,event_start_s,event_end_s,kind,notes\n"
        "mock_active,tune,2.0,6.0,active,mock: blue/red lightbar 4 Hz\n"
        "mock_trap,test,,,trap-turn-signal,mock: amber turn signal no event\n")
    print("done")
