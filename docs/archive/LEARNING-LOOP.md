> **Archived 2026-12-12.** Superseded by [`docs/ARCHITECTURE.md`](../ARCHITECTURE.md); kept unchanged below as history.

# Architecture review and learning-loop execution plan

> Written 2026-12-12 after a full scan of this repository and its own dogfood `.agent-spec/`.
> Sequenced rows: **M6** in [`todo-plan.md`](../../todo-plan.md) (LL-001…LL-016). Component-level
> detail (function names, SQL, test lists) stays in
> [`learning_memory_consolidation_plan.md`](learning_memory_consolidation_plan.md); this document
> decides scope, order and the automation policy. It builds on
> [`INTELLIGENCE-PLATFORM.md`](INTELLIGENCE-PLATFORM.md) (retrieval, Ask, signals) and
> [`IMPLEMENTATION-GUIDE.md`](IMPLEMENTATION-GUIDE.md) §7 (memory layers, tiers, fact schema v2),
> and changes neither's decisions.

## 1. Verdict

The observe → understand → evaluate half of the platform works. The **learn** half is open-loop:
every store only grows, nothing measures whether a fact helped, and the one consolidation path is a
skill the developer has to remember to run. The product goal is that a developer only ever uses
`/agent-spec-raw-code-full`; everything else must run from hooks and background jobs. So the work
is not new features but closing the loop: bound every store, consolidate on a schedule without the
developer, reinforce what helps, decay what does not, and show it on the dashboard.

## 2. Measured state (this repository, 2026-12-12)

The consolidation plan's numbers came from another checkout. These are measured here.

| Store | Now | Cap / target | Problem |
|---|---|---|---|
| `.agent-spec/SESSION-SNAPSHOT.md` | 21,246 B, 3 sections | 12,000 B cap; target ≤ 4,000 B | `## Archived sections` index never leaves the file |
| `memory/snapshots/` | 43 `snapshots-through-*.md` files | ≤ 3 interim + 1 per month | No roll-up |
| `memory/facts/` | 144 files: 64 active (38,615 B), 80 superseded | `FACT_CAP = 40` active | Superseded facts never leave `facts/`; 0 with `expires:`, 0 with `addresses:` |
| `sessionStart` digest | 2,603 B | `MAX_BYTES = 2600` | Already truncating; carries 3 facts and "61 more" |
| `platform.db` | 43 MB (10,757 pages, 1,003 free) | < 15 MB | See below |
| `chunk_vectors` | 21.5 MB, 5,234 rows | one row per chunk | 1,375 rows for the retired model key `ollama:nomic-embed-text` (only `#task-prefix` is queried) |
| `chunks` by kind | doc 1,914 · code 1,213 · rule 265 · request 324 · memory 141 · review 2 | doc < code | 445 doc chunks from `memory/snapshots/`, 206 `docs/evidence/`, 205 `docs/platform-design/`, 55 `docs/archive/`, ~250 copied boilerplate |
| Legacy | `fts_docs*`, `fts_state` (0 rows); `.agent-spec/platform.db` (v1 schema, 294 KB, last written 2026-11-18) | none | Dead |
| Vector search cost | 0.17 s pure-Python dot scan over 3,859 vectors | — | Linear; fine to ~20k chunks |

## 3. Findings

| # | Finding | Risk | Fix (row) |
|---|---|---|---|
| F1 | `cmd_rotate()` keeps every archived-section pointer in the live snapshot and skips rotation at ≤ 2 sections | Snapshot never drops under its cap; every "load last session" read pays 21 KB | Split pointers into `memory/snapshots/ARCHIVE-INDEX.md`, keep 5 (LL-003) |
| F2 | Superseded/expired facts stay in `facts/`; no default expiry; `promote` writes `subject: subject: body` | Every `load_facts()`, lint, index and ingest scans 144 files; digest density low | `archive-retired`, default TTLs, prefix fix (LL-001, LL-002) |
| F3 | Retrieval indexes snapshot archives, evidence, design history and boilerplate | Ask and `agent-spec-ask` cite stale session notes over code; hallucination risk | Skip-list + live-only snapshot + active-only facts (LL-011) |
| F4 | Vectors for a retired model key are never deleted; no `VACUUM` ever runs | Half the DB is dead weight | Delete vectors whose model ≠ the configured one on ingest; compact + vacuum (LL-012) |
| F5 | `fact_injections` (663 rows) records what was injected but nothing reads it to judge a fact | No reinforcement: a useless fact rides the digest forever | Usage-based decay and reinforcement (LL-007) |
| F6 | Consolidation exists only as `/agent-spec-learn`, run by hand | Contradicts "raw-code skill only"; in practice never runs | Background consolidation job (LL-006) |
| F7 | Fact bodies are free text of any length | The digest cannot show a crisp rule line; facts read like changelogs | Fact body format: rule line + **Why** + **How to apply** (LL-005) |
| F8 | Memory page is a flat list with an inline editor | Hard to read 64 facts; no way to ask the memory a question | Master-detail page with Ask memory (LL-013, LL-014) |
| F9 | `.idea/`, `.agent-spec/SESSION-SNAPSHOT.md`, `.agent-spec/graph/*` are tracked although `.gitignore` excludes them | Every session leaves the tree dirty; dogfood state leaks into commits | Untracked in this change |
| F10 | Root holds superseded trackers (`testing_todo.md`, `dashboard_overhaul.md`) and an unreferenced report | Agents read them as current; noise for onboarding | Moved in this change |

## 4. Target: the learning loop

Modelled on how sleep consolidates memory, and on the Hermes agent's loop (create from
experience, improve during use, search past sessions), with this project's governance
(DEC-06, DEC-15): code counts and moves files; an LLM judges and writes; anything that changes
always-on context needs a human.

```mermaid
flowchart LR
  subgraph P1["P1 every sessionEnd · deterministic · 0 tokens"]
    R[rotate + archive-index split]
    A[archive expired / superseded facts]
    S[stage friction signals]
    U[score facts from fact_injections]
    F[footprint_history row]
  end
  subgraph P2["P2 consolidation · background LLM · 0 chat tokens"]
    M[merge duplicates and clusters]
    W[rewrite facts to rule/why/how]
    E[month episode summary]
    X[route: fact / rule / skill]
  end
  subgraph P3["P3 human · dashboard"]
    PR[Proposals: rules and skills]
    MEM[Memory page: undo any auto change]
  end
  P1 -->|due: 10 sessions, 7 days, cap breach, 5 candidates| P2
  P2 -->|reversible: auto-apply| MEM
  P2 -->|always-on context: propose| PR
  MEM --> D[sessionStart digest: constraints + matched gotchas]
```

### 4.1 Phases

| Phase | When | Runs as | Token cost to the developer | Does |
|---|---|---|---|---|
| P1 hygiene | every `sessionEnd` (non-trivial session) | `cursor-session-end.py` → `agent-spec-memory.py` subcommands | 0 | Rotate snapshot, split archive index, archive retired facts, roll interim snapshot files into `snapshots-YYYY-MM.md`, stage friction candidates, update fact scores, write a footprint row, bump `.consolidation-state.json` |
| P2 consolidation | due when `sessions_since ≥ 10` or `days_since ≥ 7` or active facts > `FACT_CAP` or pending candidates ≥ 5; at most once per 24 h | detached background job started by `sessionEnd`, answered by `llm.py` (cursor-agent read-only ask mode, then local Ollama; `AGENT_SPEC_LLM=none` skips) | 0 (runs outside the chat) | Input: `consolidate --json` (dup/conflict pairs, clusters with `session_count`/`step_count`, unlinked facts, staged candidates, review recurrence) + newest month of snapshots. Output: JSON actions validated by code before applying |
| P3 approval | whenever the developer opens the dashboard | Memory page and Proposals | 0 | Undo any auto-applied change; approve or reject rule and skill promotions |

If no model answers, P2 writes nothing and the digest carries one line, `memory consolidation due
(N active facts)`, once (latched) — the in-chat fallback, never a repeated nag.

### 4.2 What applies automatically

| Action | Auto-apply | Why |
|---|---|---|
| Archive expired, deprecated, superseded > 7 days | yes | Deterministic; files move to `memory/archived/`, reversible |
| Strip duplicated `subject:` prefix | yes | Deterministic |
| Merge `DUP-KEY` / `DUP-BODY` pairs into one rewritten fact | yes, via `--supersedes` | Old facts stay on disk with `status: superseded`; one click restores |
| Rewrite a fact to rule/why/how format | yes, via `--supersedes` | Same; body must keep every negation and identifier (validator checks) |
| Monthly episode summary of snapshots | yes | Raw month file is kept; summary is additive |
| Resolve a `CONFLICT` between constraints | **no** — proposal | Picks a winner between two rules |
| Promote to a rule (`agent-spec-learned.mdc`) | **no** — proposal | Changes always-on context |
| Promote to a skill | **no** — proposal | Changes what the agent can run |

Every auto action writes one row to `metrics/automation.jsonl` (`learn-consolidate`), and the
Memory page lists the last run's changes with an Undo per change.

### 4.3 Positive learning: reinforcement and decay

Code counts; the LLM never sees a score it did not earn from data.

| Signal (already recorded) | Read from | Effect on the fact |
|---|---|---|
| Injected and the request touched a matching working-set path | `fact_injections` × `traces` | `hits += 1`; on 3 hits, `confidence` up one level and `expires` extended 90 days |
| Linked `addresses:` category recurred less after the fact than before | `observe.py` recurrence (Learning view) | Marked `effective`; never decayed |
| Linked category recurred as often or more | same | Flagged `ineffective` → P2 rewrite candidate |
| Not injected-and-matched for 60 days, not a `constraint` | `fact_injections` | `expires` set to today + 14 (shows in Expiring soon) |
| Developer corrected the agent on the same topic | `staged-candidates.jsonl` (`CORRECTION_RE`) | New candidate; P2 merges it into the existing fact |

The digest ranks: active constraints → facts with hits on the current working set → effective
gotchas. Everything else is reachable by `agent-spec-memory.py search` and Ask, not injected.

### 4.4 The crux format

Every fact P2 writes or rewrites uses the format Claude Code's own memory uses, because it makes
the injected line self-sufficient and the detail available on demand. Illustrative example (the
values are placeholders, not measurements):

```markdown
---
id: 20261212-graph-before-read-1a2b3c
type: gotcha
subject: graph before reading files
created: 2026-12-12
expires: 2027-04-11
addresses: whole_file_read
confidence: HIGH
hits: 4
---
Query the graph (`graphify-cli.py context --task`) before reading any file over 300 lines.

**Why:** <the measured reason: the review category this addresses and how often it recurred>.

**How to apply:** `context --task "<task>"`, then a ranged Read of the lines it names.
```

- The digest injects only the first line (≤ 160 chars). Body ≤ 400 B, enforced by `lint`.
- `[[other-fact-id]]` links render as links on the Memory page.

### 4.5 Session memory: one live section, linked to the code graph

Decided 2026-12-12.

- **One live snapshot section.** Every reader of `SESSION-SNAPSHOT.md` takes only the newest
  section: the digest's resume lines, `promote`, `handoff`, and the agent instruction "only the
  newest `## ` section". A second section was 3,381 B that nothing read. `SNAPSHOT_KEEP = 1`, and
  `rotate` fires on section count as well as size. This repo: 8,184 → 4,504 B (3,734 B section +
  5 index lines).
- **No separate graph store for memory.** A graph database (or a second graph file) would duplicate
  what the platform already has: the Graphify code graph (files, symbols, imports) and the SQLite
  chunk index. What is missing is the **edges from memory to code**. LL-018 adds them as derived
  rows, rebuilt from files like every table (DEC-04):

  | Edge | From → to | Source (deterministic) |
  |---|---|---|
  | `touched` | snapshot section → file | files the session's traces edited or read (`spans`); not built yet: a section must first record its conversation id at `handoff` |
  | `mentions` | section or fact → file | backticked repo paths in the text, checked against the graph |
  | `source` | fact → file | `source: path:line` |
  | `derived` | fact → section | `source: SESSION-SNAPSHOT <heading>` |
  | `addresses` | fact → review category | `addresses:` |

  With those edges the digest selects by the files in play instead of by recency: open items from
  any archived section and facts whose files are in `working_set()` surface first; unrelated
  history stays out of the prompt. LL-007 counts a "hit" only through these edges, so LL-018 comes
  first. The Memory page shows related files and sessions in the detail pane, and the existing
  knowledge-graph view can draw memory nodes beside the code they touch.

### 4.6 Token guardrails

| Surface | Today | Budget |
|---|---|---|
| `sessionStart` digest | 2,603 B | ≤ 1,600 B, cap 1,800 |
| Facts in digest | 3 long | 6–8 single lines |
| Live snapshot | 21,246 B | ≤ 4,000 B |
| Always-on rules | `agent-spec.mdc` | unchanged; a promoted rule must retire at least its own size in facts |
| P2 job | — | runs outside chat; prompt ≤ 12 KB; skipped when no model |

## 5. Dashboard: Memory as the face of learning

The Memory page (`ui-src/src/pages/Knowledge.tsx`, route `/project/memory`) already has add,
edit, forget and prune through `POST /api/memory`. It needs the reading experience and the
learning evidence.

| Change | Detail | Backed by |
|---|---|---|
| Master-detail layout | Left: searchable list grouped Constraints · Gotchas · Decisions · References · Expiring soon · Retired. Right: subject as title, file path, created/expires, rendered markdown body, `[[links]]` clickable, Edit / Forget / Extend / Pin | `GET /api/memory` (add `hits`, `confidence`, `addresses`, `last_injected`) |
| History | Supersedes chain under the body; Restore on any older version | `supersedes` links, `memory/archived/` |
| Evidence | Injections over time (sparkline), hits, linked category recurrence before/after | `fact_injections`, `observe.py` |
| Ask memory | Question box above the list; answers cite facts and snapshot sections | `POST /api/ask` with `kind ∈ {memory}` and snapshot sources; existing `llm.py` labelling |
| Remember from text | Paste a sentence; the model drafts a fact in crux format; developer saves | `llm.py` + existing `action: add` |
| Consolidation card | Last run, sessions since, next due, pending candidates, last run's changes with Undo, Run now, Dismiss | `.consolidation-state.json`, `automation.jsonl` |
| Footprint trend | Snapshot bytes, active facts, DB size, doc chunks over time | `footprint_history` (schema v6) |
| Timeline tab | Snapshot sections and month episodes as a timeline; click opens the section | `memory/snapshots/` |
| Today page | "Learned this week": facts added, merged, retired, reinforced | `automation.jsonl` |

## 6. Postgres with pgvector

**Decision:** no. **Tradeoff:** pgvector would give ANN indexes and concurrent writers, at the cost
of a server dependency the constitution forbids (rule 2.1, stdlib only), a second store to back up,
and source-derived text leaving the single-file, rebuildable DB (DEC-04). At 3,859 chunks the
pure-Python scan takes 0.17 s; linear growth reaches ~1 s near 20k chunks.
**Recommendation:** fix the waste first (LL-012): delete dead-model vectors, stop embedding
skipped paths, store float16 instead of float32 (halves 16 MB; dot product still stdlib via
`array`/`struct`), and vacuum. Revisit only when a project passes 20k chunks: first the optional
`sqlite-vec` loadable extension (same file, no server), and Postgres only for a shared team memory
server, which is a "Later" row, not this milestone.

## 7. Cleanup

Done in this change:

| Item | Action |
|---|---|
| `.idea/*`, `.agent-spec/SESSION-SNAPSHOT.md`, `.agent-spec/graph/*` | `git rm --cached` (ignored by `.gitignore`; local copies kept) |
| `testing_todo.md`, `CURSOR-BENCHMARK-REPORT.md` | moved to `docs/archive/` (folded into `todo-plan.md` on 2026-11-16 / unreferenced) |
| `dashboard_overhaul.md` | moved to `docs/archive/`; links updated |
| `nohup.out`, `.agent-spec/platform.db` (v1) | deleted (untracked, empty / dead) |
| `learning_memory_consolidation_plan.md` | macOS absolute links rewritten to repo-relative |
| `bin/agent-spec-lint-refs.py` | build-plan docs skipped like `IMPLEMENTATION-GUIDE.md` (selftest's 0-dangling check was red with 15 since 587f1b5) |
| Local `platform.db` (derived, not tracked) | 1,375 retired-model vectors deleted and vacuumed: 44,060,672 → 33,492,992 B. LL-012 makes this automatic |

Left for rows: `fts_docs`/`fts_state` (LL-012, via migration), copied boilerplate in registered
projects (LL-010), retired-model vectors (LL-012).

## 8. Execution order

Rows live in `todo-plan.md` M6. Order is by dependency, then regression risk.

| Wave | Rows | Exit |
|---|---|---|
| 1 Bound the stores | LL-001 archive-retired + default TTL · LL-002 promote prefix fix · LL-003 snapshot index split · LL-004 snapshot month roll-up | Snapshot ≤ 4 KB, ≤ 40 active facts, 0 superseded in `facts/`, all from `sessionEnd` |
| 2 Close the loop | LL-018 memory-to-code links · LL-005 crux format + lint · LL-006 background P2 job · LL-007 reinforcement and decay · LL-008 friction staging + trivial-session filter · LL-009 rule/skill router + `kind: rule` apply | One P2 run on this repo with no chat involvement; Proposals shows rule/skill drafts |
| 3 Lean context | LL-010 install stops copying boilerplate (+ identical-copy removal) · LL-011 retrieval skip-list · LL-012 schema v6, vector cleanup, compaction | Digest ≤ 1,600 B; doc chunks < code chunks; DB < 15 MB; Ask regression test green |
| 4 Face | LL-013 Memory master-detail · LL-014 Ask memory + Remember from text · LL-015 Consolidation card + footprint trend + Undo · LL-016 Today "Learned this week" | Vitest + build green; live check on this repo |
| 5 One reference | LL-017 fold the architecture, platform, dashboard, token and learning docs into one `docs/ARCHITECTURE.md` | One architecture doc plus `QUICKSTART.md`; this file and the consolidation plan archived |

Waves 1 and 3 touch disjoint files (`agent-spec-memory.py`, hooks vs `retrieval.py`, `install.sh`,
`ingest.py`) and can run in parallel sessions. Wave 2 needs wave 1. Wave 4 needs the API fields
from waves 1–2.

## 9. Other improvements found

| Area | Finding | Suggestion |
|---|---|---|
| Docs | 178 tracked files under `docs/`, 142 of them evidence | Keep in git, exclude from the index (LL-011); index `docs/evidence/` only on `AGENT_SPEC_INDEX_ARCHIVE=1` |
| Docs | `IMPLEMENTATION-GUIDE.md` (74 KB), `HLD.md` (34 KB), `INTELLIGENCE-PLATFORM.md`, `DASHBOARD.md` and three token docs overlap | LL-017: one `docs/ARCHITECTURE.md` once M6 ships |
| Digest | Truncation is a byte cut with `[truncated]` | Budget per section so the tool pointer line is never cut |
| Hooks | `sessionEnd` runs rotate and retain as separate subprocesses with separate timeouts | One `agent-spec-memory.py hygiene` entry point (P1) with one timeout and one automation row |
| Tests | 108 test files; no test asserts a store stays bounded over many sessions | Add a soak test: 50 simulated sessions, assert every cap in §4.5 |
