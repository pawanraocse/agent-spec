---
name: "agent-spec-self-review"
description: >-
  Bounded review-and-repair loop run INSIDE any artifact-producing skill before it reports done. Also standalone on a file.
---

# Self-Review

**An artifact is not finished when it is written. It is finished when it has survived
being read again.** Across the projects this skill came from, the second pass has not yet
once come back empty — a representative run:

```
docs/ pre-commit review     7 defects in work described as complete
sdlc/04-HLD.md pass 1      12 defects · 5 blocker-class
sdlc/04-HLD.md pass 2      13 defects · 4 blocker-class · 2 caused by pass 1's own fixes
```

This runs **inside** the producing skill. Do not hand the user a draft and wait to be
told to review it — that is the loop this exists to remove.

---

## The loop, and its bound

```
write → PASS 1 → apply → PASS 2 → apply → report
                                    │
                          blocker found in pass 2?
                                    │ yes
                              → PASS 3 → apply → report
```

**Two passes always. A third only if pass 2 found a blocker-class defect.** Then stop and
report — including anything still unresolved. This is a bounded loop, not a
polish-until-perfect loop; the third pass has diminishing returns and the fourth is
procrastination wearing a checklist.

**Pass 2 is not optional, and it is not a formality.** On one HLD it found four
blocker-class defects, two of which *pass 1 created* — a fix in one section that left
three other sections referring to the old state. Fixing a thing and not its references is
the ordinary way a document rots.

---

## What to look for

Derived from defects actually found in practice, in yield order. Run every class; do not
stop at the first hit. The `>` examples are real findings, kept because a named defect is
easier to recognise than an abstract category.

- A · Internal contradiction — highest yield
- B · Stale reference after an edit
- C · Unit and arithmetic error
- D · A claim the artifact itself refutes
- E · Missing scope — check upstream, mechanically
- F · Assertion with no verifying artifact
- G · Unverified claim stated as fact
- H · Simplicity

Detail: `reference.md` in this skill's folder, § the lettered checks. Read it when you reach this step.

## Applying

Apply fixes yourself — do not hand the user a findings list and stop. Two limits:

1. **A finding that needs a decision the user owns becomes a numbered open question in
   the artifact**, not a silent choice. Say plainly that it is your reading, not theirs.
2. **A finding you cannot verify becomes an open question**, not a guess.

After applying, re-run **class B** over everything you touched. That is where the
self-inflicted defects live.

---

## Reporting

Report once, at the end, in one block:

```
PASS n — <file> · <before> → <after> lines · N findings, all fixed

[BLOCKER] §x.y  what was wrong · why it matters · what it is now
[MINOR]   §x.y  ...
[NIT]     §x.y  ...

Still open: OQ-n (needs your call — this is my reading, not your decision)
```

Rules:
- **Flag defects you introduced as yours.** They are the strongest evidence the loop is
  working, and hiding them removes the reason to keep running it.
- Rank by severity, not by section order.
- If a pass genuinely finds nothing, say so — but treat it as unusual and state what you
  checked against.
- Never report "reviewed and correct" without naming what you checked it against.

---

## Standalone use

`/agent-spec-self-review <file>` runs the same loop against an existing artifact. Same classes, same
bound, same reporting.
