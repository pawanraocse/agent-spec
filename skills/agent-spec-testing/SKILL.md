---
name: "agent-spec-testing"
description: >-
  SDLC gate 7: run full test suite, close coverage gaps, write 07-TEST-REPORT.md.
---

# testing

Adopt **@QA** (`.agent-spec/personas/QA.md`).

## Gate
```bash
./.agent-spec/bin/agent-spec-gate.py check 7
```
`BLOCKED` → stop and name the upstream gate.

## Steps
1. Locate the real test command from `.agent-spec/PROJECT-INDEX.md`, build manifest, or CI (**never invent one**).
2. Run the **full** suite (use Task `agent-spec-verify` for suites `>30` lines so passing noise stays out of main context; capture coverage if already configured—do not install new coverage tools).
3. Audit gaps against `03-PRD.md` acceptance criteria, `05-LLD.md` error/boundary paths, and `./.agent-spec/bin/graphify-cli.py services` integration edges.
4. Write missing tests for any value-producing behaviour without coverage (**missing coverage on a result-producing path is a blocker**), then re-run and paste verbatim command + summary.
5. Write `.agent-spec/sdlc/07-TEST-REPORT.md` (`reference.md` § Report Template).

## Hard stops & Next gate
- Report failing tests verbatim; never mark gate 7 passed over red tests, and never delete/skip/`xfail` a test to pass. Never quote unprinted counts.
- Once green, record gate 7 and stop (next: `/agent-spec-validation`):
```bash
./.agent-spec/bin/agent-spec-gate.py set 7
```
