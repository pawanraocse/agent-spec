# agent-spec-investigate — reference

## Delegate the wide reads
A broad "where does this live" sweep is the largest token cost in diagnosis, and none of what it reads is worth keeping.
- Ask Graphify first: `./.agent-spec/bin/graphify-cli.py context --task "<task>"`.
- Locating candidates across `>= 3` files, directories, or naming conventions → Task `agent-spec-search` (fast model).
- Reading the 2–3 files you actually reason about → read targeted line ranges inline.
