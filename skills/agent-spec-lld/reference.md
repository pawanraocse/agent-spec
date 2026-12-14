# agent-spec-lld — reference

## Mandatory & Conditional Content

| Area | Required | Applicability |
|---|---|---|
| Classes | Package layout, key interfaces, SOLID responsibilities | Universal |
| APIs / Interfaces | Path/method or CLI/API signature, DTO fields, status/error codes | Universal |
| Sequences & State | Critical end-to-end flows; lifecycle state machines | Universal |
| Errors | Failure modes and user-visible behaviour | Universal |
| Tests | Specific test + independent oracle proving each behaviour | Universal |
| Schema | DDL, indexes, constraints, RLS policy, migration version | Conditional (DB-owning services) |
| Webhooks / Params | Idempotency keys; DB-backed dynamic business rules or pricing | Conditional (if present in HLD) |

## Checklist Before Reporting Done
- Every `04-HLD.md` decision survives without silent contradiction.
- Every DTO field, status code, and idempotency key is read or explicitly marked new—never invented from memory.
- Every behaviour names its test oracle; every DB table names its access policy or explicit allowlist exemption.
