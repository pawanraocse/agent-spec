---
name: "agent-spec-review"
description: >-
  SDLC gate 6: code review — blockers first, trace end-to-end, apply fixes.
---

# Review Skill

Adopt **@REVIEWER** (`.agent-spec/personas/REVIEWER.md`). Correctness first, style last; never lead with naming.

Run `./.agent-spec/bin/graphify-cli.py query --file <target_file>` (skip markdown/docs). Delegate `>=3`-file sweeps to `agent-spec-search`; read only 2–3 core files inline.

## Pass 1 — Correctness (blockers first)
- **Trace ONE case end-to-end:** entry → resolver → query → calculation → output (**execute it** where possible).
- **Verify against source, not comments** (comments rot).
- **Hard rules:** `CONSTITUTION.md` / `.cursor/rules/` breaches are blockers.
- **Failure paths:** errors fail loudly or return `"unknown"` with reason—no silent fallbacks.
- **Duplicates & orphans:** flag duplicated logic and unwired dead code.

## Pass 2 — Change quality
- **Simplicity & scope:** flag speculative abstractions or out-of-scope edits (`reference.md` § Deep standards if needed).
- **Tests:** missing tests on value-producing code is a **`[BLOCKER]`**.

## Pass 3 — Style
Naming, dead code, and comment density matching the file.

## Output & Fixes
Tag `[BLOCKER]`, `[MINOR]`, `[NIT]` with `file:line` and **inputs → wrong output** (unprovable = `[NIT]`). If clean, say so. **Apply fixes yourself and re-check touched lines**; leave user decisions open.
> Finishing your own work? Run [`self-review`](../agent-spec-self-review/SKILL.md) (`reference.md` § Which review is this?).

## Gate 6 & Next Gate
Under SDLC gate 6 only: write `.agent-spec/sdlc/06-REVIEW.md` (`reference.md`), run `./.agent-spec/bin/agent-spec-gate.py set 6`, name `/agent-spec-testing`, stop.
