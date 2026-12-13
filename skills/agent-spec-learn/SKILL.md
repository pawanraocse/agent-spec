---
name: "agent-spec-learn"
description: >-
  Learn from past work in four modes - distill corrections into facts, recall similar past experiences before a task, propose a skill from repeated ones, consolidate memory facts when the digest says it is due. No code; publishing needs a human.
---

# agent-spec-learn

`/agent-spec-learn distill | recall <task> | propose | consolidate`. Data: `.agent-spec/experience.jsonl`
(one JSON line per session or workflow run, written by the session-end hook and
`agent-spec-run.py finish`). Fields: `exp_id`, `kind`, `ts`, `task`, `status`, `tokens`,
`gates`, `retries`, `corrections`, `facts_injected`, `workflow_id`, `run_id`.
Reuse log: `.agent-spec/experience-reuse.jsonl` (`{"ts", "exp_id", "task"}`), written only by `recall`.

## distill

1. Check `.agent-spec/memory/staged-candidates.jsonl` first.
   - If present with `status: pending`: present the staged correction candidate:
     `"Found staged correction from session <session_id>: '<candidate>' (context: '<task>'). Accept to save as memory fact? [constraint | gotcha | decision | decline]"`
   - If accepted: run `agent-spec-memory.py add --type <type> --subject '<3 words>' --source 'session <id>' '<one sentence, why>'` (single quotes: backticks inside double quotes run as commands).
   - Update candidate status to `"status": "accepted"` in `staged-candidates.jsonl`.
   - If declined: update candidate status to `"status": "declined"`.
2. If no staged candidates, fall back to lines in `experience.jsonl` with `corrections` > 0, newest first, at most 10.
   - For each, ask one question: "What did you correct, and is it still true?"
   - Record confirmed ones with `agent-spec-memory.py add`; queue unconfirmed ones with
     `agent-spec-memory.py propose --evidence "<why>"` for the Proposals inbox.
3. Report: facts added, corrections declined, nothing else.

## recall

1. Run `./.agent-spec/bin/agent-spec-recall.py "<task text>"`. It searches this project's
   `experience.jsonl` and those of the repos that share a mesh with it (P3-014). It skips
   deprecated rows and ranks by matched task words, then promoted, then `status: success`, fewest retries and
   corrections, and lowest tokens. It prints the top 3 as
   `exp_id | status | gates | retries | task  [<repo>:<file>:<line>]`.
2. Keep the bracketed citation when you report a match, so a fix from another repo names that
   repo.
3. The script appends the shown matches to this project's `experience-reuse.jsonl`. Do not
   log them again.
4. Tell the developer what the best one did differently (gates, workflow) and stop. Never inject
   an experience into context unasked; it is a pointer, not a fact.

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
or when active facts pass the cap (hourly while over it), and any fact write past 70 active facts
starts a run at once. It uses cursor-agent or, where one is installed, the local Ollama. Run it here only when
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

## Hard stops

- Never write a new fact the developer did not confirm. `consolidate` only merges or rewrites
  existing facts (reversible); a new fact from it is a proposal.
- Never copy transcript text into a fact or a proposal; paraphrase.
- Never publish a skill without approval.
- Never edit `experience.jsonl`; the ingestor and hooks own it.
