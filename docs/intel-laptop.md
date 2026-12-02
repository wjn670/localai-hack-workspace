# Demo and tests on the Intel laptop

Everything below runs on the Intel Core Ultra laptop (Ubuntu) from the repo folder, through the same
`./run.sh` the jury uses: DL Streamer, YOLO on the iGPU, CLIP on the NPU, flash analysis on the CPU.
The vehicle lock (`ai/evd/lock.py`) is on in every run (`config/default.yaml`); only check.sh's
"before" run switches it off, because that run is the old logic to compare against.

## Once
```bash
bash backend/dlstreamer/install.sh                   # builds the DL Streamer image (Intel's image + our code)
python3 backend/dlstreamer/fetch_clip_model.py       # CLIP model into ai/models/clip_vitb32/ (or export it:
                                                     #   pip install open_clip_torch && python ai/tools/export_clip.py)
bash backend/dlstreamer/docker.sh bash backend/dlstreamer/smoke_test.sh   # elements and devices OK?
```
Videos live in `data/clips/<name>.mp4` (not in git). The scripts fetch a missing clip from the team
share when `.env` holds `EVD_CLIPS_SHARE=https://.../s/<token>`.

## Demo (what the jury sees)
| Command | What |
|---|---|
| `./run.sh video.mp4 [out_dir]` | the jury's command: annotated MP4 + `<clip>.jsonl` + `<clip>.debug.jsonl` |
| `bash backend/dlstreamer/demo.sh` | like watch.sh: a window lists `data/clips/` (or any video on this computer), then the switches (SUSPECT, LIGHTBAR, CLIP, lock: on; grey boxes: off). The run is shown **live in the browser** (http://127.0.0.1:8090/, F = full screen) while it is processed, then frames / alerts / first alert / FPS / devices and a JSONL check; next video until Cancel |
| `bash backend/dlstreamer/demo.sh [clip\|video.mp4]` | one video with the default switches, live |
| `bash backend/dlstreamer/demo.sh --bench [clip]` | + the same video with YOLO on CPU, GPU and NPU and without CLIP: FPS per device |
| `bash backend/dlstreamer/demo.sh --record` | backup videos of every clip in `data/demo_clips.txt` into `outputs/demo/backup/`, each checked against its label (emergency vehicles alert, traps stay quiet) |

No waiting on stage: the browser shows every frame as soon as it is done (the stream comes from the
container, `backend/app/live.py`: nothing to install, no X11 in Docker), and compiled models stay in
`outputs/ov_cache/`, so only the very first run on the laptop compiles YOLO for the GPU and CLIP for
the NPU. Run the demo once before going on stage. The browser tab stays open and follows the next
video by itself. `EVD_LIVE=0` = no live view, the video plays after the run as before.

Before the stage: `--record` once, watch the backups, keep `outputs/demo/backup/` on a USB stick too.
A "CHECK" line in its table means a clip did not do what its label says: pick another clip or look at it.

## Tests (for us)
| Command | What |
|---|---|
| `bash backend/dlstreamer/watch.sh` | pick a video and switches in a window (SUSPECT box, grey boxes on every vehicle, lightbar, CLIP; the vehicle lock is always on), watch the result; same video + switches + code = replayed at once |
| `bash backend/dlstreamer/check.sh 5` | quality on the first 5 reviewed clips: "before" (no CLIP, no evidence counter) vs "after" (today), scored against the team's review marks, with FPS |
| `bash backend/dlstreamer/check.sh` | the same on every reviewed clip (long) |
| `bash backend/dlstreamer/check.sh backend/dlstreamer/lock_on.yaml` | + a third run with these settings, judged against "after" |
| `python -m pytest -q` | unit and pipeline tests (no video, no GPU needed) |

How to read `check.sh`: **real kept** = alert frames on vehicles the team marked as real emergency
vehicles that are still alerted, **false left** = the same for vehicles marked false, **lost** = real
vehicles alerted on under a quarter of their frames, **caught** / **wrong car** / **false alarm per hour**
against the per-vehicle truth, **F1**, **fps**. BETTER = nothing more lost, fewer false alarms, caught at
most 5 points lower. Reports stay in `outputs/check/<logic>/`.

## Switches without editing the config
- `EVD_DEVICE=NPU ./run.sh video.mp4`: YOLO on CPU, GPU (default) or NPU
- `EVD_CONFIG=backend/dlstreamer/no_clip.yaml ./run.sh video.mp4`: any YAML on top of `config/default.yaml`
- `EVD_OVERLAY="suspect=0,idle=1,lightbar=1" ./run.sh video.mp4`: what the overlay draws
- `EVD_RUNNER=opencv ./run.sh video.mp4`: the OpenCV runner instead of DL Streamer
- `EVD_LIVE=1 ./run.sh video.mp4`: the annotated frames live at http://127.0.0.1:8090/ while it runs (`EVD_LIVE_PORT`: another port)
- `EVD_OV_CACHE=0 ./run.sh video.mp4`: compile the models every time (no cache in `outputs/ov_cache/`)
- `EVD_NO_OPEN=1 bash backend/dlstreamer/demo.sh`: never open a window or player (over ssh)
