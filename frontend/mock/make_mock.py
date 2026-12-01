"""Generate the mock outputs in frontend/mock/ (SPEC.md section 2 + ai/evd/types.py).

Four made-up clips (2 tune, 2 test), no real detector involved:
  mock_active       (tune) vehicle approaches, blue/red lightbar 4.0 Hz at 2.0-6.0 s -> alert
  mock_trap         (tune) car with amber turn signal 1.5 Hz -> never an alert
  mock_night_far    (test) night highway, small blue-only ambulance 5.0 Hz at 1.6-5.6 s -> alert
  mock_lights_off   (test) white ambulance with dark roof lightbar -> never an alert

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


def car_box(t, far=False):
    k = t / SECONDS
    w = lerp(90, 210, k) if far else lerp(150, 420, k)
    h = w * 0.62
    cx = lerp(630, 670, k) if far else lerp(700, 760, k)
    bottom = lerp(375, 470, k) if far else lerp(380, 600, k)
    return [int(cx - w / 2), int(bottom - h), int(cx + w / 2), int(bottom)]


def lightbar_box(box):
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    return [int(x0 + w * 0.3), int(y0 + h * 0.02), int(x1 - w * 0.3), int(y0 + h * 0.14)]


def flash_on(t, hz):
    return int(t * hz * 2) % 2 == 0


def active_state(t, start=2.0, end=6.0, suspect_dur=0.47):
    if t < start:
        return "NONE", 0.0
    if t < start + suspect_dur:
        return "SUSPECT", round(lerp(0.25, 0.62, (t - start) / suspect_dur), 3)
    if t < end:
        return "CONFIRMED", round(min(0.96, lerp(0.74, 0.96, (t - start - suspect_dur) / 1.4)), 3)
    if t < end + 0.65:
        return "HOLD", 0.64
    return "NONE", 0.0


def record_active(i):
    t = round(i / FPS, 4)
    box = car_box(t)
    lb = lightbar_box(box)
    state, cert = active_state(t, 2.0, 6.0, 0.47)
    active = state in ("CONFIRMED", "HOLD")
    pulsing = 2.0 <= t < 6.0 and flash_on(t, 4.0)
    pulse = round((0.82 if pulsing else 0.08) + 0.02 * np.sin(i), 5) if 2.0 <= t < 6.0 else round(0.02 + 0.005 * np.sin(i), 5)
    v_dbg = {
        "track_id": 3, "confidence": cert if active else round(max(cert, 0.1), 3),
        "box_2d": box, "lightbar_box_2d": lb, "state": state, "certainty": cert,
        "flash_hz": 4.0 if t >= 2.3 else 0.0, "colors": ["blue", "red"] if t >= 2.0 else [],
        "motion": "approaching", "source": "detector+flash",
        "det_score": 0.91, "flash_score": round(cert, 3), "pulse": pulse,
        "reason": "1 flash, no cycle yet" if state == "SUSPECT" else ("pulsing 4.0 Hz blue/red" if active else "no flash"),
    }
    spec = {"emergency_active": active,
            "vehicles": [{"confidence": round(cert, 3), "box_2d": box, "lightbar_box_2d": lb}] if active else []}
    debug = {"frame": i, "t": t, "fps": round(31.2 + 0.8 * np.sin(i / 7), 1),
             "devices": {"detector": "GPU", "classifier": "NPU"},
             "emergency_active": active,
             "vehicles": [v_dbg] if active else [],
             "candidates": [v_dbg] if not active else []}
    return spec, debug


def record_night_far(i):
    t = round(i / FPS, 4)
    box = car_box(t, far=True)
    lb = lightbar_box(box)
    state, cert = active_state(t, 1.6, 5.6, 0.40)
    active = state in ("CONFIRMED", "HOLD")
    pulsing = 1.6 <= t < 5.6 and flash_on(t, 5.0)
    pulse = round((0.76 if pulsing else 0.06) + 0.02 * np.cos(i), 5) if 1.6 <= t < 5.6 else 0.015
    v_dbg = {
        "track_id": 8, "confidence": cert if active else round(max(cert, 0.08), 3),
        "box_2d": box, "lightbar_box_2d": lb, "state": state, "certainty": cert,
        "flash_hz": 5.0 if t >= 1.9 else 0.0, "colors": ["blue"] if t >= 1.6 else [],
        "motion": "approaching", "source": "detector+flash",
        "det_score": 0.78, "flash_score": round(cert, 3), "pulse": pulse,
        "reason": "1 flash, no cycle yet" if state == "SUSPECT" else ("pulsing 5.0 Hz blue" if active else "no flash"),
    }
    spec = {"emergency_active": active,
            "vehicles": [{"confidence": round(cert, 3), "box_2d": box, "lightbar_box_2d": lb}] if active else []}
    debug = {"frame": i, "t": t, "fps": round(34.5 + 0.7 * np.sin(i / 6), 1),
             "devices": {"detector": "GPU", "classifier": "NPU"},
             "emergency_active": active,
             "vehicles": [v_dbg] if active else [],
             "candidates": [v_dbg] if not active else []}
    return spec, debug


def record_trap(i):
    t = round(i / FPS, 4)
    box = car_box(t)
    on = 1.0 <= t < 5.0 and flash_on(t, 1.5)
    cands = [{
        "track_id": 5, "confidence": 0.12 if 1.0 <= t < 3.0 else 0.04, "box_2d": box,
        "state": "SUSPECT" if 1.0 <= t < 2.2 else "NONE",
        "certainty": 0.12 if 1.0 <= t < 2.2 else 0.04,
        "flash_hz": 1.5 if 1.0 <= t < 5.0 else 0.0, "colors": [],
        "motion": "approaching", "source": "detector+flash",
        "det_score": 0.89, "flash_score": 0.08, "pulse": 0.19 if on else 0.02,
        "reason": "amber 1.5 Hz, low corner: turn signal rejected",
    }]
    spec = {"emergency_active": False, "vehicles": []}
    debug = {"frame": i, "t": t, "fps": round(33.0 + 0.6 * np.cos(i / 5), 1),
             "devices": {"detector": "GPU", "classifier": "NPU"},
             "emergency_active": False, "vehicles": [], "candidates": cands}
    return spec, debug


def record_lights_off(i):
    t = round(i / FPS, 4)
    box = car_box(t)
    cands = [{
        "track_id": 11, "confidence": 0.05, "box_2d": box,
        "state": "NONE", "certainty": 0.05, "flash_hz": 0.0, "colors": [],
        "motion": "approaching", "source": "detector+flash",
        "det_score": 0.94, "flash_score": 0.0, "pulse": round(0.015 + 0.004 * np.sin(i / 3), 5),
        "reason": "ambulance detected, roof lightbar dark (0 Hz)",
    }]
    spec = {"emergency_active": False, "vehicles": []}
    debug = {"frame": i, "t": t, "fps": round(35.1 + 0.5 * np.sin(i / 8), 1),
             "devices": {"detector": "GPU", "classifier": "NPU"},
             "emergency_active": False, "vehicles": [], "candidates": cands}
    return spec, debug


def draw(i, kind):
    t = i / FPS
    img = np.zeros((H, W, 3), np.uint8)
    if kind == "night_far":
        img[:360] = (18, 22, 34)
        img[360:] = (28, 30, 36)
    else:
        img[:360] = (150, 120, 90)
        img[360:] = (70, 70, 75)
        img[:360, :, 0] = np.linspace(110, 170, 360)[:, None]
    box = car_box(t, far=(kind == "night_far"))
    x0, y0, x1, y1 = box
    img[y0:y1, x0:x1] = (60, 70, 120) if kind == "trap" else (225, 225, 230)
    lx0, ly0, lx1, ly1 = lightbar_box(box)
    if kind == "active":
        if 2.0 <= t < 6.0 and flash_on(t, 4.0):
            blue = int(t * 8) % 2 == 0
            img[ly0:ly1, lx0:(lx0 + lx1) // 2] = (40, 80, 255) if blue else (60, 60, 70)
            img[ly0:ly1, (lx0 + lx1) // 2:lx1] = (60, 60, 70) if blue else (255, 40, 40)
    elif kind == "night_far":
        if 1.6 <= t < 5.6 and flash_on(t, 5.0):
            img[ly0:ly1, lx0:lx1] = (40, 110, 255)
    elif kind == "lights_off":
        img[ly0:ly1, lx0:lx1] = (75, 80, 90)  # unlit roof bar + red stripe on body
        mid = (y0 + y1) // 2
        img[mid:mid + 12, x0 + 8:x1 - 8] = (200, 45, 45)
    else:
        if 1.0 <= t < 5.0 and flash_on(t, 1.5):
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


CLIPS = [
    ("mock_active", "active", record_active),
    ("mock_trap", "trap", record_trap),
    ("mock_night_far", "night_far", record_night_far),
    ("mock_lights_off", "lights_off", record_lights_off),
]


if __name__ == "__main__":
    try:
        for name, kind, rec in CLIPS:
            write_clip(name, kind, rec)
    except ImportError:
        print("imageio-ffmpeg missing: writing JSON only")
        for name, _, rec in CLIPS:
            write_json_only(name, rec)
    (OUT / "labels.csv").write_text(
        "clip,split,event_start_s,event_end_s,kind,notes\n"
        "mock_active,tune,2.0,6.0,active,mock: blue/red lightbar 4 Hz\n"
        "mock_trap,tune,,,trap-turn-signal,mock: amber turn signal no event\n"
        "mock_night_far,test,1.6,5.6,active,mock: night far blue lightbar 5 Hz\n"
        "mock_lights_off,test,,,lights-off,mock: ambulance with roof lights off\n"
    )
    print("done")
