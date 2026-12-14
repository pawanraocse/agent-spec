---
name: "agent-spec-investigate"
description: >-
  Diagnose before editing: falsify hypotheses and cite file:line cause.
dashboard:
  category: Diagnose
  icon: search
  emits: [subagent, tool]
---

# investigate

**No production code changes until one mechanism explains every symptom.** Spend reads, not edit-test-edit loops.

## Steps
1. **Separate symptom from cause:** record exact quoted errors, inputs, and conditions.
2. **Bound blast radius:** run `./.agent-spec/bin/graphify-cli.py context --task "<task>"` and `query --file <suspect>`. Read only those files; delegate `>=3`-file candidate sweeps to `agent-spec-search` (`reference.md`).
3. **Trace one real case end-to-end** from entry point through each handoff to output.
4. **Rank hypotheses by cheapest falsification:** kill cheap ones first with a single grep/command.
5. **Falsify, do not confirm:** seek evidence that disproves your favourite theory.
6. **Stop at the cause** (or name the exact missing log/repro/env blocker).

## Report (`<= 5` lines)
- **Cause:** mechanism at `file:line`.
- **Evidence:** quoted output/source proving it.
- **Why misleading / Ruled out:** initial wrong lead + killed hypotheses (1 line each).
- **Fix scope:** owning layer and scope; do not write the fix.

## Hard stops & Handoff
- Never edit production code (remove any temporary diagnostic logging before reporting).
- Never guess an unevidenced cause (`[NEEDS CLARIFICATION]` / named blocker is valid).
- Log unrelated defects via `/agent-spec-debt`.
- Hand the named cause to `/agent-spec-implement` for fix + regression test.
