---
name: "agent-spec-session-review"
description: >-
  Grade a session from request traces and write span-cited Coach findings.
dashboard:
  category: Coach
  icon: gavel
  emits: [review]
---

# agent-spec-session-review (rubric 2.1.0)

You are the judge; write one span-cited JSON review so the Coach and Learning views can count it.

## 1. Read traces
```bash
./.agent-spec/bin/agent-spec-platform.py trace --list 20
./.agent-spec/bin/agent-spec-platform.py trace --session <conversation_id>
```
*(In package repo: `bin/agent-spec-platform.py`.)* If `source=cursor_store`, note durations are estimated. Read `.agent-spec/metrics/quarantine.jsonl` only if a `guard` span needs context; never read the full transcript.

## 2. Score categories & request outcomes
- Tag findings with a valid `span_id` and fixed category (`whole_file_read`, `no_graph_query`, `redundant_read`, `slow_tool`, `failed_tool_retry`, `missing_delegation`, `oversized_handoff`, `guard_ignored`, `context_bloat`, `missing_gate`, `secret_exposure`, `off_task`) + `pros` (`reference.md` § 2).
- For each request run `./.agent-spec/bin/agent-spec-platform.py signals --request <trace_id>` and score `relevance`, `intent`, `completeness`, `correctness`, `verification`, `unnecessary_changes`, `hallucination_risk`, `rework` (1–5 or `null`) without reading prior reviews (`reference.md` § 2b).

## 3. Write & close loop
- Write `.agent-spec/metrics/reviews/<conversation_id>.json` (`rubric_version` `2.1.0`, schema in `reference.md` § 3).
- If a category appears in `>= 3` prior reviews (`ls .agent-spec/metrics/reviews/`), queue one proposal via `agent-spec-memory.py propose --type constraint --subject "<short>" --addresses <cat> --source "review <id>" --evidence "<n> reviews: <ids>" "<rule>"` (never `add` directly).

## Hard stops
- Every finding/pro cites a `span_id` read in trace output; no grade without >=1 cited span.
- Paraphrase prompt/response text; never echo secrets. Runs on demand/schedule, never per-turn.
