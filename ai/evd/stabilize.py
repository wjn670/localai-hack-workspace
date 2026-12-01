"""How far a vehicle's crop moved against the vehicle itself since the last frame.

The detector's box wobbles by a few pixels from frame to frame. The flash analysis cuts the
vehicle into grid cells that move with that box, so a steady light (a reflection, a brake light,
a billboard behind the car) can slide into a cell and out again and look like a flash.
`estimate_shift` measures that wobble by matching the two crops on the vehicle's body: its edges
(windows, panels, plate), not its lights, because lights change on purpose. The flash analysis
can then move the crop back, so the body stays put in the grid and only lamps that really
switch on and off flash.

    dx, dy, confidence = estimate_shift(previous_crop, crop)

Both crops are BGR and the same size. (dx, dy) is how far the content of `crop` moved against
`previous_crop`, in pixels (positive = right / down). confidence is 0..1; (0, 0, 0) means the
crops cannot be matched (too small, too plain, or the shift makes no sense).
"""
from __future__ import annotations

from functools import lru_cache
from typing import Tuple

import cv2
import numpy as np

MIN_SIDE = 16  # smaller crops have too few details to match
MIN_DETAIL = 2.0  # edge strength (std of the Laplacian) a crop needs to be matched at all
MAX_SHIFT = 0.25  # a shift beyond this share of the crop size is a bad match, not wobble
MATCH_PX = 96  # longest side the crops are matched at (speed)
EDGE_MARGIN = 2  # px around a light whose edges are cleared too (the Laplacian spreads ~2 px)


def _lights(bgr: np.ndarray) -> np.ndarray:
    """Lights: very bright, or bright and coloured, grown a little so their halo goes too."""
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    light = (hsv[..., 2] > 200) | ((hsv[..., 1] > 90) & (hsv[..., 2] > 140))
    return cv2.dilate(light.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool)


def _body_edges(bgr: np.ndarray, hidden: np.ndarray) -> Tuple[np.ndarray, float]:
    """Edge image of the crop with `hidden` (the lights of BOTH crops) blanked out, and how much
    detail is left. Hiding the same place in both crops matters: a lamp that is on in one frame
    only would otherwise leave the roof under it visible in the other frame and pull the match."""
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY).astype(np.float32)
    if hidden.all():
        return np.zeros_like(gray), 0.0
    gray[hidden] = float(gray[~hidden].mean())
    edges = cv2.Laplacian(cv2.GaussianBlur(gray, (3, 3), 0), cv2.CV_32F)
    # The blanked area's border must not become an edge either: clear a slightly wider ring.
    ring = 2 * EDGE_MARGIN + 1
    edges[cv2.dilate(hidden.astype(np.uint8), np.ones((ring, ring), np.uint8)).astype(bool)] = 0.0
    return edges, float(edges.std())


@lru_cache(maxsize=256)  # crop sizes change all the time in a long video: keep only recent ones
def _window(width: int, height: int) -> np.ndarray:
    """Softens the crop's borders, so they are not matched as edges."""
    return cv2.createHanningWindow((width, height), cv2.CV_32F)


def estimate_shift(previous_bgr: np.ndarray, current_bgr: np.ndarray) -> Tuple[float, float, float]:
    if previous_bgr.shape != current_bgr.shape:
        raise ValueError("crops must have the same size: %s vs %s" % (previous_bgr.shape, current_bgr.shape))
    height, width = current_bgr.shape[:2]
    if height < MIN_SIDE or width < MIN_SIDE:
        return 0.0, 0.0, 0.0
    # Matching a smaller copy is ~4x faster and still sub-pixel at the crop's own scale.
    scale = MATCH_PX / max(height, width)
    if scale < 1.0:
        size = (max(MIN_SIDE, round(width * scale)), max(MIN_SIDE, round(height * scale)))
        dx, dy, confidence = estimate_shift(cv2.resize(previous_bgr, size, interpolation=cv2.INTER_AREA),
                                            cv2.resize(current_bgr, size, interpolation=cv2.INTER_AREA))
        return dx * width / size[0], dy * height / size[1], confidence
    hidden = _lights(previous_bgr) | _lights(current_bgr)
    a, detail_a = _body_edges(previous_bgr, hidden)
    b, detail_b = _body_edges(current_bgr, hidden)
    if min(detail_a, detail_b) < MIN_DETAIL:
        return 0.0, 0.0, 0.0
    (dx, dy), response = cv2.phaseCorrelate(a, b, _window(width, height))
    if abs(dx) > MAX_SHIFT * width or abs(dy) > MAX_SHIFT * height:
        return 0.0, 0.0, 0.0
    return float(dx), float(dy), float(min(max(response, 0.0), 1.0))
