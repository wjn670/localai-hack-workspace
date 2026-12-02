#!/usr/bin/env python3
"""Offline data-preparation tool: propose emergency-vehicle flash windows with Gemini.

For every MP4 in data/clips/ that has no confirmed file in data/labels/ (and is NOT
a locked 'test' clip in data/labels.csv), uploads the video to Gemini Files API and
asks for every time span where a police car / ambulance / fire truck is visible WITH
its own active flashing emergency lights on.

Writes data/labels_proposed/<clip>.json in the exact schema of data/labels/<clip>.json
plus `"source": "gemini, unconfirmed"`. A human MUST confirm each proposal in the
labeller before moving it to data/labels/.

Gemini is used ONLY for offline data preparation here — never in the detection program.
Reads GEMINI_API_KEY from .env (never committed).

Usage:
    python3 data/tools/propose_windows.py
    python3 data/tools/propose_windows.py --only de_ddg --limit 5
    python3 data/tools/propose_windows.py --dry-run
"""
from __future__ import annotations

import argparse
import datetime
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import ROOT, load_env, locked_test_clips, probe_video  # noqa: E402

GEMINI_API = "https://generativelanguage.googleapis.com"
DEFAULT_MODEL = "gemini-3.5-flash-lite"

ALLOWED_NO_EVENT_KINDS = {
    "trap-billboard", "trap-turn-signal", "trap-brake",
    "trap-traffic-light", "trap-amber-work", "lights-off", "other",
}

PROMPT = """You are helping prepare ground-truth labels for a dashcam emergency-vehicle detector.
Watch the entire dashcam video carefully and find EVERY time span where an emergency vehicle
(police car, ambulance, or fire truck) is visible in the frame WITH its own active flashing
emergency lights (blue, red, and/or white strobes) turned ON.

Strict rules:
- Report start_s and end_s in seconds from the start of the video with 0.1 s precision.
- Merge continuous flashing of the same pass into one span (from first visible flash until
  the last visible flash or the vehicle leaves the frame). Only split into two spans if the
  vehicle disappears or turns its lights off for > 1 second.
- DO NOT mark:
  * emergency vehicles with their emergency lights OFF (use no_event_kind="lights-off" if no other active EV),
  * brake lights, tail lights, turn signals, hazard lights,
  * tow trucks / road-work / snowplow amber beacons,
  * traffic lights, LED billboards, neon signs, tunnel lights, or reflections on other cars,
  * school bus red stop-arm lights.
- For every active span provide:
  * start_s (number, 0.1 s precision)
  * end_s (number, 0.1 s precision)
  * kind: always "active"
  * vehicle_type: one of "police", "ambulance", "fire_truck", "emergency"
  * distance: "near" or "far"
  * lighting: "day" or "night"
- If there are NO active emergency vehicles in the clip, return events=[] and set no_event_kind
  to the best match from: trap-billboard, trap-turn-signal, trap-brake, trap-traffic-light,
  trap-amber-work, lights-off, other.
Return ONLY valid JSON matching the schema."""

RESPONSE_SCHEMA: Dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "no_event_kind": {"type": "STRING"},
        "events": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "start_s": {"type": "NUMBER"},
                    "end_s": {"type": "NUMBER"},
                    "kind": {"type": "STRING"},
                    "vehicle_type": {"type": "STRING"},
                    "distance": {"type": "STRING", "enum": ["near", "far"]},
                    "lighting": {"type": "STRING", "enum": ["day", "night"]},
                },
                "required": ["start_s", "end_s", "kind", "vehicle_type", "distance", "lighting"],
            },
        },
    },
    "required": ["events"],
}


def _curl(args: List[str], timeout: int = 120) -> subprocess.CompletedProcess:
    cmd = ["curl", "--silent", "--show-error", "--fail-with-body", "--connect-timeout", "30",
           "--max-time", str(timeout)] + args
    return subprocess.run(cmd, capture_output=True, text=True)


def upload_video(video_path: Path, api_key: str) -> Tuple[str, str]:
    """Resumable upload to Gemini Files API. Returns (file_name, file_uri)."""
    size = video_path.stat().st_size
    meta = json.dumps({"file": {"display_name": video_path.name}})
    with tempfile.NamedTemporaryFile(mode="w+", delete=False) as hdr_file:
        hdr_path = Path(hdr_file.name)
    try:
        start = _curl([
            "-X", "POST",
            f"{GEMINI_API}/upload/v1beta/files?key={api_key}",
            "-D", str(hdr_path),
            "-H", "X-Goog-Upload-Protocol: resumable",
            "-H", "X-Goog-Upload-Command: start",
            "-H", f"X-Goog-Upload-Header-Content-Length: {size}",
            "-H", "X-Goog-Upload-Header-Content-Type: video/mp4",
            "-H", "Content-Type: application/json",
            "-d", meta,
        ], timeout=60)
        if start.returncode != 0:
            raise RuntimeError(f"upload start failed: {start.stdout.strip()} {start.stderr.strip()}")
        upload_url = ""
        for line in hdr_path.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.lower().startswith("x-goog-upload-url:"):
                upload_url = line.split(":", 1)[1].strip()
                break
        if not upload_url:
            raise RuntimeError("Gemini upload start did not return x-goog-upload-url header")
    finally:
        hdr_path.unlink(missing_ok=True)

    fin = _curl([
        "-X", "POST", upload_url,
        "-H", f"Content-Length: {size}",
        "-H", "X-Goog-Upload-Offset: 0",
        "-H", "X-Goog-Upload-Command: upload, finalize",
        "--data-binary", f"@{video_path}",
    ], timeout=300)
    if fin.returncode != 0:
        raise RuntimeError(f"upload finalize failed: {fin.stdout.strip()} {fin.stderr.strip()}")
    payload = json.loads(fin.stdout)
    fobj = payload.get("file") or payload
    return fobj["name"], fobj["uri"]


def wait_active(file_name: str, api_key: str, timeout_s: int = 180) -> None:
    """Poll Gemini Files API until the uploaded video is ACTIVE."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        proc = _curl([f"{GEMINI_API}/v1beta/{file_name}?key={api_key}"], timeout=30)
        if proc.returncode != 0:
            raise RuntimeError(f"file status poll failed: {proc.stdout.strip()} {proc.stderr.strip()}")
        data = json.loads(proc.stdout)
        state = data.get("state")
        if state == "ACTIVE":
            return
        if state == "FAILED":
            raise RuntimeError(f"Gemini video processing failed: {data.get('error')}")
        time.sleep(2.0)
    raise TimeoutError(f"Timed out waiting for {file_name} to become ACTIVE")


def delete_remote_file(file_name: str, api_key: str) -> None:
    _curl(["-X", "DELETE", f"{GEMINI_API}/v1beta/{file_name}?key={api_key}"], timeout=30)


def query_gemini(file_uri: str, model: str, api_key: str) -> Dict[str, Any]:
    """Call generateContent on the uploaded video and parse the structured JSON response."""
    body = {
        "contents": [{
            "parts": [
                {"fileData": {"mimeType": "video/mp4", "fileUri": file_uri}},
                {"text": PROMPT},
            ]
        }],
        "generationConfig": {
            "temperature": 0.1,
            "responseMimeType": "application/json",
            "responseSchema": RESPONSE_SCHEMA,
        },
    }
    with tempfile.NamedTemporaryFile(mode="w", suffix=".json", encoding="utf-8", delete=False) as tf:
        json.dump(body, tf)
        req_path = Path(tf.name)
    try:
        proc = None
        for attempt in range(4):
            proc = _curl([
                "-X", "POST",
                f"{GEMINI_API}/v1beta/models/{model}:generateContent?key={api_key}",
                "-H", "Content-Type: application/json",
                "-d", f"@{req_path}",
            ], timeout=180)
            if proc.returncode == 0:
                break
            err_txt = proc.stdout + proc.stderr
            if any(code in err_txt for code in ('"code": 503', '"code": 429', "error: 503", "error: 429")) and attempt < 3:
                wait = 4 * (2 ** attempt)
                print(f"  transient 429/503 from {model}, retrying in {wait}s ...", flush=True)
                time.sleep(wait)
                continue
            break
    finally:
        req_path.unlink(missing_ok=True)

    if proc.returncode != 0:
        raise RuntimeError(f"generateContent failed: {proc.stdout.strip()} {proc.stderr.strip()}")
    resp = json.loads(proc.stdout)
    candidates = resp.get("candidates") or []
    if not candidates:
        raise RuntimeError(f"Empty Gemini response: {resp}")
    parts = (candidates[0].get("content") or {}).get("parts") or []
    text = "".join(p.get("text", "") for p in parts).strip()
    return json.loads(text)


def build_proposal(clip: str, meta: Dict[str, Any], raw: Dict[str, Any]) -> Dict[str, Any]:
    """Format Gemini's response into the exact schema of data/labels/fisheye_ny_ems.json."""
    fps = float(meta["fps"])
    frame_count = int(meta["frame_count"])
    duration_s = float(meta["duration_s"])
    max_frame = max(frame_count - 1, 0)

    events: List[Dict[str, Any]] = []
    for ev in raw.get("events") or []:
        start_s = round(max(0.0, min(float(ev["start_s"]), duration_s)), 1)
        end_s = round(max(start_s, min(float(ev["end_s"]), duration_s)), 1)
        if end_s <= start_s and duration_s > 0:
            continue
        start_frame = max(0, min(round(start_s * fps), max_frame))
        end_frame = max(start_frame, min(round(end_s * fps), max_frame))
        vtype = str(ev.get("vehicle_type") or "emergency").strip()
        dist = str(ev.get("distance") or "").strip()
        light = str(ev.get("lighting") or "").strip()
        notes = ", ".join(x for x in (vtype, dist, light) if x)
        events.append({
            "kind": "active",
            "start_s": start_s,
            "end_s": end_s,
            "start_frame": start_frame,
            "end_frame": end_frame,
            "notes": notes,
        })
    events.sort(key=lambda e: (e["start_s"], e["end_s"]))

    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
    doc: Dict[str, Any] = {
        "version": 1,
        "generated_at": now,
        "source": "gemini, unconfirmed",
        "clip": clip,
        "video_file": f"{clip}.mp4",
        "split": "tune",
        "fps": meta["fps"],
        "frame_count": frame_count,
        "duration_s": meta["duration_s"],
        "fps_source": "ffprobe",
        "variable_frame_rate": bool(meta["variable_frame_rate"]),
        "no_event": len(events) == 0,
        "events": events,
    }
    if not events:
        nek = str(raw.get("no_event_kind") or "other").strip()
        doc["no_event_kind"] = nek if nek in ALLOWED_NO_EVENT_KINDS else "other"
    return doc


def find_target_clips(
    clips_dir: Path,
    labels_dir: Path,
    out_dir: Path,
    only: Optional[str],
    overwrite: bool,
    limit: Optional[int],
) -> Tuple[List[Path], List[str]]:
    """Return (paths_to_process, skipped_test_names). Never returns locked test clips."""
    test_clips = locked_test_clips()
    confirmed = {p.stem for p in labels_dir.glob("*.json")}
    proposed = {p.stem for p in out_dir.glob("*.json")} if out_dir.exists() else set()

    targets: List[Path] = []
    skipped_test: List[str] = []
    for mp4 in sorted(clips_dir.glob("*.mp4")):
        name = mp4.stem
        if only and only not in name:
            continue
        if name in test_clips:
            skipped_test.append(name)
            continue
        if name in confirmed:
            continue
        if not overwrite and name in proposed:
            continue
        targets.append(mp4)
    if limit is not None:
        targets = targets[:limit]
    return targets, skipped_test


def print_summary(rows: List[Tuple[str, str, str, str]]) -> None:
    print()
    print(f"{'CLIP':<34} {'STATUS':<10} {'WINDOWS':<28} {'DETAILS'}")
    print("-" * 100)
    for clip, status, windows, details in rows:
        print(f"{clip:<34} {status:<10} {windows:<28} {details}")


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--clips", type=Path, default=ROOT / "data" / "clips", help="Folder with input MP4s")
    ap.add_argument("--labels", type=Path, default=ROOT / "data" / "labels", help="Confirmed labels folder")
    ap.add_argument("--out", type=Path, default=ROOT / "data" / "labels_proposed", help="Output folder for proposals")
    ap.add_argument("--model", default=DEFAULT_MODEL, help=f"Gemini model (default: {DEFAULT_MODEL})")
    ap.add_argument("--only", default=None, help="Only process clips whose name contains this substring")
    ap.add_argument("--limit", type=int, default=None, help="Process at most N clips")
    ap.add_argument("--overwrite", action="store_true", help="Re-run even if data/labels_proposed/<clip>.json exists")
    ap.add_argument("--dry-run", action="store_true", help="List clips that would be processed without calling Gemini")
    args = ap.parse_args(argv)

    targets, skipped_test = find_target_clips(
        args.clips, args.labels, args.out, args.only, args.overwrite, args.limit
    )
    if skipped_test:
        print(f"Skipped {len(skipped_test)} locked test clip(s) from data/labels.csv.")
    if not targets:
        print("No unlabelled non-test clips to process.")
        return 0

    if args.dry_run:
        rows = []
        for mp4 in targets:
            meta = probe_video(mp4)
            rows.append((mp4.stem, "dry-run", "-", f"{meta['fps']} fps, {meta['frame_count']} frames, {meta['duration_s']} s"))
        print_summary(rows)
        return 0

    api_key = load_env("GEMINI_API_KEY")
    if not api_key:
        sys.exit("Missing GEMINI_API_KEY in .env (or environment). Add GEMINI_API_KEY=... to .env and retry.")

    args.out.mkdir(parents=True, exist_ok=True)
    summary: List[Tuple[str, str, str, str]] = []
    errors = 0

    for i, mp4 in enumerate(targets, 1):
        clip = mp4.stem
        print(f"[{i}/{len(targets)}] {clip} ...", flush=True)
        remote_name = ""
        try:
            meta = probe_video(mp4)
            remote_name, file_uri = upload_video(mp4, api_key)
            wait_active(remote_name, api_key)
            raw = query_gemini(file_uri, args.model, api_key)
            doc = build_proposal(clip, meta, raw)
            out_path = args.out / f"{clip}.json"
            out_path.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")

            if doc["events"]:
                wins = ", ".join(f"{e['start_s']:.1f}-{e['end_s']:.1f}s" for e in doc["events"])
                notes = "; ".join(e["notes"] for e in doc["events"] if e["notes"])
                summary.append((clip, f"{len(doc['events'])} event", wins[:27], notes))
            else:
                summary.append((clip, "no_event", "-", doc.get("no_event_kind", "other")))
        except Exception as exc:
            errors += 1
            print(f"  ERROR on {clip}: {exc}", file=sys.stderr)
            summary.append((clip, "ERROR", "-", str(exc).replace("\n", " ")[:70]))
        finally:
            if remote_name:
                delete_remote_file(remote_name, api_key)

    print_summary(summary)
    print(f"\nWrote proposals to {args.out}. Confirm each clip in the labeller before moving to data/labels/.")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
