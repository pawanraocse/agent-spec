# agent-spec architecture

This is the one reference for how agent-spec works: what it is, how its pieces fit, the contracts
between them, and how to configure it. To install it and get going, read
[`QUICKSTART.md`](QUICKSTART.md). For strategy and the order of work, read
[`MASTER-PLAN.md`](MASTER-PLAN.md) and [`../todo-plan.md`](../todo-plan.md). Earlier design
documents, which this file replaces, are kept unchanged in [`archive/`](archive/).

## Contents

1. [What it is](#1-what-it-is)
2. [Principles](#2-principles)
3. [Layout and install surfaces](#3-layout-and-install-surfaces)
4. [Session lifecycle](#4-session-lifecycle)
5. [Graphify: the code graph](#5-graphify-the-code-graph)
6. [Memory and the learning loop](#6-memory-and-the-learning-loop)
7. [The platform: database, ingest, retrieval](#7-the-platform-database-ingest-retrieval)
8. [The dashboard](#8-the-dashboard)
9. [Workflows and the SDLC pipeline](#9-workflows-and-the-sdlc-pipeline)
10. [Token efficiency](#10-token-efficiency)
11. [Security and privacy](#11-security-and-privacy)
12. [Configuration](#12-configuration)
13. [Testing](#13-testing)
14. [Script inventory](#14-script-inventory)

## 1. What it is

agent-spec is a harness for Cursor. It gives the agent a memory that survives a new chat,
a map of the code that it reads before it opens files, standing rules, on-demand skills, and
a local dashboard that shows what the agent did and what it learned.

The developer's only interface is chat. Hooks, rules and background jobs run everything else:

- They orient each new chat.
- They keep the graph fresh.
- They capture what went wrong.
- They consolidate memory.
- They keep the database small.

Skills are instructions the agent follows. Nobody has to memorize them as commands.

Everything runs on the developer's machine. There is no harness server and no telemetry.
The only outbound calls are ones the developer configures: Cursor's own model, plus the
optional `cursor-agent` or a local Ollama for dashboard answers.

## 2. Principles

| Principle | What it means in practice |
|---|---|
| **AI-first (DEC-15)** | Build order is rule or skill, then hook, then subagent or AI judgement writing a typed artifact, then thin deterministic code. Code counts, validates and moves files; the model judges. No score or grade is computed in Python. |
| **Local-first** | SQLite on localhost; nothing uploaded by default. |
| **Fail-open hooks** | A hook that errors returns `allow` and exits 0. Hooks never block the IDE. |
| **The harness works without the platform (DEC-03)** | The hooks and core `bin/*.py` scripts never import `aspec_platform` statically. When they use it, they load it with `importlib` at run time and carry on without it. |
| **Stdlib only** | No third-party Python packages anywhere (DEC-12 dropped FastAPI and Pydantic). The UI is the only built component. |
| **Derived database (DEC-04)** | `platform.db` is rebuilt from files on disk (`ingest --rebuild`). The files are the truth: facts, snapshot, events, runs. |
| **Provenance on every figure** | Each number on the dashboard is measured, estimated, AI-judged or demo data, and says which. A Vitest check fails on any bare number. |
| **Measure, never claim** | No saving is reported unless it was measured on comparable work ([§10](#10-token-efficiency)). |
| **Git-backed memory** | Facts, snapshot and SDLC artifacts live in `.agent-spec/` and are committed: reviewable and team-visible. |

## 3. Layout and install surfaces

### Package clone

| Path | Role |
|---|---|
| `skills/` | 35 skill packages. `install.sh` copies them to `~/.cursor/skills/` (the only skill location; `~/.claude/skills` holds symlinks to it at most). |
| `bin/` | Python and shell tools. `install.sh --register` copies a listed subset to `.agent-spec/bin/`. |
| `bin/aspec_platform/` | The platform: SQLite store, ingest, retrieval, local API, built UI (`ui/dist/`). |
| `hooks/` | Cursor hook adapters, plus `merge-hooks-json.py`, `unmerge-hooks-json.py` and `manage-git-hooks.py`. |
| `agents/` | Task subagent prompts, copied to `.cursor/agents/`. |
| `personas/`, `pipeline/`, `rules/`, `coding-standards/`, `anti-hallucination/`, `templates/` | Framework content, symlinked into `.agent-spec/<name>/` on register (`--copy-framework-docs` copies instead). |
| `CURSOR.md`, `CURSOR-WORKFLOW.md` | Sources of the always-on rule `.cursor/rules/agent-spec.mdc` (CURSOR.md must stay under 3,200 B). |
| `ui-src/` | React 19, Vite, Tailwind and TanStack Query source for the dashboard. |
| `install.sh`, `uninstall.sh`, `check-install.sh` | Install, roll back, verify. |

### What lands where

| Surface | Location | Installed by |
|---|---|---|
| Global skills | `~/.cursor/skills/agent-spec-*` | `./install.sh` (once per machine; last install wins) |
| Registry and package marker | `~/.cursor/skills/.agent-spec-projects`, `.agent-spec-root` | `--register` |
| Standing rules | `.cursor/rules/agent-spec.mdc` | `--register` |
| Learned rules | `.cursor/rules/agent-spec-learned.mdc` | Written by approved rule proposals ([§6.6](#66-learned-rules)); absent while there are none |
| Hook adapters | `.cursor/hooks/agent-spec-*.py`, merged into `.cursor/hooks.json` | `--register` (idempotent merge) |
| Git hooks | `post-checkout`, `post-merge`, `post-rewrite` | `--register`, if `.git` exists |
| Subagents | `.cursor/agents/agent-spec-search.md`, `agent-spec-verify.md`, `agent-spec-reviewer.md` | `--register` |
| Project brain | `.agent-spec/` | `--register`. Graph, memory, snapshot, SDLC, metrics, runs, `bin/` and `platform/platform.db` |

Re-running `install.sh` refreshes skills, bins, hooks and rules. It keeps the constitution,
memory, snapshot, SDLC state and graph (`--force` and `--force-reindex` override that). Framework
folders that are byte-identical copies are replaced with symlinks; edited copies are kept and reported.

Rollback: `./uninstall.sh` removes the skills, `--unregister <ws>` removes one workspace's rules,
hooks and agents, and `--full` removes both everywhere. None of them deletes `.agent-spec/`; that is a
separate git decision.

## 4. Session lifecycle

| Moment | Hook / trigger | What runs | Output |
|---|---|---|---|
| Chat opens | `sessionStart` → `cursor-session-start.py` | `agent-spec-digest.py`: the last chat's thread first ([§4.1](#41-session-thread-handoff)), incremental graph refresh (fail-open after 3 s), doctor status, ranked facts, staged-learning line | A digest of about 2.5 KB (cap 2,600 B, plus up to 700 B when a thread is resumed) injected into context |
| Every tool call | `preToolUse` → `cursor-pre-tool-use.py` | Guards: whole-file reads of big files, secret paths (quarantine), risky edits (risk gate); one-shot nudges toward the graph or ranged reads | `allow`, a nudge, or a block; guard rows in `metrics/events.jsonl` |
| Chat opens, last upkeep over 24 h old | Digest → `agent-spec-upkeep.py` (detached) | Rotate, hygiene, retention, database load: the same work as a clean chat end ([§4.2](#42-background-upkeep)) | `.agent-spec/.upkeep.json`, `metrics/automation.jsonl` |
| Every traced hook | `cursor-event.py` | Appends the documented hook fields; prompt, shell, edit, failure, reply and stop events also update the chat's thread | `metrics/events.jsonl` (request traces, [§7.3](#73-request-traces)), `sessions/<chat>/thread.json` |
| Chat ends | `stop` / `sessionEnd` → `cursor-session-end.py` | Session receipt; experience row unless trivial (≤1 prompt and 0 tools); friction staging; detached `agent-spec-upkeep.py` (harness update when the clone is newer, snapshot rotation, hygiene, log retention, database load) | `metrics/receipts`, `.agent-spec/memory/staged-candidates.jsonl`, consolidation when due |
| Branch switch, pull, rebase | git hooks | Incremental graph rebuild in the background | Fresh graph |
| Context grows past about 80k tokens | Digest follow-up on a human prompt | Suggests `/agent-spec-compact` or `/agent-spec-snapshot` | One line, once |

The digest's truncation keeps the thread block at its head and its fixed guidance tail and closing
tag, so an over-cap memory block cuts from the middle and never drops the instructions or the
resume state.

### 4.1 Session thread (handoff)

A new chat must carry on from the last one without asking. Before this record, it often could
not: the snapshot was written only when `/agent-spec-snapshot` ran or the stop hook's follow-up
fired (6+ prompts, or 3+ and 80k tokens: 1 of 220 recorded chats in this repo qualified, and no
follow-up was ever sent), the user's question survived only as a model-written heading, nothing
kept per-turn state, and the digest clipped the resume block to 600 B with items cut at 140 chars.

`bin/agent-spec-thread.py` keeps one record per chat, `.agent-spec/sessions/<chat>/thread.json`
(the source of truth), with `thread.md` rendered beside it.

| Field | Written by | When |
|---|---|---|
| `intent` (first prompt, verbatim, redacted, ≤ 8,000 chars) | `cursor-event.py` → `apply_event` | `beforeSubmitPrompt`, once |
| `root_intent`, `parent`, `link_reason` | Same; `note --intent` or a handoff `### Intent` when there are no prompt hooks | The user never has to say "continue". A new chat links to an earlier open thread when (a) its first prompt says `continue`, `where we left off` or names the last session, chat, work or task (any age); (b) its whole first prompt is a short pointer back (≤ 120 chars: `fix gaps`, `do it`, `go ahead with those`; not `fix the login bug`, which names its own subject), or names a file the earlier chat changed; or (c) it later edits a file the earlier chat changed. (b) and (c) consider only the newest open thread on the same branch updated in the last 12 hours (`candidate`). A linked chat inherits the root intent verbatim and the parent's decisions, files, attempts and errors (tagged `<chat>#<turn>`); the parent's next step and open items fill in only where the chat has none of its own. The parent becomes `continued` |
| `branch` | Same, read from `.git/HEAD` (no subprocess) | Every `beforeSubmitPrompt` |
| Later asks (verbatim), per-turn log (last 6 turns) | Same | Every `beforeSubmitPrompt` |
| `tried` (shell command or edited file → `ok` / `fail (exit N)` / `ran`), `errors` (verbatim), `files` | Same | `postToolUse` (shell, edit, delete, Task only), `postToolUseFailure` (any tool), `afterFileEdit` |
| `next`, `open`, `decided` | Same, from the reply's `Next:` / `Blocker:` / `Decision:` / `Cause:` / `Rejected:` lines, outside code fences; `next` and `open` come only from their last cluster of lines, so a `Next:` mentioned earlier in the reply does not replace the plan | `afterAgentResponse` |
| Turn result and stop status | Same | `afterAgentResponse`, `stop` |
| Goal, done (most important first: the first 8 are kept), corrections, open, next, load, verbatim intent if missing (a later handoff of the same chat with a longer intent replaces it); branch, HEAD and the branches the section names | `agent-spec-memory.py handoff` (`fold_section`) and `agent-spec-thread.py note` | `/agent-spec-snapshot`, `/agent-spec-compact` |

Every turn updates the record, so a chat that crashes leaves its state: a last turn with a prompt
and no reply or stop is shown as "got no reply". Each list has a cap, only the last six turns keep
their detail, and only 40 thread folders are kept (open threads with content outlive one-turn
questions). Writes are atomic under a per-thread `flock`. The hook loads the module by path,
isolates it in its own `try`, and `AGENT_SPEC_THREAD=0` turns it off.

`note` and `handoff` run as shell commands and cannot see their chat's id. Before such a call the
preToolUse hook writes the chat's id and the command to `sessions/.caller.json`. The CLI trusts it
for 30 s, and only when the command names the CLI and its sub-command. `handoff` reads it before
the newest `events.jsonl` row. Without a marker, the CLI picks the only recently updated thread
with a turn in progress, preferring the current branch. After that, `note` falls back to the
newest thread. A handoff does not: it reuses an open thread on this branch from the last 12 hours
whose intent opens with the same first prompt (the same chat's earlier handoff), and otherwise
starts a new `manual-` thread. So two chats open at once never write into each other's threads.

The digest calls `digest_block()` first: the newest open thread on the checked-out branch (else on
any branch, with the head line naming both branches) that is not a one-turn question. It shows,
laid out by priority in whole lines within 1,300 B:

- A `since its handoff:` line, when HEAD has moved past the one the last handoff recorded or a
  branch it named is gone.
- The goal.
- The intent, verbatim. Up to 700 chars; a longer one shows its start, a pointer to
  `agent-spec-thread.py show`, and its last prompt or closing question.
- State, next and open.
- The latest ask and the last two errors.
- Corrections and decisions, then the other next and open items.
- Recent attempts, the first Done item, and files. It sits before the cut, so `[truncated]` never reaches it.
With no thread (hooks off, older install) the digest falls back to the newest snapshot section.
`SESSION-SNAPSHOT.md` remains the human history; resume state lives only in the thread.

**Bounded, not lossy.** The caps above bound what the digest reads, never what is kept:

| What leaves the record | Where it goes |
|---|---|
| Every prompt, in full; list items past a cap; a replaced error or result; a replaced plan; turns older than six | `.agent-spec/sessions/<chat>/history.jsonl` |
| A thread past the 40 kept | One line in `.agent-spec/sessions/archive.jsonl`, with its history |
| A month of snapshots past retention | `.agent-spec/memory/snapshots/snapshots-YYYY-MM.md.gz`, beside the distilled `LEARNINGS.md` |

`agent-spec-memory.py search` reads all of them, plus archived facts; `agent-spec-thread.py show --all`
prints one chat with its history. A reply's `Open:` line adds to the open list instead of replacing it;
a `Done:` or `Verified:` line closes an open item when it carries at least 70% of its words (and three
or more) and has no "not", "still" or "partly" in it. "Open: none" empties the list. Closed and
replaced items go to the history too.

When the resumed chat is older than one that has finished since, the digest names the newer chat, so
"last session" never hides later work.

### 4.2 Background upkeep

`agent-spec-upkeep.py` runs, in order: `update` (chat end only: re-registers when the clone's `VERSION`
differs from the project's stamp), `rotate`, `claude`, `hygiene`, `retain`, `ingest`. `claude`
(`agent-spec-claude-ingest.py`) reads the new part of each Claude Code transcript of the project
from the byte offset in `.agent-spec/metrics/claude-ingest.json`, and appends typed prompts and
tool calls to `events.jsonl` and digest facts to `injections.jsonl`, in the Cursor hooks' shapes
with `"source": "claude-transcript"`; a session quiet for 30 minutes gets friction staging. Each step is its own process
with a time limit, so one failure does not stop the next. Three things start it, always detached: the
sessionEnd hook, the digest when the last pass is over 24 h old, and `agent-spec-ensure.py` on setup.
A lock prevents overlap and expires after 30 minutes. `AGENT_SPEC_UPKEEP=0` turns it off; every step
also obeys its switch on the Automations page. `--status` prints the last pass.

## 5. Graphify: the code graph

`bin/graphify-build.py` parses the workspace into `.agent-spec/graph/knowledge-graph.json`:

- Files, imports, symbols, calls and co-change edges.
- `invokes` edges: a script run by its path (`subprocess`, `importlib`) is named by a string,
  not an import. `query --file` counts these callers in the blast radius and marks them
  "runs it by path". They stay out of import stats, cycles and layer checks. A bare common
  name such as `routes.py` does not resolve by name alone.
- A human summary, `KNOWLEDGE-GRAPH.md`, plus `PROJECT-INDEX.md`. Every build that changes the
  stack, scale, modules or most-depended files rewrites the Graphify block between the markers in
  `PROJECT-INDEX.md` and keeps the notes outside them. A file from before the markers gets the
  block above its first heading and loses its old `## Scale` section.
- Import cycles as clusters: each strongly connected component of files (Tarjan, sorted order),
  so the count is the same on every build.

Builds are incremental. Only changed files are reparsed, keyed on the git `HEAD` and index.

`bin/graphify-cli.py` answers structural questions without opening files:

| Command | Answers |
|---|---|
| `context --task "<task>"` | Which files to read for a task, ranked, with a token sum |
| `search <word>` | Files and symbols matching a word |
| `callers --symbol <name>` | Who calls it |
| `query --file <path>` | A file's dependents, dependencies and blast radius |

`graphify-mesh.py` joins several registered repos into one view. The rules tell the agent to use
the graph before grep or Read. The digest names the most-depended-on files, so most sessions
never need a broad search.

### 5.1 Graphify against Cursor's native search

Cursor's native search (ripgrep and its semantic index) is the better tool for exact strings,
constants, config keys and locating a class. Graphify adds value when the question is about
relationships, because it answers from edges that were indexed once, not from repeated searches
and reads:

| Question | Graphify | Cursor native search |
|---|---|---|
| Who calls this symbol? | `callers --symbol` (indexed `calls` edges) | Text hits, then a read to confirm each one |
| What depends on this file, and what is the blast radius? | `query --file` (dependents, dependencies, blast radius) | One search and one read per hop |
| Which files matter for this task, ranked? | `context --task`, with a token sum | Semantic hits, not ranked by dependency |
| Which scripts run this file by path? | `invokes` edges | A string match only |
| Layer or cycle violations | Layer and cycle checks | Not a search |

Limits, stated plainly:

- **Call resolution is by name.** Java, Kotlin, TypeScript and JavaScript symbols come from line
  regexes, not a type-aware parser. A common method name can resolve to the wrong target, so
  confirm callers in the source before an edit.
- **Not yet measured head-to-head.** The only measured figure is a graph query against a
  whole-file read (35,966 B → 152 B, in the [README](../README.md)). Graphify against Cursor's full
  native workflow, semantic search included, is the open check H-050 in
  [LIVE-CHECKS.md](../LIVE-CHECKS.md#3-h-050--head-to-head-benchmark-in-real-cursor). Until it passes,
  the claim is "fewer reads on relationship questions", not "fewer tokens".

## 6. Memory and the learning loop

### 6.1 Stores

| Store | Path | Written by | Read by |
|---|---|---|---|
| Facts | `.agent-spec/memory/facts/<id>.md` (frontmatter + body) | `agent-spec-memory.py` only | Digest, dashboard, retrieval |
| Retired facts | `.agent-spec/memory/archived/`, `.agent-spec/memory/forgotten/`; superseded facts stay in `facts/` with `status: superseded` | Same CLI | Dashboard history, Restore |
| Fact evidence | `.agent-spec/memory/fact-stats.json` (hits, last hit, recurrence verdict), `.agent-spec/memory/links.json` (fact → files; snapshot section → files it names, and the files its chat touched, joined through the `<!-- conversation: id -->` stamp `handoff` writes) | `reinforce`, `write_links` | Digest ranking, dashboard |
| Session thread | `.agent-spec/sessions/<chat>/thread.json` + `thread.md` ([§4.1](#41-session-thread-handoff)) | `cursor-event.py` every turn, `handoff`, `agent-spec-thread.py note` | Digest (resume block), `agent-spec-thread.py show` |
| Session snapshot | `.agent-spec/SESSION-SNAPSHOT.md`, older sections rolled into `.agent-spec/memory/snapshots/snapshots-YYYY-MM.md`; 30 days after a month ends its decisions, corrections and gotchas go to `.agent-spec/memory/snapshots/LEARNINGS.md` and the month file is compressed beside it (LL-019) | `/agent-spec-snapshot`, roll-up, retention | Digest (newest section, only when no thread exists) |
| Staged candidates | `.agent-spec/memory/staged-candidates.jsonl` (cap 15 pending, the user's own corrections first, + 15 reviewed) | Session end (friction, corrections) | Consolidation |
| Proposals | `.agent-spec/memory/proposed/`, `.agent-spec/memory/proposed-rules/`, `.agent-spec/memory/proposed-retire/` (approve runs `forget`) | Consolidation, `/agent-spec-learn` | Inbox › Proposals |
| Team facts | `.agent-spec/team-facts/` | `merge-team` | Digest (read-only) |
| Experiences | `metrics/experiences.jsonl` → `experiences` table | Session end | `/agent-spec-learn recall` |

Fact types: `constraint` (work goes wrong without it), `decision` (a choice and its reason),
`gotcha` (a trap that has already cost time), `reference` (where an external thing lives).

### 6.2 The crux format

A fact is written to be read in one glance:

```markdown
The rule itself, on one line, at most 160 characters.
**Why:** the reason, so the agent can judge edge cases.
**How to apply:** when and where it bites.
```

The body is at most 400 B (600 characters is the hard refusal). `[[fact-id]]` links one fact to
another. The digest injects only the rule line (`rule_line()` cuts at a sentence or word end), so
the memory block holds about 5 facts instead of 2. `add`, and `promote`, which calls it, put the
rule first: when the opening line is over 160 characters, the first sentence or clause that states
a rule (*must, never, only, X not Y*, or an imperative) moves to line 1 and the rest of the
paragraph follows under **Why:**. Text is moved, never reworded, and no model is used.
`agent-spec-memory.py reshape --apply` does the same once for stored facts.
`agent-spec-memory.py lint --format` lists facts outside the format; consolidation rewrites up to
12 per run.

### 6.3 The loop

| Phase | When | What | Applies automatically? |
|---|---|---|---|
| **P1 hygiene** | Every session end (detached) | Insert an orphan `HANDOFF.md`, expire facts past `expires`, archive stale ones, roll up and distil old snapshot archives (staging the strongest corrections for P2), rebuild `INDEX.md` and `links.json`, run `reinforce()` | Yes; deterministic |
| **P2 consolidation** | When due: 10 sessions, 7 days, 70 active facts, or 5 staged candidates; also started at once by any write that takes memory to 70 (Cursor chat, Claude Code or CLI, at most hourly); at most once per 24 h (1 h while at 70 or more, unless the last run could not get down to 40); lock held | `consolidate --run` asks `llm.py` for JSON actions over duplicates, conflicts, clusters, unlinked facts and staged candidates. At 70 or more it runs in backlog mode instead: up to 4 prompts, one per fact type, asking only for merges and retirements (plus one for staged candidates), then trims to 40 with `archive_overflow` (LL-020): see "At 70 facts" below. Every active fact counts, also one waiting for approval. Ollama gets a context window sized to the prompt; code validates every action (negations, paths and identifiers kept; crux limits) | Merges and rewrites (supersede), retirements, and the older side of a conflict (moved to `forgotten/`), each with an Undo; at most 8 retirements a run (LL-021). Only cursor-agent and the in-chat path retire on their own; a local model may retire only what an active fact it names still says (60% of the topic words and every name, path and number, checked by code). A constraint's retirement, rules and skills become proposals; other retirements that older versions left waiting are decided by these rules at the next session end. A retirement needs a real reason and never touches an id the same answer merges |
| **P3 human** | Inbox › Proposals, or `/agent-spec-learn` | Approve or reject what P2 proposed | Human decision |

If no model is reachable, nothing applies: the digest shows one latched line asking the
developer to run `/agent-spec-learn consolidate` in chat, where the chat model plays the
P2 role. The same happens, without calling it, when the local model's last 3 runs left nothing
that lasted (every change undone or none applied). A background run marks a staged candidate
reviewed only when an action names it (`"staged": N` on a remember, or a `skip`); the rest are
shown again. Hygiene re-checks pending staged rows against the current guards: a missing-path
row whose path exists or that points nowhere becomes `stale`, and a one-session friction row
`expired` after 30 days. A new fact that reverses an active one ("Push to main" against "Never
push to main") is not counted as already said. Every run is logged to `.agent-spec/memory/consolidation-runs.jsonl` and `metrics/automation.jsonl`
(`learn-consolidate`). `consolidate --undo <new-id>` restores what a change replaced.

### 6.4 Positive learning: reinforcement and decay

A fact earns standing from measured use, not from age.

- **Hit.** A *hit* is a session where three things are all true:
  - The digest injected the fact.
  - The session used a file the fact names (from `links.json`).
  - The use is the chat's own: an edit, a direct read, or a command naming at most 2 repository
    files. A search tool (`Grep`, `Glob`, semantic search), a search command (`grep`, `find`, `ls`,
    `graphify-cli.py`, also when run through `python3` or `bash -c`), any `git` command, a command naming more files, a
    subagent's own call and a failed call do not count, so a fact gets no credit for a file a
    sweep happened to open. Claude Code chats count through `agent-spec-claude-ingest.py`.
- **Ranking.** Hits raise confidence. The digest ranks facts by:
  1. Recurrence verdict: "fewer", meaning the problem recurred less after the fact.
  2. Confidence.
  3. Hits.
  4. Recency.
- **Decay.** A fact that keeps being injected without hits gets an `expires` date, and P1 retires it
  when that passes. **Extend** on the dashboard, or `agent-spec-memory.py extend <id> --days N`,
  keeps it.

**What gets in.** The agent marks what a later chat would get wrong without it under `### Remember` in
`HANDOFF.md`, and `handoff --promote all` saves only those bullets. Without that heading it saves decisions
and lessons, never progress, to-dos or what an active fact already says, and lists the corrections for the
agent to pick from. An orphan `HANDOFF.md` saves its `### Remember` bullets too. What is left out stays in the
snapshot and in `search`. Before this, every bullet became a fact: 79 of 130 here had to be archived again.

**At 70 facts.** After consolidation, `archive_overflow()` moves facts to `.agent-spec/memory/archived/` until 40
are left, those with evidence against them first (linked to files, shown often, never matched), then the
oldest. Facts younger than 14 days, facts with a hit, and rules (constraints and what the user asked for in
chat) go last, in that order, and only until the count is under 70. It never takes a fact a person
restored, extended or refused to retire. When rules and recent facts leave the count over 40, the next
model run waits the usual 24 h, and each chat end trims without one. It needs no model, so a project without cursor-agent stays bounded. A merge whose rule line is over 160 characters is split into rule and
**Why:** before the validator sees it; that limit alone had rejected 74 merges in this repository.

**What a merge must keep.** Every negation, every `backticked` name and path, and at least 40% of each
replaced fact's topic words: 60% when the model is not trusted to retire facts (`KEEP_SHARE` in
`consolidate.py`). Below that the merge is a hidden deletion and is rejected. On 2026-12-19 a local 7B
model's four such merges here had kept 5 to 38% of a fact; they were undone with `consolidate --undo`.

**Staged candidates in backlog mode.** They get a prompt of their own, first, that may only propose facts.

### 6.5 Friction capture

At session end, `agent-spec-receipt.py` stages three kinds of repeated friction:

- `missing_path`: a tool aimed at a file under the root that does not exist.
- `failed_tool_retry`: the same failing call twice.
- `whole_file_read`: a big file read whole.

Each row is keyed by a signature. It is shown to consolidation only once it repeats in 2 or more
sessions, so one-off noise never becomes a fact.

A missing path names the file that has the same name today. A name that exists nowhere was a guess and is
not staged.

**Corrections.** A prompt counts as a correction when it opens with one ("no, …", "undo") or says so in
its first two sentences ("you removed the export", "still fails"). "No problem" and "stop the server" do not.

**Standing instructions** (`aspec_memory/directives.py`, every hygiene pass). A sentence from the thread
history becomes a fact, in the user's words, when it says it outlives the task ("from now on", "in this
repo", "we always", "I prefer"), or when the same plain "always / never / don't" appears in two chats.
The same task sent again counts once; the same rules above two different tasks count twice.
Questions, quotes, code and pasted blocks are skipped. A contradicting instruction replaces the earlier
one; one that a person removed is not learned again.

**Code style** (`bin/aspec_style.py`, every full graph build). Indent, quotes, semicolons, function names,
type hints, string formatting, docstrings, exports and test layout are counted per language from up to
200 git-tracked files, so a downloaded folder never sets the style. A pattern is reported only when at least 75% agree. The result is `graph/style.json`, a table in
`CONVENTIONS.md`, and one digest line of at most 240 B whose bytes are added to the cap.

### 6.6 Learned rules

A fact that keeps mattering can graduate into an always-on rule. The `rule` proposal needs:

- At most 2 lines and 300 B.
- At least 3 observed sessions: hits, plus reviews in the fact's `addresses` category.
- A rule no larger in bytes than the digest lines it retires, so always-on context never grows.

Approving one writes `.agent-spec/memory/learned-rules.json` and regenerates
`.cursor/rules/agent-spec-learned.mdc`. It also moves the retired facts to `forgotten/`.
`rule-remove` reverses all of it.

### 6.7 Memory CLI

`bin/agent-spec-memory.py` is the only writer of fact files. It is a thin entry point; the code is the
`bin/aspec_memory/` package beside it (`common`, `store`, `links`, `snapshots`, `reinforce`, `consolidate`,
`cli`), which `install.sh` copies with it. The main verbs:

| Verb | Does |
|---|---|
| `add`, `forget`, `prune`, `list`, `search` | Everyday edits |
| `restore`, `extend` | Undo a retirement; move an expiry |
| `lint`, `lint --format` | Schema and crux checks |
| `hygiene`, `reinforce`, `consolidate`, `rule-apply`, `rule-remove` | The loop |
| `merge-team` | Team-fact sync |

Text with quotes goes after `--`, not inside a double-quoted shell argument.

## 7. The platform: database, ingest, retrieval

`bin/aspec_platform/` is optional (DEC-03) and stdlib-only.

### 7.1 Store

`platform/platform.db` is SQLite in WAL mode. `db.py` applies numbered migrations up to schema
version 6. Its main tables:

| Group | Tables |
|---|---|
| Requests and runs | `traces`, `spans`, `requests_v2`, `requests`, `steps`, `subagent_runs`, `events`, `gate_events`, `tasks` |
| Memory | `memory_facts`, `fact_injections`, `memory_links`, `experiences` |
| Index | `index_sources`, `chunks`, `chunks_fts` (FTS5, BM25), `chunk_vectors` (float16) |
| Housekeeping | `graph_stats`, `quarantine_events`, `ingest_offsets`, `meta`, `footprint_history` |

`retention.compact_db()` keeps the file small. It runs these steps in order:

1. Trim `graph_stats` to 200 rows.
2. Drop vectors from other embedding models.
3. Shrink vectors to float16.
4. Once a week, merge the search index's segments (`chunks_fts` `optimize`).
5. Checkpoint the WAL.
6. VACUUM when more than 25% of pages are free, after a shrink, or after the optimize.
7. Write one footprint row per day.

Ingest loads only the last 200 lines of `graph/stats-history.jsonl`, so it does not undo step 1.
The same pass caps `.agent-spec/memory/consolidation-runs.jsonl` like the metrics logs, archives
`metrics/context-checked/` files after 90 days, and keeps the newest 300 lines of
`ARCHIVE-INDEX.md` and 400 of `LEARNINGS.md`, appending older lines to `archive/` beside them.

It never creates a database. On this repository it took the file from 34.8 MB to 22.1 MB.

### 7.2 Ingest

`ingest.py` turns files into rows. It is idempotent, and every source has an offset in `ingest_offsets`.

| Source | Feeds |
|---|---|
| `metrics/events.jsonl` (hooks) | Traces and spans |
| Cursor's local `state.vscdb` (unofficial; off with `AGENT_SPEC_CURSOR_STORE=0`) | Estimated durations and transcripts |
| Agent transcripts | Requests |
| `.agent-spec/runs/<id>/` | Workflow runs |
| Facts, injections, experiences, graph stats | Memory and health views |

All text is redacted (`redact.py`) before it is stored, and private reasoning is never stored.
`agent-spec-platform.py serve` ingests in the background about every 60 s. Run `ingest` by hand
only for a one-off refresh, or `ingest --rebuild` to recreate the database.

### 7.3 Request traces

A Cursor request is one trace, keyed by `generation_id` (DEC-16). Each skill, subagent, tool
call, guard, edit and response becomes an OpenTelemetry-shaped span. Spans are built only from
documented hook fields. Durations come from Cursor's own `duration` fields or from paired
start/stop events; anything inferred is labelled as estimated.

### 7.4 Retrieval (DEC-17)

`retrieval.py` indexes code, docs, rules, memory, request traces and session reviews into
`chunks`:

- **Search.** BM25 with identifier splitting. When `AGENT_SPEC_EMBED` names a local model, vectors
  join through reciprocal-rank fusion.
- **Citations.** Every hit cites `path:line`.
- **What it skips.** Generated and archived material: snapshots, retired facts, framework copies,
  `docs/archive` and `docs/evidence` (unless `AGENT_SPEC_INDEX_ARCHIVE=1`),
  and minified lines.
- **Re-indexing.** Bumping `INDEX_RULES` re-chunks only files whose chunk refs differ.

`ask()` adds Graphify's file selection to the keyword hits and asks `llm.py` for an answer that
cites only those sources. `rag_eval.py` scores retrieval on a fixed case list. Here, keyword hit@5
is 59% and MRR is 0.441 on 46 cases. Embeddings stay off by default: on this repo's evaluation they
did not beat keyword search.

### 7.5 Answer model

`llm.py` is the only place dashboard prose comes from. It first tries `cursor-agent` in read-only
ask mode with a redacted prompt, then a local Ollama, and otherwise writes nothing.
`AGENT_SPEC_LLM` pins one of them, or `none`. Each answer records which model wrote it and why a
fallback happened.

### 7.6 Local API

`serve.py` is a stdlib `http.server` bound to 127.0.0.1 (default port 8765). Its security:

- Every request needs the `?token=` printed at start, sent back as `X-Agent-Spec-Token`.
- POST routes are an explicit allow-list.
- `Host` is checked.

It serves the SPA from `ui/dist/`, JSON read routes, Server-Sent Events (SSE) for live requests,
and guarded writes:

| Route | Purpose |
|---|---|
| `GET /api/today`, `/api/showcase`, `/api/requests`, `/api/conversations` | Landing page, impact, activity |
| `GET /api/memory`, `POST /api/memory` | Facts with evidence, consolidation state, footprint. Actions: `add`, `edit`, `forget`, `prune`, `restore`, `extend`, `undo`, `dismiss`, `consolidate`, `draft`; each one audited in `metrics/proposals.jsonl` |
| `GET /api/search`, `/api/ask` | Cited retrieval and answers (`kind=memory` restricts to facts) |
| `GET/POST /api/proposals`, `/api/automations`, `/api/risk` | The Inbox |
| `GET /api/graph*`, `/api/index`, `/api/index-health` | Graph and index health |
| `POST /api/agent/sessions` | The local Console (`cursor-agent` launch) |

## 8. The dashboard

```bash
python3 .agent-spec/bin/agent-spec-platform.py serve   # http://127.0.0.1:8765/?token=...
```

The Cursor chat stays the console. The dashboard observes and verifies: it does not re-implement
chat, diff review or job running.

| Space | Question it answers | Pages |
|---|---|---|
| **Today** (home) | What needs me, and what did the harness do? | Needs you (ranked: what blocks the agent, what is broken, what would make it smarter), pulse, savings, autopilot runs, **Learned this week** (facts added, consolidated, proved useful, retired), skills at work |
| **Impact** | What does the harness change? | Summary (tokens kept out, re-sends avoided, A/B, RAG accuracy), Coach (slow spans, top issues), Learning (recurrence before vs after a fact) |
| **Activity** | What did my agent do? | Requests (live feed, waterfall, span inspector, review), Chats, Workflow runs |
| **Ask** | Why was this built? Have we done this before? | Search the project; Run the agent |
| **Inbox** | What is waiting on me? | Risky edits, Proposals (facts, conflicts, learned rules), Automations |
| **Project** | What does the harness know? | Skills, Graphify index, **Memory**, Repos, Search index, Health, Live tests |

The **Memory** page is the face of learning:

- **Layout.** A list grouped into Expiring soon, one group per type, and Retired, beside a detail
  pane for the chosen fact.
- **Detail.** The pane shows:
  - The rule line, Why and How to apply.
  - `[[links]]` and the facts that link to this one.
  - Injections per week, hits and expiry.
  - The files the fact names.
  - Every version, with Restore.
- **Fact actions.** Edit (saves a new version), Extend and Forget.
- **Above the list:**
  - *Ask memory* answers from facts and cites them.
  - *Add fact* can draft a crux fact from a pasted note; nothing is saved until Remember.
  - The *Consolidation* card shows the last run, what is pending, and each applied change with
    Undo. It also has Run now, Dismiss, and the footprint trend (active facts, database MB).

### 8.1 Skill panels

A skill shows up on the dashboard without code:

1. **Describe it.** Add a `dashboard:` block to the skill's frontmatter. Project › Skills and the
   orchestration graph use it; icons come from `ui-src/src/features/skillMeta.ts`.

   ```yaml
   dashboard:
     category: Diagnose          # catalog group
     icon: search                # lucide icon name
     emits: [subagent, tool]     # span kinds it produces
     steps: [fetch, analyse]     # workflows: step ids in order
   ```

2. **Show a number, table or timeline.** The skill writes one JSON file to
   `.agent-spec/metrics/panels/<skill-name>/<panel>.json`. Project › Skills renders every valid file
   and lists invalid ones with the reason. `provenance` is required.

   ```json
   {"type": "kpi", "title": "Open findings", "value": 3, "unit": "findings", "hint": "since Monday", "provenance": "ai_judged"}
   {"type": "table", "title": "Slow tests", "columns": ["test", "seconds"], "rows": [["auth", 31]], "provenance": "measured"}
   {"type": "timeline", "title": "Deploys", "events": [{"ts": "2026-11-13", "label": "v2.1", "detail": "green"}], "provenance": "measured"}
   ```

3. **Type a subagent's handoff (optional).** Add `agents/handoffs/<agent-name>.json`, containing
   `{"version", "input": <JSON Schema>, "output": <JSON Schema>}`. Have the subagent answer with one
   fenced `json` block in that shape. The request inspector then shows its task and reply as typed
   fields. A reply that does not match is shown raw, with the mismatches listed.

`agent-spec-session-review` writes `last-review.json` as the worked example. A skill's prompt, or
a read of its `SKILL.md`, creates its span in Activity with no further work.

### 8.2 Developing the UI

Develop the UI in `ui-src/` with `npm run dev` (proxying the API), then `npm run build`. The build
fails if the initial gzip passes its 400 KB budget (currently about 170 KB). The built `ui/dist/` is
not tracked (H-084): `install.sh` runs `bin/agent-spec-ui-dist.py ensure`, which keeps a bundle stamped
with this checkout's `ui-src` tree, else builds it, else downloads the release asset that
`.github/workflows/release.yml` attaches to every `v*` tag.

## 9. Workflows and the SDLC pipeline

**Workflows (DEC-12).** A workflow is an `agent-spec-wf-*` skill, for example `wf-rca`,
`wf-fix-plan`, `wf-pr-review`, `wf-eval` or `wf-research` (a periodic web and GitHub scan scored
against the graph; the digest says `research due` once the last report in `.agent-spec/research/`
is `every_days` old). `/agent-spec-hub-runner` runs it step by step through
Cursor Task subagents. Code exists only for the run-directory plumbing in `agent-spec-run.py`:

```text
.agent-spec/runs/<run_id>/
  run.json            envelope (workflow, input, generation_id when launched from a chat)
  events.jsonl        append-only events
  checkpoint.json     {step_id: {status, output_sha, attempts}}, replaced atomically
  steps/<step_id>/    context.json, output.json, log.txt (capped at 64 KB)
  result.json         merged result
```

Full run directories are kept for 7 days, then compacted to `run.json` and `result.json`.

**SDLC pipeline.** `/agent-spec-sdlc` runs nine gates in order and refuses to skip one:

| Gate | Skill | Artifact |
|---|---|---|
| 0 | Requirements | `01-REQUIREMENTS.md` |
| 1 | Tech spec | `02-TECH-SPEC.md` |
| 2 | PRD | `03-PRD.md` |
| 3 | HLD | `04-HLD.md` |
| 4 | LLD | `05-LLD.md` |
| 5 | Implement | 6-gate coding pipeline |
| 6 | Review | `06-REVIEW.md` |
| 7 | Testing | `07-TEST-REPORT.md` |
| 8 | Validation | `08-VALIDATION.md` |

The artifacts live in `.agent-spec/sdlc/`. `agent-spec-gate.py` records gate state. Personas
(architect, security, QA and others) carry hard rules for the gate they serve.

## 10. Token efficiency

The rule: **never report a saving you have not measured.** Two sessions compare only if they did
the same work.

Where the leverage is, in order. Measured over Cursor transcripts, tool traffic is about 92% of a
conversation:

1. **Fewer turns.** Batch independent calls, never poll, never re-read a file to confirm an edit.
2. **Keep bulk reading out of the main context.** Use the graph before files, line ranges instead
   of whole files, and the `agent-spec-search` and `agent-spec-verify` subagents for anything broad
   or noisy. Reset at task boundaries (`/agent-spec-compact`).
3. **Cheaper writes.** A targeted edit instead of a rewrite.
4. **Capped tool output.** Under 1% of the total.
5. **Prose compression.** About 2%, last for that reason.

`/agent-spec-raw-code` is the primary tiered orchestrator covering items 1–5 (`tight` / `lite` / `normal`); `/agent-spec-raw-code-full` is its compatibility alias.

Prose is compressed last and never at the cost of content. `CURSOR.md` › Every reply lists what a reply
always says (every part of the ask, what failed or was not checked, assumptions and risks), and the word
counts of `tight` and `lite` are targets that give way to it.

Always-on context has three parts:

- **Rule.** `agent-spec.mdc`, under 3,200 B (`<= 2,400 B` target).
- **Digest.** Cap 2,600 B for facts and status, plus what the resume block uses past its 600 B;
  about 3,300 B here on 2026-12-25. Lines with nothing to act on (`graph: fresh`, `doctor: OK`, no
  pipeline) are left out.
- **Skill descriptions.** One crisp line each (`<= 80 B`).

`agent-spec-tokens.py` measures it, and also measures Cursor transcripts (track A), the harness
configuration (track B) and Claude Code JSONL (track C, `--claude`). `agent-spec-bench.py` and
`agent-spec-livetest.py` run fixed tasks with the harness on and off, against Cursor or a local
model. Their results go to Impact › Summary and Project › Live tests, each with its sample size.

## 11. Security and privacy

| Topic | Behaviour |
|---|---|
| Identity | Scripts run as the developer's OS user with full workspace access. |
| Secrets | `install.sh` never touches `.env` or credential files. `preToolUse` quarantines secret paths. `redact.py` scrubs tokens and keys before anything is stored or sent to a model. Facts must not hold secrets. |
| Hooks | Fail-open; they are guidance, not an enforcement boundary. |
| Network | The dashboard binds 127.0.0.1 and requires a token. The Ollama URL must be loopback unless `AGENT_SPEC_ALLOW_REMOTE_MODELS=1`. |
| Model calls | Only `llm.py`, only with redacted input, and `cursor-agent` only in read-only ask mode. |
| Untrusted input | Tickets, web pages and issue text can steer the agent like any chat. Investigate first, and use the security persona for reviews. |

## 12. Configuration

Environment variables. Settings that only the tests or one script's child process use are not listed.

**Models**

| Variable | Default | Effect |
|---|---|---|
| `AGENT_SPEC_LLM` | `auto` | Dashboard answer model: `auto` (cursor-agent, then Ollama), `cursor[:<model>]`, `ollama:<model>`, `none` |
| `AGENT_SPEC_CURSOR_CLI` | auto-detected | Path to `cursor-agent`; empty disables it |
| `AGENT_SPEC_OLLAMA_URL`, `AGENT_SPEC_OLLAMA_MODEL` | `http://127.0.0.1:11434`, auto | Local model |
| `AGENT_SPEC_ALLOW_REMOTE_MODELS` | unset | `1` permits a non-loopback model endpoint |
| `AGENT_SPEC_TRUST_LOCAL_MODEL` | unset | `1` lets a local model retire facts by its own judgement; by default it retires only what another fact covers |
| `AGENT_SPEC_AGENT_BACKEND` | `auto` | Agent Console backend: `auto`, `cursor` or `ollama` |
| `AGENT_SPEC_CONSOLE` | unset | `0` turns the Agent Console off; `1` prefers `cursor-agent` over the free local model |
| `AGENT_SPEC_GROQ_URL` | Groq's API | Endpoint for `groq:` models in the local agent; the key comes from `GROQ_API_KEY` |
| `AGENT_SPEC_EMBED` | unset | `ollama:<model>` turns on hybrid retrieval |

**What is read and indexed**

| Variable | Default | Effect |
|---|---|---|
| `AGENT_SPEC_INDEX_ARCHIVE` | unset | `1` indexes `docs/archive` and `docs/evidence` too |
| `AGENT_SPEC_CURSOR_STORE` | `1` | `0` stops reading Cursor's local store |
| `AGENT_SPEC_CURSOR_USER_DIR` | auto | Cursor user folder (WSL looks under `/mnt/c/Users/*`) |
| `AGENT_SPEC_CURSOR_PROJECTS_DIRS` | auto | Replaces the list of Cursor `projects` folders searched for transcripts |
| `AGENT_SPEC_CURSOR_IMPORTS` | `~/.cursor/imported` | Cursor stores copied from another machine |
| `AGENT_SPEC_TRANSCRIPT_ROOT` | auto | The one folder to read this project's transcripts from |
| `AGENT_SPEC_TRACE_IDLE_S` | `1800` | Seconds without an event before a request counts as ended |
| `AGENT_SPEC_DB` | `.agent-spec/platform/platform.db` | Database path |

**Hooks and background work**

| Variable | Default | Effect |
|---|---|---|
| `AGENT_SPEC_UPKEEP` | `1` | `0` turns off background upkeep ([§4.2](#42-background-upkeep)) |
| `AGENT_SPEC_AUTO_REGISTER` | `1` | `0` makes the skill preflight report a missing or old harness without installing it |
| `AGENT_SPEC_AUTO_CONSOLIDATE` | `1` | `0` stops the merge run that starts by itself at 70 facts |
| `AGENT_SPEC_DIGEST_RELEVANCE` | `1` | `0` stops ranking digest facts against the open task |
| `AGENT_SPEC_BUILD_TIMEOUT` | `3` | Seconds the digest waits for a graph refresh; the build continues in the background |
| `AGENT_SPEC_FIRST_TOUCH` | `1` | `0` stops adding a file's linked fact the first time a chat touches that file |
| `AGENT_SPEC_PHANTOMS` | `1` | `0` stops checking replies for names that do not exist |
| `AGENT_SPEC_READ_HARD_CAP_KB` | unset | Blocks every whole-file read of this size or more; unset, a large read gets one nudge |
| `AGENT_SPEC_TOKEN_THRESHOLD` | `80000` | Context size at which the tool hook suggests `/agent-spec-compact` |
| `AGENT_SPEC_CONTEXT_NUDGE` | `1` | `0` stops the suggestion to start a fresh chat |
| `AGENT_SPEC_CONTEXT_CHECK_S` | `300` | Seconds between context checks in one chat |
| `AGENT_SPEC_MCP_LIMIT` | `4000` | Tokens of MCP tool schemas above which the doctor warns |
| `AGENT_SPEC_HOOK_DEBUG`, `AGENT_SPEC_HOOK_RECORD` | unset | `1` logs hook decisions, or records redacted hook payloads |

**Dashboard and install**

| Variable | Default | Effect |
|---|---|---|
| `AGENT_SPEC_TOKEN` | random per start | Fixed dashboard token |
| `AGENT_SPEC_SERVE_INGEST` | `1` | `0` stops the dashboard from loading the database every minute |
| `AGENT_SPEC_HOOK_LOG_BACKFILL` | `1` | `0` stops the dashboard from filling missed events from Cursor's hook log |
| `AGENT_SPEC_UI` | `auto` | How `install.sh` gets the dashboard: `build`, `download` or `skip` |
| `AGENT_SPEC_UI_URL` | the GitHub release | Where the built dashboard is downloaded from |
| `AGENT_SPEC_DEBUG` | unset | `1` prints a traceback when `agent-spec-platform.py` fails |

Automations can be switched off one by one in `.agent-spec/automation.json`
(`{"disabled": ["learn-consolidate"]}`). Their runs are listed in Inbox › Automations.

## 13. Testing

| Command | Covers |
|---|---|
| `bash bin/agent-spec-selftest.sh` | A real install into temporary folders: hooks, digest, lean set, token audit, `check-install`, package invariants, doc refs |
| `python3 -m pytest -q tests/` | All Python tests |
| `cd ui-src && npx vitest run` | UI tests, including the provenance check (`src/test/honesty.test.tsx`) |
| `python3 bin/agent-spec-lint-refs.py` | Every path and skill name in docs and skills resolves |
| `./check-install.sh [<workspace>]` | An installed machine or workspace |
| `/agent-spec-hook-probe` | Every registered Cursor hook fires |

## 14. Script inventory

Deployed to each registered workspace (`.agent-spec/bin/`, the list in `install.sh`; any bin the
dashboard launches must be in it):

| Script | Role |
|---|---|
| `agent-spec-digest.py` | sessionStart digest |
| `agent-spec-memory.py` | Facts, hygiene, consolidation, rules |
| `agent-spec-receipt.py` | Session receipts, experiences, friction |
| `agent-spec-doctor.py` | Health checks shown in the digest |
| `agent-spec-gate.py` | SDLC gate state |
| `agent-spec-run.py` | Workflow run directories |
| `agent-spec-recall.py` | Experience recall |
| `agent-spec-thread.py` | Per-chat thread record: intent verbatim, per-turn state, digest resume block |
| `agent-spec-risk.py` | Risk gate for edits |
| `agent-spec-tokens.py`, `agent-spec-roi.py` | Token measurement and receipts ROI |
| `agent-spec-platform.py` | Dashboard: `serve`, `ingest`, `compact`, `trace` |
| `agent-spec-mcp-filter.py` | Trims MCP tool lists |
| `agent-spec-bench.py`, `agent-spec-live.py`, `agent-spec-livetest.py`, `agent-spec-ollama-agent.py` | Harness on/off benchmarks and live tests on a local model |
| `graphify-build.py`, `graphify-cli.py`, `graphify-mesh.py` | Code graph |
| `agent-spec-index` (from `agent-spec-index.sh`) | Graph rebuild entry for git hooks |

Package clone only: `install.sh`, `agent-spec-selftest.sh`,
`agent-spec-lint-refs.py`, `agent-spec-backlog.py` (`todo-plan.md` parsing with evidence-gated
status changes), `agent-spec-cursor-bench.py`, `agent-spec-ensure.py` (re-registers a
project a skill runs in when it was never registered or is out of date), `agent-spec-check-all.sh`.
