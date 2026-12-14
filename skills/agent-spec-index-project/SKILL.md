---
name: "agent-spec-index-project"
description: >-
  Rebuild the code dependency graph, service map, and observed conventions.
---

# index-project

## Run
```bash
./.agent-spec/bin/agent-spec-index
```
Incremental (mtime/size cached). Pass `--rebuild` directly to `graphify-build.py` after changing extraction patterns.
Writes `.agent-spec/graph/knowledge-graph.json`, `KNOWLEDGE-GRAPH.md`, `CONVENTIONS.md`, and creates `.agent-spec/PROJECT-INDEX.md` only if missing (existing index is preserved).

## Interpret Output
- **`0` internal edges** on code that imports itself → resolution missed the language; check `ALLOWED_EXTS`.
- **`Cycles > 0` or `Layer violations > 0`** → surface the offending edge as an architecture finding; never silently "fix" it mid-task.
- **`0 services` / `Stack: Unknown`** → no manifest at root or 1 level down; state that rather than claiming a monolith.

## Rules
- Never hand-edit `knowledge-graph.json` or simulate indexing by walking the tree.
- Re-run after adding, moving, or renaming files, then re-run queries informing the current task.
