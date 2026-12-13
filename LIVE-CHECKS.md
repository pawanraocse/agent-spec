# Live checks — what is left, how to run it, where the result goes

The rows still open in [todo-plan.md](todo-plan.md) cannot be closed from the build machine. They
need a live Cursor chat, a Cursor plan with usage left, the demo machine, a person new to the
project, or the first CI run. This file says how to run each one and how to send the result
back. The rows themselves are closed only in `todo-plan.md`, from the evidence you send.

| Order | ID | Check | Needs | Time |
|-------|----|-------|-------|------|
| 1 | H-042 | First CI run of the install matrix | GitHub web access | 5 min |
| 2 | H-005 | Injected facts on the Impact tab, in a live chat | Cursor with Hooks on | 15 min |
| 3 | H-050 | Head-to-head benchmark in real Cursor | Cursor plan with usage left (bills 24 requests per repeat) | 30–60 min |
| 4 | H-053 | Two timed dry runs of the demo | The demo machine, network off, the presenter | 2 × 10 min |
| 5 | H-045 | Fresh-user test | A person new to the project, a clean machine | 15 min |
| — | T-042 | Release v3.0.0 | M0–M4 closed first; done from the build machine | — |

## Once, on the Cursor machine

```bash
git clone https://github.com/pawanraocse/agent-spec.git && cd agent-spec   # or: git pull
./install.sh
./check-install.sh
```

On Windows, open the folder through the **Remote-WSL** window. Hooks fire only there. Turn on
**Hooks** in Cursor Settings. Use the **Auto** model, because Composer is locked on the Free plan.

## How a result is stored

After each check, run the collector from the `agent-spec` clone:

```bash
python3 bin/agent-spec-live-results.py <ID> --project <folder the check ran in> --attach <screenshots and logs>
```

It writes `live-results/<date>-<ID>/` with:

| File | What it holds |
|------|---------------|
| `RESULT.md` | The checklist for that ID with a verdict line. **You fill this in.** |
| `env.json` | OS, Python, package commit, `cursor-agent` and `cursor` versions, install root |
| artifacts | Collected for the ID: hook rows and dashboard API answers (H-005), `check-install.sh` output (H-042), bench results (H-050) |
| `missing.txt` | Anything it could not collect, and why. Present only when something is missing |
| attachments | Every `--attach` file. Text files are redacted for secrets |

Running it again on the same day adds to the same folder and keeps your `RESULT.md`.

## 1. H-042 — first CI run of the install matrix

Windows Git Bash and WSL were already checked by hand ([evidence](docs/evidence/H-042.md)).
What is still owed is the first run of `.github/workflows/ci.yml` after a push.

1. Open <https://github.com/pawanraocse/agent-spec/actions> and find the newest `ci` run on `main`.
2. Note the result of each job (`python` and `install` on ubuntu and macos, `install-windows`, `ui`)
   and copy the run URL.
3. If a job failed, save its log as a file. Either download it from the run page, or run
   `gh run view <run id> --log-failed > ci-failed.log`.

```bash
python3 bin/agent-spec-live-results.py H-042 --attach ci-failed.log   # drop --attach when all jobs passed
```

Fill in the run URL and the per-job results in `RESULT.md`.

## 2. H-005 — injected facts on the Impact tab

1. Build the demo hub. It is registered with the harness and already has facts:

   ```bash
   bash examples/mesh-demo/demo-setup.sh ~/aspec-demo
   ```

2. In Cursor, open the folder `~/aspec-demo/orders-api` (Remote-WSL window on Windows) and
   start a **new chat**. Ask: `Where are the order routes defined, and who calls them?` Wait for
   the answer.
3. Start the dashboard in a terminal and leave it running:

   ```bash
   cd ~/aspec-demo/orders-api && ./.agent-spec/bin/agent-spec-roi.py serve
   ```

4. Open <http://127.0.0.1:8765>, go to **Sessions**, open the newest chat (the one from step 2,
   not `conv-recorded-1`), and open its **Impact** tab. Take a screenshot.
5. With the dashboard still running, go back to the `agent-spec` clone:

   ```bash
   python3 bin/agent-spec-live-results.py H-005 --project ~/aspec-demo/orders-api --attach ~/impact.png
   ```

**Pass:** the Impact tab lists at least one injected fact subject (for example "routes are a
public contract"), and its digest byte count is not 0.

## 3. H-050 — head-to-head benchmark in real Cursor

This is billed to the Cursor account. One repeat is 24 agent requests (3 tasks × 4 turns × 2
arms). The run stops with exit 3 at the first usage-limit or login error, so it never records
zeros. Full background is in [docs/archive/LIVE-TESTING.md](docs/archive/LIVE-TESTING.md).

From the `agent-spec` clone:

```bash
cursor-agent login
python3 bin/agent-spec-cursor-bench.py --only savings 2>&1 | tee bench-smoke.log
python3 bin/agent-spec-cursor-bench.py --repeat 2 2>&1 | tee bench.log
python3 bin/agent-spec-live-results.py H-050 --attach bench-smoke.log bench.log
```

The first command is a smoke run of 8 requests. Run the full one only when it passes. Add
`--model <name>` to both to pin a model (`cursor-agent --list-models`).

In `RESULT.md`, copy the line `Skill file read seen in N of M`. If N is 0 and both arms show
identical numbers, the skill probably never loaded. Say so rather than calling it a result.

## 4. H-053 — two timed dry runs by the presenter

On the demo machine, with Wi-Fi off:

```bash
python3 examples/mesh-demo/demo-dryrun.py --runs 1 2>&1 | tee dryrun1.log
```

This checks that every beat works, offline. Then the presenter gives the talk in
[demo.md](demo.md) against a timer, with nobody helping, and you note any beat that stalls.
Fix what broke and repeat both steps as run 2 (`dryrun2.log`).

```bash
python3 bin/agent-spec-live-results.py H-053 --attach dryrun1.log dryrun2.log
```

**Pass:** both runs finish within 5 minutes with no failed beat. Run 2 must come after run 1's
fixes.

## 5. H-045 — fresh-user test

You need a person who has not seen the project, and a clean machine or a fresh user account. A
new WSL distro works: `wsl --install -d Ubuntu-24.04`. Give them only the repository URL. Start
a timer when they open `README.md` and stop it at their first dashboard view. Do not help. Write
down every place they hesitate or go wrong: the step, what they expected, and what happened.

```bash
python3 bin/agent-spec-live-results.py H-045 --project "$(pwd)"
```

**Pass:** under 10 minutes. Every stumble is still reported, even on a pass. Each one becomes a
README or QUICKSTART fix.

## Sharing the results

Before sharing, read `RESULT.md` and the `tail-*.jsonl` files. They hold the last hook rows,
including the commands the chat ran. Secrets are redacted, but the rest is not. Then push a
branch. Never push to `main`:

```bash
git checkout -b live-results-$(date +%F)
git add live-results && git commit -m "Live check results"
git push -u origin HEAD
```

Then say "live results pushed on `live-results-<date>`". Each result is written up in
`docs/evidence/<ID>.md`, and the row is closed in `todo-plan.md`. Without push access, run
`tar czf live-results.tgz live-results` and send the archive instead.
