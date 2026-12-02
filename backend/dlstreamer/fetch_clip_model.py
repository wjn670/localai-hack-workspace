#!/usr/bin/env python3
"""Copies the "looks like an emergency vehicle" model (ai/evd/looks.py) from the team share.

    python3 backend/dlstreamer/fetch_clip_model.py

The model (ai/models/clip_vitb32/: clip_image.xml + .bin + text.npz, ~170 MB) is too big for git.
This finds it on the team share (link EVD_CLIPS_SHARE in .env, the same as for the clips): a folder
holding clip_image.xml, or an archive with "clip" in its name. Standard library only, so it runs on
the host without our container. Does nothing when the model is already here.
"""
from __future__ import annotations

import base64
import shutil
import sys
import tarfile
import tempfile
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEST = ROOT / "ai" / "models" / "clip_vitb32"
NEEDED = ("clip_image.xml", "clip_image.bin", "text.npz")
SKIP = {"clips", "outputs"}  # big folders of videos and results: the model is not there
MAX_DEPTH = 3


def share() -> tuple:
    url = ""
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if line.startswith("EVD_CLIPS_SHARE="):
                url = line.split("=", 1)[1].strip()
    if "/s/" not in url:
        sys.exit("no EVD_CLIPS_SHARE=https://.../s/<token> in .env (check.sh asks for it once)")
    token = url.split("/s/")[1].split("/")[0].split("?")[0].split("#")[0]
    auth = "Basic " + base64.b64encode((token + ":").encode()).decode()
    return url.split("/s/")[0], auth


def request(url: str, auth: str, method: str = "GET", depth: str = None):
    req = urllib.request.Request(url, method=method, headers={"Authorization": auth})
    if depth is not None:
        req.add_header("Depth", depth)
    return urllib.request.urlopen(req, timeout=60)


def listing(host: str, auth: str, path: str) -> list:
    """[(path, is_folder)] directly inside `path` (WebDAV PROPFIND, depth 1)."""
    url = host + "/public.php/webdav" + urllib.parse.quote(path)
    with request(url, auth, "PROPFIND", "1") as r:
        tree = ET.fromstring(r.read())
    ns = {"d": "DAV:"}
    out = []
    for resp in tree.findall("d:response", ns):
        href = urllib.parse.unquote(resp.find("d:href", ns).text)
        rel = href.split("/public.php/webdav", 1)[1]
        if rel.rstrip("/") == path.rstrip("/"):
            continue
        out.append((rel, resp.find(".//d:collection", ns) is not None))
    return out


def find(host: str, auth: str):
    """('folder', path) holding clip_image.xml, or ('archive', path) with 'clip' in its name."""
    todo, archive = [("/", 0)], None
    while todo:
        path, depth = todo.pop(0)
        try:
            items = listing(host, auth, path)
        except Exception as exc:  # one unreadable folder must not stop the search
            print("  cannot list %s (%s)" % (path, exc))
            continue
        names = {Path(p.rstrip("/")).name: (p, folder) for p, folder in items}
        if "clip_image.xml" in names:
            return "folder", path
        for name, (p, folder) in names.items():
            low = name.lower()
            if not folder and "clip" in low and low.endswith((".tar.gz", ".tgz", ".tar", ".zip")):
                archive = archive or p
            if folder and depth < MAX_DEPTH and name not in SKIP:
                todo.append((p, depth + 1))
    return ("archive", archive) if archive else (None, None)


def download(host: str, auth: str, path: str, dest: Path) -> None:
    url = host + "/public.php/webdav" + urllib.parse.quote(path)
    print("  downloading %s" % path)
    with request(url, auth) as r, open(dest, "wb") as f:
        shutil.copyfileobj(r, f, 1 << 20)


def main() -> int:
    if all((DEST / n).is_file() for n in NEEDED):
        print("CLIP model already here: %s" % DEST)
        return 0
    host, auth = share()
    print("looking for the CLIP model on the team share ...")
    kind, path = find(host, auth)
    if kind is None:
        print("CLIP model not found on the share. Upload ai/models/clip_vitb32/ (made by ai/tools/export_clip.py) "
              "(clip_image.xml, clip_image.bin, text.npz) to the share, then run this again.")
        return 1
    DEST.mkdir(parents=True, exist_ok=True)
    if kind == "folder":
        for name in NEEDED:
            download(host, auth, path.rstrip("/") + "/" + name, DEST / name)
    else:
        with tempfile.TemporaryDirectory() as tmp:
            pack = Path(tmp) / Path(path).name
            download(host, auth, path, pack)
            unpacked = Path(tmp) / "x"
            if pack.name.endswith(".zip"):
                zipfile.ZipFile(pack).extractall(unpacked)
            else:
                with tarfile.open(pack) as t:
                    t.extractall(unpacked, filter="data")
            found = next(unpacked.rglob("clip_image.xml"), None)
            if found is None:
                print("archive %s has no clip_image.xml" % path)
                return 1
            for name in NEEDED:
                shutil.copy(found.parent / name, DEST / name)
    missing = [n for n in NEEDED if not (DEST / n).is_file()]
    if missing:
        print("still missing: %s" % ", ".join(missing))
        return 1
    print("CLIP model ready: %s" % DEST)
    return 0


if __name__ == "__main__":
    sys.exit(main())
