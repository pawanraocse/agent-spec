# agent-spec-testing — reference

## Write `.agent-spec/sdlc/07-TEST-REPORT.md`

```markdown
# Test Report — <feature> — <date>

## Command
`<the exact command>`

## Result
<pass/fail counts, verbatim from the runner's own summary line>

## Failures
<each one: test name, assertion, and the runner's message quoted exactly>

## Coverage
<numbers, or "not measured — the project has no coverage tooling">

## Gaps closed this gate
- <test added> — covers <REQ-id or LLD section>

## Gaps remaining
- <what is still untested, and why it was left>
```
