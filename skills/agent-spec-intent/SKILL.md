---
name: "agent-spec-intent"
description: >-
  Pre-pipeline: capture an idea in the originator's words into 00-INTENT.md.
---

# intent

Captures *what is wanted, why, constraints, non-goals* in the originator's own words before gate 0 adds `REQ-` syntax.

## When to skip
Skip for **fast-track** narrow changes (go to `/agent-spec-implement`) or when you are both originator and builder of a single-requirement change (start at `/agent-spec-requirements`). Use when an idea must survive a handoff or brainstorm.

## Steps
1. Discuss problem, constraints, and non-goals conversationally (no `REQ-`/`NFR-`/`US-` IDs or MoSCoW yet—those belong to gate 0).
2. Write `.agent-spec/sdlc/00-INTENT.md` with sections: **What**, **Why**, **Constraints**, **Non-goals**, **Open questions** (`reference.md`).
3. Read back to the originator and fix any introduced distortion.
4. Run [`self-review`](../agent-spec-self-review/SKILL.md) (2 passes, apply fixes).
5. Commit provenance: `git add .agent-spec/sdlc/00-INTENT.md && git commit -m "intent: <short name>"`.

## Next
`/agent-spec-requirements` (gate 0). State this and stop; this step writes nothing to `STATE.json`.
