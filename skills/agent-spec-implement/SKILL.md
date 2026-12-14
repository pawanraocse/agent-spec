---
name: "agent-spec-implement"
description: >-
  SDLC gate 5: declare, test-first, surgical diff, verify, and advance gate.
---

# Implement Skill

## Gate
```bash
./.agent-spec/bin/agent-spec-gate.py check 5
```
`BLOCKED` (no LLD) → narrow work proceeds in **small-change mode** (state aloud, skip `set 5`); larger work → `/agent-spec-lld`. With an LLD, read and match it. **Unknown bug cause → `/agent-spec-investigate` first.**

## Before writing anything
- **Safety invariants:** surgical diff only; never invent unread signatures/schemas; never delete files/logic or touch `.env`/secrets; test-first and halt on red.
- **Minimum context:** use `<agent-spec-digest>` + `.agent-spec/CONSTITUTION.md` (once/session). Run `graphify-cli.py context --task "<task>"` + `query --file <target>`; read surfaced `.agent-spec/arch/<slug>.md` (`<=3 KB`) and `.agent-spec/coding-standards/languages/<LANG>.md` **only** for the target stack.
- **Pre-Change Declaration:** state `file:line`, quoted behaviour, change, risk, test command (`bin/`/`hooks/` DEC-15 reason in `reference.md`). **Uncertain? Ask.**

## Gates (complete in order)
- **G1 Placement:** Single layer/module (new service/split needs ADR).
- **G2 Tests first:** Failing test first (keep bug RED tests permanently), including failure/"unknown" paths.
- **G3 Build:** Surgical diff matching local style.
- **G4 Boundary:** Run architecture/layer tests if any.
- **G5 Verify clean:** Full suite/lint/typecheck (`agent-spec-verify` if `>30` lines; single test inline). Paste exact command + real output.
- **G6 Self-review & Gate:** Run [`self-review`](../agent-spec-self-review/SKILL.md) (focus class B stale refs). Record gate 5 per `reference.md` § Automated Gate Transition.

## Reporting & Next gate
Report changes, real output, and unverified items (never claim green over failures). Next: `/agent-spec-review` (stop).
