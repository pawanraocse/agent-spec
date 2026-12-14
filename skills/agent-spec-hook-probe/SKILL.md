---
name: "agent-spec-hook-probe"
description: >-
  Trigger every Cursor hook, harvest payloads, and report live hook coverage.
dashboard:
  category: Project
  icon: radar
  emits: [hook-payloads]
---

# agent-spec-hook-probe

Run everything automatically; never hand the user manual steps. `P` = `bin/agent-spec-platform.py` (package repo) or `./.agent-spec/bin/agent-spec-platform.py` (registered project).

## Fire (no argument)
1. Run `python3 P hooks`. If it prints `fix:`, run its `cursor --remote ...` command (if `command -v cursor` works) and tell the user to re-run there, or print that single command and stop.
2. If `coverage: ... — complete`, report in one line and stop.
3. Write `.agent-spec/.hook-probe-pending` (UTC time), then execute in parallel:
   - Read `.cursor/hooks.json` (`preToolUse`, `postToolUse`)
   - Read `.agent-spec/metrics/hook-probe-missing.txt` (`postToolUseFailure`, must not exist)
   - Write `.agent-spec/metrics/hook-probe.txt` with UTC time (`afterFileEdit`)
   - Task `agent-spec-search`: `"Return the path of .cursor/hooks.json. Nothing else."` (`subagentStart`, `subagentStop`)
4. Reply `"Probe fired — collecting automatically."` and end turn (`stop` hook sends `/agent-spec-hook-probe collect`).

## `collect`
1. Run `python3 P hooks --fixtures tests/fixtures/hooks/recorded` (package repo) or `python3 P hooks --payloads` (registered project); remove `hook-probe.txt` and `.hook-probe-pending`.
2. Quote `coverage:` and `missing` lines verbatim + 1 sentence (`preCompact` only missing is expected until compaction).

## Rules
- Never edit hook scripts, `hooks.json`, fixtures, or backlog rows. Safe to run `collect` even without pending marker; write scrubbed payloads only.
