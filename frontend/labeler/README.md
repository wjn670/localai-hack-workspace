# Pulse labeler (for D)

No install. Double-click `index.html` (Chrome or Edge). Nothing is uploaded: videos only play in your browser.

1. **Open folder**: pick the folder with your clips (or drop the videos on the page). A green dot = labeled.
2. Pick **Kind** and **Split** (tune / test) on the right.
3. Play. On the **first flashing frame** press **L**, on the **last flashing frame** press **O** (both frames count).
   A clip with no flashing at all: press **E**.
4. `,` / `.` (or arrow keys) move exactly one frame. The page shows the real frame number and FPS read from the file
   (green line = exact). Fix any row in the table if needed. **[** and **]** switch clips.

## Submit (once, then automatic)
1. Click **Connect data/ folder** and pick the `data` folder of your clone of the repo. From then on `labels.csv`
   and `labels.json` are saved there after every change (an existing `labels.csv` there is loaded first).
2. When you are done (or at any time), double-click **`push-labels.command`** (Mac) or **`push-labels.cmd`** (Windows).
   It commits and pushes just those two files on your current branch. A browser cannot run git itself, so this is the one extra click.
   No Chrome/Edge? Use **Download both files**, move them into `data/`, then run the push script.

## Files
- `labels.csv`: the team contract, `clip,split,event_start_s,event_end_s,kind,notes` (clip = video name without extension; seconds from the first frame; an empty-time row = no event in that clip).
- `labels.json`: same labels plus per clip `fps`, `frame_count`, and `start_frame` / `end_frame` (0-based, both included).

Videos must be H.264 MP4. Dev check: `node frontend/labeler/csv-check.js`.
