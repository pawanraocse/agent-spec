# agent-spec-review — reference

Detail moved out of `SKILL.md` (H-067) so the steps stay small; `SKILL.md` names the section to read at each step.

## Delegate the wide reads

A broad "where does this live" sweep is the single largest token cost in this skill, and
none of what it reads is worth keeping. Send it to a subagent: its file reads stay in its
own context and only the answer comes back.

- Locating candidates across many files, directories or naming conventions → subagent.
- Reading the two or three files you will actually reason about → do it here.

Ask the graph before either: `./.agent-spec/bin/graphify-cli.py context --task "<task>"`
returns the file list directly, and costs a few hundred tokens.

## Write `.agent-spec/sdlc/06-REVIEW.md`

Only when this is running as pipeline gate 6. A standalone review someone asked for is
reported in the conversation and writes nothing.

```markdown
# Review — <feature> — <date>

## Verdict
<APPROVED | CHANGES REQUIRED>

## Findings
| Severity | file:line | Failure scenario | Fixed |
|---|---|---|---|
| BLOCKER | src/x.py:42 | empty list -> ZeroDivisionError | yes |

## Left for the user
<anything needing a decision you do not own>
```

## Which review is this?

> **Which review is this?** `/agent-spec-review` is the standalone, on-demand review of code someone
> asks you to look at. [`self-review`](../agent-spec-self-review/SKILL.md) is the bounded loop that
> runs *inside* `/agent-spec-hld`, `/agent-spec-lld`, `/agent-spec-prd`, `/agent-spec-tech-spec`, `/agent-spec-requirements` and `/agent-spec-implement`
> before they report done. Same defect classes, different trigger. If you are finishing
> your own work, it is `self-review`.

## Deep standards (read only when evaluating design/style trade-offs)

- `.agent-spec/coding-standards/SIMPLICITY-FIRST.md`
- `.agent-spec/coding-standards/CLEAN-CODE.md`
- `.agent-spec/coding-standards/SOLID-PRINCIPLES.md`
- `.agent-spec/rules/` and `AGENTS.md`
