---
name: "agent-spec-remember"
description: >-
  Save or search durable project facts (constraint, decision, gotcha, reference).
---

# agent-spec-remember

Stores atomic facts in `.agent-spec/memory/facts/` so `sessionStart` injects them automatically.

## Add / Read / Retire
```bash
./.agent-spec/bin/agent-spec-memory.py add --type constraint --subject '3-word subject' --source 'file:line or commit' 'Rule line (<=160 chars, why/how optional, <=400 B total).'
./.agent-spec/bin/agent-spec-memory.py list [--type constraint]
./.agent-spec/bin/agent-spec-memory.py search <keyword>
./.agent-spec/bin/agent-spec-memory.py show <id>
./.agent-spec/bin/agent-spec-memory.py forget <id>
./.agent-spec/bin/agent-spec-memory.py prune --older-than 180 --dry-run
```
Always single-quote the fact text (backticks inside double quotes execute). For facts already in a snapshot section, use `agent-spec-memory.py promote` instead.

## Four Types & Crux Shape
- `constraint` (policy/hard limit, never age-pruned) · `decision` (choice + reason) · `gotcha` (costly trap, not an open bug—use `/agent-spec-debt`) · `reference` (external dashboard/ticket/runbook).
- First line `<= 160` chars (rule on its own; only line new chats see); optional `**Why:**` + `**How to apply:**`, `<= 400 B` total (refused `> 600` chars). Link related facts via `[[<fact id>]]`.
- Store only facts **code cannot show**. What NOT to record & `--addresses`: `reference.md` § Do not record.

## Hard stops
- At 70 active facts memory is merged and trimmed to 40 by itself; retire a wrong one with `forget <id>`.
- Never record an unsourced guess, edit fact files by hand, or duplicate code/graph lookups.
