# agent-spec-implement — reference

Detail moved out of `SKILL.md` (H-067) so the steps stay small; `SKILL.md` names the section to read at each step.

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
