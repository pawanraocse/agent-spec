---
name: "agent-spec-wf-eval"
description: >-
  Score RCA runs vs golden CSV and BugBot baseline via /agent-spec-hub-runner.
---

# agent-spec-wf-eval

`/agent-spec-hub-runner eval` with `golden=evals/golden-tickets.csv baseline=<strict>/<directional>` (default `evals/baseline.txt`; `unset` -> ask). Read-only; requires finished `agent-spec-wf-rca` runs for every CSV key.

```steps
- id: collect
  ai: true
  agent: agent-spec-search
  model: fast
  writes: []
  retries: 1
- id: judge
  needs: [collect]
  ai: true
  agent: generalPurpose
  model: deep
  writes: []
  retries: 1
- id: gate
  needs: [judge]
  ai: true
  agent: generalPurpose
  model: fast
  writes: []
```

## Step prompts
CSV header (`evals/golden-tickets.csv`): `key,expected_root_cause,expected_files,notes` (`;`-separated paths; no customer data).

**collect** — Parse CSV; for each `key`, find newest `.agent-spec/runs/*/result.json` (`workflow_id == "rca"` and `request == key`) and extract `rca` output. Return JSON `{"rows":[{"key":"","expected_root_cause":"","expected_files":[],"actual":{"root_cause":"","evidence":["path:line"]}}],"missing":["KEY"]}`. Non-empty `missing` -> fail with `--error "missing RCA runs: ..."`.

**judge** — Score each row independently: `strict` (same mechanism + >=1 expected file), `directional` (same component/area), or `miss`. Return JSON `{"scores":[{"key":"","verdict":"strict|directional|miss","why":"<1 sentence>"}]}`.

**gate** — Compute rounded `strict_pct = strict/total` and `directional_pct = (strict+directional)/total` vs `baseline`. Return JSON `{"total":0,"strict_pct":0,"directional_pct":0,"baseline":{"strict":0,"directional":0},"pass":true,"regressions":["KEY"]}` (`pass` iff both >= baseline). Report verdict first, then misses.

## Rules
- Never edit CSV or RCA outputs; `confidence: LOW` rows still count; `< 5` rows -> report sample too small without `pass`.
