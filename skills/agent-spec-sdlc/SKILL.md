---
name: "agent-spec-sdlc"
description: >-
  Run a feature through the nine SDLC gates. Reads pipeline state, runs the one gate that is due, refuses to skip.
---

# sdlc

The gates were always there. What was missing was anything holding the order, so it
lived in whichever context window happened to be open. This reads the state from disk
instead.

## Where are we

```bash
./.agent-spec/bin/agent-spec-gate.py status
```

Starting something new:

```bash
./.agent-spec/bin/agent-spec-gate.py reset --feature "<short-name>"
```

## Which gates to run

Pick one of four tracks from scope (files, services) and algorithm novelty; not every change needs all nine gates. Detail: `reference.md` in this skill's folder, § Which gates to run. Read it when you reach this step.

## The pipeline

Pre-pipeline: `/agent-spec-intent` → `00-INTENT.md` (for handoffs; not a gate).

Gates 0–8: `requirements` → `tech-spec` → `prd` → `hld` → `lld` → `implement` → `review` → `testing` → `validation`. Artifacts: `01-REQUIREMENTS.md` through `08-VALIDATION.md`, all in `.agent-spec/sdlc/`.

## How to run one gate

1. `status` — read the gate number.
2. `check <gate>` — exits 1 with the missing artifact named. **If it blocks, stop and say
   which gate has to run first.** Never write the upstream document yourself to unblock
   the current one: a design built on an invented predecessor looks approved and is not.
3. Invoke that gate's skill and let it do its own work. This skill routes; it does not
   write PRDs.
4. When the gate's artifact exists and its self-review has run:
   `./.agent-spec/bin/agent-spec-gate.py set <gate>`
5. **Report the gate as done, name the next command, and stop.**

## The one rule that matters

**One gate per invocation.** Do not chain. Every gate is a separate human approval, and
chaining two on one "yes" is how a requirement gets dropped with nobody noticing — which
is precisely what gate 8 exists to catch, after the cost has already been paid.

## Requirement traceability

`./.agent-spec/bin/agent-spec-gate.py trace` maps each REQ- id to its gates. Detail: `reference.md` in this skill's folder, § Requirement traceability. Read it when you reach this step.

## Hard stops

- Never mark a gate passed whose artifact does not exist on disk.
- Never mark gate 7 passed over a failing test, or gate 8 over an unmapped requirement.
- Never edit `STATE.json` by hand. Use `set`; hand-editing is how the state starts
  lying, and everything downstream believes it.
