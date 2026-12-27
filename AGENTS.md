# AGENTS.md — agent-spec (thin router)

> **Cursor-only.** Standing rules live in `CURSOR.md` → installed as
> `.cursor/rules/agent-spec.mdc`. Do not duplicate the protocol here.

Install, coexistence, upgrade and uninstall: `docs/QUICKSTART.md` (when the user asks). Verify
with `./check-install.sh`; after an update, start a new chat.

## Planning (this package)

- **Strategy:** `docs/MASTER-PLAN.md`
- **Sequenced tasks:** `todo-plan.md` (only place to track slice order)

## While working in a registered project

1. Prefer the `sessionStart` digest already in context; if missing, run
   `./.agent-spec/bin/agent-spec-digest.py`.
2. Follow `.cursor/rules/agent-spec.mdc` (always apply).
3. Skills: `/agent-spec-*` from `~/.cursor/skills/` (on demand).
4. Delegate: a sweep of 3 or more files → `agent-spec-search`; a test suite or build →
   `agent-spec-verify` (Task in Cursor, Agent in Claude Code; defined in `.cursor/agents/`).
