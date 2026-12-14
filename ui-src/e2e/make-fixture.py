#!/usr/bin/env python3
"""DV-061 fixture project: replays the documented hook payloads through hooks/cursor-event.py
(so the smoke covers hook -> events.jsonl -> API -> UI), plus one review and one linked fact."""
import json
import os
import subprocess
import sys
import time

root = os.path.abspath(sys.argv[1])
repo = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
spec = os.path.join(root, ".agent-spec")
for sub in ("metrics/reviews", "memory/facts"):
    os.makedirs(os.path.join(spec, sub), exist_ok=True)
events = os.path.join(spec, "metrics", "events.jsonl")
if os.path.exists(events):
    os.remove(events)
order = ["beforeSubmitPrompt", "postToolUse", "subagentStart", "subagentStop", "postToolUseFailure",
         "afterFileEdit", "afterAgentResponse", "stop"]
for name in order:
    with open(os.path.join(repo, "tests", "fixtures", "hooks", name + ".json"), encoding="utf-8") as fh:
        payload = json.load(fh)
    payload["workspace_roots"] = [root]
    payload.pop("duration", None) if name == "postToolUseFailure" else None
    subprocess.run([sys.executable, os.path.join(repo, "hooks", "cursor-event.py")], input=json.dumps(payload),
                   text=True, check=True)
    time.sleep(0.05)
with open(os.path.join(spec, "metrics", "reviews", "conv-fixture-1.json"), "w") as fh:
    json.dump({"conversation_id": "conv-fixture-1", "session_started": "2026-11-01T10:00:00Z", "grade": "B",
               "model": "fixture", "rubric_version": "2.0.0", "summary": "Fixture review.",
               "findings": [{"category": "slow_tool", "severity": "high", "title": "Shell test run timed out",
                             "detail": "npm test ran 30 s and failed", "trace_id": "gen-fixture-1",
                             "span_id": "", "fix_prompt": "Run the narrow test file through agent-spec-verify"}]}, fh)
with open(os.path.join(spec, "memory", "facts", "f-slow.md"), "w") as fh:
    fh.write("---\nid: f-slow\ntype: constraint\nsubject: narrow test runs\ncreated: 2026-10-01\n"
             "addresses: slow_tool\n---\nRun one test file, not the suite.\n")

# Seed sample code + Graphify index for /project/graph e2e & a11y checks.
os.makedirs(os.path.join(root, "src"), exist_ok=True)
with open(os.path.join(root, "src", "auth.py"), "w", encoding="utf-8") as fh:
    fh.write("def verify_token(token):\n    return bool(token)\n" + ("# padding\n" * 40))
with open(os.path.join(root, "src", "routes.py"), "w", encoding="utf-8") as fh:
    fh.write("from src.auth import verify_token\n\n\ndef handle_login(req):\n    return verify_token(req)\n" + ("# route\n" * 40))
gdir = os.path.join(spec, "graph")
os.makedirs(gdir, exist_ok=True)
with open(os.path.join(gdir, "knowledge-graph.json"), "w", encoding="utf-8") as fh:
    json.dump({
        "version": "5.3",
        "stack": "Python (Fixture)",
        "stats": {
            "files": 2, "internal_edges": 1, "integration_edges": 1, "external_packages": 1,
            "test_files": 0, "cycles": 0, "services": 1, "endpoints": 1, "topics": 1,
            "layer_violations": 0, "languages": {"python": 2}, "layers": {"controller": 1, "service": 1},
            "most_depended": [["src/auth.py", 1]], "top_external": [["json", 1]],
        },
        "services": {"src": "auth-svc"},
        "layer_violations": [],
        "topics": {"auth.verified": {"producers": ["src/auth.py"], "consumers": ["src/routes.py"]}},
        "conventions": {"tests": "pytest"},
        "nodes": [
            {"id": "src/auth.py", "type": "file", "path": "src/auth.py", "lang": "python", "layer": "service", "service": "auth-svc", "endpoints": [], "routes": []},
            {"id": "src/routes.py", "type": "file", "path": "src/routes.py", "lang": "python", "layer": "controller", "service": "auth-svc", "endpoints": ["/api/login"], "routes": ["POST /api/login"]},
        ],
        "edges": [
            {"source": "src/routes.py", "target": "src/auth.py", "type": "imports"},
            {"source": "src/auth.py", "target": "src/routes.py", "type": "message", "detail": "topic:auth.verified"},
        ],
        "symbols": [
            {"id": "src/auth.py::verify_token", "type": "symbol", "kind": "function", "file": "src/auth.py", "line": 1},
            {"id": "src/routes.py::handle_login", "type": "symbol", "kind": "function", "file": "src/routes.py", "line": 4},
        ],
        "calls": [
            {"source": "src/routes.py::handle_login", "target": "src/auth.py::verify_token", "type": "calls"},
        ],
        "external": [["json", 1]],
        "unresolved_imports": {},
    }, fh)
# H-076: one ranged read of a real file in the same request, so the savings ledger has a row
# that drills to this chat and on to the request.
with open(os.path.join(repo, "tests", "fixtures", "hooks", "postToolUse.json"), encoding="utf-8") as fh:
    ranged = json.load(fh)
ranged.update(workspace_roots=[root], tool_use_id="tu-ranged-1", tool_output=json.dumps({"content_length": 25}),
              tool_input={"file_path": os.path.join(root, "src", "auth.py"), "offset": 1, "limit": 1})
subprocess.run([sys.executable, os.path.join(repo, "hooks", "cursor-event.py")], input=json.dumps(ranged),
               text=True, check=True)
with open(os.path.join(gdir, ".status.json"), "w", encoding="utf-8") as fh:
    json.dump({"state": "ok", "duration_ms": 12, "reparsed": 2, "files": 2}, fh)
print(root)

# H-081: a small two-repo mesh graph for the repo constellation.
with open(os.path.join(gdir, "mesh-graph.json"), "w", encoding="utf-8") as fh:
    json.dump({"version": "1", "repos": [{"id": "orders-api"}, {"id": "acme-common"}],
               "nodes": [{"id": "orders-api:routes.py", "repo": "orders-api", "path": "routes.py"},
                         {"id": "orders-api:bus.py", "repo": "orders-api", "path": "bus.py"},
                         {"id": "acme-common:money.py", "repo": "acme-common", "path": "money.py"}],
               "edges": [{"source": "orders-api:routes.py", "target": "acme-common:money.py", "type": "imports", "cross_repo": True},
                         {"source": "orders-api:routes.py", "target": "orders-api:bus.py", "type": "imports"}]}, fh)
