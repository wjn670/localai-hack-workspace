# DECISIONS

One line each, newest at the bottom: `HH:MM  lane  decision. why.`

10:01  A  Sync test: if you see this line in your Claude's team-sync report, hooks work. Reply by adding your own test line below.
10:03  B  Sync test reply: B saw the line from A in team-sync, hooks work.
11:01  B  Draft plan for emergency vehicle detection added to SPEC/PLAN; lanes unchanged for now. Open for team edits.
12:30  A  Approach C agreed: vehicle-first (YOLO + tracker + per-track flash analysis) in Gate 1, flash-first pulse map in Gate 2, fused per track. Night/far vehicles need the second path; innovation story.
12:30  A  Roles: A Wiktor (AI, Mac), B Kacper (app + DL Streamer + Intel laptop, Windows), C data tools/eval/viewer (Mac, Gemini), D clips/labels/jury eye/pitch. Briefs in team/.
12:30  A  Detector trained on images (Roboflow + our clip frames); flash logic designed and tuned, not trained. Clips split tune/test; pitch numbers only from test.
12:30  A  Outputs: H.264 MP4 + exact spec JSONL + debug JSONL. Videos never in git (Drive).
12:30  A  Backbone built once by Fable on main; routine tasks Sonnet, hard problems Opus/Fable.
12:55  D  First 18 clips listed in data/clips.md (12 tune, 6 test), URLs found by agent, expected results to be confirmed by eye. Videos go to Drive only.
