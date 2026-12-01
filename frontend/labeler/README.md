# Pulse labeler (for D)

No install. Double-click `index.html` (Chrome or Edge). Nothing is uploaded: videos only play in your browser.

1. **Open folder**: pick the folder with your clips (or drop the videos on the page). A green dot = labeled.
2. Pick **Kind** and **Split** (tune / test) on the right.
3. Play. On the **first flashing frame** press **L**, on the **last flashing frame** press **O** (both frames count).
   A clip with no flashing at all: press **E**.
4. `,` / `.` (or arrow keys) move exactly one frame. The page shows the real frame number and FPS read from the file
   (green line = exact). Fix any row in the table if needed. **[** and **]** switch clips.

## Submit — files match video names (`<clip>.json` & `<clip>.csv`)
- **Option A — automatic into the repo (recommended in Chrome/Edge):**
  1. Click **Connect data/ folder** and pick the `data` folder of your clone once.
  2. Every video `foo.mp4` automatically saves its own **`data/labels/foo.json`** and **`data/labels/foo.csv`** (plus keeps the combined `data/labels.csv` & `data/labels.json` updated for `eval/score.py`).
  3. Double-click **`push-labels.command`** (Mac) or **`push-labels.cmd`** (Windows) to commit and push them to GitHub.
- **Option B — direct download (any browser):**
  - Click **Save `<clip>.json`** to download `<clip>.json` + `<clip>.csv` for the open video, or **Download all clips** to get `<clip>.json` for every labeled video plus `labels.csv`. Move them into `data/labels/` (and `labels.csv` into `data/`), then run the push script.

## File formats
- `data/labels/<clip>.json` — exact same name as `<clip>.mp4`: stores `clip`, `video_file`, `split`, `fps`, `frame_count`, `duration_s`, and `events` with `start_s`, `end_s`, `start_frame`, `end_frame` (0-based, both included).
- `data/labels/<clip>.csv` — per-clip CSV rows matching the video name.
- `data/labels.csv` — combined team contract (`clip,split,event_start_s,event_end_s,kind,notes`) read by `eval/score.py`.

Videos must be H.264 MP4. Dev check: `node frontend/labeler/csv-check.js`.
