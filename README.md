# agent-spec

**Cursor-only** agent framework — disciplined engineering on real codebases,
with measured context discipline instead of vibe-coding.

Version **2.1.0** (see [`VERSION`](VERSION)). Forked from
[agent-spec](https://github.com/pawanraocse/agent-spec); Claude Code, Gemini, and
Antigravity surfaces are not shipped here. Commands stay `/agent-spec-*`.

**Requires:** `python3` (digest, graph, gate, hooks) and Cursor with **Skills** and
**Hooks** enabled.

How it works: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

**Planning:** [docs/MASTER-PLAN.md](docs/MASTER-PLAN.md) (strategy) · [todo-plan.md](todo-plan.md) (sequenced tasks).

---

## At a glance

| | |
|---|---|
| **Router** | `/agent-spec` reads pipeline state and hands off to one skill |
| **Graph** | Services, layers, HTTP/broker edges — query via `graphify-cli.py`, not tree walks |
| **Pipeline** | Nine gates on disk; **asymmetric tracks** (fast-track / algorithm / design / full) via `/agent-spec-sdlc` |
| **Memory** | Bounded facts, `.agent-spec/ARCHITECT-CONTEXT.md` + `arch/*.md` briefs (`<= 3 KB`), rotating `SESSION-SNAPSHOT.md`, and `/agent-spec-curate-learning` |
| **Hooks** | `sessionStart` digest (~1.7 KB); `preToolUse` input/command discipline (fail-open); `sessionEnd` context & metrics sync |
| **Measurement** | `agent-spec-tokens.py` on Cursor agent JSONL ([usage](#measuring-usage)) + Skill Savings & telemetry |
| **Skills** | 35 user commands → `~/.cursor/skills/` via `./install.sh` (all `SKILL.md` descriptions `<= 80 B`, bodies `<= 2 KB` with lazy `reference.md`) |
| **Local mode** | `bin/agent-spec-live.py`: dashboard Console, Ask and an A/B benchmark on a free Ollama model, no Cursor plan ([details](docs/ARCHITECTURE.md#8-the-dashboard)) |
| **Live tests** | `bin/agent-spec-livetest.py`: 18 end-to-end cases on local Ollama models (install, hooks, guards, Console, Ask), shown on Project › Live tests ([details](docs/archive/LIVE-TESTING.md)) |
| **Self-test** | `./bin/agent-spec-selftest.sh` — package shape, install idempotency, no Claude paths |

---

## Install

Install **once per machine** — new repos auto-harness the first time you run `/agent-spec-raw-code`.

### 1. Global skills (once per machine)

```bash
cd /path/to/agent-spec
chmod +x install.sh check-install.sh uninstall.sh
./install.sh
./check-install.sh
```

Installs 35 `agent-spec-*` skills → `~/.cursor/skills/` (excludes `agent-spec-wf-example`
unless `--with-internal`), writes `~/.cursor/skills/.agent-spec-root`, builds or ensures the
dashboard bundle, harnesses this package repo, and refreshes previously registered
workspaces. **Restart Cursor or open a new chat**, enable **Hooks** in Cursor Settings,
and confirm **Customize → Rules → agent-spec** is **Always Apply**.

Windows (skills): `.\install.ps1` (`-WithInternal` optional) · full harness: Git Bash / WSL
`./install.sh …`

### 2. Project harness (automatic on first `/agent-spec-raw-code`, or pre-register)

- **Automatic (zero manual setup per repo):** Open any repo in Cursor and run
  `/agent-spec-raw-code`. On its first Small or Code work task without `<agent-spec-digest>`,
  `bin/agent-spec-ensure.py` automatically registers the project (`--project-only`), installs
  `.cursor/` rules, hooks, and subagents plus `.agent-spec/`, updates `.gitignore`, builds the
  Graphify knowledge graph, syncs stale global skills, and tells you if `/agent-spec-onboard`
  is needed.
- **Optional pre-register (CLI):** If you want `sessionStart` hooks and `doctor` wired before
  opening Cursor, register the folder Cursor actually opened (title-bar root):

```bash
./install.sh --register "/absolute/path/of/the/folder/you/opened/in/Cursor"
./check-install.sh "/absolute/path/of/the/folder/you/opened/in/Cursor"
```

### 3. Dashboard (optional)

From a harnessed project:

```bash
python3 .agent-spec/bin/agent-spec-platform.py serve     # prints http://127.0.0.1:8765/?token=...
```

Open the printed link. Requests appear live as you chat in Cursor. Nothing traced yet? The
page says how to get data; `bash examples/mesh-demo/demo-setup.sh` (in this clone) builds a
demo with a recorded chat. No Cursor plan: `bin/agent-spec-live.py --project <folder>` runs
the harness on a free local Ollama model. Detail: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md#8-the-dashboard).

| | Global (`./install.sh`) | Per project (auto via `/agent-spec-raw-code` or `--register`) |
|---|---|---|
| Lands in | `~/.cursor/skills/agent-spec-*` | `.agent-spec/`, `.cursor/rules/`, hooks, agents, `.gitignore` entries |
| How often | Once per machine; re-run to upgrade | Once per app repo (automatic on first run, or pre-registered) |
| Needed for | Commands & auto-harness locator | Project graph, rules, hooks, gate, memory, local telemetry |

Flags: `--skills-only` · `--project-only` · `--lean` · `--force-reindex` · `--project-skills` ·
`--with-internal` · `--force` · `--register-here` (git root of the current folder, else the folder itself).
Registering runs `agent-spec-doctor.py` (including memory, hooks, graph, and `arch-check`), which
prints a fix command for anything broken.
Day-1 path, Windows (Git Bash/WSL), team defaults, adoption checklist and QA checklist:
[docs/QUICKSTART.md](docs/QUICKSTART.md). Verification series: [docs/archive/PHASE1-VERIFICATION.md](docs/archive/PHASE1-VERIFICATION.md).

**Adoption checklist:** `./install.sh` on machine → Hooks on + Always Apply in Cursor →
`/agent-spec-raw-code` (auto-installs project) or `--register` → digest ends `doctor: OK` →
`/agent-spec-onboard` once → snapshot + compact (new chat) at task boundaries.
Full checkbox list: [QUICKSTART › Adoption checklist](docs/QUICKSTART.md#adoption-checklist-paste-into-confluence).

**What lands in a project:** `agent-spec.mdc` (always-on core, from `CURSOR.md`),
`agent-spec-workflow.mdc` (code-work protocol, on demand, from `CURSOR-WORKFLOW.md`), hooks,
`agent-spec-search` / `agent-spec-verify` subagents, `.gitignore` rules, graph, arch briefs,
gate, memory, and `bin/`.

---

## Skills

Every command is prefixed `agent-spec-` so transcripts show which workflow ran.

### Daily use

| Skill | When |
|---|---|
| `/agent-spec-sdlc` | Route a feature through the right gate track |
| `/agent-spec-implement` | Declare, test-first, surgical diff, self-review |
| `/agent-spec-query-graph` | Structure without opening large files |
| `/agent-spec-raw-code` | Primary orchestrator (`tight` / `lite` / `normal` + tiered tool discipline) |
| `/agent-spec-investigate` | Diagnose before editing — evidence first |
| `/agent-spec-snapshot` | Append session state (end of block, ~70% context) |
| `/agent-spec-compact` | Snapshot, then **new Cursor chat** at task boundaries |

### Session boundaries

| Skill | When |
|---|---|
| `/agent-spec-onboard` | First session — writes `PROJECT-INDEX` + `CONSTITUTION` once |
| `/agent-spec-index-project` | After big moves / renames |
| `/agent-spec-remember` | Durable constraint, decision, or gotcha |
| `/agent-spec-curate-learning` | Curate memory health, handoffs, `LEARNINGS.md`, arch briefs (`<= 3 KB`), and Graphify indexes |
| `/agent-spec-verbose` | Switch `/agent-spec-raw-code` prose to `normal` (tool orchestration stays on) |

### SDLC pipeline (one gate per approval)

`/agent-spec-intent` (optional, pre-gate) → `/agent-spec-requirements` →
`/agent-spec-tech-spec` → `/agent-spec-prd` → `/agent-spec-hld` → `/agent-spec-lld` →
`/agent-spec-implement` → `/agent-spec-review` → `/agent-spec-testing` →
`/agent-spec-validation`

Gate 1's `## Complexity` block (scope × algorithm) selects **fast-track**, **algorithm**,
**design**, or **full** — see `/agent-spec-sdlc`.

### Specialists

| Skill | What |
|---|---|
| `/agent-spec` | Router when unsure |
| `/agent-spec-persona <role>` | architect, security, qa, … — Absolute Rules bind |
| `/agent-spec-review` · `-self-review` · `-debt` | Review, repair loop, debt register |
| `/agent-spec-ask <question>` | Cited answers from the local index: code, docs, memory, past requests and reviews |

Maintainer index: [skills/README.md](skills/README.md).

---

## Token discipline (measured)

~**92%** of a long session is tool traffic; **~8%** is assistant prose. Optimizing what
enters context matters more than shortening replies.

| Lever | Before → After | Saving |
|---|---:|---:|
| `/agent-spec-compact` → new chat | 480,083 → 53,191 tok | **−88.9%** |
| Session digest (`sessionStart`) | ~30,560 B → ~1.7 KB | **−94.8%** |
| Graph query vs whole-file read | 35,966 B → 152 B | **−99.6%** |
| Batch independent tools in one turn | extra turn tax | **−100% of that turn** |

`/agent-spec-raw-code` scales context and tool orchestration across tiers (**Direct** / **Small** / **Code work** / **Specialist**) with `tight` / `lite` / `normal` reply modes (`/agent-spec-raw-code-full` remains as a thin compatibility alias). Every shipped skill keeps descriptions `<= 80 B` and bodies `<= 2 KB` (enforced by `bin/agent-spec-lint-refs.py --strict`), pushing detail into lazy `reference.md` files.
Method: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md#10-token-efficiency); the full measurements are in
[docs/archive/token-efficiency.md](docs/archive/token-efficiency.md) and [docs/archive/token-experiments.md](docs/archive/token-experiments.md).

### Measuring usage

Run from the **folder you opened in Cursor**. Transcripts:
`~/.cursor/projects/<slug>/agent-transcripts/`.

| Command | Purpose |
|---|---|
| `list` | Sessions for this workspace |
| `overhead --all` | Harness blocks re-sent in user turns |
| `session` | Latest session: turns, char estimates, tool share |
| `audit` | Hooks, rules, skills config (`--scan` from package clone) |

`./bin/agent-spec-tokens.py` in this clone, or `./.agent-spec/bin/agent-spec-tokens.py`
in a registered app. Account spend: Cursor **Settings → usage**. Optional legacy Claude
JSONL: `--claude` on the same commands.

---

## How a session works

Enable **Hooks** or run `./.agent-spec/bin/agent-spec-digest.py` manually.

| Piece | Role |
|---|---|
| **Digest** (`sessionStart`) | Stack, graph size, gate, last session, memory facts — do not re-read INDEX/graph for those |
| **preToolUse** | One nudge on expensive reads, unfiltered `git diff`, or full rewrites (command-position filter aware), then allow retry. Tracks cached `sessionEnd` context thresholds |
| **Snapshot** | Append narrative to `SESSION-SNAPSHOT.md`; keep working in this chat |
| **Compact** | Snapshot first, then open a **new chat** (no in-thread compression) |
| **Remember / Curate** | Facts promoted into digest; `/agent-spec-curate-learning` keeps snapshots, `LEARNINGS.md`, and `<= 3 KB` arch briefs healthy |

| Prefer | Avoid |
|---|---|
| `graphify-cli.py context --task "…"` | Walking the tree to orient |
| `grep -n` + ranged Read | Whole large files |
| `git diff --stat` first | Unfiltered diffs in chat |
| Task → `agent-spec-search` / `agent-spec-verify` | Noisy output in main thread |

### Working cases

**A — New repo:** Machine `./install.sh` once → open the repo in Cursor →
`/agent-spec-raw-code` (auto-harnesses + indexes the repo, or `--register` first) →
`/agent-spec-onboard` if needed → spot-check `graphify-cli.py services`.

**B — Daily coding:** `/agent-spec-raw-code` · trust digest · query graph + arch briefs
before explore · `/agent-spec-investigate` before implement · snapshot + compact at task
boundaries.

**C — Feature (SDLC):**

```bash
./.agent-spec/bin/agent-spec-gate.py reset --feature "short-name"
```

`/agent-spec-sdlc` once per gate. Pick a track (fast-track / algorithm / design / full) or
read `## Complexity` from gate 1. `./.agent-spec/bin/agent-spec-gate.py status` for resume.

**D — Memory & learning:** `/agent-spec-remember` for still-true constraints ·
`/agent-spec-snapshot` for narrative · `/agent-spec-curate-learning` for memory health,
triage, and `<= 3 KB` arch briefs · `/agent-spec-index-project` when architecture moved.

**E — End of session:** index if needed → snapshot → remember → compact → new chat.

More flow: [docs/QUICKSTART.md](docs/QUICKSTART.md).

---

## Upgrade

```bash
cd /path/to/agent-spec
git pull
./install.sh
```

Refreshes skills, rules, hooks, `bin/`. Preserves constitution, SDLC artifacts, memory,
graph (unless `--force-reindex`). [docs/QUICKSTART.md](docs/QUICKSTART.md).

## Coexistence

Re-install overwrites global `agent-spec-*` (**last install wins**). Avoid stacking
A lean style rule Always Apply with `agent-spec.mdc`. Install never touches `.env`.

## Uninstall

```bash
./uninstall.sh                             # global skills only
./uninstall.sh --unregister <workspace>    # one project harness
./uninstall.sh --full                      # skills + all registered workspaces
```

---

## Docs

| Doc | Topic |
|---|---|
| [docs/QUICKSTART.md](docs/QUICKSTART.md) | Install, first session, upgrade, uninstall |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | How it works: hooks, graph, memory and the learning loop, platform, dashboard, workflows, security, configuration |
| [docs/MASTER-PLAN.md](docs/MASTER-PLAN.md) | Strategy and decisions |
| [docs/archive/](docs/archive/) | Superseded design documents and measurement write-ups, kept as history |

## Develop this package

Edit `skills/`, `CURSOR.md`, re-run `./install.sh` (and `--register` for app workspaces).
Cursor-only — no Claude harness in this tree.

---

