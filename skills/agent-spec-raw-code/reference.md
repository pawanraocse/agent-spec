# agent-spec-raw-code — reference

Read only when switching task-shape prose formats or triggering Complexity Override.

## Shape Rules (`tight` / `lite`)
- Lead with the answer: a command, a diff, or a verdict.
- Ask for **one** thing at a time, then stop.
- Recommend; never survey rejected branches. Options: three max, one line each.
- No preamble, recap, or tool-call narration. No list of optional next steps; a `Next:` line for work still open stays.
- Never echo an edited file back.

## Task Shapes

| Task | Shape |
|---|---|
| Debug | Issue. Cause. Fix. Verify. |
| Review | Finding. Risk. Fix. |
| Incident | Symptom. Scope. Suspect. Next check. |
| Design | Decision. Trade-off. Recommendation. |
| Status | Done. Blocker. Next. |
| Blocked | `Need <the one thing>.` |

## Break Style For
- Security warnings, confirming a destructive action, anywhere compression is ambiguous, or a question asked twice.

## Complexity Override
This mode cuts filler, not reasoning. When a non-trivial algorithm (crypto, consensus, state machine, novel data structure) fails its own tests once, write the reasoning out: say `"complexity override"`, then `"resuming raw-code"` once green.
