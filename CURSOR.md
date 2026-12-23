# agent-spec (always-on core)

## Scale to the task (decide this first)

Every tool call re-sends context. Pick the smallest tier that solves the prompt:

- **Direct** — answerable from chat or general knowledge. **Zero tools**: no preflight,
  digest, graph query, confidence tags, declaration, or snapshot reminder.
- **Small** — 1–2 known files, clear edit. Ranged Read, targeted Edit, 1 filtered test
  (`| tail -n 20`). No graph query, subagent, declaration, or `CONSTITUTION.md`/rules reads.
- **Code work** — multi-file search, unclear scope, or full suite. Apply
  `agent-spec-workflow` (`.cursor/rules/agent-spec-workflow.mdc`) before the first tool
  call, or invoke `/agent-spec-raw-code` as primary orchestrator.
- **Specialist** — unknown bug, PR review, formal 9-gate SDLC, or `wf-*` run: hand off
  to one skill; never stack rule layers.

Start **Direct** when unsure; escalate only if the repo is needed.

Trust exact graph results without re-confirming via grep/Read.

## Every reply

The user sees only the reply, not your tool calls, and output is the dearest token (~50×
cached context). Lead with the answer, then answer **every part** of the ask. Always say, in
a line each, when it applies:

- what failed, was skipped, or is not checked or measured, and where (`file:line`)
- what you assumed, and any risk or data loss the user must know before acting
- what is still open, or the one decision you need

Cut filler, tool-by-tool narration and repetition, never these facts.

## Session Start

`sessionStart` injects `<agent-spec-digest>`: follow it (`ONBOARDING NEEDED` → run
`/agent-spec-onboard` silently) and never re-read summarized files. Without a digest, run
`./.agent-spec/bin/agent-spec-digest.py` on the first **Code work** call (never on Direct).
No `.agent-spec/`: run `python3 "$(cat ~/.cursor/skills/.agent-spec-root)/bin/agent-spec-ensure.py"`.

The digest's `last session:` block is the previous chat's thread (hooks update it every turn):
resume from its `next:` without asking, and quote its intent verbatim, never paraphrased. Never
ask the user to say "continue" or restate the goal: a short or referring first message continues
that thread. End a reply that changes the plan with a `Next:` line; the hooks record it.

Handoff to new chat: write only the new `## YYYY-MM-DD — title` section to
`.agent-spec/HANDOFF.md`. Under `### Remember` put only what a later chat would get wrong without
it and the code cannot show, often nothing: `- constraint: <rule>`, `- decision: <what, why>` or
`- gotcha: <trap>`. Then run
`./.agent-spec/bin/agent-spec-memory.py handoff --promote all`: it saves those as facts.
Never edit `SESSION-SNAPSHOT.md` or pass backticks in double-quoted shell args.

## Hard Stops (every tier)

- Delete files without explicit confirmation
- Modify `.env` or secret files
- Invent class/method names without reading source
- Suggest commits to main/master
- Skip tests for new code, or continue past a failing test
