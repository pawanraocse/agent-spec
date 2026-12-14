# agent-spec-tech-spec — reference

## Complexity Scoring Guide
- **Scope:** `narrow` when `<= 3` files change and no service boundary is crossed; else `wide`.
- **Algorithm:** `high` for novel data structures, state machines, crypto primitives, or multi-site schema migrations; else `low`.

## What a good NFR looks like

Every NFR requires a metric, a threshold, and a measurement method:

```text
NFR-001 Performance: p95 API response <= 200 ms at 1,000 concurrent users.
  Measure: k6 load test for 5 min at 1,000 RPS on staging.

NFR-002 Availability: 99.9% uptime over any 30-day window (<= 43.8 min downtime/month).
  Measure: Uptime monitor alerts; monthly SLA report.

NFR-003 Data retention: User PII purged within 30 days of account deletion.
  Measure: Automated audit script on deletion queue; quarterly spot-check.
  [NEEDS CLARIFICATION]: Does GDPR right-to-erasure apply?
```
