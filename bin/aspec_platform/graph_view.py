"""Read-only Graphify index views for the dashboard (D-020, S-003). Stdlib only.

Reads `.agent-spec/graph/knowledge-graph.json`, `.status.json`, and `.cache.json`
with an mtime-keyed in-memory index cache so instant search across 4,500+ file repos
answers in <5 ms even before `platform.db` has been ingested.
"""
from __future__ import annotations

import json
import math
import os
import re
import threading
from collections import Counter, defaultdict

from . import common, health

VALID_KINDS = frozenset(("all", "file", "symbol", "endpoint", "topic"))
VALID_MODES = frozenset(("find", "context"))
MAX_QUERY_LEN = 200
MAX_LIMIT = 50
MAX_DEPTH = 10

_STOP = frozenset((
    "the", "and", "for", "with", "that", "this", "from", "into", "when", "where",
    "what", "why", "how", "does", "are", "is", "in", "on", "of", "to", "a", "an",
    "by", "or", "as", "it", "be", "can", "could", "should", "would", "show", "get",
    "set", "new", "test", "tests", "file", "files", "code", "bug", "error", "fails",
    "failing", "broken", "works", "work", "py", "ts", "tsx", "js", "md", "src", "bin",
))
_W_BASE, _W_SYM, _W_DIR, _TEST_FACTOR = 4, 2, 1, 0.6

_CACHE_LOCK = threading.Lock()
_INDEX_CACHE: dict[str, tuple[int, int, dict]] = {}


def _graph_path(project: str) -> str:
    return os.path.join(common.agent_spec_dir(project), "graph", "knowledge-graph.json")


def load_graph(project: str) -> dict | None:
    return common.read_json(_graph_path(project))


def _stem(word: str) -> str:
    for suf in ("ings", "ing", "ies", "ed", "es", "s"):
        if word.endswith(suf) and len(word) - len(suf) >= 3:
            word = word[: -len(suf)] + ("y" if suf == "ies" else "")
            break
    if word.endswith("e") and len(word) >= 4:
        word = word[:-1]
    return word


def _id_words(text: str) -> list[str]:
    out = []
    for chunk in re.findall(r"[A-Za-z][A-Za-z0-9]*", text or ""):
        for part in re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|[0-9]+", chunk):
            p = part.lower()
            if len(p) >= 3 or p in ("ui", "db", "id", "io"):
                out.append(_stem(p))
    return out


def _is_test_id(fid: str) -> bool:
    base = os.path.basename(fid)
    return ("/tests/" in "/" + fid or "/test/" in "/" + fid or base.startswith("test_")
            or ".test." in base or ".spec." in base or base.endswith("_test.py"))


def _compute_cycles(adj_out: dict[str, list[str]], limit: int = 25) -> list[list[str]]:
    cycles: list[list[str]] = []
    state: dict[str, int] = {}
    for start in sorted(adj_out):
        if state.get(start, 0) != 0:
            continue
        stack: list[tuple[str, int]] = [(start, 0)]
        path: list[str] = [start]
        state[start] = 1
        while stack:
            node, idx = stack[-1]
            nbrs = adj_out.get(node, ())
            if idx < len(nbrs):
                stack[-1] = (node, idx + 1)
                nxt = nbrs[idx]
                st = state.get(nxt, 0)
                if st == 1:
                    if nxt in path and len(cycles) < limit:
                        cycles.append(path[path.index(nxt):] + [nxt])
                elif st == 0:
                    state[nxt] = 1
                    path.append(nxt)
                    stack.append((nxt, 0))
            else:
                stack.pop()
                path.pop()
                state[node] = 2
    return cycles


def _build_index(raw: dict) -> dict:
    nodes = raw.get("nodes") or []
    edges = raw.get("edges") or []
    symbols = raw.get("symbols") or []
    calls = raw.get("calls") or []
    topics_raw = raw.get("topics") or {}

    nodes_by_id: dict[str, dict] = {}
    for n in nodes:
        nid = n.get("id") or n.get("path", "")
        if nid:
            nodes_by_id[nid] = n

    import_edges = []
    integration_edges = []
    ambiguous_edges = []
    invoke_edges = []  # script run by path (H-068): a dependency the import graph cannot see
    import_out: dict[str, set[str]] = defaultdict(set)
    import_in: dict[str, set[str]] = defaultdict(set)
    wires_by_file: dict[str, list[dict]] = defaultdict(list)
    ambig_by_file: dict[str, list[dict]] = defaultdict(list)

    for e in edges:
        etype = e.get("type", "imports")
        src, tgt = e.get("source", ""), e.get("target", "")
        if etype == "imports":
            import_edges.append(e)
            if src and tgt:
                import_out[src].add(tgt)
                import_in[tgt].add(src)
        elif etype in ("http", "message"):
            integration_edges.append(e)
            if src:
                wires_by_file[src].append(e)
            if tgt and tgt != src:
                wires_by_file[tgt].append(e)
        elif etype == "invokes":
            invoke_edges.append(e)
            if src:
                wires_by_file[src].append(e)
            if tgt and tgt != src:
                wires_by_file[tgt].append(e)
        elif etype == "imports_ambiguous":
            ambiguous_edges.append(e)
            if src:
                ambig_by_file[src].append(e)
            if tgt and tgt != src:
                ambig_by_file[tgt].append(e)

    adj_sorted = {k: sorted(v) for k, v in import_out.items()}
    cycles = _compute_cycles(adj_sorted)

    symbols_by_file: dict[str, list[dict]] = defaultdict(list)
    symbol_by_id: dict[str, dict] = {}
    for s in symbols:
        sid = s.get("id", "")
        fid = s.get("file", "")
        if sid and fid:
            symbols_by_file[fid].append(s)
            symbol_by_id[sid] = s
    for fid in symbols_by_file:
        symbols_by_file[fid].sort(key=lambda x: x.get("line", 0))

    callees_by_symbol: dict[str, list[dict]] = defaultdict(list)
    callers_by_symbol: dict[str, list[dict]] = defaultdict(list)
    for c in calls:
        src, tgt = c.get("source", ""), c.get("target", "")
        if src and tgt:
            conf = c.get("confidence", "high")
            callees_by_symbol[src].append({"target": tgt, "confidence": conf})
            callers_by_symbol[tgt].append({"source": src, "confidence": conf})

    file_entries = []
    endpoint_entries = []
    for nid, n in nodes_by_id.items():
        fin = len(import_in.get(nid, ()))
        fout = len(import_out.get(nid, ()))
        file_entries.append((
            nid.lower(),
            os.path.basename(nid).lower(),
            nid,
            {
                "id": nid,
                "type": n.get("type", "file"),
                "lang": n.get("lang"),
                "layer": n.get("layer"),
                "service": n.get("service"),
                "in_degree": fin,
                "out_degree": fout,
                "endpoints_count": len(n.get("endpoints") or []),
                "symbols_count": len(symbols_by_file.get(nid, ())),
            },
        ))
        routes = n.get("routes") or [f"ROUTE {ep}" for ep in (n.get("endpoints") or [])]
        for r in routes:
            endpoint_entries.append((
                r.lower(),
                nid.lower(),
                r,
                nid,
                n.get("service"),
            ))

    symbol_entries = []
    for s in symbols:
        sid = s.get("id", "")
        short = sid.split("::", 1)[1] if "::" in sid else sid
        symbol_entries.append((
            short.lower(),
            sid.lower(),
            short,
            s,
        ))

    topic_entries = []
    for topic, info in topics_raw.items():
        topic_entries.append((topic.lower(), topic, info))

    # Pre-index stemmed terms per file so Task Context Pack queries execute in <5 ms.
    per_file_terms: dict[str, dict[str, int]] = defaultdict(dict)

    def credit(fid: str, word: str, weight: int) -> None:
        if per_file_terms[fid].get(word, 0) < weight:
            per_file_terms[fid][word] = weight

    for nid in nodes_by_id:
        for w in _id_words(os.path.basename(nid)):
            credit(nid, w, _W_BASE)
        for w in _id_words(os.path.dirname(nid)):
            credit(nid, w, _W_DIR)
    for s in symbols:
        short = s.get("id", "").split("::", 1)[-1]
        fid = s.get("file", "")
        if fid in nodes_by_id:
            for w in _id_words(short):
                credit(fid, w, _W_SYM)

    total_files = max(1, len(nodes_by_id))
    df: Counter[str] = Counter()
    for hits in per_file_terms.values():
        df.update(hits.keys())
    term_idf = {t: math.log(1 + total_files / count) for t, count in df.items()}

    return {
        "raw": raw,
        "nodes_by_id": nodes_by_id,
        "import_edges": import_edges,
        "integration_edges": integration_edges,
        "ambiguous_edges": ambiguous_edges,
        "invoke_edges": invoke_edges,
        "import_out": {k: sorted(v) for k, v in import_out.items()},
        "import_in": {k: sorted(v) for k, v in import_in.items()},
        "wires_by_file": dict(wires_by_file),
        "ambig_by_file": dict(ambig_by_file),
        "cycles": cycles,
        "symbols_by_file": dict(symbols_by_file),
        "symbol_by_id": symbol_by_id,
        "callees_by_symbol": dict(callees_by_symbol),
        "callers_by_symbol": dict(callers_by_symbol),
        "file_entries": file_entries,
        "symbol_entries": symbol_entries,
        "endpoint_entries": endpoint_entries,
        "topic_entries": topic_entries,
        "per_file_terms": dict(per_file_terms),
        "term_idf": term_idf,
    }


def _get_graph_index(project: str) -> dict | None:
    path = _graph_path(project)
    try:
        st = os.stat(path)
    except OSError:
        return None
    key = os.path.realpath(project)
    with _CACHE_LOCK:
        hit = _INDEX_CACHE.get(key)
        if hit and hit[0] == st.st_mtime_ns and hit[1] == st.st_size:
            return hit[2]
    raw = common.read_json(path)
    if not isinstance(raw, dict):
        return None
    built = _build_index(raw)
    with _CACHE_LOCK:
        _INDEX_CACHE[key] = (st.st_mtime_ns, st.st_size, built)
    return built


def _safe_file_bytes(project: str, rel_path: str) -> int:
    if not rel_path:
        return 0
    root = os.path.realpath(project)
    full = os.path.realpath(os.path.join(root, rel_path))
    if full != root and not full.startswith(root + os.sep):
        return 0
    try:
        return os.path.getsize(full)
    except OSError:
        return 0


def _cache_entry_count(project: str) -> int | None:
    cpath = os.path.join(common.agent_spec_dir(project), "graph", ".cache.json")
    data = common.read_json(cpath)
    if isinstance(data, dict):
        return len(data.get("entries", data))
    return None


def _pipeline_meta(project: str, gh: dict, idx: dict | None) -> dict:
    raw = idx["raw"] if idx else {}
    stats = raw.get("stats") or {}
    langs = stats.get("languages") or {}
    ast_files = langs.get("python", 0)
    regex_files = sum(langs.get(k, 0) for k in ("java", "kotlin", "typescript", "javascript"))
    total_lang = sum(langs.values())
    other_files = max(0, total_lang - ast_files - regex_files)
    internal_edges = stats.get("internal_edges", 0)
    ext_total = sum(count for _, count in (raw.get("external") or []))
    denom = internal_edges + ext_total
    internal_pct = round(100.0 * internal_edges / denom, 1) if denom else 0.0

    files_total = gh.get("files") or stats.get("files") or 0
    reparsed = gh.get("reparsed")
    cached_hits = max(0, files_total - reparsed) if (reparsed is not None and files_total) else None

    return {
        "state": gh.get("state", "missing"),
        "built": gh.get("built", False),
        "finished": gh.get("finished"),
        "age_s": gh.get("age_s"),
        "duration_ms": gh.get("duration_ms"),
        "reparsed": reparsed,
        "cached_hits": cached_hits,
        "cache_entries": _cache_entry_count(project) if gh.get("built") else None,
        "cache_bytes": gh.get("cache_bytes", 0),
        "graph_bytes": gh.get("graph_bytes", 0),
        "head": gh.get("head"),
        "graph_git": gh.get("graph_git"),
        "error": gh.get("error"),
        "last_failure": gh.get("last_failure"),
        "parser_breakdown": {
            "ast_files": ast_files,
            "regex_files": regex_files,
            "other_files": other_files,
        },
        "internal_resolution_pct": internal_pct,
        "security_note": "Structural index only: file paths, imports, signatures, routes and edges. Zero source code blobs stored.",
        "stages": [
            {
                "id": "walk",
                "title": "Walk & Scope",
                "detail": "Scans 22 source extensions while pruning .gitignore, build artifacts, node_modules, target & .agent-spec.",
                "metric_label": "Files indexed",
                "metric_value": files_total,
            },
            {
                "id": "parse",
                "title": "Incremental Parse",
                "detail": "Python uses ast.parse; Java/Kotlin/TS/JS use symbol & import regex extractors with mtime/size .cache.json skip.",
                "metric_label": "Reparsed last run",
                "metric_value": reparsed if reparsed is not None else files_total,
            },
            {
                "id": "wire",
                "title": "Resolve & Wire",
                "detail": "Resolves internal modules & packages, quarantines ambiguous names, and wires HTTP endpoints & message topics.",
                "metric_label": "Internal edges",
                "metric_value": internal_edges,
            },
            {
                "id": "checks",
                "title": "Calls & Architecture",
                "detail": "Builds symbol call edges, runs DFS cycle detection, and checks cross-layer import violations.",
                "metric_label": "Symbols mapped",
                "metric_value": len(raw.get("symbols") or []),
            },
            {
                "id": "hooks",
                "title": "Hooks & Refresh",
                "detail": "Updated deterministically by git hooks (checkout/merge/rewrite) and Cursor stop hook (.graph-dirty).",
                "metric_label": "Last build",
                "metric_value": "%d ms" % (gh.get("duration_ms") or 0),
            },
        ],
    }


def _roi_summary(project: str, conn) -> dict | None:
    """Tokens the graph kept out of chat contexts: the same `skill_savings` lever Today shows,
    so the two pages never disagree. Graph queries are counted from the traced tool spans."""
    if conn is None:
        return None
    try:
        from . import skill_savings, traces
        all_t, all_s = traces.all_traces(project, conn)
        sv = skill_savings.overview(project, conn, all_t, all_s)
        queries = sum(1 for s in all_s if s.get("kind") == "tool"
                      and ((s.get("attributes") or {}).get("category") == "graph"))
        return {"estimate": True, "graph_queries": queries,
                "saved_tokens": (sv.get("by_lever") or {}).get("graph") or 0}
    except Exception:
        return None


def match_graph_node(graph_or_idx: dict, file_arg: str) -> str | None:
    if not file_arg:
        return None
    key = file_arg.replace("\\", "/").lstrip("./")
    if "nodes_by_id" in graph_or_idx:
        by_id = graph_or_idx["nodes_by_id"]
        if key in by_id:
            return key
        ends = [nid for nid in by_id if nid.endswith(key)]
        return ends[0] if len(ends) == 1 else None
    nodes = graph_or_idx.get("nodes", [])
    by_id = {n.get("id", ""): n for n in nodes}
    if key in by_id:
        return key
    ends = [n.get("id", "") for n in nodes if n.get("id", "").endswith(key)]
    return ends[0] if len(ends) == 1 else None


def overview(project: str, conn, include: str = "imports") -> dict:
    gh = health.graph_health(project)
    idx = _get_graph_index(project)
    db_stats = {}
    if conn is not None:
        try:
            row = conn.execute(
                "SELECT files, edges, symbols, cycles, age_s, ts FROM graph_stats ORDER BY ts DESC LIMIT 1"
            ).fetchone()
            db_stats = dict(row) if row else {}
        except Exception:
            db_stats = {}

    pipeline = _pipeline_meta(project, gh, idx)
    roi = _roi_summary(project, conn)

    if not idx:
        return {
            "built": False,
            "state": gh.get("state", "missing"),
            "error": gh.get("error"),
            "nodes": [],
            "edges": [],
            "integration_edges": [],
            "ambiguous_edges": [],
            "invoke_edges": [],
            "stats": db_stats,
            "services": {},
            "layer_violations": [],
            "conventions": {},
            "topics": {},
            "external": [],
            "cycles": [],
            "orphans": [],
            "orphan_count": 0,
            "symbols_count": 0,
            "calls_count": 0,
            "unresolved_count": 0,
            "endpoints": [],
            "pipeline": pipeline,
            "roi": roi,
        }

    raw = idx["raw"]
    nodes = [dict(entry[3]) for entry in idx["file_entries"]]
    edges = list(idx["import_edges"])
    if include == "all":
        edges.extend(idx["integration_edges"])
        edges.extend(idx["ambiguous_edges"])

    endpoints = [
        {"route": route, "file": fid, "service": svc}
        for _, _, route, fid, svc in idx["endpoint_entries"][:200]
    ]
    invoked = {x for e in idx["invoke_edges"] for x in (e.get("source"), e.get("target")) if x}
    orphans = [  # a script only ever run by path is wired, not an orphan
        n["id"] for n in nodes if n["in_degree"] == 0 and n["out_degree"] == 0 and n["id"] not in invoked
    ]

    # The graph file is what the canvas draws; the DB row only moves on ingest and is often
    # older ("220 files" beside a 239-node canvas). It fills gaps, never overrides.
    stats = {**db_stats, **dict(raw.get("stats") or {})}
    stats["files"] = len(nodes)
    if gh.get("age_s") is not None:
        stats["age_s"] = gh["age_s"]
    return {
        "built": True,
        "state": gh.get("state", "current"),
        "error": gh.get("error"),
        "version": raw.get("version"),
        "generated": raw.get("generated"),
        "stack": raw.get("stack"),
        "nodes": nodes,
        "edges": edges,
        "integration_edges": idx["integration_edges"],
        "ambiguous_edges": idx["ambiguous_edges"][:200],
        "invoke_edges": idx["invoke_edges"][:500],
        "stats": stats,
        "services": raw.get("services") or {},
        "layer_violations": raw.get("layer_violations") or [],
        "conventions": raw.get("conventions") or {},
        "topics": raw.get("topics") or {},
        "external": (raw.get("external") or [])[:30],
        "cycles": idx["cycles"],
        "orphans": orphans[:100],
        "orphan_count": raw.get("orphan_count", len(orphans)),
        "symbols_count": len(raw.get("symbols") or []),
        "calls_count": len(raw.get("calls") or []),
        "unresolved_count": len(raw.get("unresolved_imports") or {}),
        "endpoints": endpoints,
        "pipeline": pipeline,
        "roi": roi,
    }


def blast_radius(project: str, file_arg: str, depth: int = 2) -> dict:
    idx = _get_graph_index(project)
    if not idx:
        return {"target": file_arg, "direct_dependents": [], "transitive_count": 0, "blast_files": []}
    node = match_graph_node(idx, file_arg)
    if not node:
        return {"target": file_arg, "direct_dependents": [], "transitive_count": 0,
                "blast_files": [], "error": "not_found"}
    import_in = idx["import_in"]
    direct = list(import_in.get(node, ()))
    seen, frontier = set(direct) | {node}, set(direct)
    capped = max(1, min(int(depth), MAX_DEPTH))
    for _level in range(2, capped + 1):
        frontier = {src for tgt in frontier for src in import_in.get(tgt, ())} - seen
        if not frontier:
            break
        seen |= frontier
    blast = sorted(seen - {node})
    return {
        "target": node,
        "direct_dependents": direct,
        "transitive_count": len(blast),
        "blast_files": blast,
    }


def _match_score(needle: str, primary: str, full: str) -> int | None:
    if primary == needle or full == needle:
        return 100
    if primary.startswith(needle):
        return 80
    if needle in primary:
        return 60
    if needle in full:
        return 40
    tokens = [t for t in needle.split() if t]
    if len(tokens) > 1 and all(t in full for t in tokens):
        return 30
    return None


def _context_pack(project: str, idx: dict, query: str, limit: int) -> dict:
    words = []
    for w in _id_words(query):
        if w not in _STOP and w not in words:
            words.append(w)
    if not words:
        return {"query": query, "mode": "context", "terms": [], "hits": [],
                "context_files": [], "edges": [], "token_proof": None}

    terms = set(words)
    per_file = idx["per_file_terms"]
    term_idf = idx["term_idf"]
    nodes_by_id = idx["nodes_by_id"]
    import_in = idx["import_in"]
    import_out = idx["import_out"]

    scores: dict[str, float] = {}
    for fid, fterms in per_file.items():
        matched: dict[str, int] = {}
        for word, weight in fterms.items():
            if word in terms and matched.get(word, 0) < weight:
                matched[word] = weight
            elif len(word) >= 4:
                for t in terms:
                    if len(t) >= 4 and (word.startswith(t) or t.startswith(word)):
                        w = max(1, weight - 1)
                        if matched.get(t, 0) < w:
                            matched[t] = w
        if matched:
            scores[fid] = round(sum(w * term_idf.get(t, 1.0) for t, w in matched.items()), 3)

    if not scores:
        return {"query": query, "mode": "context", "terms": words, "hits": [],
                "context_files": [], "edges": [], "token_proof": None}

    wants_tests = re.search(r"\btests?\b|\bspec\b|pytest|vitest", query, re.I) is not None
    test_weight = 1.25 if wants_tests else _TEST_FACTOR
    ranked = sorted(
        scores,
        key=lambda fid: (
            -(scores[fid] * (test_weight if _is_test_id(fid) else 1.0)),
            -len(import_in.get(fid, ())),
            fid,
        ),
    )

    budget = max(4, min(limit, 18))
    seeds = ranked[: max(3, budget // 3)]
    neighbours: Counter[str] = Counter()
    for s in seeds:
        for t in import_out.get(s, ()):
            neighbours[t] += 1
        for src in import_in.get(s, ()):
            neighbours[src] += 1

    picked: list[tuple[str, str]] = []
    seen: set[str] = set()
    for nid in seeds:
        if nid in nodes_by_id and nid not in seen:
            seen.add(nid)
            picked.append((nid, "match"))
    for nid, _ in neighbours.most_common():
        if len(picked) >= budget:
            break
        if nid in nodes_by_id and nid not in seen:
            seen.add(nid)
            picked.append((nid, "neighbour"))

    lines = [f"=== context for: {query} ===", f"terms: {' '.join(words)}   files: {len(picked)} of {len(nodes_by_id)}", ""]
    context_files = []
    raw_bytes = 0
    for nid, why in picked:
        meta = nodes_by_id[nid]
        fin = len(import_in.get(nid, ()))
        fbytes = _safe_file_bytes(project, nid)
        raw_bytes += fbytes
        lines.append(f"  {nid}")
        lines.append(f"      {why} | layer={meta.get('layer', '?')} | service={meta.get('service') or '-'} | dependents={fin}")
        context_files.append({
            "kind": "file",
            "id": nid,
            "file": nid,
            "reason": why,
            "score": scores.get(nid, 0.0),
            "layer": meta.get("layer"),
            "lang": meta.get("lang"),
            "service": meta.get("service"),
            "in_degree": fin,
            "bytes": fbytes,
        })
    lines.append("\nRead these. Do not walk the tree for more.")
    pack_text = "\n".join(lines)
    pack_bytes = len(pack_text.encode("utf-8"))
    reduction_pct = round(100.0 * max(0, raw_bytes - pack_bytes) / raw_bytes, 1) if raw_bytes > 0 else 0.0

    # Deterministic structural edges between picked files (imports + top symbol calls) for Explain UX.
    picked_set = {nid for nid, _ in picked}
    pack_edges: list[dict] = []
    seen_pack_edges: set[tuple[str, str, str, str]] = set()
    for nid, _ in picked:
        for tgt in import_out.get(nid, ()):
            if tgt in picked_set and tgt != nid:
                key = (nid, tgt, "imports", "")
                if key not in seen_pack_edges:
                    seen_pack_edges.add(key)
                    pack_edges.append({"source": nid, "target": tgt, "type": "imports", "confidence": "extracted"})
    sym_by_id = idx["symbol_by_id"]
    callees_by_sym = idx["callees_by_symbol"]
    for nid, _ in picked:
        for s in idx["symbols_by_file"].get(nid, ()):
            sid = s.get("id", "")
            for c in callees_by_sym.get(sid, ()):
                t_sym = sym_by_id.get(c["target"], {})
                tgt_file = t_sym.get("file") or c["target"].split("::", 1)[0]
                if tgt_file in picked_set and tgt_file != nid:
                    short_sym = c["target"].split("::", 1)[1] if "::" in c["target"] else c["target"]
                    conf = "extracted" if c.get("confidence", "high") == "high" else "name-resolved"
                    key = (nid, tgt_file, "calls", short_sym)
                    if key not in seen_pack_edges:
                        seen_pack_edges.add(key)
                        pack_edges.append({
                            "source": nid,
                            "target": tgt_file,
                            "type": "calls",
                            "symbol": short_sym,
                            "line": s.get("line"),
                            "confidence": conf,
                        })
                if len(pack_edges) >= 24:
                    break
            if len(pack_edges) >= 24:
                break
        if len(pack_edges) >= 24:
            break

    return {
        "query": query,
        "mode": "context",
        "terms": words,
        "hits": context_files,
        "context_files": context_files,
        "edges": pack_edges,
        "pack_text": pack_text,
        "cli_command": f'python3 ./.agent-spec/bin/graphify-cli.py context "{query}"',
        "console_prompt": f"Using graphify context for '{query}': focus on " + ", ".join(c["file"] for c in context_files[:5]),
        "token_proof": {
            "raw_bytes": raw_bytes,
            "graphify_bytes": pack_bytes,
            "raw_tokens_est": raw_bytes // 4,
            "graphify_tokens_est": max(1, pack_bytes // 4),
            "reduction_pct": reduction_pct,
            "files_compared": len(context_files),
        },
    }


def search(project: str, query: str, kind: str = "all", mode: str = "find", limit: int = 30) -> dict:
    if kind not in VALID_KINDS:
        raise ValueError(f"invalid kind: {kind}")
    if mode not in VALID_MODES:
        raise ValueError(f"invalid mode: {mode}")
    q = (query or "").strip()[:MAX_QUERY_LEN]
    lim = max(1, min(int(limit), MAX_LIMIT))
    idx = _get_graph_index(project)
    if not idx or not q:
        return {"query": q, "kind": kind, "mode": mode, "hits": [],
                "counts_by_kind": {"file": 0, "symbol": 0, "endpoint": 0, "topic": 0},
                "truncated": False}

    if mode == "context":
        return _context_pack(project, idx, q, lim)

    needle = q.lower()
    hits = []
    counts = {"file": 0, "symbol": 0, "endpoint": 0, "topic": 0}

    if kind in ("all", "file"):
        matched_files = []
        for full_l, base_l, nid, meta in idx["file_entries"]:
            sc = _match_score(needle, base_l, full_l)
            if sc is not None:
                matched_files.append((sc, meta["in_degree"], nid, meta))
        counts["file"] = len(matched_files)
        matched_files.sort(key=lambda x: (-x[0], -x[1], x[2]))
        for sc, _fin, nid, meta in matched_files[:lim]:
            hits.append({
                "kind": "file",
                "id": nid,
                "label": os.path.basename(nid),
                "sublabel": nid,
                "file": nid,
                "lang": meta.get("lang"),
                "layer": meta.get("layer"),
                "service": meta.get("service"),
                "in_degree": meta["in_degree"],
                "score": sc,
            })

    if kind in ("all", "symbol"):
        matched_syms = []
        for short_l, sid_l, short, sym in idx["symbol_entries"]:
            sc = _match_score(needle, short_l, sid_l)
            if sc is not None:
                matched_syms.append((sc, short, sym))
        counts["symbol"] = len(matched_syms)
        matched_syms.sort(key=lambda x: (-x[0], len(x[1]), x[2].get("id", "")))
        for sc, short, sym in matched_syms[:lim]:
            hits.append({
                "kind": "symbol",
                "id": sym["id"],
                "label": short,
                "sublabel": f"{sym['file']}:{sym['line']}",
                "file": sym["file"],
                "line": sym["line"],
                "sym_kind": sym.get("kind"),
                "score": sc,
            })

    if kind in ("all", "endpoint"):
        matched_eps = []
        for route_l, fid_l, route, fid, svc in idx["endpoint_entries"]:
            sc = _match_score(needle, route_l, f"{route_l} {fid_l}")
            if sc is not None:
                matched_eps.append((sc, route, fid, svc))
        counts["endpoint"] = len(matched_eps)
        matched_eps.sort(key=lambda x: (-x[0], x[1], x[2]))
        for sc, route, fid, svc in matched_eps[:lim]:
            hits.append({
                "kind": "endpoint",
                "id": f"{fid}::{route}",
                "label": route,
                "sublabel": fid,
                "file": fid,
                "service": svc,
                "score": sc,
            })

    if kind in ("all", "topic"):
        matched_topics = []
        for t_l, topic, info in idx["topic_entries"]:
            sc = _match_score(needle, t_l, t_l)
            if sc is not None:
                producers = info.get("producers", []) if isinstance(info, dict) else []
                consumers = info.get("consumers", []) if isinstance(info, dict) else []
                matched_topics.append((sc, topic, producers, consumers))
        counts["topic"] = len(matched_topics)
        matched_topics.sort(key=lambda x: (-x[0], x[1]))
        for sc, topic, producers, consumers in matched_topics[:lim]:
            first_file = (producers + consumers or [""])[0]
            hits.append({
                "kind": "topic",
                "id": f"topic::{topic}",
                "label": topic,
                "sublabel": f"{len(producers)} producers · {len(consumers)} consumers",
                "file": first_file,
                "files": sorted(set(producers + consumers)),
                "score": sc,
            })

    if kind == "all":
        hits.sort(key=lambda h: (-h["score"], {"file": 0, "endpoint": 1, "symbol": 2, "topic": 3}[h["kind"]], h["label"]))
        truncated = len(hits) > lim or any(v > lim for v in counts.values())
        hits = hits[:lim]
    else:
        truncated = counts[kind] > len(hits)

    return {
        "query": q,
        "kind": kind,
        "mode": mode,
        "hits": hits,
        "counts_by_kind": counts,
        "truncated": truncated,
    }


def node_detail(project: str, file_arg: str, depth: int = 3) -> dict | None:
    idx = _get_graph_index(project)
    if not idx:
        return None
    nid = match_graph_node(idx, file_arg)
    if not nid:
        return None

    node = idx["nodes_by_id"][nid]
    blast = blast_radius(project, nid, depth=depth)
    imports = idx["import_out"].get(nid, [])
    wires = []
    for e in idx["wires_by_file"].get(nid, []):
        direction = "outgoing" if e.get("source") == nid else "incoming"
        other = e.get("target") if direction == "outgoing" else e.get("source")
        wires.append({
            "type": e.get("type"),
            "direction": direction,
            "other": other,
            "detail": e.get("detail", ""),
        })

    ambiguous = []
    for e in idx["ambig_by_file"].get(nid, []):
        direction = "outgoing" if e.get("source") == nid else "incoming"
        other = e.get("target") if direction == "outgoing" else e.get("source")
        ambiguous.append({
            "direction": direction,
            "other": other,
            "detail": e.get("detail", ""),
        })

    symbols_out = []
    for s in idx["symbols_by_file"].get(nid, []):
        sid = s["id"]
        short = sid.split("::", 1)[1] if "::" in sid else sid
        callees = [
            {
                "symbol": c["target"].split("::", 1)[1] if "::" in c["target"] else c["target"],
                "target": c["target"],
                "file": idx["symbol_by_id"].get(c["target"], {}).get("file", c["target"].split("::", 1)[0]),
                "line": idx["symbol_by_id"].get(c["target"], {}).get("line"),
                "confidence": c["confidence"],
            }
            for c in idx["callees_by_symbol"].get(sid, [])
        ]
        callers = [
            {
                "symbol": c["source"].split("::", 1)[1] if "::" in c["source"] else c["source"],
                "source": c["source"],
                "file": idx["symbol_by_id"].get(c["source"], {}).get("file", c["source"].split("::", 1)[0]),
                "line": idx["symbol_by_id"].get(c["source"], {}).get("line"),
                "confidence": c["confidence"],
            }
            for c in idx["callers_by_symbol"].get(sid, [])
        ]
        symbols_out.append({
            "id": sid,
            "name": short,
            "kind": s.get("kind", "function"),
            "line": s.get("line", 0),
            "callees": callees,
            "callers": callers,
        })

    # Measured token proof: size of `graphify query` response vs. raw bytes of target + blast radius.
    target_bytes = _safe_file_bytes(project, nid)
    direct = blast["direct_dependents"]
    blast_files = blast["blast_files"]
    naive_files = [nid] + (blast_files if blast_files else [])
    blast_raw_bytes = sum(_safe_file_bytes(project, f) for f in naive_files)

    summary_lines = [f"=== {nid} ===", f"[IMPORTS] {len(imports)}"] + [f"  -> {i}" for i in imports[:20]]
    summary_lines += [f"[BLAST RADIUS] {len(direct)} direct, {len(blast_files)} transitive"] + [f"  <- {d}" for d in direct[:20]]
    graphify_bytes = len("\n".join(summary_lines).encode("utf-8"))
    reduction_pct = round(100.0 * max(0, blast_raw_bytes - graphify_bytes) / blast_raw_bytes, 1) if blast_raw_bytes > 0 else 0.0

    return {
        "node": {
            "id": nid,
            "type": node.get("type", "file"),
            "lang": node.get("lang"),
            "layer": node.get("layer"),
            "service": node.get("service"),
            "endpoints": node.get("endpoints") or [],
            "routes": node.get("routes") or [],
            "http_calls": node.get("http_calls") or [],
            "produces": node.get("produces") or [],
            "consumes": node.get("consumes") or [],
            "bytes": target_bytes,
        },
        "imports": imports,
        "direct_dependents": direct,
        "blast_files": blast_files,
        "transitive_count": blast["transitive_count"],
        "integration": wires,
        "ambiguous": ambiguous,
        "symbols": symbols_out,
        "cli_command": f'python3 ./.agent-spec/bin/graphify-cli.py query --file "{nid}" --depth {depth}',
        "token_proof": {
            "target_bytes": target_bytes,
            "blast_raw_bytes": blast_raw_bytes,
            "files_in_scope": len(naive_files),
            "graphify_bytes": graphify_bytes,
            "naive_tokens_est": blast_raw_bytes // 4,
            "graphify_tokens_est": max(1, graphify_bytes // 4),
            "reduction_pct": reduction_pct,
        },
    }
