#!/usr/bin/env python3
"""Offline data-preparation tool: fetch, cut, record, and upload dashcam clips.

Reads a CSV with columns: name,url,start_s,end_s,notes
For each row:
  1. Skips locked 'test' clips (from data/labels.csv) and names already on the Nextcloud share.
  2. Downloads the source video with yt-dlp into a temp folder.
  3. Cuts [start_s, end_s] with ffmpeg (re-encodes H.264, keeps original FPS, no audio changes)
     and saves to data/clips/<name>.mp4.
  4. Appends the source row to data/clips_sources.csv.
  5. Uploads data/clips/<name>.mp4 to the team Nextcloud share clips/ folder over WebDAV
     using EVD_CLIPS_SHARE from .env (same WebDAV auth as backend/label.py, using PUT).

Usage:
    python3 data/tools/fetch_clips.py my_clips.csv
    python3 data/tools/fetch_clips.py my_clips.csv --dry-run
    python3 data/tools/fetch_clips.py my_clips.csv --no-upload
"""
from __future__ import annotations

import argparse
import csv
import datetime
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.parse
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import ROOT, load_env, locked_test_clips  # noqa: E402

SOURCES_HEADER = ["name", "url", "start_s", "end_s", "notes", "fetched_at"]


def parse_share(link: str) -> Tuple[str, str]:
    """Extract (base_url, share_token) from a Nextcloud share URL, matching backend/label.py."""
    if "/s/" not in link:
        raise ValueError("EVD_CLIPS_SHARE must be a Nextcloud share URL containing '/s/'")
    base, token = link.split("/s/", 1)
    token = token.split("/")[0].split("?")[0].split("#")[0]
    if not token:
        raise ValueError("Could not parse share token from EVD_CLIPS_SHARE")
    return base.rstrip("/"), token


def share_clips(base: str, token: str) -> Set[str]:
    """List existing .mp4 stems in the share's clips/ folder via WebDAV PROPFIND."""
    proc = subprocess.run(
        [
            "curl", "--fail", "--silent", "--show-error", "--connect-timeout", "30",
            "-X", "PROPFIND", "-H", "Depth: 1",
            "--user", f"{token}:",
            f"{base}/public.php/webdav/clips/",
        ],
        capture_output=True,
    )
    if proc.returncode != 0:
        err = proc.stderr.decode(errors="replace").strip()
        raise RuntimeError(f"Cannot list Nextcloud clips/ folder ({err}). Check EVD_CLIPS_SHARE in .env.")
    hrefs = re.findall(r"<d:href>([^<]*\.mp4)</d:href>", proc.stdout.decode(errors="replace"), re.I)
    return {urllib.parse.unquote(h).rsplit("/", 1)[-1][:-4] for h in hrefs}


def upload_clip(local_path: Path, base: str, token: str) -> None:
    """Upload <name>.mp4 to Nextcloud clips/ over WebDAV PUT (mirroring backend/label.py)."""
    remote_name = urllib.parse.quote(local_path.name)
    url = f"{base}/public.php/webdav/clips/{remote_name}"
    proc = subprocess.run(
        [
            "curl", "--fail", "--silent", "--show-error", "--connect-timeout", "60",
            "--user", f"{token}:",
            "-X", "PUT", "--upload-file", str(local_path), url,
        ],
        capture_output=True,
    )
    if proc.returncode != 0:
        err = proc.stderr.decode(errors="replace").strip()
        raise RuntimeError(f"WebDAV PUT failed for {local_path.name}: {err}")


def sanitize_name(raw: str) -> str:
    name = raw.strip()
    if name.lower().endswith(".mp4"):
        name = name[:-4]
    if not name or "/" in name or "\\" in name or ".." in name:
        raise ValueError(f"Invalid clip name: {raw!r}")
    return name


def download_source(url: str, tmp_dir: Path) -> Path:
    """Download video with yt-dlp into tmp_dir and return the downloaded file path."""
    out_tpl = str(tmp_dir / "source.%(ext)s")
    cmd = [
        "yt-dlp",
        "--no-playlist",
        "-f", "bv*[ext=mp4]+ba[ext=m4a]/bv*+ba/b",
        "-o", out_tpl,
        url,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"yt-dlp failed: {proc.stderr.strip() or proc.stdout.strip()}")
    files = [p for p in tmp_dir.iterdir() if p.is_file() and not p.name.endswith(".part")]
    if not files:
        raise RuntimeError("yt-dlp finished without creating a file")
    return max(files, key=lambda p: p.stat().st_size)


def cut_h264(src: Path, dst: Path, start_s: str, end_s: str) -> None:
    """Cut [start_s, end_s] and re-encode H.264, preserving original FPS and audio stream."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    part = dst.with_suffix(".part.mp4")

    def run_ffmpeg(audio_codec: str) -> subprocess.CompletedProcess:
        cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(src)]
        if start_s:
            cmd += ["-ss", start_s]
        if end_s:
            cmd += ["-to", end_s]
        cmd += [
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20", "-preset", "veryfast",
            "-fps_mode", "passthrough",
            "-c:a", audio_codec,
            "-movflags", "+faststart",
            str(part),
        ]
        return subprocess.run(cmd, capture_output=True, text=True)

    proc = run_ffmpeg("copy")
    if proc.returncode != 0:
        # Some WebM/Opus sources cannot be stream-copied into MP4 without re-encoding audio.
        proc2 = run_ffmpeg("aac")
        if proc2.returncode != 0:
            part.unlink(missing_ok=True)
            raise RuntimeError(f"ffmpeg failed: {proc2.stderr.strip() or proc.stderr.strip()}")
        print("  note: source audio codec incompatible with MP4 copy; transcoded audio to AAC")
    part.replace(dst)


def append_source(sources_csv: Path, row: Dict[str, str]) -> None:
    """Append fetched clip provenance to data/clips_sources.csv."""
    exists = sources_csv.exists() and sources_csv.stat().st_size > 0
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    sources_csv.parent.mkdir(parents=True, exist_ok=True)
    with sources_csv.open("a", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=SOURCES_HEADER)
        if not exists:
            w.writeheader()
        w.writerow({
            "name": row["name"],
            "url": row["url"],
            "start_s": row["start_s"],
            "end_s": row["end_s"],
            "notes": row["notes"],
            "fetched_at": now,
        })


def read_input_csv(csv_path: Path) -> List[Dict[str, str]]:
    with csv_path.open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        required = {"name", "url", "start_s", "end_s", "notes"}
        if not reader.fieldnames or not required.issubset({h.strip() for h in reader.fieldnames}):
            raise ValueError(f"CSV must have header columns: name,url,start_s,end_s,notes (got {reader.fieldnames})")
        rows: List[Dict[str, str]] = []
        for raw in reader:
            name_raw = (raw.get("name") or "").strip()
            url = (raw.get("url") or "").strip()
            if not name_raw or name_raw.startswith("#"):
                continue
            rows.append({
                "name": sanitize_name(name_raw),
                "url": url,
                "start_s": (raw.get("start_s") or "").strip(),
                "end_s": (raw.get("end_s") or "").strip(),
                "notes": (raw.get("notes") or "").strip(),
            })
        return rows


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("csv_file", type=Path, help="Input CSV with columns: name,url,start_s,end_s,notes")
    ap.add_argument("--clips-dir", type=Path, default=ROOT / "data" / "clips", help="Local output folder")
    ap.add_argument("--sources-csv", type=Path, default=ROOT / "data" / "clips_sources.csv", help="Provenance CSV")
    ap.add_argument("--no-upload", action="store_true", help="Skip WebDAV listing and upload (local only)")
    ap.add_argument("--dry-run", action="store_true", help="Show what would be fetched/skipped without downloading")
    args = ap.parse_args(argv)

    for tool in ("yt-dlp", "ffmpeg", "curl"):
        if not shutil.which(tool):
            sys.exit(f"Required tool not found on PATH: {tool}")

    rows = read_input_csv(args.csv_file)
    if not rows:
        print("Input CSV has no rows.")
        return 0

    test_clips = locked_test_clips()
    base = token = ""
    remote_existing: Set[str] = set()
    if not args.no_upload:
        link = load_env("EVD_CLIPS_SHARE")
        if not link:
            sys.exit("Missing EVD_CLIPS_SHARE in .env (or pass --no-upload).")
        base, token = parse_share(link)
        remote_existing = share_clips(base, token)
        print(f"Found {len(remote_existing)} existing clip(s) on the Nextcloud share.")

    errors = 0
    for i, row in enumerate(rows, 1):
        name = row["name"]
        if name in test_clips:
            print(f"[{i}/{len(rows)}] skip {name}: locked 'test' clip in data/labels.csv")
            continue
        if not args.no_upload and name in remote_existing:
            print(f"[{i}/{len(rows)}] skip {name}: already exists on Nextcloud share")
            continue
        if not row["url"]:
            print(f"[{i}/{len(rows)}] skip {name}: empty URL")
            continue

        dst = args.clips_dir / f"{name}.mp4"
        span = f"{row['start_s'] or '0'}..{row['end_s'] or 'end'}s"
        if args.dry_run:
            print(f"[{i}/{len(rows)}] would fetch {name} ({span}) -> {dst}")
            continue

        print(f"[{i}/{len(rows)}] fetching {name} ({span}) ...", flush=True)
        try:
            with tempfile.TemporaryDirectory(prefix="fetch_clip_") as td:
                src = download_source(row["url"], Path(td))
                cut_h264(src, dst, row["start_s"], row["end_s"])
            append_source(args.sources_csv, row)
            if not args.no_upload:
                print(f"  uploading {dst.name} to Nextcloud clips/ ...", flush=True)
                upload_clip(dst, base, token)
                remote_existing.add(name)
            print(f"  done: {dst}")
        except Exception as exc:
            errors += 1
            print(f"  ERROR on {name}: {exc}", file=sys.stderr)

    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
