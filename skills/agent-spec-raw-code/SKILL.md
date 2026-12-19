---
name: "agent-spec-raw-code"
description: >-
  Primary orchestrator: scale context, graph, subagents, and reply mode by tier.
---

# agent-spec-raw-code

Primary orchestrator. Loads minimum tier context; keeps ~92% tool traffic out of main chat.

## Modes
`/agent-spec-raw-code [tight | lite | normal]` (default: `tight` + orchestration; until `normal` or `/agent-spec-verbose`).
- `tight` (40–90w) · `lite` (80–140w) · `normal` (uncompressed; orchestration on).
- Keep verbatim: paths, errors, numbers, IDs, negations. Normal prose for security, destructive confirms, commits, docs, `.agent-spec/` files.

## Tiered Orchestration (lowest tier first)

| Tier (`CURSOR.md`) | Load | Run |
|---|---|---|
| **Direct** | **None** | **0 tools**, 0 preflight, 0 extra files. |
| **Small** (1–2 known files) | Ranged `Read` | Targeted `Edit` + filtered test (`\| tail -n 20`). Skip `CONSTITUTION.md`, `.agent-spec/rules/`, `SIMPLICITY-FIRST.md`, cold subagents. |
| **Code work** (multi-file) | `graphify-cli.py context --task` + `.agent-spec/arch/<slug>.md` (`<=3 KB`) + matching stack doc | `>=3` file sweep -> `agent-spec-search`. Suites `>30` lines -> `agent-spec-verify`. |
| **Specialist** | **Hand off** to 1 skill (`investigate`, `review`, `sdlc`, `hub-runner`) | Never stack `raw-code` over specialist rules. |

## Preflight & Hygiene
- First **Small / Code work** call without `<agent-spec-digest>` (skip in clone/empty dirs): `python3 "$(cat ~/.cursor/skills/.agent-spec-root)/bin/agent-spec-ensure.py"`; its `digest` is this chat's digest.
- `"next"`, or `ONBOARDING NEEDED` in the digest: run that skill now, silently, then do the task. Never ask the user to set up.
- Indexing, learning, consolidation and database load run by themselves (`agent-spec-upkeep.py --status`).
- Never edit `CURSOR.md`, `.cursor/rules/`, or active `SKILL.md` mid-session (cache).
- At task end or `>80k` tokens: `/agent-spec-snapshot` then new chat (`/agent-spec-compact`).
- Shapes & Complexity Override: `reference.md` (read only when needed).
