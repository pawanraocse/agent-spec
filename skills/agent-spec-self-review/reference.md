# agent-spec-self-review — reference

Detail moved out of `SKILL.md` (H-067) so the steps stay small; `SKILL.md` names the section to read at each step.

### A · Internal contradiction — highest yield
Two parts of the same artifact disagree. Read them **against each other**, not each on
its own.
> A document scoped a client application out in §2.4 while three other sections still
> drew it as live. A partial unique index in §9.3 made the overbooking hook §9.6 claimed
> to "accommodate" impossible.

### B · Stale reference after an edit
Every edit invalidates something elsewhere. After each fix, grep for what pointed at the
old state: section numbers, figures, cross-references, diagrams, status lines.
> A `§9.9` that never existed. A "see OQ-9" left pointing at a question that had been
> closed. A "the budget is 750ms" left behind after the budget became two budgets.

### C · Unit and arithmetic error
Recompute every number. Check that a column's unit matches its values.
> `₹1,999/month` sitting in a `₹/minute` row — the exact unit confusion the document had
> been written to prevent, re-committed inside it. A latency table summing to 940ms under
> an asserted 800ms ceiling. A dashboard double-counting recovery.

### D · A claim the artifact itself refutes
Assertions of adequacy — "the schema accommodates this", "fail-closed", "tracked per
build". Verify each against what the artifact actually specifies.
> "Fail-closed" claimed in prose above DDL that would raise rather than return empty.

### E · Missing scope — check upstream, mechanically
List what the upstream approved documents promise, then confirm each appears. This is
mechanical and high-yield; do not do it from memory.
> An MVP pillar the upstream design doc called its strongest single idea was absent from
> the entire first draft, along with two entities the same doc required.

### F · Assertion with no verifying artifact
Every subsystem names the test, gate or oracle that proves it. "It works" is not a
verification strategy.

### G · Unverified claim stated as fact
Statutory, pricing and vendor claims are `[CONFIDENCE: HIGH]` only if verified **this
session**. Otherwise say so and open a question. Never guess a number that a reader would
act on.
> A statutory retention period was unverified, so it was recorded as unknown rather than
> filled with a plausible figure.

### H · Simplicity
Against `.agent-spec/coding-standards/SIMPLICITY-FIRST.md`: speculative abstraction,
unasked-for features, complexity with no present justification, cost assumed free.

---
