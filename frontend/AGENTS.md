# Frontend rules (read with the root AGENTS.md)

This screen is what the jury judges in the first 10 seconds. It must look finished, calm and confident,
and it must make "this runs locally" obvious without anyone explaining it.

## Build order
1. Build the whole demo flow against `src/mock-api` (fake responses that match the contract in SPEC.md).
2. Switch to the real backend with one config flag (`VITE_USE_MOCK=false` or similar). Keep the mock: it is the stage backup.
3. Only then polish.

## Design rules
- One hero screen for the demo moment. Everything else is secondary or cut.
- Projector-safe: test at 1280x720. Body text 18px+, headings 32px+, strong contrast, no thin grey text.
- One accent colour, one font family (e.g. Inter), generous spacing. No gradients-everywhere or emoji UI.
- Streaming: AI text appears word by word. Never a blank screen; show a skeleton or a short status line.
- Make local visible: a small persistent badge "Running on this laptop · 0 bytes sent" and the live
  response time or tokens/s.
- Realistic demo data only, no lorem ipsum. Use the same sample the pitch tells the story about.
- Every state designed: empty, loading, answer, error (friendly line + retry, never a stack trace).
- Motion: subtle, 150-250 ms, only on things that change. Nothing bouncing.
- Before/after or "without us / with us" view if the idea allows it: juries remember contrasts.

## Working with the team
- Only edit files in `frontend/`. Need a backend change? Write it in PLAN.md for lane "backend".
- After any visible change: take a screenshot, and add a PITCH_NOTES.md line if the jury will see it.
