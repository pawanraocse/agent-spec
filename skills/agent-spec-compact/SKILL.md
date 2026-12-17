---
name: "agent-spec-compact"
description: >-
  Save state via /agent-spec-snapshot and reset context in a new Cursor chat.
---

# agent-spec-compact

Resetting at task boundaries cuts re-sent context (~480k → ~53k measured).

1. Run `/agent-spec-snapshot` (folds Open / Next / Load into this chat's thread record, appends the history section, promotes facts via `.agent-spec/HANDOFF.md`, rotates). Do not `close` the thread: the work continues.
2. Tell the user in one line to open a **new Cursor chat** and type `continue` (`sessionStart` injects the digest, which leads with this thread: the original intent verbatim, state, next step; a `continue` prompt links the new chat's thread to it). If hooks are off, run `./.agent-spec/bin/agent-spec-digest.py`.
