#!/usr/bin/env python3
"""Mark alerts as right or wrong on your share of the clips (team members C and D). Any laptop.

    python backend/label.py C          # or D (macOS: python3)
    python backend/label.py C --list   # what is yours, what is done

No detection runs here: the alerts come from A's saved results in git. For every clip the video is
downloaded from the team share (once), the review page opens (backend/dlstreamer/review.py), and
"Save" pushes your marks to results/feedback/. C and D have different clips, and a clip that
already has marks from anyone is skipped. Stop any time with Ctrl+C, run again to continue.
Needs only Python and git, on the `backend` branch.
"""
from __future__ import annotations

import argparse
import base64
import gzip
import shutil
import subprocess
import sys
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend" / "dlstreamer"))
from review import Review  # noqa: E402

# A's results we mark: fixed, so everyone sees the same alerts and the split stays the same.
RESULTS_COMMIT = "f404bd0"  # on origin/ai-wip
LOGIC = "27ea49a"  # the code that produced them
# Tune clips only (test clips are locked), split so both get about the same number of alerts.
SHARES = {
    "C": ["day_uk_ambulance_overtake", "trap_night_billboards", "trap_hazard_lights", "still_ambulance_shoulder",
          "snow_ambulance_yielding", "fisheye_ny_ems", "night_medicwest_oncoming", "lowq_russia_pedestrian",
          "trap_recovery_truck_roadworks", "trap_ambulance_lights_off"],
    "D": ["still_dallas_police_roadside", "trap_brakelights_roadworks", "day_au_fire_engine",
          "night_ambulance_trafficjam", "pl_straz_pozarna_czolowka", "trap_school_bus_red_lights",
          "pl_przepuszczanie_karetki", "pl_nieprzepuszczenie_karetki", "us_firetruck_lights_no_siren",
          "trap_seattle_dark_tunnel", "trap_flashing_yellow_turn"],
}


def git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(ROOT)] + list(args), capture_output=True)


def done(clip: str) -> bool:
    return any((ROOT / "results" / "feedback").glob(clip + "__*.json"))


def share_link() -> str:
    """The team's shared folder, asked once and kept in .env (never in git)."""
    env = ROOT / ".env"
    text = env.read_text(encoding="utf-8") if env.exists() else ""
    for line in text.splitlines():
        if line.startswith("EVD_CLIPS_SHARE="):
            return line.split("=", 1)[1].strip()
    link = input("Link to the shared clips folder (https://.../s/...): ").strip()
    if "/s/" not in link:
        sys.exit("That is not a share link.")
    env.write_text(text + ("" if text.endswith("\n") or not text else "\n") + "EVD_CLIPS_SHARE=%s\n" % link,
                   encoding="utf-8")
    return link


def video(clip: str) -> Path:
    path = ROOT / "data" / "clips" / (clip + ".mp4")
    if path.exists():
        return path
    link = share_link()
    base, token = link.split("/s/", 1)
    token = token.split("/")[0].split("?")[0].split("#")[0]
    request = urllib.request.Request("%s/public.php/webdav/clips/%s.mp4" % (base, clip), headers={
        "Authorization": "Basic " + base64.b64encode((token + ":").encode()).decode()})
    print("downloading %s.mp4 ..." % clip, flush=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".part")
    with urllib.request.urlopen(request, timeout=60) as source, part.open("wb") as target:
        shutil.copyfileobj(source, target)
    part.replace(path)
    return path


def alerts_file(clip: str) -> Path:
    packed = git("show", "%s:results/latest/clips/%s.debug.jsonl.gz" % (RESULTS_COMMIT, clip))
    if packed.returncode:
        sys.exit("Cannot read A's results for %s. Run: git fetch origin" % clip)
    path = ROOT / "outputs" / "label" / (clip + ".debug.jsonl")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(gzip.decompress(packed.stdout))
    return path


def push(out: Path, clip: str, who: str):
    git("add", str(out))
    git("commit", "-m", "%s: review marks for %s (logic %s)" % (who, clip, LOGIC), "--", str(out))
    if git("pull", "--rebase", "--autostash").returncode == 0 and git("push").returncode == 0:
        print("sent: %s" % out.name)
    else:
        print("NOT sent (saved in %s). Tell B; `git push` sends it later." % out)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("who", choices=sorted(SHARES), type=str.upper)
    ap.add_argument("--list", action="store_true", help="show your clips and which are done")
    args = ap.parse_args()

    branch = git("rev-parse", "--abbrev-ref", "HEAD").stdout.decode().strip()
    if branch != "backend" and not args.list:
        sys.exit("Run this on the `backend` branch (you are on `%s`): see team/C_D_labeling.md" % branch)
    git("fetch", "origin")
    if git("pull", "--rebase", "--autostash").returncode:
        print("git pull failed: someone else's newest marks may be missing")

    mine = SHARES[args.who]
    todo = [c for c in mine if not done(c)]
    if args.list:
        for clip in mine:
            print("%-5s %s" % ("done" if done(clip) else "todo", clip))
        return 0
    for number, clip in enumerate(todo, 1):
        print("\n=== %d of %d: %s ===" % (number, len(todo), clip), flush=True)
        out = ROOT / "results" / "feedback" / ("%s__%s.json" % (clip, LOGIC))
        server = Review(video(clip), alerts_file(clip), out, LOGIC)
        url = "http://127.0.0.1:%d/" % server.server_address[1]
        print("opening %s   (Save or Skip in the page; Ctrl+C here to stop)" % url, flush=True)
        webbrowser.open(url)
        try:
            server.serve_forever()
        finally:
            server.server_close()
        if server.saved:
            push(out, clip, args.who)
    print("\nNo clips left for %s." % args.who)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nstopped; run the same command to continue")
