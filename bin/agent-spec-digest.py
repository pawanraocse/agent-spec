#!/usr/bin/env python3
"""Print a compact project digest for the SessionStart hook.

The session-start protocol used to tell the agent to open four files. That cost
several thousand tokens before any work began, every single session. This reads the
same files once, outside the model, and emits only the facts a session actually
starts from. Everything else stays queryable on demand through graphify-cli.

Output is capped: a digest that grows without bound is the problem it was written to
solve. Prints nothing at all when there is no .agent-spec/ directory, so the hook is
silent in projects that do not use the framework.
"""
import json
import os
import re
import subprocess
import sys

ROOT = os.getcwd()
SPEC = os.path.join(ROOT, ".agent-spec")
MAX_BYTES = 2600


def read(path, limit=None):
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read(limit) if limit else fh.read()
    except OSError:
        return ""


def load_json(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


RESUME_CAP = 600  # bytes of the digest spent on warm resume; the full snapshot costs ~9 KB to read
DATED_SECTION = re.compile(r"^## (\d{4}-\d{2}-\d{2}.*)$", re.M)


HEADING_ALIASES = {
    "Open": ("Open", "Open items", "Still open", "Next"),
    "Load next session": ("Load next session", "Files to load", "Load"),
}


def _bullets(body, heading, limit):
    """The first `limit` items under a heading, bold markers stripped.

    Snapshots are written by a model, so the heading comes in three shapes: `### Open`,
    a bold lead-in (`**Open.**` with bullets below), or an inline label
    (`Files to load: a, b`). A bullet that wraps onto indented lines is joined back into
    one item, so the digest never cuts an open item mid-sentence at a line break.
    """
    names = "|".join(re.escape(n) for n in HEADING_ALIASES.get(heading, (heading,)))
    m = re.search(r"^(?:###\s+|\*\*)(?:%s)\b[^\n]*$|^(?:%s)\s*:\s*(.+)$" % (names, names),
                  body, re.M | re.I)
    if not m:
        return []
    if m.group(1):  # inline label: the rest of the paragraph is the one item
        para = [m.group(1).strip()]
        for line in body[m.end():].splitlines()[1:]:
            if not line.strip() or re.match(r"^(#|[-*] |\*\*)", line.strip()):
                break
            para.append(line.strip())
        return [" ".join(para).replace("**", "")][:limit]
    head = m.group(0)
    lead = re.sub(r"^\*\*[^*]*\*\*\s*", "", head) if head.startswith("**") else ""
    out = [lead.replace("**", "")] if lead.strip() else []
    joinable = bool(out)  # the next plain line continues the last item
    saw_bullet = False
    for line in body[m.end():].splitlines()[1:]:
        stripped = line.strip()
        if re.match(r"^(###|## |\*\*)", line):
            break
        if not stripped:
            joinable = False
            continue
        bullet = re.match(r"^([-*]|\d+\.) ", stripped)
        if not bullet and not joinable and saw_bullet:
            break  # a paragraph after the list is the next topic, not another item
        saw_bullet = saw_bullet or bool(bullet)
        if bullet or not joinable:
            if len(out) >= limit:
                break
            out.append(re.sub(r"^([-*]|\d+\.)\s+", "", stripped).replace("**", ""))
        else:
            out[-1] += " " + stripped.replace("**", "")
        joinable = True
    return out[:limit]


CLAUSE_ENDS = (". ", "; ", ": ", " — ")


def _clip_text(text, cap):
    """`text` within `cap` chars, cut at the last sentence or clause end (H-066), else at a word end.

    A clause end in the first half of the cap is too early to keep, so the word end wins there.
    The same rule cuts fact rule lines in agent-spec-memory.py (`rule_line`); both scripts are
    installed standalone, so neither imports the other.
    """
    if len(text) <= cap:
        return text
    cut = text[:cap - 1]
    end = max(cut.rfind(sep) + (1 if sep[0] in ".;:" else 0) for sep in CLAUSE_ENDS)
    if end >= cap // 2:
        cut = cut[:end]
    elif text[cap - 1] != " " and " " in cut:
        cut = cut[:cut.rfind(" ")]
    return cut.rstrip(" ,;:—-") + "…"


def resume_lines():
    """Warm resume (P4-009): the newest dated snapshot section's title, open items and the
    files it says to load, so a new chat does not open SESSION-SNAPSHOT.md to find them.

    Snapshots append dated `## YYYY-MM-DD …` sections before `## Archived sections`; the
    newest is the last dated heading in the file. Returns [] for the older format.
    """
    text = read(os.path.join(SPEC, "SESSION-SNAPSHOT.md"))
    heads = list(DATED_SECTION.finditer(text or ""))
    if not heads:
        return []
    last = heads[-1]
    end = re.search(r"^## ", text[last.end():], re.M)
    body = text[last.end(): last.end() + end.start()] if end else text[last.end():]
    lines = ["last session: " + _clip_text(last.group(1).strip(), 150)]
    load = _bullets(body, "Load next session", 1)
    if load:  # the files to open beat a third open item when the cap bites
        lines.append("  load: " + _clip_text(load[0], 200))
    for item in _bullets(body, "Open", 3):
        lines.append("  open: " + _clip_text(item, 140))
    out, used = [], 0
    for line in lines:
        if used + len(line) + 1 > RESUME_CAP:
            break
        out.append(line)
        used += len(line) + 1
    return out


def thread_lines():
    """The resume block from the last chat's thread record (agent-spec-thread.py): its intent
    verbatim, state, next step, open items, errors and attempts, updated by the hooks at every
    turn. [] when no thread exists (no hooks yet, or an older install): the digest then falls
    back to the newest snapshot section."""
    sibling = os.path.join(os.path.dirname(os.path.abspath(__file__)), "agent-spec-thread.py")
    for path in (os.path.join(SPEC, "bin", "agent-spec-thread.py"), sibling):
        if not os.path.isfile(path):
            continue
        try:
            import importlib.util
            spec = importlib.util.spec_from_file_location("agent_spec_thread", path)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod.digest_block(ROOT)
        except Exception:
            return []
    return []


def last_snapshot_summary():
    """The most recent snapshot's summary — snapshots append, so take the last section."""
    text = read(os.path.join(SPEC, "SESSION-SNAPSHOT.md"))
    if not text:
        return ""
    sections = text.split("\n# Session Snapshot")
    latest = sections[-1]
    lines = []
    capture = False
    for line in latest.split("\n"):
        if line.startswith("## Session Summary"):
            capture = True
            continue
        if capture:
            if line.startswith("## "):
                break
            if line.strip():
                lines.append(line.strip())
        if len(lines) >= 3:
            break
    return " ".join(lines)[:240]


NO_PIPELINE = "no SDLC pipeline in flight"


def gate():
    state = load_json(os.path.join(SPEC, "sdlc", "STATE.json"))
    if state:
        return "gate %s %s — feature: %s" % (
            state.get("gate", "?"),
            state.get("gate_name", ""),
            state.get("feature", "unnamed"),
        )
    text = read(os.path.join(SPEC, "SESSION-SNAPSHOT.md"))
    for line in text.split("\n"):
        if line.startswith("Gate "):
            return line.strip()
    return NO_PIPELINE


def graph_line():
    graph = load_json(os.path.join(SPEC, "graph", "knowledge-graph.json"))
    if not graph:
        return "graph: not built — run ./.agent-spec/bin/agent-spec-index"
    stats = graph.get("stats", {})
    hot = ", ".join(n for n, _ in stats.get("most_depended", [])[:3])
    # Edge and cycle counts change no next step; `graphify-cli.py stats` and `cycles` have them.
    line = "stack: %s | %s files" % (graph.get("stack", "unknown"), stats.get("files", len(graph.get("nodes", []))))
    line += "\nmost depended on: " + hot if hot else ""
    status = load_json(os.path.join(SPEC, "graph", ".status.json")) or {}
    # The last build's git state lives in .status.json; the committed graph keeps the git
    # block from its last structural change, so it is only the fallback.
    where = git_label((status.get("git") if isinstance(status, dict) else None) or graph.get("git"))
    if where:
        line += "\ngraph reflects: " + where
    fail = status.get("last_failure") if isinstance(status, dict) else None
    if status.get("state") == "failed" and isinstance(fail, dict):
        line += "\ngraph: last build FAILED at %s — %s | fix: %s" % (
            str(fail.get("finished", "?"))[:16], fail.get("error") or "?", REBUILD_HINT)
    return line


def mesh_line():
    """H-012: mesh members whose HEAD moved since the mesh build; "" when none or no mesh."""
    manifest = load_json(os.path.join(SPEC, "mesh.json"))
    if not isinstance(manifest, dict):
        return ""
    moved = []
    for r in (manifest.get("repos") or [])[:20]:
        if not isinstance(r, dict) or not r.get("head_sha") or not os.path.isdir(r.get("path") or ""):
            continue
        try:
            head = subprocess.run(["git", "-C", r["path"], "rev-parse", "HEAD"], capture_output=True,
                                  text=True, timeout=2).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            continue
        if head and head != r["head_sha"]:
            moved.append(r.get("repo_id") or r["path"])
    if not moved:
        return ""
    return ("mesh: %s moved since the mesh build; cross-repo edges may be stale | fix: "
            "./.agent-spec/bin/graphify-mesh.py build" % ", ".join(moved))


def git_label(g):
    """`main @ 1a2b3c4 (dirty)`; a merge or rebase in progress is called out, not hidden (H-011)."""
    if not isinstance(g, dict) or not g.get("head_sha"):
        return ""
    label = "%s @ %s" % (g.get("branch") or "?", g["head_sha"][:7])
    if g.get("dirty"):
        label += " (uncommitted changes)"
    if g.get("operation"):
        label += " — built during a %s%s; structure may be mid-change" % (
            g["operation"], " with %d conflicted file(s)" % g["conflicts"] if g.get("conflicts") else "")
    try:
        head = subprocess.run(["git", "-C", ROOT, "rev-parse", "HEAD"], capture_output=True,
                              text=True, timeout=2).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        head = ""
    if head and head != g["head_sha"]:
        label += " — HEAD is now %s; graph lags until the next build" % head[:7]
    return label


ONBOARD_DRIFT_FILES = 25  # files changed since onboarding before the digest says the docs lag


def onboard_drift_line():
    """Onboarding docs written on another branch, or this many files ago; "" when current or
    never stamped (stamped by `agent-spec-memory.py onboard-done`). A measured fact only:
    whether to re-onboard is the model's call."""
    stamp = load_json(os.path.join(SPEC, ".onboarded.json"))
    if not isinstance(stamp, dict) or not stamp.get("head_sha"):
        return ""

    def git(*args):
        """stdout, or None on a non-zero exit. Raises LookupError when git could not answer
        (missing, timed out): unknown is reported as nothing, never as a claim about history."""
        try:
            res = subprocess.run(["git", "-C", ROOT] + list(args), capture_output=True,
                                 text=True, timeout=2)
        except (OSError, subprocess.SubprocessError):
            raise LookupError
        return res.stdout if res.returncode == 0 else None

    try:
        head = (git("rev-parse", "HEAD") or "").strip()
        if not head or head == stamp["head_sha"]:
            return ""
        branch = (git("symbolic-ref", "--short", "-q", "HEAD") or "").strip() or "(detached)"
        known = git("cat-file", "-e", stamp["head_sha"] + "^{commit}") is not None
        diff = git("diff", "--name-only", stamp["head_sha"], "HEAD") if known else None
    except LookupError:
        return ""
    where = "%s @ %s" % (stamp.get("branch") or "?", stamp["head_sha"][:7])
    if not known:
        drift = "that commit is no longer in this history"
    elif diff is None:
        return ""
    else:
        changed = len([p for p in diff.splitlines() if p])
        if changed < ONBOARD_DRIFT_FILES and branch == stamp.get("branch"):
            return ""
        drift = "%d file(s) differ from %s @ %s" % (changed, branch, head[:7])
    return ("onboarding docs describe %s; %s | fix if structure moved: `/agent-spec-onboard`"
            % (where, drift))


def remembered():
    """Facts recorded with agent-spec-memory. Bounded by that tool, not by this one."""
    sibling = os.path.join(os.path.dirname(os.path.abspath(__file__)), "agent-spec-memory.py")
    for script in (os.path.join(SPEC, "bin", "agent-spec-memory.py"), sibling):
        if not os.path.exists(script):
            continue
        try:
            out = subprocess.run([sys.executable, script, "digest"], cwd=ROOT,
                                 capture_output=True, text=True, timeout=5)
        except (OSError, subprocess.SubprocessError):
            return ""
        return out.stdout.strip()
    return ""


REBUILD_HINT = "./.agent-spec/bin/agent-spec-index"
BUILD_LOCK_EXIT = 3  # graphify-build.py --quiet exits with this when another build holds the lock


def ensure_fresh_graph():
    """Ensure knowledge-graph.json is fresh before assembling digest; return its state.

    Runs a cache-backed incremental build (<100ms) on session start so uncommitted
    local file additions, edits, or deletes on the same branch are immediately reflected
    without manual indexing. Guaranteed fail-open with a timeout (default 3s,
    AGENT_SPEC_BUILD_TIMEOUT) and process concurrency locking.

    Returns a short label for the digest: "fresh", "incremental (42ms, 3 reparsed)",
    "stale (lock held ...)", "stale (timeout ...)", "stale (build failed ...)", or ""
    when there is no builder to ask.
    """
    if not os.path.isdir(SPEC):
        return ""

    candidates = [
        os.path.join(SPEC, "bin", "graphify-build.py"),
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "graphify-build.py"),
    ]
    builder = next((b for b in candidates if os.path.isfile(b)), None)
    if not builder:
        return ""

    try:
        timeout = float(os.environ.get("AGENT_SPEC_BUILD_TIMEOUT", "3"))
    except ValueError:
        timeout = 3.0
    # Detached, so a build that outlives the timeout keeps going and the next chat finds it
    # done (its lock turns any overlapping run into exit 3) instead of starting over (gap 4).
    try:
        proc = subprocess.Popen([sys.executable, builder, "--quiet"], cwd=ROOT,
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, start_new_session=True)
    except Exception:
        return "stale (build did not run — run %s)" % REBUILD_HINT
    try:
        returncode = proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        return ("stale (timeout %gs — still building in the background, the next chat sees it; "
                "or run %s)" % (timeout, REBUILD_HINT))

    if returncode == BUILD_LOCK_EXIT:
        return "stale (lock held — another build is running; graph may lag a moment)"
    if returncode != 0:
        return "stale (build failed — run %s)" % REBUILD_HINT
    status = load_json(os.path.join(SPEC, "graph", ".status.json")) or {}
    if not status.get("reparsed"):
        return "fresh"
    return "incremental (%sms, %s reparsed)" % (status.get("duration_ms", "?"), status["reparsed"])


TEAM_KEYS = {
    "java_version": lambda v: re.fullmatch(r"\d+(\.\d+)*", v) is not None,
    "node_version": lambda v: re.fullmatch(r"\d+(\.\d+)*", v) is not None,
    "sdlc_track": lambda v: v in ("fast-track", "algorithm", "design", "full"),
    "default_branch": lambda v: re.fullmatch(r"[\w./-]+", v) is not None,
}


def parse_team_yaml(text):
    """Flat `key: value` subset (stdlib only). Returns (valid {key: value}, [error strings]).

    Unknown keys, malformed lines and invalid values are reported, never injected: a
    typo in team defaults must not become an instruction in every session.
    """
    valid, errors = {}, []
    for n, raw in enumerate(text.split("\n"), 1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if ":" not in line:
            errors.append("line %d: not 'key: value'" % n)
            continue
        key, value = (p.strip().strip("'\"") for p in line.split(":", 1))
        check = TEAM_KEYS.get(key)
        if check is None:
            errors.append("line %d: unknown key '%s'" % (n, key))
        elif not check(value):
            errors.append("line %d: invalid value for %s" % (n, key))
        else:
            valid[key] = value
    return valid, errors


def team_line():
    text = read(os.path.join(SPEC, "team.yaml"))
    if not text:
        return ""
    valid, _ = parse_team_yaml(text)
    if not valid:
        return ""
    return "team: " + " ".join("%s=%s" % kv for kv in valid.items())


def doctor_line():
    """One line from the doctor's quick mode; empty when the doctor is not installed."""
    candidates = [
        os.path.join(SPEC, "bin", "agent-spec-doctor.py"),
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "agent-spec-doctor.py"),
    ]
    script = next((c for c in candidates if os.path.isfile(c)), None)
    if not script:
        return ""
    try:
        out = subprocess.run([sys.executable, script, "--line"], cwd=ROOT,
                             capture_output=True, text=True, timeout=2)
    except Exception:
        return ""
    return out.stdout.strip()[:200]


def style_line():
    """How this project's code is written, measured by the last graph build (bin/aspec_style.py)."""
    try:
        with open(os.path.join(SPEC, "graph", "style.json"), encoding="utf-8") as fh:
            return " ".join(str(json.load(fh).get("line") or "").split())[:240]
    except (OSError, ValueError, AttributeError):
        return ""


RESEARCH_DEFAULT_DAYS = 14


def research_line(today=None):
    """`research due` once the newest .agent-spec/research/<YYYY-MM-DD>.md is `every_days` old.

    Opt-in: silent until the first `/agent-spec-hub-runner research` run creates the folder, and
    silent when the dashboard lists `research-nudge` as disabled. Fail-open: any error is silence."""
    import datetime
    folder = os.path.join(SPEC, "research")
    try:
        with open(os.path.join(SPEC, "automation.json"), encoding="utf-8") as fh:
            if "research-nudge" in (json.load(fh).get("disabled") or []):
                return ""
    except (OSError, ValueError, AttributeError, TypeError):
        pass
    try:
        dates = sorted(n[:10] for n in os.listdir(folder) if re.match(r"^\d{4}-\d{2}-\d{2}\.md$", n))
    except OSError:
        return ""
    if not dates:
        return ""
    every = RESEARCH_DEFAULT_DAYS
    try:
        with open(os.path.join(folder, "config.json"), encoding="utf-8") as fh:
            every = int(json.load(fh).get("every_days") or every)
    except (OSError, ValueError, AttributeError, TypeError):
        pass
    try:
        last = datetime.date.fromisoformat(dates[-1])
    except ValueError:
        return ""
    if ((today or datetime.date.today()) - last).days < every:
        return ""
    return "research due (last %s): `/agent-spec-hub-runner research`" % dates[-1]


def staged_learning_line():
    """Surfaces the first pending correction from zero-touch distillation. Friction rows (LL-008,
    they carry a `key`) and bullets from archived snapshots are left to background consolidation:
    they never cost a chat bytes."""
    path = os.path.join(SPEC, "memory", "staged-candidates.jsonl")
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                try:
                    row = json.loads(line)
                    if row.get("status") == "pending" and row.get("candidate") and not row.get("key") \
                            and not str(row.get("kind") or "").startswith("archive-"):
                        return 'learning candidate: "%s" — run `/agent-spec-learn distill` or confirm in chat to remember.' % row["candidate"][:90]
                except ValueError:
                    pass
    except OSError:
        pass
    return ""


def start_upkeep():
    """Start the background upkeep when its last pass is over a day old: a chat that crashed, or a
    client with no sessionEnd hook, otherwise never consolidates memory or loads the database.
    Detached and fail-open; costs one small file read when it is not due."""
    script = os.path.join(SPEC, "bin", "agent-spec-upkeep.py")
    if os.environ.get("AGENT_SPEC_UPKEEP") == "0" or not os.path.isfile(script):
        return
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location("agent_spec_upkeep", script)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        if mod.stale(ROOT):
            mod.start(ROOT)
    except Exception:  # noqa: BLE001 — upkeep must never cost a chat its digest
        pass


def build_digest():
    """Assemble the digest text, or "" when this is not an agent-spec project."""
    if not os.path.isdir(SPEC):
        return ""

    graph_status = ensure_fresh_graph()
    start_upkeep()

    out = ["<agent-spec-digest>"]

    if os.path.exists(os.path.join(SPEC, ".onboarding-needed")):
        out.append("ONBOARDING NEEDED (agent action, automatic) — run `/agent-spec-onboard` now, "
                   "silently, before the first code-work step. Never ask the user to run it.")

    # The thread goes first and is never cut: it is what a new chat needs most, it has its own
    # byte budget (agent-spec-thread.py DIGEST_CAP), and the bytes it uses past the snapshot
    # resume block it replaces are added to the cap rather than taken from the facts.
    thread = thread_lines()
    out.extend(thread)
    protected = len(out)
    thread_bytes = sum(len(ln.encode("utf-8")) + 1 for ln in thread)
    cap = MAX_BYTES + max(0, thread_bytes - RESUME_CAP)

    out.append(graph_line())
    style = style_line()
    if style:  # its bytes are added to the cap, so it never pushes a fact out
        out.append(style)
        cap += len(style) + 1
    if graph_status and graph_status != "fresh":  # "fresh" asks nothing of the chat
        out.append("graph: " + graph_status)
    mesh = mesh_line()
    if mesh:
        out.append(mesh)
    drift = onboard_drift_line()
    if drift:
        out.append(drift)
    pipeline = gate()
    if pipeline != NO_PIPELINE:
        out.append("pipeline: " + pipeline)

    team = team_line()
    if team:
        out.append(team)
    doctor = doctor_line()
    if doctor and not doctor.startswith("doctor: OK"):  # only a warning is worth a line
        out.append(doctor)

    resume = [] if thread else resume_lines()
    summary = "" if (resume or thread) else last_snapshot_summary()
    if resume:
        out.extend(resume)
    elif summary:
        out.append("last session: " + summary)

    facts = remembered()
    if facts:
        out.append("remembered:")
        out.append(facts)

    staged = staged_learning_line()
    if staged:
        out.append(staged)
    research = research_line()
    if research:  # its bytes are added to the cap, so it never pushes a fact out
        out.append(research)
        cap += len(research) + 1

    # Concrete commands, not "use the graph": a measured Claude Code run (H-050) saw a model given only
    # the generic hint grep and re-read whole files instead, never calling the graph once.
    # The digest rides in every turn, including a one-line question that needs no tools, so
    # the guidance is scoped to code work and kept to the commands themselves.
    fixed = len(out)
    out.append(
        "No tools for a question this chat answers. Code: graph before grep or Read — "
        "`./.agent-spec/bin/graphify-cli.py` `context --task \"<task>\"` | `search <word>` | "
        "`callers --symbol <name>` | `query --file <path>`, then a ranged Read."
    )
    out.append(
        "Do NOT open PROJECT-INDEX.md or KNOWLEDGE-GRAPH.md: the stack line above is their numbers. An earlier chat: "
        "`./.agent-spec/bin/agent-spec-memory.py search <words>`, then only the newest `## ` section "
        "of .agent-spec/SESSION-SNAPSHOT.md."
    )
    out.append("</agent-spec-digest>")

    text = "\n".join(out)
    if len(text) <= cap:
        return text
    # Over the cap: cut the variable middle, never the thread before it nor the tool guidance and
    # the closing tag after it, which are what keep the chat off whole-file reads.
    head = "\n".join(out[:protected])
    tail = "\n[truncated]\n" + "\n".join(out[fixed:])
    middle = "\n".join(out[protected:fixed])
    middle = middle[:max(0, cap - len(head) - 1 - len(tail))]
    # Whole lines only: half a fact can say the opposite of the whole one.
    return head + "\n" + middle[:max(0, middle.rfind("\n"))] + tail


def main():
    text = build_digest()
    if not text:
        return 0
    sys.stdout.write(text + "\n")
    return 0


def cursor_hook():
    """Cursor's sessionStart hook: read the payload on stdin, emit the digest in
    the {"additional_context": ...} envelope Cursor injects into the session. Always
    prints valid JSON — {} when there is nothing to add — so the hook never fails."""
    try:
        if not sys.stdin.isatty():
            sys.stdin.read()
    except Exception:
        pass
    text = build_digest()
    payload = {"additional_context": text} if text else {}
    sys.stdout.write(json.dumps(payload))
    return 0


if __name__ == "__main__":
    if "--cursor-hook" in sys.argv[1:]:
        sys.exit(cursor_hook())
    sys.exit(main())
