---
name: "agent-spec-session-review"
description: >-
  Review one Cursor conversation from its request traces and write span-cited findings the dashboard Coach and Learning views read. Use after a session, on "review this session", or from the dashboard's Review button.
dashboard:
  category: Coach
  icon: gavel
  emits: [review]
---

# agent-spec-session-review (rubric 2.1.0)

You are the judge; no score is computed in code. Read the traces, decide what was slow,
wasteful or unsafe, and write one JSON file. The dashboard only groups and counts what
you write, so every finding must point at a real span.

## 1. Read the traces

```bash
./.agent-spec/bin/agent-spec-platform.py trace --list 20             # find the conversation
./.agent-spec/bin/agent-spec-platform.py trace --session <conversation_id>
```

(In the package repo itself the CLI is `bin/agent-spec-platform.py`.) Each line is
`span_id kind name status duration_ms in=bytes out=bytes note`. `source=cursor_store`
means durations are estimated from message timestamps; say so when you cite one.
Read `.agent-spec/metrics/quarantine.jsonl` only if a `guard` span needs context.
Never open the transcript in full; if you must, read a range around one span.

## 2. Judge against these categories

Tag each finding with one fixed `category` (`whole_file_read`, `no_graph_query`, `redundant_read`, `slow_tool`, `failed_tool_retry`, `missing_delegation`, `oversized_handoff`, `guard_ignored`, `context_bloat`, `missing_gate`, `secret_exposure`, `off_task`) and a span id; record `pros` too. An empty `findings` list is valid. Detail: `reference.md` in this skill's folder, § 2. Judge against these categories. Read it when you reach this step.

## 2b. Judge the outcome of each request

Run `./.agent-spec/bin/agent-spec-platform.py signals --request <trace_id>` first, then score relevance, intent, completeness, correctness, verification, unnecessary_changes, hallucination_risk and rework 1-5 (or `null`), each citing a span or signal. Never read earlier reviews' grades while scoring. Detail: `reference.md` in this skill's folder, § 2b. Judge the outcome of each request. Read it when you reach this step.

## 3. Write `.agent-spec/metrics/reviews/<conversation_id>.json`

One JSON file per conversation, `rubric_version` 2.1.0, with `grade`, `summary`, `pros`, `findings` (each with a `fix_prompt`), `evidence` and `quality`. Detail: `reference.md` in this skill's folder, § 3. Write `.agent-spec/metrics/reviews/<conversation_id>.json`. Read it when you reach this step.

## 4. Close the learning loop

If a category already appears in three or more earlier reviews
(`ls .agent-spec/metrics/reviews/`), queue one fact for the user's approval; never `add` it
yourself. It waits in the dashboard's Project › Proposals inbox until someone approves it:

```bash
./.agent-spec/bin/agent-spec-memory.py propose --type constraint --subject "<short>" \
  --addresses <category> --source "review <conversation_id>" \
  --evidence "<n> reviews: <conversation ids>" "<one-sentence rule>"
```

The Learning view then measures whether that category becomes rarer after the fact's date.

## Hard stops

- Every finding and every pro cites a `span_id` that exists in the trace output.
- No finding from a span you did not read. No grade without at least one cited span.
- Prompt and response text in your output stays paraphrased; never copy a secret-shaped value.
- Runs on demand or from a scheduled automation, never from a per-turn hook.
