---
name: "agent-spec-snapshot"
description: >-
  Fold session state into the chat thread and SESSION-SNAPSHOT.md; promote facts.
---

# agent-spec-snapshot

Run at session end, context `~70%` / `>80k` tokens, or before `/agent-spec-compact`.

Hooks already keep this chat's thread (`.agent-spec/sessions/<chat>/thread.json`): first
prompt verbatim, attempts and results, errors verbatim, `Next:` lines. The next digest resumes
from it. Add only what you know, through that record.

## Steps
1. `./.agent-spec/bin/agent-spec-thread.py show`: read intent, tried, errors, next. Never restate them.
2. **Write** only the new section to `.agent-spec/HANDOFF.md`:
   ```markdown
   ## YYYY-MM-DD — <one-line theme>

   ### Goal
   <the main task, one line, ≤ 200 chars: what the next chat carries on>

   ### Intent
   > <user's request verbatim; omit if the thread has it>

   ### Done
   - <most important first, with commit hashes; the thread keeps the first 8>

   ### Corrections
   - <what went wrong, and the fix>

   ### Remember
   - <decision|gotcha|constraint|reference>: <the rule first, ≤ 160 chars, with its never/not/only; then why. Often nothing>

   ### Open
   - <top unfinished item first>

   ### Next
   - <one step, runnable without asking>

   ### Load next session
   `path/one.py`, `path/two.md`
   ```
3. `./.agent-spec/bin/agent-spec-memory.py handoff --promote all`: appends the history section, folds it into the thread, saves the `### Remember` bullets as facts, rotates (`reference.md` § Promote the durable facts).
4. Task finished: `./.agent-spec/bin/agent-spec-thread.py close`.

## Hard stops
- Never edit `SESSION-SNAPSHOT.md`, `thread.json` or `thread.md` by hand.
- Never paraphrase the intent: copy it or leave it to the thread.
- Never report unfinished work as done or promote an unverified guess.
