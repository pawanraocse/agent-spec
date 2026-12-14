#!/usr/bin/env python3
"""Phantom-name check (H-063, H-065): backticked paths and identifiers in model text that the repo lacks.

  agent-spec-phantoms.py check --project DIR [--event-id ID] [--generation-id ID]
                               [--conversation-id ID] < reply.txt

The `check` command appends one row to `.agent-spec/metrics/phantoms.jsonl` (names only, never
the text). The Cursor afterAgentResponse hook starts it detached, so the reply path never
waits on it; `aspec_platform/phantoms.py` loads this file for Ask, so there is one check.

A name the answer model wrote in backticks is looked up, cheapest first, in the Graphify graph
(file nodes, symbols, external modules), then on disk for paths, then in the indexed text of
code, docs and rules. A name found nowhere is a phantom. The check reports measured facts about
names; it never judges whether the answer is right. Stdlib only and fail-open, so the reply-time
check (H-065) can import it from a hook.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
import time

FENCE = re.compile(r"```.*?(```|\Z)", re.S)
SPAN = re.compile(r"`([^`\n]{2,160})`")
LINE_SUFFIX = re.compile(r"(:\d+(-\d+)?|#L\d+(-L?\d+)?)$")
IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*$")
FILE_EXT = re.compile(r"^[\w.-]+\.(py|pyi|ts|tsx|js|jsx|mjs|cjs|md|mdc|json|jsonl|ya?ml|toml|sh|ps1|"
                      r"css|html|sql|txt|cfg|ini|go|rs|java|kt|rb)$", re.I)
NOT_A_NAME = set(" \t=<>{}[]\"'|,*?$")
LITERALS = {"true", "false", "none", "null", "undefined", "nan", "self", "this", "cls"}
MAX_NAMES = 40
LOOKUP_KINDS = ("code", "doc", "rule")

_graph_cache: dict = {}


def extract_names(text: str, repo_ids=()) -> list:
    """[(display, repo or None, kind)] for each distinct backticked name worth checking.

    Fenced blocks are skipped: they hold proposed code, not claims about the repo. A span with
    whitespace or shell punctuation is a command or an expression, not a name.
    """
    out, seen = [], set()
    for raw in SPAN.findall(FENCE.sub(" ", text or "")):
        s = raw.strip()
        if not s or s[0] in "-/~@" or "://" in s or any(ch in NOT_A_NAME for ch in s):
            continue
        repo = None
        head, sep, rest = s.partition(":")
        if sep and head in repo_ids:
            repo, s = head, rest
        s = LINE_SUFFIX.sub("", s)
        if s.endswith("()"):
            s = s[:-2]
        if s.startswith("./"):
            s = s[2:]
        if len(s) < 3 or s.lower() in LITERALS or s.replace(".", "").isdigit():
            continue
        if "/" in s or FILE_EXT.match(s):
            kind = "path"
        elif IDENT.match(s):
            kind = "ident"
        else:
            continue
        key = (repo, s)
        if key not in seen:
            seen.add(key)
            out.append((("%s:%s" % (repo, s)) if repo else s, repo, s, kind))
        if len(out) >= MAX_NAMES:
            break
    return out


def _graph_names(project: str) -> dict:
    """Name sets from the project's knowledge graph, cached on the file's mtime."""
    path = os.path.join(project, ".agent-spec", "graph", "knowledge-graph.json")
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return {"paths": set(), "dirs": set(), "bases": set(), "symbols": set(), "modules": set(), "external": set()}
    hit = _graph_cache.get(path)
    if hit and hit[0] == mtime:
        return hit[1]
    try:
        with open(path, encoding="utf-8") as fh:
            g = json.load(fh)
    except (OSError, ValueError):
        g = {}
    paths = {n.get("path") or n.get("id") for n in g.get("nodes") or [] if isinstance(n, dict)}
    paths.discard(None)
    dirs = set()
    for p in paths:
        parts = p.split("/")[:-1]
        dirs.update("/".join(parts[:i]) for i in range(1, len(parts) + 1))
    bases = {p.rsplit("/", 1)[-1] for p in paths}
    modules = {os.path.splitext(b)[0] for b in bases}
    symbols, external = set(), set()
    for s in g.get("symbols") or []:
        name = str(s.get("id", "")).rsplit("::", 1)[-1] if isinstance(s, dict) else ""
        symbols.update(x for x in name.split(".") if x)
    for e in g.get("external") or []:
        name = e[0] if isinstance(e, (list, tuple)) and e else e
        if isinstance(name, str):
            external.add(name.split("/")[0])
    names = {"paths": paths, "dirs": dirs, "bases": bases, "symbols": symbols, "modules": modules,
             "external": external}
    _graph_cache[path] = (mtime, names)
    return names


def _on_disk(project: str, rel: str) -> bool:
    root = os.path.realpath(project)
    full = os.path.realpath(os.path.join(root, rel))
    return (full == root or full.startswith(root + os.sep)) and os.path.exists(full)


def _in_index(conn, name: str, kind: str) -> bool:
    if conn is None:
        return False
    marks = ",".join("?" * len(LOOKUP_KINDS))
    try:
        row = None
        if kind == "path":
            row = conn.execute("SELECT 1 FROM chunks WHERE source = ? OR source LIKE ? ESCAPE '\\' LIMIT 1",
                               (name, "%/" + name.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
                                )).fetchone()
        # A path the index does not hold (metrics/asks.jsonl, a generated file) is still real when
        # the code, docs or rules name it; an invented path appears in none of them.
        row = row or conn.execute("SELECT 1 FROM chunks WHERE kind IN (%s) AND instr(body, ?) > 0 LIMIT 1"
                                  % marks, LOOKUP_KINDS + (name,)).fetchone()
    except Exception:  # noqa: BLE001 - a broken index means "not found here", never a crash
        return False
    return row is not None


def _known(name: str, kind: str, project: str, conn) -> bool:
    g = _graph_names(project)
    if kind == "path":
        p = name.rstrip("/")
        if p in g["paths"] or p in g["dirs"] or ("/" not in p and p in g["bases"]):
            return True
        return _on_disk(project, p) or _in_index(conn, p, kind)
    parts = name.split(".")
    # An external package's attributes are not in the graph, so `os.path.join` is taken as real;
    # a repo module's are, so `retrieval.merge_ranks` must name a real symbol or appear as text.
    if parts[0] in g["external"] or parts[-1] in g["symbols"] or (len(parts) == 1 and name in g["modules"]):
        return True
    return _in_index(conn, name, kind) or (len(parts) > 1 and _in_index(conn, parts[-1], kind))


def check(text: str, sources: list) -> list:
    """Phantom names in `text`. `sources` is [(repo id or None, project path, sqlite conn or None)].

    A name prefixed with a repo id is looked up only in that repo; any other name is real if any
    source knows it. Returns the names as written (sorted, distinct). Fail-open: [] on error.
    """
    try:
        repo_ids = {rid for rid, _p, _c in sources if rid}
        phantoms = []
        for display, repo, name, kind in extract_names(text, repo_ids):
            pool = [s for s in sources if repo is None or s[0] == repo]
            if not any(_known(name, kind, project, conn) for _rid, project, conn in pool):
                phantoms.append(display)
        return sorted(set(phantoms))
    except Exception:  # noqa: BLE001 - the check must never sink the answer it annotates
        return []


# ---- command line: the reply-time check (H-065) ------------------------------------------

BUDGET_MS = 50
SECRET = re.compile(r"(?i)(password|secret|token|api[_-]?key)|\b(?:sk|pk|ghp|gho|AKIA)[-_A-Z0-9]{12,}")


def _db_path(project: str) -> str:
    return os.environ.get("AGENT_SPEC_DB") or os.path.join(project, ".agent-spec", "platform", "platform.db")


def _open_index(project: str):
    path = _db_path(project)
    if not os.path.isfile(path):
        return None
    try:
        return sqlite3.connect("file:%s?mode=ro" % path, uri=True, timeout=0.2)
    except sqlite3.Error:
        return None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Phantom-name check for one model reply (text on stdin).")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("--project", required=True)
    for key in ("event-id", "generation-id", "conversation-id"):
        c.add_argument("--" + key)
    args = ap.parse_args(argv)
    start = time.monotonic()
    text = sys.stdin.read(1 << 20)
    conn = _open_index(args.project)
    try:
        names = extract_names(text)
        found = check(text, [(None, args.project, conn)])
    finally:
        if conn is not None:
            conn.close()
    ms = round((time.monotonic() - start) * 1000, 1)
    row = {"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "event_id": args.event_id,
           "generation_id": args.generation_id, "conversation_id": args.conversation_id,
           "names": len(names), "phantoms": [n for n in found if not SECRET.search(n)][:20],
           "ms": ms, "over_budget": ms > BUDGET_MS}
    metrics = os.path.join(args.project, ".agent-spec", "metrics")
    try:
        os.makedirs(metrics, exist_ok=True)
        with open(os.path.join(metrics, "phantoms.jsonl"), "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, separators=(",", ":")) + "\n")
    except OSError:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
