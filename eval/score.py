#!/usr/bin/env python3
"""Evaluate Emergency Vehicle Detection outputs against ground-truth labels (Task 1.6).

Reads:
  - <outputs>/<clip>.jsonl        (SPEC.md section 2 contract)
  - <outputs>/<clip>.debug.jsonl  (optional: real frame timestamps 't' and pipeline 'fps')
  - data/labels.csv               (clip,split,event_start_s,event_end_s,kind,notes)
  - data/labels/<clip>.json       (optional per-clip JSON from Pulse Labeler for exact FPS/frames)

Computes per clip and aggregated by split (tune, test, all):
  - Frame-level Precision, Recall, F1 (positive = kind == 'active')
  - FPR (alert frames / all non-active frames) + trap-clip false-alarm count
  - TTAL (Time To Alert = first alert timestamp in [start_s, end_s] minus start_s)
  - Lightbar box coverage on alert frames + mean pipeline FPS

Usage:
  python3 eval/score.py
  python3 eval/score.py --mock
  python3 eval/score.py --outputs frontend/mock --labels frontend/mock/labels.csv
"""
from __future__ import annotations

import argparse
import csv
import json
import statistics
import struct
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

EPS = 1e-4


@dataclass
class EventGT:
    kind: str
    start_s: Optional[float]
    end_s: Optional[float]
    notes: str = ""
    start_frame: Optional[int] = None
    end_frame: Optional[int] = None

    @property
    def is_active(self) -> bool:
        return self.kind == "active" and self.start_s is not None and self.end_s is not None


@dataclass
class ClipGT:
    clip: str
    split: str = "tune"
    fps: Optional[float] = None
    events: List[EventGT] = field(default_factory=list)

    @property
    def primary_kind(self) -> str:
        for ev in self.events:
            if ev.is_active:
                return "active"
        return self.events[0].kind if self.events else "none"


def _box_children(buf: bytes, s: int, e: int) -> List[Tuple[str, int, int]]:
    out: List[Tuple[str, int, int]] = []
    o = s
    while o + 8 <= e:
        size = struct.unpack_from(">I", buf, o)[0]
        btype = buf[o + 4 : o + 8].decode("latin1")
        hdr = 8
        if size == 1:
            if o + 16 > e:
                break
            size = struct.unpack_from(">Q", buf, o + 8)[0]
            hdr = 16
        elif size == 0:
            size = e - o
        if size < hdr or o + size > e:
            break
        out.append((btype, o + hdr, o + size))
        o += size
    return out


def _box_kid(buf: bytes, box: Optional[Tuple[str, int, int]], target: str) -> Optional[Tuple[str, int, int]]:
    if not box:
        return None
    for b in _box_children(buf, box[1], box[2]):
        if b[0] == target:
            return b
    return None


def read_mp4_pts(mp4_path: Path) -> Optional[List[float]]:
    """Read exact frame presentation timestamps (seconds, starting at 0.0) from an MP4 moov box."""
    if not mp4_path.is_file():
        return None
    try:
        size_total = mp4_path.stat().st_size
        moov_bytes: Optional[bytes] = None
        with mp4_path.open("rb") as f:
            off = 0
            while off + 8 <= size_total:
                f.seek(off)
                hdr_buf = f.read(16)
                if len(hdr_buf) < 8:
                    break
                size = struct.unpack_from(">I", hdr_buf, 0)[0]
                btype = hdr_buf[4:8].decode("latin1")
                hdr = 8
                if size == 1:
                    size = struct.unpack_from(">Q", hdr_buf, 8)[0]
                    hdr = 16
                elif size == 0:
                    size = size_total - off
                if size < hdr:
                    break
                if btype == "moov":
                    f.seek(off + hdr)
                    moov_bytes = f.read(size - hdr)
                    break
                off += size
        if not moov_bytes:
            return None
        for b in _box_children(moov_bytes, 0, len(moov_bytes)):
            if b[0] != "trak":
                continue
            mdia = _box_kid(moov_bytes, b, "mdia")
            hdlr = _box_kid(moov_bytes, mdia, "hdlr")
            mdhd = _box_kid(moov_bytes, mdia, "mdhd")
            if not hdlr or not mdhd:
                continue
            if moov_bytes[hdlr[1] + 8 : hdlr[1] + 12] != b"vide":
                continue
            ver = moov_bytes[mdhd[1]]
            timescale = struct.unpack_from(">I", moov_bytes, mdhd[1] + (20 if ver == 1 else 12))[0]
            stbl = _box_kid(moov_bytes, _box_kid(moov_bytes, mdia, "minf"), "stbl")
            stts = _box_kid(moov_bytes, stbl, "stts")
            ctts = _box_kid(moov_bytes, stbl, "ctts")
            if not timescale or not stts:
                return None
            n_stts = struct.unpack_from(">I", moov_bytes, stts[1] + 4)[0]
            dts: List[int] = []
            t = 0
            for i in range(n_stts):
                cnt, delta = struct.unpack_from(">II", moov_bytes, stts[1] + 8 + i * 8)
                for _ in range(cnt):
                    dts.append(t)
                    t += delta
            if not dts:
                return None
            pts = list(dts)
            if ctts:
                n_ctts = struct.unpack_from(">I", moov_bytes, ctts[1] + 4)[0]
                k = 0
                for i in range(n_ctts):
                    cnt, off_c = struct.unpack_from(">Ii", moov_bytes, ctts[1] + 8 + i * 8)
                    for _ in range(cnt):
                        if k >= len(pts):
                            break
                        pts[k] += off_c
                        k += 1
            pts.sort()
            t0 = pts[0]
            return [(p - t0) / timescale for p in pts]
    except Exception:
        return None
    return None


def _parse_float(val: Optional[str]) -> Optional[float]:
    if val is None or str(val).strip() == "":
        return None
    return float(val)


def load_labels(csv_path: Path, labels_dir: Optional[Path] = None) -> Dict[str, ClipGT]:
    clips: Dict[str, ClipGT] = {}
    if csv_path.is_file():
        with csv_path.open("r", encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                name = (row.get("clip") or "").strip()
                if not name:
                    continue
                split = (row.get("split") or "tune").strip() or "tune"
                c = clips.setdefault(name, ClipGT(clip=name, split=split))
                c.split = split
                c.events.append(
                    EventGT(
                        kind=(row.get("kind") or "other").strip() or "other",
                        start_s=_parse_float(row.get("event_start_s")),
                        end_s=_parse_float(row.get("event_end_s")),
                        notes=(row.get("notes") or "").strip(),
                    )
                )

    # Enrich or load from per-clip <clip>.json files in labels_dir if available
    if labels_dir and labels_dir.is_dir():
        for jpath in sorted(labels_dir.glob("*.json")):
            try:
                obj = json.loads(jpath.read_text(encoding="utf-8"))
            except Exception:
                continue
            name = (obj.get("clip") or jpath.stem).strip()
            split = (obj.get("split") or "tune").strip()
            if name not in clips:
                c = ClipGT(clip=name, split=split, fps=_parse_float(obj.get("fps")))
                if obj.get("no_event"):
                    c.events.append(EventGT(kind=obj.get("no_event_kind") or "other", start_s=None, end_s=None, notes=obj.get("notes") or ""))
                for ev in obj.get("events") or []:
                    c.events.append(
                        EventGT(
                            kind=ev.get("kind") or "other",
                            start_s=_parse_float(ev.get("start_s")),
                            end_s=_parse_float(ev.get("end_s")),
                            notes=ev.get("notes") or "",
                            start_frame=ev.get("start_frame"),
                            end_frame=ev.get("end_frame"),
                        )
                    )
                clips[name] = c
            else:
                if obj.get("fps") and not clips[name].fps:
                    clips[name].fps = float(obj["fps"])
    return clips


def _safe_div(num: int, den: int) -> Optional[float]:
    return (num / den) if den > 0 else None


def _metrics_from_counts(tp: int, fp: int, fn: int, tn: int) -> Tuple[Optional[float], Optional[float], Optional[float], Optional[float]]:
    gt_pos = tp + fn
    pred_pos = tp + fp
    if gt_pos == 0 and pred_pos == 0:
        prec, rec, f1 = None, None, None
    else:
        prec = tp / pred_pos if pred_pos > 0 else 0.0
        rec = tp / gt_pos if gt_pos > 0 else 0.0
        f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) > 0 else 0.0
    fpr = _safe_div(fp, fp + tn)
    return prec, rec, f1, fpr


def score_clip(
    gt: ClipGT,
    outputs_dir: Path,
    videos_dir: Optional[Path] = None,
    default_fps: float = 30.0,
) -> Optional[dict]:
    spec_path = outputs_dir / f"{gt.clip}.jsonl"
    if not spec_path.is_file():
        return None
    spec_rows = [json.loads(line) for line in spec_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    n = len(spec_rows)
    if n == 0:
        return None

    debug_path = outputs_dir / f"{gt.clip}.debug.jsonl"
    times: List[float] = []
    fps_samples: List[float] = []
    time_source = "default_fps"

    if debug_path.is_file():
        dbg_rows = [json.loads(line) for line in debug_path.read_text(encoding="utf-8").splitlines() if line.strip()]
        if len(dbg_rows) == n and all("t" in r for r in dbg_rows):
            times = [float(r["t"]) for r in dbg_rows]
            fps_samples = [float(r["fps"]) for r in dbg_rows if float(r.get("fps") or 0.0) > 0]
            time_source = "debug_jsonl"

    if not times:
        for vdir in [videos_dir, outputs_dir]:
            if vdir:
                pts = read_mp4_pts(vdir / f"{gt.clip}.mp4")
                if pts and len(pts) >= n:
                    times = pts[:n]
                    time_source = "mp4_pts"
                    break

    if not times:
        fps_used = gt.fps if (gt.fps and gt.fps > 0) else default_fps
        time_source = "label_fps" if (gt.fps and gt.fps > 0) else "default_fps"
        times = [i / fps_used for i in range(n)]

    active_events = [ev for ev in gt.events if ev.is_active]
    gt_flags = [False] * n
    for ev in active_events:
        assert ev.start_s is not None and ev.end_s is not None
        for i, t in enumerate(times):
            if ev.start_s - EPS <= t <= ev.end_s + EPS:
                gt_flags[i] = True

    pred_flags: List[bool] = []
    lightbar_hits = 0
    for r in spec_rows:
        active = bool(r.get("emergency_active", False))
        pred_flags.append(active)
        if active:
            vehs = r.get("vehicles") or []
            if any(isinstance(v.get("lightbar_box_2d"), list) and len(v["lightbar_box_2d"]) == 4 for v in vehs):
                lightbar_hits += 1

    tp = sum(1 for g, p in zip(gt_flags, pred_flags) if g and p)
    fp = sum(1 for g, p in zip(gt_flags, pred_flags) if (not g) and p)
    fn = sum(1 for g, p in zip(gt_flags, pred_flags) if g and (not p))
    tn = sum(1 for g, p in zip(gt_flags, pred_flags) if (not g) and (not p))

    prec, rec, f1, fpr = _metrics_from_counts(tp, fp, fn, tn)

    ttals: List[float] = []
    event_details: List[dict] = []
    for ev in active_events:
        assert ev.start_s is not None and ev.end_s is not None
        first_alert_t: Optional[float] = None
        for t, p in zip(times, pred_flags):
            if p and (ev.start_s - EPS <= t <= ev.end_s + EPS):
                first_alert_t = t
                break
        if first_alert_t is not None:
            ttal = round(max(0.0, first_alert_t - ev.start_s), 4)
            ttals.append(ttal)
            event_details.append({"start_s": ev.start_s, "end_s": ev.end_s, "detected": True, "first_alert_s": round(first_alert_t, 4), "ttal_s": ttal})
        else:
            event_details.append({"start_s": ev.start_s, "end_s": ev.end_s, "detected": False, "first_alert_s": None, "ttal_s": None})

    pred_pos = tp + fp
    is_trap_clip = len(active_events) == 0
    return {
        "clip": gt.clip,
        "split": gt.split,
        "kind": gt.primary_kind,
        "frames": n,
        "duration_s": round(times[-1] + (times[1] - times[0] if n > 1 else 0.0), 3),
        "time_source": time_source,
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "precision": round(prec, 4) if prec is not None else None,
        "recall": round(rec, 4) if rec is not None else None,
        "f1": round(f1, 4) if f1 is not None else None,
        "fpr": round(fpr, 4) if fpr is not None else None,
        "events_total": len(active_events),
        "events_detected": len(ttals),
        "events_missed": len(active_events) - len(ttals),
        "ttal_s": round(statistics.mean(ttals), 4) if ttals else None,
        "ttals_s": ttals,
        "events": event_details,
        "is_trap_clip": is_trap_clip,
        "trap_false_alarm": bool(is_trap_clip and fp > 0),
        "lightbar_rate": round(lightbar_hits / pred_pos, 4) if pred_pos > 0 else None,
        "mean_fps": round(statistics.mean(fps_samples), 1) if fps_samples else None,
    }


def aggregate_split(name: str, clip_results: List[dict]) -> dict:
    tp = sum(c["tp"] for c in clip_results)
    fp = sum(c["fp"] for c in clip_results)
    fn = sum(c["fn"] for c in clip_results)
    tn = sum(c["tn"] for c in clip_results)
    prec, rec, f1, fpr = _metrics_from_counts(tp, fp, fn, tn)
    all_ttals = [t for c in clip_results for t in c["ttals_s"]]
    fps_vals = [c["mean_fps"] for c in clip_results if c["mean_fps"] is not None]
    pred_pos = tp + fp
    lb_frames = sum(round((c["lightbar_rate"] or 0.0) * (c["tp"] + c["fp"])) for c in clip_results)
    traps = [c for c in clip_results if c["is_trap_clip"]]
    return {
        "split": name,
        "clips": len(clip_results),
        "frames": tp + fp + fn + tn,
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "precision": round(prec, 4) if prec is not None else None,
        "recall": round(rec, 4) if rec is not None else None,
        "f1": round(f1, 4) if f1 is not None else None,
        "fpr": round(fpr, 4) if fpr is not None else None,
        "events_total": sum(c["events_total"] for c in clip_results),
        "events_detected": sum(c["events_detected"] for c in clip_results),
        "events_missed": sum(c["events_missed"] for c in clip_results),
        "mean_ttal_s": round(statistics.mean(all_ttals), 4) if all_ttals else None,
        "median_ttal_s": round(statistics.median(all_ttals), 4) if all_ttals else None,
        "trap_clips_total": len(traps),
        "trap_clips_false_alarm": sum(1 for c in traps if c["trap_false_alarm"]),
        "lightbar_rate": round(lb_frames / pred_pos, 4) if pred_pos > 0 else None,
        "mean_fps": round(statistics.mean(fps_vals), 1) if fps_vals else None,
    }


def _fmt_pct(v: Optional[float]) -> str:
    return "   —  " if v is None else f"{v * 100:5.1f}%"


def _fmt_ttal(c: dict, is_agg: bool = False) -> str:
    key = "mean_ttal_s" if is_agg else "ttal_s"
    if c["events_total"] == 0:
        return "   —   "
    if c[key] is None:
        return " MISSED"
    return f"{c[key]:5.2f} s"


def format_table(clip_results: List[dict], splits: Dict[str, dict]) -> str:
    w_name = max([20] + [len(c["clip"]) for c in clip_results])
    hdr = f"{'Clip':<{w_name}}  {'Split':<5}  {'Kind':<18}  {'Frames':>6}  {'Prec':>6}  {'Rec':>6}  {'F1':>6}  {'FPR':>6}  {'TTAL':>7}  {'FPS':>5}"
    sep = "-" * len(hdr)
    lines = [hdr, sep]
    for c in clip_results:
        fps_s = f"{c['mean_fps']:5.1f}" if c["mean_fps"] is not None else "  —  "
        lines.append(
            f"{c['clip']:<{w_name}}  {c['split']:<5}  {c['kind'][:18]:<18}  {c['frames']:>6}  "
            f"{_fmt_pct(c['precision'])}  {_fmt_pct(c['recall'])}  {_fmt_pct(c['f1'])}  "
            f"{_fmt_pct(c['fpr'])}  {_fmt_ttal(c)}  {fps_s}"
        )
    lines.append(sep)
    for key, label in [("tune", "TOTAL (tune)"), ("test", "TOTAL (test)"), ("all", "TOTAL (all)")]:
        s = splits[key]
        if s["clips"] == 0:
            continue
        fps_s = f"{s['mean_fps']:5.1f}" if s["mean_fps"] is not None else "  —  "
        kind_info = f"{s['clips']} clips ({s['trap_clips_false_alarm']}/{s['trap_clips_total']} trap FA)"
        lines.append(
            f"{label:<{w_name}}  {key:<5}  {kind_info:<18}  {s['frames']:>6}  "
            f"{_fmt_pct(s['precision'])}  {_fmt_pct(s['recall'])}  {_fmt_pct(s['f1'])}  "
            f"{_fmt_pct(s['fpr'])}  {_fmt_ttal(s, is_agg=True)}  {fps_s}"
        )
    return "\n".join(lines)


def evaluate(
    outputs_dir: Path,
    labels_csv: Path,
    labels_dir: Optional[Path] = None,
    videos_dir: Optional[Path] = None,
    out_json: Optional[Path] = None,
    default_fps: float = 30.0,
) -> dict:
    gts = load_labels(labels_csv, labels_dir)
    scored: List[dict] = []
    missing: List[str] = []
    for name in sorted(gts):
        res = score_clip(gts[name], outputs_dir, videos_dir=videos_dir, default_fps=default_fps)
        if res is None:
            missing.append(name)
        else:
            scored.append(res)

    splits = {
        "tune": aggregate_split("tune", [c for c in scored if c["split"] == "tune"]),
        "test": aggregate_split("test", [c for c in scored if c["split"] == "test"]),
        "all": aggregate_split("all", scored),
    }
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "outputs_dir": str(outputs_dir),
        "labels_csv": str(labels_csv),
        "scored_clips": len(scored),
        "missing_clips": missing,
        "splits": splits,
        "per_clip": scored,
    }
    if out_json:
        out_json.parent.mkdir(parents=True, exist_ok=True)
        out_json.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(description="Score emergency vehicle detection JSONL outputs against labels.")
    p.add_argument("--mock", action="store_true", help="Score frontend/mock/ against frontend/mock/labels.csv")
    p.add_argument("--outputs", type=Path, default=Path("outputs"), help="Folder with <clip>.jsonl (default: outputs)")
    p.add_argument("--labels", type=Path, default=Path("data/labels.csv"), help="Path to labels.csv (default: data/labels.csv)")
    p.add_argument("--labels-dir", type=Path, default=None, help="Optional folder with per-clip <clip>.json files")
    p.add_argument("--videos", type=Path, default=None, help="Optional folder with <clip>.mp4 for exact PTS fallback")
    p.add_argument("--out", type=Path, default=Path("eval/results.json"), help="Output JSON path (default: eval/results.json)")
    p.add_argument("--default-fps", type=float, default=30.0, help="Fallback FPS only when debug JSONL, MP4, and label FPS are absent")
    args = p.parse_args(argv)

    if args.mock:
        args.outputs = Path("frontend/mock")
        args.labels = Path("frontend/mock/labels.csv")

    labels_dir = args.labels_dir if args.labels_dir is not None else (args.labels.parent / "labels")
    report = evaluate(
        outputs_dir=args.outputs,
        labels_csv=args.labels,
        labels_dir=labels_dir,
        videos_dir=args.videos,
        out_json=args.out,
        default_fps=args.default_fps,
    )

    if not report["per_clip"]:
        print(f"No matching <clip>.jsonl found in '{args.outputs}' for labels in '{args.labels}'.", file=sys.stderr)
        print("Tip: run `python3 eval/score.py --mock` to test on frontend/mock/.", file=sys.stderr)
        return 1

    print(format_table(report["per_clip"], report["splits"]))
    if report["missing_clips"]:
        print(f"\nSkipped {len(report['missing_clips'])} labeled clip(s) with no output yet: {', '.join(report['missing_clips'])}")
    print(f"\nSaved detailed metrics to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
