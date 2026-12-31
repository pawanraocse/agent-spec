# Changelog — agent-spec

## 2.3.0 (unreleased)

- **Periodic outside research (`/agent-spec-wf-research`).** A workflow run by
  `/agent-spec-hub-runner research`: it profiles the project from the graph and the plan, runs at
  most 8 web searches plus GitHub release and repository searches, keeps only items the graph can
  tie to a file, scores each one (relevance, effort, adopt / watch / skip), and writes a dated
  report to `.agent-spec/research/`. Proposals reach `todo-plan.md` only after a human gate, and
  the workflow never edits code. A `seen.jsonl` ledger keeps items from coming back. When `gh` is not
  logged in, the GitHub half falls back to the public GitHub API with `curl`; the first live run
  found that gap.
- **`research due` in the digest.** After the first run, the session-start digest says so once
  the newest report is `every_days` old (14 by default, set in
  `.agent-spec/research/config.json`). The dashboard can switch it off as the `research-nudge`
  automation. It costs nothing until it is due, and its bytes never push a fact out of the digest.

## 2.2.1 (2026-12-29)

Fixes from a review of every automatic feature against a live run on this repository, and a
pre-release cleanup.

- **Smaller tree.** 211 files that no live code, skill or document needed were removed (all of
  them are still in git history): the 190 per-row evidence notes in `docs/evidence/` (the
  folder now holds only a README, and `agent-spec-backlog.py` keeps writing new notes there),
  the Agent Hub design folder, five superseded files in `docs/archive/` (only
  `IMPLEMENTATION-GUIDE.md` stays, because the backlog tool parses its tables), the demo pitch
  script, the 751 KB fallback video and its recorder. Links that pointed at them were repointed
  or dropped. `examples/mesh-demo` stays: the live test, four test files and the dashboard's
  first-run hint build it.

- **Claude Code chats feed the memory loop.** Only Cursor hooks wrote the rows that reinforcement,
  standing instructions and friction read, so no Claude Code chat taught the project anything:
  the last injection row was from 2026-12-14. A new upkeep step, `agent-spec-claude-ingest.py`
  (switch `claude-ingest`), reads the new part of each Claude Code transcript of the project
  and writes the digest's facts, the typed prompts, and each tool call with its outcome, in the
  Cursor hooks' row shapes. Harness text (system reminders, slash-command wrappers, compaction
  summaries) and our own hook's nudges are skipped. On this repository's 4 transcripts it found
  16 prompts, 602 tool events, 8 failures and 10 digest injections.
- **Fixes from a review of waves A, C, D and E.**
  - A fact that opens with a condition ("When X: never Y") keeps its body as written; the reshape
    had made the rule line "Never Y", which reads as always.
  - A slash command typed in Claude Code (`/agent-spec-snapshot handoff`) is ingested as the prompt;
    it was dropped as harness text, so skill use went uncounted.
  - A transcript that is missing for a run (the Windows profile behind a WSL mount) keeps its read
    position for 30 days instead of being read again in full.
  - Ingested times are UTC in summer time too; they were an hour off where clocks change.
  - The Claude Code settings merge removes only our hooks, so a hook sharing our entry stays.
  - All five writers of `staged-candidates.jsonl` take one lock, so a friction row is not lost to a
    hygiene or consolidation pass running at the same time.
- **`install.sh --force` no longer drops a written constitution silently.** It put the template
  back with no prompt to onboard again, so the project ran on template rules. The old file is kept
  as `.agent-spec/CONSTITUTION.md.pre-force-<date>` and onboarding is flagged.
- **A fact is credited only for real use.** Reinforcement counted any file a chat touched, so a
  grep or a subagent sweep that opened a file credited every fact naming it, and stale facts kept
  their standing. A hit is now an edit, a direct read, or a command naming at most 2 files;
  search tools and commands (also run through `python3` or `bash -c`), wider sweeps, subagent
  calls and failed calls do not score. Hits counted before this
  change stay in `fact-stats.json`.
- **`./install.sh` links Claude Code to this clone** when `~/.claude` exists (`--no-claude-code` skips it). `~/.claude/hooks` held a
  hand-edited copy of a hook deleted in November, with no secret-path check, so `cat .env` reached
  the model. Install now links the hooks, the output style and the skills instead of copying them,
  drops the Cursor-only skills and dead links, and replaces only our entries in
  `~/.claude/settings.json`. The output style now sets `keep-coding-instructions: true`.
- **The session-start hook answers Claude Code.** It returns `hookSpecificOutput.additionalContext`
  for Claude Code and nothing on `source: "resume"`, since a resumed chat already holds its digest
  (about 3.3 KB a resume). The preToolUse hook now gives Claude Code its own answer shape outside
  a project too.
- **`AGENTS.md` names when to delegate:** a sweep of 3 or more files to `agent-spec-search`, a
  suite or build to `agent-spec-verify`.

- **The project index stays current.** `PROJECT-INDEX.md` was written once and every later build left it
  alone, so it still said 235 files and version 2.1.0. Each build now rewrites a marked Graphify block
  (stack, scale, modules, most-depended files) and keeps the notes around it. Import cycles are
  reported as clusters of files that import one another, so the count no longer moves between 17
  and 23 on the same tree; this repository has 2 clusters covering 15 files.
- **The onboarding drift line fires.** A project onboarded before `.onboarded.json` existed had no
  stamp, so 537 changed files raised no alarm. `agent-spec-ensure.py` now backfills it from the
  commit `PROJECT-INDEX.md` names, else the last commit before the onboarding documents were written.
- **arch-check reads `CONSTITUTION.md`.** It names backticked paths in it and in
  `ARCHITECT-CONTEXT.md` that no longer exist; the doctor shows them. This repository's rule 1 said
  core scripts never import the platform, which six of them do lazily, and raised false review
  blockers.
- **Facts lead with their rule.** A fact over 160 characters on its first line gets the sentence that
  states its rule, with its *never* or *only*, moved to line 1 and the rest under **Why:**. Text is
  moved, not reworded. 53 of 68 injected lines here ended in "…" and 20 lost a negation;
  `agent-spec-memory.py reshape --apply` fixed 29 stored facts.
- **A model that changes nothing lasting is not asked again.** After 3 runs whose changes were all
  undone, the background job skips the local model and the digest asks once for
  `/agent-spec-learn consolidate`. A background run marks a staged candidate reviewed only when an
  action names it (`"staged": N`, or the new `skip`).
- **Stale staged rows are retired.** Hygiene marks a missing-path row `stale` when the path exists or
  it points nowhere, and a one-session friction row `expired` after 30 days.
- **A reversed rule is no longer a duplicate.** "Push to main directly" was dropped as already said by
  "Never push to main directly".
- **`/agent-spec-curate-learning` is gone.** Its health report and brief templates are
  `/agent-spec-learn health`; the installer removes the old copy.
- **The database stops growing from search-index churn.** Retention merges the FTS index once a week
  and then vacuums: on a copy, 25.1 MB became 19.2 MB. Ingest no longer reloads every `graph_stats` row
  after retention trimmed it to 200.
- **Bounds for the stores that had none:** `consolidation-runs.jsonl`, `metrics/context-checked/`,
  `ARCHIVE-INDEX.md` (300 lines) and `LEARNINGS.md` (400 lines). Older lines move to `archive/`.
- **Upkeep logs the whole ingest error line**, not its first word.
- **Smaller always-on text.** The digest leaves out `graph: fresh`, `doctor: OK`, the no-pipeline line
  and the edge and cycle counts. `AGENTS.md` points to `docs/QUICKSTART.md` for install, coexistence
  and uninstall (1,521 B to 852 B). `agent-spec-tokens.py` counted a hook's text twice and now counts
  it once.
- **A handoff keeps the session's main work.** The thread kept the last 8 Done bullets, while a handoff
  lists the most important first, so a 10-bullet list lost its first two. It now keeps the first 8, and
  the digest shows the first one.
- **The digest says when git has moved past the last handoff.** A handoff now records the branch, HEAD
  and the branches it names. The digest adds a `since its handoff:` line with the commits made since and
  any named branch that is gone. On 2026-12-25 two chats were told to push a branch that had been merged
  and deleted two days before.
- **One line says what the session is for.** A `### Goal` line in the handoff becomes a `goal:` line in
  the digest. An intent longer than its 700 characters also shows its end: the latest prompt, or the
  question at the end of a pasted log.
- **Corrections stay corrections.** They were filed as decisions. They now have their own list and
  outrank the third and fourth next steps when the digest is full.
- **A handoff goes to the right chat.** It took the chat of the newest `events.jsonl` row before the
  preToolUse hook's marker, so with two chats open one could get the other's plan. The marker now
  comes first, and it is trusted for 30 s and only for the command it was written for. Without a chat
  id, a handoff no longer folds into "the newest thread". It reuses only the same chat's earlier
  handoff (same branch, same first prompt). Two handoffs in the same second no longer share an id.
- A snapshot intent over 8,000 characters keeps the rest in `history.jsonl`, where `show --all` finds
  it, and archived snapshot one-liners end at a word.
- **A merge can no longer lose a fact.** The check on a model's merge looked only at negations and
  `backticked` names, so a local 7B model could join two unrelated facts by repeating one and dropping
  the other. Each replaced fact must now keep at least 40% of its topic words (60% from a model that may
  not retire facts by itself). The limits come from this repo's own runs: the bad merges kept 5 to 38%,
  the sound ones 42% or more.
- **Corrections are learned while memory is over its cap.** Such a project ran only merge prompts, so
  staged corrections were never read. They now get their own pass, first, which cannot touch the facts.
- **A small model's stock answer retires nothing.** The same reason given for several facts is refused.
- **Staged candidates are not skipped or crowded out.** Only the ones a prompt listed are marked
  reviewed, what the user said outranks repeated tool failures, and a file name that exists nowhere is
  not staged.
- **Long prompts are kept whole.** `history.jsonl` cut each prompt at 8,000 characters; the limit is now
  400,000.
- **The digest wastes less.** It is cut at a line end, not inside a fact, and no longer repeats old
  archive notes or a memory-size warning that the upkeep resolves by itself.
- **The benchmark's bare arm no longer reads `.env`.** The hook's deny message had been reworded and the
  local agent's `--bare` mode matched the old words, so it dropped the deny. It now matches the rule id,
  and the test runs the real hook. Cursor chats were never affected.
- **A workflow run reports every wait.** When the system clock was set back mid-run, which WSL does, a
  step that had waited for another one could be shown as not having waited. The order was never wrong.
- **Memory search takes words without quotes.** The digest tells every chat to run `search <words>`, and
  that form failed with more than one word.
- `agent-spec-upkeep.py --status` says when a pass is running.
- **A handoff saves only what a later chat needs.** `handoff --promote all` turned every bullet into a fact,
  "Done" and "Next" included; 79 of 130 here had to be archived again. Now the agent marks facts under
  `### Remember`, and progress, to-dos and repeats stay in the session notes. A note whose chat ended early
  keeps its marked facts. Sentences are no longer cut in half, and the digest no longer says a subject twice.
- Instructions inside a longer sentence ("fix the test, but do not use lenient") are learned after two chats;
  "do not change anything else" is not. The same task sent again in a new chat counts once, while the same
  rules above two different tasks are learned. Only the first 8,000 characters of a prompt are read, so a
  pasted document never becomes your instruction.
- **Memory is cleaned up at 70 facts without anyone approving it.** The run started at 70 merged and never
  trimmed, did not count facts waiting for approval, and left those waiting for good (19 here). Now it merges,
  retires what another fact covers, and trims to 40. An automatic expiry date no longer protects a
  note, which had kept session notes for four months. Hard rules and your own instructions leave last and
  only down to 69 facts. A local
  model retires only what a fact it names still says, a refused retirement stays refused, and between 40
  and 69 facts only the usual pass every 10 sessions or 7 days runs. When rules and recent facts keep it from
  reaching 40, the next model run waits a day instead of an hour. Extending or restoring a fact during a run
  now holds.
- **The reply rules say what a short reply must keep.** The 40 to 90 word limit of `/agent-spec-raw-code` named
  nothing that has to stay, "no check narration" could hide a failed check, and "no next-steps" contradicted the
  `Next:` line. The always-on rule now names it: every part of the question, what failed or was not checked,
  assumptions, risks and open decisions. Word counts are targets that give way to it. On two local models the
  effect was small: facts kept went from 77% to 81% on a 7B, within noise, and did not improve on a 14B.
- **The graph page picks the same files as the CLI.** It had its own copy of the ranking, without the
  damping for files with many symbols. It now calls the CLI's `pick_context`, and its copied command runs as
  pasted: `--task` was missing, and quotes in the question are now safe.
- **A project gets a short `AGENTS.md` of its own.** Projects without one received this repository's copy,
  which links to plans they do not have. An unedited old copy is replaced on the next install, and
  `--unregister` removes what the installer wrote. Another clone of agent-spec keeps its own.
- **The empty Backlog tab is gone.** Nothing ever filled it. The unread `AGENT_SPEC_INDEX` setting is no
  longer documented, and the doc-link check passes before the dashboard is built.
- **Removed, unused:** the `seed` command, `/api/seed` and the demo rows (use `examples/mesh-demo/demo-setup.sh`;
  rows an older version added are deleted when the database is next opened), `/api/graph/blast`, `/api/pricing`, `/api/skills`, the
  tooltip package, and `agent-spec-backlog.py` in projects, which only reads this repository's plan.
- **Chat end starts one background pass.** Snapshot rotation and log retention ran inside the hook with
  their own code, up to 6 s of a 5 s budget. They now run in `agent-spec-upkeep.py` with the other steps, so
  `AGENT_SPEC_UPKEEP=0` really turns off all chat-end work. The run log gets a row only when something moved.
- **The selftest takes seconds.** It repeated 81 test files that pytest already runs. It now checks a real
  install and the package rules; the unit tests run once, in pytest.
- **ARCHITECTURE lists every setting**, about 25 of which were missing.
- **The dashboard download works in a fresh clone.** Unpacking failed because the `ui/` folder did not exist
  yet, so a machine without Node got no dashboard even with a release to download.

## 2.2.0

- **`/agent-spec-raw-code` is the only command a project needs.** The first run registers the
  project, builds the graph, loads the database and onboards in the same chat; the preflight
  returns the session digest, which that first chat otherwise never saw.
- **Upkeep runs by itself.** New `agent-spec-upkeep.py`: snapshot rotation, memory hygiene, log
  retention and the database load, at chat end, at setup, and at chat start when the last pass is
  a day old. The database used to load only while the dashboard was open. A project also updates its
  own harness at chat end when the clone's `VERSION` has changed.
- **Handoff loses nothing.** Every prompt, and every item a capped list drops or a newer plan
  replaces, goes to `history.jsonl`; a pruned chat goes to `archive.jsonl` (it used to be deleted); a
  retired month of snapshots is compressed, not removed. `Open:` lines add up instead of
  overwriting. `agent-spec-memory.py search` covers facts, archived facts, chats and snapshots.
- **Memory stays near its cap without a model.** Unused facts past 40 are archived, at most 10 a
  pass, never a constraint or a fact that proved useful; `restore` brings one back for good. Merges
  are no longer rejected for a long first line.
- **It learns your style and instructions.** Each graph build measures how the code is written and
  the digest says so in one line. "From now on …" and an "always/never …" repeated in two chats
  become facts in the user's words. Corrections are recognised beyond the first word, and a
  missing-file note names the file's real location.
- **Removed, unused:** the memory docs (`RAG-SPEC.md`, `CONTEXT-BUDGET.md`, `README.md`), the
  coding-standards examples, the verification checklist and `measure_imports.py`.
- **The dashboard bundle left git.** `install.sh` builds it with npm, or downloads the release's
  sha256-checked `dashboard-dist.tar.gz` on a machine without Node; each `v*` tag attaches it.
  A UI change no longer adds about 0.14 MiB of built assets to the repository.
- **Memory search splits identifiers again.** A helper added on 2026-12-13 for snapshot retention
  shadowed the word splitter, so `search` and the digest's working-set ranking stopped matching
  `rank_for_digest` or camelCase names by their parts. Fixed, with a regression test.
- **`agent-spec-memory.py` is a package.** The 3,139-line script is now a thin entry point over
  `bin/aspec_memory/` (seven modules, none over 900 lines); every command and flag is unchanged.
  Re-run `install.sh --register` to update a registered project.
- **Repo cleanup.** The unused `core/` folder is gone, and `demo.md` states measured numbers instead
  of the old "99.6%" headline.
- **3D views.** A chat's 3D context tab shows every file that entered its contexts, sized by
  tokens and coloured by how it got there, with what the ledger counts as kept out faded beside it.
  Project › Repos can show the mesh as a constellation; clicking a file plays its cross-repo blast
  radius. All 3D views share one camera, lighting and bloom setup, and the command palette flies
  the camera to a node by name. The 3D background is now the theme's colour (post-processing had
  lifted it to slate grey).
- **Fail-then-fix experiences.** At session end, a failed tool call that a later call on the
  same target got through becomes one redacted experience line (what failed, what worked, files
  edited), deduplicated by target and error; `/agent-spec-learn recall` finds it by the failing
  command and prints the fix.
- **Breadcrumbs and one savings model.** Following a saving from the ledger to a chat, a request
  and a span keeps a breadcrumb back in the URL. Today's card and every request's Impact tab now
  read the savings ledger, so all savings figures agree. A chat known only from hook traces no
  longer opens as "session not found".
- **Ask shows each repository's index age.** Stale repos (HEAD moved, or older than a day) get a
  warning and a Rebuild button that re-runs ingest there, logged as an automation row.
- **Cross-repo retrieval is measured.** `rag-eval --repos all` scores 12 questions over the
  mesh demo per repository. Rank ties across repos now go to the hit covering more of the query:
  hit@1 42% → 75%, MRR 0.628 → 0.850.
- **A fact on first touch.** The first time a chat reads or edits a file, the event hook returns
  the one active fact linked to that file (`.agent-spec/memory/links.json`), at most 400 bytes, once per
  file per chat, skipping facts the session digest already carried. Each injection is logged
  for reinforcement and shows on the request's Impact tab. The local Ollama agent passes a
  postToolUse hook's `additional_context` to the model. `AGENT_SPEC_FIRST_TOUCH=0` turns it off.
- **Agent replies are checked for names the repo does not have.** After each Cursor reply the
  event hook starts `agent-spec-phantoms.py` detached on the reply text; it writes the names
  only to `metrics/phantoms.jsonl`. The reply's span shows them, and Coach lists phantom names
  per chat over 14 days with links to the requests. The check is the same one Ask uses, now a
  core script so hooks can run it. `AGENT_SPEC_PHANTOMS=0` turns it off.
- **Smaller skill bodies.** The nine skills over 4 KB keep their steps and move detail to a
  `reference.md` in the same folder, read only at the step that needs it: 46,222 → 32,201 bytes
  re-sent per invocation. `agent-spec-lint-refs.py` warns on a `SKILL.md` over 4,096 bytes.
- **Workflow steps that touch the same files run in sequence by themselves.** A step can name
  `targets:`; at `start` its `writes` become the targets plus their direct importers from the
  graph. `agent-spec-run.py status` lists the steps that are `ready` (disjoint ones in
  parallel) and the ones `waiting`, with the step they wait behind and the shared files. The
  run page shows each step's write set and what it waited behind. Turning the new
  parallel-steps automation off runs the next workflow run in sequence.
- **Model tier and cost per workflow step.** Only analysis steps use the `deep` tier; gathering
  and summarising steps say `fast`, and the PR review's validation says `standard`. The run page
  shows tokens, cost and model per step and marks the critical path, the longest dependency
  chain by wall time.
- **Search and verify subagents ask for the fast model.** `agent-spec-search` and
  `agent-spec-verify` declare `model: fast`; the reviewer keeps the chat's model. The savings
  ledger shows the model each subagent ran on. Whether Cursor honours the field on the Free plan
  is a live check (LIVE-CHECKS.md, H-070).
- **Ask flags names the repo does not have.** Every backticked path and identifier in an Ask
  answer is looked up in the Graphify graph (files, symbols, external modules), then on disk,
  then in the indexed code, docs and rules; past requests do not count as proof. The answer
  carries `phantoms: [...]`, the grounding strip shows "N names not in the repo" with the names,
  and `asks.jsonl` gains a `phantoms` count. Under `repos=`, a `repo:path` name is looked up only
  in that repo. The check is `bin/aspec_platform/phantoms.py`, stdlib only and fail-open, about
  11 ms warm on this repo.
- **Unverified answers start collapsed.** An answer with no valid citation, an invented
  citation or a phantom name shows the reasons and an "Unverified: show anyway" button instead
  of its text.
- **Digest lines end on a clause.** `last session`, `load` and `open` lines, and the rule line
  of each remembered fact, are cut at the last sentence or clause end under the cap (`. ; : —`),
  else at a word end, never mid-word.
- **The knowledge graph draws scripts run by path.** `invokes` edges (one script running
  another by path) reach the dashboard as `invoke_edges`, drawn in their own colour with a
  "Runs by path" toggle and an edge legend, listed in the file panel, and a script that is only
  ever invoked is no longer counted as an orphan.

- **Graph context no longer favours the module with the most symbols.** `graphify-cli.py context`
  damps symbol hits in files above the 98th percentile of symbol count, so `agent-spec-memory.py`
  (139 symbols) stops leading tasks such as "dashboard today page". The history eval is unchanged
  or better (35 cases, hit@4 63%, recall@4 46%, hit@12 69%, recall@12 54%), and
  `evals/graph_context_eval.py` now checks four guard cases and exits non-zero when one fails.
- **One savings ledger.** `/api/savings/ledger` attributes every saving to its source (graphify
  answers, ranged reads, targeted edits, each subagent by name) and to the skills steering the
  request, each skill netted against its own size re-sent. Every row lists the chats it mattered
  most in. Its total equals the Impact hero's. Impact shows it as a ledger card whose rows open
  onto those chats' savings tabs, with the potential savings from remaining whole-file reads.
- **Search and Ask across repositories.** `repos=all` or `repos=<id>,<id>` on `/api/search` and
  `/api/ask`, and `--repos` on `agent-spec-platform.py search|ask`, run the query against each
  repo's own index from the hub's `mesh.json`. Rankings merge by reciprocal rank, hits and
  citations carry their repo (`repo:path:lines`), and each source's text is read from its own
  index. Repos are named by id only. `/api/search/repos` lists them with their index state, and
  the Ask page has a repository selector when the mesh has more than one.
- **Fix.** Ask no longer raises a `TypeError` when the answer model fails: it logged an answer
  that was never written.

- **Today proves its three claims side by side.** A new band under the hero shows fewer tokens
  (the savings model, estimated), grounded answers (every Ask answer's citation check, measured,
  plus hallucination findings from session reviews) and smarter prompts (chats started with the
  digest, its size and facts per chat, from `injections.jsonl`). Each card links to its evidence.
  Ask now logs one row per answer to `.agent-spec/metrics/asks.jsonl` with counts only, never the
  question or the answer.
- **Ask shows how an answer is grounded.** Each `[n]` is a chip that scrolls to its source, cited
  sources are highlighted, and a strip reports how many sources the answer cites and how many
  citations name a source that was never given (`invalid_cites`). It checks citations, not
  correctness. A "What the model was given" card lists the sources by kind, the Graphify map and
  the rule the model answers under. The privacy line no longer says "nothing leaves this machine",
  which stopped being true once cursor-agent answers.
- **Fixes.** A cursor-agent timeout now cools Cursor down like any other failure, so later
  questions do not wait the full 120 s again. Ask reports the answer model's status after the call,
  so a Cursor failure shows at once. Savings levers whose calls came from Cursor's store, which
  records no result sizes, say "not sized · N calls" instead of a measured-looking 0.

- **Dashboard numbers agree with their sources.** Hook coverage also counts the rows the hooks
  recorded from a real Cursor build, since Cursor prunes its own hook logs (this project went from
  "no hook has fired" to 8 of 12). Learning and Today count only active memory facts; superseded
  ones are history (136 became 56). Impact uses Today's population (no headless CLI runs), says
  "newest 150 of 450" instead of "150 requests", and counts every review. The Graph page's
  "tokens kept out" is now Today's graph lever, not an estimate from the retired `steps` table.
- **Dashboard UX pass.** Skeletons replace plain "Loading…" text; the status bar serves its
  cached hook coverage at once and refreshes it in the background instead of re-reading Cursor's
  logs from the Windows mount every minute; measured figures carry no badge (the status bar says
  so once) and only estimated or AI-judged ones are tagged; Today stacks two independent columns
  so no gap opens under "Needs you"; Coach states the weekly-trend rule once and stops repeating
  the issue title as its link; on a phone, Requests is a list and each request its own screen with
  a way back.
- **Ask answers come from Cursor, with Ollama as the fallback.** A new `bin/aspec_platform/llm.py`
  writes the dashboard's prose (Ask answers and turn explanations). By default it runs
  `cursor-agent -p --mode ask` from an empty scratch directory, so the agent cannot edit files and
  fires none of the project's hooks, and the prompt passes through `redact.redact` before it
  leaves the machine. When Cursor fails (usage limit, not logged in, timeout) the local Ollama
  answers, the answer is labelled with the model that wrote it and why Cursor was skipped, and
  Cursor is skipped for ten minutes. `AGENT_SPEC_LLM` now takes `auto` (the default),
  `cursor[:<model>]`, `ollama:<model>` or `none`. Embeddings stay on Ollama: Cursor has no
  embedding endpoint.
- **Ask hands Cursor the Graphify map.** Ask runs `graphify-cli.py context --task "<question>"`
  and appends the files it selects to the keyword sources (each with one indexed chunk, tagged
  `graph:match` or `graph:neighbour`), and puts the file map in the prompt. Nothing re-ranks the
  sources: the answer model decides what is relevant. With no embeddings (`AGENT_SPEC_EMBED=none`)
  this is the whole retrieval path, keyword search plus the import graph; `rag-eval` measured
  keyword-only at hit@5 58%, the same as the tuned hybrid.
- **Dashboard opens on Today.** A new landing page (`/`, `GET /api/today`) answers "what needs
  me, and what did the harness do?" on one screen. *Needs you* ranks items waiting on you
  (risky edits, proposals), then broken things (graph behind HEAD, mesh drift, failing live
  tests, doctor), then what would make the agent smarter (unproven hooks, unreviewed chats,
  facts not linked to a mistake class, a missing session handoff, an SDLC gate due). Exact
  fixes run on the server; every fix that needs judgement is a skill (`/agent-spec-investigate`,
  `/agent-spec-session-review <id>`, `/agent-spec-hook-probe`, `/agent-spec-learn`), copied for
  Cursor or opened prefilled in the Console when it is read-only. Beside it: tokens kept out per
  lever, facts injected, guard blocks, subagent sweeps, a 14-day pulse, the autopilot timeline
  (repeats folded) and the latest requests. Impact › Summary moved to `/impact`; old links
  redirect.
- **Impact no longer shows a "0% cache-read share" no source measured.** Neither Ollama nor
  Cursor's hooks report cache reads, so the figure is now "not reported" and the tile shows
  the request completion rate instead.
- **The local agent answers "who imports X" from the import graph.** A session review of a
  Console chat found it listing four wrong importers of `views.py`: its only graph tool ranked
  files by relevance. It now has `graphify_file` (`graphify-cli.py query --file`), and the system
  prompt routes import and blast-radius questions to it; qwen2.5-coder 7B and 14B both answer
  correctly in one call. The benchmark case is in `agent-bench.jsonl`, with a new optional
  `reject` list that fails an answer naming a wrong file.
- **Security: the local agent no longer runs graph queries through a shell.** The task text is
  model output (and a file the agent read can steer it), and `$(...)` or backticks inside the
  `json.dumps`-quoted string would have run. Both graph tools now pass an argv list.
- **Hybrid search without an env var.** Search, Ask, the Console and ingest use the embedding
  model the index already holds vectors for whenever Ollama is reachable and serves it;
  `AGENT_SPEC_EMBED=none` still forces keyword mode. Before, 4,729 stored vectors sat unused
  unless the dashboard was started through `agent-spec-live.py`.
- **install.sh no longer strands installed skills.** A `--project-only` run (demo-setup.sh, the
  register automation) deleted the old prefixed root marker without writing `.agent-spec-root`,
  so every installed skill's preflight `cat` failed. Markers are now carried over to their new
  name, and the old one is removed only when the same run re-copies the skills.
- **uninstall.sh --unregister removes a folder that no longer exists** from the registry,
  instead of failing on `cd` and leaving a line check-install warns about forever.
- **Console takes `?prompt=`** to prefill (never auto-send) a question, so other pages can hand
  it a skill invocation.
- **E2E and accessibility.** The smoke test follows the current navigation (Today → Activity,
  Impact → Coach) and opens the Orchestration tab explicitly; the scrollable page region is
  keyboard-focusable, which clears the axe `scrollable-region-focusable` violation on Learning.
  `/` and `/impact` are both checked in dark and light themes.

- **Graph `context` finds files by what they declare.** It used to match task words against
  file paths only, so "saved tokens are zero on the home tab" returned `tabs.tsx` and missed
  the module that computes the number. It now scores basenames, directories and symbol names,
  folds plurals and tenses ("saved" meets "save"), matches 4-letter prefixes ("graph" meets
  "graphify"), weights terms by inverse document frequency, and ranks tests below their
  subject unless the task names tests. On this repository's commit history (subject as task,
  changed files as answer) hit@4 rose from 20% to 56% and recall@12 from 27% to 53%.
- **Memory search ranks free-text questions.** `agent-spec-memory.py search` was a substring
  match, so "why does harness cost more" found 0 of 91 facts. It now scores each query term by
  inverse document frequency (double weight in the subject), keeps an exact phrase match first,
  and takes `--limit`.
- **Warm resume reads the snapshots models actually write.** The digest only parsed `### Open`
  and `### Load next session` headings, which the snapshot skill never asked for, so a new
  chat got a title line and was then told not to open the snapshot. The parser now also reads
  bold lead-ins (`**Open.**`) and inline labels (`Files to load:`), joins wrapped bullets, and
  the snapshot skill prescribes the shape. The digest now points an "earlier chat" question at
  `memory search` and the newest snapshot section instead of forbidding the file.
- **Recall ignores paths and one-word coincidences.** A probe prompt naming `/tmp/claude-1000/…`
  matched every later task mentioning Claude. Path tokens are dropped, and a task of three or
  more words needs two shared words.
- **Project search diversifies.** At most two chunks per file reach the result list, and
  question filler ("purpose", "specific", "provided"…) is no longer a search term. Golden set:
  keyword MRR 0.450 to 0.457, hit@5 62% to 63%.
- **Output economy in the always-on rule.** The 2026-11-21 Claude bench put the harness at +2.4%
  cost (not significant), with output tokens +19.5% (95% CI +5.5% to +33.2%), the only
  significant difference, and output bills at about 50 times a cached context token. The
  transcripts show the model re-confirming graph answers with grep. `CURSOR.md` now says to size
  the answer to the question, skip recaps and narration, and trust a graph result.
- **Memory consolidation without deletion.** `add --supersedes` takes several ids (full or the
  trailing hash), records the extra ones under `merges:`, and keeps every original on disk as
  superseded and searchable. The fact cap now counts active facts only, and `search` ranks active
  facts above retired ones. This project's 91 active facts are now 38 topic facts (INDEX.md
  9.6 KB to 4.1 KB, doctor green), and the stale "bin/*.py misclassified as test" gotcha is marked
  fixed.
- **The doctor no longer suggests sweeping away recent facts.** When `INDEX.md` is over its
  limit and only an age cut under 30 days would fit, the fix line (printed in every digest)
  asks for a review by the owner instead of `prune --older-than 7`.
- Smaller fixes: the receipt counted the digest's guidance line as a remembered fact; the
  dashboard's empty-index warning named a non-existent `ingest --what` flag; `CURSOR.md` names
  the `sessionStart` hook again (the selftest checks it); three memory facts and the
  constitution still named the pre-rename `.algosec-*` marker files; the `views-blast` bench
  turn graded correct answers wrong because it expected `impact.py` where answers say `impact`.

- **Demo fallback video (H-051).** `docs/demo/fallback-demo.mp4` plays the five-minute story
  if the demo machine fails; `examples/mesh-demo/record-video.mjs` re-records it against a
  fresh demo build, running each terminal command live. The demo's blocked edit now carries
  its prompt, and `demo.md`'s Impact beat says the recorded chat keeps 0 tokens out instead of
  promising a saving.
- **Windows Git Bash install (H-042).** `--register` no longer reports a false `FAIL digest`
  when stdin is a pipe that stays open (`curl … | bash`, CI): the doctor runs its checks with
  stdin closed instead of handing over its own. The doctor and recall map the `/c/Users/...`
  paths Git Bash writes into the registry to `C:/Users/...` on Windows, so a registered
  project is recognised.
- **Fresh-user pass (H-045).** README › Install gains a dashboard step and the right skill count
  (35). The server creates its database schema before the first request, so a page opened
  straight after `--register` no longer fails with `no such table: steps`. An empty project's
  Summary opens on the three ways to get data instead of a page of zeros, and an empty savings
  panel collapses to one line. "Load demo data" is gone: it wrote to a table no page reads; the
  mesh demo (`examples/mesh-demo/demo-setup.sh`) replays a recorded chat through the real hooks.

- **Measured: `/agent-spec-raw-code-full` on short questions (H-050, local half).**
  `agent-spec-bench.py --skill <name>` runs the bench with the harness on in both arms and the
  skill loaded in one; the local agent now loads `/agent-spec-*` skills the way Cursor does. Six
  questions on `qwen2.5-coder:7b`: same accuracy, +60% input tokens, because the skill text is
  re-sent on every call and the local Read is already capped. Impact › Summary shows the run.
- **`agent-spec-raw-code-full` no longer restates the always-on rule.** 75% of it repeated
  `CURSOR.md`'s tool discipline and was re-sent on every call for nothing; it now carries only
  preflight, optional `rg`, prefix stability, reply shape and Complexity Override (3,848 B to
  2,541 B).

- **Savings model: subagent calls no longer re-send the parent context.** A subagent's own tool
  calls were counted as main-context model calls, so a skill's body was charged against every
  one of them (66,378 tokens in one real chat, now 7,696), and what a subagent kept out was never
  credited with the main calls after it returned. Both fixed, with a regression test.
  The "Did it pay for itself?" box also leaves out chats read only from Cursor's history: they
  record no tool sizes, so their cost was counted (129,200 tokens in one chat) and their savings
  could not be. The box says how many were left out.
- **Chat page: the Savings tab shows this chat's savings.** The old "Savings Calculator" showed the
  project-wide whole-file estimate with a weight slider that changed nothing; it now renders the
  same per-chat card as the request page (`/api/sessions/<id>` returns `session_savings`). The
  context gauge uses the largest request's input instead of the chat's summed tokens capped at 85k.
- **Skills catalog hides unused fixtures.** A skill whose description starts with "Fixture"
  (`agent-spec-wf-example`) appears only once it has run.

- **Dashboard: five spaces instead of twenty pages.** Impact (home: Summary, Coach, Learning),
  Activity (Requests, Chats, Workflow runs), Ask (search, or run the agent), Inbox (risky edits,
  proposals, automations, with a waiting-count badge) and Project (skills, graph, memory, repos,
  search index, health). Old URLs redirect. The v2 Overview page and the unused Layout are gone;
  demo data moved to Settings.
- **Numbers that agree.** One tokens-kept-out figure, with the raw-code skill's own size netted
  only against the chats that invoked it ("did it pay for itself?"). Savings and skill cost now
  both count the calls left in their own request. The whole-file estimate no longer appears as
  a second "tokens saved". The A/B card states its sample size.
- **Automations count outcomes, not launches.** The background graph build logs ok or failed
  with its duration (`AGENT_SPEC_AUTOMATION`); a bare "started" from older hooks shows as
  "outcome not recorded" instead of ok.
- **Harness-off runs are labelled.** Local A/B control runs show *harness off* in Requests and
  Chats, and their Impact tab no longer shows a failing rules checklist.
- **Clearer views.** Memory counts load before a tab is opened and its duplicate graph and skill
  tabs are gone; the graph hides unlinked files and lists the most depended-on ones; Skills
  shows used skills first; Workflow runs lists only workflow runs, by name and input; Health
  opens on the doctor and shows the SDLC rail only while a pipeline is in flight; every KPI
  tile uses the same provenance badge.
- **Read guard skips images and PDFs**, which cannot be read by line range.
- **Skills:** raw-code-full is 21% smaller (same rules), so it costs less each time it is
  re-sent; raw-code's `full` level is now `tight` so it no longer collides with the
  raw-code-full skill (`full` still works); the router now reaches hub-runner, learn,
  session-review, hook-probe and raw-code-full.

- **Optional ripgrep in raw-code-full**: §2 now names `rg -n --max-columns 200` as the
  preferred text search when `rg` is on PATH, with `grep -n` as the fallback. Graphify still
  comes first for structural questions; ripgrep is never required or installed.
- **Timed offline dry run (H-053)**: `examples/mesh-demo/demo-dryrun.py` builds the demo twice
  in throwaway directories inside `unshare -rn` (loopback only) and drives every beat against
  the real dashboard, timing each. It found three failures, all fixed.
- **First chat's injected facts recorded (H-005)**: the sessionStart hook skipped
  `metrics/injections.jsonl` when `metrics/` did not exist yet, which is every freshly
  registered project, so that chat's Impact tab listed no facts. It now creates the folder.
- **Demo content (H-051)**: setup writes the two onboarding files and one remembered fact, so
  the digest is not an onboarding notice and Impact has a fact to show.

- **Offline 5-minute demo (H-051, H-052)**: `demo.md` is now a single story covering install,
  digest, cross-repo blast radius and recall, a blocked tier-3 edit, approval, Impact, a learning
  proposal and an audit export. `examples/mesh-demo/demo-setup.sh` prepares it with no network,
  through the real hooks and gate. Local Ollama gets an optional Console slot.
- **Fix: a project's dashboard showed other projects' Cursor chats.** Conversations from
  Cursor's local store are now limited to this project's workspace; set
  `AGENT_SPEC_CURSOR_STORE=all` for the machine-wide view.
- **Multi-repo Graphify closed (P3-001)**: on the six real service modules of cloud-infra-lite,
  all 29 cross-repo import edges were correct and none were missed (precision and recall 100%),
  measured with `examples/mesh-demo/measure_imports.py`. HTTP edges from an Angular client that
  builds its URLs at runtime are not detected; the evidence file records this.
- **Security pass over the dashboard API (H-044)**: starting a workflow from the dashboard now
  follows the Agent Console switch, checks the workflow name and caps the input length.
  Negative `Content-Length` values are rejected. Prompts that start with `-` can no longer be
  read as cursor-agent options. IDs taken from URLs are checked before they reach a file path.
- **Cross-repo experience recall (P3-014)**: `agent-spec-recall.py "<task>"` searches the
  experience stores of every repo in the same mesh, and `/agent-spec-learn recall` now uses it.
  A fix recorded in one service is found from another and cited as
  `<repo>:.agent-spec/experience.jsonl:<line>`. Peer repos are only read.
- **Session comparison (PI-010)**: Sessions → A/B Compare puts two conversations side by side.
  Each column shows tokens, the measured outcome signals (tool failures, files edited, whether
  the session verified after its last edit, rework, guard blocks, subagents, compactions), the
  session review's quality scores (AI-judged) and the injected digest context. Each column has
  its provenance, and missing data shows as a dash instead of 0. This fixes the old view, which
  always showed a zero delta.
- **Lean installs stay lean (H-006)**: a full install now writes a `.agent-spec-full`
  marker next to the lean one. When a skill install has neither marker because it predates
  them, the skill sync treats it as lean when all six SDLC design skills are missing. Existing
  lean installs no longer get those skills back on the next sync.
- **Typed handoffs enforced and pruned (P4-013, P4-015)**: `agent-spec-run.py step-end` exits 4
  when a typed step's output does not match its `agents/handoffs/<name>.json` schema; the step
  is recorded as failed and the error names the field. `step-start` now returns a `context` for
  a typed step that holds only its handoff input fields, taken from `--inputs-json` and then
  from upstream outputs. When that would drop a required field, it returns the full pass-through
  and the reason instead. Both sizes are recorded on the step, and the run page shows the bytes
  sent against the pass-through.
- **Risk gate with human approval (P4-011, P4-012, H-030, P4-016)**: `bin/agent-spec-risk.py`
  puts every tool call in a tier from the dependency graph. Tier 0 is reads and tests, tier 2 is a
  file with 10+ direct dependents or in a core layer, and tier 3 is 20+ dependents, a migration,
  a file another repo calls, or a destructive shell command. Shell writes (`sed -i`, `>`, `tee`,
  `mv`) are classified like edits. preToolUse records tier 2 and blocks tier 3 until someone
  clicks **Approve once** in Project › Risk. The approval works for a single retry within 30
  minutes. The gate's own config, approvals and code can't be changed by the agent, and no
  approval unlocks them. The CLI `approve` only works for a person at a terminal. Thresholds live
  in `.agent-spec/risk.json` (`enforce`: block, warn or off). A classifier error lets the call
  through and is logged.
- **Hash-chained session audit (P3-011)**: `agent-spec-platform.py audit --session <id>` and the
  **Export audit** button write a redacted JSONL file: requests, tool actions, risk decisions and
  outcomes, each line chained to the one before by sha256. `audit --verify` reports the first
  line that was edited, removed or reordered.
- **Index health panel (H-020, H-021)**: Project › Index health shows the following:
  - whether the graph is current against git HEAD, plus its branch, SHA and dirty state
  - the last build, its duration and the files reparsed
  - any failure a background git-hook build left behind
  - mesh members that drifted, the search index, and the size of every append-only log

  The Rebuild graph, Refresh mesh and Archive old rows buttons each log an automation row.
- **Branch-aware graph (H-011)**: the graph records the branch, `head_sha`, dirty state, and any
  merge or rebase in progress with its conflict count. The digest prints `graph reflects: main @ 1a2b3c4`
  and flags when HEAD has moved on. A crashed build leaves `state: failed` with the error, the
  doctor reports it as FAIL, and `last_failure` survives later builds.
- **Mesh drift (H-012)**: `graphify-mesh.py build` rebuilds only the members whose HEAD moved, so
  `--refresh` is no longer needed after a pull. `stats`, the digest and the dashboard name the
  members that drifted.
- **Next.js API routes (H-013)**: `pages/api/**` and `app/**/route.ts` become routes with verbs
  (`[id]` becomes `{id}`; route groups are dropped), so calls from other repos link to them.
- **Demo mesh (H-010)**: `examples/mesh-demo` contains four repos with real `imports`, `http` and
  `message` edges between them. Precision and recall are both 100% on the fixture.
- **Log retention (H-041)**: when a log grows past 5 MB, rows older than 90 days move to
  `archive/<name>.<YYYY-MM>.jsonl` at the end of the chat. Nothing is deleted, and appends that
  arrive mid-rewrite are kept. Configure it in `.agent-spec/retention.json`. Each line in
  `injections.jsonl` is now capped at its fact prefix.
- **RAG review fixes (H-001)**: the following changes came out of the review:
  - Index terms are built from redacted text.
  - Recovered prompts trigger a reindex.
  - Memory is indexed first under the file cap.
  - Embedding stops after 20 s inside the ingest transaction.
  - Tracked `build/` directories are indexed.
  - The status mode matches what search actually does.

  Separately, redaction now recognises vendor tokens (`ghp_`, `github_pat_`, `xox?-`,
  `sk-`, `glpat-`, `AIza`, `npm_`, `hf_`).
- **Token tooling**: `agent-spec-tokens.py overhead` now reads Claude Code transcripts that begin
  with bookkeeping rows, and picks the newest session across Cursor and Claude. The memory
  `INDEX.md` is down from 9,737 B to 6,793 B, and the doctor is clean.
- **No import cycles**: request detail and conversation list enrichment moved to
  `aspec_platform/views.py`, so `traces` no longer imports `signals`, `impact` or `skill_savings`.
- **CI and one-command verification (H-040, H-002)**: `bin/agent-spec-check-all.sh` runs pytest,
  selftest, lint-refs, the project-copy check, tsc, vitest and the UI gzip budget.
  `.github/workflows/ci.yml` runs the same checks on Python 3.9 and 3.12 on Linux and macOS, plus
  a UI job and an install, register and uninstall job.
- **Fail-open proof (H-046)**: every hook exits 0, and preToolUse allows the call, when its
  helpers are deleted, the graph is corrupt, the disk is full, or `.agent-spec` is read-only.

- **Tokens saved per chat, on the board**: the Impact tab opens with what the raw-code rules saved
  across the whole chat (graph queries, ranged reads, subagents, and now targeted edits against a
  rewrite), plus the re-sends avoided on every later model call. Session rows carry a −N chip
  (⚡ when `/agent-spec-raw-code*` was on), and the Showcase leads with the board total, the top
  chats and a raw-code vs plain comparison that stays hidden until each side has 5+ requests.
- **Local agent token cut**: the Ollama agent now sends a relevance-filtered digest, shorter tool
  descriptions, one search hit per file with its purpose line (no past requests, no test files
  unless asked), shrinks earlier tool results to 280 chars, reads 80 lines by default, and answers
  at the first repeated call. Per-step usage is in each result's `step_usage`. Bench, `qwen2.5-coder:7b`
  at temperature 0: 4/6 correct on 21,646 prompt tokens (bare: 2/6 on 17,058); before the cut it was
  5/6 on 65,568 at temperature 0.2.

- **Local mode on Ollama, no Cursor plan needed**: `bin/agent-spec-ollama-agent.py` speaks the
  `cursor-agent -p` stream-json protocol on a local Ollama model and fires the project's registered
  Cursor hooks, so its requests are traced, measured and reviewed like Cursor chats (origin
  `local`, visible in Live). It reads in ranges, skips repeated calls, answers from its notes when
  the tool budget runs out, and honours preToolUse denials. `bin/agent-spec-live.py` sets
  everything up in one command. Ollama discovery (`aspec_platform/ollama.py`) accepts loopback and,
  under WSL, the Windows host; any other endpoint still needs `AGENT_SPEC_ALLOW_REMOTE_MODELS=1`.
- **Console restored**: `GET /api/agent/jobs/<id>/stream` (removed in 7b9d249) is back, with
  `GET /api/agent/status` and an optional `model`. The Console page is now a streaming chat with
  tool chips, token counts, a trace link and follow-ups. The local backend turns the Console on by
  default; `cursor-agent` still needs `AGENT_SPEC_CONSOLE=1` (DEC-15), and `AGENT_SPEC_CONSOLE=0`
  turns it off.
- **Measured RAG accuracy and self-tuned fusion**: `agent-spec-platform.py rag-eval` scores keyword,
  semantic, hybrid and tuned search (hit@1, hit@k, MRR) on a golden set a local model writes
  without naming the files, keeps a history, and stores the semantic weight with the best MRR,
  which `search()` then uses. `rag-embed` embeds the whole index. nomic embeddings now use their
  task prefixes (vectors are stored under a new name, so old and new are never mixed). On this
  repository (60 cases) keyword search is the strongest single mode; the tuned weight (0.25) gives
  the best MRR (0.496 vs 0.480 keyword, 0.457 plain hybrid).
- **Harness A/B benchmark**: `bin/agent-spec-bench.py` runs the same prompts on the same local model
  with the harness on and off. First run on `qwen2.5-coder:7b`, 6 prompts: 5/6 correct with the
  harness, 3/6 without, at 65,568 vs 28,949 prompt tokens.
- **Showcase page**: `/showcase` puts the A/B result, RAG accuracy and its history, the token ledger,
  efficiency and accuracy tiles, a per-model table and the latest prompts on one screen, each
  figure labelled measured, estimated or AI-judged.

- **Impact tab on every request**: the request page now opens on what the harness changed in that
  request, compared with a plain Cursor chat. It shows estimated tokens kept out of the chat (subagent
  sweeps, graph queries priced as the median indexed file they replaced, ranged reads), a measured check
  of the raw-code-full rules, the remembered facts the session-start digest injected, and the fixed
  prompt cost the harness adds (rules, skills, subagent definitions) from Cursor's own breakdown.
  Shell calls to `graphify-cli.py` and `agent-spec-memory.py` are now named after the query
  ("graphify context") in the Orchestration and Waterfall views instead of "Shell".
- **Injected facts are recorded**: the sessionStart hook appends which facts it injected to
  `.agent-spec/metrics/injections.jsonl`, and ingest joins them to that conversation's requests in
  `fact_injections`, so Learning's "Facts injected per request" chart has data. Recording starts with
  this change; earlier chats have none. Read events now record the read extent for ranged reads too.
- **Skill prune** (43 → 35): removed `agent-spec-doc-coauthoring`, `-mcp-builder`, `-skill-creator`
  and `-webapp-testing` (vendored, never invoked), `-solid-check` (covered by `/agent-spec-review` and
  the `refactor` persona), `-prompt-audit` (never invoked, written around `CLAUDE.md`) and
  `-ai-architect` (duplicate of `/agent-spec-persona ai-architect`). `-synthesize-routine` is folded into
  `/agent-spec-learn propose`, which now drafts and validates an `agent-spec-wf-*` workflow. Skills that
  read project hard rules now point at `AGENTS.md` and `.cursor/rules/` instead of `CLAUDE.md`.
  `./install.sh` removes the dropped skills from `~/.cursor/skills`.
- **CLI runs labelled and hidden** (DV-064): requests made through `cursor-agent` (scripted probes,
  `--print` runs) never appear in Cursor's chat list, so they read as phantom requests. They are now
  tagged "CLI run" by Cursor's date-stamped CLI build string and hidden from Live, chats, the Coach
  latency table, skill usage and the Ask index unless "Show CLI runs" (or the CLI runs source) is chosen.
- **Headless requests named and closed** (DV-063): Cursor CLI runs (`cursor-agent --print`) fire no
  prompt or stop hook, so their requests showed "(prompt not captured)" and stayed RUNNING forever.
  The prompt is now read from Cursor's own transcript (only under `~/.cursor`, redacted, and only when
  the chat's queries map to its requests without guessing), and a request with no `stop` and no event
  for 30 minutes (`AGENT_SPEC_TRACE_IDLE_S`) is `incomplete — no stop event`.
- **Skill drift sync** (HA-007): the preflight (`agent-spec-ensure.py`) now installs any package
  skill that is missing from `~/.cursor/skills` or differs from the clone's copy, so a new or edited
  skill no longer waits for someone to re-run `./install.sh`. Switch it off as `skills-sync` in
  Project › Automations.
- **Indexer symlink guard** (PI-013): the project index never follows a symlink out of the project
  or onto a secret path.
- **Ask the project** (PI-001…PI-005, DEC-17): a local index of the code, docs, rules, memory,
  this workspace's Cursor requests and the AI session reviews, kept current by the dashboard
  every 60 s and by the CLI before each query. The new **Ask** space returns cited sources
  (`path:start-end`, `request <id>`) with highlighted snippets and filters by kind, folder and
  time; Ctrl/⌘-K sends any text there. `/agent-spec-ask` lets Cursor's agent answer the same
  questions with citations. Retrieval is BM25 by default; `AGENT_SPEC_EMBED=ollama:<model>` adds
  local embeddings fused by reciprocal rank, and `AGENT_SPEC_LLM=ollama:<model>` lets the
  dashboard write a labelled answer. Model endpoints must be loopback; secret paths are never
  read; other workspaces' chats are not indexed. CLI: `agent-spec-platform.py search|ask`.
- **Outcome quality** (PI-006…PI-008): each request now has measured outcome signals — tool
  failures, unchanged retries, missing-path errors, files edited and churn, whether a test,
  build or lint command ran after the last edit, and rework of the same files in a later
  request — each with its span ids (`agent-spec-platform.py signals`). The session-review rubric
  (2.1.0) scores eight outcome dimensions from them, or marks a dimension not assessable. Request
  › Outcome shows both side by side. Design and gap analysis: `docs/INTELLIGENCE-PLATFORM.md`.
- **Harness automation** (HA-001…HA-003): three scripts that someone had to remember to run now
  run from hooks. The long-chat `stop` follow-up is `/agent-spec-snapshot` itself rather than a
  sentence asking for it. An agent edit, a new or deleted file, or a shell command marks the
  graph dirty (`.agent-spec/.graph-dirty`), and the next `stop` rebuilds it in the background, so
  graph queries no longer lag a mid-session add, move or rename until the next session start.
  `sessionEnd` runs `agent-spec-memory.py rotate`. Auto-advancing SDLC gates was considered and
  dropped (HA-004): every gate is a separate human approval. Evidence: `docs/evidence/HA-001.md`.
- **Any project is ready in one command** (HA-005): `bin/agent-spec-ensure.py` registers an
  unregistered or outdated project, builds a missing graph, and reports whether
  `/agent-spec-onboard` is due, as one JSON line. The `agent-spec-raw-code-full` preflight, the
  router and `CURSOR.md` run it, so starting a skill in a new folder sets the harness up.
- **Automations panel** (HA-006): Project › Automations lists every step the harness runs on its
  own, with measured run counts, last status, a run log and an on/off switch for each. The
  switches write `.agent-spec/automation.json`, which the hooks read on their next run. Runs are
  logged to `.agent-spec/metrics/automation.jsonl`.
- **Measured context budget** (CB-001…CB-005): reads Cursor's own `contextTokensUsed` and
  `promptTokenBreakdown` and computes when a new chat pays for itself (the `agent-spec-tokens.py`
  break-even). The `stop` hook suggests `/agent-spec-compact` once per chat when it does
  (`AGENT_SPEC_CONTEXT_NUDGE=0` turns it off). The dashboard gains a Context tab on every request,
  a Context budget panel in Coach, and a context chip on each conversation. The sessionStart
  digest carries the last snapshot's title, files to load and open items again (its parser had
  fallen behind the snapshot format). Fixed: the AF-004 snapshot nudge never fired (marker spent on
  the first stop; a dict compared to an int). Evidence: `docs/evidence/CB-001.md`.
- **preToolUse follows Cursor's harness** (T-057, DEBT-005): Cursor strips a Read's offset/limit
  and reports StrReplace as a whole-file Write before the hook runs, so under Cursor the Read and
  Write nudges and the read hard cap are skipped. The event spine now judges each Cursor Read from
  `tool_output.content_length` against the file size, so Coach › Whole-file reads is measured.
  Evidence: `docs/evidence/T-057.md`.

## 2.0.0 — Phase 2 Platform

**Control Plane v2 & AI-First Realignment**
- **Dashboard UI & Platform API** (D-010–D-022, CP-000–CP-050): React 19 SPA bundled to 103.8 kB gzip
  served via stdlib `http.server` on 127.0.0.1; 5 core spaces (Home, Sessions, Runs, Knowledge, Governance);
  status bar with live hook status, doctor health, graph freshness, and session metrics.
- **Hook Event Spine & Ingest** (AF-001–AF-008): `hooks/cursor-event.py` records raw events to `events.jsonl`;
  ingestor builds requests/steps/subagent runs without Python heuristics.
- **AI Session Review** (AF-003): Evidence-backed session evaluation in `agent-spec-session-review` skill.
- **Self-Learning Flywheel** (L-001, L-002, L-005): Experience records in `experience.jsonl` with reuse tracking
  and measured token reduction; Fact schema v2 with expiration and supersession support.
- **Cursor-Native Orchestration** (O-001–O-020, B-003–B-009): Skill-driven workflows executed via
  `agent-spec-hub-runner` and recorded through `agent-spec-run.py`; live execution of `rca`, `pr-review`,
  `fix-plan`, and `eval` against golden tickets with human gate approvals and deterministic MCP output filtering.


- **Dashboard server** (D-020, S-003): `agent-spec-platform.py serve` — stdlib `http.server` on 127.0.0.1,
  read-only JSON over `platform.db` (`/api/health`, `/api/runs`, `/api/runs/{id}`, `/api/tasks`) and one
  static `ui/index.html`. Loopback `Host` check (403), per-launch token via HttpOnly SameSite=Strict cookie
  or header (401), GET only (405), non-loopback bind refused, CSP + nosniff, no request logging.
- **Session receipts** (T-050): `agent-spec-receipt.py` writes one JSON per Cursor session under
  `.agent-spec/metrics/receipts/` — tokens (marked estimated), tool calls, graph queries, whole-file
  reads over 20 KB, pipeline gate, facts injected. Counts only; no transcript text.
- **Session-end hook** (T-051): `sessionEnd` + `stop` handlers write the receipt and upsert a
  `metrics/daily.jsonl` row; fail-open, `stop` debounced to 30 s. `hooks.json` entries now carry explicit
  timeouts (sessionStart 10 s, others 5 s). Doctor WARNs when the receipt hook is not registered.
- **ROI viewer** (T-055): `agent-spec-roi.py list | rollup | export --csv | serve` (loopback only).
- **Auto-harness rule** (T-052): `CURSOR.md` gains a 406 B "Code change" rule — graph first, declaration,
  failing test first, surgical diff, real test output — without invoking `/agent-spec-implement`.
- **Shared team facts** (T-053): `TEAM_FACTS_REPO` (git URL or directory) or a submodule at
  `.agent-spec/team-facts/`; `agent-spec-memory.py merge-team`; org constraints appear as `[org]` in the digest;
  local facts win; lint covers both; doctor flags unmerged or stale sets.
- **preToolUse hardening** (T-057, DEBT-005): tolerant range-key matching, `Write` with `old_string`/`new_string`
  allowed, richer debug log, `.agent-spec/.hook-debug` marker. Root cause of the live ranged-Read nudge is not yet
  confirmed.
- **Docs** (T-059, DEBT-002): all dangling references fixed; selftest [12] fails on any new one.
- **Onboarding:** agent runs `/agent-spec-onboard` automatically when `.onboarding-needed` exists;
  digest no longer instructs the user to run it manually (2026-10-29).

## 1.1.0 — Phase 1 Stabilize

**Trust**
- **`agent-spec-doctor.py`** (T-005): checks skills, hooks.json, digest JSON, graph age, memory
  index size, registry vs cwd, harness version drift, git auto-index hooks, `team.yaml`, token
  audit, stacked always-on rules. Every FAIL/WARN prints its fix. `--json`, `--strict`, `--line`.
  Runs at the end of `install.sh --register` and as one `doctor:` line in the digest (T-054).
- **Memory lint** (T-001): `agent-spec-memory.py lint` flags duplicate keys (DUP-KEY),
  near-identical bodies (DUP-BODY) and opposing constraints (CONFLICT); `add` warns on overlap.
- **Memory index** (T-002): `memory/INDEX.md`, one line per fact, regenerated by `add`/`prune`
  (`index`, `index --check`). `audit` now measures `INDEX.md` only — fact bodies and archived
  snapshots no longer count against the 8 KB budget.
- **Tech debt register** (T-006): real entries; shipped template no longer carries fake rows.

**Demo CLI**
- **Graph freshness in the digest** (T-003): `graph: fresh | incremental (Nms, K reparsed) |
  stale (lock held | timeout | build failed)`. `graphify-build.py` writes `graph/.status.json` and
  exits 3 on `--quiet` lock contention. `AGENT_SPEC_BUILD_TIMEOUT` (default 3 s).
- **Onboarding nudge** (T-004): install creates `.agent-spec/.onboarding-needed` on first install
  (or while the constitution has template placeholders); digest says ``run `/agent-spec-onboard` now``.

**Tokens**
- **Tool discipline** (T-010): 7 rules in `CURSOR.md` (always-on rule).
- **Optional hard cap** (T-011): `AGENT_SPEC_READ_HARD_CAP_KB=<n>` denies rangeless Reads of n KB+
  every time (default off). `AGENT_SPEC_HOOK_DEBUG=1` logs payload key names to diagnose Cursor's
  real payload; alternate range keys and stringified `tool_input` are handled.
- **Measurement habit** (T-012) in QUICKSTART and `token-efficiency.md`; `audit` exits non-zero on
  findings (CI-ready). Doctor reports the always-on footprint and the context size at which it is under 5 %.
- **Coexistence** (T-013): `audit` and doctor flag a lean style rule (`*-lean.mdc`) Always Apply next to `agent-spec.mdc`.
- **Router skill** (T-014): `agent-spec` SKILL.md 4,543 B → under 3 KB; points at `agent-spec-gate.py status`.

**Developer experience**
- QUICKSTART Day-1 path, graph-freshness table, Windows section, team defaults, adoption checklist (T-020, T-021, T-033, T-034).
- `check-install.sh` and doctor compare the workspace's stamped harness version with `VERSION` (T-022).
- **`install.sh --register-here`** (T-030); `install.ps1 -Register/-RegisterHere` converts paths for Git Bash/WSL.
- Doctor and check-install warn when a workspace predates the `post-rewrite` hook (T-031).
- Optional **`.agent-spec/team.yaml`** (T-032): `java_version`, `node_version`, `sdlc_track`, `default_branch`; digest `team:` line.

**Tests**: `tests/test_memory.py`, `test_digest.py`, `test_pre_tool_use.py`, `test_audit.py`,
`test_doctor.py`; selftest sections [11]–[12]; section numbering fixed.

**Not in 1.1.0**: Slice 1.5 zero-touch items T-050–T-053 and T-055 (receipt, session-end hook,
auto-harness rule, shared facts, ROI viewer); native PowerShell port; no git tag (workspace has no repository).

## 1.0.3

- **SDLC routing:** `/agent-spec-sdlc` 2×2 tracks (fast-track / algorithm / design / full);
  gate 1 `## Complexity` block in tech-spec skill and [`sdlc/02-TECH-SPEC.md`](sdlc/02-TECH-SPEC.md).
- **Skills:** Ported upstream quality improvements (requirements, tech-spec, prd, solid-check,
  snapshot, verbose, webapp-testing, raw-code-full Complexity Override).
- **`agent-spec-skill-creator`:** Imperative SKILL body + [`docs/full-guide.md`](skills/agent-spec-skill-creator/docs/full-guide.md); Cursor-specific eval notes.
- **Docs:** Nine-gate fixes in [`core/PHILOSOPHY.md`](core/PHILOSOPHY.md) and
  [`core/ANTI-PATTERNS.md`](core/ANTI-PATTERNS.md); README restructured (at-a-glance, grouped skills).

## 1.0.2

- **`agent-spec-tokens.py`** is **Cursor-first**: `list`, `session`, `overhead`, `corpus`, etc.
  read `~/.cursor/projects/<slug>/agent-transcripts/` (slug replaces `/` and `.` with `-`).
  Cursor JSONL without `usage` gets chars÷4 estimates; harness tags in user turns feed `overhead`.
- **`--claude`** / **`audit --include-claude`** for legacy Claude Code JSONL and settings scans.

## 1.0.1

- Shipped **`bin/agent-spec-tokens.py`** (upstream `overhead` / `audit` + Claude JSONL
  readers) with **Cursor `audit`** for `.cursor/hooks.json`, rules, skill twins, memory tree.
- **`install.sh --register`** copies tokens into `.agent-spec/bin/`; **`check-install.sh`** verifies it.
- Docs: [token-efficiency.md](docs/token-efficiency.md) two-track measurement; [QUICKSTART.md](docs/QUICKSTART.md)
  hooks troubleshooting; workflow + checklist updates.
- **Not shipped:** upstream `agent-spec-settings.py` (Claude `settings.json` merger).

## 1.0.0 — Cursor-only

- Package brand: **agent-spec** for Cursor only.
- Removed Claude Code / Gemini / Antigravity surfaces (`CLAUDE.md`, `GEMINI.md`,
  `.claude`, output-styles, Claude settings/hooks/bench harness).
- Skills live under `skills/` (flat); install → `~/.cursor/skills/`.
- `./install.sh --register`, `./check-install.sh`, `./uninstall.sh`, Windows `.ps1`.
- Canonical always-on: `CURSOR.md` → `.cursor/rules/agent-spec.mdc`.
- Hooks: `sessionStart` digest + `preToolUse` input discipline (fail-open, marked).
- Subagents → `.cursor/agents/` with `model: inherit`.
- Compact skill: snapshot + new Cursor chat (no Claude `/compact`).
- Upgrade vs preserve contract documented; registry
  `~/.cursor/skills/.agent-spec-projects`.

Upstream measurement docs retained under `docs/token-*.md`.
