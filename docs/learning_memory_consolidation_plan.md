# Implementation Plan: Learning, Self-Improvement, Memory & Snapshot Consolidation, and Context/DB Reduction

## Goal Description

Today, `agent-spec` automatically saves session snapshots (`stop` / `sessionEnd` hooks) and extracts facts, experiences, traces, and retrieval chunks into `../.agent-spec` markdown files and `.agent-spec/platform/platform.db` (SQLite). Auditing the live workspace reveals four compounding problems that inflate token usage, dilute retrieval accuracy, and stall self-learning:

1. **Snapshots never actually shrink:** `../.agent-spec/SESSION-SNAPSHOT.md` is **18,917 B** (above its 12,000 B cap) even with only 2 live sections (3,419 B), because `cmd_rotate()` leaves all historical `## Archived sections` lines (**15,498 B / 97 lines**) inside `SESSION-SNAPSHOT.md` forever and skips rotation once `len(sections) <= 2`. Meanwhile, `.agent-spec/memory/snapshots/` accumulates `snapshots-through-*.md` files (currently 5 files) with no periodic roll-up.
2. **Memory bloat, duplicate prefixes, and unlinked learning:** `../.agent-spec/memory/facts` has **44 files (42 active > `FACT_CAP = 40`)**, **0** with `expires:`, **0** with `addresses:` (leaving the dashboard Learning recurrence chart empty), and 20+ obsolete Phase 1/2 changelog notes. `cmd_promote()` also duplicates the extracted subject inside the body (`subject: subject: body`), so `DIGEST_BYTES = 1200` fits only **3 verbose changelog facts** and hides constraints/gotchas.
3. **`../.agent-spec` markdown bloat & SQLite (`platform.db` = 19.1 MB) pollution:**
   - `../install.sh` copies ~30 static framework `.md` files (`personas/`, `rules/`, `coding-standards/`, `anti-hallucination/`, `memory/`, `pipeline/`, `templates/`) into every registered project's `.agent-spec/` directory.
   - `retrieval.py` indexes all of those plus `evidence` (143 files) and `docs/archive/` into `chunks` / `chunks_fts`: **`doc` has 1,482 chunks (47% of the entire index — more than `code`'s 1,229 chunks!)**, diluting `agent-spec-ask` and dashboard Ask accuracy and increasing hallucination risk.
   - `platform.db` also carries legacy empty `fts_docs`/`fts_state` tables, 304 unpruned `graph_stats` rows, trivial 1-turn chats (`"ping"`, `"what is 2+2?"`) in `experiences`, and `ingest.compact()` is never invoked by `ingest all`.
4. **Blind prompt & learning injection:** `sessionStart` injects up to 2,600 B (`2,279 B` currently) unconditionally — carrying rules text that duplicates `../CURSOR.md` (`agent-spec.mdc`), verbose changelog facts ranked by recent git paths rather than task constraints/gotchas, and zero closed-loop triggers for periodic memory/snapshot consolidation.

This plan delivers:
- **Two-tier automated snapshot roll-up** keeping `SESSION-SNAPSHOT.md` compact (~3–4 KB) and rolling older `snapshots-through-*.md` files into monthly summaries.
- **Deterministic + AI-judged memory consolidation** fixing `promote` subject duplication, applying TTLs/expiry, cleaning stale facts, and linking facts to review categories (`addresses:`).
- **`../.agent-spec` & SQLite (`platform.db`) footprint reduction** — keeping user-owned `../AGENTS.md` and non-`agent-spec` skills untouched while stopping `agent-spec` from duplicating static boilerplate `.md` files into target projects, filtering noise out of `chunks_fts`, dropping dead SQLite tables, and enabling automated DB compaction.
- **Selective, high-signal prompt injection & hook-staged self-improvement** — keeping the `sessionStart` digest crisp (constraints/gotchas first, no rule duplication), filtering trivial sessions from `experience.jsonl`, staging richer deterministic friction signals, and triggering `/agent-spec-learn consolidate` at periodic boundaries with human-in-the-loop approval in **Project › Proposals**.
- **Learning classification router (fact → rule / skill / fact+TTL)** — the "gets smarter over time" loop: consolidated learnings are routed by kind, not just merged. A recurring high-confidence fact cluster becomes a proposed **rule** addition (`agent-spec-learned.mdc`); a multi-step procedural pattern becomes a **skill candidate** (`.agent-spec/skill-proposals/<slug>.md`); a one-off constraint stays a **fact with TTL**. Promotions are human-approved via Proposals, and the source facts are retired on promotion so nothing is injected twice.
- **Dashboard consolidation view** — Memory page ([Knowledge.tsx](file:///Users/pawan.yadav/development/algosec-agent-spec/ui-src/src/pages/Knowledge.tsx)) gains a Consolidation card (last run, sessions since, pending candidates, expiring-soon facts) plus a footprint trend backed by a new `footprint_history` table (snapshot bytes, active facts, DB size, `doc` chunk count).

```mermaid
flowchart LR
  subgraph Hooks["Hooks (Zero LLM Cost)"]
    SS["sessionStart\n(agent-spec-digest.py)"]
    SE["sessionEnd / stop\n(cursor-session-end.py)"]
  end

  subgraph Snapshots["Two-Tier Snapshot Roll-up"]
    Live["SESSION-SNAPSHOT.md\n(<= 2 live + <= 5 pointers)"]
    ArchIdx["memory/snapshots/ARCHIVE-INDEX.md"]
    Monthly["memory/snapshots/snapshots-YYYY-MM.md"]
  end

  subgraph Memory["Consolidated Memory & Learning"]
    Facts["memory/facts/*.md\n(TTL, active-only, addresses:)"]
    Staged["memory/staged-candidates.jsonl\n(corrections + tool/path friction)"]
    Prop["memory/proposed/\n(Project > Proposals inbox)"]
  end

  subgraph DB["Lean SQLite (platform.db)"]
    Chunks["chunks_fts\n(code + active facts + core docs only)"]
    Traces["requests/spans/experiences\n(compacted >7d, no trivial 1-turn pings)"]
  end

  SE -->|rotate + prune-expired + rollup| Live
  Live -->|older pointers| ArchIdx
  Live -->|interim snapshots >14d / >3 files| Monthly
  SE -->|stage friction & trigger every N sessions| Staged
  Staged -->|/agent-spec-learn consolidate| Prop
  Prop -->|human approve| Facts
  Facts -->|constraints + active gotchas first| SS
  Facts -->|active only| Chunks
```

---

## User Review Required

> [!IMPORTANT]
> **No edits to user-owned `../AGENTS.md` or external skills:** Per your feedback, `../AGENTS.md` and user/external skills are left untouched. Reductions focus strictly on what `agent-spec` creates and injects: `.agent-spec/*.md` artifacts, `memory/facts/`, `memory/snapshots/`, `.cursor/rules/agent-spec*.mdc`, `agent-spec-digest.py`, and SQLite (`platform.db`).

> [!IMPORTANT]
> **One-time cleanup of the existing 42 active facts & 18.9 KB snapshot in this repo:** Executing this plan will run the new deterministic rotation/archive-index split on `../.agent-spec/SESSION-SNAPSHOT.md`, roll up older `.agent-spec/memory/snapshots/snapshots-through-*.md` files, and run a guided consolidation pass (via `/agent-spec-learn consolidate` / Proposals) on the 42 active facts (many of which are Oct/Nov Phase 1–2 status logs) so the live repository immediately benefits from the smaller digest and cleaner SQLite index.

> [!WARNING]
> **SQLite schema v5 migration (`schema_v5_consolidation.sql`):** Drops the unused legacy v1 `fts_docs` and `fts_state` tables (currently 0 rows). Because `platform.db` is derived data (DEC-04), existing databases migrate cleanly via `db.migrate()`, or can be rebuilt at any time with `agent-spec-platform.py ingest --rebuild`.

---

## Proposed Changes

### Component 1: Two-Tier Snapshot Reduction & Periodic Roll-Up

Resolves why `SESSION-SNAPSHOT.md` stays at 18.9 KB (`82%` stale index) and prevents unbounded growth of `snapshots-through-*.md` files.

#### [MODIFY] [agent-spec-memory.py](file:///Users/pawan.yadav/development/algosec-agent-spec/bin/agent-spec-memory.py)
- **`cmd_rotate()` + `ARCHIVE_INDEX` (`memory/snapshots/ARCHIVE-INDEX.md`):**
  - Keep at most `SNAPSHOT_INDEX_KEEP = 5` recent bullets in `SESSION-SNAPSHOT.md` under `## Archived sections`, plus a single pointer line to `.agent-spec/memory/snapshots/ARCHIVE-INDEX.md`.
  - Move all older `## Archived sections` lines into `ARCHIVE-INDEX.md` (append/dedup), and allow `cmd_rotate()` to run even when `len(sections) <= SNAPSHOT_KEEP` if the index itself pushes `SESSION-SNAPSHOT.md` over `SNAPSHOT_BYTES` (12,000 B).
- **New subcommand `consolidate-snapshots` (`--keep-recent 3 --older-than-days 14 [--dry-run]`):**
  - Groups interim `.agent-spec/memory/snapshots/snapshots-through-*.md` files older than `older_than_days` (keeping the newest `keep_recent` files untouched) by `YYYY-MM` month into `.agent-spec/memory/snapshots/snapshots-YYYY-MM.md`, deduplicating headings and removing the superseded interim files after atomic write.
  - Updates `ARCHIVE-INDEX.md` pointers to reference the monthly roll-up file.
- *(Note on `HANDOFF.md`: `cmd_handoff()` already deletes `.agent-spec/HANDOFF.md` immediately after inserting its section into `SESSION-SNAPSHOT.md`, verified in `tests/test_memory.py:420`, so no separate `HANDOFF.md` archival is needed.)*
- **Fix `cmd_promote` / `_promote_items()` duplicate prefix bug & default expiry:**
  - When `lead` matches a leading `subject:` or `subject — ` prefix, strip the matched prefix + separator from `body` (when the remainder is ≥ 10 chars) instead of storing `subject: subject: body`.
  - Add `--expires-days` (default `90` for `reference`, `120` for `decision`/`gotcha`, `None` for `constraint`) on `promote` and `handoff` so session-level decisions naturally age out unless refreshed or marked `constraint`. 90 days is too aggressive for architecture decisions, which stay relevant across a quarter.

```python
# Proposed fix in bin/agent-spec-memory.py (_promote_items)
lead = re.match(r"^([^.:;—]{3,60}?)(?:[:;]| — )\s+", text)
if lead and len(text) - lead.end() >= 10:
    subject = lead.group(1).strip()
    body_text = text[lead.end():].strip()
else:
    subject = " ".join(text.split()[:6])
    body_text = text
```

#### [MODIFY] [SKILL.md](file:///Users/pawan.yadav/development/algosec-agent-spec/skills/agent-spec-snapshot/SKILL.md)
- Instruct the agent to avoid promoting raw `### Done` changelog bullets as permanent facts; promote only durable `constraint`/`gotcha`/`decision` bullets (or omit `--promote` when the work is ordinary feature history).

---

### Component 2: Memory Consolidation, TTL Expiry & Fact Hygiene

Shrinks active memory from 44 bloated facts to crisp, non-overlapping, category-linked facts.

#### [MODIFY] [agent-spec-memory.py](file:///Users/pawan.yadav/development/algosec-agent-spec/bin/agent-spec-memory.py)
- **New subcommand `archive-retired` (called by `prune` / `sessionEnd`):**
  - Moves facts whose `fact_status(f)` is `expired`, `superseded`, or `deprecated` (older than a 7-day grace period for `superseded` audit visibility) from `../.agent-spec/memory/facts` into `.agent-spec/memory/archived/` (mirroring `forgotten/`), and rewrites `INDEX.md`.
  - Reduces file stats, `load_facts()` scan cost, and prevents retired facts from entering `platform.db` `chunks_fts`.
- **Update `cmd_prune()`:**
  - Lower default `--older-than` from `180` to `90` days for non-`constraint` facts (preserving `constraint` facts indefinitely, and honoring explicit `expires:` dates immediately), and move pruned facts to `memory/archived/` instead of silent deletion (reversible).
- **New subcommand `consolidate` (`--json` / `--apply`):**
  - Deterministic hygiene pass (allowed under DEC-15 *exact computation / plumbing*):
    1. Archives `expired` and old `superseded` facts to `memory/archived/`.
    2. Strips duplicate `subject:` prefixes on existing facts only via safe supersede/rewrite or reports them as `DUP-PREFIX` candidates.
    3. Surfaces `lint_facts()` findings (`DUP-KEY`, `DUP-BODY`, `CONFLICT`) + facts missing `addresses:` + clusters of > 3 facts sharing ≥ 2 topic words as structured JSON consolidation candidates for `/agent-spec-learn consolidate`.
- **Update `cmd_digest()` & `rank_for_digest()`:**
  - Cap each digest fact line at `160` chars (matching `INJECTION_LINE_MAX`), deduplicate `subject: body` if body already starts with `subject`, and score:
    1. Active `constraint`s first (always relevant guardrails).
    2. Active `gotcha`s / `decision`s that hit ≥ 1 `working_set()` keyword (or carry `addresses:` linked to recent review findings).
    3. Omit stale unhit `reference`/`decision` changelogs from `sessionStart` when `working_set()` has 0 hits — leave them for on-demand `agent-spec-memory.py search`.
  - Reduce `DIGEST_BYTES` from `1200` to `900` while raising **density** from 3 verbose facts to **6–8 crisp high-signal facts**.

#### [MODIFY] [memory_view.py](file:///Users/pawan.yadav/development/algosec-agent-spec/bin/aspec_platform/memory_view.py)
- Add `consolidate` preview/apply support (or `archive_expired` count in `overview()`) so the dashboard Memory page displays expired/retired counts cleanly alongside active facts.
- Add an **expiring-soon bucket** (`expires` within 14 days) to `overview()` so nothing silently ages out — the Memory page and the consolidation card both surface it.

---

### Component 3: `../.agent-spec` Markdown & SQLite (`platform.db`) Reduction

Directly targets the bloat found in registered `../.agent-spec` folders and the 19.1 MB SQLite DB (`3,170` chunks, `1,482` `doc` chunks).

#### [MODIFY] [install.sh](file:///Users/pawan.yadav/development/algosec-agent-spec/install.sh)
- Stop copying ~30 static framework reference `.md` files (`../personas`, `pipeline/`, `rules/`, `coding-standards/`, `anti-hallucination/`, `templates/`) into every registered project's `.agent-spec/` by default when `~/.cursor/skills/.agent-spec-root` is available (add `--copy-framework-docs` opt-in if an offline/standalone repo explicitly wants local copies, and keep `CONSTITUTION.md`, `SESSION-SNAPSHOT.md`, `TECH-DEBT-REGISTER.md`, `memory/`, `graph/`, `bin/`, `sdlc/`).
- Check `skills/agent-spec-{persona,review,testing,implement,self-review,lld}/SKILL.md` and `../CURSOR-WORKFLOW.md` so persona/coding-standard lookups resolve `<ws>/.agent-spec/...` first and fall back cleanly to `$(cat ~/.cursor/skills/.agent-spec-root)/...`. (Verified `doctor`, `ensure`, and `selftest` do not require those copied folders.)
- **Migration for already-registered projects:** on the next `./install.sh --project-only`, remove previously copied boilerplate `.md` files **only when byte-identical to the source** (unmodified copies); locally edited copies are left in place and reported. Without this, existing projects keep the bloat the plan removes for new ones.

#### [MODIFY] [retrieval.py](file:///Users/pawan.yadav/development/algosec-agent-spec/bin/aspec_platform/retrieval.py)
- **Tighten `AGENT_SPEC_SKIP` & `classify()` to stop noise from flooding `chunks_fts`:**
  - Skip `../.agent-spec` derived/archive/boilerplate paths from RAG indexing:
    `("platform/", "metrics/", "bin/", "graph/", "cache/", "memory/snapshots/", "memory/forgotten/", "memory/archived/", "memory/proposed/", "memory/INDEX.md", "memory/CONTEXT-BUDGET.md", "memory/RAG-SPEC.md", "memory/README.md", "personas/", "rules/", "coding-standards/", "anti-hallucination/", "templates/", "pipeline/")`.
  - **Keep `PROJECT-INDEX.md` indexed.** It is the onboarding summary `agent-spec-ask` relies on for "what does this project do" questions; excluding it trades a handful of chunks for a real accuracy regression. Add a regression test proving Ask still answers project-overview questions after the skip-list lands.
  - Index only **active** fact files in `../.agent-spec/memory/facts` (skip files with `status: superseded|expired|deprecated` or past `expires:` date).
  - For `SESSION-SNAPSHOT.md`, index only the live sections (`_split_snapshot()[1]`) and strip the `## Archived sections` index block so stale session history never crowds out current code/decisions.
  - Exclude `evidence` and `docs/archive/` from default `doc` indexing (or gate behind `AGENT_SPEC_INDEX_ARCHIVE=1`) — immediately eliminating **~261 stale evidence/archive chunks** and **~275 `.agent-spec/` boilerplate chunks** (cutting `doc` chunks by > 50% in this repo and ~80%+ in registered app repos!).

#### [NEW] [schema_v5_consolidation.sql](file:///Users/pawan.yadav/development/algosec-agent-spec/bin/aspec_platform/schema_v5_consolidation.sql)
- Drop dead v1 FTS tables that currently sit unused in `platform.db`, and add `footprint_history` so the Memory Footprint trend chart has real measured series (neither `graph_stats` nor `automation.jsonl` currently stores snapshot bytes, active facts, DB bytes, or `doc` chunks):
  ```sql
  DROP TABLE IF EXISTS fts_docs;
  DROP TABLE IF EXISTS fts_state;

  CREATE TABLE IF NOT EXISTS footprint_history (
      ts             TEXT PRIMARY KEY,
      snapshot_bytes INTEGER NOT NULL DEFAULT 0,
      active_facts   INTEGER NOT NULL DEFAULT 0,
      db_bytes       INTEGER NOT NULL DEFAULT 0,
      doc_chunks     INTEGER NOT NULL DEFAULT 0,
      total_chunks   INTEGER NOT NULL DEFAULT 0
  );
  ```

#### [MODIFY] [db.py](file:///Users/pawan.yadav/development/algosec-agent-spec/bin/aspec_platform/db.py)
- Append `"schema_v5_consolidation.sql"` to `MIGRATIONS` (bumping `SCHEMA_VERSION` from `4` to `5`).

#### [MODIFY] [ingest.py](file:///Users/pawan.yadav/development/algosec-agent-spec/bin/aspec_platform/ingest.py) & [retention.py](file:///Users/pawan.yadav/development/algosec-agent-spec/bin/aspec_platform/retention.py)
- **Filter `ingest_experiences()` & `ingest_memory()`:**
  - Skip trivial 1-turn/zero-tool session rows in `ingest_experiences()` (and prune rows marked `deprecated` or trivial from `experiences`).
  - Only store active or recently superseded facts; drop `fact_injections` rows for non-existent `request_id`s.
- **Add SQLite compaction & retention (`ingest.compact()` + `graph_stats` cap + `VACUUM`):**
  - Trim `graph_stats` in SQLite to newest `200` rows (matching `retention.py` caps), and append a `footprint_history` row (at most 1 per hour / per rebuild) recording live `SESSION-SNAPSHOT.md` bytes, active facts, `platform.db` size, and `doc`/total chunks.
  - Run `compact(conn, days=14)` automatically as part of `retention.apply()` (or a new `db-compact` step on `sessionEnd` when `platform.db` > `10 MB` and at most once per 24h), followed by `PRAGMA wal_checkpoint(TRUNCATE)` and conditional `VACUUM` when free pages exceed 25%.

---

### Component 4: Selective Prompt & Digest Injection (Accuracy Over Blind Volume)

Stops repeating rules across `../CURSOR.md` and `agent-spec-digest.py`, trims static token overhead, and ensures only relevant facts/learnings enter context.

#### [MODIFY] [agent-spec-digest.py](file:///Users/pawan.yadav/development/algosec-agent-spec/bin/agent-spec-digest.py)
- **Remove redundant instructions already present in `../.cursor/rules/agent-spec.mdc`:**
  - Replace the two verbose trailing paragraphs (~400 B) with a single 1-line tool pointer:
    `Search: graphify-cli.py context|search|callers|query; memory: agent-spec-memory.py search <words>`.
- **Cap `MAX_BYTES` from `2600` to `1800`** (saving ~200+ tokens per session start while keeping more room for high-signal constraints).
- **Smart `resume_lines()`:**
  - Only emit `open:` and `load:` lines when the latest snapshot has non-empty `### Open` items (avoiding re-injecting already-completed work).
- **Consolidated learning/hygiene line:**
  - `staged_learning_line()` surfaces either `N pending learning candidates` or `memory consolidation due (X active facts / Y stale snapshots)` as a single compact line, never stacking multiple prompts.

#### [MODIFY] [CURSOR.md](file:///Users/pawan.yadav/development/algosec-agent-spec/CURSOR.md) & [CURSOR-WORKFLOW.md](file:///Users/pawan.yadav/development/algosec-agent-spec/CURSOR-WORKFLOW.md)
- Audit and trim duplicate sentences between `../CURSOR.md` (`alwaysApply: true`), `CURSOR-WORKFLOW.md`, and `agent-spec-digest.py` so `CURSOR.md` stays ≤ 1,800 B (~450 tokens) without dropping any Hard Stops or tier routing rules.
- Update the Session End instruction in `../CURSOR-WORKFLOW.md` to reference `/agent-spec-learn consolidate` when the digest flags consolidation due.

---

### Component 5: Self-Improvement & Closed-Loop Learning Pipeline

Connects deterministic signal collection in hooks to periodic AI consolidation and human approval in Proposals.

#### [MODIFY] [agent-spec-receipt.py](file:///Users/pawan.yadav/development/algosec-agent-spec/bin/agent-spec-receipt.py)
- **Filter trivial chats out of `experience.jsonl`:**
  - In `build_experience()` / `cursor-session-end.py`: do not append 1-turn, 0-tool-call chats (`prompts <= 1 and tool_calls_total == 0`, e.g., `"ping"`, `"what is 2+2?"`) to `experience.jsonl`.
- **Richer zero-LLM signal staging (`stage_candidates()`):**
  - In addition to `CORRECTION_RE` user queries, inspect the session's `events.jsonl` / `signals` (without LLM calls) to stage deduplicated friction candidates with a suggested `addresses` category:
    - `whole_file_reads >= 2` without graph query → candidate (`addresses: whole_file_read`)
    - repeated identical `postToolUseFailure` (`>= 2`) → candidate (`addresses: failed_tool_retry`)
    - `missing_path` tool failures (`>= 2`) → candidate (`addresses: hallucination_risk` / `gotcha`)
  - Cap `staged-candidates.jsonl` at `15` pending rows (evicting oldest pending if full) so it never grows unbounded.

#### [MODIFY] [cursor-session-end.py](file:///Users/pawan.yadav/development/algosec-agent-spec/hooks/cursor-session-end.py) & [automations.py](file:///Users/pawan.yadav/development/algosec-agent-spec/bin/aspec_platform/automations.py)
- **Automated deterministic hygiene at `sessionEnd`:**
  - Run `agent-spec-memory.py prune --apply-expired` (archives expired/old superseded facts) and `agent-spec-memory.py consolidate-snapshots` (rolls up old `snapshots-through-*.md` files), logged as `memory-hygiene` and `snapshot-consolidate` in `automations.py` `REGISTRY`.
- **Periodic AI consolidation trigger (`learn-consolidate`):**
  - Maintain `.agent-spec/memory/.consolidation-state.json` (`sessions_since`, `last_consolidated_at`, `flag_shown`).
  - Increment `sessions_since` on `sessionEnd` (for non-trivial sessions). When `sessions_since >= 10` OR `days_since >= 7` (time backstop so heavy single-session weeks still consolidate) OR `active_facts > FACT_CAP` OR `pending_candidates >= 5`:
    - Surface a flag consumed by `sessionStart` digest (and optionally a one-shot `stop` nudge if `automation_enabled(project, "learn-consolidate")`, with `learn-consolidate` opt-in/debounced so it never loops or interrupts short chats).
    - Show the flag **once** (`flag_shown` latch) until the user runs consolidation or dismisses it — no repeated nagging every session. Dismissal path: `agent-spec-memory.py consolidate --dismiss` (resets `sessions_since` and `flag_shown`) or a Dismiss button on the dashboard Consolidation card calling the same code.

#### [MODIFY] [SKILL.md](file:///Users/pawan.yadav/development/algosec-agent-spec/skills/agent-spec-learn/SKILL.md)
- Add **`consolidate`** mode (`/agent-spec-learn consolidate`):
  1. Run `agent-spec-memory.py consolidate --json` to get `DUP-KEY`/`DUP-BODY`/`CONFLICT` pairs, unlinked facts (`addresses:` missing), over-cap clusters, and old snapshot summaries.
  2. Review `staged-candidates.jsonl` + recent `metrics/reviews/*.json` + unlinked facts.
  3. **Route each consolidated learning by kind (the classification router):**
     - **Rule candidate** — a constraint/gotcha cluster observed across ≥ 3 sessions with consistent wording → propose a ≤ 2-line rule entry in `.agent-spec/memory/proposed-rules/<id>.json` (which targets `.cursor/rules/agent-spec-learned.mdc`, leaving user rules untouched) carrying `retire_facts: [...]`.
     - **Skill candidate** — a repeated multi-step procedure (≥ 3 ordered steps, seen ≥ 2 sessions) → draft `.agent-spec/skill-proposals/<slug>.md` using the existing `kind: "skill"` contract (`proposals.py` validates with `agent-spec-run.py` and installs to `skills/agent-spec-wf-<slug>/SKILL.md` on approve, keeping `../tests/test_proposals.py` intact).
     - **Fact with TTL** — everything else: keep as a memory fact via the existing `propose` flow (`kind: "fact"`).
     - **Router scoring is deterministic, kind choice is LLM:** `consolidate --json` attaches `session_count` and `step_count` per cluster (counted from `experiences`/`spans`, no LLM). The skill makes the final rule/skill/fact call from those scores; unit tests cover the scoring only.
     - **Rule proposal apply path:** approving `kind: "rule"` in [proposals.py](file:///Users/pawan.yadav/development/algosec-agent-spec/bin/aspec_platform/proposals.py) writes/updates `.cursor/rules/agent-spec-learned.mdc` (managed file with `alwaysApply: false` or net-zero-byte budget check) **and** immediately retires `retire_facts` via `agent-spec-memory.py forget`, so source facts never remain injected alongside the promoted rule.
  4. Queue consolidated replacements (`--supersedes id1,id2 --addresses <cat> --expires <YYYY-MM-DD>`), retirements (`forget`), or rule/skill promotion drafts via `agent-spec-memory.py propose` (or apply directly only when confirmed by the developer in chat), updating `.consolidation-state.json` when complete.
  5. **`--apply` scope is deterministic-only:** archiving expired/old-superseded facts and stripping duplicated `subject:` prefixes may auto-apply. `DUP-BODY` merges, `CONFLICT` resolutions, and all rule/skill promotions are **proposal-only** — never auto-resolved.
  6. Never inject unconfirmed learnings or copy raw transcript text.

#### [MODIFY] [memory_view.py](file:///Users/pawan.yadav/development/algosec-agent-spec/bin/aspec_platform/memory_view.py), [proposals.py](file:///Users/pawan.yadav/development/algosec-agent-spec/bin/aspec_platform/proposals.py), [Knowledge.tsx](file:///Users/pawan.yadav/development/algosec-agent-spec/ui-src/src/pages/Knowledge.tsx) & [Proposals.tsx](file:///Users/pawan.yadav/development/algosec-agent-spec/ui-src/src/pages/Proposals.tsx)
- **Consolidation card** in `MemoryPanel` (`../ui-src/src/pages/Knowledge.tsx`): last consolidation run, `sessions_since`, pending candidate count, expiring-soon facts (14d), a **Run consolidation** button (writes `.consolidation-requested` marker consumed by next chat's `sessionStart` digest), and a **Dismiss** button (`consolidate --dismiss`).
- **Footprint trend** chart fed from `footprint_history` in SQLite: `SESSION-SNAPSHOT.md` bytes, active fact count, `platform.db` size, `doc` chunk count — so reduction is visible over time, not just at migration.
- **Proposals inbox badges** (`../ui-src/src/pages/Proposals.tsx` + `proposals.py`): support `fact`, `rule`, `skill`, `experience`, each displaying its expected context cost (facts ride the digest; `alwaysApply: true` rules ride every turn; skills load on demand). Update `ui-src/src/test/fixtures-v2.ts`, `fixtures.ts`, and `Knowledge.test.tsx`.

---

## Token Budget Targets

Measurable before/after on this repo (verified 2026-12-07: snapshot 18,917 B; 44 fact files / 42 active; `platform.db` 19 MB; `doc` 1,482 chunks vs `code` 1,229; digest 2,279 B):

| Metric | Before | Target |
| --- | --- | --- |
| `SESSION-SNAPSHOT.md` | 18,917 B | ≤ 4,000 B |
| `sessionStart` digest | 2,279 B | ≤ 1,600 B (cap 1,800) |
| Active facts | 42 (44 files) | ≤ 25 crisp, all with `expires:`/`addresses:` where applicable |
| `doc` chunks in `chunks_fts` | 1,482 | < 700 (> 50% cut) |
| `platform.db` | 19 MB | < 12 MB after compact + VACUUM |
| `HANDOFF.md` | one-shot (deleted after `handoff`) | stays one-shot (deleted on `handoff`) |
| Always-on rules (`agent-spec.mdc`) | unchanged | unchanged — rule promotions target `agent-spec-learned.mdc` and must be net-negative or net-zero bytes (promoted rule retires ≥ its size in facts) |

The last row is the key guardrail for the classification router: moving a learning into a rule only reduces tokens if the source facts stop riding the digest.

---

## Implementation Order (by regression risk)

1. **Component 2** — memory hygiene (prune/archive/expiry/digest ranking). Self-contained, immediately shrinks digest.
2. **Component 1** — snapshot roll-up and `promote` bug fix. Independent of retrieval.
3. **Component 5** — closed-loop pipeline, classification router, dashboard card. Depends on 1–2.
4. **Component 4** — digest trimming. Depends on 2's denser facts.
5. **Component 3** — retrieval skip-list + schema v5 + compaction. Highest behavioral risk (changes `agent-spec-ask` results); ship last with the Ask regression test.

---

## Verification Plan

### Automated Tests
Run all relevant Python unit/integration test suites after implementation:
```bash
pytest tests/test_memory.py tests/test_digest.py tests/test_session_end.py \
       tests/test_retrieval.py tests/test_platform_db.py tests/test_ingest_memory.py \
       tests/test_proposals.py tests/test_recall.py tests/test_retention.py \
       tests/test_automations.py tests/test_api.py -q
```
New unit/integration tests to add across existing test files:
- **`../tests/test_memory.py`**:
  - `rotate` moves old `## Archived sections` entries to `memory/snapshots/ARCHIVE-INDEX.md` and keeps live `SESSION-SNAPSHOT.md` under `SNAPSHOT_BYTES` even with 20+ historical rotations.
  - `consolidate-snapshots` merges interim `snapshots-through-*.md` older than threshold into `snapshots-YYYY-MM.md` without losing sections.
  - `promote` strips duplicated `subject:` prefix from body and sets default `expires` on non-`constraint` facts.
  - `archive-retired` / `prune` moves expired/old superseded facts to `memory/archived/`.
- **`../tests/test_digest.py`**:
  - `cmd_digest()` prioritizes `constraint` and working-set-matched `gotcha` facts over unhit `decision` changelogs, avoids duplicated `subject: subject:`, and stays under the new `MAX_BYTES` (`1800`) cap.
- **`../tests/test_retrieval.py` & `tests/test_platform_db.py`**:
  - Schema v5 migration drops `fts_docs`/`fts_state`.
  - `retrieval.classify()` / `ingest_index()` skips `../.agent-spec/memory/snapshots`, non-active fact files, and `docs/evidence/` / `docs/archive/`, indexes only live sections of `SESSION-SNAPSHOT.md`, and **still indexes** `PROJECT-INDEX.md`.
- **`../tests/test_session_end.py` & `tests/test_receipt.py` (or `test_automations.py`)**:
  - Trivial 1-turn/0-tool sessions do not pollute `experience.jsonl`.
  - Friction signals (repeated tool failures, whole-file reads) stage deduplicated candidates in `staged-candidates.jsonl`.
  - `sessionEnd` invokes snapshot consolidation / expired-fact pruning and updates `.consolidation-state.json`.
  - Consolidation flag fires on the 7-day time backstop even with `sessions_since < 10`, latches `flag_shown`, and does not re-nag.
- **`../tests/test_memory.py` (additional)**:
  - `consolidate --apply` archives expired facts and strips dup prefixes but leaves `DUP-BODY`/`CONFLICT` pairs untouched (proposal-only).
  - `overview()` reports the expiring-soon (14d) bucket and `footprint_history` rows.
- **`../tests/test_recall.py` / Ask regression**:
  - After the retrieval skip-list lands, `agent-spec-ask` still answers project-overview questions (`PROJECT-INDEX.md` remains indexed) and no `memory/snapshots/` content appears in chunk results.
- **Classification router (manual + unit)**:
  - Unit: router classifies a ≥3-session constraint cluster as `rule`, a ≥3-step repeated procedure as `skill`, else `fact`.
  - Manual: approve a `rule` proposal in Project › Proposals, confirm the source facts are retired and the digest shrinks (no double injection).

Sync `../.agent-spec/bin` and run the fast platform + full install check:
```bash
./install.sh --project-only
./bin/test-platform-fast.sh
bash bin/agent-spec-selftest.sh
```
And UI tests if `Memory`/`Automations` views change:
```bash
(cd ui-src && npm test -- --run && npm run build)
```

### Manual Verification
1. **Before/After Footprint Check on This Repo:**
   - Verify `../.agent-spec/SESSION-SNAPSHOT.md` drops from **18,917 B → ~3.5–4 KB**.
   - Run `python3 .agent-spec/bin/agent-spec-digest.py` and verify output drops from **2,279 B → ≤ 1,600 B** and leads with active `constraint`s / `gotcha`s rather than duplicated changelog bullets.
   - Run `python3 bin/agent-spec-platform.py ingest --rebuild` and compare `platform.db` size (`< 19.1 MB`) and `doc` chunk count (confirming **> 50% reduction** in `doc` chunks vs `1,482`).
2. **Consolidation Flow Check:**
   - Run `/agent-spec-learn consolidate` in chat on the 42 active facts, verify proposals appear in the dashboard **Project › Proposals** inbox, approve a consolidation, and confirm **Learning** tab renders linked `addresses:` recurrence data.
