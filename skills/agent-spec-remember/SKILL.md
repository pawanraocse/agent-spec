---
name: "agent-spec-remember"
description: >-
  Record one durable project fact — a decision, a constraint, a gotcha, a reference. Read back at every session start.
---

# agent-spec-remember

The snapshot is a narrative: right for a human catching up, wrong for an agent that needs
one fact. This is the other half. Each fact is one file, typed and sourced, and the whole
set is put in front of every session by the `SessionStart` digest — so a fact recorded once
is known from then on, without anyone reading anything.

```bash
./.agent-spec/bin/agent-spec-memory.py add \
  --type constraint --subject 'push policy' --source 'SESSION-SNAPSHOT 2026-08-26' \
  'Pushing to main is allowed here at the explicit instruction of the user, overriding the Hard Stops list.'
```

Single quotes, always: inside double quotes a shell runs `` `backticks` `` and `$(…)` as
commands, so the fact is saved mangled, and a permission-gated agent has the call refused.
Facts already written in a snapshot section go in with `agent-spec-memory.py promote`, which
reads them from the file.

## The four types

| Type | Is | Is not |
|---|---|---|
| `constraint` | something that makes work wrong if unknown — a policy, a hard limit, a compliance rule | a preference |
| `decision` | a choice made and the reason, so it is not relitigated every session | a plan |
| `gotcha` | a trap that has already cost someone time | a bug to fix — that is `/agent-spec-debt` |
| `reference` | where an external thing lives: a dashboard, a ticket, a runbook | a file path the graph already knows |

`constraint` is never pruned by age. The other three are.

## Record

- A fact the **code cannot show**. Anything derivable from the repository is not a fact,
  it is a lookup — the graph, `git log` and `CONVENTIONS.md` already answer those, and
  storing them creates a copy that goes stale silently.
- A **decision and its reason**, especially one that reversed an earlier decision.
- A **correction**: something that was believed, turned out wrong, and would otherwise be
  believed again next session.
- In the crux shape: a first line that states the rule on its own, what to do or avoid, in
  at most 160 characters (it is the only line new chats see), then optionally a
  `**Why:**` line and a `**How to apply:**` line. At most 400 bytes in all. A longer fact is
  saved with a note and rewritten later by consolidation; longer than 600 characters is
  refused, because that is a snapshot section, not a fact. Point at a related fact with
  `[[<fact id>]]`; `lint` reports a link that names no fact.

## Do not record

Nothing the repository already records, nothing true only in this chat, no guesses. Detail: `reference.md` in this skill's folder, § Do not record. Read it when you reach this step.

## Read back

```bash
./.agent-spec/bin/agent-spec-memory.py list [--type constraint]
./.agent-spec/bin/agent-spec-memory.py search <keyword>
./.agent-spec/bin/agent-spec-memory.py show <id>
```

## Keep it bounded

Forty facts is the cap. The digest carries only what fits its byte cap, ranked by the files
in play, then constraints, then age. When `list` says the store is over, retire a wrong or
stale fact by id (`forget <id>` moves it aside, recoverable), or preview a prune:

```bash
./.agent-spec/bin/agent-spec-memory.py prune --older-than 180 --dry-run
```

The dashboard's Memory page does the same with Edit, Forget and Prune, each audited.

## Hard stops

- Never record a fact you cannot source.
- Never edit a fact file by hand to change what it says. Facts are a record; a wrong one
  is deleted and replaced, so the correction is visible rather than silent.
- Never use this for anything the code answers. If in doubt, ask the graph first.
