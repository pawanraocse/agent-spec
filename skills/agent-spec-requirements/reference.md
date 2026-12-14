# agent-spec-requirements — reference

## What a good requirement looks like

Every requirement needs three things: **an identifier, a precise statement, and measurable acceptance criteria.**

```text
REQ-001: The system shall authenticate users via OAuth 2.0 before granting access to any endpoint.
  Acceptance: Valid Bearer token -> 200. Expired -> 401. Missing -> 401. Malformed -> 400.

NFR-001: API p95 response time must be <= 200 ms under 1,000 concurrent users on production.
  Acceptance: Load test at 1,000 RPS for 5 minutes; p95 from test tool output <= 200 ms.
  [NEEDS CLARIFICATION]: Which load testing tool does the team use?

US-001: As a returning user, I want my session to persist for 7 days so I do not re-authenticate daily.
  Acceptance: Session cookie expires in 168 h; after 168 h, next request redirects to /login.
```

**Beyond the happy path, capture:**
- **Non-goals** — prevents scope creep at HLD.
- **Constraints** — deadline, stack lock, compliance, budget.
- **Known unknowns** — `[NEEDS CLARIFICATION: <one question>]`; never guess.
