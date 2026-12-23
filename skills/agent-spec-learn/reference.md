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
