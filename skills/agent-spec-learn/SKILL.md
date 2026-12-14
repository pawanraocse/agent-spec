---
name: "agent-spec-learn"
description: >-
  Distill staged corrections, recall past fixes, or propose workflows.
---

# agent-spec-learn

`/agent-spec-learn distill | recall <task> | propose | consolidate`. Data: `.agent-spec/experience.jsonl` and `.agent-spec/experience-reuse.jsonl`.

## distill
1. Check `.agent-spec/memory/staged-candidates.jsonl` for `status: pending` rows first:
   - Prompt: `"Found staged correction from session <id>: '<candidate>' (context: '<task>'). Save as memory fact? [constraint | gotcha | decision | decline]"`
   - Accepted → single-quoted `./.agent-spec/bin/agent-spec-memory.py add --type <type> --subject '<3 words>' --source 'session <id>' '<one sentence, why>'`, then mark `"accepted"`; declined → mark `"declined"`.
2. If no staged candidates, inspect newest `<= 10` rows in `experience.jsonl` with `corrections > 0`; ask what was corrected and record confirmed facts (`add`) or queue unconfirmed ones (`propose --evidence "<why>"`).
3. Report counts added/declined and stop.

## recall `<task>`
1. Run `./.agent-spec/bin/agent-spec-recall.py "<task text>"` (searches local + mesh `experience.jsonl`; prints top 3 and logs reuse automatically).
2. Keep the `[<repo>:<file>:<line>]` citation, summarize what the top match did differently, and stop. Never inject experiences unasked.

## propose & consolidate
- **`propose`**: workflow drafts from `>= 3` successful reuses → `reference.md` § propose.
- **`consolidate`**: in-chat P2 merge/retire when digest says due → `reference.md` § consolidate.

## Hard stops
- Never `add` unconfirmed facts or copy raw transcript text into facts/proposals.
- Never publish a workflow skill without human approval or hand-edit `experience.jsonl`.
