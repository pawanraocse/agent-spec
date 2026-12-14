# agent-spec-hld — reference

## Full Section Table & Applicability

| § | Content | Applicability |
|---|---|---|
| 1 | Context + topology Mermaid diagram | Universal |
| 2 | Component/service boundaries, deploy cadence, failure domains | Universal |
| 3 | Data/state model (ERD / tenancy / RLS only if DB or multi-tenant) | Conditional tenancy |
| 4 | Interfaces / API contracts (REST/RPC/CLI/SDK; webhooks only if used) | Universal |
| 5 | Highest-risk subsystem (loop, latency budget, state machine) | Universal |
| 6 | Safety / correctness architecture (gate stopping bad outputs) | Universal |
| 7 | Metering and cost | Conditional (`03-PRD.md` only) |
| 8 | External integrations (vendor lifecycle, limits) | Conditional (`03-PRD.md` only) |
| 9 | Core domain engine | Universal |
| 10 | Reuse lift / migration plan | Conditional |
| 11 | NFRs (latency, availability, RPO/RTO, scale) | Universal |
| 12 | Environments + infrastructure plan | Conditional |
| 13 | Open questions | Universal |

## Discipline
- Every design choice cites its `GAP-nn` or rationale; never reintroduce corrected spec defects.
- Name the verifying artifact (test, eval, gate) for each subsystem.
- Prefer reused components; justify net-new ones. Never invent subsystems to fill conditional rows.
