---
name: "agent-spec"
description: >-
  Router: pick the single best agent-spec skill from state and request.
---

# agent-spec

Routes only; never do the target skill's work inline. Pick one skill, state why in 1 line, invoke it, stop.

## 1. State first
```bash
./.agent-spec/bin/agent-spec-gate.py status
```
Use `<agent-spec-digest>` (never re-read index/snapshot). Direct questions need no route/tool call. Missing `.agent-spec/` or digest on code work → run `python3 "$(cat ~/.cursor/skills/.agent-spec-root)/bin/agent-spec-ensure.py"` (`"next": "/agent-spec-onboard"` → run silently).

## 2. Route (first match wins)

| Request | Skill |
|---|---|
| General coding / edits | `/agent-spec-raw-code` |
| Unknown bug / failed 1st fix | `/agent-spec-investigate` |
| Feature with "should" / SDLC | `/agent-spec-sdlc` |
| Callers, blast radius, layers | `/agent-spec-query-graph` |
| Why was X done / history | `/agent-spec-ask` |
| Files moved / stale graph | `/agent-spec-index-project` |
| First session in repo | `/agent-spec-onboard` |
| Scoped change / gate 5 | `/agent-spec-implement` |
| Diff / PR review | `/agent-spec-review` |
| Full test suite / gate 7 | `/agent-spec-testing` |
| Acceptance vs REQ- (gate 8) | `/agent-spec-validation` |
| Out-of-scope defect risk | `/agent-spec-debt` |
| Save durable fact | `/agent-spec-remember` |
| Session end / >70% / reset | `/agent-spec-snapshot` / `/agent-spec-compact` |
| Expert lens | `/agent-spec-persona <role>` |
| Workflow (`rca`, `pr-review`, `fix-plan`, `eval`, `research`) | `/agent-spec-hub-runner <wf>` |
| Recall fix / curate memory & briefs | `/agent-spec-learn` / `/agent-spec-learn health` |
| Traces / hooks / cost | `/agent-spec-session-review` / `/agent-spec-hook-probe` / `./.agent-spec/bin/agent-spec-tokens.py session` |

## Hard stops
- Two matches → higher row; none → do directly. Never two skills/turn.
- Never route unknown-cause bugs to `/agent-spec-implement`. Never invent skill names.
