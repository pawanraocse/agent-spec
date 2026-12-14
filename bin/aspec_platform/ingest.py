"""Idempotent, redacting ingestor: files on disk -> platform.db rows (D-002..D-006, S-003).

`run(project, what, rebuild)` -> {source: {stat: n}}. Sources: transcripts gates memory graph
quarantine (+ `compact`, not part of `all`). Each source runs in ONE transaction; a bad line or file
is counted in `errors` and never raises. The database stays derived data (DEC-04): `rebuild`
deletes it and re-reads everything. Single writer (DEC-09).

Transcript idempotency (IMPLEMENTATION-GUIDE §5): `ingest_offsets` keeps a byte offset and the sha
of the consumed prefix. Appended file -> continue from the offset; prefix changed (rewritten or
truncated) -> that transcript's rows are deleted and it is re-ingested from byte 0.

Privacy: `thinking` blocks are dropped before anything is counted or stored; prompts and tool
inputs go through `redact`. Tokens are estimates (chars // 4, tokens_estimated = 1).

Known limits: Cursor transcripts hold tool_use blocks only (no results, no per-line timestamps,
no Task calls), so request time comes from the `<timestamp>` tag in the prompt and subagent links
are by order/time (see `_link_children`).
"""
from __future__ import annotations

import glob
import hashlib
import json
import os
import re
import time
from collections import Counter
from datetime import datetime, timezone

from . import common, db, retrieval
from .redact import redact, redact_obj

READ_CAP = 20000  # same threshold as bin/agent-spec-receipt.py
READ_TOOLS = ("Read", "read_file", "ReadFile")
# Copy of RANGE_KEYS in bin/agent-spec-receipt.py (a hyphenated script, not importable).
RANGE_KEYS = ("limit", "offset", "start_line", "end_line", "line_start", "line_end", "lines",
              "range", "view_range", "startline", "endline", "line_range")
TASK_TOOLS = ("Task", "Subagent")
SKILL_TOOLS = ("Skill", "skill")
PROMPT_CAP = 2000
VALUE_CAP = 300
# "traces" precedes "memory": memory joins injected facts to the traces of each conversation.
ALL = ("events", "transcripts", "gates", "traces", "memory", "graph", "quarantine", "runs", "experiences", "index")

_USER_QUERY = re.compile(r"<user_query>\s*(.*?)\s*</user_query>", re.S)
_TS_TAG = re.compile(r"<timestamp>.*?</timestamp>\s*", re.S)
_TS = re.compile(r"<timestamp>.*?(\w{3}) (\d{1,2}), (\d{4}), (\d{1,2}):(\d{2}) (AM|PM)"
                 r"(?: \(UTC([+-])(\d{1,2})(?::(\d{2}))?\))?")


# ---- small helpers -------------------------------------------------------------------------

def _sha(data: bytes) -> str:
    return hashlib.sha1(data).hexdigest()


def _is_ranged(args) -> bool:
    if not isinstance(args, dict):
        return False
    for k, v in args.items():
        if str(k).lower() in RANGE_KEYS and v not in (None, "", False):
            return True
        if isinstance(v, dict) and _is_ranged(v):
            return True
    return False


def _trim(obj):
    if isinstance(obj, str):
        return common.clamp(obj, VALUE_CAP)
    if isinstance(obj, dict):
        return {k: _trim(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_trim(v) for v in obj]
    return obj


def _to_utc(value) -> str:
    """ISO string -> UTC ISO (naive input is local time); unparseable input is kept as text."""
    if not value:
        return ""
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return str(value)
    return common.iso_from_epoch(dt.timestamp())


def _prompt_time(text):
    m = _TS.search(text)
    if not m:
        return None
    try:
        dt = datetime.strptime("%s %s %s %s:%s %s" % m.group(1, 2, 3, 4, 5, 6), "%b %d %Y %I:%M %p")
    except ValueError:
        return None
    if not m.group(8):
        return common.iso_from_epoch(dt.timestamp())
    offset = (int(m.group(8)) * 3600 + int(m.group(9) or 0) * 60) * (1 if m.group(7) == "+" else -1)
    return common.iso_from_epoch(dt.replace(tzinfo=timezone.utc).timestamp() - offset)


def _blocks(entry) -> list:
    content = (entry.get("message") or {}).get("content") if isinstance(entry.get("message"), dict) else None
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    return [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []


def _text(entry) -> str:
    return "\n".join(str(b.get("text") or "") for b in _blocks(entry) if b.get("type") == "text")


def _read_jsonl(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                if isinstance(obj, dict):
                    yield obj
    except OSError:
        return


# ---- transcripts ---------------------------------------------------------------------------

ALIAS_FILE = "transcript-slugs.txt"
_SLUG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,254}$")
ROOTS_ENV = "AGENT_SPEC_CURSOR_PROJECTS_DIRS"
OWN, ALIASED, NAMED = "this project", "added", "matched by name"


def cursor_projects_dir() -> str:
    """This machine's own `~/.cursor/projects` (where `transcripts add` checks first)."""
    return os.path.join(os.path.expanduser("~"), ".cursor", "projects")


def cursor_projects_dirs() -> list:
    """Every Cursor `projects` folder this machine can see, in priority order.

    `~/.cursor/projects`, then each Windows profile's under WSL (`/mnt/c/Users/*/.cursor/projects`,
    where Windows Cursor writes chats for a `\\\\wsl$` workspace), then a copy from any other
    machine under `~/.cursor/imported/<name>/projects`. `AGENT_SPEC_CURSOR_PROJECTS_DIRS`
    (os.pathsep-separated) replaces the list.
    """
    override = os.environ.get(ROOTS_ENV)
    if override is not None:
        cands = [p for p in override.split(os.pathsep) if p]
    else:
        home = os.path.expanduser("~")
        cands = [cursor_projects_dir()]
        cands += sorted(glob.glob("/mnt/[a-z]/Users/*/.cursor/projects"))
        cands += sorted(glob.glob(os.path.join(home, ".cursor", "imported", "*", "projects")))
    out = []
    for path in cands:
        real = os.path.realpath(path)
        if os.path.isdir(real) and real not in out:
            out.append(real)
    return out


def project_slug(project: str) -> str:
    """Cursor's folder name for a workspace: drop the leading separator, `-` for `/` and `.`."""
    return os.path.abspath(project).lstrip(os.sep).replace(os.sep, "-").replace(".", "-")


def transcript_root(project: str) -> str:
    override = os.environ.get("AGENT_SPEC_TRANSCRIPT_ROOT")
    if override:
        return override
    return os.path.join(cursor_projects_dir(), project_slug(project), "agent-transcripts")


def alias_path(project: str) -> str:
    return os.path.join(common.agent_spec_dir(project), ALIAS_FILE)


def valid_slug(slug: str) -> bool:
    return bool(_SLUG.match(slug or "")) and slug not in (".", "..")


def _read_alias_file(project: str) -> tuple:
    """(added, excluded): bare slugs, and `!slug` lines that turn an automatic match off."""
    added, excluded = [], []
    try:
        with open(alias_path(project), encoding="utf-8") as fh:
            for line in fh:
                entry = line.split("#", 1)[0].strip()
                target = excluded if entry.startswith("!") else added
                slug = entry.lstrip("!").strip()
                if valid_slug(slug) and slug not in target:
                    target.append(slug)
    except OSError:
        pass
    return added, excluded


def read_aliases(project: str) -> list:
    """Extra Cursor project slugs whose transcripts belong to this project, one per line.

    Blank lines and `#` comments are ignored; anything that is not a bare slug is dropped,
    so an entry can never point outside a Cursor `projects` folder. `!slug` lines are
    exclusions (see read_exclusions).
    """
    return _read_alias_file(project)[0]


def read_exclusions(project: str) -> list:
    return _read_alias_file(project)[1]


def write_aliases(project: str, slugs: list, excluded: list | None = None) -> None:
    if excluded is None:
        excluded = read_exclusions(project)
    body = ("# Cursor project folders (under any ~/.cursor/projects) and how they relate to this\n"
            "# project. A bare slug adds a folder; `!slug` excludes one that matched automatically.\n"
            "# Managed by `agent-spec-platform.py transcripts add|remove` and the dashboard.\n")
    body += "".join(s + "\n" for s in slugs) + "".join("!" + s + "\n" for s in excluded)
    path = alias_path(project)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(body)
    os.replace(tmp, path)


def _base_slug(project: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "-", os.path.basename(os.path.abspath(project)))


def slug_state(project: str, slug: str, added=None, excluded=None) -> str | None:
    """How a Cursor folder slug relates to this project, or None when it does not.

    OWN: this workspace's path, from this machine or another host's view of it
    (Windows Cursor names `\\\\wsl.localhost\\Ubuntu\\home\\me\\app` as
    `wsl-localhost-Ubuntu-home-me-app`). ALIASED: listed in transcript-slugs.txt.
    NAMED: another machine's folder whose name ends with this one's (a Mac's
    `Users-me-dev-app`); read automatically, and `!slug` turns it off.
    """
    if added is None or excluded is None:
        added, excluded = _read_alias_file(project)
    own = project_slug(project)
    if slug == own or slug.endswith("-" + own):
        return OWN
    if slug in added:
        return ALIASED
    if slug in excluded:
        return None
    base = _base_slug(project)
    if base and (slug == base or slug.endswith("-" + base)):
        return NAMED
    return None


def matched_folders(project: str) -> list:
    """[(slug, agent-transcripts dir, state)] for every folder, in every Cursor projects
    folder, that belongs to this project."""
    added, excluded = _read_alias_file(project)
    out = []
    for base in cursor_projects_dirs():
        try:
            names = sorted(os.listdir(base))
        except OSError:
            continue
        for slug in names:
            state = slug_state(project, slug, added, excluded)
            root = os.path.join(base, slug, "agent-transcripts")
            if state and os.path.isdir(root):
                out.append((slug, root, state))
    return out


def transcript_roots(project: str) -> list:
    """Every agent-transcripts folder that belongs to this project, this machine's own first.

    `AGENT_SPEC_TRANSCRIPT_ROOT` replaces the whole list, as it always replaced the root.
    """
    if os.environ.get("AGENT_SPEC_TRANSCRIPT_ROOT"):
        return [transcript_root(project)]
    roots = [transcript_root(project)]
    for _slug, root, _state in matched_folders(project):
        if root not in roots:
            roots.append(root)
    out = []
    for root in roots:
        real = os.path.realpath(root)
        if real not in out:
            out.append(real)
    return out


def suggest_aliases(project: str) -> list:
    """Kept for callers of the earlier API: name matches are now read automatically."""
    return []


def discover(root: str) -> list:
    """[(main_path, [subagent_paths])]: `<id>/<id>.jsonl` (+ `<id>/subagents/*.jsonl`) or flat `<id>.jsonl`."""
    out = []
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return out
    for name in names:
        full = os.path.join(root, name)
        if os.path.isfile(full) and name.endswith(".jsonl"):
            out.append((full, []))
        elif os.path.isdir(full):
            subs = sorted(glob.glob(os.path.join(full, "subagents", "*.jsonl")))
            main = os.path.join(full, name + ".jsonl")
            if os.path.isfile(main) or subs:
                out.append((main, subs))
    return out


def _forget_transcript(conn, path: str) -> None:
    mine = "(SELECT request_id FROM requests WHERE transcript_path = ?)"
    conn.execute("DELETE FROM subagent_runs WHERE parent_request_id IN " + mine, (path,))
    conn.execute("DELETE FROM subagent_runs WHERE parent_step_id IS NULL AND child_request_id IN " + mine, (path,))
    conn.execute("UPDATE subagent_runs SET child_request_id = NULL WHERE child_request_id IN " + mine, (path,))
    conn.execute("DELETE FROM fact_injections WHERE request_id IN " + mine, (path,))
    conn.execute("DELETE FROM requests WHERE transcript_path = ?", (path,))  # steps cascade
    conn.execute("DELETE FROM ingest_offsets WHERE source_path = ?", (path,))


def forget_root(project: str, root: str) -> int:
    """Drop every ingested transcript under `root` (an alias that was removed); returns files dropped."""
    prefix = root.rstrip(os.sep) + os.sep
    conn = db.open_ready(db.db_path(os.path.abspath(project)))
    conn.isolation_level = None
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            paths = {r[0] for r in conn.execute("SELECT DISTINCT transcript_path FROM requests "
                                                "WHERE transcript_path IS NOT NULL")
                     if r[0].startswith(prefix)}
            paths |= {r[0] for r in conn.execute("SELECT source_path FROM ingest_offsets")
                      if (r[0] or "").startswith(prefix)}
            for path in sorted(paths):
                _forget_transcript(conn, path)
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
    finally:
        conn.close()
    return len(paths)


class _Transcript:
    """Turns the new lines of one transcript into requests / steps / subagent_runs rows."""

    def __init__(self, conn, project, path, stats):
        self.conn, self.project, self.path, self.stats = conn, project, path, stats
        self.session = os.path.basename(path)[:-len(".jsonl")]
        self.fallback_ts = common.iso_from_epoch(os.path.getmtime(path))
        row = conn.execute("SELECT request_id, ordinal FROM requests WHERE transcript_path = ? "
                           "ORDER BY ordinal DESC LIMIT 1", (path,)).fetchone()
        self.req = row[0] if row else None
        self.req_ordinal = row[1] + 1 if row else 0
        self.step_ordinal = 0
        if self.req:
            self.step_ordinal = conn.execute("SELECT COALESCE(MAX(ordinal) + 1, 0) FROM steps WHERE request_id = ?",
                                             (self.req,)).fetchone()[0]
        self.tokens_out = 0
        # Only prompts that start a new chat carry Cursor's `<timestamp>` tag. A later prompt
        # inherits the last tagged time, and prompts seen before the first tag are back-filled
        # with it, so a transcript copied from another machine is not dated by its file mtime.
        self.last_ts = None
        self.untimed = []

    def flush(self):
        if self.req and self.tokens_out:
            self.conn.execute("UPDATE requests SET tokens_output = tokens_output + ? WHERE request_id = ?",
                              (self.tokens_out, self.req))
        self.tokens_out = 0

    def line(self, line_no, entry):
        role = entry.get("role")
        if role == "user":
            self.flush()
            self.new_request(line_no, _text(entry))
        elif role == "assistant" and self.req:
            for idx, block in enumerate(_blocks(entry)):
                self.block(line_no, idx, block)
        elif entry.get("type") == "turn_ended" and self.req:
            status = "success" if entry.get("status") == "success" else "error"
            self.conn.execute("UPDATE requests SET status = ? WHERE request_id = ?", (status, self.req))
        else:
            self.stats["skipped"] += 1

    def new_request(self, line_no, raw):
        self.req = common.sha1("%s:%d" % (self.path, line_no))
        found = _USER_QUERY.search(raw)
        body = found.group(1) if found else _TS_TAG.sub("", raw).strip()
        stamped = _prompt_time(raw)
        if stamped:
            if self.untimed:
                self.conn.execute("UPDATE requests SET started = ? WHERE request_id IN (%s)"
                                  % ",".join("?" * len(self.untimed)), [stamped] + self.untimed)
                self.untimed = []
            self.last_ts = stamped
        elif not self.last_ts:
            self.untimed.append(self.req)
        self.conn.execute(
            "INSERT INTO requests (request_id, session_id, source, ordinal, prompt_redacted, started, "
            "tokens_input, tokens_estimated, transcript_path) VALUES (?,?,?,?,?,?,?,1,?)",
            (self.req, self.session, "ide", self.req_ordinal, common.clamp(redact(body), PROMPT_CAP),
             stamped or self.last_ts or self.fallback_ts, len(raw) // 4, self.path))
        self.req_ordinal += 1
        self.step_ordinal = 0
        self.stats["requests"] += 1

    def add_step(self, step_id, kind, name, detail, tokens, bytes_in=0, whole=0):
        self.conn.execute(
            "INSERT INTO steps (step_id, request_id, ordinal, kind, name, tokens_output, bytes_in, whole_file, "
            "detail_json) VALUES (?,?,?,?,?,?,?,?,?)",
            (step_id, self.req, self.step_ordinal, kind, name, tokens, bytes_in, whole,
             json.dumps(detail, ensure_ascii=False)))
        self.step_ordinal += 1
        self.tokens_out += tokens
        self.stats["steps"] += 1

    def block(self, line_no, idx, block):
        kind = block.get("type")
        step_id = common.sha1("%s:%d:%d" % (self.path, line_no, idx))
        if kind == "text":
            text = str(block.get("text") or "")
            self.add_step(step_id, "message", "assistant", {"text": common.clamp(redact(text), VALUE_CAP)},
                          len(text) // 4)
        elif kind == "tool_use":
            self.tool(step_id, str(block.get("name") or ""), block.get("input"))
        # `thinking` (and anything unknown) is dropped on purpose: never counted, never stored.

    def tool(self, step_id, name, args):
        args = args if isinstance(args, dict) else {}
        tokens = len(json.dumps(args, default=str)) // 4
        detail = {"input": _trim(redact_obj(args))}
        step_kind, step_name, bytes_in, whole = "tool", name, 0, 0
        if name in READ_TOOLS:
            target = str(args.get("path") or args.get("file_path") or args.get("target_file") or "")
            full = target if os.path.isabs(target) else os.path.join(self.project, target)
            if not _is_ranged(args):
                try:
                    bytes_in = os.path.getsize(full)
                except OSError:
                    bytes_in = 0
                whole = 1 if bytes_in >= READ_CAP else 0
            if os.path.basename(target) == "SKILL.md":
                step_kind, step_name = "skill", os.path.basename(os.path.dirname(target)) or "SKILL.md"
        elif name in SKILL_TOOLS:
            step_kind, step_name = "skill", str(args.get("skill") or args.get("name") or name)
        elif name in TASK_TOOLS:
            agent = str(args.get("subagent_type") or args.get("agent") or "")
            step_kind, step_name = "subagent", agent or name
            self.conn.execute(
                "INSERT INTO subagent_runs (id, parent_request_id, parent_step_id, agent, model, started) "
                "VALUES (?,?,?,?,?,(SELECT started FROM requests WHERE request_id = ?))",
                (step_id, self.req, step_id, agent, args.get("model") and str(args["model"]), self.req))
            self.stats["subagent_runs"] += 1
        self.add_step(step_id, step_kind, step_name, detail, tokens, bytes_in, whole)


def _ingest_transcript(conn, project, path, stats) -> None:
    try:
        with open(path, "rb") as fh:
            data = fh.read()
    except OSError:
        stats["errors"] += 1
        return
    row = conn.execute("SELECT byte_offset, prefix_sha FROM ingest_offsets WHERE source_path = ?", (path,)).fetchone()
    offset = 0
    if row:
        if row[0] <= len(data) and _sha(data[:row[0]]) == row[1]:
            offset = row[0]
        else:
            _forget_transcript(conn, path)
            stats["rewritten"] += 1
            row = None
    end = max(data.rfind(b"\n") + 1, offset)
    tail = data[end:].strip()
    if tail:  # an unterminated last line counts only once it is complete JSON
        try:
            json.loads(tail.decode("utf-8", "replace"))
            end = len(data)
        except ValueError:
            pass
    if row and end == offset:
        stats["unchanged"] += 1
        return
    work = _Transcript(conn, project, path, stats)
    base = data.count(b"\n", 0, offset)
    for i, raw in enumerate(data[offset:end].split(b"\n")):
        raw = raw.strip()
        if not raw:
            continue
        try:
            entry = json.loads(raw.decode("utf-8", "replace"))
        except ValueError:
            entry = None
        if not isinstance(entry, dict):
            stats["errors"] += 1
            continue
        work.line(base + i + 1, entry)
    work.flush()
    conn.execute("INSERT OR REPLACE INTO ingest_offsets (source_path, byte_offset, prefix_sha, ingested_at) "
                 "VALUES (?,?,?,?)", (path, end, _sha(data[:end]), common.utc_now()))
    stats["files"] += 1


def _last_error(path):
    error = None
    for entry in _read_jsonl(path):
        if entry.get("type") == "turn_ended":
            error = entry.get("error")
    return str(error) if error else None


def _link_children(conn, main_path, child_paths) -> None:
    """Attach `<id>/subagents/*.jsonl` transcripts to the parent's subagent_runs.

    Cursor transcripts carry no Task calls and no timestamps on lines, so the link is by order:
    children (oldest first) fill the parent's Task runs that have no child yet; any child left over
    gets its own run row on the latest parent request that started before it (else the first).
    """
    parents = conn.execute("SELECT request_id FROM requests WHERE transcript_path = ? ORDER BY ordinal",
                           (main_path,)).fetchall()
    if not parents:
        return
    linked = {r[0] for r in conn.execute("SELECT child_request_id FROM subagent_runs "
                                         "WHERE child_request_id IS NOT NULL")}
    children = []
    for path in sorted(child_paths, key=lambda p: (os.path.getmtime(p), p)):
        first = conn.execute("SELECT request_id, started FROM requests WHERE transcript_path = ? "
                             "ORDER BY ordinal LIMIT 1", (path,)).fetchone()
        last = conn.execute("SELECT status FROM requests WHERE transcript_path = ? ORDER BY ordinal DESC LIMIT 1",
                            (path,)).fetchone()
        if first:
            children.append((first[0], first[1], last[0], path))
    free = [c for c in children if c[0] not in linked]
    open_runs = [r[0] for r in conn.execute(
        "SELECT sr.id FROM subagent_runs sr JOIN steps s ON s.step_id = sr.parent_step_id "
        "JOIN requests r ON r.request_id = s.request_id WHERE r.transcript_path = ? AND sr.child_request_id IS NULL "
        "ORDER BY r.ordinal, s.ordinal", (main_path,))]
    for run_id, (child_req, _, status, path) in zip(open_runs, free):
        conn.execute("UPDATE subagent_runs SET child_request_id = ?, status = ?, error = ? WHERE id = ?",
                     (child_req, status, _last_error(path), run_id))
        conn.execute("UPDATE requests SET parent_request_id = (SELECT parent_request_id FROM subagent_runs "
                     "WHERE id = ?) WHERE request_id = ?", (run_id, child_req))
    for child_req, started, status, path in free[len(open_runs):]:
        parent = conn.execute("SELECT request_id FROM requests WHERE transcript_path = ? AND started <= ? "
                              "ORDER BY ordinal DESC LIMIT 1", (main_path, started or "")).fetchone()
        parent_req = (parent or parents[0])[0]
        conn.execute("INSERT OR IGNORE INTO subagent_runs (id, parent_request_id, child_request_id, agent, "
                     "status, error, started) VALUES (?,?,?,?,?,?,?)",
                     (common.sha1("child:" + child_req), parent_req, child_req, "", status, _last_error(path), started))
        conn.execute("UPDATE requests SET parent_request_id = ? WHERE request_id = ?", (parent_req, child_req))


def _size(path: str) -> int:
    try:
        return os.path.getsize(path)
    except OSError:
        return -1


def _unique_sessions(conn, found: list) -> list:
    """One copy per session id. The same chat can sit in several Cursor projects folders
    (copied to WSL and to Windows); the largest main file is the most complete, and rows
    already ingested from a smaller copy are dropped so the chat is never counted twice."""
    best = {}
    for main, subs in found:
        sid = os.path.basename(main)[:-len(".jsonl")]
        if sid not in best or _size(main) > _size(best[sid][0]):
            best[sid] = (main, subs)
    keep = {main for main, _ in best.values()}
    for main, subs in found:
        if main not in keep:
            for path in [main] + subs:
                _forget_transcript(conn, path)
    return [pair for pair in found if pair[0] in keep]


def ingest_transcripts(conn, project) -> dict:
    stats = Counter({k: 0 for k in ("files", "requests", "steps", "subagent_runs", "unchanged",
                                    "rewritten", "skipped", "errors")})
    found = _unique_sessions(conn, [pair for root in transcript_roots(project) for pair in discover(root)])
    for main, subs in found:
        for path in [main] + subs:
            if not os.path.isfile(path):
                continue
            part = Counter()
            conn.execute("SAVEPOINT file")
            try:
                _ingest_transcript(conn, project, path, part)
                conn.execute("RELEASE file")
                stats.update(part)
            except Exception:
                conn.execute("ROLLBACK TO file")
                conn.execute("RELEASE file")
                stats["errors"] += 1
        if subs and os.path.isfile(main):
            _link_children(conn, main, subs)
    return dict(stats)


def compact(conn, days: int = 7, now=None) -> int:
    """Retention: drop step details and prompt text of requests older than `days`; keep every row
    total and subagent summary. `prompt_redacted IS NULL` marks a compacted request (the schema has
    no per-request flag; ingest always writes a string). Returns the number of requests compacted."""
    cutoff = common.iso_from_epoch((time.time() if now is None else now) - days * 86400)
    old = "(SELECT request_id FROM requests WHERE started < ? AND prompt_redacted IS NOT NULL)"
    conn.execute("UPDATE steps SET detail_json = NULL WHERE request_id IN " + old, (cutoff,))
    conn.execute("UPDATE subagent_runs SET compacted = 1 WHERE parent_request_id IN " + old, (cutoff,))
    cur = conn.execute("UPDATE requests SET prompt_redacted = NULL, interpreted_json = NULL "
                       "WHERE started < ? AND prompt_redacted IS NOT NULL", (cutoff,))
    return cur.rowcount


def ingest_compact(conn, project) -> dict:
    return {"requests_compacted": compact(conn)}


# ---- gates ---------------------------------------------------------------------------------

def ingest_gates(conn, project) -> dict:
    """One gate_events row per `history` entry of each STATE.json (sdlc/ and pipeline/*/)."""
    spec = common.agent_spec_dir(project)
    paths = [os.path.join(spec, "sdlc", "STATE.json")] + sorted(glob.glob(os.path.join(spec, "pipeline", "*", "STATE.json")))
    stats = {"added": 0, "skipped": 0, "errors": 0}
    for path in paths:
        if not os.path.isfile(path):
            continue
        state = common.read_json(path)
        if not isinstance(state, dict) or not isinstance(state.get("history", []), list):
            stats["errors"] += 1
            continue
        feature = str(state.get("feature") or (os.path.basename(os.path.dirname(path))
                                               if os.path.basename(os.path.dirname(path)) != "sdlc" else ""))
        artifacts = state.get("artifacts") if isinstance(state.get("artifacts"), dict) else {}
        for item in state.get("history", []):
            try:
                at = str(item["at"])
                artifact = next((k for k, v in artifacts.items() if v == at), "")
                cur = conn.execute("INSERT OR IGNORE INTO gate_events (feature, gate, gate_name, ts, artifact) "
                                   "VALUES (?,?,?,?,?)",
                                   (feature, int(item["gate"]), str(item.get("name") or ""), _to_utc(at), artifact))
                stats["added" if cur.rowcount else "skipped"] += 1
            except (KeyError, TypeError, ValueError):
                stats["errors"] += 1
    return stats


# ---- memory --------------------------------------------------------------------------------

def _frontmatter(path):
    """{key: value} from a `---` delimited header; {} when absent or unterminated."""
    with open(path, encoding="utf-8", errors="replace") as fh:
        lines = fh.read().splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    meta = {}
    for line in lines[1:]:
        if line.strip() == "---":
            return meta
        key, sep, value = line.partition(":")
        if sep:
            meta[key.strip()] = value.strip()
    return {}


def _fact_files(directory):
    nested = os.path.join(directory, "facts")
    return sorted(glob.glob(os.path.join(nested if os.path.isdir(nested) else directory, "*.md")))


def ingest_memory(conn, project) -> dict:
    """Mirror local + team facts into memory_facts; note receipt fact counts in `meta`.

    Receipts only record HOW MANY facts the digest carried (`facts_injected`); those counts go to
    meta keys `receipt:<session>`. WHICH facts comes from `metrics/injections.jsonl`, written by the
    sessionStart hook: each line is matched to a fact by its `- [type] subject:` prefix and joined to
    every trace of that conversation in `fact_injections`."""
    spec = common.agent_spec_dir(project)
    stats = {"facts": 0, "added": 0, "removed": 0, "receipts": 0, "errors": 0}
    before = {r[0] for r in conn.execute("SELECT fact_id FROM memory_facts")}
    rows = {}
    for scope, directory in (("local", os.path.join(spec, "memory", "facts")),
                             ("team", os.path.join(spec, "team-facts"))):
        for path in _fact_files(directory) if os.path.isdir(directory) else []:
            try:
                meta = _frontmatter(path)
                fact_id = meta.get("id") or os.path.splitext(os.path.basename(path))[0]
                if fact_id in rows:
                    fact_id = "%s:%s" % (scope, fact_id)
                rows[fact_id] = (fact_id, meta.get("type", ""), meta.get("subject", ""), os.path.getsize(path),
                                 meta.get("confidence"), meta.get("status") or "active", meta.get("expires"),
                                 scope, os.path.relpath(path, project),
                                 meta.get("updated") or meta.get("created") or "")
            except OSError:
                stats["errors"] += 1
    conn.execute("DELETE FROM memory_facts")
    conn.executemany("INSERT INTO memory_facts (fact_id, type, subject, bytes, confidence, status, expires, "
                     "scope, source_path, updated) VALUES (?,?,?,?,?,?,?,?,?,?)", list(rows.values()))
    stats.update(facts=len(rows), added=len(set(rows) - before), removed=len(before - set(rows)))
    for path in sorted(glob.glob(os.path.join(spec, "metrics", "receipts", "*.json"))):
        receipt = common.read_json(path)
        if not isinstance(receipt, dict) or receipt.get("facts_injected") is None:
            continue
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?,?)",
                     ("receipt:%s" % (receipt.get("session_id") or os.path.basename(path)[:-5]),
                      json.dumps({"facts_injected": receipt["facts_injected"], "ts": receipt.get("ts")})))
        stats["receipts"] += 1
    stats["injections"] = _ingest_injections(conn, spec, rows)
    stats["links"] = _ingest_links(conn, spec)
    return stats


def _ingest_links(conn, spec) -> int:
    """LL-018: mirror memory/links.json into memory_links. An absent or unreadable file leaves
    the table empty rather than stale."""
    data = common.read_json(os.path.join(spec, "memory", "links.json"))
    rows = set()
    for item in (data or {}).get("items", []) if isinstance(data, dict) else []:
        if not isinstance(item, dict) or item.get("kind") not in ("fact", "section"):
            continue
        for edge in item.get("edges") or []:
            if isinstance(edge, list) and len(edge) == 2 and all(isinstance(x, str) for x in edge):
                rows.add((item["kind"], str(item.get("id") or ""), edge[0], edge[1],
                          str(item.get("where") or ""), str(item.get("title") or "")[:200]))
    conn.execute("DELETE FROM memory_links")
    conn.executemany("INSERT OR IGNORE INTO memory_links (item_kind, item_id, edge, target, where_path, title) "
                     "VALUES (?,?,?,?,?,?)", sorted(rows))
    return len(rows)


def injection_rows(spec):
    """Rows of metrics/injections.jsonl (sessionStart hook); malformed lines are skipped."""
    out = []
    path = os.path.join(spec, "metrics", "injections.jsonl")
    if not os.path.isfile(path):
        return out
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict) and row.get("conversation_id"):
                out.append(row)
    return out


def match_facts(lines, facts):
    """Digest lines -> fact ids. `facts` is {fact_id: (type, subject)}; longest subject wins."""
    prefixes = sorted(((("- [%s] %s:" % (t, subj)), fid) for fid, (t, subj) in facts.items() if subj),
                      key=lambda p: -len(p[0]))
    found = []
    for line in lines or []:
        fid = next((f for pre, f in prefixes if str(line).startswith(pre)), None)
        if fid and fid not in found:
            found.append(fid)
    return found


def _ingest_injections(conn, spec, rows) -> int:
    facts = {fid: (r[1], r[2]) for fid, r in rows.items()}
    by_conv, by_request = {}, []
    for row in injection_rows(spec):
        found = match_facts(row.get("facts"), facts)
        if row.get("source") == "first-touch" and row.get("generation_id"):
            by_request += [(fid, str(row["generation_id"])) for fid in found]  # H-074: one request
        else:
            by_conv.setdefault(str(row["conversation_id"]), set()).update(found)
    conn.execute("DELETE FROM fact_injections")
    n = 0
    for fid, tid in by_request:
        n += conn.execute("INSERT OR IGNORE INTO fact_injections (fact_id, request_id) SELECT ?, trace_id "
                          "FROM traces WHERE trace_id = ?", (fid, tid)).rowcount
    for conv, fids in by_conv.items():
        tids = [r[0] for r in conn.execute("SELECT trace_id FROM traces WHERE session_id = ?", (conv,))]
        for tid in tids:
            for fid in fids:
                conn.execute("INSERT OR IGNORE INTO fact_injections (fact_id, request_id) VALUES (?,?)", (fid, tid))
                n += 1
    return n


# ---- graph + quarantine (append-only JSONL, UNIQUE keys make re-reads idempotent) -------------

def _ingest_jsonl(conn, path, sql, build) -> dict:
    stats = {"added": 0, "skipped": 0, "errors": 0}
    if not os.path.isfile(path):
        return stats
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if not line.strip():
                continue
            try:
                cur = conn.execute(sql, build(json.loads(line)))
                stats["added" if cur.rowcount else "skipped"] += 1
            except (ValueError, KeyError, TypeError, AttributeError):
                stats["errors"] += 1
    return stats


def ingest_graph(conn, project) -> dict:
    # sha is coerced to '' because UNIQUE(ts, sha) treats NULLs as distinct.
    return _ingest_jsonl(
        conn, os.path.join(common.agent_spec_dir(project), "graph", "stats-history.jsonl"),
        "INSERT OR IGNORE INTO graph_stats (ts, files, edges, symbols, cycles, sha, age_s) VALUES (?,?,?,?,?,?,?)",
        lambda d: (_to_utc(d["ts"]), int(d.get("files", 0)), int(d.get("edges", 0)), int(d.get("symbols", 0)),
                   int(d.get("cycles", 0)), str(d.get("sha") or ""), int(d.get("age_s", 0))))


def ingest_quarantine(conn, project) -> dict:
    return _ingest_jsonl(
        conn, os.path.join(common.agent_spec_dir(project), "metrics", "quarantine.jsonl"),
        "INSERT OR IGNORE INTO quarantine_events (ts, tool, pattern, path_redacted, session_id) VALUES (?,?,?,?,?)",
        lambda d: (_to_utc(d["ts"]), str(d.get("tool") or ""), str(d.get("pattern") or ""),
                   redact(d.get("path_redacted") or d.get("path") or ""), d.get("session_id")))


# ---- workflow runs (O-010) and the experience store (L-001) --------------------------------

def _run_steps(events, result) -> list:
    """Step records in finish order: from `step.finished` events, else from result.json (compacted run)."""
    done = {}
    for ev in events:
        if ev["type"] == "step.finished" and ev.get("step_id"):
            done[ev["step_id"]] = ev
    if done:
        return list(done.values())
    return [{"step_id": sid, "payload": {"status": info.get("status"), "attempt": info.get("attempts"),
                                         "error": info.get("error")}, "actor": {}, "ts": None,
             "tokens": {}, "duration_ms": 0} for sid, info in (result.get("steps") or {}).items()
            if info.get("status") != "pending"]


def _context_stats(ctx):
    """P4-015: the numeric context-pruning record a step carries, or None."""
    if not isinstance(ctx, dict):
        return None
    try:
        return {"schema": str(ctx.get("schema") or ""), "pruned": bool(ctx.get("pruned")),
                "passthrough_bytes": int(ctx.get("passthrough_bytes") or 0),
                "context_bytes": int(ctx.get("context_bytes") or 0), "reason": ctx.get("reason")}
    except (TypeError, ValueError):
        return None


def _ingest_run_dir(conn, rd, stats) -> None:
    run = common.read_json(os.path.join(rd, "run.json"))
    if not isinstance(run, dict) or not run.get("run_id"):
        raise ValueError("run.json")
    rid = str(run["run_id"])
    result = common.read_json(os.path.join(rd, "result.json")) if os.path.isfile(os.path.join(rd, "result.json")) else {}
    result = result if isinstance(result, dict) else {}
    events = []
    path = os.path.join(rd, "events.jsonl")
    if os.path.isfile(path):
        with open(path, encoding="utf-8", errors="replace") as fh:
            for seq, line in enumerate(fh):
                if not line.strip():
                    continue
                try:
                    ev = json.loads(line)
                    tok = ev.get("tokens") or {}
                    conn.execute(
                        "INSERT OR IGNORE INTO events (event_id, run_id, trace_id, span_id, parent_span_id, ts, seq, "
                        "source, type, step_id, actor_json, payload_json, tokens_input, tokens_output, "
                        "tokens_cache_read, tokens_estimated, cost_usd, duration_ms) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (str(ev["event_id"]), rid, ev.get("trace_id"), ev.get("span_id"), ev.get("parent_span_id"),
                         str(ev["ts"]), seq, ev.get("source") or "ide", str(ev["type"]), ev.get("step_id"),
                         json.dumps(redact_obj(ev.get("actor") or {})), json.dumps(redact_obj(ev.get("payload") or {})),
                         int(tok.get("input", 0)), int(tok.get("output", 0)), int(tok.get("cache_read", 0)),
                         1 if tok.get("estimated", True) else 0, float(ev.get("cost_usd") or 0),
                         int(ev.get("duration_ms") or 0)))
                    events.append(ev)
                    stats["events"] += 1
                except (ValueError, KeyError, TypeError, AttributeError):
                    stats["errors"] += 1
    steps = _run_steps(events, result)
    tok = result.get("tokens") or {}
    tin = int(tok.get("input", sum(int((s.get("tokens") or {}).get("input", 0)) for s in steps)))
    tout = int(tok.get("output", sum(int((s.get("tokens") or {}).get("output", 0)) for s in steps)))
    cost = float(result.get("cost_usd", sum(float(s.get("cost_usd") or 0) for s in steps)))
    conn.execute("DELETE FROM requests WHERE request_id = ?", (rid,))  # cascades to its steps
    conn.execute(
        "INSERT INTO requests (request_id, run_id, source, prompt_redacted, status, started, finished, tokens_input, "
        "tokens_output, tokens_estimated, cost_usd, workflow_id, workflow_version) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (rid, rid, "ide" if run.get("source") != "headless" else "headless", redact(str(run.get("request") or ""))[:PROMPT_CAP],
         str(run.get("status") or "running"), _to_utc(run["started"]) if run.get("started") else None,
         _to_utc(run["finished"]) if run.get("finished") else None, tin, tout, 1, cost,
         run.get("workflow_id"), run.get("workflow_version")))
    plan = {str(x.get("id")): x for x in run.get("plan") or [] if isinstance(x, dict) and x.get("id")}
    for n, s in enumerate(steps):
        p, actor, tk = s.get("payload") or {}, s.get("actor") or {}, s.get("tokens") or {}
        planned = plan.get(str(s["step_id"]), {})
        conn.execute(
            "INSERT INTO steps (step_id, request_id, ordinal, kind, name, status, started, duration_ms, tokens_input, "
            "tokens_output, detail_json) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            ("%s:%s" % (rid, s["step_id"]), rid, n, "ai" if actor.get("agent") else "run", str(s["step_id"]),
             str(p.get("status") or "success"), s.get("ts"), int(s.get("duration_ms") or 0),
             int(tk.get("input", 0)), int(tk.get("output", 0)),
             json.dumps(redact_obj({"agent": actor.get("agent"), "model": actor.get("model") or planned.get("model"),
                                    "skill": actor.get("skill"), "attempt": p.get("attempt"),
                                    "error": p.get("error"), "context": _context_stats(p.get("context")),
                                    # H-072: what the run page needs for cost per step and the critical path
                                    "cost_usd": float(s.get("cost_usd") or 0),
                                    "needs": [str(x) for x in planned.get("needs") or []],
                                    # H-071: the step's write set, where it came from, and what it waited behind
                                    "writes": [str(x) for x in p.get("writes") or planned.get("writes") or []],
                                    "writes_from": planned.get("writes_from"),
                                    "waited_for": p.get("waited_for") or [],
                                    "sequential": bool(run.get("sequential"))}))))
        stats["steps"] += 1
    _run_trace(conn, run, rid, steps)
    stats["runs"] += 1


def _run_trace(conn, run, rid, steps) -> None:
    """DV-011: a workflow run is a trace; each step a `run_step` span under a `workflow` span.
    When run.json carries the triggering `generation_id`, the API shows the run inside that
    request's trace (traces.all_traces)."""
    from . import traces as tr
    tid = "run-%s" % rid
    start, end = tr.ms(_to_utc(run["started"])) if run.get("started") else None, \
        tr.ms(_to_utc(run["finished"])) if run.get("finished") else None
    root = "%s#wf:%s" % (tid, rid)
    spans = [{"span_id": root, "trace_id": tid, "parent_span_id": None, "kind": "workflow",
              "name": str(run.get("workflow_id") or "workflow"), "start": tr.iso(start), "end": tr.iso(end),
              "duration_ms": (end - start) if start and end else None, "status": str(run.get("status") or "running"),
              "seq": 0, "attributes": {"run_id": rid, "workflow_version": run.get("workflow_version"),
                                       "generation_id": run.get("generation_id")}}]
    for n, s in enumerate(steps):
        p, actor = s.get("payload") or {}, s.get("actor") or {}
        fin, dur = tr.ms(s.get("ts")), int(s.get("duration_ms") or 0)
        spans.append({"span_id": "%s:%s" % (root, s["step_id"]), "trace_id": tid, "parent_span_id": root,
                      "kind": "run_step", "name": str(s["step_id"]), "start": tr.iso(fin - dur) if fin else None,
                      "end": tr.iso(fin), "duration_ms": dur, "status": str(p.get("status") or "success"), "seq": n + 1,
                      "attributes": redact_obj({"agent": actor.get("agent"), "skill": actor.get("skill"),
                                                "model": actor.get("model"), "attempt": p.get("attempt"),
                                                "error": p.get("error")})})
    trace = {"trace_id": tid, "session_id": str(run.get("conversation_id") or "run-%s" % rid), "source": "run",
             "prompt": redact(str(run.get("request") or ""))[:PROMPT_CAP], "start": tr.iso(start), "end": tr.iso(end),
             "duration_ms": spans[0]["duration_ms"], "status": spans[0]["status"], "span_count": len(spans),
             "tool_count": 0, "subagent_count": 0, "guard_count": 0, "edit_count": 0,
             "error_count": sum(1 for x in spans if x["status"] in ("failed", "error")), "skills": [],
             "provenance": "measured"}
    conn.execute("DELETE FROM spans WHERE trace_id = ?", (tid,))
    tr.persist(conn, [trace], spans, [])


def ingest_runs(conn, project) -> dict:
    """`.agent-spec/runs/<id>/{run,result}.json` + `events.jsonl` -> requests, steps, events (idempotent)."""
    stats = Counter({k: 0 for k in ("runs", "steps", "events", "errors")})
    for rd in sorted(glob.glob(os.path.join(common.agent_spec_dir(project), "runs", "*"))):
        if not os.path.isfile(os.path.join(rd, "run.json")):
            continue
        try:
            _ingest_run_dir(conn, rd, stats)
        except (ValueError, KeyError, TypeError, OSError):
            stats["errors"] += 1
    return dict(stats)


def ingest_experiences(conn, project) -> dict:
    """`.agent-spec/experience.jsonl` -> experiences. A later line for the same exp_id updates the record
    but keeps `uses`, `tier` and `confidence`, which the learn skill and humans own."""
    stats = {"added": 0, "skipped": 0, "errors": 0}
    path = os.path.join(common.agent_spec_dir(project), "experience.jsonl")
    if not os.path.isfile(path):
        return stats
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if not line.strip():
                continue
            try:
                d = json.loads(line)
                task = redact(str(d.get("task") or ""))[:200]
                existed = conn.execute("SELECT 1 FROM experiences WHERE exp_id = ?", (str(d["exp_id"]),)).fetchone()
                conn.execute(
                    "INSERT INTO experiences (exp_id, signature, title, successes, created, run_id, record_json) "
                    "VALUES (?,?,?,?,?,?,?) ON CONFLICT(exp_id) DO UPDATE SET signature = excluded.signature, "
                    "title = excluded.title, successes = excluded.successes, record_json = excluded.record_json",
                    (str(d["exp_id"]), " ".join(sorted(set(re.findall(r"[a-z0-9]{4,}", task.lower()))))[:200], task,
                     1 if d.get("status") == "success" else 0, _to_utc(d["ts"]) if d.get("ts") else None,
                     d.get("run_id"), json.dumps(redact_obj(d))))
                stats["skipped" if existed else "added"] += 1
            except (ValueError, KeyError, TypeError, AttributeError):
                stats["errors"] += 1
    return stats


def ingest_events(conn, project) -> dict:
    """Ingest .agent-spec/metrics/events.jsonl from hook spine (DEC-15 / AF-002)."""
    stats = Counter({"events": 0, "requests": 0, "steps": 0, "subagent_runs": 0, "errors": 0})
    path = os.path.join(common.agent_spec_dir(project), "metrics", "events.jsonl")
    if not os.path.isfile(path):
        return dict(stats)
    with open(path, encoding="utf-8", errors="replace") as fh:
        for idx, line in enumerate(fh):
            line = line.strip()
            if not line:
                continue
            try:
                ev = json.loads(line)
                stats["events"] += 1
                session_id = ev.get("session_id") or "sess-default"
                req_id = f"hook-{session_id[:16]}"
                ts = ev.get("ts")
                tok = ev.get("tokens") or {}
                tin = tok.get("input", 0) if isinstance(tok, dict) else 0
                tout = tok.get("output", 0) if isinstance(tok, dict) else 0

                # Ensure parent request exists
                conn.execute(
                    "INSERT OR IGNORE INTO requests (request_id, session_id, ordinal, source, started, status, tokens_input, tokens_output, prompt_redacted) "
                    "VALUES (?, ?, 0, 'ide', ?, 'completed', ?, ?, 'Hook event session')",
                    (req_id, session_id, ts, tin, tout),
                )
                stats["requests"] += 1

                # If tool step
                if ev.get("tool"):
                    step_id = f"st-{idx}-{req_id}"
                    conn.execute(
                        "INSERT OR IGNORE INTO steps (step_id, request_id, ordinal, kind, name, status, duration_ms, tokens_input, tokens_output) "
                        "VALUES (?, ?, ?, 'tool', ?, ?, ?, ?, ?)",
                        (step_id, req_id, idx, ev.get("tool"), ev.get("status", "success"), ev.get("duration_ms"), tin, tout),
                    )
                    stats["steps"] += 1

                # If subagent
                if ev.get("subagent"):
                    sa_id = f"sa-{idx}-{req_id}"
                    conn.execute(
                        "INSERT OR IGNORE INTO subagent_runs (id, parent_request_id, agent, status, latency_ms) "
                        "VALUES (?, ?, ?, ?, ?)",
                        (sa_id, req_id, ev.get("subagent"), ev.get("status", "completed"), ev.get("duration_ms")),
                    )
                    stats["subagent_runs"] += 1
            except Exception:
                stats["errors"] += 1
    return dict(stats)


def store_for_project(convs, project) -> list:
    """Cursor's local store is machine-wide. A project's dashboard keeps only the conversations
    whose workspace is this project (or a folder inside it), so one project never shows another's
    prompts. A conversation with no recorded workspace is left out. AGENT_SPEC_CURSOR_STORE=all
    keeps every workspace.

    A workspace on another machine (an imported store's `/Users/me/dev/app`) belongs to this
    project by the same rule as its agent-transcripts folder (`slug_state`): same path from
    another host, listed in `.agent-spec/transcript-slugs.txt`, or same folder name unless
    excluded there."""
    root = os.path.realpath(project)
    added, excluded = _read_alias_file(project)
    out = []
    for c in convs or []:
        ws = c.get("workspace") if isinstance(c, dict) else None
        if not ws:
            continue
        real = os.path.realpath(ws)
        if real == root or real.startswith(root + os.sep) or slug_state(project, _ws_slug(_ws_folder(ws)), added, excluded):
            out.append(c)
    return out


def _ws_folder(path: str) -> str:
    """`/x/app.code-workspace` names the workspace `app`, so match it like the folder `/x/app`."""
    return path[:-len(".code-workspace")] if path.endswith(".code-workspace") else path


def _ws_slug(path: str) -> str:
    """Cursor's folder slug for a workspace path from any OS (`C:\\x\\y`, `/Users/a.b/y`)."""
    path = path.replace("\\", "/")
    return re.sub(r"[/.:]", "-", path.lstrip("/")).replace("--", "-")


def ingest_traces(conn, project) -> dict:
    """DV-010: hook events and (unless AGENT_SPEC_CURSOR_STORE=0) Cursor's local store -> traces/spans.

    Derived data, rebuilt whole each run. The API serves hook traces live from events.jsonl;
    the persisted copy is for SQL consumers and survives log rotation."""
    from . import traces as tr
    stats = Counter({"hook_traces": 0, "store_traces": 0, "spans": 0})
    rows, _ = tr.read_events(tr.events_path(project))
    h_traces, h_spans = tr.build_from_events(rows)
    tr.persist(conn, h_traces, h_spans, ["hook"])
    stats["hook_traces"], stats["spans"] = len(h_traces), len(h_spans)
    mode = os.environ.get("AGENT_SPEC_CURSOR_STORE", "1")
    if mode != "0":
        from . import cursor_sessions
        if mode == "all":
            convs = cursor_sessions.store_conversations()
        else:
            convs = store_for_project(cursor_sessions.store_conversations(
                keep=lambda ws: bool(ws) and bool(store_for_project([{"workspace": ws}], project))), project)
        s_traces, s_spans = tr.build_from_store(convs)
        tr.persist(conn, s_traces, s_spans, ["cursor_store"])
        stats["store_traces"] = len(s_traces)
        stats["spans"] += len(s_spans)
    return dict(stats)


SOURCES = {"traces": ingest_traces, "events": ingest_events, "transcripts": ingest_transcripts, "gates": ingest_gates, "memory": ingest_memory,
           "graph": ingest_graph, "quarantine": ingest_quarantine, "runs": ingest_runs,
           "experiences": ingest_experiences, "compact": ingest_compact, "index": retrieval.ingest_index}


def run(project, what, rebuild=False) -> dict:
    """Ingest `what` (names or ["all"]); returns {name: {stat: n}}. `rebuild` recreates the database."""
    project = os.path.abspath(project)
    path = db.db_path(project)
    if rebuild:
        for suffix in ("", "-wal", "-shm"):
            try:
                os.remove(path + suffix)
            except OSError:
                pass
    conn = db.open_ready(path)
    conn.isolation_level = None  # explicit BEGIN/COMMIT/SAVEPOINT below
    names = list(ALL) if "all" in what else list(dict.fromkeys(what))
    report = {}
    try:
        for name in names:
            fn = SOURCES.get(name)
            if fn is None:
                report[name] = {"unsupported": 1}
                continue
            conn.execute("BEGIN IMMEDIATE")
            try:
                report[name] = fn(conn, project)
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                report[name] = {"errors": 1}
    finally:
        conn.close()
    return report
