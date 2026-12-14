# agent-spec-prd — reference

## What good MoSCoW looks like

```text
[Must Have]   US-001 -> REQ-001: User can log in with Google OAuth.
              Done: /login?provider=google returns a valid session; dashboard loads.

[Should Have] US-002 -> REQ-002: User can switch between light and dark theme.
              Done: Theme persists across browser sessions via localStorage.

[Could Have]  US-003: User sees onboarding tour on first login.
              Done: Tour renders on first login; dismissed state persisted.

[Won't Have]  US-004: Multi-language support. (Deferred to v2 — NFR-003 window.)
```

## Validation Checklist (run before self-review)
- Every `REQ-` from gate 0 appears in at least one user story.
- Every `NFR-` from gate 1 has a matching acceptance criterion.
- Every Must Have is feasible within gate 1 stack and budget.
- Every story's "Done" criteria can be tested objectively by QA.
- `Won't Have` explicitly states what is deferred and why.
- No story introduces an unmentioned service dependency; stories are ordered by dependency.
