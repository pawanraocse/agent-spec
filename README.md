# agent-spec

Makes the Cursor agent work like an engineer who knows your project: it remembers the last
chat, follows your code style, finds files from a code graph instead of reading everything,
and keeps its own notes tidy.

Version **2.2.1** ([`VERSION`](VERSION), [changes](CHANGELOG.md)) · Cursor only · Python 3
standard library, nothing to `pip install`.

| I want to | Go to |
|---|---|
| Set it up | [Set up once](#set-up-once) |
| Use it every day | [Every day](#every-day) |
| See what it does for you, and check it | [How it stays sharp and cheap](#how-it-stays-sharp-and-cheap) |
| Start the dashboard server | [The dashboard server](#the-dashboard-server) |
| Find something from an old chat | [Nothing gets lost](#nothing-gets-lost) |
| Fix a problem | [When something is wrong](#when-something-is-wrong) |

---

## Set up once

You need `python3`, `git` and Cursor. Node.js is optional: with it the installer builds the
dashboard, without it the installer downloads a built one.

**1. Install the skills** (once per computer):

```bash
git clone https://github.com/pawanraocse/agent-spec.git && cd agent-spec && ./install.sh
```

**2. In Cursor settings**, turn on **Hooks**, and check that **Customize → Rules → agent-spec**
says **Always Apply**. Restart Cursor.

**3. Check it:**

```bash
./check-install.sh
```

Windows: open the repo through **Remote-WSL**, or use Git Bash. Cursor does not run the hooks
when a WSL folder is opened as `\\wsl.localhost\...`. More: [QUICKSTART › Windows](docs/QUICKSTART.md#windows).

---

## Every day

Open any project in Cursor and type:

```
/agent-spec-raw-code
```

Then ask for what you need. That is the only command you have to remember.

**The first time in a project** it sets everything up: rules and hooks, the code graph, the
database, and a short onboarding in which the agent reads the main files and writes down how the
project works. Expect the first chat to take a few minutes longer.

**After that, all of this runs by itself:**

| What | When | Switch it off |
|---|---|---|
| Start each chat with a short digest: last chat, open items, key facts, code style | Chat starts | Hooks in Cursor settings |
| Keep the code graph current | Chat starts, after edits, on `git pull` and branch switch | `graph-refresh` |
| Record your request, what was tried, errors and next steps | Every turn | `AGENT_SPEC_THREAD=0` |
| Learn your standing instructions and corrections | Chat ends | `learn-directives` |
| Merge, shorten and archive old notes | Chat ends | `memory-hygiene`, `learn-consolidate` |
| Load everything into the database | Chat ends | `db-ingest` |
| Update the project after you update agent-spec | Chat ends | `register` |

If a chat never ends cleanly, the same upkeep runs at the next chat start once a day has passed.
Names in the last column are switches on the dashboard's **Automations** page;
`AGENT_SPEC_UPKEEP=0` turns off all the chat-end work. To see what ran last:

```bash
python3 .agent-spec/bin/agent-spec-upkeep.py --status
```

### Other commands worth knowing

| Command | Use it to |
|---|---|
| `/agent-spec-investigate` | Find the cause of a bug before changing code |
| `/agent-spec-ask <question>` | Ask why something is the way it is, with sources |
| `/agent-spec-remember` | Save one fact about the project right now |
| `/agent-spec-snapshot` | Write a fuller summary of this chat before you stop |
| `/agent-spec-compact` | Save state and move to a fresh chat when this one gets long |
| `/agent-spec-review` | Review a change |
| `/agent-spec-sdlc` | Take a larger feature through requirements, design, build and test, one gate at a time |
| `/agent-spec-verbose` | Get longer explanations |

There are 35 in total, listed in [skills/README.md](skills/README.md). Not sure which one? `/agent-spec` picks.

---

## How it stays sharp and cheap

A chat re-sends everything in it on every turn, so the cheapest token is the one that never enters.
Each part below keeps something out of the chat, or stops the agent from working it out twice.

| Part | What it does | See it yourself |
|---|---|---|
| **Handoff** | The hooks write down each turn: your exact words, what was tried, errors, what is next. A new chat picks up from there, so you can start fresh instead of dragging a long chat along | `agent-spec-thread.py show` |
| **Digest** | One short block at chat start replaces re-reading notes and project docs. Facts about the files you are changing come first | `agent-spec-digest.py` |
| **Code graph** | "Who uses this?" is answered from an index, not by opening files | `graphify-cli.py query --file <path>` |
| **Snapshots** | A fuller summary when you ask for one. Old ones are compressed and stay searchable | `agent-spec-memory.py search <words>` |
| **Self-learning** | Your standing instructions, your corrections and the measured code style reach the next chat | `agent-spec-memory.py list` |
| **Consolidation** | Merges duplicate facts and archives unused ones. A merge that drops one of its facts is refused, and every change can be undone | `agent-spec-memory.py consolidate --undo <id>`, or `restore <id>` for an archived fact |
| **SQLite database** | Code, docs, facts and past chats in one local index, searched by word, and by meaning too once you turn on a local embedding model (`AGENT_SPEC_EMBED`). Answers come with file and line | `agent-spec-platform.py search "<question>"` |
| **Orchestration** | Scales the work to the question: no tools for a simple one, a graph lookup for code, a subagent for a wide search or a full test run, so only its result enters your chat | `/agent-spec-raw-code` |

The scripts are in `.agent-spec/bin/`; run them from the project folder, for example
`python3 .agent-spec/bin/agent-spec-thread.py show`.

---

## The dashboard server

Shows your chats, what each one cost, the code graph, the project's memory, and the switches above.
It runs on your computer only and needs no account.

**Start it** from a project you have already used agent-spec in:

```bash
python3 .agent-spec/bin/agent-spec-platform.py serve
```

It prints a link such as `http://127.0.0.1:8765/?token=...`. **Open that whole link**: without the
token the page refuses to load. The token changes on every start. Stop the server with `Ctrl-C`.

| You want | Add |
|---|---|
| Another port, because 8765 is taken | `--port 8770` |
| A link you can bookmark, with no token | `--no-token` |
| Another project | `--project /path/to/project` |

You do not need the server running to work. Data is collected either way, and the page catches up
when you start it.

- **The page says the UI is missing:** run `./install.sh` in the agent-spec folder, then start again.
- **The page is empty:** chat once in Cursor with Hooks on. For sample data, run
  `bash examples/mesh-demo/demo-setup.sh` in the agent-spec folder.
- **No Cursor plan:** `python3 bin/agent-spec-live.py --project <folder>` runs the same harness on a
  free local Ollama model.

---

## Nothing gets lost

Every chat keeps a record in `.agent-spec/sessions/`, written by the hooks on every turn, so it
survives a crash. It holds your exact words, what was tried and the result, errors, decisions, and
what is open or next. The next chat starts from it; you do not have to say "continue".

The digest shows only the newest part, to keep chats cheap. The rest is kept, not deleted: long
lists spill into a history file, old chats move to an archive, old summaries are compressed.

**Search everything** (saved facts, all earlier chats, all summaries):

```bash
python3 .agent-spec/bin/agent-spec-memory.py search "login timeout"
```

**See one chat in full**, including every prompt you typed:

```bash
python3 .agent-spec/bin/agent-spec-thread.py show --all
```

`agent-spec-thread.py list` shows all chats; add `--id <chat>` to `show` to pick one.

Two limits. The record needs Cursor's Hooks to be on. And all of it is on your computer:
`.agent-spec/` is not committed to git, so a new laptop starts empty.

---

## What it learns

| It learns | From | Where you see it |
|---|---|---|
| **Code style**: indent, quotes, naming, type hints, test layout | Counting your actual code on every graph build. It reports a pattern only when at least 75% of the code follows it, and corrects itself when the code changes | The "match this project's style" line in the digest; `.agent-spec/graph/CONVENTIONS.md` |
| **Architecture**: modules, layers, what depends on what | The code graph | `/agent-spec-query-graph`; `.agent-spec/ARCHITECT-CONTEXT.md` |
| **Your instructions** | "From now on…", "in this repo…", "we always…", or the same "always/never…" in two chats. Saved in your own words | Memory page |
| **Your corrections** | "No, use X", "you removed the export", "still fails" | Proposals page, after a model has turned them into a fact |
| **Repeated trouble** | The same failing command or missing file in two or more chats | Proposals page |

**It saves only what helps later.** At a handoff the agent marks what a later chat would get wrong without
it: a rule, a decision and why, a trap. Progress, to-dos and repeats stay in the session notes, where
search still finds them.

**It stays small.** At 70 active facts a cleanup starts by itself: similar facts are merged, redundant
ones retired, and facts older than two weeks that never matched any work are archived until 40 are left.
New facts, facts that have proved useful, hard rules and your own instructions go last, and only as many as it
takes to get back under 70. Archived facts still turn up in search, and
`agent-spec-memory.py restore <id>` brings one back for good.

Merging needs a model: Cursor's command-line agent or a local Ollama. Without one, archiving still
keeps the count down. The model is not trusted blindly: a merge must keep every "never" and "not",
every name in backticks and at least 40% of each fact's key words, or it is refused. A small local
model has to keep 60%, and can only *suggest* removing a fact.

Wrong fact? Remove it on the Memory page, or with `agent-spec-memory.py forget <id>`.

---

## When something is wrong

Run the doctor in your project. It checks everything and prints the command that fixes each problem:

```bash
python3 .agent-spec/bin/agent-spec-doctor.py
```

| You see | Do |
|---|---|
| The agent does not know about the last chat | Turn Hooks on in Cursor settings and open a new chat |
| `ONBOARDING NEEDED` in the first lines of a chat | Nothing. The agent does it. If it does not, type `/agent-spec-onboard` |
| `graph: stale` | Nothing; the next chat is current. If it stays, run `./.agent-spec/bin/agent-spec-index` |
| Commands like `/agent-spec-raw-code` are missing | Run `./install.sh` in the agent-spec folder and restart Cursor |

---

## Update and uninstall

```bash
git pull && ./install.sh
```

Run it in the agent-spec folder. It updates the skills and every project you have used; a project it
misses updates itself at the end of its next chat. Your memory, chat history and onboarding documents
are kept.

| Command | Removes |
|---|---|
| `./uninstall.sh` | The skills |
| `./uninstall.sh --unregister <project>` | One project's rules and hooks |
| `./uninstall.sh --full` | Both, everywhere |

None of them deletes a project's `.agent-spec/` folder. To set a project up from the command line,
before opening it in Cursor: `./install.sh --register <project>`. All options:
[QUICKSTART](docs/QUICKSTART.md).

---

## What it saves

About 92% of a long chat is tool output and 8% is the agent's text, so the savings come from
reading less:

| Instead of | Use | Measured |
|---|---|---|
| Continuing a very long chat | A fresh context | 480,083 → 53,191 and 308,223 → 46,101 tokens, in the two chats measured |
| Opening a file to see who uses it | A graph query | 15,442 → 384 bytes, the middle value over this repo's 124 code files of 8 KB or more |
| A wide search inside the chat | A search subagent | 42 searches and file reads stayed out; a 3.7 KB answer came back (one Cursor chat) |
| Re-reading notes at the start of each chat | The digest | about 3.4 KB, plus a 2.6 KB rule: roughly 1,500 tokens in all |

**On whole tasks it depends on the task.** A small test of November 2026 (an older version, on Claude
Code, about 1.5 repeats per task) compared the cost with and without agent-spec:

| Task | Cost with agent-spec |
|---|---|
| "What breaks if I change this?" questions | 18% to 33% lower |
| Short edits | 11% higher |
| All seven tasks together | 3.8% higher |

So expect savings from structural questions, long chats and work that spans several days, and a small
overhead on quick edits. Not measured yet: whole tasks in Cursor itself, and a whole team. Method and
raw numbers: [the November test](docs/evidence/REVIEW-2026-11-21.md) and
[docs/archive/token-efficiency.md](docs/archive/token-efficiency.md).
To measure your own chats:

```bash
python3 .agent-spec/bin/agent-spec-tokens.py list
```

---

## More

| Document | Read it for |
|---|---|
| [docs/QUICKSTART.md](docs/QUICKSTART.md) | Install options, Windows, team defaults, adoption checklist |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | How each part works, security, every setting |
| [docs/MASTER-PLAN.md](docs/MASTER-PLAN.md) · [todo-plan.md](todo-plan.md) | Strategy and open tasks |

**Working on agent-spec itself:** edit `skills/`, `bin/`, `hooks/` or `CURSOR.md`, run
`./bin/agent-spec-check-all.sh`, then `./install.sh`. Raise `VERSION` when a change must reach
projects that are already set up. `bin/agent-spec-livetest.py` runs 18 end-to-end cases on local
Ollama models.
