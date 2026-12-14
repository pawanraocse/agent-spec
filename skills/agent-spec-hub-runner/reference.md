# agent-spec-hub-runner — reference

Detail moved out of `SKILL.md` so the runner loop stays compact; read only when handling parallelism, retries, human gates, or budgets.

## Parallel
- `$RUN status` decides: run every step in `ready` as parallel Task calls in one message; a step in `waiting` names the step it waits behind and the shared files. Never start a waiting step.
- A step with `targets:` and no `writes:` gets `writes` from the blast radius of its targets at `start`; if the dashboard's parallel-steps toggle is off, the next run executes sequentially.
- Any `writes` when the workspace has no git → serialize.

## Retry
- Step errors → `$RUN event <run_id> retry --step <step> --payload-json '{"attempt": n}'`, retry once.
- Second retry → raise `--model` one tier (`fast` → `standard` → `deep`), record `retry`.
- Still failing, or `retries` exhausted → `step-end --status failed --error "<msg>"`.
- Steps that need a failed step → `step-end --status skipped`.

## Human gate
`gate: human` → `$RUN event <run_id> gate.requested --step <step>`, ask the user in chat, wait. Then `$RUN event <run_id> gate.resolved --step <step> --payload-json '{"approved": true}'`. Rejected → `step-end --status skipped`.

## Budget
`step-end` returns `budget_exceeded`. When true: stop, tell the user, wait for approval.
