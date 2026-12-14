---
name: "agent-spec-sdlc"
description: >-
  Run features through 9 SDLC gates in order via agent-spec-gate.py; never skip.
---

# sdlc

Reads pipeline state from disk rather than chat memory.

## State & Tracks
```bash
./.agent-spec/bin/agent-spec-gate.py status
./.agent-spec/bin/agent-spec-gate.py reset --feature "<short-name>"
```
Pick one of four tracks from scope & algorithm novelty (`reference.md` § Which gates to run).
Pre-pipeline: `/agent-spec-intent` → `00-INTENT.md` (handoffs only; not a gate).
Gates 0–8 in `.agent-spec/sdlc/`: `requirements` (`01`) → `tech-spec` (`02`) → `prd` (`03`) → `hld` (`04`) → `lld` (`05`) → `implement` → `review` (`06`) → `testing` (`07`) → `validation` (`08`).

## Run One Gate
1. `status` — see current gate.
2. `check <gate>` — if `BLOCKED`, stop and name the upstream gate required first (never invent an upstream doc).
3. Invoke the due gate skill and let it do its own work.
4. Once its artifact exists and [`self-review`](../agent-spec-self-review/SKILL.md) has run: `./.agent-spec/bin/agent-spec-gate.py set <gate>`.
5. **Report done, name the next skill, and stop.** Never chain two gates on one approval.

Traceability check: `./.agent-spec/bin/agent-spec-gate.py trace` (`reference.md` § Requirement traceability).

## Hard stops
- Never pass a gate without its artifact on disk, gate 7 over failing tests, or gate 8 over unmapped `REQ-` IDs. Never hand-edit `STATE.json`.
