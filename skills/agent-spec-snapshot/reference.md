# agent-spec-snapshot — reference

Detail moved out of `SKILL.md` (H-067) so the steps stay small; `SKILL.md` names the section to read at each step.

## Promote the durable facts

A snapshot section is read by a human catching up. A fact is read by every session
automatically. Anything from this session that will still be true in three months belongs
in both:

The cheapest way to add the section: Write it, and only it, to `.agent-spec/HANDOFF.md`,
then one call puts it above the archive index, records the `### Remember` bullets and rotates:

```bash
./.agent-spec/bin/agent-spec-memory.py handoff --promote all
```

That never reads or edits the large snapshot file. For a section already in the file:

```bash
./.agent-spec/bin/agent-spec-memory.py promote                 # numbers the new section's bullets
./.agent-spec/bin/agent-spec-memory.py promote --pick 2,4 --type decision
```

`promote` reads the fact text from the section you just wrote, so each fact is written once
and never passes through shell quoting. Typing the fact into an `add` command instead puts
backticks inside double quotes: a shell runs them as commands and the fact is saved mangled,
and a permission-gated agent has the call refused. If you must use `add`, single-quote the
text: `add --type gotcha --subject 'short' 'one sentence'`.

`all` saves the bullets under `### Remember`. Without that heading it saves what stands under a
decision or lesson heading, or under none unless it only reports progress, and lists the corrections
so you can pick a real trap. The other bullets stay in the snapshot, where `search` finds them. Each saved fact costs tokens in later chats:
write one only when a later chat would go wrong without it and the code cannot show it.

Promote sparingly — a decision and its reason, a constraint someone imposed, a trap that
cost time. Not the narrative: never promote `### Done` bullets, which are history the snapshot
already keeps. Promoted facts expire by type (90 days for a reference, 120 for a decision or
gotcha, never for a constraint); pass `--expires-days 0` only for something that stays true. See [`agent-spec-remember`](../agent-spec-remember/SKILL.md).

## The thread record

`.agent-spec/sessions/<chat>/thread.json` is the one resume record; `thread.md` beside it is a
rendered view. The Cursor hooks write it every turn: the first prompt verbatim as the intent,
each later prompt verbatim, shell commands and edits with their result, failed tool calls with
the error string verbatim, the reply's `Next:` / `Decision:` / `Blocker:` lines, and how the
turn stopped. `handoff` folds the section's `### Goal`, `### Intent`, `### Done`, `### Corrections`,
`### Open`, `### Next` and `### Load next session` into the same record, with the branch and HEAD,
so the next digest can say when git has moved past it. `SESSION-SNAPSHOT.md` stays the human
history; the digest resumes from the thread.

Without `HANDOFF.md`, one call does the same for a single item:

```bash
./.agent-spec/bin/agent-spec-thread.py note --next 'run the full suite' --open 'flaky test_x'
./.agent-spec/bin/agent-spec-thread.py note --tried 'pytest -q tests' --result 'fail: 2 failed'
./.agent-spec/bin/agent-spec-thread.py close --status done
```

Without prompt hooks (hooks off, or another editor), nothing captures the user's words: put
them verbatim under `### Intent` in the first handoff of the chat, or run
`agent-spec-thread.py note --id <chat> --intent '<words>'`. Either way a request such as
"continue the last task" links the new thread to the previous one and inherits its intent,
plan, attempts and errors, as a hooked prompt would.
