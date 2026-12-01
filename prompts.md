# Prompts for Gemini in Antigravity (C and D)

Antigravity reads AGENTS.md automatically. Paste the first-session prompt once, then use start/end.

## C: first session
```
You are working in our hackathon repo as person C (data tools, eval, demo viewer).
Read AGENTS.md, SPEC.md, PLAN.md, team/C_frontend.md, team/STORY.md and frontend/AGENTS.md.
Summarise in 5 lines what we are building and what my tasks are, in order.
Then start task 0.3: create mock output files in frontend/mock/ that match SPEC.md section 2 exactly,
then the labeling tool in frontend/labeler/. Plan in 3-6 lines first, then build.
Only edit frontend/, eval/, PLAN.md, DECISIONS.md, PITCH_NOTES.md. Commit and push the frontend branch.
```

## D: first session
```
You are working in our hackathon repo as person D (clips, labels, jury eye, pitch). I don't write code.
Read AGENTS.md, SPEC.md, PLAN.md, team/D_pitch.md and team/STORY.md.
Summarise in 5 lines what we are building, why it can win, and what my tasks are, in order.
Then help me with task 0.4: suggest YouTube search phrases for dashcam clips covering every case in
team/D_pitch.md (day, night, far, fisheye, Polish blue lights, North American red/white, every trap),
and create data/clips.md with a table I can fill: name, URL, what happens, expected result.
Only edit pitch/, data/, PLAN.md, DECISIONS.md, PITCH_NOTES.md. Commit and push the pitch branch.
```

## Start a task (C and D)
```
Run `bash scripts/team-sync.sh` (on Windows: `scripts\team-sync.cmd`) and tell me in 3 lines what
teammates changed and whether it affects my lane.
If my branch is behind main and my work is committed, run `git merge origin/main`.
Read SPEC.md, PLAN.md, DECISIONS.md and my brief in team/.
Take the next "todo" task with my letter in PLAN.md, mark it "doing", give me a short plan, then do it.
```

## End a task
```
Check the task's "done when". Update PLAN.md, add decisions to DECISIONS.md, add a PITCH_NOTES.md
line if the jury will see the change or it gives a number. Commit with a clear message and push my branch.
```

## Polish pass (C, after Gate 2)
```
Review the viewer as a tired hackathon judge on a projector at 1280x720.
List the 5 changes that would most improve the first impression, then make them. Follow frontend/AGENTS.md.
```

## Stuck
```
Stop changing code. Explain the root cause of <problem> from what you can see.
If it's outside my lane, write the request in PLAN.md for the right lane instead of fixing it.
```
