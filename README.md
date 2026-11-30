# Hackathon team repo

<project name and one-liner, filled at kickoff>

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
