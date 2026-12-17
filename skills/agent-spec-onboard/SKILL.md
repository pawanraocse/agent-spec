---
name: "agent-spec-onboard"
description: >-
  Learn this project once into PROJECT-INDEX, ARCHITECT-CONTEXT, and CONSTITUTION.
---

# onboard

Runs automatically (without waiting) whenever `.agent-spec/.onboarding-needed` exists. If absent and unasked, do nothing.

## Budget & Delegation
Graph-guided, never a tree walk (`reference.md` § Budget). Start from `./.agent-spec/bin/graphify-cli.py stats`; send broad "where does X live" sweeps to `agent-spec-search` (`reference.md` § Delegate the wide reads).

## Infer, do not interrogate
Write down what the code shows and tag derived claims `[INFERRED]`. Reserve `[NEEDS CLARIFICATION]` strictly for facts absent from the repo (business purpose, compliance, deploy target, unrecorded decisions).

## Write
- **`.agent-spec/PROJECT-INDEX.md`**: fill `[TODO]` items (2-line summary, module purposes, entry points, verbatim build/test/run commands) + `ARCHITECT-CONTEXT.md` pointer (`reference.md` § Architect brief stub).
- **`.agent-spec/ARCHITECT-CONTEXT.md`**: run `./.agent-spec/bin/agent-spec-memory.py arch-init`.
- **`.agent-spec/CONSTITUTION.md`**: replace template placeholders with evidence-backed entries (every line points to a read file or `[INFERRED]`):
  - Project Context (README, manifest, recent commits)
  - Hard Dependencies (manifest only)
  - Custom Project Rules (`CONVENTIONS.md` counts + top 5 most-depended files)
  - Banned Practices (patterns consistently avoided in code/history)

## Close & Hard stops
1. Run [`self-review`](../agent-spec-self-review/SKILL.md) on `PROJECT-INDEX.md` and `CONSTITUTION.md`.
2. Report in `<= 5` lines: stack, module count, build/test commands, `[INFERRED]` and `[NEEDS CLARIFICATION]` counts.
3. `./.agent-spec/bin/agent-spec-memory.py onboard-done` (only after both files are written and reviewed): stamps the branch and commit, clears `.onboarding-needed`.
4. Ask **at most 3** high-impact questions once at the end. Never edit source code or invent build/test commands.
