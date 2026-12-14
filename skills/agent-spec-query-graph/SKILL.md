---
name: "agent-spec-query-graph"
description: >-
  Answer code structure, callers, blast radius, and layers from Graphify.
---

# query-graph

```bash
CLI=./.agent-spec/bin/graphify-cli.py
```

| Question | Command |
|---|---|
| What files does this task need? | `$CLI context --task "<description>" --budget 12` |
| What breaks if I change this file? | `$CLI query --file <path> --depth 2` |
| How does a request flow? | `$CLI flow --from <entry-point>` |
| Services & HTTP/Kafka wiring | `$CLI services` / `$CLI endpoints [--service <name>]` |
| Layers, cycles, module coupling | `$CLI layers` / `$CLI cycles` / `$CLI module <path>` |
| Symbol/overview | `$CLI search <keyword>` / `$CLI stats` |

## Rules
- Start new tasks with `context --task`: read the returned files (and any surfaced `.agent-spec/arch/*.md`) and **stop**—never walk the tree anyway; sharpen the query or raise `--budget` if needed.
- `type=imports`, `type=http`, and `type=message` edges are evidence; `*_ambiguous` edges are unresolved (report as such).
- Cross-repo mesh (`.agent-spec/mesh.json`): `./.agent-spec/bin/graphify-mesh.py stats` and `query --file <repo_id>:<path>`.
- **Never invent an edge** `(none)` means `(none)`. If a file is missing from the graph, run `/agent-spec-index-project` first. `layers` is heuristic—surface violations, don't refactor unilaterally.
