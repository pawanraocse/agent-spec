# agent-spec-learn — reference

Detail moved out of `SKILL.md` (H-067) so the steps stay small; `SKILL.md` names the section to read at each step.

## propose

1. Count reuses per `exp_id`:
   `grep -o '"exp_id": *"[^"]*"' .agent-spec/experience-reuse.jsonl | sort | uniq -c | sort -rn`.
2. Take experiences reused at least 3 times with `status: success`.
3. For each, draft `.agent-spec/skill-proposals/<slug>.md` as an `agent-spec-wf-<slug>` workflow
   run by `/agent-spec-hub-runner <slug>`, never a loose global skill. Carry over the repeated task
   shape, the steps that worked (from its `workflow_id` or gates) and the failure modes seen. Map
   read-only lookups to `agent: agent-spec-search`, deterministic shell steps to `ai: false`, and
   human decisions to `gate: human`. Replace concrete ticket IDs, branches and paths with
   `<KEY>`, `<BRANCH>`, `<PATH>` parameters. Keep the description under 150 characters.
4. Validate it: `python3 bin/agent-spec-run.py validate .agent-spec/skill-proposals/<slug>.md`.
5. Stop. Publishing a proposal is a human decision made in the dashboard's Project › Proposals
   inbox (it validates and copies the draft). Never copy it yourself.

## consolidate

Normally automatic: the session-end hook runs it in the background every 10 sessions or 7 days,
or at 70 active facts (hourly while there, daily when a run could not get down to 40), and the fact write that reaches 70 starts a run at once. It
merges, retires, then trims to 40. It uses cursor-agent or, where one is installed, the local Ollama. Run it here only when
the digest says `memory consolidation due`, which means no model was reachable.

1. `./.agent-spec/bin/agent-spec-memory.py consolidate --prompt` prints the instructions and the
   candidates (duplicate pairs, subjects repeated in the body, topic clusters, staged corrections).
2. Answer it yourself: Write only the `{"actions": [...]}` object to
   `.agent-spec/memory/consolidation-actions.json`. Merge or rewrite only what you are sure of;
   an empty list is a valid answer.
3. `./.agent-spec/bin/agent-spec-memory.py consolidate --apply .agent-spec/memory/consolidation-actions.json`.
   The script validates every action (it rejects a rewrite that drops a negation or a
   backticked identifier), supersedes the old facts, retires what you retire and the older side
   of each conflict (undoable), and queues a constraint's retirement and new facts as proposals. Report its one-line result; do not read the fact files back.
4. Any applied change can be reverted: `consolidate --undo <new fact id>`.
   Over the fact cap, `--prompt` prints one batch of one fact type and asks only for merges and
   retirements; repeat steps 1-3 with `--prompt --batch 2`, `--batch 3` and so on, until the count
   is under the cap or four batches are done. Only a constraint's retirement waits in Inbox › Proposals.
5. Facts observed in 3 or more sessions (`sessions=` in the prompt) that state a standing rule of
   the project may go in a `rule` action. The script admits it only when the rule is no longer
   than the digest lines it replaces; a person approves it in Proposals, which writes
   `.cursor/rules/agent-spec-learned.mdc` and retires the facts
   (`agent-spec-memory.py rule-remove <id>` reverses it). New workflow skills still come only
   from the `propose` mode above.

## health

Folded in from the former curate-learning skill (2026-12-25), which repeated hygiene and
`consolidate`.

1. `./.agent-spec/bin/agent-spec-memory.py health --json`. Report the top 3 actions it implies.
   No `.agent-spec/ARCHITECT-CONTEXT.md`: `agent-spec-memory.py arch-init`.
2. `staged.actionable > 0`: run `distill`. `consolidation.due` or `facts.over_cap`: run
   `consolidate`. `rule_ready` singletons become `rule` proposals.
3. `agent-spec-memory.py arch-check` names stale briefs and the backticked paths in
   `ARCHITECT-CONTEXT.md` and `CONSTITUTION.md` that no longer exist. Fix those lines only.
   Active facts win on conflict. Each brief stays at or under 3 KB.
4. `agent-spec-memory.py index` and `links`. `PROJECT-INDEX.md`'s Graphify block is rewritten by
   every graph build; edit only outside its markers.

`handoff` vs `hygiene`: `hygiene` (at `sessionEnd`) salvages an orphan `HANDOFF.md` after 120 s
(`HANDOFF_SALVAGE_S`) with `--promote none`, and re-checks staged rows against the current
guards. `staged.actionable` counts corrections plus friction rows with `count >= 2`.

### Brief templates

#### Master hub: `.agent-spec/ARCHITECT-CONTEXT.md` (<= 3 KB)

```markdown
# Architect Context

> AI-maintained master brief (<= 3 KB). Structure: `.agent-spec/PROJECT-INDEX.md`;
> hard rules: `.agent-spec/CONSTITUTION.md`. Active facts win on conflict.
> Curated: YYYY-MM-DD via `/agent-spec-learn health`.

## Cross-cutting invariants
- <System-wide constraint or boundary, with fact id if backed>

## Feature & task briefs (`.agent-spec/arch/`)
| Brief | Scope / modules | When to read |
|---|---|---|
| [memory-loop](arch/memory-loop.md) | `bin/aspec_memory` | Memory, snapshots, consolidation, or rules |
```

#### Spoke brief: `.agent-spec/arch/<slug>.md` (<= 3 KB each)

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
- Graphify (`graphify-build.py` + `graphify-cli.py context` / `query`) reads frontmatter `modules` and `files` to surface the matching `arch/<slug>.md` automatically; `links.py` records `kind: "arch"` edges in `links.json`; platform retrieval (`retrieval.py`) indexes `.agent-spec/ARCHITECT-CONTEXT.md`, `.agent-spec/arch/*.md`, and `.agent-spec/memory/snapshots/LEARNINGS.md` as `"doc"` for `/agent-spec-ask`.
- **Conflict rule:** If an `arch/*.md` statement conflicts with an active fact in `.agent-spec/memory/facts/` or cites a retired fact (`superseded`, `.agent-spec/memory/archived/`, `.agent-spec/memory/forgotten/`), **the active fact wins** (`arch-check` flags retired fact citations).
