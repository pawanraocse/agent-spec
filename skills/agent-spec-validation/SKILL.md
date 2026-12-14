---
name: "agent-spec-validation"
description: >-
  SDLC gate 8: trace requirements to passing tests and write 08-VALIDATION.md.
---

# validation

Looks all the way back to gate 0 so no dropped requirement survives locally consistent handoffs.

## Gate & Steps
```bash
./.agent-spec/bin/agent-spec-gate.py check 8
./.agent-spec/bin/agent-spec-gate.py trace
```
`BLOCKED` → stop and name the upstream gate. Any `REQ-`/`NFR-` missing downstream in `trace` is an immediate **FAIL**.

1. Read `01-REQUIREMENTS.md`, `03-PRD.md`, and `07-TEST-REPORT.md`.
2. Assign exactly one verdict per requirement and NFR:
   - **PASS:** implemented + test name in `07-TEST-REPORT.md` proves it (reading code alone is `NOT-TESTED`, never `PASS`; unmeasured NFR is `NOT-TESTED`).
   - **FAIL:** wrong or missing (`file:line` or dropped after gate 0).
   - **NOT-TESTED:** implemented without proving test/measurement.
   - **DEFERRED:** explicitly recorded out of scope (never reclassify a dropped item as `DEFERRED`).
3. Compare `04-HLD.md` boundaries against `./.agent-spec/bin/graphify-cli.py services`.
4. Write `.agent-spec/sdlc/08-VALIDATION.md` (`reference.md` § Report Template).

## Hard stops & Close
- Never write `SHIP` if any requirement is `FAIL` (only the user may overrule by name). Writes no code—defects return to gate 5.
- Record gate 8, then run `/agent-spec-snapshot`:
```bash
./.agent-spec/bin/agent-spec-gate.py set 8
```
