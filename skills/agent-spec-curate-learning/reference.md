# agent-spec-curate-learning — reference

Detail kept out of `SKILL.md` (H-067). Read only the section you need.

## Hub-and-spoke brief templates

### Master hub: `.agent-spec/ARCHITECT-CONTEXT.md` (<= 3 KB)

```markdown
# Architect Context

> AI-maintained master brief (<= 3 KB). Structure: `.agent-spec/PROJECT-INDEX.md`;
> hard rules: `.agent-spec/CONSTITUTION.md`. Active facts win on conflict.
> Curated: YYYY-MM-DD via `/agent-spec-curate-learning`.

## Cross-cutting invariants
- <System-wide constraint or boundary, with fact id if backed>

## Feature & task briefs (`.agent-spec/arch/`)
| Brief | Scope / modules | When to read |
|---|---|---|
| [memory-loop](arch/memory-loop.md) | `bin/aspec_memory` | Memory, snapshots, consolidation, or rules |
```

### Spoke brief: `.agent-spec/arch/<slug>.md` (<= 3 KB each)

```markdown
---
topic: short-human-topic
modules: [path/to/module]
files: [path/to/module/core.py]
facts: [20261214-subject-hash]
updated: YYYY-MM-DD
---
# <Feature / Subsystem Title>

## Mental model & boundaries
- <How components fit, ownership boundaries, key invariants>

## Key decisions & why
- <Choice and rationale; cite fact id where applicable>

## Gotchas & dead ends (do not repeat)
- <Pitfalls, superseded approaches, edge-case constraints>
```

- Split by **feature, subsystem, or recurring task** once a brief approaches 3 KB.
- Graphify (`graphify-build.py` + `graphify-cli.py context` / `query`) reads frontmatter `modules` and `files` to surface the matching `arch/<slug>.md` automatically; `links.py` records `kind: "arch"` edges in `links.json`; platform retrieval (`retrieval.py`) indexes both `ARCHITECT-CONTEXT.md` and `arch/*.md` as `"doc"` for `/agent-spec-ask`.
- **Conflict rule:** If an `arch/*.md` statement conflicts with an active fact in `.agent-spec/memory/facts/` or cites a retired fact (`superseded`, `.agent-spec/memory/archived/`, `.agent-spec/memory/forgotten/`), **the active fact wins** (`arch-check` flags retired fact citations).

## Skill ownership & coexistence

Each skill owns one job; `/agent-spec-curate-learning` orchestrates them without duplicating their rules:

| Skill | Owns | When to invoke directly |
|---|---|---|
| `/agent-spec-remember` | Single atomic fact (`add` in crux format, `search`, `forget`) | One confirmed fact right now |
| `/agent-spec-snapshot` | Session narrative (`HANDOFF.md`, `SESSION-SNAPSHOT.md`, `promote`, `rotate`) | End of session or before compact |
| `/agent-spec-compact` | Context reset (delegates capture to `/agent-spec-snapshot`, new chat) | Long thread at a task boundary |
| `/agent-spec-learn` | `recall <task>`, workflow `propose` (3x reuse), standalone `distill` / `consolidate` | Pre-task recall or single-step triage/P2 |
| `/agent-spec-session-review` | Trace-cited grading (`reviews/<id>.json`) + `propose --addresses` | Reviewing a conversation's traces |
| `/agent-spec-index-project` | Structural code graph rebuild (`agent-spec-index`) | After file moves/renames |
| `/agent-spec-curate-learning` | Periodic AI-architect curation across all of the above + hub/spoke briefs | Periodic hygiene or after major milestones |

## `health --json` notes

- **`handoff` vs `hygiene`:** `hygiene` (run at `sessionEnd`) only salvages an orphan `HANDOFF.md` after `120 s` (`HANDOFF_SALVAGE_S`) and runs with `--promote none`. Interactive `handoff` runs immediately and supports `--promote`.
- **`staged` counts:** `actionable` counts corrections plus friction rows with `count >= 2` (matching `consolidate --due`); `waiting_repeat` counts one-off friction rows (`count < 2`) still waiting for a second session.
- **`rule_ready` (v1):** checks active singletons (`rule_line()` via `_rule_check`); multi-fact rule candidates are proposed during P2 consolidation.

## Phase 2 (planned, not yet shipped)

1. Whitelist `.agent-spec/memory/snapshots/LEARNINGS.md` in `bin/aspec_platform/retrieval.py` `AGENT_SPEC_SKIP` so `/agent-spec-ask` can cite archived retention bullets.
2. Add `learnings-index.jsonl` and `RETAIN_STAGE_MAX` batching in `bin/aspec_memory/snapshots.py`.
3. Optional offline LLM distill pass before deleting month archives if regex retention misses lessons.
