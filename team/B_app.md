# Brief B (Kacper): App lead, `backend/` + `run.sh`, branch `backend`, Claude Code on Windows + Intel laptop

You own everything that makes it run on the judging hardware, plus `main` and the jury repo.
DL Streamer + OpenVINO are a must, and only you can test them, so they come first.

## First (H0-H3, while A builds the backbone)
1. DL Streamer on the Intel laptop (Ubuntu). Check if it's preinstalled; otherwise Intel's Docker image
   (`intel/dlstreamer`). Practise in WSL2 Docker on Windows if the laptop isn't free.
2. `gst-inspect-1.0 gvadetect gvatrack gvapython gvawatermark gvafpscounter vah264dec vah264enc`.
3. Run a sample: `filesrc ! decodebin3 ! gvadetect model=yolo11n_int8.xml device=GPU ! gvatrack !
   gvawatermark ! gvafpscounter ! vah264enc ! h264parse ! mp4mux ! filesink` (adapt to the version).
4. Check: `python -c "import openvino as ov; print(ov.Core().available_devices)"` shows CPU, GPU, NPU.
5. Answer the open questions at the bottom of PLAN.md.

## The backbone is on main
`./run.sh clip.mp4` works now (OpenCV + OpenVINO). Your DL Streamer draft is ready to test:
`backend/dlstreamer/pipeline.sh` + `gva_evd.py` (look for CHECK comments). Done when its JSONL matches
`python backend/run_dev.py` on the same clip. Benchmark: `python ai/tools/benchmark.py` on the laptop.

## Then (PLAN.md 1.3, 1.4, 2.5, 2.6, 3.5)
- Take over `backend/app` from the backbone: CLI, I/O, overlay, JSON writers. One bad frame never crashes.
- `backend/dlstreamer/`: the real pipeline. `gvapython` maps each frame, calls `ai/evd` (same code as
  `run_dev.py`), draws our overlay, writes both JSONL files. Must give the same JSONL as `run_dev.py`.
- `./run.sh <mp4>` on the Intel laptop = the jury command. Output H.264 (browsers can't play `mp4v`).
- Speed: VA-API decode on iGPU, detector every N frames until something is suspected, async inference,
  NPU for the classifier. Make the FPS table CPU / iGPU / NPU for D.
- Overlay v2 from C's design: state, certainty bar, lightbar box, motion, pulse sparkline, FPS + devices.

## Every sync (~2 h)
Merge lanes into main -> `./run.sh` on a test clip -> outputs to Drive -> publish:
`bash scripts/publish-clean.sh "<what's new>"`. Give A a 15-min slot on the laptop for benchmarks.
Once, before the first publish: `git config hackathon.cleanRemote https://github.com/wjn670/localai-hack.git`

## Watch out
Unknown FPS/resolution: use container timestamps. Boxes in original pixels. Test 3 different clips
before every publish. Never force-push main.
