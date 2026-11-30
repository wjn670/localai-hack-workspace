# Prompts for Gemini in Antigravity (person C)

Antigravity reads AGENTS.md automatically. Paste these to start and end each task.

## Start a task
```
Run `bash scripts/team-sync.sh` (on Windows: `scripts\team-sync.cmd`) and tell me in 3 lines what teammates changed and whether it affects the frontend.
If my branch is behind main and my work is committed, run `git merge origin/main`.
Read SPEC.md, PLAN.md, DECISIONS.md and frontend/AGENTS.md.
Take the next "todo" frontend task in PLAN.md, mark it "doing", give me a short plan, then build it.
Only edit files in frontend/ and PLAN.md / DECISIONS.md / PITCH_NOTES.md.
```

## End a task
```
Run the frontend and check the task's "done when".
Update PLAN.md, add decisions to DECISIONS.md, add a PITCH_NOTES.md line if the jury will see the change.
Commit with a clear message and push the frontend branch.
```

## Polish pass (after Gate 2)
```
Review the demo screen as a tired hackathon judge seeing it on a projector at 1280x720.
List the 5 changes that would most improve the first impression, then make them.
Follow frontend/AGENTS.md design rules.
```

## Stuck
```
Stop changing code. Explain the root cause of <problem> from what you can see.
If it's outside frontend/, write the request in PLAN.md for the right lane instead of fixing it.
```
