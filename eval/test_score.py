"""Unit tests for eval/score.py."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from eval.score import evaluate, read_mp4_pts


class ScoreTests(unittest.TestCase):
    def test_mp4_pts_fallback_reads_15fps_mock(self) -> None:
        pts = read_mp4_pts(Path("frontend/mock/mock_active.mp4"))
        self.assertIsNotNone(pts)
        assert pts is not None
        self.assertEqual(len(pts), 120)
        self.assertAlmostEqual(pts[0], 0.0, places=4)
        self.assertAlmostEqual(pts[15], 1.0, places=3)

    def test_exact_metrics_ttal_fpr_and_per_clip_json_loader(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out_dir = root / "outputs"
            lbl_dir = root / "data" / "labels"
            out_dir.mkdir(parents=True)
            lbl_dir.mkdir(parents=True)

            # Clip 1 (tune, active 1.0..2.0s at 10 fps -> frames 10..20 inclusive = 11 GT pos frames).
            # Predictions active on frames 13..21 (8 TP on 13..20, 1 FP on 21, 3 FN on 10..12, 8 TN on 0..9 & 22..29? total 25 frames: 25-11=14 non-active -> 1 FP, 13 TN).
            # TTAL = 1.3 - 1.0 = 0.3s.
            spec1, dbg1 = [], []
            for i in range(25):
                active = 13 <= i <= 21
                spec1.append(json.dumps({"emergency_active": active, "vehicles": [{"confidence": 0.9, "box_2d": [0, 0, 10, 10], "lightbar_box_2d": [1, 1, 5, 3]}] if active else []}))
                dbg1.append(json.dumps({"frame": i, "t": round(i * 0.1, 4), "fps": 40.0, "emergency_active": active}))
            (out_dir / "c_active.jsonl").write_text("\n".join(spec1) + "\n")
            (out_dir / "c_active.debug.jsonl").write_text("\n".join(dbg1) + "\n")

            # Clip 2 (test, trap clip via per-clip <clip>.json only, 20 frames, 2 false-alarm frames -> FPR = 2/20 = 0.10)
            spec2 = [json.dumps({"emergency_active": i in (5, 6), "vehicles": [{"confidence": 0.6, "box_2d": [0, 0, 9, 9]}] if i in (5, 6) else []}) for i in range(20)]
            (out_dir / "c_trap.jsonl").write_text("\n".join(spec2) + "\n")
            (lbl_dir / "c_trap.json").write_text(json.dumps({"clip": "c_trap", "split": "test", "fps": 10.0, "no_event": True, "no_event_kind": "trap-turn-signal", "events": []}))

            # Clip 3 (test, active event completely missed -> TTAL None, events_missed = 1)
            spec3 = [json.dumps({"emergency_active": False, "vehicles": []}) for _ in range(10)]
            (out_dir / "c_miss.jsonl").write_text("\n".join(spec3) + "\n")

            csv_path = root / "data" / "labels.csv"
            csv_path.write_text(
                "clip,split,event_start_s,event_end_s,kind,notes\n"
                "c_active,tune,1.0,2.0,active,\n"
                "c_miss,test,0.2,0.8,active,\n"
                "c_not_run_yet,test,1.0,3.0,active,\n"
            )

            res = evaluate(out_dir, csv_path, labels_dir=lbl_dir, default_fps=10.0)
            self.assertEqual(res["scored_clips"], 3)
            self.assertEqual(res["missing_clips"], ["c_not_run_yet"])

            by_name = {c["clip"]: c for c in res["per_clip"]}
            c1 = by_name["c_active"]
            self.assertEqual((c1["tp"], c1["fp"], c1["fn"], c1["tn"]), (8, 1, 3, 13))
            self.assertAlmostEqual(c1["ttal_s"], 0.3, places=4)
            self.assertAlmostEqual(c1["fpr"], 1 / 14, places=4)
            self.assertEqual(c1["lightbar_rate"], 1.0)

            c2 = by_name["c_trap"]
            self.assertTrue(c2["trap_false_alarm"])
            self.assertAlmostEqual(c2["fpr"], 0.1, places=4)

            c3 = by_name["c_miss"]
            self.assertEqual(c3["events_missed"], 1)
            self.assertIsNone(c3["ttal_s"])

            self.assertEqual(res["splits"]["test"]["trap_clips_false_alarm"], 1)
            self.assertEqual(res["splits"]["test"]["events_missed"], 1)


if __name__ == "__main__":
    unittest.main()
