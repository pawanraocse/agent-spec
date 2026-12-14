---
name: "agent-spec-wf-rca"
description: >-
  Root-cause a Jira bug via MCP, graph, and logs (run via /agent-spec-hub-runner).
dashboard:
  category: Workflow
  icon: bug
  emits: [workflow, run_step]
  steps: [fetch, graph, logs, rca]
---

# agent-spec-wf-rca

`/agent-spec-hub-runner rca` with Jira key (e.g. `AVC-123`). Read-only diagnosis; never edits source.

```steps
- id: fetch
  ai: true
  agent: generalPurpose
  model: fast
  writes: []
  retries: 1
  timeout_s: 300
- id: graph
  needs: [fetch]
  ai: true
  agent: agent-spec-search
  model: fast
  writes: []
  retries: 1
- id: logs
  needs: [fetch]
  ai: true
  agent: generalPurpose
  model: fast
  writes: []
  retries: 1
- id: rca
  needs: [graph, logs]
  ai: true
  agent: generalPurpose
  skill: agent-spec-investigate
  model: deep
  writes: []
  retries: 1
```

## Step prompts

**fetch** — Call `jira___getIssue`, `jira___getIssueComments`, `jira___getIssueAttachments` and prune with `./.agent-spec/bin/agent-spec-mcp-filter.py`. Check `reviewed-examples/README.md` if present. Return JSON `{"key":"","summary":"","symptom":"","expected":"","steps_to_reproduce":"","components":[],"attachments":[{"name":"","kind":"log|screenshot|other"}],"candidate_terms":[]}` (drop raw pages/secrets/customer names).

**graph** — From `fetch.candidate_terms` + `fetch.symptom`, run `./.agent-spec/bin/graphify-cli.py context --task "<symptom + terms>"`, `query --file <path>`, and `./.agent-spec/bin/agent-spec-blast-radius <path>` for top 2 files. Return JSON `{"suspects":[{"path":"","why":""}],"blast_radius":[{"path":"","dependents":0}]}`.

**logs** — Parse log text/attachments (`jira___downloadAttachment` only for `kind=log`); keep first error, last error, and first project stack frame. Return JSON `{"errors":[{"line":"","count":0,"frame":"path:line"}],"timeline":""}` (or `timeline: "no logs"` if none).

**rca** — Follow `investigate` skill on ranges from `graph.suspects` and `logs.errors[].frame`. Return JSON `{"root_cause":"","evidence":["path:line"],"alternatives_rejected":[{"idea":"","why":""}],"blast_radius":[""],"confidence":"HIGH|MEDIUM|LOW|UNKNOWN","next_check":""}` (<2 `path:line` citations -> max `LOW`).

## Rules
- Never post to Jira unless asked. Missing Jira MCP -> fail `fetch` and stop.
