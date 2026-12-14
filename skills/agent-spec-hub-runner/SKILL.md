---
name: "agent-spec-hub-runner"
description: >-
  Run a workflow skill (agent-spec-wf-*) via Task subagents and agent-spec-run.py.
---

# agent-spec-hub-runner

Input: workflow id (`example` → `/agent-spec-wf-example`) and verbatim request.

## Start & Loop
```bash
RUN=./.agent-spec/bin/agent-spec-run.py
$RUN validate <workflow SKILL.md>
$RUN start --workflow <id> --request "<request verbatim>" [--budget-usd N]
```
Keep `run_id` (exit 3 = refused: fix `error`, never bypass). Resume interrupted runs with `$RUN resume <run_id>`.
While `$RUN status <run_id>` has `ready` steps:
1. Run `$RUN step-start <run_id> <step> --agent <A> --model <tier> [--inputs-json J]` (`tier`: `fast` | `standard` | `deep`). If `"reuse": true`, skip and keep existing output.
2. Execute step:
   - `ai: true` → Task subagent (`agent-spec-search` for read-only lookups, `generalPurpose` otherwise) with step prompt + `context` (or `needs` outputs). If step has `skill:`, pass `--skill <name>` and prepend its `SKILL.md`.
   - `ai: false` → run step shell command (non-zero = failed `--error`).
   - MCP fetch steps → extract fields only, never raw pages.
3. Run `$RUN step-end <run_id> <step> --status success --output-json '<result>' [--tokens-in N --tokens-out N]`. Typed steps (`agents/handoffs/<name>.json`) exit 4 on schema mismatch—fix shape and retry.

## Parallel, Retries, Gates & Finish
- Run all `ready` steps in parallel; never run `waiting` steps or parallelize `writes:` without git (details: `reference.md`).
- Retries/escalation, `gate: human` pause/resume, and `budget_exceeded` stop: `reference.md`.
- Finish with `$RUN finish <run_id>`; summarize `result.json` (`path:line` citations; name failed steps if `partial`/`failed`).
- **Hard stops:** never hand-edit run files, re-run `reuse: true` steps, skip `needs`, or pass secrets.
