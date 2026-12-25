#!/usr/bin/env python3
"""Graphify query engine.

Answer structural questions from the graph instead of reading the tree. Every
answer here costs a few hundred tokens; the equivalent file reads cost tens of
thousands.
"""
import math
import os
import sys
import json
import argparse
import re

# Cycle detection recurses to the depth of the longest import chain.
sys.setrecursionlimit(10000)
from collections import Counter, defaultdict

GRAPH_PATH = os.path.join(os.getcwd(), ".agent-spec", "graph", "knowledge-graph.json")


def load_graph():
    if not os.path.exists(GRAPH_PATH):
        sys.exit(f"No graph at {GRAPH_PATH}. Run ./.agent-spec/bin/agent-spec-index first.")
    with open(GRAPH_PATH) as f:
        graph = json.load(f)
    try:
        version = float(str(graph.get("version", "0")).split(".")[0])
    except ValueError:
        version = 0.0
    if version < 3:
        print("! graph was built by an older Graphify and has unresolved edges.\n"
              "  Rebuild it: ./.agent-spec/bin/agent-spec-index\n", file=sys.stderr)
    return graph


def match_node(graph, target):
    """Resolve a user-typed path to exactly one node id."""
    ids = [n["id"] for n in graph.get("nodes", [])]
    if target in ids:
        return target
    needle = target.replace(os.sep, "/").lstrip("./")
    hits = [i for i in ids if i.endswith(needle)]
    if not hits:
        hits = [i for i in ids if needle in i]
    if not hits:
        print(f"No file matching '{target}'.")
        return None
    if len(hits) > 1:
        print(f"'{target}' is ambiguous — {len(hits)} matches:")
        for h in hits[:10]:
            print(f"  {h}")
        return None
    return hits[0]


def cmd_query(graph, args):
    """Imports, scripts run by path, and the blast radius over both, from resolved edges only."""
    node = match_node(graph, args.file)
    if not node:
        return 1
    edges = graph.get("edges", [])
    src_edges = [e for e in edges if e.get("type", "imports") == "imports"]
    imports = sorted({e["target"] for e in src_edges if e["source"] == node})
    # A script run by its path (subprocess, importlib) breaks its callers as surely as an
    # import does: they count toward the blast radius, marked so the reader knows which.
    run_edges = [e for e in edges if e.get("type") == "invokes"]
    runs = sorted({e["target"] for e in run_edges if e["source"] == node})
    runners = {e["source"] for e in run_edges if e["target"] == node}
    importers = {e["source"] for e in src_edges if e["target"] == node}
    dependents = sorted(importers | runners)
    dep_edges = src_edges + run_edges
    wires = [e for e in edges if e.get("type") in ("http", "message")
             and node in (e["source"], e["target"])]
    ambiguous = [e for e in edges if e.get("type") == "imports_ambiguous"
                 and node in (e["source"], e["target"])]

    print(f"=== {node} ===")
    print(f"\n[IMPORTS] {len(imports)} internal")
    for i in imports:
        print(f"  -> {i}")
    if not imports:
        print("  (none)")
    if runs:
        print(f"\n[RUNS] {len(runs)} scripts called by path")
        for r in runs:
            print(f"  -> {r}")
    label = "import or run this" if runners else "import this"
    print(f"\n[BLAST RADIUS] {len(dependents)} files {label}")
    for d in dependents:
        print(f"  <- {d}" + ("  (runs it by path)" if d in runners and d not in importers else ""))
    if not dependents:
        print("  (none — safe to change in isolation, or dead code)")

    if wires:
        print(f"\n[INTEGRATION] {len(wires)} edges no import graph can see")
        for e in wires:
            arrow = "->" if e["source"] == node else "<-"
            other = e["target"] if e["source"] == node else e["source"]
            print(f"  {arrow} {other}  ({e['type']}: {e.get('detail', '')})")

    if ambiguous:
        print(f"\n[LOW CONFIDENCE] {len(ambiguous)} ambiguous imports — verify before trusting")
        for e in ambiguous:
            arrow = "->" if e["source"] == node else "<-"
            other = e["target"] if e["source"] == node else e["source"]
            print(f"  {arrow} {other}  (import '{e.get('detail', '')}' matched several files)")

    if args.depth > 1:
        seen, frontier = set(dependents) | {node}, set(dependents)
        for level in range(2, args.depth + 1):
            frontier = {e["source"] for e in dep_edges if e["target"] in frontier} - seen
            if not frontier:
                break
            seen |= frontier
            print(f"\n[BLAST RADIUS depth {level}] {len(frontier)} files")
            for d in sorted(frontier):
                print(f"  <- {d}")
    _print_arch_briefs(graph, [node] + imports + dependents)
    return 0


def _scan_arch_briefs_fallback():
    arch_dir = os.path.join(os.getcwd(), ".agent-spec", "arch")
    if not os.path.isdir(arch_dir):
        return []
    out = []
    for name in sorted(os.listdir(arch_dir)):
        if not name.endswith(".md"):
            continue
        try:
            with open(os.path.join(arch_dir, name), encoding="utf-8") as fh:
                raw = fh.read()
        except OSError:
            continue
        m = re.match(r"---\r?\n(.*?)\r?\n---", raw, re.S)
        if not m:
            continue
        meta = {"topic": "", "files": [], "modules": []}
        cur_key = None
        for line in m.group(1).splitlines():
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            item_m = re.match(r"^\s+-\s+(.*)$", line)
            if item_m and cur_key in ("files", "modules"):
                val = item_m.group(1).strip().strip("\"'")
                if val:
                    meta[cur_key].append(val)
                continue
            if ":" in line and not line[0].isspace():
                k, v = line.split(":", 1)
                cur_key = k.strip()
                v = v.strip()
                if cur_key in ("files", "modules"):
                    if v.startswith("[") and v.endswith("]"):
                        inner = v[1:-1].strip()
                        meta[cur_key] = [x.strip().strip("\"'") for x in inner.split(",") if x.strip()] if inner else []
                    elif v:
                        meta[cur_key] = [v.strip("\"'")]
                    else:
                        meta[cur_key] = []
                elif cur_key == "topic":
                    meta["topic"] = v.strip("\"'")
        out.append({
            "path": ".agent-spec/arch/" + name,
            "slug": name[:-3],
            "topic": meta["topic"] or name[:-3],
            "modules": [mod.strip("/") for mod in meta["modules"] if mod.strip("/")],
            "files": [f.lstrip("./") for f in meta["files"]],
        })
    return out


def _print_arch_briefs(graph, target_files, words=(), limit=3):
    briefs = graph.get("arch_briefs")
    if briefs is None:
        briefs = _scan_arch_briefs_fallback()
    if not briefs:
        return
    fset = {f.lstrip("./") for f in target_files}
    wset = {w.lower() for w in words if len(w) >= 3}
    scored = []
    for b in briefs:
        score = 0
        b_files = set(b.get("files") or [])
        score += 3 * len(fset & b_files)
        for mod in b.get("modules") or []:
            prefix = mod.rstrip("/") + "/"
            if any(f == mod or f.startswith(prefix) for f in fset):
                score += 2
        if wset:
            label = ((b.get("topic") or "") + " " + (b.get("slug") or "")).lower()
            score += sum(1 for w in wset if w in label)
        if score > 0:
            scored.append((score, b["path"], b.get("topic") or b.get("slug") or ""))
    if not scored:
        return
    scored.sort(key=lambda r: (-r[0], r[1]))
    print("\n[ARCH BRIEFS] scoped context (<= 3 KB each)")
    for _, path, topic in scored[:limit]:
        print(f"  {path} — {topic}")


def cmd_search(graph, args):
    keyword = args.keyword.lower()
    hits = [n for n in graph.get("nodes", []) if keyword in n["path"].lower()]
    fan_in = Counter(e["target"] for e in graph.get("edges", []))
    print(f"=== '{args.keyword}' — {len(hits)} files ===")
    for n in sorted(hits, key=lambda x: -fan_in[x["id"]])[:40]:
        print(f"  {n['id']}  ({fan_in[n['id']]} dependents)")
    if not hits:
        print("  (none)")
    return 0


def cmd_stats(graph, args):
    stats = graph.get("stats", {})
    print(f"=== {graph.get('project')} ===")
    print(f"Stack: {graph.get('stack', 'Unknown')}")
    print(f"Files: {stats.get('files')}   Internal edges: {stats.get('internal_edges')}   "
          f"Tests: {stats.get('test_files')}   Cycles: {stats.get('cycles')}")
    langs = stats.get("languages", {})
    if langs:
        print("Languages: " + ", ".join(f"{k} {v}" for k, v in langs.items()))
    print("\nMost depended-upon (change these carefully):")
    for path, count in stats.get("most_depended", [])[:10]:
        print(f"  {count:4d}  {path}")
    print("\nTop external packages:")
    for name, count in stats.get("top_external", [])[:10]:
        print(f"  {count:4d}  {name}")
    return 0


def _clusters(adjacency):
    """Strongly connected components with a cycle, sorted, largest first (Tarjan, iterative)."""
    index, low, on_stack, stack, clusters, counter = {}, {}, set(), [], [], 0
    for root in sorted(set(adjacency) | {t for ts in adjacency.values() for t in ts}):
        if root in index:
            continue
        index[root] = low[root] = counter
        counter += 1
        stack.append(root)
        on_stack.add(root)
        work = [(root, iter(sorted(adjacency.get(root, ()))))]
        while work:
            node, children = work[-1]
            for nxt in children:
                if nxt not in index:
                    index[nxt] = low[nxt] = counter
                    counter += 1
                    stack.append(nxt)
                    on_stack.add(nxt)
                    work.append((nxt, iter(sorted(adjacency.get(nxt, ())))))
                    break
                if nxt in on_stack:
                    low[node] = min(low[node], index[nxt])
            else:
                work.pop()
                if work:
                    low[work[-1][0]] = min(low[work[-1][0]], low[node])
                if low[node] == index[node]:
                    members = []
                    while True:
                        m = stack.pop()
                        on_stack.discard(m)
                        members.append(m)
                        if m == node:
                            break
                    if len(members) > 1 or node in adjacency.get(node, ()):
                        clusters.append(sorted(members))
    return sorted(clusters, key=lambda c: (-len(c), c))


def cmd_cycles(graph, args):
    """Import cycles, recomputed from the resolved edges, as clusters of files that import one
    another (strongly connected components; the same as graphify-build.py find_cycles)."""
    adjacency = defaultdict(set)
    for e in graph.get("edges", []):
        if e.get("type", "imports") == "imports":
            adjacency[e["source"]].add(e["target"])
    cycles = _clusters(adjacency)
    print(f"=== {len(cycles)} import cycles ({sum(len(c) for c in cycles)} files) ===")
    for c in cycles[:20]:
        print("  %d files: %s" % (len(c), ", ".join(c)))
    if not cycles:
        print("  (none)")
    return 0


def cmd_module(graph, args):
    """What a directory owns, and how it couples to the rest."""
    prefix = args.path.rstrip("/") + "/"
    inside = {n["id"] for n in graph.get("nodes", []) if n["id"].startswith(prefix)}
    if not inside:
        print(f"No files under '{prefix}'.")
        return 1
    out_edges = [e for e in graph.get("edges", []) if e["source"] in inside and e["target"] not in inside]
    in_edges = [e for e in graph.get("edges", []) if e["target"] in inside and e["source"] not in inside]
    print(f"=== {prefix} — {len(inside)} files ===")
    print(f"\n[DEPENDS ON] {len(out_edges)} edges leaving the module")
    for target, count in Counter(e["target"] for e in out_edges).most_common(15):
        print(f"  {count:3d}  -> {target}")
    print(f"\n[USED BY] {len(in_edges)} edges entering the module")
    for source, count in Counter(e["source"] for e in in_edges).most_common(15):
        print(f"  {count:3d}  <- {source}")
    return 0



def cmd_flow(graph, args):
    """Follow the call chain outward from one file.

    `query` answers one hop. A code review needs the path: entry point, the service
    it calls, the repository under that. Depth-first, deduplicated, depth-capped —
    an unbounded flow on a real codebase prints the whole repository.
    """
    node = match_node(graph, args.start)
    if not node:
        return 1
    out = defaultdict(list)
    for e in graph.get("edges", []):
        out[e["source"]].append(e)
    layers = {n["id"]: n.get("layer", "?") for n in graph.get("nodes", [])}

    print(f"=== flow from {node} (depth {args.depth}) ===")
    seen = set()

    def walk(current, level, prefix):
        if level > args.depth or current in seen:
            return
        seen.add(current)
        for e in sorted(out.get(current, []), key=lambda x: x["target"]):
            kind = "" if e.get("type", "imports") == "imports" else f"  [{e['type']}: {e.get('detail', '')}]"
            print(f"{prefix}-> {e['target']}  ({layers.get(e['target'], 'external')}){kind}")
            walk(e["target"], level + 1, prefix + "  ")

    walk(node, 1, "  ")
    if not seen - {node}:
        print("  (leaf — this file calls nothing internal)")
    return 0


def cmd_services(graph, args):
    """Service inventory and the traffic between services."""
    services = graph.get("services", {})
    nodes = graph.get("nodes", [])
    if not services:
        print("No service manifests below the root — this is a single deployable.")
        return 0

    owner = {n["id"]: n.get("service") for n in nodes}
    counts = Counter(s for s in owner.values() if s)
    print(f"=== {len(set(services.values()))} services ===")
    for root, name in sorted(services.items()):
        eps = sum(len(n.get("endpoints") or []) for n in nodes if n.get("service") == name)
        print(f"  {name:20s} {counts[name]:4d} files  {eps:3d} endpoints   ({root or '.'}/)")

    wires = [e for e in graph.get("edges", []) if e.get("type") in ("http", "message")]
    pairs = Counter()
    for e in wires:
        src = owner.get(e["source"]) or "?"
        dst = owner.get(e["target"], e["target"])
        pairs[(src, dst, e["type"])] += 1
    print(f"\n[INTEGRATION] {len(wires)} edges")
    for (src, dst, kind), count in pairs.most_common(30):
        print(f"  {src} -{kind}-> {dst}   ({count})")
    if not wires:
        print("  (none detected)")

    topics = graph.get("topics", {})
    if topics:
        print(f"\n[TOPICS] {len(topics)}")
        for topic, ends in list(topics.items())[:20]:
            print(f"  {topic}: {len(ends['producers'])} producers, {len(ends['consumers'])} consumers")
    return 0


def cmd_endpoints(graph, args):
    """The HTTP surface, which is the contract other teams actually depend on."""
    nodes = [n for n in graph.get("nodes", []) if n.get("endpoints")]
    if args.service:
        nodes = [n for n in nodes if n.get("service") == args.service]
    total = sum(len(n["endpoints"]) for n in nodes)
    print(f"=== {total} endpoints in {len(nodes)} files ===")
    for n in sorted(nodes, key=lambda x: (x.get("service") or "", x["id"])):
        print(f"  [{n.get('service') or '-'}] {n['id']}")
        for ep in n.get("routes") or n["endpoints"]:  # routes carry the verb (graph 5.2+)
            print(f"      {ep}")
    if not nodes:
        print("  (none detected)")
    return 0


def cmd_layers(graph, args):
    """Layer census, and every edge that points the wrong way through it."""
    counts = Counter(n.get("layer", "unknown") for n in graph.get("nodes", []))
    print("=== layers ===")
    for layer, count in counts.most_common():
        print(f"  {layer:14s} {count:5d}")

    violations = graph.get("layer_violations", [])
    print(f"\n=== {len(violations)} layer violations ===")
    for v in violations[:40]:
        print(f"  {v['source']} ({v['from_layer']})")
        print(f"    -> {v['target']} ({v['to_layer']})")
    if not violations:
        print("  (none)")
    return 0


_STOP = {"the", "and", "for", "with", "add", "fix", "make", "should", "when", "that",
         "this", "from", "into", "use", "using", "does", "not", "why", "how", "all", "are",
         "but", "can", "its", "out", "has", "have", "was", "were", "what", "where", "which",
         "who", "will", "would", "show", "shows", "get", "set", "new", "test", "tests", "file",
         "files", "code", "bug", "error", "fails", "failing", "broken", "works", "work",
         "py", "ts", "tsx", "js", "md", "src", "bin", "lib"}


def _stem(word):
    """Fold plural and tense so 'saved', 'savings' and 'save' meet on one key."""
    for suf in ("ings", "ing", "ies", "ed", "es", "s"):
        if word.endswith(suf) and len(word) - len(suf) >= 3:
            word = word[: -len(suf)] + ("y" if suf == "ies" else "")
            break
    if word.endswith("e") and len(word) >= 4:
        word = word[:-1]
    return word


def _id_words(text):
    """Split prose or an identifier (snake, kebab, camel, path) into lower-case stems."""
    out = []
    for chunk in re.findall(r"[A-Za-z][A-Za-z0-9]*", text):
        for part in re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|[0-9]+", chunk):
            part = part.lower()
            if len(part) >= 3 or part in ("ui", "db", "id", "io"):
                out.append(_stem(part))
    return out


# Tuned on this repo's commit history (subject as task, changed files as gold): hit@4
# went from 20% (path substrings) to 56%, recall@12 from 27% to 53%.
W_BASE, W_SYM, W_DIR, TEST_FACTOR = 4, 2, 1, 0.6
SYM_DAMP_PCT, SYM_DAMP_EXP = 0.98, 0.5  # damp symbol hits in files above this symbol-count percentile


def _is_test(fid):
    base = os.path.basename(fid)
    return ("/tests/" in "/" + fid or "/test/" in "/" + fid or base.startswith("test_")
            or ".test." in base or ".spec." in base or base.endswith("_test.py"))


def _rank(scores, fan_in, task):
    """Order scored files. Tests trail their subject, and lead it when the task names tests."""
    wants_tests = re.search(r"\btests?\b|\bspec\b|pytest|vitest", task, re.I) is not None
    test_weight = 1.25 if wants_tests else TEST_FACTOR

    def key(fid):
        sc = scores[fid] * (test_weight if _is_test(fid) else 1.0)
        return (-sc, -fan_in.get(fid, 0), fid)
    return sorted(scores, key=key)


def _score_files(graph, words):
    """Score each file by the task terms its basename, directories and symbols carry.

    Path substrings alone miss most tasks: 'saved tokens on the home tab' names no file,
    but it names `home()` and `saved_tokens`. A basename hit weighs W_BASE, a symbol hit W_SYM and
    a directory hit W_DIR; each term counts once per file at its best weight, so a file that
    covers more of the task outranks one that repeats a single word.
    """
    terms = set(words)
    per_file = defaultdict(dict)
    prefix_cache = {}

    def matches(word):
        """Exact stem at full weight; a shared prefix of 4+ letters ('graph' and
        'graphify', 'embedd' and 'embed') one step lower."""
        if word not in prefix_cache:
            hits = {t: 0 for t in terms if t == word}
            if len(word) >= 4:
                for t in terms:
                    if t not in hits and len(t) >= 4 and (word.startswith(t) or t.startswith(word)):
                        hits[t] = 1
            prefix_cache[word] = hits
        return prefix_cache[word]

    via_symbol = defaultdict(set)  # terms whose best credit in a file came from a symbol

    def credit(fid, word, weight, symbol=False):
        for t, penalty in matches(word).items():
            w = max(1, weight - penalty)
            if per_file[fid].get(t, 0) < w:
                per_file[fid][t] = w
                (via_symbol[fid].add if symbol else via_symbol[fid].discard)(t)

    for n in graph.get("nodes", []):
        fid = n["id"]
        base = os.path.basename(fid)
        for w in _id_words(base):
            credit(fid, w, W_BASE)
        for w in _id_words(os.path.dirname(fid)):
            credit(fid, w, W_DIR)
    sym_count = Counter()
    for s in graph.get("symbols", []):
        name = s["id"].split("::", 1)[-1]
        sym_count[s["file"]] += 1
        for w in _id_words(name):
            credit(s["file"], w, W_SYM, symbol=True)
    # Inverse document frequency: a term found in half the repo ('file', 'session') says
    # little; one found in two files says almost everything.
    total = max(1, len(graph.get("nodes", [])))
    df = Counter(t for hits in per_file.values() for t in hits)
    idf = {t: math.log(1 + total / df[t]) for t in df}
    # A file with hundreds of symbols names almost every word, so its symbol hits say little:
    # damp them by its symbol count against the typical file's. Without this one 3,000-line
    # module led the list for unrelated tasks ('dashboard today page').
    counts = sorted(sym_count.values())
    typical = counts[min(len(counts) - 1, int(len(counts) * SYM_DAMP_PCT))] if counts else 1

    def damp(fid):
        n = sym_count.get(fid, 0)
        return 1.0 if n <= typical else (typical / n) ** SYM_DAMP_EXP

    return Counter({fid: round(sum(w * idf[t] * (damp(fid) if t in via_symbol[fid] else 1.0)
                                   for t, w in hits.items()), 3)
                    for fid, hits in per_file.items() if hits})


def pick_context(graph, task, budget, scores_out=None):
    """The file selection `context` prints, as data: (words, picked, fan_in).

    `picked` is [(file, "match" | "neighbour")] before the budget cut (the caller slices it),
    or None when the task has no searchable terms or nothing matches. The dashboard's Ask calls
    this same function, so Ask and `context` always name the same files. When `scores_out` is
    a dict, it receives the file scores so callers do not score the graph a second time.
    """
    words = []
    for w in _id_words(task):
        if w not in _STOP and w not in words:
            words.append(w)
    if not words:
        return words, None, None

    edges = graph.get("edges", [])
    fan_in = Counter(e["target"] for e in edges if e.get("type", "imports") == "imports")
    scores = _score_files(graph, words)
    if not scores:
        return words, None, fan_in
    if scores_out is not None:
        scores_out.update(scores)

    ranked = _rank(scores, fan_in, task)
    seeds = ranked[: max(3, budget // 3)]
    neighbours = Counter()
    for e in edges:
        if e["source"] in seeds:
            neighbours[e["target"]] += 1
        if e["target"] in seeds:
            neighbours[e["source"]] += 1

    meta = {n["id"]: n for n in graph.get("nodes", [])}
    picked, seen = [], set()
    for nid in seeds:
        if nid in meta and nid not in seen:
            seen.add(nid)
            picked.append((nid, "match"))
    for nid, _ in neighbours.most_common():
        if len(picked) >= budget:
            break
        if nid in meta and nid not in seen:
            seen.add(nid)
            picked.append((nid, "neighbour"))
    return words, picked, fan_in


def cmd_context(graph, args):
    """The file list a task needs — nothing else.

    This is the token lever. Left to itself an agent greps, opens twenty files and
    keeps three. Here the graph scores candidates by name match, then pulls in one
    hop of neighbours, and returns a capped list. Reading the answer costs a few
    hundred tokens; finding it by hand costs tens of thousands.
    """
    words, picked, fan_in = pick_context(graph, args.task, args.budget)
    if picked is None and not words:
        print("No searchable terms in the task description.")
        return 1
    if picked is None:
        print(f"Nothing matches {words}. Widen the task description, or run "
              f"./.agent-spec/bin/graphify-cli.py search <term>.")
        return 1

    nodes = graph.get("nodes", [])
    meta = {n["id"]: n for n in nodes}
    print(f"=== context for: {args.task} ===")
    print(f"terms: {' '.join(words)}   files: {len(picked)} of {len(nodes)}\n")
    for nid, why in picked[: args.budget]:
        n = meta[nid]
        print(f"  {nid}")
        print(f"      {why} | layer={n.get('layer', '?')} | service={n.get('service') or '-'} "
              f"| dependents={fan_in[nid]}")
    _print_arch_briefs(graph, [nid for nid, _ in picked[: args.budget]], words)
    print("\nRead these. Do not walk the tree for more — re-run with a sharper task "
          "description, or widen --budget.")
    return 0


def _need_symbols(graph):
    if "symbols" in graph:
        return True
    print("Graph has no symbols. Rebuild it: ./.agent-spec/bin/agent-spec-index")
    return False


def cmd_symbols(graph, args):
    """Classes, functions and methods declared in one file."""
    if not _need_symbols(graph):
        return 0
    node = match_node(graph, args.file)
    if node is None:
        return 0
    syms = sorted((s for s in graph["symbols"] if s["file"] == node), key=lambda s: s["line"])
    print(f"=== {len(syms)} symbols in {node} ===")
    for s in syms:
        print(f"  {s['id'].split('::', 1)[1]:<40} {s['kind']:<9} ({s['file']}:{s['line']})")
    return 0


def cmd_callers(graph, args):
    """Symbols that call the named symbol (name-resolved; `?` marks low confidence)."""
    if not _need_symbols(graph):
        return 0
    want = args.symbol
    hits = [s for s in graph["symbols"]
            if s["id"] == want or s["id"].split("::", 1)[1] == want
            or s["id"].split("::", 1)[1].endswith("." + want)]
    if not hits:
        print(f"No symbol matching '{want}'.")
        return 0
    callers = defaultdict(list)
    for e in graph.get("calls", []):
        callers[e["target"]].append(e)
    for s in hits:
        found = callers.get(s["id"], [])
        print(f"=== {len(found)} callers of {s['id']} ({s['file']}:{s['line']}) ===")
        for e in sorted(found, key=lambda x: x["source"]):
            print(f"  {'?' if e.get('confidence') == 'low' else ' '} {e['source']}")
    return 0


def main():
    parser = argparse.ArgumentParser(description="Graphify query engine")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("query", help="Imports and blast radius for one file")
    p.add_argument("--file", required=True)
    p.add_argument("--depth", type=int, default=1, help="Transitive dependent levels")
    p.set_defaults(func=cmd_query)

    p = sub.add_parser("search", help="Find files by keyword, ranked by dependents")
    p.add_argument("keyword")
    p.set_defaults(func=cmd_search)

    p = sub.add_parser("stats", help="Architecture overview")
    p.set_defaults(func=cmd_stats)

    p = sub.add_parser("cycles", help="List import cycles")
    p.set_defaults(func=cmd_cycles)

    p = sub.add_parser("module", help="Coupling for a directory")
    p.add_argument("path")
    p.set_defaults(func=cmd_module)

    p = sub.add_parser("flow", help="Follow the call chain outward from one file")
    p.add_argument("--from", dest="start", required=True)
    p.add_argument("--depth", type=int, default=3)
    p.set_defaults(func=cmd_flow)

    p = sub.add_parser("services", help="Service inventory and integration edges")
    p.set_defaults(func=cmd_services)

    p = sub.add_parser("endpoints", help="HTTP surface")
    p.add_argument("--service", default=None)
    p.set_defaults(func=cmd_endpoints)

    p = sub.add_parser("layers", help="Layer census and violations")
    p.set_defaults(func=cmd_layers)

    p = sub.add_parser("context", help="The file list a task needs, and nothing else")
    p.add_argument("--task", required=True)
    p.add_argument("--budget", type=int, default=12, help="Maximum files to return")
    p.set_defaults(func=cmd_context)

    p = sub.add_parser("symbols", help="Classes, functions and methods in one file")
    p.add_argument("--file", required=True)
    p.set_defaults(func=cmd_symbols)

    p = sub.add_parser("callers", help="Who calls a symbol (name-resolved)")
    p.add_argument("--symbol", required=True)
    p.set_defaults(func=cmd_callers)

    args = parser.parse_args()
    sys.exit(args.func(load_graph(), args))


if __name__ == "__main__":
    main()
