---
name: "agent-spec-snapshot"
description: >-
  Append a dated section to SESSION-SNAPSHOT.md, rotate the old ones, promote durable facts to memory. Use at session end.
---

# agent-spec-snapshot

## When to run

- **Session end** — you are about to close the chat.
- **Context at ~70%** — prevents silent truncation of the history the next session needs.
- **Before `/agent-spec-compact`** — state must be written to disk before the context is reset.
  A compact without a snapshot loses everything the session learned.

## Steps

1. Review the chat history for the current session.
2. Summarise completed tasks, modified files, and next steps.
3. **Append a new dated section to `.agent-spec/SESSION-SNAPSHOT.md`; do not overwrite the
   file.** The snapshot is a running record — corrections to earlier work, decisions locked
   and later reversed, and the reasoning behind them are its most valuable content, and an
   overwrite destroys all of it.
4. **One snapshot file per repository.** Its location is the project's call (`.agent-spec/`
   by default, repository root where `AGENTS.md` says so) — but creating a second copy in
   the other place fragments the history across two files, which is the failure this rule
   prevents. Check `AGENTS.md` before writing.

Record: what was built, what broke, decisions locked or still open, **corrections made to
your own earlier work**, and which files the next session should load.

Use this shape. The `sessionStart` digest lifts the heading, the first three `### Open`
bullets and the `### Load next session` line into every new chat, so a section without
them resumes with a title and nothing else:

```markdown
## YYYY-MM-DD — <one-line theme>

### Done
- <what was built, with commit hashes when committed>

### Corrections
- <what you got wrong earlier in the session, and the fix>

### Open
- <most important unfinished item first; one bullet each, one or two sentences>

### Load next session
`path/one.py`, `path/two.md`
```

## Promote the durable facts

Anything still true in three months also becomes a fact. Cheapest: write the section to `.agent-spec/HANDOFF.md`, then `./.agent-spec/bin/agent-spec-memory.py handoff --promote 2,4 --type decision`. Never type a fact into a double-quoted `add`. Detail: `reference.md` in this skill's folder, § Promote the durable facts. Read it when you reach this step.

## Rotate

```bash
./.agent-spec/bin/agent-spec-memory.py rotate
```

Append-only and unbounded are different things. Past about 12 KB the file stops being
loadable in full, and whatever loads it truncates — silently, oldest first. `rotate` moves
the older sections into `.agent-spec/memory/snapshots/` where they can still be read on
purpose. At sessionEnd, `hygiene` rolls those files into one per month and, 30 days after a
month ends, distils its decisions, corrections and gotchas into `LEARNINGS.md`, stages the
strongest few for consolidation to propose as facts, and removes the month file. The rest of
that month's narrative is gone for good: `.agent-spec/` is not in git.

Run it after appending. It is a no-op below the threshold.

## Hard stops

- Never overwrite the file, and never delete a section by hand. Rotation moves; only retention
  removes, and only after it has distilled the month.
- Never write a snapshot that reports work as done when it is not. The next session
  believes this file.
- Never promote a guess to memory. A wrong fact is read as established every session.
