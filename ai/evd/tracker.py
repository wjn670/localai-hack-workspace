"""Small IoU tracker: keeps the same ID on a vehicle from frame to frame.

It also coasts: on frames without a detector run (or when flashing lights blind
the detector for a moment) a track keeps moving with its last velocity.
"""
from __future__ import annotations

from typing import List, Optional

from .types import Box, Detection, Track


def iou(a: Box, b: Box) -> float:
    ix1, iy1 = max(a[0], b[0]), max(a[1], b[1])
    ix2, iy2 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    if inter <= 0:
        return 0.0
    area_a = (a[2] - a[0]) * (a[3] - a[1])
    area_b = (b[2] - b[0]) * (b[3] - b[1])
    return inter / max(area_a + area_b - inter, 1e-9)


def overlap_of_smaller(a: Box, b: Box) -> float:
    """Intersection divided by the smaller box's area (1 = one box lies inside the other)."""
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    small = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return ix * iy / max(small, 1e-9)


def _center_distance(a: Box, b: Box) -> float:
    """Distance between centres, in units of the larger box's size."""
    acx, acy = (a[0] + a[2]) / 2, (a[1] + a[3]) / 2
    bcx, bcy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
    size = max(a[2] - a[0], a[3] - a[1], b[2] - b[0], b[3] - b[1], 1e-6)
    return ((acx - bcx) ** 2 + (acy - bcy) ** 2) ** 0.5 / size


class IouTracker:
    def __init__(self, iou_match: float = 0.25, center_match: float = 0.6,
                 max_age_s: float = 1.0, smooth: float = 0.6):
        self.iou_match = iou_match
        self.center_match = center_match
        self.max_age_s = max_age_s
        self.smooth = smooth
        self.tracks: List[Track] = []
        self._next_id = 1
        self._last_t: Optional[float] = None

    def _predict(self, t: float) -> None:
        if self._last_t is None:
            return
        dt = max(t - self._last_t, 0.0)
        for tr in self.tracks:
            # Coast for a short time only: a stale velocity sends the box away.
            if t - tr.last_seen_t <= 0.5:
                tr.box = tuple(c + v * dt for c, v in zip(tr.box, tr.velocity))  # type: ignore

    def _assign(self, tr: Track, det: Detection, t: float) -> None:
        dt = t - tr.last_seen_t
        s = self.smooth
        new_box = tuple(s * old + (1 - s) * new for old, new in zip(tr.box, det.box))
        if dt > 1e-6:
            inst = tuple((n - o) / dt for o, n in zip(tr.box, new_box))
            tr.velocity = tuple(0.7 * v + 0.3 * i for v, i in zip(tr.velocity, inst))  # type: ignore
        tr.box = new_box  # type: ignore
        tr.score = det.score
        tr.class_id, tr.label = det.class_id, det.label
        tr.last_seen_t = t
        tr.hits += 1

    def update(self, detections: Optional[List[Detection]], t: float) -> List[Track]:
        """`detections` is None on frames where the detector did not run."""
        self._predict(t)
        self._last_t = t
        if detections is not None:
            unmatched = list(range(len(detections)))
            free = list(self.tracks)

            # 1) IDs given by an external tracker win.
            by_id = {tr.id: tr for tr in self.tracks}
            for i in list(unmatched):
                ext = detections[i].track_id
                if ext is None:
                    continue
                if ext in by_id:
                    self._assign(by_id[ext], detections[i], t)
                    if by_id[ext] in free:
                        free.remove(by_id[ext])
                else:
                    d = detections[i]
                    self.tracks.append(Track(ext, d.box, d.score, d.class_id, d.label, t, t))
                    self._next_id = max(self._next_id, ext + 1)
                unmatched.remove(i)

            # 2) Greedy by overlap, best pairs first.
            pairs = sorted(((iou(tr.box, detections[i].box), tr, i) for tr in free for i in unmatched),
                           key=lambda p: -p[0])
            for score, tr, i in pairs:
                if score < self.iou_match:
                    break
                if tr in free and i in unmatched:
                    self._assign(tr, detections[i], t)
                    free.remove(tr)
                    unmatched.remove(i)

            # 3) Tiny boxes barely overlap: fall back to centre distance.
            pairs = sorted(((_center_distance(tr.box, detections[i].box), tr, i) for tr in free for i in unmatched),
                           key=lambda p: p[0])
            for dist, tr, i in pairs:
                if dist > self.center_match:
                    break
                if tr in free and i in unmatched:
                    self._assign(tr, detections[i], t)
                    free.remove(tr)
                    unmatched.remove(i)

            for i in unmatched:
                d = detections[i]
                self.tracks.append(Track(self._next_id, d.box, d.score, d.class_id, d.label, t, t))
                self._next_id += 1

        self.tracks = [tr for tr in self.tracks if t - tr.last_seen_t <= self.max_age_s]
        return self.tracks
