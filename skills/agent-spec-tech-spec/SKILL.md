---
name: "agent-spec-tech-spec"
description: >-
  SDLC gate 1: check feasibility, lock stack, write NFRs into 02-TECH-SPEC.md.
---

# Tech-spec Skill

## Gate & Steps
```bash
./.agent-spec/bin/agent-spec-gate.py check 1
```
`BLOCKED` → stop and name the missing upstream gate (never synthesize `01-REQUIREMENTS.md`).

1. Adopt **@ARCHITECT** (`.agent-spec/personas/ARCHITECT.md`).
2. Read `.agent-spec/sdlc/01-REQUIREMENTS.md` and `.agent-spec/PROJECT-INDEX.md`. If `PROJECT-INDEX.md` specifies `Stack:`, treat it as locked—never reopen it.
3. Check feasibility for every `REQ-` ID (flag impossible items, third-party rate limits, budget gaps, or index conflicts; never drop silently).
4. Write numeric NFRs (metric + threshold + measurement method; examples in `reference.md`).
5. Run `./.agent-spec/bin/graphify-cli.py context --task "<task>"` if scope is unclear and write `## Complexity` (`Scope: narrow|wide`, `Algorithm: low|high`, `Track: fast-track|algorithm|design|full`, `Rationale: ...`).
6. Output `.agent-spec/sdlc/02-TECH-SPEC.md` and run [`self-review`](../agent-spec-self-review/SKILL.md) (recompute every NFR figure).

## Next gate
`/agent-spec-prd`. State this and stop; record gate 1 first:
```bash
./.agent-spec/bin/agent-spec-gate.py set 1
```
