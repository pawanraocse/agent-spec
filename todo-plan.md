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
dependency. A row owed only a live check (a Cursor plan, the demo machine or a new user) waits
on LIVE-CHECKS.md and does not hold up the next milestone; T-042 is the only row that waits for
them. Close a row only here, with evidence; dated history goes in `docs/evidence/<ID>.md`, and
the row keeps only its current state and what is owed.

---

## Summary

| Milestone | Rows | Open | Estimate | Left | Exit |
|-----------|------|------|----------|------|------|
| M0 Baseline truth | 6 | 1 live | 2d | 0.25d | Selftest and doctor green; no unreviewed code |
| M1 Cross-repo that holds up | 8 | 0 | 10d | — | Blast radius crosses real repos, stays correct across branch switches |
| M2 Dashboard control and transparency | 6 | 0 | 5d | — | Every automation visible and controllable from the dashboard |
| M3 Guardrails and orchestration | 8 | 0 | 11d | — | Risky edits blocked by graph tier, approved from the dashboard, audited |
| M4 Production hardening | 7 | 1 live | 6d | 0.5d | CI, install matrix, retention, scale, security |
| M5 Demo and release | 7 | 4 (2 live) | 4.5d | 2.25d | Rehearsed 5-minute demo; v3.0.0 tagged |
| M6 Learning loop | 21 | 0 | 18d | — | Every memory store bounded and consolidated from hooks; Memory page shows the learning |
| M7 Architect review follow-through | 24 | 5 (built; each owes a live check, a week of data or the release) | 23d | 4.25d | Answers checked for phantom names; savings, search and learning work across repos and mid-session; 3D views on measured data |
| **Total to done** | **87** | **11** | **≈79.5d** | **≈7.25d** | 2d of what is left is live checks that need a Cursor plan, the demo machine or a new user |
| Later (after the hackathon) | grouped | — | Not required for done |

---

## M0 — Baseline truth

Nothing else is worth demoing on a base that has not been checked.

| Status | ID | Item | Acceptance | Est |
|--------|----|------|------------|-----|
| `[x]` | H-001 | **Review unreviewed code** | Done · [evidence](docs/evidence/H-001.md) | 0.5d |
| `[x]` | H-002 | **Full selftest green** | Done · [evidence](docs/evidence/H-002.md) | 0.5d |
| `[x]` | H-003 | **Doctor clean** | Done · [evidence](docs/evidence/H-003.md) | 0.25d |
| `[x]` | H-004 | **Debt register holds only real debt** | Done · [evidence](docs/evidence/H-004.md) | 0.1d |
| `[~]` | H-005 | **Live check: injected facts on the Impact tab** | A new Cursor chat shows the digest facts it received on its Impact tab. Recorded-hook replay through the real sessionStart hook shows them. 2026-12-13 live chat: injection recorded (867 B, fact listed), Impact tab not seen because the runbook gave the wrong serve command; that and a gate false positive on a `/tmp` redirect are fixed ([evidence](docs/evidence/H-005.md)). Owed: re-run the live chat with the new LIVE-CHECKS steps | 0.25d |
| `[x]` | H-006 | **Lean installs stay lean** | Done · [evidence](docs/evidence/H-006.md) | 0.25d |

---

## M1 — Cross-repo that holds up

Today: the mesh builds, but 0 cross-repo edges on the 10 local repos because none calls
another, and a member's graph copy goes stale on a branch switch until `build --refresh`.

| Status | ID | Item | Acceptance | Est |
|--------|----|------|------------|-----|
| `[x]` | H-010 | **Demo service mesh fixture** | Done · [evidence](docs/evidence/H-010.md) | 1d |
| `[x]` | P3-001 | **Multi-repo Graphify — close** | Done · [evidence](docs/evidence/P3-001.md) | 1d |
| `[x]` | H-011 | **Branch-aware graph** | Done · [evidence](docs/evidence/H-011.md) | 1d |
| `[x]` | H-012 | **Mesh drift detection and partial refresh** | Done · [evidence](docs/evidence/H-012.md) | 1d |
| `[x]` | H-013 | **Next.js file-system API routes** | Done · [evidence](docs/evidence/H-013.md) | 0.5d |
| `[x]` | P3-007 | **Self-service repo onboarding** | Done · [evidence](docs/evidence/P3-007.md) | 1.5d |
| `[x]` | P3-006 | **Multi-repo home and cross-repo blast radius** | Done · [evidence](docs/evidence/P3-006.md) | 2d |
| `[x]` | P3-014 | **Cross-repo experience** | Done · [evidence](docs/evidence/P3-014.md) | 2d |

---

## M2 — Dashboard control and transparency

| Status | ID | Item | Acceptance | Est |
|--------|----|------|------------|-----|
| `[x]` | H-020 | **Index health panel** | Done · [evidence](docs/evidence/H-020.md) | 1d |
| `[x]` | H-021 | **Background build failures surface** | Done · [evidence](docs/evidence/H-021.md) | 0.5d |
| `[x]` | PI-009 | **Proposals inbox** | Done · [evidence](docs/evidence/PI-009.md) | 1.5d |
| `[x]` | PI-010 | **Session comparison — complete** | Done · [evidence](docs/evidence/PI-010.md) | 0.75d |
| `[x]` | PI-011 | **Skill effectiveness** | Done · [evidence](docs/evidence/PI-011.md) | 0.75d |
| `[x]` | H-022 | **Today landing page** | Done · [evidence](docs/evidence/H-022.md) | 0.5d |

---

## M3 — Guardrails and orchestration

The strongest demo moment: the agent tries a change to a shared API, the hook blocks it
because the graph says many files depend on it, the user approves it from the dashboard, and
the audit trail records it.

| Status | ID | Item | Acceptance | Est |
|--------|----|------|------------|-----|
| `[x]` | P4-011 | **Blast-radius risk classifier** | Done · [evidence](docs/evidence/P4-011.md) | 2d |
| `[x]` | P4-012 | **Risk tier in `preToolUse`** | Done · [evidence](docs/evidence/P4-012.md) | 1.5d |
| `[x]` | H-030 | **Approve from the dashboard** | Done · [evidence](docs/evidence/H-030.md) | 1.5d |
| `[x]` | P4-016 | **Risk panel** | Done · [evidence](docs/evidence/P4-016.md) | 1d |
| `[x]` | P3-011 | **Session audit export** | Done · [evidence](docs/evidence/P3-011.md) | 1.5d |
| `[x]` | P3-012 | **Approval trails** | Done · [evidence](docs/evidence/P3-012.md) | 0.5d |
| `[x]` | P4-013 | **Typed handoffs** | Done · [evidence](docs/evidence/P4-013.md) | 2d |
| `[x]` | P4-015 | **Handoff context pruning** | Done · [evidence](docs/evidence/P4-015.md) | 1d |

---

## M4 — Production hardening

| Status | ID | Item | Acceptance | Est |
|--------|----|------|------------|-----|
| `[x]` | H-040 | **CI** | Done · [evidence](docs/evidence/H-040.md) | 1d |
| `[x]` | H-041 | **Retention for every append-only file** | Done · [evidence](docs/evidence/H-041.md) | 1d |
| `[x]` | H-042 | **Install matrix** | Done 2026-12-13 · [evidence](docs/evidence/H-042.md) | 1d |
| `[x]` | H-043 | **Scale check** | Done · [evidence](docs/evidence/H-043.md) | 1d |
| `[x]` | H-044 | **Security pass** | Done · [evidence](docs/evidence/H-044.md) | 1d |
| `[~]` | H-045 | **Fresh-user test** | Someone new to the project goes from README to the first dashboard view in under 10 minutes on a clean machine; every stumble fixed in README or QUICKSTART. Scripted pass done: fresh clone, empty HOME, system python3, seconds per step; 5 stumbles fixed (no dashboard step, wrong skill count, first-load race, empty-state page, dead demo button) (docs/evidence/H-045.md). Owed: one run by a person new to the project | 0.5d |
| `[x]` | H-046 | **Fail-open proof** | Done · [evidence](docs/evidence/H-046.md) | 0.5d |

---

## M5 — Demo and release

| Status | ID | Item | Acceptance | Est |
|--------|----|------|------------|-----|
| `[~]` | H-050 | **Head-to-head benchmark** | The same 3 tasks in plain Cursor and with `/agent-spec-raw-code-full` on the H-010 mesh. Impact tab and Sessions Compare show tokens, turns and outcome. The slide says what "kept out of the chat" means: re-send savings in the parent context, not lower total billing. Local half done: `agent-spec-bench.py --skill`, same accuracy, skill trimmed of the 75% that restated the always-on rule. 2026-12-13 real-Cursor smoke on `Auto`: inconclusive (one 38-tool turn drove +350%, skill load unseen) ([evidence](docs/evidence/H-050.md)). Owed: smoke and `--repeat 2` on one pinned model with `bin/agent-spec-cursor-bench.py`. **Blocked:** needs a paid Cursor plan; the Free plan offers only `Auto`, which cannot be pinned | 0.75d |
| `[x]` | H-051 | **Demo script** | Done · [evidence](docs/evidence/H-051.md) | 1d |
| `[x]` | H-052 | **Local mode decision** | Done · [evidence](docs/evidence/H-052.md) | 0.25d |
| `[~]` | H-053 | **Two timed dry runs** | On the demo machine, network off; every failure fixed before the next run. Scripted part done: `examples/mesh-demo/demo-dryrun.py`, two runs offline, 10/10 beats, ~2.9 s each, 3 failures fixed; 2026-12-13 two macOS runs passed 10/10 but with the network on, so they do not count ([evidence](docs/evidence/H-053.md)). Owed: two rehearsals by the presenter with the network off | 0.5d |
| `[x]` | H-054 | **Live test matrix on local models** | Done · [evidence](docs/evidence/H-054.md) | 1d |
| `[~]` | H-069 | **Repo cleanup** | Pre-release half done 2026-12-14 · [evidence](docs/evidence/H-069.md): `core/` removed, `demo.md` claims measured, docs fact exemptions, local leftovers gone. Memory docs and the `install.sh` stale-copy loop removed 2026-12-19. Owed after T-042: `demo.md` pointing at the release asset and the fallback video out of the tree. Local only: `.agents/skills/` (stale Sep 13 copies), `gate.log`, `ui-src/test-results/`. `lint-refs` green. | 0.5d |
| `[ ]` | T-042 | **Release v3.0.0** | Every M0–M6 row `[x]`, including the live checks H-005, H-045, H-050 and H-053; M7 wave 1 closed; the H-084 decision taken; H-069 pre-release half done; CHANGELOG; tag `v3.0.0` with `docs/demo/fallback-demo.mp4` attached as a release asset | 0.5d |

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
| `[x]` | LL-001 | **Archive retired facts, default TTLs** (wave 1) | Done 2026-12-12 · [evidence](docs/evidence/LL-001.md) | 1d |
| `[x]` | LL-002 | **Promote prefix fix** (wave 1) | Done 2026-12-12 · [evidence](docs/evidence/LL-002.md) | 0.25d |
| `[x]` | LL-003 | **Snapshot archive-index split** (wave 1) | Done 2026-12-12 · [evidence](docs/evidence/LL-003.md) | 0.5d |
| `[x]` | LL-004 | **Snapshot month roll-up** (wave 1) | Done 2026-12-12 · [evidence](docs/evidence/LL-004.md) | 0.5d |
| `[x]` | LL-005 | **Crux fact format** (wave 2) | Done 2026-12-12 · [evidence](docs/evidence/LL-005.md) | 0.5d |
| `[x]` | LL-006 | **Background consolidation (P2)** (wave 2) | Done 2026-12-12 · [evidence](docs/evidence/LL-006.md) | 2d |
| `[x]` | LL-018 | **Memory-to-code links** (wave 2, before LL-007) | Done 2026-12-12 · [evidence](docs/evidence/LL-018.md) | 1.5d |
| `[x]` | LL-019 | **Snapshot archive retention** (wave 2) | Done 2026-12-13 · [evidence](docs/evidence/LL-019.md) | — |
| `[x]` | LL-020 | **Consolidation drains a fact backlog** (wave 2) | Done 2026-12-13 · [evidence](docs/evidence/LL-020.md) | — |
| `[x]` | LL-021 | **Consolidation decides like a maintainer** (wave 2) | Done 2026-12-13 · [evidence](docs/evidence/LL-021.md) | — |
| `[x]` | LL-007 | **Reinforcement and decay** (wave 2) | Done 2026-12-12 · [evidence](docs/evidence/LL-007.md) | 1d |
| `[x]` | LL-008 | **Friction staging, trivial-session filter** (wave 2) | Done 2026-12-12 · [evidence](docs/evidence/LL-008.md) | 0.5d |
| `[x]` | LL-009 | **Rule/skill router and `kind: rule` apply** (wave 2) | Done 2026-12-12 · [evidence](docs/evidence/LL-009.md) | 1d |
| `[x]` | LL-010 | **Install stops copying boilerplate** (wave 3) | Done 2026-12-12 · [evidence](docs/evidence/LL-010.md) | 1d |
| `[x]` | LL-011 | **Retrieval skip-list** (wave 3) | Done 2026-12-12 · [evidence](docs/evidence/LL-011.md) | 1d |
| `[x]` | LL-012 | **Schema v6, vector cleanup, compaction** (wave 3) | Done 2026-12-12 · [evidence](docs/evidence/LL-012.md) | 1.5d |
| `[x]` | LL-013 | **Memory page master-detail** (wave 4) | Done 2026-12-12 · [evidence](docs/evidence/LL-013.md) | 1.5d |
| `[x]` | LL-014 | **Ask memory, Remember from text** (wave 4) | Done 2026-12-12 · [evidence](docs/evidence/LL-014.md) | 1d |
| `[x]` | LL-015 | **Consolidation card, footprint trend, Undo** (wave 4) | Done 2026-12-12 · [evidence](docs/evidence/LL-015.md) | 1d |
| `[x]` | LL-016 | **Today: learned this week** (wave 4) | Done 2026-12-12 · [evidence](docs/evidence/LL-016.md) | 0.5d |
| `[x]` | LL-017 | **One architecture reference** (wave 5, after LL-001…LL-016) | Done 2026-12-12 · [evidence](docs/evidence/LL-017.md) | 1.5d |

---

## M7 — Architect review follow-through

From the 2026-12-13 AI-architect review: graph ranking, one savings model, search across
repos, hallucination checks, orchestration, mid-session learning, drill-down, 3D views and
cleanup. Every code row names its DEC-15 reason (CONSTITUTION §6): exact, plumbing, security
or per-call latency. No row computes a grade in Python. The cut Sankey (DEC-15, P4-016) stays
cut: the ledger's bars carry the flow.

Waves run in order: hallucination quick wins (1.25d), then orchestration, the hackathon priority, then the rest. Rows inside a wave can run in parallel unless they name a dependency.

**Wave 0 — P0.** Built and tested 2026-12-13, not yet committed. Before wave 1: commit it with the rebuilt `bin/aspec_platform/ui/dist/`, see CI green, and look at both UI halves in a browser.

| Status | ID | Item | Acceptance | Est |
|--------|----|------|------------|-----|
| `[x]` | H-060 | **Graph context stops favouring symbol-heavy files** | Done 2026-12-13 · [evidence](docs/evidence/H-060.md) | 0.5d |
| `[x]` | H-061 | **One savings ledger** | `/api/savings/ledger` attributes every saving to a source (graphify, ranged reads, targeted edits, each subagent by name) and to the skills steering its request, each skill netted against its own size re-sent; rows list their top chats; total equals the Impact hero; Impact shows it with drill links. Code reason: exact. Done 2026-12-13: this repo 193,515 kept out and 2,764,616 re-sends avoided, the same as `/api/skill-savings`; `SavingsLedger.tsx`; ledger tests in `tests/test_skill_savings.py`. Browser check 2026-12-14 on this repo's data (251 chats): ledger card read, a source row opened, its chat link followed to chat savings and on to the request with breadcrumbs "Savings ledger › Chat savings › Request". Found and fixed there: rows overflowed the card at 1440 px (chevrons clipped), negative skill nets printed raw (`-14266`), "1 chats". | 1d |
| `[x]` | H-062 | **Search and Ask across mesh repos** | `repos=all|<id>,…` on `/api/search` and `/api/ask`, `--repos` on the CLI: each repo is searched in its own index, rankings are merged by reciprocal rank, hits and citations carry `repo:`, and each source body is read from its own index; ids only, paths from `mesh.json`; `/api/search/repos`; Ask repository selector. Code reason: plumbing. Done 2026-12-13: `tests/test_multi_repo_search.py` (9 tests), including the `ask()` `TypeError` when the answer model fails. Browser check 2026-12-14 against `examples/mesh-demo` (4 member indexes plus hub): the selector lists "All 5 repos" and each repo with its index age; "how is money rounded" over all repos returns acme-common `money.py` first, then orders-api and orders-worker, each tagged. Found and fixed: the scope was not in the URL, so a reload or shared link dropped it (now `repos=`). | 1.5d |

**Wave 1 — hallucination quick wins.** Built and tested 2026-12-13 on top of the uncommitted wave 0; commit them together.

| Status | ID | Item | Acceptance | Est |
|--------|----|------|------------|-----|
| `[x]` | H-063 | **Phantom-name check on Ask answers** | Done 2026-12-13 · [evidence](docs/evidence/H-063.md) | 0.5d |
| `[x]` | H-064 | **Unverified answers collapsed** | Done 2026-12-13 · [evidence](docs/evidence/H-064.md) | 0.25d |
| `[x]` | H-066 | **Digest lines end on a clause** | Done 2026-12-13 · [evidence](docs/evidence/H-066.md) | 0.25d |
| `[x]` | H-068 | **Graph view keeps `invokes` edges** | Done 2026-12-13 · [evidence](docs/evidence/H-068.md) | 0.25d |

**Wave 2 — orchestration.** Built and tested 2026-12-13, uncommitted with waves 0 and 1.

| Status | ID | Item | Acceptance | Est |
|--------|----|------|------------|-----|
| `[~]` | H-070 | **Subagent model tiers** | `agent-spec-search` and `agent-spec-verify` declare `model: fast`, `agent-spec-reviewer` keeps `inherit`; the ledger's subagent rows show `models` from the spans' `subagent_model`. Done 2026-12-13 · [evidence](docs/evidence/H-070.md). Owed: LIVE-CHECKS entry 6 on the Free plan with Auto (if Cursor does not honour the field, revert and record why). | 0.25d + live check |
| `[x]` | H-071 | **Step `writes` from the blast radius** | Done 2026-12-13 · [evidence](docs/evidence/H-071.md) | 1.75d |
| `[x]` | H-072 | **Model tier per step, cost per step** | Done 2026-12-13 · [evidence](docs/evidence/H-072.md) | 1d |

**Wave 3 — token cost and agent replies.** Built and tested 2026-12-13, uncommitted with waves 0–2.

| Status | ID | Item | Acceptance | Est |
|--------|----|------|------------|-----|
| `[x]` | H-065 | **Phantom names in agent replies** | Each Cursor reply is checked detached by `bin/agent-spec-phantoms.py` (14.5 ms in process here; the hook never waits), rows in `metrics/phantoms.jsonl` join the reply span, Coach lists phantom names per chat over 14 days with request links. Done 2026-12-13 · [evidence](docs/evidence/H-065.md). Owed: the transcript fallback for a client that sends no reply text. | 1d |
| `[x]` | H-067 | **Skill bodies under 3 KB** | Done 2026-12-13 · [evidence](docs/evidence/H-067.md). The nine 46,222 → 32,201 B; all skills 118,460 → 104,439 B; `lint-refs` warns past 4,096 B; sixteen skills between 3,072 and 4,096 B listed in the evidence for a later pass. | 1.5d |

**Wave 4 — learning during the session.**

| Status | ID | Item | Acceptance | Est |
|--------|----|------|------------|-----|
| `[x]` | H-073 | **Spike: context from postToolUse** | Done 2026-12-14 · [evidence](docs/evidence/H-073.md). Cursor documents postToolUse `additional_context`; a forum bug says it does not reach the model; Claude Code documents it; the Ollama agent honours it. | 0.25d |
| `[~]` | H-074 | **Fact on first touch** | Built 2026-12-14 · [evidence](docs/evidence/H-074.md). One linked fact ≤ 400 B per file per chat, 25 ms median hook; Impact lists it; reinforcement counts it. Owed: Cursor live check that the model sees it. | 1.5d |
| `[~]` | H-075 | **Experiences from fail-then-fix pairs** | Built 2026-12-14 · [evidence](docs/evidence/H-075.md). `bin/agent-spec-receipt.py` `fail_fix_experiences`: from this chat's events.jsonl rows, a postToolUseFailure on a (tool, target) followed later in the chat by a postToolUse on the same tool and target is a pair. One experience… | 1d |

**Wave 5 — dashboard navigation and multi-repo follow-ups.**

| Status | ID | Item | Acceptance | Est |
|--------|----|------|------------|-----|
| `[x]` | H-076 | **Breadcrumbs from every total** | Done 2026-12-14 · [evidence](docs/evidence/H-076.md). `ui-src/src/lib/trail.ts` keeps the trail in the URL as `from` (JSON, at most 4 crumbs, local paths only); `components/Breadcrumbs.tsx` renders it and `useTrailLink` builds links that carry it. The ledger's chat links, the chat… | 0.5d |
| `[x]` | H-077 | **Ledger everywhere a saving shows** | Done 2026-12-14 · [evidence](docs/evidence/H-077.md). `skill_savings.ledger` now returns `by_lever`, `unsized` and `labels`; Today's `_value` reads the ledger instead of `overview`, so the fewer-tokens card is the ledger by construction. Each request's Impact tab prices its savings… | 0.5d |
| `[x]` | H-078 | **Per-repo index freshness on Ask** | Done 2026-12-14 · [evidence](docs/evidence/H-078.md). `retrieval.git_head` reads HEAD from `.git` files (worktree `.git` file, commondir, packed refs) without starting git; ingest records it in `index:last`. `retrieval.repo_freshness` reports index age, built and current HEAD, drift… | 1d |
| `[x]` | H-079 | **Cross-repo retrieval eval** | Done 2026-12-14 · [evidence](docs/evidence/H-079.md). `examples/mesh-demo/rag-golden-repos.jsonl`: 12 hand-written questions, each asked from one demo repo and answered by a file in another (`expect: <repo>:<path>`). `rag_eval.run_repos` runs each over every selected repo's own… | 1d |

**Wave 6 — 3D views.**

`3d-force-graph` is already a dependency in the lazy `Graph3D` chunk. These rows add no new library, keep the initial gzip budget green, fall back to 2D without WebGL, and respect `prefers-reduced-motion`.

| Status | ID | Item | Acceptance | Est |
|--------|----|------|------------|-----|
| `[x]` | H-080 | **Context galaxy** | Done 2026-12-14 · [evidence](docs/evidence/H-080.md). `/api/sessions/<id>/galaxy` (`views.session_galaxy`) builds the chat's galaxy from the same tool rows the savings ledger prices (`impact.tool_rows`): the chat, one hub per request, and one node per file or graph answer that… | 2d |
| `[x]` | H-081 | **Repo constellation** | Done 2026-12-14 · [evidence](docs/evidence/H-081.md). `/api/mesh/graph` (`mesh_view.graph`) serves the mesh graph's files and edges, capped at 1,500 files, keeping each edge's type and cross-repo flag. Project › Repos has a Show 3D view toggle (`features/RepoConstellation.tsx`): a… | 1.5d |
| `[x]` | H-082 | **3D polish** | Done 2026-12-14 · [evidence](docs/evidence/H-082.md). `features/Scene3D.tsx` holds the one camera, lighting and post-processing setup that the knowledge graph, galaxy and constellation all use: three's `UnrealBloomPass` on the dark theme only (never with reduced motion) plus an… | 1d |

**Wave 7 — code health.**

| Status | ID | Item | Acceptance | Est |
|--------|----|------|------------|-----|
| `[x]` | H-083 | **Split `agent-spec-memory.py`** | Done 2026-12-14 · [evidence](docs/evidence/H-083.md). `bin/agent-spec-memory.py` (3,139 lines) is now a 35-line entry point over the `bin/aspec_memory/` package, split by its own sections: `common` 304 lines (paths, fact files, team facts, shared helpers), `store` 495, `links` 456,… | 2d |
| `[x]` | H-084 | **Dashboard bundle out of git** | Done 2026-12-14 · [evidence](docs/evidence/H-084.md). Owner chose build at install: `bin/agent-spec-ui-dist.py` keeps a bundle stamped with this `ui-src`, else builds with npm, else downloads the sha256-checked release asset that `release.yml` attaches to `v*` tags; dist untracked; growth per UI change 0.14 MiB → 0. | 1d |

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
| Cloud sandbox: self-hosted vs managed | Later, at P4-003 |
| Dashboard bundle in git or built at install (H-084) | **Decided 2026-12-14:** built at install, release asset without Node (H-084 done) |

---

*Close rows only in this file. Last updated: 2026-12-13 (M7 waves 1–3 built: H-063, H-064, H-066, H-067, H-068, H-071, H-072 closed; H-070 owes a live check, H-065 the transcript fallback).*
