# agent-spec-onboard — reference

Detail moved out of `SKILL.md` (H-067) so the steps stay small; `SKILL.md` names the section to read at each step.

## Budget

**Graph-guided, not a tree walk.** The graph tells you which files matter, so you read a
handful of the right ones instead of hundreds of arbitrary ones.

1. `./.agent-spec/bin/graphify-cli.py stats` — stack, size, cycles, and the
   most-depended-upon files.
1b. `./.agent-spec/bin/graphify-cli.py services` and `layers` — the service map, what
   talks to what over HTTP and which topics, and whether the layering holds. On a
   microservice estate this is the architecture; skipping it means writing a
   constitution for a monolith that does not exist.
1c. Read `.agent-spec/graph/CONVENTIONS.md`. The indexer already counted the test
   framework, injection style, error handling and logging across the tree. Those counts
   beat anything you would infer from five files — use them, and spend your reads on
   what they cannot show.
2. **Read the top 5 most-depended files.** This is the important step. Conventions live in
   the code every other file imports: how errors are raised, how types are declared, how
   layers talk, what the naming looks like. Five files buys most of the constitution.
3. `./.agent-spec/bin/graphify-cli.py module <dir>` for the two or three largest modules —
   which layers depend on which, and whether the dependency direction is consistent.
4. Read the build manifest, the README if there is one, and one test file (for the test
   command and the assertion style).
5. `git log --format='%s' -100` — commit conventions, and what the project actually works on.

That is roughly ten reads. Do not walk `src/` file by file; if you want more, ask the
graph for it.

## Delegate the wide reads

A broad "where does this live" sweep is the single largest token cost in this skill, and
none of what it reads is worth keeping. Send it to a subagent: its file reads stay in its
own context and only the answer comes back.

- Locating candidates across many files, directories or naming conventions → subagent.
- Reading the two or three files you will actually reason about → do it here.

Ask the graph before either: `./.agent-spec/bin/graphify-cli.py context --task "<task>"`
returns the file list directly, and costs a few hundred tokens.

## Architect brief stub

Add one bullet under `PROJECT-INDEX.md`:

```markdown
- **AI Architect brief:** `.agent-spec/ARCHITECT-CONTEXT.md` (feature briefs in `.agent-spec/arch/`) — curate with `/agent-spec-curate-learning`
```

And initialize the stub without re-writing existing briefs:

```bash
./.agent-spec/bin/agent-spec-memory.py arch-init
```
