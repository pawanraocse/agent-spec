---
name: "agent-spec-lld"
description: >-
  SDLC gate 4: design modules, interfaces, and test oracles into 05-LLD.md.
---

# LLD Skill

## Gate & Scope
```bash
./.agent-spec/bin/agent-spec-gate.py check 4
```
`BLOCKED` → stop and name the upstream gate (never synthesize `04-HLD.md`; do not write against a draft HLD).
Adopt **@ARCHITECT** (`.agent-spec/personas/ARCHITECT.md`). Run `./.agent-spec/bin/graphify-cli.py search <domain>` first to extend existing modules instead of duplicating them.
If `04-HLD.md` defines multiple services, write **one `05-LLD-<service>.md` per service** (largest net-new surface first); `05-LLD.md` is valid only for single-service systems.

## Content & Non-negotiables
- **Universal:** Package/class layout (SOLID, sanity-checked against `.agent-spec/coding-standards/SIMPLICITY-FIRST.md`), Interfaces/DTOs (named fields, status codes/errors — never invent unread signatures), Critical sequences + lifecycle state machines, Failure modes, Verifying test oracle per behaviour (`reference.md`).
- **Conditional (only if the component owns a DB or webhooks):** Schema/DDL + indexes + RLS policy (or explicit exempt note), Webhook idempotency keys, DB-backed runtime parameters. Mark `N/A` if stateless/CLI/library.

## Self-review & Next gate
Write `.agent-spec/sdlc/05-LLD-<service>.md` (or `05-LLD.md`), run [`self-review`](../agent-spec-self-review/SKILL.md) (verify every HLD decision survived and every behaviour names a test oracle), record gate 4, and stop (next: `/agent-spec-implement`):
```bash
./.agent-spec/bin/agent-spec-gate.py set 4
```
