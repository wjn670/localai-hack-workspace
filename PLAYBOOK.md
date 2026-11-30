# Local AI Hackathon Playbook

## Model strategy: "Spec with the big model, build with the workhorse"

Neither pure option is best. Use a hybrid:

| Phase | Model | Time | Output |
|---|---|---|---|
| 1. Spec & plan | **Fable** (or Opus, high effort) | 20–40 min | `SPEC.md` + `PLAN.md` (milestones, 15–30 min tasks each) |
| 2. Build | **Opus** default, **Sonnet** for boilerplate/UI tweaks | most of the day | working code, commit per task |
| 3. Hard problems | **Fable** — only when stuck >20 min or for architecture changes | on demand | root-cause + fix plan |
| 4. Polish & demo | Sonnet / Opus | last 2–3 h | demo flow, README, pitch |

Why not one giant upfront prompt that builds everything?
- Plans written before touching code are wrong in specific ways you only find by running it
  (model too slow on your laptop, library API changed, JSON output flaky). A huge plan
  executed blind compounds those errors.
- Long single runs burn tokens on context; if step 3 breaks, steps 4–10 are wasted.

Why not just ground-up with no plan?
- You lose 1–2 hours to drift and rework. A 30-minute spec is the cheapest time you'll spend.

So: **big model thinks once, small/mid models execute in short, verified steps, big model is the
escalation path.** Keep the plan in files (`SPEC.md`, `PLAN.md`, `CLAUDE.md` status) so any
model/session can pick up without re-explaining.

## Token / time savers
- Keep `CLAUDE.md` under ~80 lines; it's sent with every request.
- `/clear` between unrelated tasks; start new sessions from `PLAN.md`, not from a long chat.
- Use `/compact` when a session gets long instead of letting it balloon.
- Use plan mode (Shift+Tab) for anything touching >3 files.
- Run 2 sessions in parallel on separate parts (e.g. backend vs. frontend) in separate git
  worktrees so they never edit the same files.
- Use subagents for "search/read a lot, report back" so your main context stays clean.
- Ask for diffs, not explanations. "Don't explain, just do it and run the test."

## Kickoff prompt (paste into Fable at minute 0)

```
We're at a Local AI hackathon. Theme/rules: <paste>. Time: <N> hours. Team: 1 human + Claude Code.
Hardware: <Mac model, RAM, GPU>. All inference must run locally.

Our idea: <idea or "propose 3 ideas">.

Do this, concisely:
1. If no idea given: propose 3 ideas scored on wow-factor in a 3-min demo, feasibility in
   <N> h on this hardware, and how much they showcase *local* AI (privacy, offline, latency, cost).
2. For the chosen idea: pick the stack (runtime, specific model + quant that fits in RAM with
   good speed, backend, UI). Justify in 1 line each.
3. Define the demo moment (30 s) and the MVP that delivers it. List explicit non-goals.
4. Write PLAN.md: milestones, each split into tasks of 15–30 min with a "done when" check.
   First milestone = local model answering through our backend end-to-end.
5. List top 5 risks (model too slow, bad JSON, etc.) with a fallback for each.
6. Fill in the CLAUDE.md template below.

Write SPEC.md, PLAN.md, CLAUDE.md to the repo. No code yet.
```

## Per-task prompt (for Opus/Sonnet during build)

```
Next task from PLAN.md: <task>. Done when: <check>.
Do it, run the check, commit. If it takes more than ~30 min or needs a design change, stop and tell me.
```

## Escalation prompt (to Fable when stuck)

```
Stuck for <X> min on: <problem>. Tried: <a, b>. Error/symptom: <paste>.
Find the root cause before proposing fixes. If the approach itself is wrong, say so and give
the smallest alternative that still delivers the demo.
```

## Prepare BEFORE the hackathon (check the rules on pre-written code first!)
- [ ] Install runtime(s): Ollama and/or LM Studio / llama.cpp / MLX. Test GPU acceleration.
- [ ] **Download models in advance** (venue Wi-Fi will be terrible): a fast small chat model
      (3–4B), a stronger one (7–14B, whatever fits RAM), an embedding model, maybe a vision
      model and Whisper for speech. Note tokens/sec for each on your machine.
- [ ] Starter repo skeleton (if allowed): backend with one `/chat` streaming endpoint calling
      the local model, minimal UI, `run.sh`, git initialised. Or at least a tested snippet.
- [ ] Practice JSON/structured output with your chosen model — this is the #1 thing that breaks.
- [ ] Claude Code: log in, check usage limits, enable plugins (context7, superpowers,
      frontend-design), pre-approve common commands to avoid permission prompts.
- [ ] Copy `CLAUDE.md` + `PLAYBOOK.md` from this kit into the repo.
- [ ] Charger, phone hotspot as backup internet, screen recorder for a backup demo video.

## Winning the demo
- Lead with the problem, then show it working live in 30 s. Pull the Wi-Fi cable on stage to
  prove it's local — that's the money shot for a Local AI hackathon.
- Show a number: latency, "0 bytes sent to the cloud", cost = $0, runs on a laptop.
- Record a backup video of the demo 1 hour before the deadline.
