# agent-spec — Final todo (sole sequenced backlog)

> Consolidated 2026-11-16 from the old tracker, the dashboard overhaul plan, the testing todo,
> `.agent-spec/TECH-DEBT-REGISTER.md`, the last session snapshot and the 2026-11-16 review of
> cross-repo indexing. Completed, merged and dropped rows were removed. Their history, evidence
> and reasons were kept in `todo-plan-history.md` (archive), removed 2026-12-13 and still in git history.
> Row IDs carried over from the old tracker keep their ID, so references in
> `docs/archive/IMPLEMENTATION-GUIDE.md` §14 still resolve. New rows use `H-`.
>
> **Strategy:** [`docs/MASTER-PLAN.md`](docs/MASTER-PLAN.md). **Shipped:** v2.0.0 (tag
> `v2.0.0`), Slices 1–9, 6b–6g.

**Live checks:** the open rows that need a Cursor machine, the demo machine or a new user are run from [LIVE-CHECKS.md](LIVE-CHECKS.md); results come back as `live-results/<date>-<ID>/`.

**Status:** `[ ]` open · `[~]` in progress · `[x]` done · `[-]` dropped (reason in the row)

**Goal:** production-ready, and a hackathon demo where a judge sees value without being told
about it: an agent that knows the code across repositories, stops itself before a risky edit,
shows what it saved, and learns. Ranking rule: automation first, and only if the dashboard
shows it and lets the user control it. New skills only when they serve that.

Work milestones in order. Within a milestone rows can run in parallel unless a row names a
dependency. Close a row only here, with evidence.

---

## Summary

| Milestone | Rows | Estimate | Exit |
|-----------|------|----------|------|
| M0 Baseline truth | 6 | 2d | Selftest and doctor green; no unreviewed code |
| M1 Cross-repo that holds up | 8 | 10d | Blast radius crosses real repos, stays correct across branch switches |
| M2 Dashboard control and transparency | 6 | 5d | Every automation visible and controllable from the dashboard |
| M3 Guardrails and orchestration | 8 | 11d | Risky edits blocked by graph tier, approved from the dashboard, audited |
| M4 Production hardening | 7 | 6d | CI, install matrix, retention, scale, security |
| M5 Demo and release | 5 | 3d | Rehearsed 5-minute demo; v3.0.0 tagged |
| M6 Learning loop | 18 | 18d | Every memory store bounded and consolidated from hooks; Memory page shows the learning |
| **Total to done** | **58** | **≈55d** | |
| Later (after the hackathon) | grouped | — | Not required for done |

---

## M0 — Baseline truth

Nothing else is worth demoing on a base that has not been checked.

| Status | ID | Item | Acceptance | Est |
|--------|----|------|------------|-----|
| `[x]` | H-001 | **Review unreviewed code** | `bin/aspec_platform/retrieval.py`, `bin/aspec_platform/signals.py` and `skills/agent-spec-ask/` went in with b59e517 outside the 2026-11-15 review. `/code-review high` run; every finding fixed or logged in the debt register | 0.5d |
| `[x]` | H-002 | **Full selftest green** | `bin/agent-spec-selftest.sh` passes with the sandbox off (the Cursor sandbox redirects HOME). pytest, vitest, tsc and the UI gzip budget green in one run. The project copy `.agent-spec/bin/aspec_platform` matches `bin/` | 0.5d |
| `[x]` | H-003 | **Doctor clean** | Memory `INDEX.md` under the 8,000 B limit (9,737 B on 2026-11-16) via `agent-spec-memory.py prune`; `agent-spec-doctor.py` reports 0 issues | 0.25d |
| `[x]` | H-004 | **Debt register holds only real debt** | Template rows DEBT-001 (`UserService.java`) and DEBT-002 (`orders` table) describe code that does not exist here; removed | 0.1d |
| `[~]` | H-005 | **Live check: injected facts on the Impact tab** | A new Cursor chat shows the digest facts it received on its Impact tab (built 2026-11-15, never seen live). Recorded-hook replay through the real sessionStart hook now shows them, after fixing a lost first-chat record (docs/evidence/H-005.md). Owed: one live Cursor chat 2026-12-13 live Cursor chat: injection recorded (867 B, fact listed); Impact tab not seen (wrong serve command in the runbook, gate false positive on a `/tmp` redirect; both fixed). Owed: re-run with the new steps. | 0.25d |
| `[x]` | H-006 | **Lean installs stay lean** | An existing `--lean` install with no marker keeps lean on the next skill sync without re-running `./install.sh --lean` | 0.25d |

---

## M1 — Cross-repo that holds up

Today: the mesh builds, but 0 cross-repo edges on the 10 local repos because none calls
another, and a member's graph copy goes stale on a branch switch until `build --refresh`.

| Status | ID | Item | Acceptance | Est |
|--------|----|------|------------|-----|
| `[x]` | H-010 | **Demo service mesh fixture** | `examples/mesh-demo/` holds 3 small repos that really depend on each other: a UI calling a REST API, the API publishing a topic a worker consumes, a shared Java/Python library imported by two. `graphify-mesh.py stats` shows at least one `imports`, `http` and `message` edge across repos | 1d |
| `[x]` | P3-001 | **Multi-repo Graphify — close** | Built 2026-11-13 (`bin/graphify-mesh.py`, `docs/evidence/P3-001.md`). Left: precision measured on H-010 and on one real pair of services; ≥ 75% (MASTER-PLAN cross-repo accuracy), recorded in the evidence file | 1d |
| `[x]` | H-011 | **Branch-aware graph** | `knowledge-graph.json` records `branch`, `head_sha` and `dirty`. The digest prints the branch and short SHA the graph reflects. A build during a merge or rebase with conflicts is labelled, not presented as fresh. Test covers a branch switch | 1d |
| `[x]` | H-012 | **Mesh drift detection and partial refresh** | `mesh.json` records each member's `head_sha` at build. `stats`, the digest and the dashboard flag members whose HEAD moved. `build` rebuilds only drifted members, so `--refresh` is no longer needed after a pull or a branch switch. Test: switch branch in one member, next build rebuilds that member only | 1d |
| `[x]` | H-013 | **Next.js file-system API routes** | P3-002 follow-up. `pages/api/**` and `app/**/route.ts` produce routes with verbs, so calls from other repos match them. Test fixture added | 0.5d |
| `[x]` | P3-007 | **Self-service repo onboarding** | Add and remove a mesh member from the CLI and from the dashboard (path picker, progress, result). Every add/remove writes an automation event | 1.5d |
| `[x]` | P3-006 | **Multi-repo home and cross-repo blast radius** | Dashboard page: one row per repo (files, branch, SHA, freshness, drift), a map of cross-repo edges per repo pair, and click a file to see `graphify-mesh.py query --file` as a panel. Token totals rolled up per repo without uploading source (absorbs P3-015) | 2d |
| `[x]` | P3-014 | **Cross-repo experience** | A fix recorded in repo A is returned by recall in repo B, with a citation to repo A. Shown in the H-051 demo | 2d |

---

## M2 — Dashboard control and transparency

| Status | ID | Item | Acceptance | Est |
|--------|----|------|------------|-----|
| `[x]` | H-020 | **Index health panel** | Per repo: graph freshness, branch and SHA, last build time and duration, files reparsed, cache size, and the size of every append-only log. Buttons: Rebuild graph, Refresh mesh; both write automation events. Answers "is my index current?" without a terminal | 1d |
| `[x]` | H-021 | **Background build failures surface** | Git-hook rebuilds run with output sent to `/dev/null`. A failed or timed-out build writes a status the digest and H-020 show, with the last error line | 0.5d |
| `[x]` | PI-009 | **Proposals inbox** | Project › Proposals lists `skill-proposals/` and proposed facts with diff and evidence; approve writes through the existing CLI and logs an audit row; nothing applied without a click. Includes promote and deprecate of experiences (absorbs P3-017) | 1.5d |
| `[x]` | PI-010 | **Session comparison — complete** | Sessions already has Compare (`/api/compare`, tokens only). Add signals, quality dimensions and context side by side; every figure carries provenance | 0.75d |
| `[x]` | PI-011 | **Skill effectiveness** | Per skill: requests, median outcome quality, failure rate, rework rate; "not enough data" below 10 reviewed requests | 0.75d |
| `[x]` | H-022 | **Today landing page** | `/` answers "what needs me, what did the harness do" in one screen: attention queue ranked blocked → broken → improve from risk, proposals, index health, live tests, hook coverage, doctor, reviews, memory, snapshot and gates; judgement fixes are skills (copy for Cursor, or Console when read-only), exact fixes are server actions; value per lever, 14-day pulse, autopilot timeline. `tests/test_mission.py`, e2e smoke and a11y on `/` and `/impact` (2026-11-21) | 0.5d |

---

## M3 — Guardrails and orchestration

The strongest demo moment: the agent tries a change to a shared API, the hook blocks it
because the graph says many files depend on it, the user approves it from the dashboard, and
the audit trail records it.

| Status | ID | Item | Acceptance | Est |
|--------|----|------|------------|-----|
| `[x]` | P4-011 | **Blast-radius risk classifier** | `agent-spec-risk.py` puts a tool action in tier 0 (read, test) to 3 (shared API, migration, core) from graph fan-in, layer and cross-repo edges (M1). Thresholds in `.agent-spec/risk.json`. Unit tests per tier | 2d |
| `[x]` | P4-012 | **Risk tier in `preToolUse`** | Tier 0–1 allowed, tier 2 allowed with a warning, tier 3 blocked until approved. Fail-open on classifier error, with the error recorded | 1.5d |
| `[x]` | H-030 | **Approve from the dashboard** | A blocked tier-3 action appears in the dashboard with its blast radius; Approve or Deny; the agent's retry goes through after approval. Approval expires after one use | 1.5d |
| `[x]` | P4-016 | **Risk panel** | Tier distribution per request and per session; blocked, approved and denied actions with their blast radius. The handoff Sankey half is dropped (Sankey cut by DEC-15) | 1d |
| `[x]` | P3-011 | **Session audit export** | Hash-chained JSONL per session: request, agent, tool actions, risk tier, approvals, outcome. `verify` detects any edited line. Export from the dashboard | 1.5d |
| `[x]` | P3-012 | **Approval trails** | Risk approvals (H-030), proposal approvals (PI-009) and external posts all write one audit row with who, when and what | 0.5d |
| `[x]` | P4-013 | **Typed handoffs** | JSON schemas for search, implement and verify results; `agent-spec-hub-runner` validates every step output and fails the step with an actionable error on a violation (absorbs P4-014) | 2d |
| `[x]` | P4-015 | **Handoff context pruning** | Subagents receive only their typed input. Context reduction measured against the current pass-through on the same workflow run and shown on the run page | 1d |

---

## M4 — Production hardening

| Status | ID | Item | Acceptance | Est |
|--------|----|------|------------|-----|
| `[x]` | H-040 | **CI** | GitHub Actions on push and pull request: pytest, vitest, tsc, UI gzip budget, `agent-spec-lint-refs.py`, selftest. The repository has no `.github/workflows` today. Badge in README | 1d |
| `[x]` | H-041 | **Retention for every append-only file** | Size cap plus dated archives that readers still see, retention days configurable, derived DB rows pruned with them. Covers `metrics/events.jsonl`, `automation.jsonl`, `injections.jsonl`, `daily.jsonl`, `hook-payloads/`, `receipts/` and `graph/stats-history.jsonl` (one line per build, never trimmed). Absorbs PI-012 | 1d |
| `[x]` | H-042 | **Install matrix** | Clean install, register, uninstall on Linux, macOS and WSL in CI; one manual run on real Windows Git Bash (absorbs T-058, DEBT-006, PHASE1-VERIFICATION B21). Windows Git Bash and WSL done, two Windows defects fixed; waits on the CI job's first run after push — [evidence](docs/evidence/H-042.md) 2026-12-13 first CI run red (4/8): live-results import, Ubuntu 26.04 has no 3.9, Windows `USERPROFILE` vs `HOME`, all fixed; `test_context_explorer` under macOS selftest unexplained. 2026-12-13 second run (`c7cc710`) red 4/8, both causes found and fixed: the macOS test needed a real Cursor store (none on CI), and on Ubuntu the full-disk fail-open test left a detached `hygiene` reading `/dev/full` until OOM (exit 143). 2026-12-13 third run (`185e4f9`) green on all 8 jobs: https://github.com/pawanraocse/agent-spec/actions/runs/49083515296 | 1d |
| `[x]` | H-043 | **Scale check** | Graph build on a 20,000-file repo; session-start incremental build inside the 3 s limit; dashboard pages under 1 s with 10,000 traces. Numbers recorded in a new H-043 evidence file under `docs/evidence/`; anything over budget fixed or logged | 1d |
| `[x]` | H-044 | **Security pass** | `/security-review` over the hooks, dashboard API (token, localhost bind, CSRF on control actions), approval endpoint (H-030) and redaction. Every finding fixed | 1d |
| `[~]` | H-045 | **Fresh-user test** | Someone new to the project goes from README to the first dashboard view in under 10 minutes on a clean machine; every stumble fixed in README or QUICKSTART. Scripted pass done: fresh clone, empty HOME, system python3, seconds per step; 5 stumbles fixed (no dashboard step, wrong skill count, first-load race, empty-state page, dead demo button) (docs/evidence/H-045.md). Owed: one run by a person new to the project | 0.5d |
| `[x]` | H-046 | **Fail-open proof** | Each hook with its helper deleted, with a corrupt graph and with a full disk still lets Cursor proceed; one test per case | 0.5d |

---

## M5 — Demo and release

| Status | ID | Item | Acceptance | Est |
|--------|----|------|------------|-----|
| `[~]` | H-050 | **Head-to-head benchmark** | The same 3 tasks in plain Cursor and with `/agent-spec-raw-code-full` on the H-010 mesh. Impact tab and Sessions Compare show tokens, turns and outcome. The slide says what "kept out of the chat" means: re-send savings in the parent context, not lower total billing. Local half done: `agent-spec-bench.py --skill`, skill +60% input tokens on short questions, same accuracy; skill trimmed of the 75% that restated the always-on rule (docs/evidence/H-050.md). Owed: the Cursor run (plan exhausted); `bin/agent-spec-cursor-bench.py` runs it on any machine with a Cursor plan (docs/archive/LIVE-TESTING.md) 2026-12-13 real-Cursor smoke on `Auto`: cost gate exit 4, +350% driven by one 38-tool turn, skill load unseen: inconclusive. Owed: smoke and `--repeat 2` on one pinned model. | 0.75d |
| `[x]` | H-051 | **Demo script** | `demo.md` rewritten as one 5-minute story: install → digest → cross-repo blast radius → tier-3 edit blocked → approved in the dashboard → Impact savings → learning proposal approved → audit export. Seeded data so it runs offline; a recorded fallback video (`docs/demo/fallback-demo.mp4`, [evidence](docs/evidence/H-051.md)) | 1d |
| `[x]` | H-052 | **Local mode decision** | Decided 2026-11-18: an optional 30-second slot in H-051, run in the dashboard Agent Console on Ollama (the only live agent with the network off), skipped when the Console reports no backend. Cursor cannot reach a local Ollama without a public tunnel, so the demo never claims it; Ollama in Cursor stays out of the demo | 0.25d |
| `[~]` | H-053 | **Two timed dry runs** | On the demo machine, network off; every failure fixed before the next run. Scripted part done: `examples/mesh-demo/demo-dryrun.py`, two runs offline, 10/10 beats, ~2.9 s each, 3 failures fixed (docs/evidence/H-053.md). Owed: two rehearsals by the presenter 2026-12-13 two scripted runs on macOS passed 10/10 but with the network on: not counted. | 0.5d |
| `[x]` | H-054 | **Live test matrix on local models** | `bin/agent-spec-livetest.py`: 18 cases (install, digest, hooks, Impact facts, guards, redaction, Console, Ask, concurrency, failure mode, demo dry run, skill bench) run for real on Ollama in a temporary HOME; results on Project › Live tests with a Run now button; `docs/archive/LIVE-TESTING.md`. First runs found and fixed 4 defects — [evidence](docs/evidence/H-054.md) | 1d |
| `[ ]` | T-042 | **Release v3.0.0** | M0–M4 closed; CHANGELOG; tag `v3.0.0` | 0.5d |

---

## M6 — Learning loop

Close the learn half of the loop so it runs without the developer: every store bounded, consolidation
in the background, reinforcement and decay from measured injections, and the Memory page as its face.
Design as built: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md#6-memory-and-the-learning-loop) §6. The plan, automation
policy and measured baseline it came from were `LEARNING-LOOP.md` and
`learning_memory_consolidation_plan.md` (archive), removed 2026-12-13 and still in git history.
Waves 1 and 3 can run in parallel; wave 2 needs wave 1; wave 4 needs waves 1–2.

| Status | ID | Item | Acceptance | Est |
|--------|----|------|------------|-----|
| `[x]` | LL-001 | **Archive retired facts, default TTLs** (wave 1) | `archive-retired` moves expired, deprecated and >7-day superseded facts to `.agent-spec/memory/archived/`; `promote`/`handoff` set `expires` (90 d reference, 120 d decision/gotcha, none for constraint); `prune` archives instead of deleting. Run from `sessionEnd`. This repo: 0 superseded files left in `facts/` Done 2026-12-12: `archive-retired`, `hygiene` (detached at `sessionEnd`, automation `memory-hygiene`), `prune` archives, `--expires-days`; this repo 144 → 65 files in `facts/`, 79 archived, lint clean. 64 active facts remain over the cap: that is LL-006's merge work. | 1d |
| `[x]` | LL-002 | **Promote prefix fix** (wave 1) | `promote` never writes `subject: subject: body`; test in `tests/test_memory.py` Done 2026-12-12: `_split_lead()`; a lead ending in a period keeps the whole sentence. | 0.25d |
| `[x]` | LL-003 | **Snapshot archive-index split** (wave 1) | `rotate` keeps ≤ 5 pointers plus one line to `.agent-spec/memory/snapshots/ARCHIVE-INDEX.md`, and rotates when the index alone breaks `SNAPSHOT_BYTES`. This repo: `SESSION-SNAPSHOT.md` 21,246 B → ≤ 4,000 B Done 2026-12-12: index split, bullets name their file, rotate runs on index size or on section count; one live section (`SNAPSHOT_KEEP = 1`, no other reader, LEARNING-LOOP §4.5). This repo 21,246 → 4,504 B; the 504 B over target is the 5-line index. | 0.5d |
| `[x]` | LL-004 | **Snapshot month roll-up** (wave 1) | `consolidate-snapshots` folds interim files older than 14 days (newest 3 kept) into `snapshots-YYYY-MM.md` with no section lost. This repo: 43 files → ≤ 3 interim + 1 per month Done 2026-12-12: this repo 43 → 5 interim + 3 month files, 78 sections before and after; the 5 interim files are under 14 days old. | 0.5d |
| `[x]` | LL-005 | **Crux fact format** (wave 2) | Fact body = one rule line (≤ 160 chars) + optional **Why:** + **How to apply:**, ≤ 400 B; `lint` flags violations; digest injects only the rule line; `[[id]]` links allowed. Done 2026-12-12: `rule_line`, `crux_issues`, `lint --format` (advisory: plain `lint` prints a count and keeps its exit code), `BAD-LINK` in `lint`, consolidation rejects output outside the limits and is handed up to 12 violators per run, `add` warns but keeps a long fact (600-char refusal unchanged). `tests/test_crux.py` (5). Measured here: 63 of 67 facts are outside the format (one-paragraph facts); the memory block now fits 5 facts in its 1,200 B budget instead of 2. Found and fixed an LL-008 regression on the way: staged friction rows reached the digest's `learning candidate` line and pushed the digest past 2,600 B, cutting the tool guidance; that line now shows corrections only, and an over-cap digest cuts the middle, never the guidance or the closing tag (`tests/test_digest.py`). | 0.5d |
| `[x]` | LL-006 | **Background consolidation (P2)** (wave 2) | `consolidate --json` (dup/conflict pairs, clusters with `session_count`/`step_count`, unlinked facts, staged candidates); `.consolidation-state.json`; `sessionEnd` starts a detached job when due (10 sessions, 7 days, cap breach or 5 candidates; ≤ 1 per 24 h) that asks `llm.py` for JSON actions, validates them (negations and identifiers kept) and applies only the auto-apply set in LEARNING-LOOP §4.2; conflicts, rules and skills become proposals. No model → one latched digest line. Every action in `automation.jsonl` as `learn-consolidate` Done 2026-12-12: `consolidate --json|--due|--prompt|--apply|--undo|--dismiss|--tick|--run`; the tick and run ride the detached `hygiene` job (automation `learn-consolidate`); lock + 24 h cooldown; runs logged in `.agent-spec/memory/consolidation-runs.jsonl`; in-chat path in `/agent-spec-learn consolidate`; `tests/test_consolidate.py` (8). First real run here: cursor-agent, 90 s, applied 2 rewrites, proposed 1 conflict (two embedding facts citing different rag-eval numbers), rejected 2 over 600 characters. Conflict and retire proposals live only in the runs log until LL-015 shows them; 64 active facts remain, so it reruns daily (cooldown) while over the cap. | 2d |
| `[x]` | LL-018 | **Memory-to-code links** (wave 2, before LL-007) | Derived `memory_links(item_kind, item_id, target, edge)` rows: `touched` (section → files from its session's spans), `mentions` (backticked repo paths checked against the graph), `source`, `derived` (fact → section), `addresses`. Digest surfaces open items and facts linked to `working_set()` files first, from live or archived sections. Rebuilt by `ingest`; no new store. Tests: a fact linked to a file is injected when that file is in play and not otherwise Done 2026-12-12 except `touched`: `links` subcommand + `.agent-spec/memory/links.json` (rebuilt by `hygiene` and on demand by the digest when a fact or snapshot file is newer), migration `schema_v5_memory_links.sql`, `ingest memory` loads `memory_links`. This repo: 65 facts (30 linked), 78 sections (76 linked), 869 edges. `touched` done 2026-12-12: `handoff` stamps the section with `<!-- conversation: id -->` (`--conversation`, else `$AGENT_SPEC_CONVERSATION_ID`, else the newest event's chat when under 15 minutes old; no stamp beats a wrong one), `build_links` adds the files that chat read, edited or ran from `events.jsonl`, and `related_sessions` counts them. Tests in `tests/test_memory.py` (3). Older sections carry no stamp, so this repo gains edges only from new handoffs. | 1.5d |
| `[x]` | LL-019 | **Snapshot archive retention** (wave 2) | `hygiene` at sessionEnd distils month archives 30 days after the month ends: decision, correction and gotcha bullets (no questions, no open items, none a fact already says) go to `.agent-spec/memory/snapshots/LEARNINGS.md`, the strongest 5 are staged for P2 (corrections first), index references point at LEARNINGS.md, the month file is removed (`.agent-spec/` is not in git, so this is final). An orphan `HANDOFF.md` over two minutes old is inserted into the snapshot, an empty one removed. Done 2026-12-13: `retain_snapshots`, `salvage_handoff`, `retain-snapshots [--older-than-days N] [--dry-run] [--no-stage]`, automation `snapshot-retention`; scratch run on this repo's archives: 2 month files, 11 sections, 35 bullets kept, 70303 B down to 9758 B. Not yet run on the live archives. |
| `[x]` | LL-020 | **Consolidation drains a fact backlog** (wave 2) | Over `FACT_CAP` a run sends up to 4 prompts, one per fact type, asking only for merges and retirements, stops once under the cap, and may run hourly instead of daily. A `retire` action writes `memory/proposed-retire/<id>.json`, listed in Inbox › Proposals as `retire` (approve runs `forget`, reject keeps the fact); before this it was written only to `consolidation-runs.jsonl`, which no screen acts on, so every proposed retirement was lost. Pending retirements count as gone for the cap and are not shown again. The in-chat path is backlog-aware (`consolidate --prompt --batch N`). Ollama requests carry `num_ctx` sized to the prompt (the default window cut the start of a 12 KB prompt). Done 2026-12-13, tests in `test_consolidate.py`, `test_proposals.py`, `test_llm.py`. Open (closed by LL-021): conflicts and the sessionEnd-only trigger. `qwen2.5-coder:14b` timed out (180 s) on an 8 KB backlog prompt; merges of facts over 400 B cannot fit the crux limit, so those shrink only by retirement. |
| `[x]` | LL-021 | **Consolidation decides like a maintainer** (wave 2) | A model's `retire` is applied at once (fact moved to `.agent-spec/memory/forgotten/`, Undo on the Consolidation card and `consolidate --undo <id>`); `conflict` keeps the newer fact by `created` and retires the older, and is refused when both are from the same day. A constraint's retirement, and any past 8 in one run, wait in Inbox › Proposals. Prompts carry `used=hits/injected` from `fact-stats.json` and tell the model to keep what prevents a mistake, merge repeats and retire history or unused facts. Any fact write that leaves more than 70 active facts starts one detached `consolidate --run --log` (at most hourly; `AGENT_SPEC_AUTO_CONSOLIDATE=0` or the learn-consolidate switch turns it off), so Claude Code and CLI work trigger it too. Live run on this repo, 2026-12-13, `qwen2.5-coder:7b`: it retired 12 sound facts ("No longer relevant.", or "covered by" merges the validator rejected) and every one of its 20 merges failed the format; all 12 were undone. Since then only cursor-agent and the in-chat path retire on their own (`AGENT_SPEC_TRUST_LOCAL_MODEL=1` opts a local model in), the 8-retirement cap holds across a run's passes, a reason under 25 characters is refused, and an id the same answer merges is never retired separately. Done 2026-12-13, tests in `test_consolidate.py`. |
| `[x]` | LL-007 | **Reinforcement and decay** (wave 2) | From `fact_injections` × `traces`: `hits`, confidence up on 3 hits, `expires` extended; 60 days unmatched → `expires` today+14; `observe.py` recurrence marks `effective`/`ineffective`. Digest ranks constraints → working-set hits → effective gotchas. Unit tests on the counts only. Done 2026-12-12: `agent-spec-memory.py reinforce [--dry-run]`, run by the sessionEnd `hygiene` job before consolidation. A hit is a chat that had the fact injected and then read, edited or ran a file the fact links to (`metrics/injections.jsonl` × `metrics/events.jsonl` × `.agent-spec/memory/links.json`); counts persist in `.agent-spec/memory/fact-stats.json`, so log retention never lowers them. Decay needs a linked non-constraint fact older than 60 days, no hit in 60 days, and at least 5 working chats in that window; unlinked facts are left to their TTL. Review recurrence `more`/`flat` feeds consolidation as `ineffective`. Digest tie-breaks: recurrence `fewer`, confidence, hits, created. `tests/test_reinforce.py` (4). First run here: 7 hits over 231 chats, 1 fact raised to HIGH, 1 decaying; only 6 facts have any injection record, because the digest injects about 3 facts per chat, so most facts cannot be measured until they are injected. | 1d |
| `[x]` | LL-008 | **Friction staging, trivial-session filter** (wave 2) | 1-prompt 0-tool sessions never reach `experience.jsonl`; repeated tool failures, missing paths and whole-file reads stage deduplicated candidates with `addresses`; ≤ 15 pending. Done 2026-12-12: `is_trivial`, `friction` and `stage_friction` in `bin/agent-spec-receipt.py`, called by the stop/sessionEnd hook and `--experience`. One pending row per signature (`missing:<path>`, `retry:<tool>:<error with digits removed>`, `whole:<path>`) with `count` = sessions that hit it; idempotent per session; cap 15 keeps repeats, then the newest. Consolidation sees friction only from its second session, and a model answer marks the shown rows `reviewed`. `tests/test_friction.py` (5). Backfill here from 231 sessions: 22 signatures, 8 repeat in 2+ sessions, led by chats guessing bare paths (`events.jsonl` in 13 sessions, `config.py` 11, `dashboard.py` 10). No trivial session found among the stored receipts. | 0.5d |
| `[x]` | LL-009 | **Rule/skill router and `kind: rule` apply** (wave 2) | Approving a rule proposal writes `.cursor/rules/agent-spec-learned.mdc` and forgets its `retire_facts`; byte check: promoted rule ≤ retired facts. Skill drafts use the existing `kind: skill` path. Done 2026-12-12: consolidation op `rule` (ids + one or two lines). Code admits it only on counts: the facts were observed in 3+ sessions (LL-007 hits plus reviews with a finding in their `addresses` category; `consolidate --json` reports `sessions` per fact), the rule is at most 300 B and no larger than the digest lines it retires. Admitted rules wait in `.agent-spec/memory/proposed-rules/`; the Proposals inbox lists `kind: rule` and approve runs `agent-spec-memory.py rule-apply`, which regenerates `.cursor/rules/agent-spec-learned.mdc` (`alwaysApply: true`) from `.agent-spec/memory/learned-rules.json`, retires the facts to `.agent-spec/memory/forgotten/`, and refuses if a fact changed since; `rule-remove <id>` restores them and drops the rule. Skills stay on `/agent-spec-learn propose`. `tests/test_rules.py` (4). Here only 1 fact passes the session gate (7 sessions), so the router waits on more measurement. | 1d |
| `[x]` | LL-010 | **Install stops copying boilerplate** (wave 3) | `install.sh` no longer copies `personas pipeline rules coding-standards anti-hallucination templates` into a registered project (opt-in `--copy-framework-docs`); `--project-only` removes byte-identical old copies and reports edited ones; skills resolve the package root. Done 2026-12-12: the six folders are symlinked to the clone, so skill paths (`.agent-spec/personas/…`) are unchanged and nothing goes stale; an old copy loses byte-identical files and a folder with edits is kept and reported, not linked; `--copy-framework-docs` copies; the package `memory/` docs are no longer copied and identical old copies are removed. `tests/test_install_framework.py` (3). This repo: all six copies were identical and are now links. | 1d |
| `[x]` | LL-011 | **Retrieval skip-list** (wave 3) | Not indexed: `.agent-spec/memory/snapshots/`, archived/forgotten/proposed facts, copied boilerplate, `docs/evidence/`, `docs/archive/`, `docs/platform-design/` (unless `AGENT_SPEC_INDEX_ARCHIVE=1`); snapshot live sections only; `PROJECT-INDEX.md` still indexed. This repo: doc chunks 1,914 → fewer than code chunks; Ask regression test green. Done 2026-12-12: `retrieval.classify` skips `.agent-spec/memory/` except `facts/` (snapshots, archived, forgotten, proposed, INDEX.md), `.agent-spec/eval/`, `.agent-spec/benchmark/`, the framework folders under `.agent-spec/`, and `docs/evidence/`, `docs/archive/`, `docs/platform-design/` unless `AGENT_SPEC_INDEX_ARCHIVE=1`. The live snapshot is already one section (LL-003). `rag_eval` reports golden cases on unindexed files as `skipped` instead of misses. This repo: doc chunks 1,914 → 764 (code 1,253), memory 141 → 67; rag-eval on the 46 cases still indexed: keyword hit@5 59 % (was 58 % on 60), MRR 0.441 (0.433), tuned MRR 0.448 (0.474 on 60; 14 of those cases expected snapshot or evidence files). Retrieval tests 32 green. | 1d |
| `[x]` | LL-012 | **Schema v6, vector cleanup, compaction** (wave 3) | Migration drops `fts_docs*`/`fts_state`, adds `footprint_history`; ingest deletes vectors whose model is not the configured one (1,375 here) and vectors of unindexed chunks; vectors stored float16; `retention.apply()` compacts, trims `graph_stats` to 200, checkpoints and vacuums when free pages > 25 %. This repo: 43 MB → < 15 MB. Done 2026-12-12: `schema_v6_consolidation.sql` (v6); vectors stored float16, float32 rows still read; ingest drops other-model vectors only when an embedder is configured (vectors survive Ollama being off); `retention.compact_db` at sessionEnd runs `ingest.compact`, trims `graph_stats` to 200, rewrites float32 vectors, checkpoints, VACUUMs when free pages > 25 % or after a float16 rewrite, and writes one `footprint_history` row per day. Minified bundles are no longer chunked (average line > 300 characters; `INDEX_RULES` 2 re-chunks only files whose chunks change, so other vectors survive). `tests/test_db_compact.py` (5). This repo: 34.8 MB → 22.1 MB (was 44.1 MB before wave 1). **Target missed:** the rest is the live index (chunks 6.8 MB, vectors 5.2 MB, FTS 4.8 MB, spans 2.6 MB); reaching 15 MB means cutting indexed code or the vectors, not waste. | 1.5d |
| `[x]` | LL-013 | **Memory page master-detail** (wave 4) | List grouped by type plus Expiring soon and Retired; detail pane renders markdown and `[[links]]`, shows created/expires/hits/addresses, injections sparkline, supersedes chain with Restore; Edit/Forget/Extend in place Done 2026-12-12: `GET /api/memory` now lists archived and forgotten facts too, with `hits`/`last_hit`/`recurrence` from `fact-stats.json`, 12-week `injections_weekly`, linked `files` from `links.json`, `expires`, `addresses`, `path`; new CLI verbs `agent-spec-memory.py restore <id>` (an older version restored supersedes the newer) and `extend <id> --days N` (0 clears expiry); fact text keeps its line breaks. `ui-src/src/pages/Knowledge.tsx` is list (Expiring soon, one group per type, Retired) beside detail (rule line, **Why**/**How to apply**, `[[id]]` links, linked-from, versions with Restore, Edit/Extend/Forget). Tests: `tests/test_memory_view.py` 12, `Knowledge.test.tsx` 8. | 1.5d |
| `[x]` | LL-014 | **Ask memory, Remember from text** (wave 4) | Question box on the Memory page answers from facts and snapshot sections with citations through the existing Ask pipeline; pasted text becomes a drafted crux fact the developer saves Done 2026-12-12: Ask memory calls `/api/ask?kind=memory` and links each cited hit to its fact; Add fact has Draft, which posts `{action: "draft"}` and `memory_view.draft()` asks `llm.py` for a crux fact (redacted input, JSON out, type checked); nothing is saved until Remember. Snapshot sections are not indexed as memory, so answers cite facts only. | 1d |
| `[x]` | LL-015 | **Consolidation card, footprint trend, Undo** (wave 4) | Card shows last run, sessions since, next due, pending candidates and the last run's changes each with Undo; Run now and Dismiss; footprint chart from `footprint_history` Done 2026-12-12: `memory_view.consolidation()` (state, `--due` reason, last 5 runs, pending staged/repeated/proposed counts, 90 days of `footprint_history`) rides `/api/memory`; actions `undo` (id checked), `dismiss`, `consolidate` (detached `--run --force`). Card shows each applied change with Undo and a facts/MB line chart once two days exist. | 1d |
| `[x]` | LL-016 | **Today: learned this week** (wave 4) | Today page lists facts added, merged, retired and reinforced in the last 7 days from `automation.jsonl` Done 2026-12-12: `memory_view.learned_week()` reads fact `created`, `consolidation-runs.jsonl`, archive/forgotten mtimes and `fact-stats.json` last hits (not `automation.jsonl`, which has no fact ids); `/api/today` carries it as `learned`; card on Today. Here: 18 added, 2 consolidated, 0 reinforced, 0 retired. | 0.5d |
| `[x]` | LL-017 | **One architecture reference** (wave 5, after LL-001…LL-016) | Fold `HLD.md`, `IMPLEMENTATION-GUIDE.md`, `INTELLIGENCE-PLATFORM.md`, `DASHBOARD.md`, `LEARNING-LOOP.md`, `learning_memory_consolidation_plan.md` and the token docs into one `ARCHITECTURE.md` under `docs/` (what it is, how it works, contracts, configuration) plus `QUICKSTART.md`; superseded files move to `docs/archive/`; every link in skills, README, `MASTER-PLAN.md` and `todo-plan.md` updated; `agent-spec-lint-refs.py` clean. Done 2026-12-12: `docs/` now holds `ARCHITECTURE.md` (written from the code as it is, 14 sections), `QUICKSTART.md` and `MASTER-PLAN.md`; 13 files moved to `docs/archive/` with an "Archived" banner and their relative links fixed (the six named, the three token docs, `features.md`, `LIVE-TESTING.md`, `PHASE1-VERIFICATION.md`, `LOGIC-AUDIT-DEC15.md`). Live links point at ARCHITECTURE sections; history (evidence, hook comments, `agent-spec-backlog.py`, which parses the guide's §14 tables) points at the archived copy. Lint skips `docs/archive/` and `tests/fixtures/`. | 1.5d |

---

## Later — after the hackathon

Not required for done. Re-plan from the archive when picked up.

| Group | IDs | Note |
|-------|-----|------|
| Registry | P3-003, P3-004, P3-005, P3-009 | MCP index aggregator, agent catalog, drift in doctor, gateway audiences |
| Platform reach | P3-008, P3-010, P3-013, P3-016, P3-018 | IDE expansion, AgentCore port, Cedar policy gates, Langfuse stack, compliance walkthrough |
| Cursor CLI spike | CP-001 (R3) | Resume an IDE composer id headless |
| Always-on bots | P4-001…P4-010, T-043 | Daemon, cloud sandbox, routine synthesis, checkpoints (P4-009 digest half done in CB-004), scheduling |
| Marketplace and federation | P5-001…P5-014, T-044 | Templates, connectors, federation, metering |

---

## Open decisions

| Item | When to decide |
|------|----------------|
| Risk thresholds (fan-in and layer per tier) | P4-011 kickoff; tune on the H-010 fixture and this repo |
| Local mode in the demo (H-052) | Decided 2026-11-18: optional Console-on-Ollama slot; see the H-052 row |
| Cloud sandbox: self-hosted vs managed | Later, at P4-003 |

---

*Close rows only in this file. Last updated: 2026-11-16 (consolidated final list).*
