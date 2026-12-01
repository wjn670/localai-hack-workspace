#!/usr/bin/env python3
"""Mark alerts as right or wrong on your share of the clips (team members C and D). Any laptop.

    double-click label.cmd (Windows) or label.command (macOS), or:
    python backend/label.py            # asks once whether you are C or D (macOS: python3)
    python backend/label.py --list     # what is yours, what is done

No detection runs here: the alerts come from A's saved results in git. For every clip the video is
downloaded from the team share (once). One browser page (backend/dlstreamer/review.py) goes
through all of them: "Save" sends your marks and shows the next clip.
Marks go to results/feedback/ on the `backend` branch, whatever branch you are on: your own files
and branch are not touched. C and D have different clips; a clip that already has marks is skipped.
Later rounds: new clips (or the same ones) with the newest logic. Each round is one line in
results/review/rounds.txt on the backend branch (no code change for a new round). Clips that are
not in SHARES are split between C and D by themselves; locked test clips are never shown.
Earlier marks are filled in by box overlap, so a round is mostly checking, not marking again.
New clips: a video in the share's clips/ folder that nobody has marked yet is run through the newest
program on this laptop (backend/run_dev.py, a few minutes per clip, the next one in the background
while you mark) and comes last in your queue. That needs the program's libraries (asked once).
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
import re
import subprocess
import sys
import threading
import urllib.parse
import webbrowser
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend" / "dlstreamer"))
from review import Review, read_tracks  # noqa: E402

# A's results we mark: fixed, so everyone sees the same alerts and the split stays the same.
RESULTS_COMMIT = "f404bd0"  # on origin/ai-wip
LOGIC = "27ea49a"  # the code that produced them
# Extra clips (videos in the share, sources in results/label_pool/SOURCES.md): same logic and settings.
POOL_COMMIT = "d5f5d36"  # on origin/label-pool
POOL = {"trap_sequential_workzone_lamps", "us_freeway_moveover_fail", "us_firetruck_pass_attempt",
        "pl_karetka_autostrada", "night_rain_amr_code3", "de_rtw_night_jam", "us_police_suv_far_moveover",
        "pt_ambulance_ahead", "us_firetruck_red_light", "trap_iowa_cop_no_lights", "trap_ni_night_cones",
        "us_newark_firetrucks_roadside", "pl_policja_kia_roadside", "au_ambulance_freeway", "lowq_de_rtw_autobahn",
        "uk_fire_engine_m48", "us_firetruck_far_intersection", "uk_paisley_fire_engine",
        "trap_red_light_brake_lights", "trap_cayman_night_roadworks", "trap_night_overpass_signals"}
# Later rounds, one per line: <logic> <commit>:<folder with <clip>.debug.jsonl.gz> <what changed>
ROUNDS = "results/review/rounds.txt"  # on origin/backend
MARKS = "results/feedback"  # on the backend branch
LOCAL = ROOT / "outputs" / "label"  # not in git: downloads of A's results and your marks
RUN = LOCAL / "run"  # results of the program run on this laptop, one folder per logic version
# Tune clips only (test clips are locked), split so both get about the same number of alerts.
SHARES = {
    "C": ["day_uk_ambulance_overtake", "trap_night_billboards", "trap_hazard_lights", "still_ambulance_shoulder",
          "snow_ambulance_yielding", "fisheye_ny_ems", "night_medicwest_oncoming", "lowq_russia_pedestrian",
          "trap_recovery_truck_roadworks", "trap_ambulance_lights_off",
          "us_preemption_traffic_signal", "us_chp_highway_pullover",
          "trap_sequential_workzone_lamps", "us_freeway_moveover_fail", "us_firetruck_pass_attempt",
          "pl_karetka_autostrada", "night_rain_amr_code3", "de_rtw_night_jam", "us_police_suv_far_moveover",
          "pt_ambulance_ahead", "us_firetruck_red_light", "trap_iowa_cop_no_lights", "trap_ni_night_cones"],
    "D": ["still_dallas_police_roadside", "trap_brakelights_roadworks", "day_au_fire_engine",
          "night_ambulance_trafficjam", "pl_straz_pozarna_czolowka", "trap_school_bus_red_lights",
          "pl_przepuszczanie_karetki", "pl_nieprzepuszczenie_karetki", "us_firetruck_lights_no_siren",
          "trap_seattle_dark_tunnel", "trap_flashing_yellow_turn",
          "uk_red_light_emergency", "pl_policja_nieoznakowane_bmw",
          "us_newark_firetrucks_roadside", "pl_policja_kia_roadside", "au_ambulance_freeway", "lowq_de_rtw_autobahn",
          "uk_fire_engine_m48", "us_firetruck_far_intersection", "uk_paisley_fire_engine",
          "trap_red_light_brake_lights", "trap_cayman_night_roadworks", "trap_night_overpass_signals"],
}


def git(*args: str, env: dict = None) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(ROOT)] + list(args), capture_output=True,
                          env=dict(os.environ, **env) if env else None)


def output(*args: str, env: dict = None) -> str:
    result = git(*args, env=env)
    if result.returncode:
        raise RuntimeError(result.stderr.decode(errors="replace").strip())
    return result.stdout.decode().strip()


def sent_clips() -> set:
    """(clip, logic) that already have marks from anyone, on the backend branch or on this computer."""
    names = git("ls-tree", "--name-only", "origin/backend", MARKS + "/").stdout.decode().split()
    names += [path.name for path in LOCAL.glob("*/*.json")]
    return {tuple(Path(name).stem.split("__", 1)) for name in names if "__" in name}


def later_rounds() -> list:
    """[(round number, logic, where, {clips})] from ROUNDS; round 1 is A's results above."""
    text = git("show", "origin/backend:" + ROUNDS).stdout.decode(errors="replace")
    out = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 2 or line.startswith("#"):
            continue
        logic, where = parts[0], parts[1]
        names = git("ls-tree", "--name-only", where + "/").stdout.decode().split()
        clips = {Path(n).name.split(".")[0] for n in names if n.endswith(".debug.jsonl.gz")} - locked()
        out.append((len(out) + 2, logic, where, clips))
    return out


def locked() -> set:
    """Test clips (data/labels.csv split "test"): never shown, so they stay an honest test."""
    path = ROOT / "data" / "labels.csv"
    rows = [line.split(",") for line in path.read_text(encoding="utf-8").splitlines()[1:]] if path.exists() else []
    return {row[0] for row in rows if len(row) > 1 and row[1].strip() == "test"}


def owner(clip: str, clips: set) -> str:
    """C or D: from SHARES, else every other new clip in name order, so both get half."""
    for who, names in SHARES.items():
        if clip in names:
            return who
    return "CD"[zlib.crc32(clip.encode()) % 2]  # fixed per name, so adding clips moves nobody's


def send(path: Path, who: str) -> bool:
    """Adds one file to the backend branch on GitHub without touching your branch or files."""
    clip, logic = path.stem.split("__", 1)
    index = {"GIT_INDEX_FILE": str(LOCAL / "send.index")}
    error = ""
    for _ in range(4):  # someone else may push at the same moment: try again on top of theirs
        try:
            output("fetch", "origin", "backend")
            base = output("rev-parse", "origin/backend")
            output("read-tree", base, env=index)
            blob = output("hash-object", "-w", str(path))
            output("update-index", "--add", "--cacheinfo", "100644,%s,%s/%s" % (blob, MARKS, path.name), env=index)
            tree = output("write-tree", env=index)
            commit = output("commit-tree", tree, "-p", base, "-m",
                            "%s: review marks for %s (logic %s)" % (who, clip, logic))
            output("push", "origin", commit + ":refs/heads/backend")
        except RuntimeError as problem:
            error = str(problem)
            continue
        (LOCAL / "sent").mkdir(parents=True, exist_ok=True)
        path.replace(LOCAL / "sent" / path.name)
        print("sent: %s" % path.name)
        return True
    print("NOT sent, kept in %s and sent next time. git said:\n%s" % (path, error))
    return False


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
    print("downloading %s.mp4 ..." % clip, flush=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".part")
    # curl, not urllib: it trusts the system's certificates, which some Python installs cannot find
    result = subprocess.run(["curl", "--fail", "--location", "--silent", "--show-error", "--connect-timeout", "60",
                             "--user", token + ":", "--output", str(part),
                             "%s/public.php/webdav/clips/%s.mp4" % (base, clip)], capture_output=True)
    if result.returncode:
        raise RuntimeError("cannot download %s.mp4 (%s). Check the internet and the link: it is the "
                           "EVD_CLIPS_SHARE line in the .env file here."
                           % (clip, result.stderr.decode(errors="replace").strip()))
    part.replace(path)
    return path


def share_clips() -> set:
    """Names of the videos in the share's clips/ folder (empty if the share cannot be read)."""
    base, token = share_link().split("/s/", 1)
    token = token.split("/")[0].split("?")[0].split("#")[0]
    result = subprocess.run(["curl", "--fail", "--silent", "--show-error", "--connect-timeout", "30", "-X", "PROPFIND",
                             "-H", "Depth: 1", "--user", token + ":", base + "/public.php/webdav/clips/"],
                            capture_output=True)
    if result.returncode:
        print("cannot list the share's clips, new clips are left out this time")
        return set()
    hrefs = re.findall(r"<d:href>([^<]*\.mp4)</d:href>", result.stdout.decode(errors="replace"), re.I)
    return {urllib.parse.unquote(h).rsplit("/", 1)[-1][:-4] for h in hrefs}


def program_logic() -> str:
    """The last commit that changed the detection logic (ai/, config/): names the run and its marks."""
    return output("log", "-1", "--format=%h", "--", "ai", "config")


VENV = ROOT / ".venv"  # the program's own Python, when this one cannot take the libraries (not in git)
PROGRAM_PYTHON = [sys.executable]  # the Python that runs the program, set by program_ready()


def venv_python() -> Path:
    return VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def has_libraries(python: str) -> bool:
    return subprocess.run([python, "-c", "import openvino, cv2, numpy, yaml"], capture_output=True).returncode == 0


def program_ready() -> bool:
    """The program's libraries (requirements.txt): this Python, else .venv/, else offered to install
    once into .venv/ (a system Python, e.g. on Ubuntu, may not take packages itself)."""
    for python in (sys.executable, str(venv_python())):
        if Path(python).exists() and has_libraries(python):
            PROGRAM_PYTHON[0] = python
            return True
    answer = input("New clips need the detection program's libraries (OpenVINO, OpenCV; about 150 MB, "
                   "into .venv/ here). Install them now? [Y/n] ").strip().lower()
    if answer not in ("", "y", "yes", "t", "tak"):
        return False
    if not venv_python().exists():
        made = subprocess.run([sys.executable, "-m", "venv", str(VENV)])
        if made.returncode or not venv_python().exists():
            print("Cannot make a Python environment. On Ubuntu/Debian run once:")
            print("    sudo apt install python3-venv python3-pip")
            print("then start this again.")
            return False
    subprocess.run([str(venv_python()), "-m", "pip", "install", "--upgrade", "pip"], capture_output=True)
    subprocess.run([str(venv_python()), "-m", "pip", "install", "-r", str(ROOT / "requirements.txt")])
    if not has_libraries(str(venv_python())):
        print("The install did not work (see the messages above).")
        return False
    PROGRAM_PYTHON[0] = str(venv_python())
    return True


def run_program(clip: str, logic: str) -> Path:
    """The newest program on one clip, on this laptop; the result is kept, so it runs once."""
    debug = RUN / logic / (clip + ".debug.jsonl")
    if debug.exists():
        return debug
    cmd = [PROGRAM_PYTHON[0], str(ROOT / "backend" / "run_dev.py"), str(video(clip)), "--out", str(debug.parent),
           "--no-video"]
    if sys.platform == "darwin":
        cmd += ["--config", str(ROOT / "config" / "mac.yaml")]  # A's settings for Macs
    print("running the program on %s (a few minutes) ..." % clip, flush=True)
    result = subprocess.run(cmd, cwd=ROOT, capture_output=True)
    if result.returncode or not debug.exists():
        raise RuntimeError("the program failed on %s:\n%s" % (clip, result.stderr.decode(errors="replace")[-800:]))
    return debug


def alerts_file(clip: str, logic: str, where: str = None) -> Path:
    if where == "run":
        return run_program(clip, logic)
    if not where:
        where = "%s:results/label_pool" % POOL_COMMIT if clip in POOL else "%s:results/latest/clips" % RESULTS_COMMIT
    packed = git("show", "%s/%s.debug.jsonl.gz" % (where, clip))
    if packed.returncode:
        sys.exit("Cannot read the results for %s. Run: git fetch origin" % clip)
    path = LOCAL / ("%s__%s.debug.jsonl" % (clip, logic))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(gzip.decompress(packed.stdout))
    return path


def overlap(a: list, b: list) -> float:
    """Intersection over union of two boxes [x0, y0, x1, y1]."""
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    area = lambda x: (x[2] - x[0]) * (x[3] - x[1])
    return w * h / (area(a) + area(b) - w * h)


def suggestions(clip: str, debug: Path, logic: str) -> list:
    """A later round starts from the earlier marks (round 1 first): each new alert takes the verdict of the round-1 vehicle
    whose boxes it shares on most of its alert frames (same frames, overlap 0.5+; the round-1 vehicle
    counts on every frame it was seen, since the new logic alerts at other moments). Drawn (missed)
    vehicles are copied as they are. The person checks them and saves."""
    names = git("ls-tree", "--name-only", "origin/backend", MARKS + "/").stdout.decode().split()
    old = [n for n in names if Path(n).name.startswith(clip + "__") and not n.endswith("__%s.json" % logic)]
    old.sort(key=lambda n: not n.endswith("__%s.json" % LOGIC))  # round 1 marks first
    if not old:
        return []
    marks = json.loads(git("show", "origin/backend:" + old[0]).stdout)["marks"]
    seed = [{k: v for k, v in m.items() if k != "frames"} for m in marks if m.get("track_id") is None]
    old_boxes = [(m["verdict"], {f["frame"]: f["box_2d"] for f in m.get("frames", [])})
                 for m in marks if m.get("track_id") is not None]
    for tid, track in read_tracks(debug)["tracks"].items():
        alerted = [(i, box) for i, box, alert, _ in track["frames"] if alert]
        if not alerted:
            continue
        hits = {}
        for n, (verdict, boxes) in enumerate(old_boxes):
            hits[n] = sum(1 for i, box in alerted if i in boxes and overlap(box, boxes[i]) >= 0.5)
        best = max(hits, key=hits.get, default=None)
        if best is not None and hits[best] >= len(alerted) / 2:
            seed.append({"track_id": int(tid), "verdict": old_boxes[best][0]})
    return seed


def who_am_i(asked: str) -> str:
    """C or D: from the command line, else asked once and remembered in .env."""
    env = ROOT / ".env"
    text = env.read_text(encoding="utf-8") if env.exists() else ""
    saved = [line.split("=", 1)[1].strip() for line in text.splitlines() if line.startswith("EVD_LABEL_WHO=")]
    who = (asked or (saved[-1] if saved else "")).upper()
    while who not in SHARES:
        who = input("Who are you, C or D? ").strip().upper()
    if not saved or saved[-1] != who:
        env.write_text(text + ("" if text.endswith("\n") or not text else "\n") + "EVD_LABEL_WHO=%s\n" % who,
                       encoding="utf-8")
    return who


class Queue:
    """Your clips still to do, one after another; the following video downloads in the background."""

    def __init__(self, who: str, clips: list):  # clips: [(clip, logic, where, round number)]
        self.who, self.todo, self.total = who, list(clips), len(clips)
        self.current = None  # (clip, out)
        self.skipped = []  # (clip, why): the video could not be downloaded
        self.loading = None

    def next(self):
        """The next clip whose video can be downloaded; a missing video is skipped, not the end of the session."""
        while self.todo:
            clip, logic, where, number_of_round = self.todo.pop(0)
            if self.loading:
                self.loading.join()
            out = LOCAL / "unsent" / ("%s__%s.json" % (clip, logic))
            number = self.total - len(self.todo)
            print("\n=== %d of %d: %s ===" % (number, self.total, clip + ("  (new clip)" if where == "run" else "  (round %d)" % number_of_round if number_of_round > 1 else "")),
                  flush=True)
            try:
                path = video(clip)
                if where == "run":
                    run_program(clip, logic)
            except RuntimeError as error:
                self.skipped.append((clip, str(error)))
                print("SKIPPED: %s\nIt comes back the next time you start, once the video is on the share." % error)
                continue
            return self.start(clip, logic, where, number_of_round, out, path, number)
        return None

    def start(self, clip: str, logic: str, where: str, number_of_round: int, out: Path, path: Path, number: int):
        title = "%d / %d   %s" % (number, self.total, clip)
        debug = alerts_file(clip, logic, where)
        seed = []
        if where == "run":
            title += "   NEW CLIP, newest program (%s)" % logic
        elif number_of_round > 1:
            seed = suggestions(clip, debug, logic)
            title += "   ROUND %d: %d marks filled in from earlier rounds, please check them" % (number_of_round, len(seed))
        job = (path, debug, out, logic, title, seed)
        self.current = (clip, out)
        if self.todo:
            self.loading = threading.Thread(target=self.prefetch, args=self.todo[0], daemon=True)
            self.loading.start()
        return job

    @staticmethod
    def prefetch(clip: str, logic: str, where: str, _round: int):
        try:
            video(clip)
            if where == "run":
                run_program(clip, logic)
        except Exception as error:  # it is tried again when its turn comes
            print("background work on %s failed: %s" % (clip, error))

    def after(self, saved: bool):
        if saved:
            send(self.current[1], self.who)
        return self.next()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("who", nargs="?", default="", help="C or D (asked once if left out)")
    ap.add_argument("--list", action="store_true", help="show your clips and which are done")
    args = ap.parse_args()
    if args.who and args.who.upper() not in SHARES:
        ap.error("who must be C or D")

    who = who_am_i(args.who)
    if git("fetch", "origin").returncode:
        print("git fetch failed (no internet?): newest marks of others may be missing")
    for path in sorted(LOCAL.glob("unsent/*.json")):
        send(path, who)
    done = sent_clips()

    later = later_rounds()
    newer = {logic for _, logic, _, _ in later}
    done = done | {(clip, LOGIC) for clip, logic in done if logic not in newer}  # any older logic = round 1
    mine = [(c, LOGIC, None, 1) for c in SHARES[who]]
    mine += [(c, logic, where, n) for n, logic, where, clips in later for c in sorted(clips)
             if owner(c, clips) == who]
    share_link()  # ask in the terminal now, not in the middle of a download
    known = set().union(*SHARES.values(), POOL, locked(), *[clips for _, _, _, clips in later])
    marked = {clip for clip, _ in done}
    on_share = share_clips()
    unmarked = on_share - known - marked
    fresh = sorted(c for c in unmarked if owner(c, set()) == who)
    print("share: %d videos, %d nobody has marked yet, %d of them for %s" % (len(on_share), len(unmarked), len(fresh), who))
    if args.list:
        for clip, logic, _, n in mine:
            print("%-5s %-34s round %d" % ("done" if (clip, logic) in done else "todo", clip, n))
        for clip in fresh:
            print("%-5s %-34s new clip" % ("todo", clip))
        return 0
    if fresh and program_ready():
        logic = program_logic()
        mine += [(c, logic, "run", 0) for c in fresh]
    elif fresh:
        print("%d new clips left out: the program's libraries are missing" % len(fresh))
    queue = Queue(who, [item for item in mine if item[:2] not in done])
    first = queue.next()
    if not first:
        if queue.skipped:
            print()
            print("NONE of your %d clips could be downloaded, so there is nothing to show. First error:\n%s\n"
                  "Check the internet and the EVD_CLIPS_SHARE line in the .env file here." % (
                      len(queue.skipped), queue.skipped[0][1]))
            return 1
        print("No clips left for %s." % who)
        return 0
    server = Review(*first, after=queue.after)
    url = "http://127.0.0.1:%d/" % server.server_address[1]
    print("opening %s   (leave this window open; Ctrl+C here stops)" % url, flush=True)
    webbrowser.open(url)
    try:
        server.serve_forever()
    finally:
        server.server_close()
    print("\nDone for now.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except RuntimeError as error:
        sys.exit(str(error))
    except KeyboardInterrupt:
        print("\nstopped; run the same command to continue")
