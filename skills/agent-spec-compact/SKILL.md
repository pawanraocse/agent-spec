---
name: "agent-spec-compact"
description: >-
  Save state via /agent-spec-snapshot and reset context in a new Cursor chat.
---

# agent-spec-compact

Resetting at task boundaries cuts re-sent context (~480k → ~53k measured).

1. Run `/agent-spec-snapshot` (saves summary, promotes facts via `.agent-spec/HANDOFF.md`, rotates).
2. Tell the user in one line to open a **new Cursor chat** (`sessionStart` injects digest; if hooks off, run `./.agent-spec/bin/agent-spec-digest.py`).
