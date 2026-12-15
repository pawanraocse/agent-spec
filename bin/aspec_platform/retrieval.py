"""Local project intelligence: incremental index + hybrid retrieval (DEC-17, PI-001..PI-004).

Allowed-code reasons (DEC-15): *plumbing* (an index the dashboard, the CLI and the
`agent-spec-ask` skill share) and *exact* (hashing, chunking, BM25, rank fusion). Nothing here
judges or summarises; answers are written by a model, and labelled as such.

Sources, each a `kind`:
  code     tracked source files (git ls-files, else a bounded walk)
  doc      Markdown/text docs, including .agent-spec/ artifacts (SDLC, constitution, snapshot)
  rule     always-on and on-demand instructions: CURSOR.md, AGENTS.md, .cursor/rules, SKILL.md
  memory   remembered facts (.agent-spec/memory/facts, team-facts)
  request  one Cursor request trace: prompt, skills, tools, edited files, responses
  review   AI session reviews (.agent-spec/metrics/reviews/*.json)

Retrieval is BM25 over title + body + split identifiers. When a local embedding provider is
configured (`AGENT_SPEC_EMBED=ollama:<model>`), cosine similarity over stored vectors is fused
with BM25 by reciprocal rank (RRF). Without one, results say `mode: keyword` — no semantic
claim is made. Providers must be loopback unless `AGENT_SPEC_ALLOW_REMOTE_MODELS=1`, so
project source never leaves the machine by default.
"""
from __future__ import annotations

import array
import fnmatch
from collections import Counter
import importlib.util
import json
import math
import os
import re
import struct
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

from . import common, llm, ollama, phantoms, redact

# ---- configuration --------------------------------------------------------------------------

KINDS = ("code", "doc", "rule", "memory", "request", "review")
MAX_FILE_BYTES = 256 * 1024
MINIFIED_LINE = 300  # average characters per line above which a code file is a build artifact
# Bump when what a file is chunked into changes (not which files: classify() already drops those):
# the next ingest re-chunks every file once instead of trusting its unchanged stamp.
INDEX_RULES = 2  # 2: minified bundles are not chunked (LL-012)
MAX_FILES = 20000
CHUNK_MIN, CHUNK_MAX = 40, 80          # lines; split at a boundary once past MIN, always at MAX
REQUEST_BODY_CHARS = 6000
EMBED_BATCH = 32
EMBED_PER_PASS = 512                   # background passes catch up; one pass never stalls
EMBED_PASS_SECONDS = 20                # ingest holds the write transaction; embedding stops here
EMBED_TIMEOUT = 30
RRF_K = 60

TEXT_EXT = {
    ".py", ".pyi", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".java", ".kt", ".kts", ".go", ".rs",
    ".rb", ".php", ".cs", ".c", ".h", ".cc", ".cpp", ".hpp", ".swift", ".scala", ".sh", ".bash", ".ps1",
    ".sql", ".graphql", ".proto", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".json", ".css", ".scss",
    ".html", ".vue", ".svelte", ".tf", ".gradle", ".xml",
}
DOC_EXT = {".md", ".mdx", ".mdc", ".rst", ".txt", ".adoc"}
SKIP_DIRS = {".git", "node_modules", "dist", "build", "out", "target", ".venv", "venv", "__pycache__",
             ".next", ".cache", ".pytest_cache", ".mypy_cache", "coverage", ".idea", ".vscode"}
# .agent-spec/ holds derived and private data; only its Markdown artifacts are indexed.
AGENT_SPEC_SKIP = ("platform/", "metrics/", "bin/", "graph/knowledge-graph.json", "cache/",
                   # LL-011: history and copies retrieval must not cite over live sources. Only
                   # memory/facts/ is live memory; archived, forgotten and proposed facts, rolled
                   # snapshot sections and the generated INDEX.md are history or duplicates.
                   "memory/snapshots/", "memory/archived/", "memory/forgotten/", "memory/proposed",
                   "memory/index.md", "eval/", "benchmark/",
                   # Framework boilerplate install.sh copied in (LL-010): the same text in every
                   # project, never this project's own knowledge.
                   "personas/", "pipeline/", "rules/", "coding-standards/", "anti-hallucination/", "templates/")
# LL-011: design history and evidence logs stay in git but out of the index, unless
# AGENT_SPEC_INDEX_ARCHIVE=1 asks for them.
ARCHIVE_DIRS = ("docs/evidence/", "docs/archive/", "docs/platform-design/")
# Secret-shaped paths are never read (mirrors the preToolUse quarantine; core and platform do
# not import each other, so the list is restated here).
SECRET_GLOBS = (".env", ".env.*", "*.pem", "*.key", "*.p12", "*.pfx", "id_rsa*", "id_ed25519*",
                "credentials*", "*.keystore", "*secret*.json", ".npmrc", ".pypirc", ".netrc")
GIT_ALWAYS_SKIP = {".git", "node_modules"}
LOCKFILES = ("package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock", "Cargo.lock", "go.sum")

BOUNDARY = re.compile(r"^(?:\s{0,4})(?:async\s+def |def |class |export |function |interface |type |"
                      r"public |private |protected |func |fn |impl |struct |module |describe\(|it\(|test\()")
HEADING = re.compile(r"^(#{1,4})\s+(.+?)\s*#*\s*$")
SYMBOL = re.compile(r"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?(?:def|class|function|interface|type|func|fn|struct)\s+([A-Za-z_][\w]*)")
WORD = re.compile(r"[A-Za-z0-9_]+")
CAMEL = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+")
STOP = {"a", "an", "and", "are", "as", "at", "be", "by", "can", "did", "do", "does", "for", "from", "how",
        "i", "in", "is", "it", "me", "my", "of", "on", "or", "our", "should", "that", "the", "this", "to",
        "was", "we", "were", "what", "when", "where", "which", "who", "why", "will", "with", "you",
        # Question filler: on the golden set these matched every docstring and buried the file
        # the question was about (keyword MRR 0.425 -> 0.454 with them dropped).
        "purpose", "specific", "provided", "snippet", "explain", "describe", "role", "there",
        "these", "those", "its", "their", "about", "also", "each", "any", "has", "have"}


def _rel(project: str, path: str) -> str:
    return os.path.relpath(path, project).replace(os.sep, "/")


def is_secret_path(rel: str) -> bool:
    base = rel.rsplit("/", 1)[-1].lower()
    return any(fnmatch.fnmatch(base, g) for g in SECRET_GLOBS)


def classify(rel: str) -> str | None:
    """Kind for a project-relative path, or None when the file is not indexed."""
    low = rel.lower()
    base = low.rsplit("/", 1)[-1]
    ext = os.path.splitext(base)[1]
    if is_secret_path(rel) or base in (x.lower() for x in LOCKFILES) or base.endswith(".min.js"):
        return None
    if low.startswith(ARCHIVE_DIRS) and os.environ.get("AGENT_SPEC_INDEX_ARCHIVE") != "1":
        return None
    if low.startswith(".agent-spec/"):
        inner = low[len(".agent-spec/"):]
        if inner == "memory/snapshots/learnings.md":
            return "doc"
        if any(inner.startswith(p) for p in AGENT_SPEC_SKIP) or ext not in DOC_EXT:
            return None
        if inner.startswith("memory/facts/") or inner.startswith("team-facts/"):
            return "memory"
        return "doc"
    if base in ("cursor.md", "agents.md", "claude.md") or low.startswith(".cursor/rules/") or base == "skill.md":
        return "rule"
    if ext in DOC_EXT:
        return "doc"
    if ext in TEXT_EXT:
        return "code"
    return None


def split_terms(text: str, limit: int = 4000) -> str:
    """`buildFromEvents build_from_events` -> `build from events build from events`, so a
    question in plain words matches identifiers. Only identifiers that actually split are kept."""
    out = []
    for w in WORD.findall(text[:200000]):
        parts = [p.lower() for chunk in w.split("_") for p in CAMEL.findall(chunk)]
        if len(parts) > 1:
            out.extend(parts)
        if len(out) >= limit:
            break
    return " ".join(out)


# ---- collectors -----------------------------------------------------------------------------

def _git_files(project: str):
    try:
        out = subprocess.run(["git", "-C", project, "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                             capture_output=True, timeout=20, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    return [p for p in out.decode("utf-8", "replace").split("\0") if p]


def _walk_files(root: str, project: str):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".") or d in (".cursor", ".agent-spec")]
        for name in filenames:
            yield _rel(project, os.path.join(dirpath, name))


def project_files(project: str) -> list:
    """Indexable project-relative paths: git's view of the tree (respects .gitignore) plus the
    .agent-spec/ Markdown artifacts, which are often gitignored but are the project's memory."""
    # .agent-spec/ first: when MAX_FILES cuts a large repo, the project's memory must survive.
    spec = os.path.join(project, ".agent-spec")
    files = list(_walk_files(spec, project)) if os.path.isdir(spec) else []
    tracked = _git_files(project)
    if tracked is None:
        files.extend(_walk_files(project, project))  # the walk already prunes SKIP_DIRS
    else:
        # git already applies .gitignore; a tracked build/ or out/ directory is real source.
        files.extend(p for p in tracked if not set(p.split("/")[:-1]) & GIT_ALWAYS_SKIP)
    seen, keep = set(), []
    for rel in files:
        rel = rel.replace(os.sep, "/")
        if rel in seen:
            continue
        seen.add(rel)
        if classify(rel):
            keep.append(rel)
        if len(keep) >= MAX_FILES:
            break
    return sorted(keep)


def chunk_lines(lines: list, markdown: bool) -> list:
    """[(start_line, end_line, title)] covering `lines`; 1-based inclusive line numbers."""
    spans, start, heading = [], 0, ""
    path_titles = []

    def close(end, title):
        if end > start:
            spans.append((start + 1, end, title))

    for i, line in enumerate(lines):
        size = i - start
        if markdown:
            m = HEADING.match(line)
            if m:
                close(i, heading)
                start = i
                level = len(m.group(1))
                path_titles[:] = path_titles[:level - 1] + [m.group(2).strip()]
                heading = " › ".join(path_titles)
                continue
            if size >= CHUNK_MAX:
                close(i, heading)
                start = i
        elif size >= CHUNK_MAX or (size >= CHUNK_MIN and BOUNDARY.match(line)):
            close(i, heading)
            start = i
    close(len(lines), heading)
    return spans


def _file_docs(project: str, rel: str, kind: str):
    path = os.path.join(project, rel)
    with open(path, "rb") as fh:
        raw = fh.read(MAX_FILE_BYTES + 1)
    if len(raw) > MAX_FILE_BYTES or b"\0" in raw[:4096]:
        return raw, []
    text = raw.decode("utf-8", "replace")
    lines = text.splitlines()
    markdown = os.path.splitext(rel)[1].lower() in DOC_EXT
    if not markdown and lines and len(text) / len(lines) > MINIFIED_LINE:
        return raw, []  # a minified bundle (LL-012): no line a person would search for or cite
    docs = []
    for start, end, heading in chunk_lines(lines, markdown):
        body = "\n".join(lines[start - 1:end]).strip()
        if not body:
            continue
        sym = ""
        if not markdown:
            for ln in lines[start - 1:end]:
                m = SYMBOL.match(ln)
                if m:
                    sym = m.group(1)
                    break
        title = rel + (" — " + heading if heading else "") + (" · " + sym if sym else "")
        clean = redact.redact(body)
        # Terms come from the redacted text: split identifiers of a secret are still the secret.
        docs.append({"ref": "%s:%d-%d" % (rel, start, end), "title": title, "start_line": start, "end_line": end,
                     "body": clean, "terms": split_terms(rel + " " + clean)})
    return raw, docs


def _trace_doc(t: dict, spans: list) -> dict:
    """One retrievable passage per request: what was asked, which skills/tools ran, which files
    changed, what failed and what the agent answered."""
    tools, edits, errors, answers, subs = [], [], [], [], []
    for s in spans:
        a = s.get("attributes") or {}
        if s["kind"] == "edit":
            edits.append(a.get("file_path") or a.get("target") or s.get("name") or "")
        elif s["kind"] == "tool":
            tools.append("%s %s" % (s.get("name") or "", (a.get("target") or "")[:120]))
        elif s["kind"] == "subagent":
            subs.append("%s: %s" % (s.get("name"), (a.get("task") or a.get("description") or "")[:200]))
        elif s["kind"] == "response" and a.get("text"):
            answers.append(str(a["text"]))
        if s.get("status") in ("error", "failed", "blocked"):
            errors.append("%s %s %s" % (s["kind"], s.get("name") or "", (a.get("error_message") or a.get("target") or "")[:160]))
    parts = ["Prompt: %s" % (t.get("prompt") or "(not recorded)"),
             "Status: %s · model %s · source %s" % (t.get("status"), t.get("model") or "unknown", t.get("source"))]
    if t.get("skills"):
        parts.append("Skills: " + ", ".join(t["skills"]))
    if subs:
        parts.append("Subagents: " + "; ".join(subs[:10]))
    if edits:
        parts.append("Files changed: " + ", ".join(dict.fromkeys(e for e in edits if e)))
    if tools:
        parts.append("Tools: " + "; ".join(tools[:40]))
    if errors:
        parts.append("Failures: " + "; ".join(errors[:20]))
    if answers:
        parts.append("Response: " + "\n".join(answers))
    body = redact.redact("\n".join(parts))[:REQUEST_BODY_CHARS]
    title = (t.get("prompt") or "request %s" % t["trace_id"]).strip().splitlines()[0][:140] if (t.get("prompt") or "").strip() else "request %s" % t["trace_id"]
    return {"ref": t["trace_id"], "title": title, "start_line": None, "end_line": None, "body": body,
            "terms": split_terms(redact.redact(" ".join(edits + tools))), "session_id": t.get("session_id"), "ts": t.get("start")}


def _review_docs(path: str, review: dict) -> list:
    parts = ["Grade %s. %s" % (review.get("grade") or "?", review.get("summary") or "")]
    for f in review.get("findings") or []:
        if isinstance(f, dict):
            parts.append("[%s/%s] %s — %s (span %s)" % (f.get("category"), f.get("severity"), f.get("title"),
                                                        f.get("detail"), f.get("span_id")))
    for p in review.get("pros") or []:
        if isinstance(p, dict):
            parts.append("Good: %s (span %s)" % (p.get("text"), p.get("span_id")))
    cid = review.get("conversation_id") or os.path.basename(path)[:-5]
    return [{"ref": cid, "title": "Session review %s" % cid, "start_line": None, "end_line": None,
             "body": redact.redact("\n".join(parts))[:REQUEST_BODY_CHARS], "terms": "",
             "session_id": cid, "ts": review.get("session_started") or review.get("reviewed_at")}]


# ---- index writer ---------------------------------------------------------------------------

def _known(conn, kind_filter):
    q = "SELECT kind, source, stamp, sha FROM index_sources"
    return {(r["kind"], r["source"]): (r["stamp"], r["sha"]) for r in conn.execute(q) if kind_filter(r["kind"])}


def _replace(conn, kind, source, stamp, sha, docs, now, default_ts=None):
    conn.execute("DELETE FROM chunks WHERE kind = ? AND source = ?", (kind, source))
    conn.executemany(
        "INSERT INTO chunks (kind, source, ref, title, start_line, end_line, session_id, ts, body, terms) "
        "VALUES (?,?,?,?,?,?,?,?,?,?)",
        [(kind, source, d["ref"], d["title"], d.get("start_line"), d.get("end_line"), d.get("session_id"),
          d.get("ts") or default_ts, d["body"], d.get("terms") or "") for d in docs])
    conn.execute("INSERT OR REPLACE INTO index_sources (kind, source, stamp, sha, chunks, indexed_at) VALUES (?,?,?,?,?,?)",
                 (kind, source, stamp, sha, len(docs), now))


def _drop(conn, kind, source):
    conn.execute("DELETE FROM chunks WHERE kind = ? AND source = ?", (kind, source))
    conn.execute("DELETE FROM index_sources WHERE kind = ? AND source = ?", (kind, source))


def _rechunk_changed(conn, project, known, stats, now) -> None:
    """After an INDEX_RULES bump: re-chunk each known file and replace only those whose chunk
    boundaries changed, so the vectors of every other file survive (their chunk ids stay)."""
    for (kind, rel), (stamp, sha) in known.items():
        if not os.path.isfile(os.path.join(project, rel)):
            continue  # gone: the removal pass below drops it
        try:
            raw, docs = _file_docs(project, rel, kind)
        except OSError:
            continue
        stored = {r[0] for r in conn.execute("SELECT ref FROM chunks WHERE kind = ? AND source = ?", (kind, rel))}
        if stored != {d["ref"] for d in docs}:
            _replace(conn, kind, rel, stamp, sha, docs, now)
            stats["rechunked"] = stats.get("rechunked", 0) + 1


def index_files(conn, project: str, stats: dict, now: str) -> None:
    known = _known(conn, lambda k: k in ("code", "doc", "rule", "memory"))
    row = conn.execute("SELECT value FROM meta WHERE key = 'index:rules'").fetchone()
    if not row or row[0] != str(INDEX_RULES):
        _rechunk_changed(conn, project, known, stats, now)
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('index:rules', ?)", (str(INDEX_RULES),))
    present = set()
    root = os.path.realpath(project)
    for rel in project_files(project):
        kind = classify(rel)
        path = os.path.join(project, rel)
        # A tracked symlink can point anywhere (~/.aws/credentials under a harmless name);
        # the secret-path check only sees the link's own name, so never follow it out.
        real = os.path.realpath(path)
        if (real != root and not real.startswith(root + os.sep)) or is_secret_path(_rel(root, real)):
            continue
        present.add((kind, rel))
        try:
            st = os.stat(path)
        except OSError:
            continue
        stamp = "%d:%d" % (st.st_mtime_ns, st.st_size)
        prev = known.get((kind, rel))
        if prev and prev[0] == stamp:
            stats["unchanged"] += 1
            continue
        try:
            raw, docs = _file_docs(project, rel, kind)
        except OSError:
            stats["errors"] += 1
            continue
        sha = common.sha256(raw)
        if prev and prev[1] == sha:
            conn.execute("UPDATE index_sources SET stamp = ? WHERE kind = ? AND source = ?", (stamp, kind, rel))
            stats["unchanged"] += 1
            continue
        mtime = common.iso_from_epoch(st.st_mtime)
        _replace(conn, kind, rel, stamp, sha, docs, now, default_ts=mtime)
        stats["indexed"] += 1
        stats["chunks"] += len(docs)
    for key in set(known) - present:
        _drop(conn, *key)
        stats["removed"] += 1


def index_traces(conn, project: str, stats: dict, now: str) -> None:
    from . import traces as tr  # local import: traces imports handoffs, keep module load light
    known = _known(conn, lambda k: k == "request")
    try:
        all_t, all_s = tr.all_traces(project, conn)
    except Exception:  # noqa: BLE001 — an unreadable store must not stop file indexing
        stats["errors"] += 1
        return
    by_trace = {}
    for s in all_s:
        by_trace.setdefault(s["trace_id"], []).append(s)
    present = set()
    here = os.path.realpath(project)
    all_t = [t for t in all_t if t.get("origin") != "cli"]  # CLI probes are not the user's history
    for t in all_t:
        if t.get("source") == "demo_seed":
            continue
        # Project isolation: Cursor's store holds every workspace's chats. Only this project's
        # (hook and run traces come from this project's own files) are indexed.
        if t.get("source") not in ("hook", "run") and os.path.realpath(t.get("workspace") or "/nonexistent") != here:
            continue
        tid = t["trace_id"]
        present.add(("request", tid))
        spans = by_trace.get(tid, [])
        stamp = "%s:%s:%d:%s" % (t.get("end"), t.get("status"), len(spans), t.get("source"))
        prev = known.get(("request", tid))
        # The stamp alone misses a prompt recovered from a transcript later, or response
        # text that changed without a new span, so the passage's own hash decides.
        doc = _trace_doc(t, spans)
        sha = common.sha256(doc["body"] + "\0" + doc["title"])
        if prev and prev[1] == sha:
            if prev[0] != stamp:
                conn.execute("UPDATE index_sources SET stamp = ? WHERE kind = 'request' AND source = ?", (stamp, tid))
            stats["unchanged"] += 1
            continue
        _replace(conn, "request", tid, stamp, sha, [doc], now)
        stats["indexed"] += 1
        stats["chunks"] += 1
    for key in set(known) - present:
        _drop(conn, *key)
        stats["removed"] += 1


def index_reviews(conn, project: str, stats: dict, now: str) -> None:
    known = _known(conn, lambda k: k == "review")
    folder = os.path.join(common.agent_spec_dir(project), "metrics", "reviews")
    present = set()
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        if not name.endswith(".json"):
            continue
        path = os.path.join(folder, name)
        rel = _rel(project, path)
        present.add(("review", rel))
        try:
            st = os.stat(path)
        except OSError:
            continue
        stamp = "%d:%d" % (st.st_mtime_ns, st.st_size)
        if known.get(("review", rel), ("",))[0] == stamp:
            stats["unchanged"] += 1
            continue
        review = common.read_json(path)
        if not isinstance(review, dict):
            stats["errors"] += 1
            continue
        _replace(conn, "review", rel, stamp, common.sha256(json.dumps(review, sort_keys=True)), _review_docs(path, review), now)
        stats["indexed"] += 1
        stats["chunks"] += 1
    for key in set(known) - present:
        _drop(conn, *key)
        stats["removed"] += 1


def ingest_index(conn, project: str) -> dict:
    """Incremental pass over every source; the `index` ingest source. Caller owns the transaction."""
    stats = {"indexed": 0, "unchanged": 0, "removed": 0, "chunks": 0, "embedded": 0, "errors": 0}
    now = common.utc_now()
    index_files(conn, project, stats, now)
    index_traces(conn, project, stats, now)
    index_reviews(conn, project, stats, now)
    embedder = get_embedder(conn)
    if embedder:
        # Only with an embedder configured: with Ollama off, the stored vectors are kept for later.
        stats["vectors_dropped"] = drop_other_models(conn, embedder.name)
        try:
            stats["embedded"] = embed_pending(conn, embedder)
        except EmbedError:
            stats["errors"] += 1
    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('index:last', ?)",
                 (json.dumps({"ts": now, **stats, "embedder": embedder.name if embedder else None,
                              "head": git_head(project)}),))
    return stats


# ---- embeddings (optional, local) ----------------------------------------------------------

class EmbedError(RuntimeError):
    pass


def _loopback(url: str) -> bool:
    """Loopback, or the Windows host from WSL (same machine); see ollama.is_local."""
    return ollama.is_local(url)


def _post_json(url: str, body: dict, timeout: float) -> dict:
    try:
        return ollama.chat_json(url, body, timeout=timeout)
    except ollama.OllamaError as exc:
        raise EmbedError(str(exc)) from exc


class OllamaEmbedder:
    """Ollama's `/api/embed` (local). Vectors are L2-normalised so similarity is a dot product."""

    # Models trained with task prefixes retrieve markedly worse without them (nomic-embed-text,
    # measured by `rag-eval`). The prefix is part of the vector space, so it is part of the name:
    # vectors written before prefixes existed are never mixed with prefixed queries.
    PREFIXES = {"nomic-embed": ("search_document: ", "search_query: ")}

    def __init__(self, model: str, url: str):
        self.model, self.url = model, url.rstrip("/")
        self.prefix = next((p for key, p in self.PREFIXES.items() if key in model), None)
        self.name = "ollama:" + model + ("#task-prefix" if self.prefix else "")

    def embed(self, texts: list, role: str = "document") -> list:
        if self.prefix:
            texts = [(self.prefix[1] if role == "query" else self.prefix[0]) + t for t in texts]
        data = _post_json(self.url + "/api/embed", {"model": self.model, "input": texts}, timeout=EMBED_TIMEOUT)
        vecs = data.get("embeddings")
        if not isinstance(vecs, list) or len(vecs) != len(texts):
            raise EmbedError("unexpected /api/embed response")
        return [_normalise(v) for v in vecs]


def _normalise(v) -> list:
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


def ollama_url() -> str:
    return ollama.base_url()


def get_embedder(conn=None):
    """`AGENT_SPEC_EMBED=ollama:<model>` -> that embedder; `none` -> None (keyword mode).

    Unset: the model the index already holds the most vectors for, when the local Ollama is
    reachable and serves it. Vectors someone paid to compute are used without an env var to
    remember, and a machine with Ollama off stays in keyword mode (the probe is cached).
    """
    spec = (os.environ.get("AGENT_SPEC_EMBED") or "").strip()
    if spec == "none":
        return None
    if not spec:
        return _stored_embedder(conn) if conn is not None else None
    provider, _, model = spec.partition(":")
    if provider == "ollama" and model:
        return OllamaEmbedder(model, ollama_url())
    return None


def _stored_embedder(conn):
    try:
        row = conn.execute("SELECT model, COUNT(*) AS n FROM chunk_vectors WHERE model LIKE 'ollama:%' "
                           "GROUP BY model ORDER BY n DESC LIMIT 1").fetchone()
    except Exception:  # noqa: BLE001 — an index without the vectors table is keyword-only
        return None
    if not row:
        return None
    model = row[0][len("ollama:"):].split("#", 1)[0]
    found = ollama.probe()
    names = [str(m.get("name") or "") if isinstance(m, dict) else str(m) for m in found.get("models") or []]
    served = {n[: -len(":latest")] if n.endswith(":latest") else n for n in names}
    if not found.get("reachable") or (model not in served and model.split(":")[0] not in served):
        return None
    emb = OllamaEmbedder(model, found.get("url") or ollama_url())
    return emb if emb.name == row[0] else None


def _pack(vec) -> bytes:
    """float16 (LL-012): half the bytes of float32; unit vectors keep ~3 significant digits,
    which does not change a cosine ranking at this scale."""
    return struct.pack("<%de" % len(vec), *vec)


def _unpack(blob: bytes, dim: int | None = None):
    """A stored vector, float16 or float32 (rows written before LL-012), told apart by size."""
    if dim and len(blob) == dim * 2:
        return struct.unpack("<%de" % dim, blob)
    a = array.array("f")
    a.frombytes(blob)
    return a


def drop_other_models(conn, keep: str) -> int:
    """Vectors of any model other than the configured one are never searched again (LL-012)."""
    return conn.execute("DELETE FROM chunk_vectors WHERE model <> ?", (keep,)).rowcount


def shrink_vectors(conn, batch: int = 2000) -> int:
    """Rewrite float32 vectors as float16, `batch` rows per call. Returns rows rewritten."""
    rows = conn.execute("SELECT chunk_id, model, dim, vec FROM chunk_vectors WHERE length(vec) = dim * 4 "
                        "LIMIT ?", (batch,)).fetchall()
    conn.executemany("UPDATE chunk_vectors SET vec = ? WHERE chunk_id = ? AND model = ?",
                     [(_pack(_unpack(r["vec"])), r["chunk_id"], r["model"]) for r in rows])
    return len(rows)


def embed_pending(conn, embedder, limit: int = EMBED_PER_PASS, budget: float = EMBED_PASS_SECONDS) -> int:
    """Embed chunks that have no vector for this model, stopping after `budget` seconds:
    the caller's write transaction is open, so a slow model must not hold the lock."""
    rows = conn.execute(
        "SELECT c.chunk_id, c.title, c.body FROM chunks c LEFT JOIN chunk_vectors v "
        "ON v.chunk_id = c.chunk_id AND v.model = ? WHERE v.chunk_id IS NULL LIMIT ?", (embedder.name, limit)).fetchall()
    done = 0
    deadline = time.monotonic() + budget
    for i in range(0, len(rows), EMBED_BATCH):
        if done and time.monotonic() > deadline:
            break
        batch = rows[i:i + EMBED_BATCH]
        vecs = embedder.embed([("%s\n%s" % (r["title"], r["body"]))[:4000] for r in batch])
        conn.executemany("INSERT OR REPLACE INTO chunk_vectors (chunk_id, model, dim, vec) VALUES (?,?,?,?)",
                         [(r["chunk_id"], embedder.name, len(v), _pack(v)) for r, v in zip(batch, vecs)])
        done += len(batch)
    return done


# ---- search ---------------------------------------------------------------------------------

def fts_query(q: str) -> str:
    """Free text -> an FTS5 OR query of quoted terms (identifiers also split), stopwords removed.
    Quoting every term means user input can never be parsed as FTS5 syntax."""
    terms = []
    for w in WORD.findall(q):
        low = w.lower()
        if low not in STOP and len(low) > 1:
            terms.append(low)
        parts = [p.lower() for chunk in w.split("_") for p in CAMEL.findall(chunk)]
        if len(parts) > 1:
            terms.extend(p for p in parts if p not in STOP and len(p) > 1)
    return " OR ".join('"%s"' % t.replace('"', "") for t in dict.fromkeys(terms))


def _where(filters: dict):
    clauses, args = [], []
    kinds = [k for k in (filters.get("kinds") or []) if k in KINDS]
    if kinds:
        clauses.append("c.kind IN (%s)" % ",".join("?" * len(kinds)))
        args.extend(kinds)
    if filters.get("path"):
        clauses.append("c.source LIKE ? ESCAPE '\\'")
        args.append(filters["path"].replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%")
    if filters.get("since"):
        clauses.append("c.ts >= ?")
        args.append(filters["since"])
    if filters.get("session"):
        clauses.append("c.session_id = ?")
        args.append(filters["session"])
    return (" AND " + " AND ".join(clauses)) if clauses else "", args


def _row(r, **extra) -> dict:
    d = {k: r[k] for k in ("chunk_id", "kind", "source", "ref", "title", "start_line", "end_line", "session_id", "ts")}
    d.update(extra)
    return d


def keyword_hits(conn, q: str, filters: dict, limit: int) -> list:
    match = fts_query(q)
    if not match:
        return []
    where, args = _where(filters)
    sql = ("SELECT c.*, bm25(chunks_fts, 4.0, 1.0, 1.5) AS score, "
           "snippet(chunks_fts, 1, '[[', ']]', ' … ', 24) AS snip FROM chunks_fts "
           "JOIN chunks c ON c.chunk_id = chunks_fts.rowid WHERE chunks_fts MATCH ?%s "
           "ORDER BY score LIMIT ?" % where)
    try:
        rows = conn.execute(sql, [match] + args + [limit]).fetchall()
    except Exception:  # noqa: BLE001 — a missing index (pre-v4 DB) reads as no hits
        return []
    return [_row(r, snippet=r["snip"], bm25=round(-r["score"], 4)) for r in rows]


def vector_hits(conn, embedder, q: str, filters: dict, limit: int, scan: int = 50000) -> list:
    qv = (embedder.embed([q], role="query") if getattr(embedder, "prefix", None) else embedder.embed([q]))[0]
    where, args = _where(filters)
    rows = conn.execute(
        "SELECT c.chunk_id, c.kind, c.source, c.ref, c.title, c.start_line, c.end_line, c.session_id, c.ts, "
        "substr(c.body, 1, 320) AS head, v.dim, v.vec FROM chunk_vectors v JOIN chunks c ON c.chunk_id = v.chunk_id "
        "WHERE v.model = ?%s ORDER BY c.chunk_id DESC LIMIT ?" % where, [embedder.name] + args + [scan]).fetchall()
    scored = []
    for r in rows:
        vec = _unpack(r["vec"], r["dim"])
        if len(vec) != len(qv):
            continue
        scored.append((sum(a * b for a, b in zip(qv, vec)), r))
    scored.sort(key=lambda x: -x[0])
    return [_row(r, snippet=r["head"], cosine=round(s, 4)) for s, r in scored[:limit]]


FUSION_KEY = "rag:fusion"


def fusion_weight(conn) -> dict:
    """The semantic list's RRF weight, tuned by `rag-eval` on the project's golden set
    ({"semantic_weight", "tuned_at", "cases"}); 1.0 (plain RRF) until an eval has run."""
    try:
        row = conn.execute("SELECT value FROM meta WHERE key = ?", (FUSION_KEY,)).fetchone()
        tuned = json.loads(row[0]) if row else None
    except Exception:  # noqa: BLE001
        tuned = None
    if isinstance(tuned, dict) and isinstance(tuned.get("semantic_weight"), (int, float)):
        return tuned
    return {"semantic_weight": 1.0, "tuned_at": None, "cases": 0}


def fuse(lists: list, limit: int, weights: dict | None = None) -> list:
    """Weighted reciprocal rank fusion: score = sum w / (k + rank). Deterministic tie-break on chunk id."""
    acc = {}
    weights = weights or {}
    for name, hits in lists:
        w = float(weights.get(name, 1.0))
        for rank, h in enumerate(hits):
            entry = acc.setdefault(h["chunk_id"], dict(h, matched_by=[], rrf=0.0))
            entry["matched_by"].append(name)
            entry["rrf"] += w / (RRF_K + rank + 1)
            for key in ("bm25", "cosine"):
                if key in h:
                    entry[key] = h[key]
            if name == "keyword":
                entry["snippet"] = h["snippet"]
    out = sorted(acc.values(), key=lambda e: (-e["rrf"], e["chunk_id"]))[:limit]
    for e in out:
        e["rrf"] = round(e["rrf"], 5)
    return out


PER_SOURCE = 2


def diversify(hits: list, limit: int, per_source: int = PER_SOURCE, key=None) -> list:
    """At most `per_source` chunks from one file, so ten hits name more than three files.

    A long file whose every chunk shares the query's words otherwise fills the list, and the
    agent reading the hits never sees the second file it needed."""
    out, seen = [], {}
    key = key or (lambda h: h["source"])
    for h in hits:
        k = key(h)
        n = seen.get(k, 0)
        if n < per_source:
            seen[k] = n + 1
            out.append(h)
            if len(out) >= limit:
                break
    return out


def index_status(conn) -> dict:
    try:
        by_kind = {r["kind"]: {"sources": r["n"], "chunks": r["c"] or 0} for r in conn.execute(
            "SELECT kind, COUNT(*) AS n, SUM(chunks) AS c FROM index_sources GROUP BY kind")}
        vectors = {r["model"]: r["n"] for r in conn.execute("SELECT model, COUNT(*) AS n FROM chunk_vectors GROUP BY model")}
        last = conn.execute("SELECT value FROM meta WHERE key = 'index:last'").fetchone()
    except Exception:  # noqa: BLE001
        return {"ready": False, "by_kind": {}, "vectors": {}, "last": None, "embedder": None, "mode": "keyword"}
    embedder = get_embedder(conn)
    semantic_on = fusion_weight(conn)["semantic_weight"] > 0  # search() skips a zero-weight list
    mode = "hybrid" if embedder and vectors.get(embedder.name) and semantic_on else "keyword"
    return {"ready": bool(by_kind), "by_kind": by_kind, "vectors": vectors,
            "last": json.loads(last[0]) if last else None, "embedder": embedder.name if embedder else None, "mode": mode}


def search(conn, q: str, filters: dict | None = None, limit: int = 10, embedder="auto") -> dict:
    """Hybrid search. `filters`: kinds[], path (prefix), since (ISO), session."""
    filters = filters or {}
    limit = max(1, min(int(limit or 10), 50))
    if embedder == "auto":
        embedder = get_embedder(conn)
    pool = max(limit * 4, 40)
    lists = [("keyword", keyword_hits(conn, q, filters, pool))]
    warnings = []
    fusion = fusion_weight(conn)
    if embedder and fusion["semantic_weight"] <= 0:
        embedder = None  # rag-eval measured that semantic hits only hurt here; skip the embed call
    if embedder:
        try:
            has = conn.execute("SELECT 1 FROM chunk_vectors WHERE model = ? LIMIT 1", (embedder.name,)).fetchone()
            if has:
                lists.append(("semantic", vector_hits(conn, embedder, q, filters, pool)))
            else:
                warnings.append("no vectors yet for %s; keyword results only" % embedder.name)
        except EmbedError as exc:
            warnings.append("semantic search unavailable: %s" % exc)
    hits = diversify(fuse(lists, pool, {"semantic": fusion["semantic_weight"]}), limit)
    mode = "hybrid" if len(lists) > 1 else "keyword"
    return {"query": q, "mode": mode, "filters": filters, "hits": hits, "warnings": warnings,
            "fusion": fusion, "provenance": "measured"}


# ---- related code from the dependency graph -------------------------------------------------

def related_files(project: str, paths: list, limit: int = 8) -> list:
    """Files one import edge away from `paths`, from the Graphify graph (exact, no model)."""
    gpath = os.path.join(common.agent_spec_dir(project), "graph", "knowledge-graph.json")
    graph = common.read_json(gpath)
    if not isinstance(graph, dict):
        return []
    wanted = set(paths)
    out = {}
    for e in graph.get("edges") or []:
        s, t = e.get("source"), e.get("target")
        if s in wanted and t not in wanted:
            out.setdefault(t, {"path": t, "relation": "imported by a match"})
        elif t in wanted and s not in wanted:
            out.setdefault(s, {"path": s, "relation": "imports a match"})
    return list(out.values())[:limit]


GRAPHIFY_CLI = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "graphify-cli.py"))


_GRAPHIFY_MOD = None


def _graphify_cli():
    """bin/graphify-cli.py, loaded once: Ask calls the same `pick_context` that `context` prints."""
    global _GRAPHIFY_MOD
    if _GRAPHIFY_MOD is None:
        spec = importlib.util.spec_from_file_location("graphify_cli", GRAPHIFY_CLI)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _GRAPHIFY_MOD = mod
    return _GRAPHIFY_MOD


def graph_context(project: str, question: str, budget: int = 6) -> list:
    """Files Graphify's `context --task` selects for the question: [{path, role, dependents}].

    The graph's own selection, in-process (no subprocess, ~1-20 ms instead of ~80-290 ms), so
    Ask names exactly the files `context` names. Empty when the project has no graph.
    """
    from . import graph_view
    graph = graph_view.load_graph(project)
    if not graph:
        return []
    _, picked, fan_in = _graphify_cli().pick_context(graph, question, budget)
    if not picked:
        return []
    return [{"path": nid, "role": why, "dependents": fan_in.get(nid, 0)} for nid, why in picked[:budget]]


def _graph_hits(conn, question: str, graph: list, have: set) -> list:
    """For each Graphify file not already among the hits, one indexed chunk the answer model can
    read and cite: the file's keyword match for the question, else its first chunk (Graphify may
    pick a file by its path, whose text never repeats the question's words)."""
    added = []
    for g in graph:
        if g["path"] in have:
            continue
        found = [h for h in search(conn, question, {"path": g["path"]}, 1, embedder=None)["hits"]
                 if h["source"] == g["path"]]
        if found:
            hit = found[0]
        else:
            row = conn.execute("SELECT * FROM chunks WHERE source = ? ORDER BY start_line LIMIT 1",
                               (g["path"],)).fetchone()
            if not row:
                continue
            hit = _row(row, snippet=(row["body"] or "")[:240], rrf=0.0)
        added.append(dict(hit, matched_by=["graph:" + g["role"]]))
        have.add(g["path"])
    return added


def _graph_block(graph: list) -> str:
    if not graph:
        return ""
    lines = ["Project map from the Graphify import graph (files it selects for this question; "
             "'match' names the question's terms, 'neighbour' is one import edge away):"]
    lines += ["- %s (%s, %d dependents)" % (g["path"], g["role"], g["dependents"]) for g in graph]
    return "\n".join(lines)


# ---- ask: retrieval + citations, answer from a model only when one is configured -----------

ASK_SYSTEM = (
    "You answer questions about one software project using ONLY the numbered sources provided. "
    "Cite every claim with [n]. If the sources do not answer the question, say so and name what "
    "to look at next. Never invent file paths, functions or session events.")


def cite(hit: dict) -> str:
    if hit["kind"] in ("request", "review"):
        ref = "%s %s" % (hit["kind"], hit["ref"])
    else:
        ref = hit["ref"]
    return "%s:%s" % (hit["repo"], ref) if hit.get("repo") else ref


def _sources_block(conn, hits: list, chars: int = 1200) -> str:
    """`conn` is one connection, or {repo id: connection} for hits tagged with a repo."""
    blocks = []
    for i, h in enumerate(hits, 1):
        c = conn.get(h.get("repo")) if isinstance(conn, dict) else conn
        body = c.execute("SELECT body FROM chunks WHERE chunk_id = ?",
                         (h.get("local_chunk_id", h["chunk_id"]),)).fetchone() if c is not None else None
        blocks.append("[%d] %s (%s)\n%s" % (i, cite(h), h["kind"], (body[0] if body else "")[:chars]))
    return "\n\n".join(blocks)


def cursor_prompt(question: str, hits: list) -> str:
    """A prompt for Cursor: the agent re-queries the index itself and answers with citations."""
    lines = ["/agent-spec-ask %s" % question, "", "Sources the project index already retrieved (start here, cite as path:lines or request id):"]
    lines += ["- [%d] %s — %s" % (i, cite(h), h["title"][:100]) for i, h in enumerate(hits, 1)]
    return "\n".join(lines)


def get_llm():
    """(provider, model) when AGENT_SPEC_LLM pins a local Ollama model, else None (kept for callers)."""
    provider, model = llm.spec()
    return (provider, model) if provider == "ollama" and model else None


def _trail(result: dict, graph: list, hits: list, started: float) -> dict:
    """What Ask shows of how it found things. Every field is a count or a time the code measured."""
    semantic = sum(1 for h in hits if "semantic" in h.get("matched_by", [])) if result.get("mode") == "hybrid" else None
    return {
        "provenance": "measured",
        "elapsed_ms": round((time.monotonic() - started) * 1000, 1),
        "keyword_hits": len(result.get("hits", [])),
        "semantic_hits": semantic,  # None when embeddings are off: the page says "off", not 0
        "graph_matched": sum(1 for g in graph if g["role"] == "match"),
        "graph_neighbours": sum(1 for g in graph if g["role"] == "neighbour"),
        "graph_added": sum(1 for h in hits if any(m.startswith("graph:") for m in h.get("matched_by", []))),
        "index_sources": len({h["source"] for h in hits}),
        "by_kind": dict(Counter(h["kind"] for h in hits)),
    }


def retrieve(conn, project: str, question: str, filters: dict | None = None, limit: int = 8) -> dict:
    """Everything Ask shows before any model runs: keyword hits, Graphify files, related files, the trail."""
    started = time.monotonic()
    result = search(conn, question, filters, limit)
    kinds = (filters or {}).get("kinds") or []
    # Graphify's file selection rides along with the keyword hits (appended, never re-ranked) so
    # the answer model sees the code the import graph points at; the model judges relevance.
    graph = graph_context(project, question) if (not kinds or "code" in kinds) else []
    hits = result["hits"] + _graph_hits(conn, question, graph, {h["source"] for h in result["hits"]})
    code_paths = [h["source"] for h in hits if h["kind"] == "code"][:3]
    return dict(result, hits=hits, graph=graph, related=related_files(project, code_paths),
                cursor_prompt=cursor_prompt(question, hits), answer=None,
                trail=_trail(result, graph, hits, started), answer_model=llm.ask_status())


def ask(conn, project: str, question: str, filters: dict | None = None, limit: int = 8,
        include_answer: bool = True) -> dict:
    """Retrieve, then optionally let a model write a cited answer. Ask's page makes these two calls."""
    out = retrieve(conn, project, question, filters, limit)
    return answer_for(conn, project, question, out) if include_answer else out


def answer_for(conn, project: str, question: str, out: dict) -> dict:
    """The model step over a `retrieve()` result: a cited answer, or the warning that says why not."""
    hits, graph = out["hits"], out["graph"]
    if hits and llm.spec()[0] != "none":
        prompt = "Question: %s\n\n%s\n\nSources:\n%s" % (question, _graph_block(graph), _sources_block(conn, hits))
        try:
            res = llm.ask_complete(ASK_SYSTEM, prompt)
        except llm.LLMError as exc:
            out["warnings"] = out["warnings"] + ["answer model unavailable: %s" % exc]
        else:
            text = res["text"]
            refs = {int(n) for n in re.findall(r"\[(\d+)\]", text)}
            cited = sorted(n for n in refs if 0 < n <= len(hits))
            # A citation to a source that was never given is a fabricated reference: a measured
            # fact the page shows next to the answer, not a judgement of the answer.
            out["answer"] = {"text": text, "model": res["model"], "provenance": "ai_judged",
                             "cited": cited, "uncited": not cited, "fallback_from": res["fallback_from"],
                             "invalid_cites": sorted(n for n in refs if not 0 < n <= len(hits)),
                             # Backticked names the repo does not have (H-063): measured, not judged.
                             "phantoms": phantoms.check(text, [(None, project, conn)])}
        if out["answer"]:  # the model failed: nothing to log, the warning says why
            _log_answer(project, out["answer"], len(hits), len(graph))
    # After the call: a failed Cursor attempt marks it down, and the page's model line says so.
    out["answer_model"] = llm.ask_status()
    return out


def _log_answer(project: str, answer: dict, sources: int, graph_files: int) -> None:
    """One row per model answer in metrics/asks.jsonl: the citation check and what the prompt carried.
    Counts only, never the question or the answer; Today's proof panel reads it. Best effort."""
    row = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "model": answer["model"],
           "fallback": bool(answer.get("fallback_from")), "sources": sources, "graph_files": graph_files,
           "cited": len(answer["cited"]), "invalid": len(answer["invalid_cites"]),
           "phantoms": len(answer.get("phantoms") or [])}
    try:
        path = os.path.join(common.agent_spec_dir(project), "metrics", "asks.jsonl")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row) + "\n")
    except OSError:
        pass


# ---- several repositories: the hub's mesh, each repo searched in its own index -------------
#
# Every repo keeps its own `.agent-spec/platform/platform.db`; nothing is copied into the hub.
# A query runs against each repo's index, the per-repo rankings are merged by reciprocal rank
# (no score is comparable across indexes, ranks are), and every hit carries its repo id, so a
# citation reads `repo:path:L1-L2`. The client names repos by id only; their paths come from the
# hub's own mesh.json, so no request can point the server at an arbitrary directory.

HUB_ID = "hub"
ASK_SYSTEM_MULTI = (
    "You answer questions about several related software repositories using ONLY the numbered "
    "sources provided. Each source names its repository before the path. Cite every claim with [n] "
    "and say which repository it is in. If the sources do not answer the question, say so and name "
    "what to look at next. Never invent repositories, file paths, functions or session events.")


INDEX_STALE_AFTER_S = 24 * 3600  # H-078: an index a day old is worth a warning


def git_head(path: str) -> str | None:
    """HEAD's commit from the files under .git, without starting git (the repo list is read on
    every Ask page load). Handles a worktree's `.git` file and packed refs; None if unknown."""
    git = os.path.join(path, ".git")
    try:
        if os.path.isfile(git):
            with open(git, encoding="utf-8") as fh:
                line = fh.read().strip()
            git = os.path.join(path, line[len("gitdir:"):].strip()) if line.startswith("gitdir:") else git
        with open(os.path.join(git, "HEAD"), encoding="utf-8") as fh:
            head = fh.read().strip()
        if not head.startswith("ref:"):
            return head or None
        ref = head[4:].strip()
        common_dir = git
        if os.path.isfile(os.path.join(git, "commondir")):
            with open(os.path.join(git, "commondir"), encoding="utf-8") as fh:
                common_dir = os.path.normpath(os.path.join(git, fh.read().strip()))
        for base in (git, common_dir):
            try:
                with open(os.path.join(base, ref), encoding="utf-8") as fh:
                    return fh.read().strip() or None
            except OSError:
                pass
        with open(os.path.join(common_dir, "packed-refs"), encoding="utf-8") as fh:
            for line in fh:
                parts = line.split()
                if len(parts) == 2 and parts[1] == ref:
                    return parts[0]
    except OSError:
        return None
    return None


def repo_freshness(path: str, hub: bool = False, now: float | None = None) -> dict:
    """H-078: how old a repo's Ask index is and whether HEAD moved since it was built. Read-only."""
    import sqlite3
    import time as _time
    db = repo_db_path(path, hub)
    if not os.path.isfile(db):
        return {"indexed": False, "stale": True, "reason": "no index"}
    try:
        conn = sqlite3.connect("file:%s?mode=ro" % db, uri=True)
        try:
            row = conn.execute("SELECT value FROM meta WHERE key = 'index:last'").fetchone()
        finally:
            conn.close()
        last = json.loads(row[0]) if row else {}
    except Exception:  # noqa: BLE001 - an unreadable index is reported, never raised
        last = {}
    ts = last.get("ts")
    age = None
    if ts:
        try:
            from datetime import datetime
            age = int((now or _time.time()) - datetime.fromisoformat(str(ts).replace("Z", "+00:00")).timestamp())
        except ValueError:
            age = None
    built, current = last.get("head"), git_head(path)
    drift = bool(built and current and built != current)
    reasons = [r for r, on in (("never indexed", ts is None), ("HEAD moved since the index was built", drift),
                               ("index older than a day", age is not None and age > INDEX_STALE_AFTER_S)) if on]
    return {"indexed": True, "ts": ts, "age_s": age, "head": (built or "")[:12] or None,
            "current_head": (current or "")[:12] or None, "drift": drift, "stale": bool(reasons),
            "reason": "; ".join(reasons) or None}


def rebuild_repo(project: str, repo_id: str, timeout: int = 600) -> dict:
    """H-078: re-run the incremental ingest in one mesh repo (its own index; only the hub honours
    AGENT_SPEC_DB), recorded as an `index-rebuild` automation row in the hub's automation.jsonl."""
    import time as _time
    from . import health
    repo = select_repos(project, repo_id)[0]
    script = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "agent-spec-platform.py")
    env = dict(os.environ)
    if not repo["hub"]:
        env.pop("AGENT_SPEC_DB", None)
    started = _time.monotonic()
    try:
        res = subprocess.run([sys.executable, script, "ingest", "--project", repo["path"]], cwd=repo["path"],
                             capture_output=True, text=True, timeout=timeout, env=env)
        ok, tail = res.returncode == 0, (res.stderr or res.stdout or "").strip().splitlines()[-3:]
    except subprocess.TimeoutExpired:
        ok, tail = False, ["timed out after %ds" % timeout]
    duration = int((_time.monotonic() - started) * 1000)
    health._log_automation(project, {"name": "index-rebuild", "status": "built" if ok else "failed",
                                     "reason": "dashboard Ask: rebuild the %s index" % repo["repo_id"],
                                     "duration_ms": duration, **({} if ok else {"error": " | ".join(tail)[:300]})})
    return {"ok": ok, "repo_id": repo["repo_id"], "duration_ms": duration, "output": tail,
            "freshness": repo_freshness(repo["path"], repo["hub"])}


def mesh_repos(project: str) -> list:
    """[{repo_id, path, hub}] for the hub itself and every repo in its mesh.json that exists."""
    hub = os.path.realpath(project)
    manifest = common.read_json(os.path.join(common.agent_spec_dir(project), "mesh.json"))
    out = [{"repo_id": HUB_ID, "path": hub, "hub": True}]
    for r in (manifest or {}).get("repos") or []:
        if not isinstance(r, dict) or not r.get("repo_id") or not r.get("path"):
            continue
        path = os.path.realpath(r["path"])
        if path == hub:
            out[0]["repo_id"] = r["repo_id"]  # the hub is a member of its own mesh: one entry, its id
            continue
        if os.path.isdir(path):
            out.append({"repo_id": r["repo_id"], "path": path, "hub": False})
    return out


def select_repos(project: str, wanted: str | None) -> list:
    """`wanted` is "all" or a comma list of repo ids; unknown ids raise ValueError."""
    repos = mesh_repos(project)
    if not wanted or wanted.strip() == "all":
        return repos
    ids = [w.strip() for w in wanted.split(",") if w.strip()]
    known = {r["repo_id"]: r for r in repos}
    if HUB_ID in ids and HUB_ID not in known:
        ids = [repos[0]["repo_id"] if i == HUB_ID else i for i in ids]
    missing = [i for i in ids if i not in known]
    if missing:
        raise ValueError("unknown repo id(s): %s (known: %s)" % (", ".join(missing), ", ".join(known)))
    return [known[i] for i in dict.fromkeys(ids)]


def repo_db_path(path: str, hub: bool = False) -> str:
    """A repo's own index. Only the hub honours AGENT_SPEC_DB, which names the hub's database."""
    if hub:
        from . import db
        return db.db_path(path)
    return os.path.join(common.agent_spec_dir(path), "platform", "platform.db")


def open_repos(repos: list, hub_conn=None):
    """({repo id: read-only connection}, warnings, opened) for repos with an index; the hub's
    connection is reused. Close only the `opened` ones."""
    from . import db
    conns, warnings, opened = {}, [], []
    for r in repos:
        if r["hub"] and hub_conn is not None:
            conns[r["repo_id"]] = hub_conn
            continue
        path = repo_db_path(r["path"], r["hub"])
        if not os.path.isfile(path):
            warnings.append("%s has no index yet: run `agent-spec-platform.py ingest index` there" % r["repo_id"])
            continue
        try:
            c = db.connect(path, readonly=True)
        except Exception as exc:  # noqa: BLE001
            warnings.append("%s index unreadable: %s" % (r["repo_id"], exc))
            continue
        conns[r["repo_id"]] = c
        opened.append(c)
    return conns, warnings, opened


def search_repos(conns: dict, q: str, filters: dict | None = None, limit: int = 10) -> dict:
    """One query over several repo indexes, merged by reciprocal rank across repos."""
    limit = max(1, min(int(limit or 10), 50))
    acc, warnings, modes, per_repo = {}, [], set(), {}
    for rid, conn in conns.items():
        try:
            r = search(conn, q, filters, max(limit * 2, 20))
        except Exception as exc:  # noqa: BLE001 - one bad index must not sink the others
            warnings.append("%s: search failed: %s" % (rid, exc))
            continue
        modes.add(r["mode"])
        warnings += ["%s: %s" % (rid, w) for w in r["warnings"]]
        per_repo[rid] = len(r["hits"])
        for rank, h in enumerate(r["hits"]):
            key = "%s:%s" % (rid, h["chunk_id"])
            acc[key] = dict(h, repo=rid, chunk_id=key, local_chunk_id=h["chunk_id"],
                            rrf=round(1.0 / (RRF_K + rank + 1), 5))
    # Each repo's own #1 ties on rank, and BM25 scores from indexes of different sizes do not
    # compare; the tie goes to the hit that covers more of the query's words (H-079 measured
    # hit@1 at 42% when ties fell to the alphabetically first repo).
    words = [w.lower() for w in WORD.findall(q) if len(w) > 2 and w.lower() not in STOP]

    def coverage(h):
        text = " ".join(str(h.get(k) or "") for k in ("source", "title", "snippet")).lower()
        return sum(1 for w in set(words) if w[:5] in text)

    ranked = sorted(acc.values(), key=lambda e: (-e["rrf"], -coverage(e), e["chunk_id"]))
    hits = diversify(ranked, limit, key=lambda h: (h["repo"], h["source"]))
    return {"query": q, "mode": "hybrid" if "hybrid" in modes else "keyword", "filters": filters or {},
            "hits": hits, "warnings": warnings, "repos": per_repo, "provenance": "measured"}


def retrieve_repos(conns: dict, repos: list, question: str, filters: dict | None = None, limit: int = 8) -> dict:
    """`retrieve` across repos: merged hits and each repo's Graphify selection. No model runs here."""
    started = time.monotonic()
    result = search_repos(conns, question, filters, limit)
    kinds = (filters or {}).get("kinds") or []
    paths = {r["repo_id"]: r["path"] for r in repos}
    graph, extra, related = [], [], []
    have = {(h["repo"], h["source"]) for h in result["hits"]}
    for rid, conn in conns.items():
        g = graph_context(paths[rid], question, budget=3) if (not kinds or "code" in kinds) else []
        graph += [dict(x, repo=rid) for x in g]
        added = _graph_hits(conn, question, g, {s for r, s in have if r == rid})
        extra += [dict(h, repo=rid, chunk_id="%s:%s" % (rid, h["chunk_id"]), local_chunk_id=h["chunk_id"])
                  for h in added]
        code = [h["source"] for h in result["hits"] if h["repo"] == rid and h["kind"] == "code"][:3]
        related += [dict(x, repo=rid) for x in related_files(paths[rid], code, limit=4)]
    hits = result["hits"] + extra
    prompt_for_cursor = cursor_prompt(question, hits) + (
        "\n\nThese sources span several repositories (cited as repo:path); re-query with "
        "`agent-spec-platform.py ask --repos %s`." % ",".join(conns))
    return dict(result, hits=hits, graph=graph, related=related, cursor_prompt=prompt_for_cursor, answer=None,
                trail=_trail(result, graph, hits, started), answer_model=llm.ask_status())


def ask_repos(conns: dict, repos: list, question: str, filters: dict | None = None, limit: int = 8,
              hub: str | None = None, include_answer: bool = True) -> dict:
    """`ask` across repos: retrieval, then optionally one cited answer over all of it."""
    out = retrieve_repos(conns, repos, question, filters, limit)
    return answer_repos(conns, repos, question, out, hub) if include_answer else out


def answer_repos(conns: dict, repos: list, question: str, out: dict, hub: str | None = None) -> dict:
    """The model step over a `retrieve_repos()` result."""
    paths = {r["repo_id"]: r["path"] for r in repos}
    hits, graph = out["hits"], out["graph"]
    if hits and llm.spec()[0] != "none":
        block = "\n".join("- %s:%s (%s, %d dependents)" % (g["repo"], g["path"], g["role"], g["dependents"])
                          for g in graph)
        prompt = "Question: %s\n\n%s\n\nSources:\n%s" % (
            question, ("Files the Graphify import graph selects, per repository:\n" + block) if block else "",
            _sources_block(conns, hits))
        try:
            res = llm.ask_complete(ASK_SYSTEM_MULTI, prompt)
        except llm.LLMError as exc:
            out["warnings"] = out["warnings"] + ["answer model unavailable: %s" % exc]
        else:
            text = res["text"]
            refs = {int(n) for n in re.findall(r"\[(\d+)\]", text)}
            out["answer"] = {"text": text, "model": res["model"], "provenance": "ai_judged",
                             "cited": sorted(n for n in refs if 0 < n <= len(hits)),
                             "uncited": not any(0 < n <= len(hits) for n in refs),
                             "fallback_from": res["fallback_from"],
                             "invalid_cites": sorted(n for n in refs if not 0 < n <= len(hits)),
                             "phantoms": phantoms.check(text, [(rid, paths[rid], c) for rid, c in conns.items()])}
        if hub and out["answer"]:
            _log_answer(hub, out["answer"], len(hits), len(graph))
    out["answer_model"] = llm.ask_status()
    return out
