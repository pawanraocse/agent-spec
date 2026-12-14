---
name: "agent-spec-snapshot"
description: >-
  Write session summary to SESSION-SNAPSHOT.md, promote facts, and rotate archive.
---

# agent-spec-snapshot

Run at session end, context `~70%` / `>80k` tokens, or before `/agent-spec-compact`.

## Steps
1. Review completed work, modified files, corrections, and open next steps.
2. **Append** a dated section to `.agent-spec/SESSION-SNAPSHOT.md` (check `AGENTS.md` for path; one snapshot file per repo—never overwrite or edit older sections):
   ```markdown
   ## YYYY-MM-DD — <one-line theme>

   ### Done
   - <what was built, with commit hashes when committed>

   ### Corrections
   - <what went wrong earlier in session, and the fix>

   ### Open
   - <highest-priority unfinished item first, 1–2 sentences>

   ### Load next session
   `path/one.py`, `path/two.md`
   ```
   (`sessionStart` digest lifts the heading, top 3 `### Open` bullets, and `### Load next session`.)
3. **Promote durable facts:** cheapest is writing the section to `.agent-spec/HANDOFF.md` and running `./.agent-spec/bin/agent-spec-memory.py handoff --promote 2,4 --type decision` (never double-quote facts into `add`; detail in `reference.md` § Promote the durable facts).
4. **Rotate:** run `./.agent-spec/bin/agent-spec-memory.py rotate` (moves older sections to `.agent-spec/memory/snapshots/` past ~12 KB; no-op below threshold).

## Hard stops
- Never overwrite `SESSION-SNAPSHOT.md` or delete sections by hand.
- Never report unfinished work as done or promote an unverified guess to memory.
