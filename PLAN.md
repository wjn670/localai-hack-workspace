# PLAN

Status: todo / doing / done / cut. Each task 15-30 min, with a "done when" check.
Agents update the status line at the end of every task.

## Gate 1: a question goes from UI to backend to local model and back, on main
| # | Task | Lane | Status | Done when |
|---|---|---|---|---|
| 1 | Local model answers the core prompt as valid JSON | AI | todo | script prints parsed JSON in < 3 s |
| 2 | Streaming endpoint from SPEC | backend | todo | `curl` shows streamed tokens |
| 3 | Demo screen against fake API | frontend | todo | full demo flow clickable with fake data |
| 4 | Pitch outline v1 | pitch | todo | 5 slides drafted |
| 5 | Gemini setup test | frontend | done | `frontend/index.html` titled "Gemini test" follows design rules |

## Gate 2: feature freeze, the whole demo flow works on main
| # | Task | Lane | Status | Done when |
|---|---|---|---|---|

## Gate 3: demo freeze, `git tag demo`, backup video recorded
| # | Task | Lane | Status | Done when |
|---|---|---|---|---|

## Later (only if everything above is done)
- 
