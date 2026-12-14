// v2 Project-page fixtures for the honesty test (DV-005). Static payloads come from a live
// `serve` of this repository; sessions, runs, gaps and tasks are synthetic (the repo has none).
export const V2_ROUTES: Record<string, unknown> = {
 "/api/home": {
  "now": "2026-11-13T09:24:08.421Z",
  "today": {
   "runs": 2,
   "tokens": 15400
  },
  "last_7d": {
   "runs": 9,
   "tokens": 88000
  },
  "graph": {
   "ts": "2026-11-13T08:36:54.000Z",
   "files": 109,
   "edges": 108,
   "symbols": 1020,
   "cycles": 0,
   "age_s": 2834
  },
  "seeded": false,
  "demo_seed_count": 0,
  "saved_vs_baseline": {
   "estimate": true,
   "naive_tokens": 0,
   "graph_tokens": 0,
   "saved_tokens": 0,
   "saved_usd": 0.0
  },
  "learning": []
 },
 "/api/gates": {
  "current_gate": 0,
  "current_gate_name": "REQUIREMENTS",
  "feature": null,
  "gates": [
   {
    "gate": 0,
    "name": "REQUIREMENTS",
    "skill": "/agent-spec-requirements",
    "status": "missing",
    "artifact": "01-REQUIREMENTS.md"
   },
   {
    "gate": 1,
    "name": "TECH-SPEC",
    "skill": "/agent-spec-tech-spec",
    "status": "missing",
    "artifact": "02-TECH-SPEC.md"
   },
   {
    "gate": 2,
    "name": "PRD",
    "skill": "/agent-spec-prd",
    "status": "missing",
    "artifact": "03-PRD.md"
   },
   {
    "gate": 3,
    "name": "HLD",
    "skill": "/agent-spec-hld",
    "status": "missing",
    "artifact": "04-HLD.md"
   },
   {
    "gate": 4,
    "name": "LLD",
    "skill": "/agent-spec-lld",
    "status": "missing",
    "artifact": "05-LLD.md"
   },
   {
    "gate": 5,
    "name": "DEVELOPMENT",
    "skill": "/agent-spec-implement",
    "status": "ok",
    "artifact": null
   },
   {
    "gate": 6,
    "name": "REVIEW",
    "skill": "/agent-spec-review",
    "status": "missing",
    "artifact": "06-REVIEW.md"
   },
   {
    "gate": 7,
    "name": "TESTING",
    "skill": "/agent-spec-testing",
    "status": "missing",
    "artifact": "07-TEST-REPORT.md"
   },
   {
    "gate": 8,
    "name": "VALIDATION",
    "skill": "/agent-spec-validation",
    "status": "missing",
    "artifact": "08-VALIDATION.md"
   }
  ],
  "req_trace": []
 },
 "/api/savings": {
  "estimate": true,
  "weights": {
   "bytes_per_token": 4.0,
   "context_bytes": 152.0,
   "price_per_mtok": 3.0,
   "resend_turns": 1.0
  },
  "measured": {
   "whole_file_reads": 0,
   "whole_file_bytes": 0,
   "graph_queries": 0
  },
  "naive_tokens": 4000,
  "graph_tokens": 2800,
  "saved_tokens": 1200,
  "saved_usd": 0.0036
 },
 "/api/health/doctor": {
  "ok": true,
  "checks": [
   {
    "id": "project",
    "status": "OK",
    "message": "/home/pawan/personal/agent-spec has .agent-spec/",
    "fix": ""
   },
   {
    "id": "skills",
    "status": "WARN",
    "message": "10 package skill(s) not installed, e.g. agent-spec-ai-architect",
    "fix": "/home/pawan/personal/agent-spec/install.sh"
   },
   {
    "id": "hooks",
    "status": "OK",
    "message": "sessionStart + preToolUse + sessionEnd/stop registered, scripts present",
    "fix": ""
   },
   {
    "id": "graph",
    "status": "OK",
    "message": "graph built 0.0 days ago, 140 files",
    "fix": ""
   },
   {
    "id": "digest",
    "status": "OK",
    "message": "digest JSON valid (1864 B)",
    "fix": ""
   },
   {
    "id": "footprint",
    "status": "INFO",
    "message": "always-on ~1905 tokens/turn (rule 5756 B + digest 1864 B); under 5% of a turn once context exceeds ~38100 tokens",
    "fix": ""
   },
   {
    "id": "memory",
    "status": "OK",
    "message": "memory index 4903 B (limit 8000)",
    "fix": ""
   },
   {
    "id": "register",
    "status": "INFO",
    "message": "this is the agent-spec clone (refreshed by a bare ./install.sh)",
    "fix": ""
   },
   {
    "id": "version",
    "status": "OK",
    "message": "harness matches package 2.0.0",
    "fix": ""
   },
   {
    "id": "git-hooks",
    "status": "OK",
    "message": "post-checkout, post-merge, post-rewrite installed",
    "fix": ""
   },
   {
    "id": "team",
    "status": "INFO",
    "message": "no team.yaml (optional team defaults)",
    "fix": ""
   },
   {
    "id": "audit",
    "status": "OK",
    "message": "token audit: no findings",
    "fix": ""
   },
   {
    "id": "coexistence",
    "status": "OK",
    "message": "no stacked always-on style rule",
    "fix": ""
   },
   {
    "id": "mcp",
    "status": "OK",
    "message": "MCP tool schemas 6 tokens (limit 4000)",
    "fix": ""
   }
  ]
 },
 "/api/graph": {
  "nodes": [
   {
    "id": "bin/agent-spec-backlog.py",
    "type": "file",
    "lang": "python",
    "layer": "unknown",
    "in_degree": 0
   },
   {
    "id": "bin/agent-spec-digest.py",
    "type": "file",
    "lang": "python",
    "layer": "unknown",
    "in_degree": 0
   },
   {
    "id": "bin/agent-spec-doctor.py",
    "type": "file",
    "lang": "python",
    "layer": "unknown",
    "in_degree": 0
   },
   {
    "id": "bin/agent-spec-gate.py",
    "type": "file",
    "lang": "python",
    "layer": "unknown",
    "in_degree": 0
   },
   {
    "id": "bin/agent-spec-lint-refs.py",
    "type": "file",
    "lang": "python",
    "layer": "unknown",
    "in_degree": 0
   },
   {
    "id": "bin/agent-spec-mcp-filter.py",
    "type": "file",
    "lang": "python",
    "layer": "unknown",
    "in_degree": 0
   }
  ],
  "edges": [],
  "stats": {
   "files": 109,
   "internal_edges": 203,
   "integration_edges": 0,
   "external_packages": 94,
   "test_files": 48,
   "cycles": 0,
   "services": 2,
   "endpoints": 0,
   "topics": 0,
   "layer_violations": 0,
   "languages": {
    "python": 96,
    "typescript": 41,
    "javascript": 3
   },
   "layers": {
    "unknown": 79,
    "test": 48,
    "controller": 5,
    "config": 5,
    "util": 3
   },
   "most_depended": [
    [
     "ui-src/src/api/client.ts",
     16
    ],
    [
     "ui-src/src/lib/utils.ts",
     16
    ],
    [
     "bin/aspec_platform/__init__.py",
     13
    ],
    [
     "bin/aspec_platform/db.py",
     13
    ],
    [
     "bin/aspec_platform/common.py",
     11
    ],
    [
     "ui-src/src/api/traces.ts",
     9
    ],
    [
     "ui-src/src/components/Num.tsx",
     8
    ],
    [
     "bin/aspec_platform/ingest.py",
     7
    ],
    [
     "tests/_ingest_support.py",
     7
    ],
    [
     "tests/_api_support.py",
     6
    ]
   ],
   "top_external": [
    [
     "os",
     78
    ],
    [
     "sys",
     78
    ],
    [
     "json",
     69
    ],
    [
     "datetime",
     41
    ],
    [
     "subprocess",
     33
    ],
    [
     "__future__",
     32
    ],
    [
     "re",
     29
    ],
    [
     "tempfile",
     29
    ],
    [
     "unittest",
     29
    ],
    [
     "react",
     26
    ]
   ],
   "edges": 108,
   "age_s": 0,
   "ts": "2026-11-13T08:36:54.000Z"
  },
  "built": true,
  "state": "current",
  "stack": "Python + TypeScript",
  "services": { "bin": "agent-spec-cli", "ui-src": "dashboard-ui" },
  "layer_violations": [],
  "topics": { "graph.refresh": { "producers": ["hooks/cursor-event.py"], "consumers": ["hooks/cursor-session-end.py"] } },
  "external": [["os", 78], ["sys", 78], ["json", 69]],
  "cycles": [],
  "orphans": ["bin/agent-spec-backlog.py"],
  "orphan_count": 1,
  "symbols_count": 1020,
  "calls_count": 412,
  "unresolved_count": 0,
  "endpoints": [{ "route": "GET /api/graph", "file": "bin/aspec_platform/serve.py", "service": "agent-spec-cli" }],
  "pipeline": {
   "state": "current",
   "built": true,
   "finished": "2026-11-13T08:36:54",
   "age_s": 0,
   "duration_ms": 140,
   "reparsed": 2,
   "cached_hits": 107,
   "cache_entries": 109,
   "cache_bytes": 12400,
   "graph_bytes": 68400,
   "head": { "sha": "abc1234", "branch": "main" },
   "graph_git": { "head_sha": "abc1234", "branch": "main" },
   "error": null,
   "last_failure": null,
   "parser_breakdown": { "ast_files": 96, "regex_files": 44, "other_files": 0 },
   "internal_resolution_pct": 81.2,
   "security_note": "Structural index only: file paths, imports, signatures, routes and edges. Zero source code blobs stored.",
   "stages": [
    { "id": "walk", "title": "Walk & Scope", "detail": "Scans 22 extensions while pruning .gitignore & build artifacts.", "metric_label": "Files indexed", "metric_value": 109 },
    { "id": "parse", "title": "Incremental Parse", "detail": "ast.parse for Python + regex for Java/Kotlin/TS/JS.", "metric_label": "Reparsed last run", "metric_value": 2 },
    { "id": "wire", "title": "Resolve & Wire", "detail": "Resolves imports, HTTP endpoints & message topics.", "metric_label": "Internal edges", "metric_value": 203 },
    { "id": "checks", "title": "Calls & Architecture", "detail": "Symbol calls, DFS cycles & layer checks.", "metric_label": "Symbols mapped", "metric_value": 1020 },
    { "id": "hooks", "title": "Hooks & Refresh", "detail": "Git hooks + Cursor stop dirty refresh.", "metric_label": "Last build", "metric_value": "140 ms" }
   ]
  },
  "roi": { "estimate": true, "graph_queries": 14, "whole_file_reads": 6, "whole_file_bytes": 42000, "saved_tokens": 9800, "saved_usd": 0.03 }
 },
 "/api/graph/search": {
  "query": "backlog",
  "kind": "all",
  "mode": "find",
  "hits": [
   { "kind": "file", "id": "bin/agent-spec-backlog.py", "label": "agent-spec-backlog.py", "sublabel": "bin/agent-spec-backlog.py", "file": "bin/agent-spec-backlog.py", "lang": "python", "layer": "unknown", "in_degree": 0, "score": 80 },
   { "kind": "symbol", "id": "bin/agent-spec-backlog.py::load_backlog", "label": "load_backlog", "sublabel": "bin/agent-spec-backlog.py:12", "file": "bin/agent-spec-backlog.py", "line": 12, "sym_kind": "function", "score": 60 }
  ],
  "counts_by_kind": { "file": 1, "symbol": 1, "endpoint": 0, "topic": 0 },
  "truncated": false
 },
 "/api/graph/node": {
  "node": { "id": "bin/agent-spec-backlog.py", "type": "file", "lang": "python", "layer": "unknown", "service": null, "endpoints": [], "routes": [], "http_calls": [], "produces": [], "consumes": [], "bytes": 7066 },
  "imports": ["bin/aspec_platform/common.py"],
  "direct_dependents": ["bin/agent-spec-digest.py"],
  "blast_files": ["bin/agent-spec-digest.py"],
  "transitive_count": 1,
  "integration": [],
  "ambiguous": [],
  "symbols": [
   { "id": "bin/agent-spec-backlog.py::load_backlog", "name": "load_backlog", "kind": "function", "line": 12, "callees": [], "callers": [] }
  ],
  "cli_command": "python3 ./.agent-spec/bin/graphify-cli.py query --file \"bin/agent-spec-backlog.py\" --depth 3",
  "token_proof": { "target_bytes": 7066, "blast_raw_bytes": 24845, "files_in_scope": 2, "graphify_bytes": 220, "naive_tokens_est": 6211, "graphify_tokens_est": 55, "reduction_pct": 99.1 }
 },
 "/api/skills": {
  "skills": [
   {
    "id": "agent-spec-hub-runner",
    "name": "agent-spec-hub-runner",
    "description": "Run a workflow skill (agent-spec-wf-*) step by step with Cursor Task subagents, recording state through agent-spec-run.py. Resumable and idempotent.",
    "category": "Workflows & Orchestration",
    "tag": "workflow",
    "uses": 0,
    "is_workflow": true
   },
   {
    "id": "agent-spec-wf-eval",
    "name": "agent-spec-wf-eval",
    "description": "Golden-ticket eval for the RCA workflow: score each RCA result strict or directional against a golden CSV and gate on the BugBot baseline. Run via /agent-spec-hub-runner.",
    "category": "Workflows & Orchestration",
    "tag": "workflow",
    "uses": 0,
    "is_workflow": true
   },
   {
    "id": "agent-spec-wf-example",
    "name": "agent-spec-wf-example",
    "description": "Fixture workflow: gather -> analyze -> summarize, read-only. Run via /agent-spec-hub-runner to smoke-test run recording.",
    "category": "Workflows & Orchestration",
    "tag": "workflow",
    "uses": 0,
    "is_workflow": true
   }
  ],
  "usage": []
 },
 "/api/memory": {
  "facts": [
   {
    "fact_id": "20261113-agents-is-a-stale-copy-89bdca",
    "type": "gotcha",
    "subject": ".agents is a stale copy",
    "body": "The .agents folder is a stale copy of skills/ from 2026-10-01; edit skills/, never .agents.",
    "status": "active",
    "created": "2026-11-13",
    "bytes": 288,
    "confidence": null,
    "scope": "local",
    "updated": "2026-11-13",
    "injections_count": 4
   },
   {
    "fact_id": "20261113-cursor-hook-payload-cont-8fe02e",
    "type": "reference",
    "subject": "cursor hook payload contract",
    "bytes": 481,
    "confidence": "HIGH",
    "scope": "local",
    "updated": "2026-11-13",
    "injections_count": 0
   },
   {
    "fact_id": "20261113-graphify-misreads-this-r-ea9b24",
    "type": "gotcha",
    "subject": "graphify misreads this repo",
    "status": "superseded",
    "bytes": 427,
    "confidence": "HIGH",
    "scope": "team",
    "updated": "2026-11-13",
    "injections_count": 0
   }
  ],
  "types": ["decision", "constraint", "gotcha", "reference"],
  "index": {"bytes": 8683, "limit": 8000},
  "active": 2,
  "consolidation": {
   "state": {"last_run_at": "2026-12-12T17:33:41", "sessions_since": 0},
   "due": true, "reason": "64 active facts over the cap of 40",
   "pending": {"staged": 15, "repeated": 8, "rules": 1, "facts": 0},
   "runs": [{"ts": "2026-12-12T17:33:41", "model": "cursor-agent",
     "applied": [{"op": "rewrite", "new_id": "20261212-wsl2-wall-clock-skew-24b61e", "replaced": ["20261121-the-wsl2-wall-clock-on-t-b70b2f"], "subject": "WSL2 wall-clock skew"}],
     "proposed": [{"op": "conflict", "note": "two rag-eval figures disagree"}], "rejected": []}],
   "footprint": [
    {"ts": "2026-12-11", "snapshot_bytes": 14200, "active_facts": 67, "db_bytes": 36490000, "doc_chunks": 1914, "total_chunks": 3308},
    {"ts": "2026-12-12", "snapshot_bytes": 9100, "active_facts": 64, "db_bytes": 23170000, "doc_chunks": 764, "total_chunks": 2084}
   ]
  }
 },
 "/api/experiences": {
  "experiences": []
 },
 "/api/gaps": {
  "gaps": [
   {
    "rule": "step_failed",
    "request_id": "req-1",
    "ts": "2026-11-13T10:00:00.000Z",
    "detail": "step 2 exited 1"
   }
  ]
 },
 "/api/tasks": {
  "tasks": [
   {
    "task_id": "DV-057",
    "slice": "6d",
    "title": "Typed handoff display",
    "status": "open",
    "effort": "1d"
   }
  ]
 },
 "/api/runs": {
  "runs": [
   {
    "request_id": "req-1",
    "status": "failed",
    "tokens_total": 15400,
    "workflow_id": "agent-spec-wf-example",
    "started": "2026-11-13T10:00:00.000Z",
    "source": "hook"
   }
  ]
 },
 "/api/runs/req-1": {
  "run": {
   "request_id": "req-1",
   "status": "failed",
   "tokens_total": 15400,
   "workflow_id": "agent-spec-wf-example"
  },
  "steps": [
   {
    "step_id": "s1",
    "ordinal": 1,
    "kind": "tool",
    "name": "Read",
    "status": "ok",
    "duration_ms": 200,
    "tokens_input": 1200,
    "tokens_output": 300,
    "tokens_cache_read": 0,
    "bytes_in": 900,
    "context": {"schema": "agent-spec-search", "pruned": true, "passthrough_bytes": 4800, "context_bytes": 120, "reason": null}
   },
   {
    "step_id": "s2",
    "ordinal": 2,
    "kind": "subagent",
    "name": "agent-spec-search",
    "status": "failed",
    "duration_ms": 2500,
    "tokens_input": 9000,
    "tokens_output": 4900,
    "tokens_cache_read": 0,
    "bytes_in": 12,
    "writes": ["src/y.py"],
    "writes_from": "blast radius of src/y.py",
    "waited_for": [{"step": "Read", "shared": ["src/y.py"]}]
   }
  ],
  "subagents": [
   {
    "agent": "agent-spec-search",
    "model": "claude-sonnet-4-5",
    "status": "failed",
    "latency_ms": 2500,
    "error": "exit 1"
   }
  ],
  "waterfall": [
   {
    "name": "Read",
    "kind": "tool",
    "ordinal": 1,
    "status": "ok",
    "duration_ms": 200,
    "tokens": 1500
   },
   {
    "name": "agent-spec-search",
    "kind": "subagent",
    "ordinal": 2,
    "status": "failed",
    "duration_ms": 2500,
    "tokens": 13900,
    "model": "fast",
    "cost_usd": 0.0042
   }
  ],
  "critical_path": {"steps": ["Read", "agent-spec-search"], "duration_ms": 2700},
  "context": {"steps": 1, "pruned": 1, "passthrough_bytes": 4800, "context_bytes": 120}
 },
 "/api/coach/phantoms": {
  "days": 14, "replies_checked": 9, "provenance": "measured",
  "chats": [{"session_id": "conv-1", "name": "fix login", "phantoms": 2,
             "names": [{"name": "session_cache.py", "count": 2}], "requests": ["req-1"]}]
 },
 "/api/runs/req-1/events": {
  "events": []
 },
 "/api/sessions": {
  "sessions": [
   {
    "session_id": "conv-1",
    "runs": 2,
    "tokens": 15400,
    "workspace": "/p",
    "grade": "B",
    "started": "2026-11-13T10:00:00.000Z"
   },
   {
    "session_id": "conv-2",
    "runs": 1,
    "tokens": 4000,
    "started": "2026-11-12T10:00:00.000Z"
   }
  ]
 },
 "/api/sessions/conv-1": {
  "session_id": "conv-1",
  "story": [
   {
    "request_id": "req-1",
    "prompt": "why does login fail",
    "steps": [
     {
      "name": "Read",
      "kind": "tool"
     }
    ],
    "tokens_input": 10200,
    "tokens_output": 5200
   }
  ],
  "session_savings": {
   "kept_out": 9000, "resend_avoided": 18000, "later_calls": 2,
   "by_lever": {"graph": 6000, "ranged_reads": 3000, "subagents": 0, "writes": 0},
   "skill_cost": {"tokens": 900, "resend": 1800}, "net_kept_out": 8100, "net_resend_avoided": 16200,
   "raw_code": {"active": true, "since_request": 1, "requests_on": 1, "requests": 1, "kept_out_while_on": 9000}
  }
 },
 "/api/sessions/conv-1/context": {
  "session_id": "conv-1",
  "header": {
   "session_id": "conv-1",
   "title": "why does login fail",
   "repository": "app",
   "workspace": "/p",
   "model": "claude-4.5-sonnet",
   "context_limit": 200000,
   "tokens_used": 95000,
   "percent_full": 47.5,
   "fixed_tokens": 11000,
   "is_subagent": false,
   "verdict": "reset",
   "verdict_note": null,
   "breakeven_calls": 2,
   "saving_per_call": 8400,
   "source_label": "Cursor store (tree v2)"
  },
  "budget": {
   "used": 95000, "floor": 11000, "limit": 200000, "percent": 47.5, "growth": 8.6,
   "carried_tokens": 84000, "carry_per_call": 9500, "reset_once": 13750,
   "saving_per_call": 8400, "breakeven_calls": 2, "reset_threshold_calls": 4,
   "verdict": "reset", "floor_source": "this chat's fixed categories",
   "breakdown": { "system_prompt": 1000, "tools": 3000, "rules": 4000, "skills": 1500, "mcp": 800, "subagents": 700, "summarized_conversation": 0, "conversation": 84000 },
   "weights": { "read": 0.1, "write": 1.25 }, "provenance": "measured"
  },
  "categories": [
   { "id": "system_prompt", "label": "System prompt", "description": "Core harness instructions", "fixed": true, "tokens": 1000, "chars": 4000, "pct_of_used": 1.1, "pct_of_window": 0.5, "provenance": "estimated", "estimator": "cursor_tree", "count": 1, "bloat": [], "children": [] },
   { "id": "tools", "label": "Tool definitions", "description": "Built-in tool schemas", "fixed": true, "tokens": 3000, "chars": 12000, "pct_of_used": 3.2, "pct_of_window": 1.5, "provenance": "estimated", "estimator": "cursor_tree", "count": 1, "bloat": [], "children": [{ "id": "tool:Read", "kind": "tool_definition", "label": "Read", "tokens": 1200, "chars": 4800, "bloat": [], "children": [] }] },
   { "id": "rules", "label": "Rules", "description": "Always-applied project and user rules", "fixed": true, "tokens": 4000, "chars": 16000, "pct_of_used": 4.2, "pct_of_window": 2.0, "provenance": "estimated", "estimator": "cursor_tree", "count": 1, "bloat": ["heavy_rule"], "children": [{ "id": "rule:0", "kind": "rule", "label": "agent-spec.mdc", "tokens": 4000, "chars": 16000, "bloat": ["heavy_rule"], "children": [] }] },
   { "id": "skills", "label": "Skills", "description": "Loaded skill definitions", "fixed": true, "tokens": 1500, "chars": 6000, "pct_of_used": 1.6, "pct_of_window": 0.8, "provenance": "estimated", "estimator": "cursor_tree", "count": 1, "bloat": [], "children": [] },
   { "id": "mcp", "label": "MCP & dynamic tools", "description": "MCP server tools", "fixed": true, "tokens": 800, "chars": 3200, "pct_of_used": 0.8, "pct_of_window": 0.4, "provenance": "estimated", "estimator": "cursor_tree", "count": 1, "bloat": [], "children": [] },
   { "id": "subagents", "label": "Subagent definitions", "description": "Configured subagent definitions", "fixed": true, "tokens": 700, "chars": 2800, "pct_of_used": 0.7, "pct_of_window": 0.4, "provenance": "estimated", "estimator": "cursor_tree", "count": 1, "bloat": [], "children": [] },
   { "id": "summarized_conversation", "label": "Summarized conversation", "description": "Compacted prior history", "fixed": false, "tokens": 0, "chars": 0, "pct_of_used": 0.0, "pct_of_window": 0.0, "provenance": "estimated", "estimator": "cursor_tree", "count": 0, "bloat": [], "children": [] },
   {
    "id": "conversation", "label": "Conversation", "description": "Turns, responses, and tool calls/results", "fixed": false, "tokens": 84000, "chars": 336000, "pct_of_used": 88.4, "pct_of_window": 42.0, "provenance": "estimated", "estimator": "chars_div_4", "count": 2, "bloat": ["heavy_turn", "whole_file_read"],
    "children": [
     {
      "id": "turn:1", "turn": 1, "kind": "turn", "label": "Turn 1", "preview": "why does login fail", "tokens": 22000, "chars": 88000,
      "prompt_tokens": 100, "assistant_tokens": 900, "tool_call_tokens": 200, "tool_result_tokens": 20800, "item_count": 2, "bloat": ["heavy_turn", "whole_file_read"],
      "diagnosis": {
       "top_offenders": [{ "label": "Read Tool", "kind": "tool_call_pair", "tokens": 21000 }],
       "result_share_pct": 94.5, "resend_multiplier": 2, "bloat_flags": ["heavy_turn", "whole_file_read"],
       "recommendations": ["Use graphify-cli.py or ranged reads instead of whole-file Read calls."],
       "debug_prompt": "Analyze Turn 1 tool output bloat."
      },
      "children": [
       { "id": "turn:1:u", "kind": "user_message", "label": "why does login fail", "tokens": 100, "chars": 400, "bloat": [] },
       {
        "id": "turn:1:tool:0", "kind": "tool_call_pair", "label": "Read Tool", "tool_name": "Read", "tokens": 21000, "chars": 84000, "bloat": ["whole_file_read"],
        "children": [
         { "id": "turn:1:tool:0:call", "kind": "tool_call", "label": "Call: login.py", "tokens": 200, "chars": 800, "bloat": [] },
         { "id": "turn:1:tool:0:res", "kind": "tool_result", "label": "Result: 84KB output", "tokens": 20800, "chars": 83200, "bloat": ["heavy_tool_result"] }
        ]
       }
      ]
     }
    ]
   }
  ],
  "turns_chart": [
   { "turn": 1, "label": "T1", "title": "Turn 1", "prompt_tokens": 100, "assistant_tokens": 900, "tool_call_tokens": 200, "tool_result_tokens": 20800, "total_tokens": 22000, "cumulative_tokens": 33000, "item_count": 2, "has_bloat": true, "provenance": "estimated", "estimator": "chars_div_4" }
  ],
  "billed": { "requests": 1, "input_total": 10200, "output_total": 5200, "cache_read_share": 0.1, "points": [10200] },
  "total_nodes": 15,
  "truncated": false,
  "turns_estimator": "chars_div_4",
  "provenance": "estimated"
 },
 "/api/compare": {
  "a": {"session_id": "conv-1", "provenance": "measured", "requests": 2, "tool_calls": 3, "tool_failures": 1,
        "files_edited": 1, "requests_with_edits": 1, "verified_requests": 1, "guard_blocks": 0, "subagents": 1,
        "compactions": 0, "rework_files": 0, "tokens": {"input": 9000, "output": 400, "cache_read": 6000, "cache_write": 0, "total": 15400},
        "skills": ["agent-spec-raw-code-full"],
        "quality": {"provenance": "ai_judged", "overall": 4, "dimensions": {"relevance": 4, "verification": 3}},
        "context": {"provenance": "measured", "digest_bytes": 1700, "facts_injected": 3, "facts": ["risk gate"]}},
  "b": {"session_id": "conv-2", "provenance": "measured", "requests": 1, "tool_calls": 1, "tool_failures": 0,
        "files_edited": 0, "requests_with_edits": 0, "verified_requests": 0, "guard_blocks": 0, "subagents": 0,
        "compactions": 0, "rework_files": 0, "tokens": null, "skills": [], "quality": null, "context": null},
  "delta": {"requests": 1, "tool_calls": 2, "tool_failures": 1, "files_edited": 1, "verified_requests": 1,
            "guard_blocks": 0, "subagents": 1, "compactions": 0, "rework_files": 0},
  "text": null
 },
 "/api/today": {
  "project": {"name": "agent-spec", "branch": "main", "sha": "abc1234", "graph": "fresh"},
  "attention": [],
  "counts": {"blocked": 0, "broken": 0, "improve": 1},
  "value": {
   "requests": 3, "requests_7d": 3, "chats": 1, "kept_out": 8400, "resend_avoided": 16800,
   "by_lever": {"graph": 5000, "ranged": 3400},
   "labels": {"graph": "Graph queries", "ranged": "Ranged reads"},
   "guard_blocks": 1, "tool_calls": 5, "subagents": 1, "facts": 4, "facts_injected": 2,
   "automation_runs": 2, "automations_on": 3, "automations_total": 4,
   "autopilot": [{"ts": "2026-11-21T10:00:00Z", "id": "graph", "label": "Graph refresh", "status": "ok", "reason": "clean", "ms": 42, "times": 2}]
  },
  "pulse": [{"day": "2026-11-21", "requests": 3, "tools": 5, "learned": {"days": 7, "added": [{"fact_id": "f-new", "type": "gotcha", "subject": "no Friday migrations"}],
   "merged": [{"fact_id": "20261212-wsl2-wall-clock-skew-24b61e", "op": "rewrite", "subject": "WSL2 wall-clock skew", "replaced": ["x"]}],
   "retired": [], "reinforced": [{"fact_id": "f2", "type": "constraint", "subject": "traces imports no enrichment modules", "hits": 7}]},
  "errors": 0, "guard": 1, "local": 1}],
  "recent": [{"trace_id": "t-1", "session_id": "conv-1", "prompt": "fix bug", "status": "completed", "start": "2026-11-21T10:00:00Z",
              "duration_ms": 1200, "skills": ["agent-spec-implement"], "tools": 3, "errors": 0, "guard": 1, "subagents": 1, "model": "claude", "origin": "ide"}],
  "skills": [{"skill": "agent-spec-implement", "uses": 2, "last": "2026-11-21T10:00:00Z"}],
  "errors": []
 },
 "/api/showcase": {
  "requests": 3,
  "tokens": {"avoided": 8400, "plain_cursor": 18400, "context_in": 10000, "reduction_pct": 45.7,
             "billed_in": 9000, "billed_out": 400, "cache_read": 6000, "cache_share_pct": 66.7},
  "efficiency": {"tools_per_request": 2.5, "graph_first_pct": 80, "ranged_read_pct": 100, "graph_queries": 3,
                 "subagents": 1, "guard_blocks": 1, "median_ms": 1200, "p90_ms": 2400},
  "accuracy": {"completed_pct": 100, "tool_error_pct": 0, "rules_pass_pct": 100, "rules_checked": 3,
               "review_score_avg": 4.2, "reviews": 1},
  "rag": {"index": {"ready": true, "mode": "keyword", "embedder": null, "by_kind": {"code": {"sources": 10, "chunks": 40}}},
          "eval": {"ok": true, "ts": "2026-11-21T10:00:00Z", "k": 5, "cases": 10, "embedder": null, "made_by": ["author"],
                   "modes": {"keyword": {"hit1": 0.7, "hitk": 0.9, "mrr": 0.812}}, "examples": []},
          "history": [], "fusion": null},
  "bench": null,
  "harness_bench": {
   "runs": 2, "treated": "whole harness (graph, memory, digest, rules), not the graph alone",
   "features": [
    {"feature": "graph", "run_id": "20261121T133335-af3be8", "ts": "2026-11-21T10:00:00.000Z", "agent": "claude", "model": "claude-haiku-5-5",
     "bare": {"cases": 15, "correct": 15, "tools": 40, "graph_calls": 0, "cost_usd": 0.051, "cost_missing": 0, "seconds": 159},
     "harness": {"cases": 15, "correct": 15, "tools": 33, "graph_calls": 9, "cost_usd": 0.041, "cost_missing": 0, "seconds": 130},
     "delta_pct": {"cost_usd": -19.6, "tools": -17.5, "seconds": -20.3}},
    {"feature": "direct", "run_id": "20261121T133335-af3be8", "ts": "2026-11-21T10:00:00.000Z", "agent": "claude", "model": "claude-haiku-5-5",
     "bare": {"cases": 21, "correct": 21, "tools": 0, "graph_calls": 0, "cost_usd": 0.035, "cost_missing": 0, "seconds": 85},
     "harness": {"cases": 21, "correct": 20, "tools": 0, "graph_calls": 0, "cost_usd": 0.042, "cost_missing": 0, "seconds": 98},
     "delta_pct": {"cost_usd": 17.6, "tools": null, "seconds": 8.8}}
   ]
  },
  "by_model": [{"model": "claude", "requests": 3, "tokens_in": 9000, "tokens_out": 400, "avoided": 8400, "tools_per_request": 2.5, "median_ms": 1200, "local": false}],
  "prompts": [{"trace_id": "t-1", "prompt": "fix bug", "model": "claude", "status": "completed", "start": "2026-11-21T10:00:00Z",
               "duration_ms": 1200, "tools": 3, "tokens_in": 9000, "tokens_out": 400, "avoided": 8400, "guard": 1, "errors": 0}]
 }
};
