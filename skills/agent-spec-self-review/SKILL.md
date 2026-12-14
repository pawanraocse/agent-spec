---
name: "agent-spec-self-review"
description: >-
  Bounded 2-pass review-and-repair loop run inside artifact or code skills.
---

# Self-Review

Runs **inside** the producing skill before reporting done (`write -> PASS 1 -> apply -> PASS 2 -> apply -> report`; run **PASS 3** only if PASS 2 found a blocker). Standalone: `/agent-spec-self-review <file>`.

## Defect Classes (check all, yield order)
- **A** Internal contradiction
- **B** Stale reference after an edit (re-run after every fix)
- **C** Unit / arithmetic error (recompute totals)
- **D** Claim refuted by the artifact/code itself
- **E** Missing upstream scope
- **F** Assertion with no verifying test/oracle
- **G** Unverified external/statutory claim stated as fact
- **H** Speculative complexity

Details & examples: `reference.md` in this folder (read if checking a long design spec).

## Applying & Reporting
- Apply fixes yourself; turn user-owned decisions or unverifiable claims into numbered open questions (`OQ-n`), never guesses.
- Report once at the end, ranked by severity (`[BLOCKER]`, `[MINOR]`, `[NIT]`), flagging self-introduced defects and naming what you checked against.
