# Pulse labeler (for D)

No install. Double-click `index.html` (Chrome or Edge recommended). Nothing is uploaded: videos only play in your browser.

1. **Open folder**: pick the folder with your clips (or drop the videos on the page). Clips appear on the left, a green dot = labeled.
2. Pick **Kind** and **Split** (tune / test) on the right.
3. Play. At the first flash press **L**, at the last flash press **O**. A clip with no flashing at all: press **E**.
4. Fix any row in the table on the right (times, kind, note). **[** and **]** switch clips.
5. **Save labels.csv**: choose `data/labels.csv` once; after that it is updated on every change. To continue an older file, **Open existing labels.csv**.

CSV columns: `clip,split,event_start_s,event_end_s,kind,notes` (clip name = video file name without extension).
Videos must be H.264 MP4 to play in the browser.
