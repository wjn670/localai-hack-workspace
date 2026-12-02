# PITCH NOTES

D's feed: what the jury will see, numbers to quote, things to avoid on stage.
Every agent adds one line after a task that changes any of these. Newest at the bottom.

Format: `HH:MM  lane  [feature | number | wow | avoid]  one line`

Examples:
- `14:20  ai  [number]  Answers in 1.8 s on the MacBook Air, 0 bytes leave the laptop`
- `15:05  frontend  [wow]  Answer streams in word by word with a "running on this laptop" badge`
- `16:40  backend  [avoid]  Uploading a PDF over 20 pages takes 40 s, use the 3-page sample`

22:15  frontend  [feature]  Initial projector-safe "Gemini test" page added with local badge, word-by-word streaming, and all UI states
11:01  B  [wow]  Overlay must be obvious: big ALERT banner, different colours for vehicle and lightbar box, FPS + device in the corner
11:01  B  [number]  Show our own F1 / FPR / TTAL on our clips and an FPS table for CPU vs GPU vs NPU
11:01  B  [avoid]  Don't go on stage without a recorded backup demo video
12:30  A  [wow]  Core line: "A parked ambulance is not an emergency, a flashing one is. The difference is in time, not in a picture." See team/STORY.md
12:30  A  [wow]  Show SUSPECT -> CONFIRMED with certainty bar, flash Hz, lightbar box, motion (approaching / stationary / receding)
12:30  A  [feature]  Trap gallery: billboard, turn signal, brake lights, traffic lights, lights off = no alert
12:30  A  [avoid]  Never quote numbers from clips we tuned on, never invent statistics
12:15  frontend  [feature]  Labeling tool ready (frontend/labeler/index.html): L/O keys, frame step, CSV export for data/labels.csv
12:40  frontend  [feature]  Labeler v2: open a folder of clips, timeline with events, autosave to data/labels.csv, progress per clip
12:55  frontend  [feature]  Labeler is frame-exact (real fps + frame numbers read from the file) and exports labels.csv + labels.json to data/ for GitHub
13:40  A  [number]  Synthetic only (not real footage): alert 0.27-0.40 s after the first flash, day and night, 15-60 fps; 0 false alarms on turn signal, brake lights, lights-off ambulance, billboard
13:40  A  [number]  Mac CPU, YOLO11n FP16 + our logic + H.264 encode, 1280x720: ~64 FPS whole pipeline. Intel laptop numbers come from B
13:40  A  [wow]  Overlay: "EMERGENCY 97% | 4.1 Hz blue/red | approaching", cyan LIGHTBAR box, live light-pulse graph, FPS + device
15:10  B  [number]  Intel laptop, DL Streamer, YOLO11n detection only on a generated 720p test pattern (not real footage, not our full pipeline): CPU 52 FPS, GPU 166 FPS, NPU 104 FPS
14:48  D  [number]  Benchmark dataset in shared cloud drive: 36 real-world dashcam clips (24 tune, 12 locked test) spanning 7+ countries, day/night/rain/snow/fisheye, and 13 hard-negative traps (lights-off EVs, school bus red stop lights, amber snowplow, hazards, tunnel lights, billboards)
15:10  B  [number]  Intel laptop, DL Streamer, YOLO11n detection only on a generated 720p test pattern (not real footage, not our full pipeline): CPU 52 FPS, GPU 166 FPS, NPU 104 FPS
16:04  D  [number]  Frame-exact human ground truth complete for 38 clips (46 annotated rows: 26 tune, 12 strictly held-out test clips) ready for eval/score.py F1 / FPR / TTAL scoring
17:02  D  [avoid]  Do NOT demo `day_uk_ambulance_overtake` until tree-shadow / car-paint false alarms (@ 0:03-0:15) are fixed and verified in Nextcloud `/outputs/`
07:08  frontend  [wow]  GlowAI Demo Viewer (`frontend/viewer/index.html` + `python3 frontend/viewer/serve.py`): drag-and-drop video, synced `#F04826` alert timeline, live pulse sparkline, multi-vehicle + lightbar coordinates, processing vs video FPS, and `◌Emergency active` status bar
