# agent-spec

Makes the Cursor agent work like an engineer who knows your project: it remembers the last
chat, follows your code style, finds files from a code graph instead of reading everything,
and keeps its own notes tidy.

Version **2.2.0** ([`VERSION`](VERSION), [changes](CHANGELOG.md)) · Cursor only · Python 3
standard library, nothing to `pip install`.

| I want to | Go to |
|---|---|
| Set it up | [Set up once](#set-up-once) |
| Use it every day | [Every day](#every-day) |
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

**It stays small.** The target is 40 active facts. Over that, duplicates are merged, and facts older
than two weeks that never matched any work are archived, at most 10 at a time. Archived facts still
turn up in search, and `agent-spec-memory.py restore <id>` brings one back for good. Hard rules
(constraints) and facts that have proved useful are never archived for space, so a project with many
of those can stay above 40.

Merging needs a model: Cursor's command-line agent or a local Ollama. Without one, archiving still
keeps the count down. A small local model may merge facts but can only *suggest* removing one.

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
reading less. These are single measurements, not averages:

| Instead of | Use | Measured |
|---|---|---|
| Continuing a very long chat | `/agent-spec-compact`, then a new chat | 480,083 → 53,191 tokens of context |
| Reading a whole file to find its callers | A graph query | 35,966 → 152 bytes |
| Re-reading notes at the start of each chat | The digest | about 3 KB, once per chat |

Not yet measured: the graph against Cursor's own search on full tasks, and cost across a whole
team. Method and raw numbers: [docs/archive/token-efficiency.md](docs/archive/token-efficiency.md).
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
