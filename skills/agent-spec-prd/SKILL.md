---
name: "agent-spec-prd"
description: >-
  SDLC gate 2: turn requirements and tech spec into MoSCoW stories in 03-PRD.md.
---

# PRD Skill

## Gate & Steps
```bash
./.agent-spec/bin/agent-spec-gate.py check 2
```
`BLOCKED` → stop and name the upstream gate (never synthesize `02-TECH-SPEC.md`).

1. Adopt **@WRITER** (`.agent-spec/personas/WRITER.md`).
2. Read `.agent-spec/sdlc/01-REQUIREMENTS.md` and `02-TECH-SPEC.md`.
3. Write `.agent-spec/sdlc/03-PRD.md` with dependency-ordered MoSCoW stories (`Must/Should/Could/Won't Have`), each linking upstream `REQ-`/`NFR-` IDs and an objectively testable "Done" criterion (`reference.md` § MoSCoW & Checklist). Every `Must Have` must fit gate 1 constraints.
4. Verify the Validation Checklist in `reference.md` (every `REQ-` and `NFR-` covered; no ungrounded service dependencies; `Won't Have` explains deferrals).
5. Run [`self-review`](../agent-spec-self-review/SKILL.md) (2 passes, apply fixes).

## Next gate
`/agent-spec-hld`. State this and stop; record gate 2 first:
```bash
./.agent-spec/bin/agent-spec-gate.py set 2
```
