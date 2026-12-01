# Brief D: clips, labels, "jury eye", pitch. `pitch/` + `data/`, branch `pitch`, Gemini in Antigravity, no code

You own the two things that decide how we are judged: **the data we test on** and **the story**.
Without your clips and labels our accuracy numbers don't exist; without your eye we don't see what the
jury will see.

## Tasks in order (PLAN.md 0.4, 1.5, 2.8, 4.1, 4.2)
1. **Clip hunt (H0-H3).** 15-20 dashcam clips (YouTube), 20-60 s each, into the shared Drive folder.
   List each in `data/clips.md`: name, URL, what happens, expected result. Must cover:
   day, night, far away, fisheye dashcam, low quality, Polish (blue only) and North American (red/white)
   vehicles, approaching / stopped / receding ambulances, our car moving while the ambulance stands
   still, and **traps**: turn signals, hazards, brake lights, traffic lights, red/blue billboards,
   tow trucks/road works (amber), police or ambulance with lights **off**.
2. **Labels (H3-H8).** With C's labeling tool (or by hand): second where lights start and stop flashing.
   Rows in `data/labels.csv`: `clip,split,event_start_s,event_end_s,kind,notes`.
   Mark ~12 clips `tune` and ~6 `test`. **The test clips are locked**: nobody tunes on them.
3. **Jury eye (every sync).** Watch the newest output videos the way the jury will. Every miss, false
   alarm, flicker, late alert or ugly overlay -> a row in PLAN.md "Jury-eye findings" (clip @ second).
4. **Pitch (from ~H12).** Read `team/STORY.md`. Choose the name. Find real, sourced figures about
   ambulances delayed at intersections and traffic-light priority systems. Slides + script in `pitch/`.
   Use the numbers from C's results page only. Record the backup demo video. Lead two rehearsals.

## How to use Gemini
Research with sources, draft slides/script, check that every number in the pitch appears in
PITCH_NOTES.md or `eval/results.json`. Never invent a statistic.

## Rules
Edit only `pitch/`, `data/` (+ PLAN/DECISIONS/PITCH_NOTES). Video files stay in Drive, never git.
