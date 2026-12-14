# agent-spec-sdlc — reference

Detail moved out of `SKILL.md` (H-067) so the steps stay small; `SKILL.md` names the section to read at each step.

## Which gates to run

Not every change needs all nine. Map the change to one of four tracks using two signals:
**scope** (how many files/services change) and **algorithm** (how novel is the logic).

| | **Low algorithm** (CRUD, config, message edit) | **High algorithm** (novel data structure, state machine, crypto, schema migration) |
|---|---|---|
| **Narrow scope** (1–3 files, one service) | **Fast-track** → gates 5–8 | **Algorithm track** → gate 1, then 5–8 |
| **Wide scope** (cross-service, schema, new API) | **Design track** → gates 0–4, then 5–8 | **Full pipeline** → all 9 gates |

**Fast-track** — CSS fix, config value, error message, one-line rename:
Say "fast-track mode, gates 0–4 skipped" and go directly to `/agent-spec-implement`.
Do not record gates you did not run.

**Algorithm track** — complex function rewrite, non-trivial state machine, but confined
to one file or one service:
Run gate 1 only (`/agent-spec-tech-spec`, to surface NFR conflicts early). Skip gates 2–4.
Run gates 5–8. If `02-TECH-SPEC.md` sets `Algorithm: high`, the task qualifies for the
Complexity Override in `/agent-spec-raw-code-full` — say so before coding starts.

**Design track** — new endpoint, new DB table, cross-service change with no
algorithmic novelty:
Gates 0–4 for design artifacts, then gates 5–8.

**Full pipeline** — scope is wide *and* the algorithm is novel:
All 9 gates. Do not abbreviate.

If `02-TECH-SPEC.md` has a `## Complexity` section, read it — that is the evidence-based
input for this decision. If not, state your assumption out loud and proceed.

## Requirement traceability

```bash
./.agent-spec/bin/agent-spec-gate.py trace
```

Every `REQ-`, `NFR-` or `US-` identifier from gate 0, and which downstream artifacts
mention it. A row of dots is a requirement that was silently dropped. Exits 1 when any
requirement reaches nothing — that is a pipeline failure, not a warning.

For this to work, gate 0 has to assign identifiers and every downstream gate has to
quote them. If `trace` says there are no identifiers, fix gate 0 before going further.
