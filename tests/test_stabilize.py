"""estimate_shift: finds the box wobble on the vehicle's body and ignores its lights."""
import time

import cv2
import numpy as np

from ai.evd.stabilize import estimate_shift


def vehicle(width=200, height=120, seed=0):
    """A drawn vehicle: dark body with windows, panels and a plate, plus some noise."""
    rng = np.random.default_rng(seed)
    img = np.full((height, width, 3), 70, np.uint8)
    cv2.rectangle(img, (20, 15), (180, 60), (40, 40, 40), -1)  # windscreen
    cv2.rectangle(img, (30, 22), (95, 55), (110, 105, 100), -1)  # window
    cv2.rectangle(img, (105, 22), (170, 55), (110, 105, 100), -1)
    cv2.rectangle(img, (80, 85), (120, 100), (180, 180, 180), -1)  # plate
    cv2.line(img, (0, 70), (width, 72), (30, 30, 30), 3)  # panel edge
    for _ in range(25):
        x, y = int(rng.integers(0, width - 10)), int(rng.integers(0, height - 10))
        cv2.circle(img, (x, y), int(rng.integers(2, 6)), [int(c) for c in rng.integers(20, 120, 3)], -1)
    noise = rng.normal(0, 3, img.shape)
    return np.clip(img + noise, 0, 255).astype(np.uint8)


def moved(img, dx, dy):
    m = np.float32([[1, 0, dx], [0, 1, dy]])
    return cv2.warpAffine(img, m, (img.shape[1], img.shape[0]), borderMode=cv2.BORDER_REFLECT)


def lamp(img, on, colour=(255, 60, 0)):
    out = img.copy()
    if on:
        cv2.rectangle(out, (60, 2), (140, 12), colour, -1)  # lightbar on the roof (BGR blue)
    return out


def test_finds_whole_and_half_pixel_shifts():
    base = vehicle()
    for dx, dy in [(3, 0), (0, -2), (-4.5, 1.5), (0.5, 0.5)]:
        sx, sy, conf = estimate_shift(base, moved(base, dx, dy))
        assert abs(sx - dx) < 0.35 and abs(sy - dy) < 0.35, (dx, dy, sx, sy)
        assert conf > 0.2


def test_flashing_lamp_does_not_pull_the_match():
    base = vehicle(seed=1)
    sx, sy, conf = estimate_shift(lamp(base, False), moved(lamp(base, True), 2, 1))
    assert abs(sx - 2) < 0.5 and abs(sy - 1) < 0.5 and conf > 0.1


def test_steady_vehicle_has_no_shift():
    base = vehicle(seed=2)
    sx, sy, conf = estimate_shift(base, lamp(base, True))  # only the lamp changed
    assert abs(sx) < 0.3 and abs(sy) < 0.3


def test_plain_or_tiny_crops_are_not_matched():
    plain = np.full((80, 120, 3), 90, np.uint8)
    assert estimate_shift(plain, plain) == (0.0, 0.0, 0.0)
    tiny = vehicle()[:12, :12]
    assert estimate_shift(tiny, tiny) == (0.0, 0.0, 0.0)


def test_crops_of_different_size_are_refused():
    try:
        estimate_shift(vehicle(), vehicle()[:-2])
    except ValueError:
        return
    raise AssertionError("expected ValueError")


def test_fast_enough_for_twelve_vehicles_per_frame():
    a = cv2.resize(vehicle(), (192, 115))
    b = moved(a, 1, 1)
    estimate_shift(a, b)
    started = time.perf_counter()
    for _ in range(120):
        estimate_shift(a, b)
    per_frame_ms = (time.perf_counter() - started) / 10 * 1000  # 12 vehicles per frame
    assert per_frame_ms < 15, per_frame_ms


def test_big_lamp_switching_on_does_not_pull_the_match():
    """A whole lightbar lights up between the frames (Wiktor's case)."""
    worst = 0.0
    for seed in range(20):
        base = vehicle(seed=seed)
        on = moved(base, 2, 1).copy()
        cv2.rectangle(on, (40, 0), (160, 16), (255, 80, 0), -1)
        dx, dy, _ = estimate_shift(base, on)
        worst = max(worst, abs(dx - 2), abs(dy - 1))
    assert worst < 0.4, worst


def test_window_memory_stays_bounded():
    from ai.evd.stabilize import _window
    for width in range(16, 400):
        _window(width, 40)
    assert _window.cache_info().currsize <= 256
