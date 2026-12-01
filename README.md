# Hackathon team repo: emergency vehicle detection

Detects active (flashing) emergency vehicles in dashcam video, locally on Intel CPU / iGPU / NPU.
"The pulse, not the picture": YOLO finds vehicles, our temporal analysis decides if their lights flash.
Plan: SPEC.md, PLAN.md, `team/`.

## Run it (any laptop)
```bash
python3 -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt                     # runtime only: requirements.txt
./run.sh path/to/video.mp4                              # or: python backend/run_dev.py path/to/video.mp4
```
Outputs in `outputs/`: `<clip>.mp4` (H.264, overlay + FPS), `<clip>.jsonl` (exact spec), `<clip>.debug.jsonl`.
Options: `--device GPU|NPU|CPU|AUTO`, `--no-video` (fast tuning), `--max-frames N`.

No real clip yet? Make a synthetic one with a known answer and replay its boxes:
```bash
python ai/tools/make_synthetic.py --scene day --out data/synthetic/day.mp4
python backend/run_dev.py data/synthetic/day.mp4 --load-detections data/synthetic/day.gt.json
```
Tests: `python -m pytest` (17 tests, ~25 s). Detector speed per device: `python ai/tools/benchmark.py`.
DL Streamer (Intel laptop): `EVD_DLSTREAMER=1 ./run.sh video.mp4` (draft, B verifies).

## Setup (each person, once, before the event)

```bash
git clone https://github.com/wjn670/localai-hack-workspace.git && cd localai-hack-workspace
git switch <your-lane>   # ai | backend | frontend | pitch (branches already exist)
```

**C (Gemini) also installs the Antigravity CLI and signs in with the Google account that has the Pro plan:**
```bash
brew install --cask antigravity-cli
```
Then `cd` into the repo folder and run `agy` there. Antigravity works on the folder you start it in.

**Windows laptops:**
- Install [Git for Windows](https://git-scm.com/download/win) with default options. Its Git Bash runs our
  `.sh` scripts; Claude Code on Windows needs it anyway.
- Antigravity CLI: `winget install Google.AntigravityCLI` (or the installer from antigravity.google).
- In PowerShell or cmd, use the wrappers: `scripts\team-sync.cmd` and `scripts\publish-clean.cmd "<message>"`.
- `.gitattributes` keeps `.sh` files with Unix line endings, so they run even with Windows Git settings.

**A and B (Claude Code):** open the repo in Claude Code and accept the project settings when asked.
Two hooks in `.claude/settings.json` run `scripts/team-sync.sh`:
- when a session starts, Claude gets a summary of everything teammates pushed to `main`, including
  changes to SPEC/PLAN/DECISIONS/AGENTS;
- on every message (at most every 2 minutes) it fetches again and tells Claude only if something is new.
Use `/start <lane>` to begin a task and `/handoff` to finish one.

**C (Gemini in Antigravity):** open the repo folder in Antigravity. It reads `AGENTS.md` and
`frontend/AGENTS.md` itself. Use the prompts in `prompts.md`: the start prompt runs the same sync script.

**D (pitch, no code):** on GitHub, click **Watch → All Activity** on this repo to get every push.
Read `PITCH_NOTES.md` (what the jury will see, numbers to quote, things to avoid) and `PLAN.md`
(progress). Keep pitch files in `pitch/` or in a shared slides doc.

## Shared context files
| File | Purpose |
|---|---|
| `AGENTS.md` | Rules for every agent (Claude reads it through `CLAUDE.md`) |
| `SPEC.md` | Idea, demo moment, API contract |
| `PLAN.md` | Tasks, owners, status |
| `DECISIONS.md` | What was decided and why |
| `PITCH_NOTES.md` | Feed for the pitch |

## Two repos
- **Workspace repo (this one, private):** all four of us, lane branches, team notes, rough experiments.
- **Jury repo (public at submission):** only B pushes to it, only through `scripts/publish-clean.sh`.

B, once: `git config hackathon.cleanRemote https://github.com/wjn670/localai-hack.git`

At every sync B merges the lane branches into `main`, runs `./run.sh`, then:
```bash
bash scripts/publish-clean.sh "Gate 1: question flows from the UI to the local model"
```
The script exports `origin/main`, drops everything in `.publishignore` (team notes, agent files,
`experiments/`, `scratch/`, `pitch/`), swaps in `README.public.md` as the README, refuses anything
that looks like a secret, and makes one commit in the jury repo. Publishing at every sync gives the
jury repo an honest history spread across the event.

Everyone else merges `origin/main` into their own branch when the sync script says they're behind.
