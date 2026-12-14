---
name: "agent-spec-requirements"
description: >-
  SDLC gate 0: structure needs into 01-REQUIREMENTS.md with traceable REQ- IDs.
---

# Requirements Skill

## Gate & Steps
```bash
test -f .agent-spec/sdlc/00-INTENT.md && echo present || echo "none — use user input"
```
1. Adopt **@WRITER** (`.agent-spec/personas/WRITER.md`).
2. Read `00-INTENT.md` if present, else the user's raw input.
3. Write `.agent-spec/sdlc/01-REQUIREMENTS.md`: assign unique `REQ-001`, `NFR-001`, `US-001` IDs (gate 8 traces these) with a precise statement and measurable acceptance criteria, plus **Non-goals**, **Constraints**, and `[NEEDS CLARIFICATION: <question>]` (examples in `reference.md`).
4. Ask clarifying questions **one at a time** and wait—never guess or batch five questions.
5. Run [`self-review`](../agent-spec-self-review/SKILL.md) (2 passes, apply fixes).

## Next gate
`/agent-spec-tech-spec` once open `[NEEDS CLARIFICATION]` tags are resolved. State this and stop (do not chain gates).
```bash
./.agent-spec/bin/agent-spec-gate.py set 0
```
