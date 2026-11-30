# SPEC

Filled at kickoff by A + B with the strongest model. Changes later only when A and B agree.

## Problem and user
<who has the problem, how it hurts today, in 2-3 sentences>

## Why local AI
<privacy / offline / latency / cost: the one reason that makes local essential>

## The 30-second demo moment
<exactly what the jury sees, click by click>

## MVP (must have)
- 

## Non-goals (we will NOT build)
- Login, accounts, settings, deployment, multi-user

## API contract (frontend <-> backend)
```
POST /api/<name>
request:  { ... }
response: streamed text, or { ... }
```
The frontend builds against a fake version of this until the backend is live.

## Judging criteria (from the rules)
- 
