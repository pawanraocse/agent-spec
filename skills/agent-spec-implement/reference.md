# agent-spec-implement — reference

Detail moved out of `SKILL.md` (H-067) so the steps stay small; read only the section you need.

## DEC-15 AI-First Rule (`bin/` and `hooks/`)
When adding new code to `bin/` or `hooks/`, state the allowed-code reason in your Pre-Change Declaration: **security**, **exact computation**, **per-call latency**, or **plumbing**.

## Deep Standards (read only if needed)
- Simplicity & anti-overengineering rules: `.agent-spec/coding-standards/SIMPLICITY-FIRST.md`
- Project-wide rules: `AGENTS.md` and `.agent-spec/rules/`

## Automated Gate Transition

Once G5 tests are 100% green and G6 self-review is clean:

1. **If SDLC pipeline is in flight** (an LLD was checked):
   **Automatically execute Gate 5 recording immediately** without waiting for user prompting:
   ```bash
   ./.agent-spec/bin/agent-spec-gate.py set 5
   ```
   Print the output: `gate 5 DEVELOPMENT recorded. next: /agent-spec-review (REVIEW)`.

2. **If in small-change mode**:
   State out loud: `Small-change mode: clean tests verified, skipping formal SDLC gate advance.`
