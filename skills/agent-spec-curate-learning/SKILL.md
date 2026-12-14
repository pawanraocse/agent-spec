---
name: "agent-spec-curate-learning"
description: >-
  Curate memory health, handoffs, learnings, arch briefs, and Graphify indexes.
---

# agent-spec-curate-learning

`/agent-spec-curate-learning [full | report | triage | trim | brief | graduate]` (default: `full`).
Python inspects/indexes; **you** curate durable briefs (`<= 3 KB` each; templates & ownership: `reference.md`).

## Full pass (skip clean stages from `health`)
1. **Inspect:** run `./.agent-spec/bin/agent-spec-memory.py health --json`. Missing `.agent-spec/ARCHITECT-CONTEXT.md` → run `agent-spec-memory.py arch-init`.
2. **Handoff & Snapshots:** if `handoff.exists`, inspect `.agent-spec/HANDOFF.md` and run `agent-spec-memory.py handoff`. Review newest `SESSION-SNAPSHOT.md` / rotated snapshots for missed lessons, promote via `/agent-spec-snapshot`, and run `consolidate-snapshots` / `rotate` when due.
3. **Triage:** if `staged.actionable > 0`, run `/agent-spec-learn` `distill` and report pending counts (`fact`, `retire`, `rule`, `skill`).
4. **Consolidate & Graduate:** if `consolidation.due` or `facts.over_cap`, run `/agent-spec-learn` `consolidate`. Surface `health.rule_ready` singletons as `rule` proposals.
5. **Curate Hub & Spokes:** read only stale briefs from `health.arch.briefs`. Update `.agent-spec/ARCHITECT-CONTEXT.md` (**`<= 3 KB`**) and `.agent-spec/arch/<slug>.md` (**`<= 3 KB`**). **Active facts win on conflict.** Validate with `./.agent-spec/bin/agent-spec-memory.py arch-check`.
6. **Refresh:** run `agent-spec-memory.py index`, `agent-spec-memory.py links`, and `./.agent-spec/bin/agent-spec-index`. Report `.agent-spec/PROJECT-INDEX.md` drift only (never overwrite).

## Modes & Hard stops
- `report`: `health` + top 3 actions · `triage`: 1–3 + briefs/index · `trim`: 1+4 + briefs/index · `brief`: 1+5–6 · `graduate`: `rule_ready`.
- Never `add` unconfirmed facts, hand-edit `memory/facts/*.md`, overwrite `PROJECT-INDEX.md`, edit `CONSTITUTION.md`, exceed `3 KB` per brief, or write `agent-spec-learned.mdc`.
