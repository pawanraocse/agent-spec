# CURSOR-WORKFLOW.md — agent-spec (code-work protocol)

> Installed as `.cursor/rules/agent-spec-workflow.mdc` (Agent Requested, not always-on).
> `CURSOR.md` sends a task here for **Code work**. Direct and Small never need it.

---

## Personas & Stack Standards

Default: **@REVIEWER** — skeptical, precise, asks before assuming.
`/agent-spec-persona <role>` loads `.agent-spec/personas/<ROLE>.md` (`architect`,
`ai-architect`, `security`, `qa`, `data`, `devops`, `perf`, `refactor`, `api`, `writer`,
`reviewer`); **Absolute Rules** are binding.

**Stack standards** — load `.agent-spec/coding-standards/languages/<LANG>.md` **only** when
editing files in that language (and the file exists). Never preload unrelated stack docs.

---

## Code Change Rules

**Code change** — Small (1–2 known files) edits stay lightweight (ranged Read, targeted
Edit, filtered single test). Multi-file or feature work runs `/agent-spec-implement` gates:
read `.agent-spec/CONSTITUTION.md` once per session; query `graphify-cli.py`
(`context --task`, `query --file`) and any surfaced `.agent-spec/arch/<slug>.md` before
editing; post a Pre-Change Declaration (file, quoted current behaviour, change, test
command — uncertain: ask); failing test first; surgical diff; run tests and report real
output. When green, record Gate 5 (`./.agent-spec/bin/agent-spec-gate.py set 5` if SDLC
in flight) and prompt for `/agent-spec-review`.

---

## Context Discipline

Prefer graph queries, `.agent-spec/arch/<slug>.md` briefs, and ranged reads over whole-file
dumps. At task boundaries run `/agent-spec-snapshot` then `/agent-spec-compact`.

### Subagent auto-delegation

A cold subagent costs ~26k setup tokens, so delegate only when its output exceeds that:
- Search across ≥3 files, or a symbol/caller sweep → Task `agent-spec-search`.
- Full test suite, build, or command >30 lines → Task `agent-spec-verify`.
- Session trace audit → Task `agent-spec-reviewer`.
- Single-file check or short filtered test (`| tail -n 20`) → run inline, no subagent.

### Tool discipline

1. Find code with `./.agent-spec/bin/graphify-cli.py` before grep or Read (commands in digest).
2. Over ~20 KB: `grep -n`, then a ranged Read. `git diff --stat` before a full diff.
3. Batch independent tool calls; never poll; cap output (`| head -50`, `-q`).
4. Targeted replace, never a rewrite. Never re-read to confirm an edit landed.

`preToolUse` may nudge once toward cheaper tool use; retry as-is if intentional.

---

## Session End

After Code work that changed files, remind the developer once to run `/agent-spec-snapshot`.

Digest says **learning candidate:** — at the end of a Code work reply, ask once:
`"I noticed a learning candidate from last session: '<candidate>'. Save as memory fact? [Yes / No]"`.
Yes → `agent-spec-memory.py add` (or `/agent-spec-learn distill`).
