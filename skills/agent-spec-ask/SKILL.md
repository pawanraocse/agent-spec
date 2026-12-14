---
name: "agent-spec-ask"
description: >-
  Answer why/history questions with cited hits from the local project index.
dashboard:
  category: Project
  icon: message-square-text
  emits: [answer]
---

# agent-spec-ask

Retrieves from `.agent-spec/platform/platform.db` (code, docs, `.agent-spec/arch/`, memory, traces, reviews). Answer only from retrieved hits.

## 1. Retrieve (at most 3 calls)
```bash
./.agent-spec/bin/agent-spec-platform.py ask "<question>" --sources 800
```
*(In package repo: `bin/agent-spec-platform.py`.)* Narrow with flags:
- Past sessions/prompts: `--kind request,review --since <ISO date>` (follow `request <id>` with `trace --request <id>` or `signals --request <id>`)
- Folder/module: `--path <prefix>` · Rules/skills: `--kind rule` · Decisions/constraints: `--kind memory,doc` · One chat: `--session <id>`
- Cross-repo mesh (`.agent-spec/mesh.json`): `--repos all` or `--repos <id>,<id>` (cite `repo:path:lines`)
- Structural callers/blast radius: use `graphify-cli.py`, not search.

## 2. Answer & Hard stops
- Lead in 2–5 sentences, citing every claim (`path:start-end`, `request <id>`, or `review <id>`); read a cited range before quoting it. Separate sources from inference.
- **No answer without a cited hit** (if hits miss, say so). Paraphrase past prompts/responses; never repeat secret-shaped values. Read-only.
