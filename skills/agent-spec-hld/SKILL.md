---
name: "agent-spec-hld"
description: >-
  SDLC gate 3: design architecture, boundaries, and interfaces into 04-HLD.md.
---

# HLD Skill

## Gate & Inputs
```bash
./.agent-spec/bin/agent-spec-gate.py check 3
```
`BLOCKED` → stop and name the upstream gate (never synthesize `03-PRD.md`). If upstream decisions remain open, **ask before writing**.
Adopt **@ARCHITECT** (`.agent-spec/personas/ARCHITECT.md`). Read `.agent-spec/sdlc/03-PRD.md`, `02-TECH-SPEC.md`, any `GAP-nn` ledger, and `./.agent-spec/bin/graphify-cli.py stats`.

## Sections (universal vs. conditional)
- **Universal (always include):** Context + topology Mermaid diagram, Component/service boundaries (split rationale + failure domains), Data/state model, Public interfaces/contracts, Safety/correctness gate + verifying artifact per subsystem, NFRs + budgets, Open questions.
- **Conditional (include only if in `03-PRD.md`; otherwise write `N/A — not in 03-PRD.md` in one line and never invent subsystems):** Multi-tenant RLS, Webhooks/callbacks, Metering/billing, External vendor integrations, Environments/infra. (Full table & discipline rules: `reference.md`.)

## Self-review & Next gate
1. Write `.agent-spec/sdlc/04-HLD.md`.
2. Run [`self-review`](../agent-spec-self-review/SKILL.md) (2 passes), mechanically verify every `03-PRD.md` Must Have has a home, verify cited `GAP-nn` items, and recompute every budget/SLO table.
3. Record gate 3 and stop (next: `/agent-spec-lld`):
```bash
./.agent-spec/bin/agent-spec-gate.py set 3
```
