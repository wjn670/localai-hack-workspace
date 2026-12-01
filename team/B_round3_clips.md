# Round 3: 29 new clips for C and D, to run on the Intel laptop (from A, 2026-12-01)

Kacper: these 29 videos are already in the share's `clips/` folder. Please run the newest program on them
on the Intel laptop (960 px INT8 + ev_v6, much faster there than on a Mac) and publish them as round 3.
Until that line is in `rounds.txt`, the labelling app would run them on C's and D's laptops itself
(Mac settings), so ask C and D to wait for it.

Owners are fixed in `ASSIGN` in `backend/label.py`: **C 15, D 14** (the name-based split would give 17 / 12).
Each clip is a 30 s piece of a YouTube compilation, 720p H.264, no audio. A checked every source video by eye
(dashcam POV, not filmed from inside an emergency vehicle; the ad block in de_ddg 1:18-2:04 is left out).
No event labels yet: these are for marking alerts right/wrong, not for scoring.

## Steps (Intel laptop, repo on `backend` with this merged, EVD_CLIPS_SHARE in .env)

```bash
python3 -c "import sys; sys.path.insert(0,'backend'); import label; [label.video(c) for c in sorted(label.ASSIGN)]"
mkdir -p data/round3 && for c in $(python3 -c "import sys; sys.path.insert(0,'backend'); import label; print(' '.join(sorted(label.ASSIGN)))"); do ln -sf ../clips/$c.mp4 data/round3/; done
L=$(git log -1 --format=%h -- ai config)   # same name the labelling app gives the newest program
python3 ai/tools/run_clips.py --clips data/round3 --out outputs/round3
mkdir -p results/review/$L && for f in outputs/round3/*.debug.jsonl; do gzip -9c "$f" > results/review/$L/$(basename "$f").gz; done
git add results/review/$L && git commit -m "B: round 3 results: 29 new clips, Intel 960 INT8 (logic $L)"
echo "$L $(git rev-parse --short HEAD):results/review/$L 29 new clips (Intel 960 INT8)" >> results/review/rounds.txt
git commit -am "B: round 3 in rounds.txt" && git push origin backend
```

Check: `python3 backend/label.py C --list` shows 15 todo for round 3, `D --list` shows 14.

## Clips
| Name | Owner | Source (YouTube, start) | What it is |
|---|---|---|---|
| de_ddg_0000 | C | https://www.youtube.com/watch?v=euF4mjGpcV8&t=0 (0:00) | German viewer dashcams (DDG): police, ambulance, emergency corridor |
| de_ddg_0026 | D | https://www.youtube.com/watch?v=euF4mjGpcV8&t=26 (0:26) | German viewer dashcams (DDG): police, ambulance, emergency corridor |
| de_ddg_0052 | C | https://www.youtube.com/watch?v=euF4mjGpcV8&t=52 (0:52) | German viewer dashcams (DDG): police, ambulance, emergency corridor |
| de_ddg_0124 | D | https://www.youtube.com/watch?v=euF4mjGpcV8&t=124 (2:04) | German viewer dashcams (DDG): police, ambulance, emergency corridor |
| de_ddg_0153 | C | https://www.youtube.com/watch?v=euF4mjGpcV8&t=153 (2:33) | German viewer dashcams (DDG): police, ambulance, emergency corridor |
| de_ddg_0183 | D | https://www.youtube.com/watch?v=euF4mjGpcV8&t=183 (3:03) | German viewer dashcams (DDG): police, ambulance, emergency corridor |
| de_ddg_0213 | C | https://www.youtube.com/watch?v=euF4mjGpcV8&t=213 (3:33) | German viewer dashcams (DDG): police, ambulance, emergency corridor |
| de_ddg_0243 | D | https://www.youtube.com/watch?v=euF4mjGpcV8&t=243 (4:03) | German viewer dashcams (DDG): police, ambulance, emergency corridor |
| de_ddg_0272 | C | https://www.youtube.com/watch?v=euF4mjGpcV8&t=272 (4:32) | German viewer dashcams (DDG): police, ambulance, emergency corridor |
| de_ddg_0302 | D | https://www.youtube.com/watch?v=euF4mjGpcV8&t=302 (5:02) | German viewer dashcams (DDG): police, ambulance, emergency corridor |
| de_ddg_0332 | C | https://www.youtube.com/watch?v=euF4mjGpcV8&t=332 (5:32) | German viewer dashcams (DDG): police, ambulance, emergency corridor |
| de_ddg_0362 | D | https://www.youtube.com/watch?v=euF4mjGpcV8&t=362 (6:02) | German viewer dashcams (DDG): police, ambulance, emergency corridor |
| de_ddg_0391 | C | https://www.youtube.com/watch?v=euF4mjGpcV8&t=391 (6:31) | German viewer dashcams (DDG): police, ambulance, emergency corridor |
| de_ddg_0421 | D | https://www.youtube.com/watch?v=euF4mjGpcV8&t=421 (7:01) | German viewer dashcams (DDG): police, ambulance, emergency corridor |
| de_ddg_0451 | C | https://www.youtube.com/watch?v=euF4mjGpcV8&t=451 (7:31) | German viewer dashcams (DDG): police, ambulance, emergency corridor |
| de_ddg_0481 | D | https://www.youtube.com/watch?v=euF4mjGpcV8&t=481 (8:01) | German viewer dashcams (DDG): police, ambulance, emergency corridor |
| de_ddg_0510 | C | https://www.youtube.com/watch?v=euF4mjGpcV8&t=510 (8:30) | German viewer dashcams (DDG): police, ambulance, emergency corridor |
| de_ddg_0540 | D | https://www.youtube.com/watch?v=euF4mjGpcV8&t=540 (9:00) | German viewer dashcams (DDG): police, ambulance, emergency corridor |
| de_ddg_0570 | C | https://www.youtube.com/watch?v=euF4mjGpcV8&t=570 (9:30) | German viewer dashcams (DDG): police, ambulance, emergency corridor |
| de_ddg_0600 | D | https://www.youtube.com/watch?v=euF4mjGpcV8&t=600 (10:00) | German viewer dashcams (DDG): police, ambulance, emergency corridor |
| de_rettungsgasse762_0016 | C | https://www.youtube.com/watch?v=GSSB79Gz_Gg&t=16 (0:16) | German compilation #762: blocked emergency corridor |
| de_rettungsgasse762_0046 | D | https://www.youtube.com/watch?v=GSSB79Gz_Gg&t=46 (0:46) | German compilation #762: blocked emergency corridor |
| de_rettungsgasse762_0077 | C | https://www.youtube.com/watch?v=GSSB79Gz_Gg&t=77 (1:17) | German compilation #762: blocked emergency corridor |
| de_rettungsgasse762_0108 | D | https://www.youtube.com/watch?v=GSSB79Gz_Gg&t=108 (1:48) | German compilation #762: blocked emergency corridor |
| de_rettungsgasse762_0139 | C | https://www.youtube.com/watch?v=GSSB79Gz_Gg&t=139 (2:19) | German compilation #762: blocked emergency corridor |
| de_rettungsgasse762_0170 | D | https://www.youtube.com/watch?v=GSSB79Gz_Gg&t=170 (2:50) | German compilation #762: blocked emergency corridor |
| de_rettungsgasse762_0201 | C | https://www.youtube.com/watch?v=GSSB79Gz_Gg&t=201 (3:21) | German compilation #762: blocked emergency corridor |
| de_rettungsgasse762_0232 | D | https://www.youtube.com/watch?v=GSSB79Gz_Gg&t=232 (3:52) | German compilation #762: blocked emergency corridor |
| de_rettungsgasse762_0263 | C | https://www.youtube.com/watch?v=GSSB79Gz_Gg&t=263 (4:23) | German compilation #762: blocked emergency corridor |
