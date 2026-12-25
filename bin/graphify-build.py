#!/usr/bin/env python3
"""Graphify — build the project knowledge graph.

Walks the source tree, extracts imports, and RESOLVES each import to a node in
the graph. Only resolved (internal) imports become edges; everything else is
recorded as an external dependency count. An edge whose target is not a node is
not a dependency the agent can traverse, and a graph full of `import json` is
noise that hides the real structure.
"""
import os
import sys
import hashlib
import re
import ast
import json
import time
import argparse
import tempfile
import subprocess

# Cycle detection recurses to the depth of the longest import chain.
sys.setrecursionlimit(10000)
from collections import defaultdict, Counter
from datetime import datetime

PROJECT_ROOT = os.getcwd()
OUTPUT_DIR = os.path.join(PROJECT_ROOT, ".agent-spec", "graph")

IMPORT_PATTERNS = [
    r'^\s*from\s+([.\w]+)\s+import',                  # Python
    r'^\s*import\s+([.\w]+)',                          # Python / Java / Go
    r'^\s*import\s+.*?\bfrom\s+[\'"]([^\'"]+)[\'"]',   # ES module
    r'^\s*import\s+[\'"]([^\'"]+)[\'"]',               # ES bare import
    r'^\s*export\s+.*?\bfrom\s+[\'"]([^\'"]+)[\'"]',   # ES re-export
    r'require\s*\(\s*[\'"]([^\'"]+)[\'"]\s*\)',        # CommonJS
    r'^\s*#include\s*[<"]([^>"]+)[>"]',                # C / C++
    r'^\s*use\s+([\w:]+)',                             # Rust
]

EXCLUDE_DIRS = {
    '.git', 'node_modules', 'target', 'dist', 'build', 'out', 'obj',
    'venv', '.venv', 'env', '.idea', '.vscode', '__pycache__', '.agent-spec',
    '.next', '.nuxt', 'coverage', '.pytest_cache', '.mypy_cache', '.ruff_cache',
    'vendor', 'Pods', '.gradle', '.tox', 'site-packages',
}

# Extensions we index. Keep in step with IMPORT_PATTERNS.
ALLOWED_EXTS = {
    '.py', '.java', '.kt', '.kts', '.scala', '.go', '.rs', '.rb', '.php', '.cs',
    '.ts', '.tsx', '.js', '.jsx', '.mjs', '.cjs', '.vue', '.svelte',
    '.c', '.h', '.cpp', '.hpp', '.cc',
}

LANG_BY_EXT = {
    '.py': 'python', '.java': 'java', '.kt': 'kotlin', '.kts': 'kotlin',
    '.scala': 'scala', '.go': 'go', '.rs': 'rust', '.rb': 'ruby',
    '.php': 'php', '.cs': 'csharp', '.ts': 'typescript', '.tsx': 'typescript',
    '.js': 'javascript', '.jsx': 'javascript', '.mjs': 'javascript',
    '.cjs': 'javascript', '.vue': 'vue', '.svelte': 'svelte',
    '.c': 'c', '.h': 'c', '.cpp': 'cpp', '.hpp': 'cpp', '.cc': 'cpp',
}

# A test file is named by convention, not by containing the letters "test" somewhere.
# The old substring check tagged agent-spec-*.py, latest.py and anything with "spec" in
# its path as a test, which collapsed real source into the test layer. Detection is now
# by whole path segment (a tests/ or spec/ directory) or by the first/last token of the
# filename (test_x, x_test, x.spec, OrderServiceTest), never a raw substring.
TEST_DIR_SEGMENTS = {'test', 'tests', 'spec', 'specs', '__tests__', 'testing', 'e2e'}
TEST_NAME_TOKENS = {'test', 'tests', 'spec', 'specs'}


def _name_tokens(name):
    """Split a filename stem into words across camelCase, snake, kebab and dots."""
    spaced = re.sub(r'(?<=[a-z0-9])(?=[A-Z])', ' ', name)
    return [t.lower() for t in re.split(r'[^A-Za-z0-9]+', spaced) if t]


def is_test_file(rel):
    parts = rel.split('/')
    if any(seg.lower() in TEST_DIR_SEGMENTS for seg in parts[:-1]):
        return True
    # Keep original case here: _name_tokens splits camelCase (FooTest -> foo, test),
    # which is lost if the stem is lowercased first.
    stem = os.path.splitext(parts[-1])[0]
    tokens = _name_tokens(stem)
    if 'conftest' in tokens:
        return True
    return bool(tokens) and (tokens[0] in TEST_NAME_TOKENS or tokens[-1] in TEST_NAME_TOKENS)

# Manifests, in probe order. First hit wins.
MANIFESTS = [
    ("pom.xml",         "Java (Maven)",  {"spring-boot": "Java Spring Boot"}),
    ("build.gradle",    "Java (Gradle)", {"org.springframework.boot": "Java Spring Boot"}),
    ("build.gradle.kts","Kotlin (Gradle)", {}),
    ("package.json",    "Node.js",       {"angular": "Node.js + Angular", "next": "Node.js + Next.js",
                                          "react": "Node.js + React", "vue": "Node.js + Vue",
                                          "svelte": "Node.js + Svelte", "express": "Node.js + Express",
                                          "nestjs": "Node.js + NestJS"}),
    ("pyproject.toml",  "Python",        {"django": "Python (Django)", "fastapi": "Python (FastAPI)",
                                          "flask": "Python (Flask)", "pydantic": "Python (Pydantic)"}),
    ("requirements.txt","Python",        {"django": "Python (Django)", "fastapi": "Python (FastAPI)",
                                          "flask": "Python (Flask)"}),
    ("go.mod",          "Go",            {}),
    ("Cargo.toml",      "Rust",          {}),
    ("Gemfile",         "Ruby",          {"rails": "Ruby on Rails"}),
    ("composer.json",   "PHP",           {"laravel": "PHP (Laravel)", "symfony": "PHP (Symfony)"}),
]


def detect_stack():
    """First matching manifest wins; refine by a marker inside it."""
    # Probe the root and one level down — a monorepo keeps its manifests in
    # service directories, and reporting "Unknown" for those is useless.
    roots = [PROJECT_ROOT]
    try:
        roots += [os.path.join(PROJECT_ROOT, d) for d in sorted(os.listdir(PROJECT_ROOT))
                  if os.path.isdir(os.path.join(PROJECT_ROOT, d))
                  and d not in EXCLUDE_DIRS and not d.startswith(".")]
    except OSError:
        pass

    found = []
    for filename, base, markers in MANIFESTS:
        path = next((os.path.join(r, filename) for r in roots
                     if os.path.exists(os.path.join(r, filename))), None)
        if path is None:
            continue
        stack = base
        try:
            content = open(path, "r", encoding="utf-8", errors="ignore").read().lower()
            for marker, refined in markers.items():
                if marker in content:
                    stack = refined
                    break
        except OSError:
            pass
        found.append(stack)
    if not found:
        return "Unknown"
    # Polyglot repos keep every stack — a monorepo with a Java service and an
    # Angular front end is not "Java".
    return " + ".join(dict.fromkeys(found))


LANG_STACK = {"python": "Python", "go": "Go", "rust": "Rust", "ruby": "Ruby", "php": "PHP",
              "java": "Java", "kotlin": "Kotlin", "csharp": "C#", "scala": "Scala"}


def with_dominant_language(stack, lang_counts):
    """Lead with the language most files are written in when no manifest named it.

    A Python repo with a React dashboard under `ui-src/` has only a package.json, so the
    manifest probe alone reports "Node.js + React" for a codebase that is mostly Python.
    """
    if not lang_counts:
        return stack
    lang, count = max(lang_counts.items(), key=lambda kv: kv[1])
    name = LANG_STACK.get(lang)
    if not name or count * 2 < sum(lang_counts.values()) or name.lower() in stack.lower():
        return stack
    return name if stack == "Unknown" else "%s + %s" % (name, stack)


def _py_imports(content):
    """Exact Python imports via the AST, or None on a syntax error so the caller
    can fall back to the regex extractor.

    For `from pkg import name` this emits the submodule form `pkg.name` alongside
    `pkg`, so an import of a module resolves to `pkg/name.py` rather than collapsing
    onto `pkg/__init__.py`. The regex extractor could only ever see `pkg`.
    """
    try:
        tree = ast.parse(content)
    except (SyntaxError, ValueError):
        return None
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                out.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            base = "." * (node.level or 0) + (node.module or "")
            if node.module:
                out.add(base)
            for alias in node.names:
                if alias.name == "*":
                    continue
                sep = "" if (not base or base.endswith(".")) else "."
                out.add(base + sep + alias.name)
    return sorted(t for t in out if t)


def extract_imports(rel, content):
    """Imports for one file: exact AST for Python, regex for every other language."""
    if rel.endswith(".py"):
        py = _py_imports(content)
        if py is not None:
            return py
    out = set()
    for pattern in IMPORT_PATTERNS:
        for m in re.finditer(pattern, content, re.MULTILINE):
            token = m.group(1).strip()
            if token:
                out.add(token)
    return sorted(out)


# A script run by path (subprocess, importlib's spec_from_file_location, os.execv) is named
# by a string, never by an import. Without these edges a hook-run script such as
# agent-spec-memory.py reads "0 files import this ... safe to change, or dead code" while
# nine files call it. Only a quoted literal that is a whole path counts: prose that mentions
# a script ("run foo.py rotate") has spaces and is not a call.
INVOKE_SUFFIXES = (".py", ".mjs", ".cjs", ".js")
_QUOTED_SCRIPT = re.compile(r"""["']([\w./${}~-]*?[\w-]+(?:\.py|\.mjs|\.cjs|\.js))["']""")
MAX_INVOKES_PER_FILE = 50
# Names too common to resolve by file name alone: "routes.py" in a test fixture or an
# expected answer is data, not a call. A literal with a directory still resolves.
GENERIC_SCRIPT_NAMES = {"__init__.py", "__main__.py", "main.py", "app.py", "routes.py", "views.py",
                        "models.py", "utils.py", "config.py", "settings.py", "setup.py",
                        "conftest.py", "test.py", "server.py", "index.js", "main.js", "app.js",
                        "server.js", "config.js"}


def extract_invocations(content):
    """Path literals that name a script: the candidates for type=invokes edges."""
    out = set()
    for m in _QUOTED_SCRIPT.finditer(content):
        out.add(m.group(1))
        if len(out) >= MAX_INVOKES_PER_FILE:
            break
    return sorted(out)


def resolve_invocation(token, importer, files_set, by_basename):
    """The one indexed file a script-path literal names, or None when none or several do.

    Leading segments built from variables (`$BIN/`, `{root}/`, `~/`) are dropped. The rest is
    tried as a repo path, then relative to the caller, then by file name when exactly one
    indexed file has that name: `.agent-spec/bin/x.py` is the installed copy of `bin/x.py`.
    """
    parts = token.split("/")
    while parts and any(c in parts[0] for c in "${}~"):
        parts.pop(0)
    tail = "/".join(p for p in parts if p not in ("", "."))
    if not tail or any(c in tail for c in "${}~"):
        return None
    if tail in files_set:
        target = tail
    else:
        near = os.path.normpath(os.path.join(os.path.dirname(importer), tail))
        if near in files_set:
            target = near
        else:
            base = os.path.basename(tail)
            cands = by_basename.get(base, [])
            if "/" in tail:
                exact = [c for c in cands if c.endswith("/" + tail)]
                cands = exact or ([] if base in GENERIC_SCRIPT_NAMES else cands)
            elif base in GENERIC_SCRIPT_NAMES:
                return None
            if len(cands) != 1:
                return None
            target = cands[0]
    return None if target == importer else target


# Production limits. A real repository contains things that are technically source and
# are not worth indexing: a 4 MB bundle, a minified vendor file, a generated client. Each
# one costs parse time and adds an edge nobody will ever traverse.
MAX_FILE_BYTES = 1024 * 1024      # anything larger is generated, not written
MAX_FILES = 20000                 # past this, say so rather than silently taking a subset
SKIP_SUFFIXES = (".min.js", ".min.css", ".bundle.js", ".chunk.js", "_pb.py", ".pb.go",
                 ".g.dart", ".generated.ts", ".d.ts")


def gitignored_dirs():
    """Directory names .gitignore excludes, on top of the built-in list.

    Deliberately only simple directory patterns — `build/`, `generated`, `/out`. Full
    gitignore semantics (negation, globs, nesting) are not worth reimplementing here, and
    a wrong exclusion silently removes real code from the graph. Anything this does not
    catch still falls to EXCLUDE_DIRS or to the size limit.
    """
    out = set()
    path = os.path.join(PROJECT_ROOT, ".gitignore")
    try:
        lines = open(path, encoding="utf-8", errors="ignore").read().split("\n")
    except OSError:
        return out
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or line.startswith("!"):
            continue
        if any(c in line for c in "*?[]"):
            continue
        name = line.strip("/")
        if name and "/" not in name:
            out.add(name)
    return out


DESCRIPTORS = []  # web.xml files seen by collect_files (not graph nodes; P3-002 step 1)


def _xml_text(block, tag):
    return [t.strip() for t in re.findall(r"<%s>\s*([^<]+?)\s*</%s>" % (tag, tag), block)]


def web_xml_routes(by_dotted):
    """{servlet file: ["ANY <url-pattern>"]} from every web.xml, by exact servlet-class FQN."""
    out = defaultdict(set)
    for rel in DESCRIPTORS:
        try:
            with open(os.path.join(PROJECT_ROOT, rel), encoding="utf-8", errors="ignore") as fh:
                text = re.sub(r"<!--.*?-->", "", fh.read(), flags=re.S)
        except OSError:
            continue
        classes = {}
        for block in re.findall(r"<servlet>(.*?)</servlet>", text, re.S):
            name, cls = _xml_text(block, "servlet-name"), _xml_text(block, "servlet-class")
            if name and cls:
                classes[name[0]] = cls[0]
        for block in re.findall(r"<servlet-mapping>(.*?)</servlet-mapping>", text, re.S):
            name = _xml_text(block, "servlet-name")
            hits = by_dotted.get(classes.get(name[0], "") if name else "") or []
            if len(hits) != 1:  # unknown or ambiguous servlet class: no guessed owner
                continue
            for pattern in _xml_text(block, "url-pattern"):
                out[hits[0]].add("ANY " + (pattern if pattern.startswith("*") else _join("", pattern)))
    return out


def collect_files():
    excluded = EXCLUDE_DIRS | gitignored_dirs()
    files, skipped_big, truncated = [], 0, False
    seen_dirs = set()
    for root, dirs, names in os.walk(PROJECT_ROOT, followlinks=False):
        # A symlinked directory pointing back up the tree walks forever.
        real = os.path.realpath(root)
        if real in seen_dirs:
            dirs[:] = []
            continue
        seen_dirs.add(real)

        dirs[:] = [d for d in dirs if d not in excluded and not d.startswith('.')]
        for name in names:
            if name == "web.xml":
                DESCRIPTORS.append(os.path.relpath(os.path.join(root, name), PROJECT_ROOT).replace(os.sep, "/"))
            ext = os.path.splitext(name)[1]
            if ext not in ALLOWED_EXTS or name.endswith(SKIP_SUFFIXES):
                continue
            full = os.path.join(root, name)
            try:
                if os.path.getsize(full) > MAX_FILE_BYTES:
                    skipped_big += 1
                    continue
            except OSError:
                continue
            rel = os.path.relpath(full, PROJECT_ROOT)
            files.append(rel.replace(os.sep, "/"))
            if len(files) >= MAX_FILES:
                truncated = True
                break
        if truncated:
            break
    if skipped_big:
        print("skipped %d files over %d KB (generated, not written)"
              % (skipped_big, MAX_FILE_BYTES // 1024), file=sys.stderr)
    if truncated:
        print("! stopped at %d files. The graph covers a subset — raise MAX_FILES or "
              "narrow the tree before trusting a blast-radius answer." % MAX_FILES,
              file=sys.stderr)
    return sorted(files)


def build_index(files):
    """Map every way an import could name a file back to its path.

    by_path : 'src/app/utils' (no extension, and the /index form) -> path
    by_dotted: every dotted suffix of the path, longest first  -> [paths]
               'nivesh_engine.contracts.facts', 'contracts.facts', 'facts'
               covers Python packages and Java FQNs without needing to know
               where the source root is.
    """
    by_path = {}
    by_dotted = defaultdict(list)
    for rel in files:
        stem, _ = os.path.splitext(rel)
        stems = [stem]
        # A package entry point also answers to its directory: importing
        # `app.services` must reach `app/services/__init__.py`.
        for entry in ("/__init__", "/index", "/mod"):
            if stem.endswith(entry):
                stems.append(stem[: -len(entry)])
        for s in stems:
            by_path.setdefault(s, rel)
            parts = s.split("/")
            for i in range(len(parts)):
                by_dotted[".".join(parts[i:])].append(rel)
    return by_path, by_dotted


PLATFORM_NAMESPACES = ("java", "javax", "jakarta", "kotlin", "sun", "jdk", "android")
FILE_SUFFIXES = {"h", "hh", "hpp", "hxx", "c", "cc", "cpp", "js", "jsx", "ts", "tsx", "mjs", "cjs",
                 "css", "scss", "json", "html", "vue", "svelte", "py", "java", "go", "rs"}
_IDENT = re.compile(r"^[A-Za-z_$][\w$]*$")


def mesh_candidate(token: str) -> bool:
    """An unresolved import another repo in a mesh could define exactly (P3-001): at least two
    dotted segments, no path separator, not a platform namespace."""
    token = token.replace("::", ".")
    parts = token.split(".")
    return ("/" not in token and len(parts) >= 2
            and all(_IDENT.match(p) for p in parts)
            and parts[0] not in PLATFORM_NAMESPACES
            and parts[-1] not in FILE_SUFFIXES)


def resolve(token, importer, by_path, by_dotted):
    """Return the node this import names.

    A string is a confident resolution. A list of >1 paths means the token is
    ambiguous — it matches several files and none more specifically — so the caller
    can record it as low-confidence rather than dropping the edge entirely. None
    means the import is external.
    """
    importer_dir = os.path.dirname(importer)

    # Relative: ./x, ../x, and Python's .x / ..x
    if token.startswith("."):
        if "/" in token or token.startswith("./") or token.startswith("../"):
            target = os.path.normpath(os.path.join(importer_dir, token)).replace(os.sep, "/")
            return by_path.get(target)
        # Python relative import: leading dots are parent levels.
        up = len(token) - len(token.lstrip("."))
        rest = token.lstrip(".").replace(".", "/")
        base = importer_dir
        for _ in range(up - 1):
            base = os.path.dirname(base)
        target = os.path.normpath(os.path.join(base, rest)).replace(os.sep, "/") if rest else base
        return by_path.get(target)

    if "/" in token:
        target = os.path.normpath(os.path.join(importer_dir, token)).replace(os.sep, "/")
        return by_path.get(target) or by_path.get(token)

    token = token.replace("::", ".")           # Rust paths
    # Longest dotted suffix that names exactly one file wins. A more-specific unique
    # match always beats a less-specific ambiguous one; only when no suffix is unique
    # do we return the most-specific ambiguous set, for the caller to record as
    # low-confidence rather than lose.
    parts = token.split(".")
    ambiguous = None
    for i in range(len(parts)):
        candidate = ".".join(parts[i:])
        hits = by_dotted.get(candidate)
        if not hits:
            continue
        uniq = [h for h in hits if h != importer]
        if len(uniq) == 1:
            return uniq[0]
        if len(uniq) > 1 and ambiguous is None:
            ambiguous = uniq
    return ambiguous


def find_cycles(adjacency):
    """The import cycles as clusters: each strongly connected component of two or more files,
    or one file that imports itself, as a sorted list of paths, largest first.

    Tarjan's algorithm, iterative and in sorted order. The depth-first back-edge count it
    replaces stopped near 20 and walked in set order, so one tree gave 17 to 23 "cycles" from
    one build to the next while it had 2 cyclic clusters (review 2026-12-25)."""
    index, low, on_stack, stack, clusters = {}, {}, set(), [], []
    counter = 0
    nodes = sorted(set(adjacency) | {t for ts in adjacency.values() for t in ts})
    for root in nodes:
        if root in index:
            continue
        work = [(root, iter(sorted(adjacency.get(root, ()))))]
        index[root] = low[root] = counter
        counter += 1
        stack.append(root)
        on_stack.add(root)
        while work:
            node, children = work[-1]
            advanced = False
            for nxt in children:
                if nxt not in index:
                    index[nxt] = low[nxt] = counter
                    counter += 1
                    stack.append(nxt)
                    on_stack.add(nxt)
                    work.append((nxt, iter(sorted(adjacency.get(nxt, ())))))
                    advanced = True
                    break
                if nxt in on_stack:
                    low[node] = min(low[node], index[nxt])
            if advanced:
                continue
            work.pop()
            if work:
                parent = work[-1][0]
                low[parent] = min(low[parent], low[node])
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


def top_modules(files, depth=2):
    """Group files into modules by their first `depth` path segments.

    Top-level directories alone are not modules — `src/` is one folder and
    twelve services. Two segments gets `services/billing`, `src/app`.
    """
    counts = Counter()
    for rel in files:
        parts = rel.split("/")[:-1]
        if not parts:
            continue
        counts["/".join(parts[:depth])] += 1
    return counts


# ---------------------------------------------------------------------------
# Layers
#
# An import graph answers "who calls whom". It cannot answer "should it". Layer
# classification is what turns the graph into an architecture check: once every
# node has a layer, a controller reaching straight into a repository is a fact
# the graph can state, not a judgement someone has to make by reading code.
#
# Classification is by path and filename, in that order, because both are how
# every convention in the wild actually marks a layer. It is a heuristic; the
# graph records it as `layer` and never fails a build on it.
# ---------------------------------------------------------------------------
LAYER_HINTS = [
    ("controller", ("controller", "controllers", "resource", "resources", "handler",
                    "handlers", "route", "routes", "router", "endpoint", "endpoints",
                    "/api/", "views", "rest")),
    ("service",    ("service", "services", "usecase", "usecases", "interactor",
                    "domain", "business", "logic", "manager")),
    ("data",       ("repository", "repositories", "repo", "dao", "mapper", "mappers",
                    "entity", "entities", "model", "models", "schema", "schemas",
                    "migration", "migrations", "store", "persistence")),
    ("integration",("client", "clients", "gateway", "gateways", "adapter", "adapters",
                    "integration", "external", "provider", "connector")),
    ("contract",   ("dto", "dtos", "contract", "contracts", "proto", "protos",
                    "types", "interface", "interfaces", "payload")),
    ("config",     ("config", "configuration", "settings", "wiring", "bootstrap")),
    ("util",       ("util", "utils", "helper", "helpers", "common", "shared", "lib")),
]

# What each layer is permitted to depend on. Anything else is reported.
LAYER_ALLOWED = {
    "controller":  {"service", "contract", "util", "config", "integration", "unknown"},
    "service":     {"data", "integration", "contract", "util", "config", "service", "unknown"},
    "data":        {"contract", "util", "config", "data", "unknown"},
    "integration": {"contract", "util", "config", "unknown"},
    "contract":    {"contract", "util", "unknown"},
    "util":        {"util", "contract", "config", "unknown"},
    "config":      {"controller", "service", "data", "integration", "contract", "util",
                    "config", "unknown"},
    "test":        set(),          # tests may depend on anything
    "unknown":     set(),
}


def classify_layer(rel, is_test):
    if is_test:
        return "test"
    lowered = "/" + rel.lower()
    for layer, hints in LAYER_HINTS:
        for hint in hints:
            if hint.startswith("/"):
                if hint in lowered:
                    return layer
            elif ("/" + hint + "/") in lowered or ("/" + hint + ".") in lowered:
                return layer
    stem = os.path.splitext(os.path.basename(rel))[0].lower()
    for layer, hints in LAYER_HINTS:
        if any(stem.endswith(h.rstrip("s")) or stem.endswith(h) for h in hints if "/" not in h):
            return layer
    return "unknown"


def layer_violations(edges, layer_of, limit=50):
    """Edges that point the wrong way through the layer stack."""
    out = []
    for e in edges:
        if e.get("type") != "imports":
            continue
        src, dst = layer_of.get(e["source"], "unknown"), layer_of.get(e["target"], "unknown")
        if src in ("test", "unknown") or dst == "unknown":
            continue
        allowed = LAYER_ALLOWED.get(src)
        if allowed and dst not in allowed and dst != src:
            out.append({"source": e["source"], "target": e["target"],
                        "from_layer": src, "to_layer": dst})
        if len(out) >= limit:
            break
    return out


# ---------------------------------------------------------------------------
# Services
#
# A manifest below the repository root marks a deployable unit. Without this the
# graph flattens a twelve-service monorepo into one blob, and "which services does
# this change touch" — the first question anyone asks about a microservice estate —
# has no answer.
# ---------------------------------------------------------------------------
SERVICE_MANIFESTS = ("pom.xml", "build.gradle", "build.gradle.kts", "package.json",
                     "go.mod", "Cargo.toml", "pyproject.toml", "requirements.txt",
                     "composer.json", "Gemfile")


def detect_services():
    """Directory -> service name, for every manifest at depth 1..3 below the root."""
    roots = {}
    for root, dirs, names in os.walk(PROJECT_ROOT):
        dirs[:] = [d for d in dirs if d not in EXCLUDE_DIRS and not d.startswith(".")]
        rel = os.path.relpath(root, PROJECT_ROOT).replace(os.sep, "/")
        if rel == ".":
            rel = ""
        if rel.count("/") >= 3:
            dirs[:] = []
            continue
        if any(m in names for m in SERVICE_MANIFESTS):
            roots[rel] = os.path.basename(root) if rel else os.path.basename(PROJECT_ROOT)
    return roots


def load_service_aliases():
    """Optional map of a called host to the service it actually is, from
    .agent-spec/graph-aliases.json ({"billing-gw": "billing"}). An HTTP edge is
    invisible when the called host differs from the directory-derived service name —
    a gateway, a discovery name, a config-driven base URL. This is the escape hatch:
    a small hand-kept file, not a heuristic that guesses. Missing or malformed → {}.
    """
    path = os.path.join(PROJECT_ROOT, ".agent-spec", "graph-aliases.json")
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(k).lower(): str(v) for k, v in data.items() if k and v}


def service_of(rel, service_roots):
    """Longest matching service root owns the file."""
    best, name = -1, None
    for root, svc in service_roots.items():
        if root == "" or rel.startswith(root + "/"):
            if len(root) > best:
                best, name = len(root), svc
    return name


# ---------------------------------------------------------------------------
# Wire signals
#
# Two services that talk over HTTP or a broker share no import, so the import
# graph shows them as unrelated. These patterns recover the edges that actually
# carry the traffic: what each file serves, what it calls, and what it publishes
# or consumes.
# ---------------------------------------------------------------------------
# Function-style frameworks: (verb, path) straight from the call site.
ROUTE_PATTERNS = [
    r'@(?:app|router|api|bp|blueprint)\.(get|post|put|delete|patch|route)\s*\(\s*["\']([^"\']+)',  # Flask/FastAPI
    r'\b(?:app|router)\.(get|post|put|delete|patch|use|all)\s*\(\s*["\'](/[^"\']*)',               # Express
    r'(?:mux|r|http)\.(HandleFunc)\s*\(\s*["\']([^"\']+)',                                          # Go
]
VERBS = ("GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS")
MAX_ROUTES_PER_FILE = 200

# Annotation frameworks are read as annotation runs: a run before a `class` sets the
# prefix, a run before a member emits routes under it (LLD addendum, P3-002 step 1).
_ANNOTATION = re.compile(r'@([A-Za-z_]\w*)(\s*\((?:[^()]|\([^()]*\))*\))?')
_RUN_GAP = re.compile(r'^\s*(?://[^\n]*\s*)*$')
_CLASS_DECL = re.compile(r'^\s*(?:(?:public|protected|private|abstract|final|static|sealed|open|data|'
                         r'export|default|internal)\s+)*(?:class|interface|enum|record|object)\s+\w+')
_STR = re.compile(r'"((?:[^"\\]|\\.)*)"|\'((?:[^\'\\]|\\.)*)\'')
SPRING_MAPPINGS = {"GetMapping": "GET", "PostMapping": "POST", "PutMapping": "PUT",
                   "DeleteMapping": "DELETE", "PatchMapping": "PATCH", "RequestMapping": None}
SHORT_VERBS = {"Get": "GET", "Post": "POST", "Put": "PUT", "Delete": "DELETE", "Patch": "PATCH",
               "Head": "HEAD", "Options": "OPTIONS", "All": "ANY"}


def _strings(text):
    return [a or b for a, b in _STR.findall(text or "")]  # findall gives "" for the unused group


def _ann_paths(args, keys=("value", "path"), positional=True):
    """String values an annotation names as paths: a keyed value/path, else its first literal(s)."""
    if not args:
        return []
    body = args.strip()[1:-1]
    for key in keys:
        m = re.search(r'\b%s\s*=\s*(\{[^}]*\}|"(?:[^"\\]|\\.)*"|\'[^\']*\')' % key, body)
        if m:
            return _strings(m.group(1))
    if not positional or re.match(r'\s*\w+\s*=', body):  # only other keys: no path given
        return []
    m = re.match(r'\s*(\{[^}]*\}|"(?:[^"\\]|\\.)*"|\'[^\']*\')', body)
    return _strings(m.group(1)) if m else []


def _join(prefix, path):
    parts = [p for p in (prefix or "").split("/") + (path or "").split("/") if p]
    out = "/" + "/".join(parts)
    return out[:120]


def _annotation_routes(content):
    jaxrs = "ws.rs" in content
    short = "io.micronaut" in content or "@nestjs/" in content
    runs, run, last_end = [], [], None
    for m in _ANNOTATION.finditer(content):
        if run and not _RUN_GAP.match(content[last_end:m.start()]):
            runs.append((run, last_end))
            run = []
        run.append((m.group(1), m.group(2)))
        last_end = m.end()
    if run:
        runs.append((run, last_end))

    out, client_calls, prefix, client = [], [], "", None
    for anns, end in runs:
        tail = content[end:end + 300].lstrip()
        names = {n for n, _ in anns}
        if "WebServlet" in names:
            for n, a in anns:
                if n == "WebServlet":
                    out.extend(("ANY", _join("", p)) for p in _ann_paths(a, ("urlPatterns", "value")))
        if _CLASS_DECL.match(tail):
            prefix, client = "", _client_of(anns)
            for n, a in anns:
                if client and n == "FeignClient":
                    paths = _ann_paths(a, ("path",), positional=False)
                    prefix = paths[0] if paths else ""
                    break
                if (n == "Path" and jaxrs) or n == "RequestMapping" or (n == "Controller" and short):
                    paths = _ann_paths(a)
                    prefix = paths[0] if paths else ""
                    break
            continue
        verb, paths, routed = None, None, False
        for n, a in anns:
            if jaxrs and n in VERBS:
                verb, routed = n, True
            elif jaxrs and n == "Path":
                paths, routed = _ann_paths(a), True
            elif n in SPRING_MAPPINGS:
                routed = True
                verb = SPRING_MAPPINGS[n] or verb
                if n == "RequestMapping" and a:
                    vm = re.search(r'RequestMethod\.([A-Z]+)', a)
                    verb = vm.group(1) if vm else verb
                paths = _ann_paths(a)
            elif short and n in SHORT_VERBS:
                verb, paths, routed = SHORT_VERBS[n], _ann_paths(a), True
        if routed:
            found = [(verb or "ANY", _join(prefix, p)) for p in (paths or [""])]
            if client:  # a client interface declares calls, it serves nothing
                client_calls.extend(_call(v, client[0], p, client[1]) for v, p in found)
            else:
                out.extend(found)
    return out, client_calls


MAX_CALLS_PER_FILE = 100
_URL_LITERAL = re.compile(r'["\'`]((?:https?|lb)://[^"\'`\s]+)["\'`]')
_LINE_VERB = re.compile(r'(?:HttpMethod\.([A-Z]+))|\.(get|post|put|delete|patch)(?:For\w*|Entity|Object)?\s*\(|'
                        r'\b(getFor|postFor|patchFor)\w*\s*\(')
_REL_FETCH = re.compile(r'\bfetch\s*\(\s*["\']((?:/)[^"\'\s]*)["\']')
_REL_AXIOS = re.compile(r'\baxios\.(get|post|put|delete|patch)\s*\(\s*["\']((?:/)[^"\'\s]*)["\']')


def _target(raw):
    """A call target: `config:<key>` for a placeholder, else the lowercased host or name."""
    raw = (raw or "").strip()
    m = re.match(r'^\$\{([^}:]+)', raw)
    if m:
        return "config:" + m.group(1)
    host = raw.split("//", 1)[-1].split("/", 1)[0].split(":", 1)[0]
    return host.lower()


def _call(verb, target, path, via):
    return {"verb": verb, "target": target, "path": _join("", path.split("?", 1)[0]), "via": via}


def _client_of(anns):
    """(target, via) when this class run declares an HTTP client interface, else None."""
    for n, a in anns:
        if n == "FeignClient":
            url = _ann_paths(a, ("url",), positional=False)
            name = _ann_paths(a, ("name", "value"))
            return (_target(url[0] if url else (name[0] if name else "")), "feign")
        if n == "RegisterRestClient":
            key = _ann_paths(a, ("configKey",), positional=False)
            base = _ann_paths(a, ("baseUri",), positional=False)
            return (_target(key[0] if key else (base[0] if base else "")), "rest-client")
    return None


_HTTP_CLIENT = re.compile(r'restTemplate|RestTemplate|webClient|WebClient|axios|fetch\s*\(|requests\.|httpx|'
                          r'HttpClient|ClientBuilder|RestClientBuilder|HttpURLConnection|OkHttpClient|'
                          r'urllib\.request|aiohttp|http\.(?:Get|Post|NewRequest)|HttpRequest')


def extract_http_calls(content):
    """Structured outbound calls: client interfaces, literal URLs, relative fetch/axios.

    A URL literal counts only in a file that makes HTTP calls; elsewhere it is an XML
    namespace, a schema id or a doc link, and a phantom call would become a false edge."""
    _, calls = _annotation_routes(content)
    literal_lines = content.splitlines() if _HTTP_CLIENT.search(content) else []
    for line in literal_lines:
        if "@FeignClient" in line or "@RegisterRestClient" in line:
            continue  # the client's own target, already recorded per method above
        for m in _URL_LITERAL.finditer(line):
            url = m.group(1)
            if "${" in url or "{{" in url:
                continue
            verb = "ANY"
            explicit = re.search(r'HttpMethod\.([A-Z]+)', line)  # exchange(url, HttpMethod.X, ...)
            for v in ([] if explicit else _LINE_VERB.finditer(line[:m.start()])):
                verb = (v.group(1) or v.group(2) or v.group(3)[:-3] or "").upper() or verb
            verb = explicit.group(1) if explicit else verb
            if verb not in VERBS:
                verb = "ANY"
            rest = url.split("//", 1)[1]
            path = "/" + rest.split("/", 1)[1] if "/" in rest else "/"
            calls.append(_call(verb, _target(url), path, "url"))
    for m in _REL_FETCH.finditer(content):
        calls.append(_call("GET", "", m.group(1), "fetch"))
    for m in _REL_AXIOS.finditer(content):
        calls.append(_call(m.group(1).upper(), "", m.group(2), "fetch"))
    seen, out = set(), []
    for c in sorted(calls, key=lambda c: (c["verb"], c["target"], c["path"], c["via"])):
        key = (c["verb"], c["target"], c["path"], c["via"])
        if key not in seen:
            seen.add(key)
            out.append(c)
    return out[:MAX_CALLS_PER_FILE]


def extract_routes(content):
    """`["<VERB> <path>"]` this file serves, sorted and de-duplicated."""
    found, _ = _annotation_routes(content)
    for pattern in ROUTE_PATTERNS:
        for m in re.finditer(pattern, content):
            verb = m.group(1).upper()
            found.append((verb if verb in VERBS else "ANY", _join("", m.group(2))))
    return sorted({"%s %s" % (v, p) for v, p in found})[:MAX_ROUTES_PER_FILE]


HTTP_CALL_PATTERNS = [
    r'@FeignClient\s*\(\s*(?:name\s*=\s*)?["\']([^"\']+)',
    r'@RegisterRestClient\s*\([^)]*configKey\s*=\s*["\']([^"\']+)',   # MicroProfile / Quarkus
    r'["\'](https?://[\w.\-]+(?::\d+)?)[/"\']',
    r'(?:restTemplate|webClient|httpClient|http)\.\s*(?:get|post|put|delete|exchange|patch)',
    r'(?:axios|fetch|requests|httpx)\s*\.?\s*(?:get|post|put|delete|patch)?\s*\(',
]

TOPIC_PRODUCE_PATTERNS = [
    r'kafkaTemplate\.send\s*\(\s*["\']([^"\']+)',
    r'(?:producer|publisher)\.(?:send|publish)\s*\(\s*\{?\s*(?:topic\s*:\s*)?["\']([^"\']+)',
    r'rabbitTemplate\.convertAndSend\s*\(\s*["\']([^"\']+)',
    r'(?:sns|sqs)\.(?:publish|send_message)\s*\(',
]

TOPIC_CONSUME_PATTERNS = [
    r'@KafkaListener\s*\([^)]*topics\s*=\s*[{\s]*["\']([^"\']+)',
    r'@RabbitListener\s*\([^)]*queues\s*=\s*[{\s]*["\']([^"\']+)',
    r'@SqsListener\s*\(\s*["\']([^"\']+)',
    r'consumer\.subscribe\s*\(\s*\[?\s*\{?\s*(?:topic\s*:\s*)?["\']([^"\']+)',
]


NEXT_PAGES_API = re.compile(r"(?:^|/)pages/(api/.+?)\.(?:js|jsx|ts|tsx|mjs)$")
NEXT_APP_ROUTE = re.compile(r"(?:^|/)app/((?:.+/)?)route\.(?:js|jsx|ts|tsx|mjs)$")
NEXT_APP_VERB = re.compile(r"export\s+(?:async\s+)?(?:function|const|let|var)\s+(GET|POST|PUT|DELETE|PATCH|HEAD|OPTIONS)\b")
NEXT_PAGES_VERB = re.compile(r"req\.method\s*(?:===?|!==?)\s*['\"](GET|POST|PUT|DELETE|PATCH|HEAD|OPTIONS)['\"]"
                             r"|case\s+['\"](GET|POST|PUT|DELETE|PATCH|HEAD|OPTIONS)['\"]")


def _next_segments(path):
    """Next.js file-system path -> URL path: `[id]` -> `{id}`, `[...slug]` and `[[...slug]]`
    -> `{slug}`, `(group)` and `@slot` folders dropped, `index` dropped."""
    out = []
    for seg in path.strip("/").split("/"):
        if not seg or seg == "index" or (seg.startswith("(") and seg.endswith(")")) or seg.startswith("@"):
            continue
        m = re.fullmatch(r"\[{1,2}(?:\.\.\.)?([^\]]+)\]{1,2}", seg)
        out.append("{%s}" % m.group(1) if m else seg)
    return "/" + "/".join(out)


def nextjs_routes(rel, content):
    """H-013: routes Next.js serves from the file's own path (pages/api/** and app/**/route.ts),
    with verbs from the exported handlers (app router) or req.method checks (pages router)."""
    rel = rel.replace("\\", "/")
    m = NEXT_APP_ROUTE.search(rel)
    if m:
        url = _next_segments(m.group(1))
        verbs = sorted(set(NEXT_APP_VERB.findall(content))) or ["ANY"]
        return ["%s %s" % (v, url) for v in verbs]
    m = NEXT_PAGES_API.search(rel)
    if m and "/_" not in "/" + m.group(1):
        url = _next_segments(m.group(1))
        verbs = sorted({a or b for a, b in NEXT_PAGES_VERB.findall(content)}) or ["ANY"]
        return ["%s %s" % (v, url) for v in verbs]
    return []


def extract_signals(content, rel=""):
    """Endpoints served, hosts called, topics produced and consumed."""
    def hits(patterns):
        out = set()
        for pattern in patterns:
            for m in re.finditer(pattern, content):
                token = (m.group(1).strip() if m.lastindex else "")
                if token:
                    out.add(token[:120])
        return sorted(out)

    calls = set(hits(HTTP_CALL_PATTERNS))
    # A bare client call with no literal URL still proves this file talks outward.
    if not calls and re.search(r'(restTemplate|webClient|axios\.|requests\.(get|post)|fetch\(|'
                               r'HttpClient\.new|ClientBuilder\.new|RestClientBuilder|HttpURLConnection|'
                               r'OkHttpClient)', content):
        calls.add("[dynamic]")

    routes = extract_routes(content)
    if rel and rel.endswith((".js", ".jsx", ".ts", ".tsx", ".mjs")):
        routes = sorted(set(routes) | set(nextjs_routes(rel, content)))[:MAX_ROUTES_PER_FILE]
    http_calls = extract_http_calls(content)
    calls |= {c["target"] for c in http_calls if c["target"] and not c["target"].startswith("config:")}
    calls.discard("[dynamic]") if len(calls) > 1 else None
    return {
        "routes": routes,
        "http_calls": http_calls,
        "endpoints": sorted({r.split(" ", 1)[1] for r in routes}),
        "calls": sorted(calls),
        "produces": hits(TOPIC_PRODUCE_PATTERNS),
        "consumes": hits(TOPIC_CONSUME_PATTERNS),
    }


def wire_edges(file_signals, service_by_file, service_roots, aliases=None):
    """Integration edges the import graph cannot see.

    Topic edges are real: a producer and a consumer naming the same topic string
    are connected whether or not they share a line of code. HTTP edges are only
    emitted when the called host matches a known service name (or an alias from
    graph-aliases.json), because a URL to a third-party API is a dependency on
    someone else's system, not an internal edge.
    """
    edges, topics = [], defaultdict(lambda: {"producers": [], "consumers": []})
    names = {name.lower(): name for name in service_roots.values()}
    # An alias points a called host at a real service name. Only aliases whose target
    # is an actual service become edges; a typo maps to nothing rather than a phantom.
    for alias, svc in (aliases or {}).items():
        if svc.lower() in names:
            names[alias] = names[svc.lower()]

    for rel, sig in file_signals.items():
        for topic in sig["produces"]:
            topics[topic]["producers"].append(rel)
        for topic in sig["consumes"]:
            topics[topic]["consumers"].append(rel)
        for call in sig["calls"]:
            host = call.split("//")[-1].split(":")[0].split("/")[0].lower()
            for candidate in (call.lower(), host):
                if candidate in names and names[candidate] != service_by_file.get(rel):
                    edges.append({"source": rel, "target": names[candidate],
                                  "type": "http", "detail": call})
                    break

    for topic, ends in sorted(topics.items()):
        for producer in ends["producers"]:
            for consumer in ends["consumers"]:
                edges.append({"source": producer, "target": consumer,
                              "type": "message", "detail": topic})
    return edges, topics


# ---------------------------------------------------------------------------
# Incremental cache
#
# A full walk on every run is fine at 200 files and painful at 20,000. Files are
# re-parsed only when mtime or size moved; anything else is served from the cache.
# The cache is keyed by the parser version, so changing a pattern above
# invalidates every entry rather than silently serving stale extractions.
#
# A moved stamp is not proof of new content: a branch switch rewrites every file that
# differs, and switching back rewrites them again with the content they had before. Each
# entry carries a key over its path and content, and the versions a build replaced or
# dropped are kept in a bounded `blobs` store, so a round trip between branches re-reads
# those files but parses none of them.
# ---------------------------------------------------------------------------
PARSER_VERSION = "5.3.3"  # bump on ANY extractor change: the cache is keyed by it
CACHE_PATH = os.path.join(OUTPUT_DIR, ".cache.json")
BLOBS_MIN = 200  # the displaced-version store holds max(this, files in the tree) entries
_BLOBS = {}      # content key -> entry without its stamp, loaded with the cache


def content_key(rel, content):
    return hashlib.sha1(rel.encode("utf-8") + b"\0" + content.encode("utf-8", "ignore")).hexdigest()


def load_cache(rebuild):
    global _BLOBS
    _BLOBS = {}
    if rebuild:
        return {}
    try:
        with open(CACHE_PATH, encoding="utf-8") as fh:
            cache = json.load(fh)
    except (OSError, ValueError):
        return {}
    if cache.get("parser") != PARSER_VERSION:
        return {}
    blobs = cache.get("blobs")
    _BLOBS = blobs if isinstance(blobs, dict) else {}
    return cache.get("files", {})


def _atomic_write_text(path, content):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(path)), prefix=".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
        os.replace(tmp_path, path)
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def displaced_blobs(old, entries):
    """Versions the last build had and this one does not, newest first, then older ones."""
    live = {e.get("key") for e in entries.values()}
    blobs = {}
    for e in list(old.values()) + [dict(v, key=k) for k, v in _BLOBS.items()]:
        key = e.get("key") if isinstance(e, dict) else None
        if key and key not in live and key not in blobs:
            blobs[key] = {k: v for k, v in e.items() if k not in ("stamp", "key")}
    cap = max(BLOBS_MIN, len(entries))
    return dict(list(blobs.items())[:cap])


def save_cache(entries, old=None):
    try:
        payload = {"parser": PARSER_VERSION, "files": entries,
                   "blobs": displaced_blobs(old or {}, entries)}
        # dumps() takes the C encoder in one shot; dump() streams through Python (H-043).
        _atomic_write_text(CACHE_PATH, json.dumps(payload, separators=(",", ":")))
    except OSError:
        pass


# ---------------------------------------------------------------------------
# Symbols and calls (D-007)
#
# Deterministic and name-based: Python through the AST, Java / Kotlin / TypeScript /
# JavaScript through line regexes. A symbol is a class, function or method; `calls`
# holds the bare callee names found in its body. Resolution to a target symbol happens
# once per build in `resolve_calls`, against the file itself and its imports.
# ---------------------------------------------------------------------------
MAX_SYMBOLS_PER_FILE = 200
MAX_CALLS_PER_SYMBOL = 50
SYMBOL_EXTS = {".py", ".java", ".kt", ".kts", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"}
NOT_CALLS = {"if", "for", "while", "switch", "catch", "return", "new", "else", "function",
             "synchronized", "super", "this", "throw", "try", "when", "fun", "elif", "with",
             "print", "len", "str", "int", "list", "dict", "set", "tuple", "isinstance",
             "range", "sorted", "sum", "min", "max", "open", "super"}
_CALL_RE = re.compile(r"\b([A-Za-z_]\w*)\s*\(")
_MODS = r"(?:(?:public|private|protected|internal|static|final|abstract|synchronized|default|" \
        r"override|open|suspend|inline|async|readonly|export|data|sealed)\s+)*"
_CLASS_RE = re.compile(r"^(\s*)" + _MODS + r"(?:class|interface|object|enum)\s+(\w+)")
_JAVA_METHOD_RE = re.compile(r"^(\s+)" + _MODS + r"(?:<[^>]+>\s+)?[\w<>\[\],.?]+\s+(\w+)\s*\(.*\)"
                             r"\s*(?:throws [\w., ]+)?\{\s*$")
_KOTLIN_FUN_RE = re.compile(r"^(\s*)" + _MODS + r"fun\s+(?:<[^>]+>\s*)?(?:[\w.<>?]+\.)?(\w+)\s*\(")
_JS_FUNC_RE = re.compile(r"^(\s*)(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s*\*?\s*(\w+)")
_JS_ARROW_RE = re.compile(r"^(\s*)(?:export\s+)?const\s+(\w+)\s*=\s*(?:async\s*)?\([^)]*\)\s*(?::[^=]+)?=>")
_JS_METHOD_RE = re.compile(r"^(\s+)" + _MODS + r"(\w+)\s*\([^)]*\)\s*(?::\s*[^{]+)?\{\s*$")


def _py_symbols(content):
    """Symbols from the Python AST, or None on a syntax error."""
    try:
        tree = ast.parse(content)
    except (SyntaxError, ValueError):
        return None
    out = []

    def callees(node):
        names = set()
        for sub in ast.walk(node):
            if isinstance(sub, ast.Call):
                fn = sub.func
                name = fn.id if isinstance(fn, ast.Name) else fn.attr if isinstance(fn, ast.Attribute) else None
                if name and name not in NOT_CALLS:
                    names.add(name)
        return sorted(names)[:MAX_CALLS_PER_SYMBOL]

    def visit(body, prefix, in_class):
        for node in body:
            if isinstance(node, ast.ClassDef):
                qual = prefix + node.name
                out.append({"name": qual, "kind": "class", "line": node.lineno, "calls": []})
                visit(node.body, qual + ".", True)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                out.append({"name": prefix + node.name, "kind": "method" if in_class else "function",
                            "line": node.lineno, "calls": callees(node)})

    visit(tree.body, "", False)
    return out


def _regex_symbols(rel, content):
    """Symbols for Java, Kotlin, TypeScript and JavaScript from declaration lines."""
    ext = os.path.splitext(rel)[1]
    lines = content.splitlines()
    found, classes = [], []          # classes: stack of (indent, name)
    for i, line in enumerate(lines, 1):
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip())
        while classes and indent <= classes[-1][0]:
            classes.pop()
        m = _CLASS_RE.match(line)
        if m:
            name = ".".join([c[1] for c in classes] + [m.group(2)])
            found.append({"name": name, "kind": "class", "line": i, "calls": [], "_indent": indent})
            classes.append((indent, m.group(2)))
            continue
        if ext == ".java":
            m = _JAVA_METHOD_RE.match(line)
        elif ext in (".kt", ".kts"):
            m = _KOTLIN_FUN_RE.match(line)
        else:
            m = _JS_FUNC_RE.match(line) or _JS_ARROW_RE.match(line) or (classes and _JS_METHOD_RE.match(line))
        if not m or m.group(2) in NOT_CALLS:
            continue
        name = ".".join([c[1] for c in classes] + [m.group(2)])
        found.append({"name": name, "kind": "method" if classes else "function", "line": i,
                      "calls": [], "_indent": indent})
    for idx, sym in enumerate(found):
        if sym["kind"] == "class":
            continue
        end = found[idx + 1]["line"] - 1 if idx + 1 < len(found) else len(lines)
        names = set()
        for body_line in lines[sym["line"]:end]:        # skip the declaration line itself
            names.update(n for n in _CALL_RE.findall(body_line) if n not in NOT_CALLS)
        sym["calls"] = sorted(names)[:MAX_CALLS_PER_SYMBOL]
    for sym in found:
        sym.pop("_indent", None)
    return found


def extract_symbols(rel, content):
    """Symbols for one file: [{name, kind, line, calls}], capped per file."""
    if os.path.splitext(rel)[1] not in SYMBOL_EXTS:
        return []
    syms = _py_symbols(content) if rel.endswith(".py") else _regex_symbols(rel, content)
    return (syms or [])[:MAX_SYMBOLS_PER_FILE]


def resolve_calls(symbols_by_file, adjacency):
    """`calls` edges between symbol ids.

    A callee name is looked up in the caller's own file first, then in the files it
    imports. One match is a confident edge; several are kept at `confidence: low`
    (mirrors `imports_ambiguous`), at most 4 per call.
    """
    short = {}
    for rel, syms in symbols_by_file.items():
        idx = defaultdict(list)
        for s in syms:
            idx[s["name"].rsplit(".", 1)[-1]].append("%s::%s" % (rel, s["name"]))
        short[rel] = idx
    edges = []
    for rel, syms in symbols_by_file.items():
        imported = sorted(adjacency.get(rel, ()))
        for s in syms:
            source = "%s::%s" % (rel, s["name"])
            for callee in s["calls"]:
                targets = short[rel].get(callee, [])           # own file shadows imports
                if not targets:
                    targets = [t for f in imported for t in short.get(f, {}).get(callee, [])]
                targets = [t for t in targets if t != source]
                if len(targets) == 1:
                    edges.append({"source": source, "target": targets[0], "type": "calls"})
                else:
                    for t in targets[:4]:
                        edges.append({"source": source, "target": t, "type": "calls",
                                      "confidence": "low"})
    return edges


def parse_file(rel, cache):
    """Imports, wire signals and symbols for one file, from cache when it has not changed."""
    full = os.path.join(PROJECT_ROOT, rel)
    try:
        st = os.stat(full)
        stamp = [int(st.st_mtime), st.st_size]
    except OSError:
        stamp = [0, 0]

    hit = cache.get(rel)
    if hit and hit.get("stamp") == stamp:
        return hit, False

    try:
        content = open(full, "r", encoding="utf-8", errors="ignore").read()
    except OSError:
        content = ""

    key = content_key(rel, content)
    if hit and hit.get("key") == key:
        return dict(hit, stamp=stamp), False  # touched, not changed
    if key in _BLOBS:
        return dict(_BLOBS[key], stamp=stamp, key=key), False  # a version seen on another branch

    entry = {"stamp": stamp, "key": key, "imports": extract_imports(rel, content),
             "signals": extract_signals(content, rel), "symbols": extract_symbols(rel, content),
             "invokes": extract_invocations(content) if rel.endswith(".py") else []}
    return entry, True


# ---------------------------------------------------------------------------
# Conventions
#
# The constitution used to be written from whatever the agent happened to read.
# Counting the markers across the whole tree is both cheaper and more honest: a
# convention is what most of the code does, not what the one file someone opened
# happened to do.
# ---------------------------------------------------------------------------
CONVENTION_PROBES = [
    ("test framework",     [("pytest", r'(?m)\bimport pytest|@pytest\.|^def test_'),
                            ("unittest", r'\bimport unittest\b|unittest\.TestCase'), ("JUnit 5", r'org\.junit\.jupiter'),
                            ("JUnit 4", r'org\.junit\.Test'), ("Jest", r'\bdescribe\(|\bit\('),
                            ("Vitest", r'from [\'"]vitest'), ("Go testing", r'func Test\w+\(t \*testing')]),
    ("dependency injection",[("Spring annotations", r'@Autowired|@Component\b|@Service\b'),
                            ("constructor injection", r'constructor\s*\('), ("manual wiring", r'')]),
    ("error handling",     [("custom exception types", r'class \w*(Exception|Error)\b'),
                            ("Result/Either", r'\bResult<|\bEither<'), ("errors.New", r'errors\.New\(')]),
    ("typing",             [("type hints", r'def \w+\([^)]*:\s*\w+'), ("TypeScript", r'interface \w+\s*\{'),
                            ("generics", r'<[A-Z]\w*>')]),
    ("logging",            [("SLF4J", r'LoggerFactory\.getLogger'), ("Python logging", r'logging\.getLogger'),
                            ("console", r'console\.(log|error)')]),
]


# Markers that only mean something in one language family. Counted across every file, a
# Python script that merely names `@Service` in a regex reads as "Spring annotations".
PROBE_EXTS = {
    "Spring annotations": (".java", ".kt"), "SLF4J": (".java", ".kt", ".scala"),
    "JUnit 5": (".java", ".kt"), "JUnit 4": (".java", ".kt"),
    "pytest": (".py",), "unittest": (".py",), "Python logging": (".py",), "type hints": (".py",),
    "Jest": (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"), "Vitest": (".js", ".jsx", ".ts", ".tsx", ".mjs"),
    "Go testing": (".go",), "errors.New": (".go",),
}


def detect_conventions(files, sample=60):
    """Count marker hits across a sample; report only what the code actually shows."""
    picked = files[:sample] if len(files) <= sample else files[::max(1, len(files) // sample)][:sample]
    blobs = []
    for rel in picked:
        try:
            blobs.append((os.path.splitext(rel)[1].lower(),
                          open(os.path.join(PROJECT_ROOT, rel), encoding="utf-8", errors="ignore").read()))
        except OSError:
            pass
    by_scope = {}

    def text_for(name):
        exts = PROBE_EXTS.get(name)
        if exts not in by_scope:
            by_scope[exts] = "\n".join(b for ext, b in blobs if exts is None or ext in exts)
        return by_scope[exts]

    out = {}
    for topic, probes in CONVENTION_PROBES:
        scored = [(name, len(re.findall(pattern, text_for(name)))) for name, pattern in probes if pattern]
        scored = [s for s in scored if s[1] > 0]
        if scored:
            scored.sort(key=lambda x: -x[1])
            out[topic] = scored[:2]
    return out


def measured_style(files):
    """bin/aspec_style.py's profile of how the code is written, saved as style.json for the digest.
    {} when the module is not beside this script or fails: style never breaks a build."""
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import aspec_style
        profile = aspec_style.measure(PROJECT_ROOT, aspec_style.own_files(PROJECT_ROOT, files))
        profile["line"] = aspec_style.line(profile)
        _atomic_write_text(os.path.join(OUTPUT_DIR, "style.json"), json.dumps(profile, indent=1))
        return profile
    except Exception:  # noqa: BLE001
        return {}
    finally:
        sys.path.pop(0)


# The graph files are committed, so a rebuild that changes nothing but the build time or
# the git block would dirty the tree after every commit. Those fields go to the ignored
# `.status.json` too, which is where the digest and the health panel read them first.
GRAPH_VOLATILE_KEYS = ("generated", "git")
STAMP_LINE = re.compile(r"^> Generated by Graphify on [^.\n]*\.", re.M)


def write_text_if_changed(path, content):
    """Write `content` unless the file already holds it, ignoring the generated-on stamp."""
    try:
        with open(path, encoding="utf-8") as fh:
            if STAMP_LINE.sub("", fh.read()) == STAMP_LINE.sub("", content):
                return False
    except OSError:
        pass
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(content)
    return True


def graph_unchanged(path, graph):
    """True when the graph on disk matches `graph` in everything but GRAPH_VOLATILE_KEYS."""
    try:
        with open(path, encoding="utf-8") as fh:
            old = json.load(fh)
    except (OSError, ValueError):
        return False
    if not isinstance(old, dict):
        return False
    strip = lambda g: {k: v for k, v in g.items() if k not in GRAPH_VOLATILE_KEYS}
    return strip(old) == json.loads(json.dumps(strip(graph)))


def write_conventions(conventions, services, endpoints, violations, path, style=None):
    style = style or {}
    style_rows = ["| %s | %s |" % (lang, ", ".join(found)) for lang, found in (style.get("languages") or {}).items()]
    if style.get("tests"):
        style_rows.append("| Tests | %s |" % style["tests"])
    def rows(items):
        return "\n".join("| %s | %s | %d occurrences |" % (topic, name, count)
                         for topic, scored in items.items() for name, count in scored) \
               or "| | [none detected] | |"

    content = """# Conventions

> Generated by Graphify on %s by counting markers across the source tree.
> These are observations, not rules. `/agent-spec-onboard` promotes the ones that are real
> into CONSTITUTION.md; delete anything here that is an accident of sampling.

## Observed conventions
| Topic | Convention | Evidence |
|-------|-----------|----------|
%s

## Code style (what at least 75%% of the code does)
| Where | Pattern |
|-------|---------|
%s

## Services
%s

## HTTP surface
%s

## Layer violations
%s
""" % (
        datetime.now().strftime("%Y-%m-%d"),
        rows(conventions),
        "\n".join(style_rows) or "| | [no dominant style] |",
        "\n".join("- `%s/` → **%s**" % (root or ".", name) for root, name in sorted(services.items()))
            or "- single service",
        "\n".join("- `%s` — %s" % (rel, ", ".join(eps[:6])) for rel, eps in endpoints[:20])
            or "- none detected",
        "\n".join("- `%s` (%s) → `%s` (%s)" % (v["source"], v["from_layer"], v["target"], v["to_layer"])
                  for v in violations[:20]) or "- none",
    )
    write_text_if_changed(path, content)
    print("Wrote CONVENTIONS.md")


INDEX_START = "<!-- agent-spec:graphify:start — rewritten by every build; edit outside these markers -->"
INDEX_END = "<!-- agent-spec:graphify:end -->"


def project_index_block(stack, modules, stats):
    """The machine part of PROJECT-INDEX.md, between INDEX_START and INDEX_END. It holds no
    date, so a build that changes nothing structural leaves the file alone."""
    mods = ", ".join("`%s/` %d" % (m, n) for m, n in modules.most_common(25)) or "none detected"
    dep = ", ".join("`%s` %d" % (f, n) for f, n in stats.get("most_depended") or []) or "none"
    ext = ", ".join("`%s` %d" % (name, n) for name, n in stats.get("top_external") or [] if name) or "none"
    return "\n".join([
        INDEX_START,
        "## Current shape (Graphify)",
        "",
        "**Stack**: %s" % stack,
        "",
        "| Metric | Value |",
        "|--------|-------|",
        "| Source files | %s |" % stats["files"],
        "| Internal dependencies | %s |" % stats["internal_edges"],
        "| External packages | %s |" % stats["external_packages"],
        "| Test files | %s |" % stats["test_files"],
        "| Import cycles | %s clusters, %s files |" % (stats["cycles"], stats.get("cycle_files", "?")),
        "",
        "**Modules (files)**: %s" % mods,
        "",
        "**Most depended on (dependents)**: %s" % dep,
        "",
        "**Top external packages (imports)**: %s" % ext,
        INDEX_END,
    ])


def merge_project_index(text, block):
    """`text` with its machine block replaced by `block`, the rest kept as written.

    A file from before the markers gets the block above its first `## ` heading, and loses the
    `## Scale` sections earlier builds wrote: those numbers went stale while every build left the
    file alone "to preserve human notes" (review 2026-12-25)."""
    if INDEX_START.split(" —")[0] in text and INDEX_END in text:
        head = text[:text.index(INDEX_START.split(" —")[0])]
        tail = text[text.index(INDEX_END) + len(INDEX_END):]
        return head + block + tail
    kept, skip = [], False
    for line in text.splitlines(keepends=True):
        if line.startswith("## "):
            skip = line[3:].strip().lower().startswith("scale")
        if not skip:
            kept.append(line)
    text = "".join(kept)
    at = text.find("\n## ")
    if at < 0:
        return text.rstrip("\n") + "\n\n" + block + "\n"
    return text[:at + 1] + block + "\n\n" + text[at + 1:]


def write_project_index(stack, modules, stats, path):
    block = project_index_block(stack, modules, stats)
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        merged = merge_project_index(text, block)
        if merged != text:
            write_text_if_changed(path, merged)
            print("Updated the Graphify block of PROJECT-INDEX.md (notes outside it kept).")
        return
    rows = "".join(
        f"| `{mod}/` | [TODO] | `{mod}` | {count} files |\n"
        for mod, count in modules.most_common(25)
    ) or "| | [TODO: no modules auto-detected] | | |\n"
    date_str = datetime.now().strftime("%Y-%m-%d")
    content = f"""# Project Index

> Generated by Graphify on {date_str}. Run `/agent-spec-onboard` to fill the [TODO] entries
> from the repository itself.

## Project Overview
**Name**: {os.path.basename(PROJECT_ROOT)}
**Type**: [TODO: web-app, api, library or CLI?]
**Tech Stack**: {stack}
**Status**: active

{block}

## Modules / Services
| Module | Responsibility | Path | Size |
|--------|---------------|------|------|
{rows}
## Key Architectural Decisions
- [TODO: ask the user whether any ADRs exist]

## Known Technical Debt
- [TODO: see .agent-spec/TECH-DEBT-REGISTER.md]

"""
    write_text_if_changed(path, content)
    print("Wrote PROJECT-INDEX.md")


def write_graph_md(stack, stats, hot, cycles, path):
    lines = [f'  "{a.split("/")[-1]}" --> "{b.split("/")[-1]}"' for a, b in hot[:25]]
    cycle_block = "\n".join(
        "- %d files: %s" % (len(c), ", ".join("`%s`" % n for n in c[:8]) + (" and %d more" % (len(c) - 8) if len(c) > 8 else ""))
        for c in cycles[:5]
    ) or "- none detected"
    content = f"""# Knowledge Graph

> Generated by Graphify on {datetime.now().strftime('%Y-%m-%d %H:%M')}.
> Do not read this file to answer a structural question — query it:
> `./.agent-spec/bin/graphify-cli.py query --file <path>`

**Stack**: {stack} · **Files**: {stats['files']} · **Internal edges**: {stats['internal_edges']} · **Cycles**: {stats['cycles']}
**Services**: {stats['services']} · **Integration edges**: {stats['integration_edges']} · **Endpoints**: {stats['endpoints']} · **Topics**: {stats['topics']} · **Layer violations**: {stats['layer_violations']}

## Layers
{chr(10).join(f'- **{name}** — {count} files' for name, count in stats['layers'].items()) or '- unclassified'}

## Most depended-upon files
| File | Dependents |
|------|-----------|
{chr(10).join(f'| `{f}` | {n} |' for f, n in stats['most_depended']) or '| | |'}

## Busiest edges

```mermaid
graph TD
{chr(10).join(lines) or '  A[no internal edges resolved]'}
```

## Import cycles
{cycle_block}

## Orphans (no internal imports either way)
{chr(10).join(f'- `{f}`' for f in stats['orphans'][:15]) or '- none'}
"""
    write_text_if_changed(path, content)
    print("Wrote KNOWLEDGE-GRAPH.md")


def git_state(root):
    """Branch, HEAD and working-tree state the graph is built from (H-011).

    `operation` is "merge", "rebase", "cherry-pick" or "revert" while one is in progress, and
    `conflicts` counts unmerged paths, so a graph built mid-conflict is labelled rather than
    presented as fresh. Not a git repository, or git missing: {}.
    """
    def git(*args):
        try:
            res = subprocess.run(["git", "-C", root] + list(args), capture_output=True,
                                 text=True, timeout=5)
        except (OSError, subprocess.SubprocessError):
            return None
        return res.stdout.strip() if res.returncode == 0 else None

    head = git("rev-parse", "HEAD")
    if not head:
        return {}
    gitdir = git("rev-parse", "--git-dir") or ".git"
    if not os.path.isabs(gitdir):
        gitdir = os.path.join(root, gitdir)
    operation = None
    for marker, name in (("rebase-merge", "rebase"), ("rebase-apply", "rebase"),
                         ("MERGE_HEAD", "merge"), ("CHERRY_PICK_HEAD", "cherry-pick"),
                         ("REVERT_HEAD", "revert")):
        if os.path.exists(os.path.join(gitdir, marker)):
            operation = name
            break
    unmerged = git("diff", "--name-only", "--diff-filter=U") or ""
    porcelain = git("status", "--porcelain", "--untracked-files=no")
    return {
        "branch": git("symbolic-ref", "--short", "-q", "HEAD") or "(detached)",
        "head_sha": head,
        "dirty": bool(porcelain) if porcelain is not None else None,
        "operation": operation,
        "conflicts": len([p for p in unmerged.splitlines() if p]),
    }


def repeat_history_line():
    """Append the last stats-history row again with a fresh timestamp (no-op builds)."""
    path = os.path.join(OUTPUT_DIR, "stats-history.jsonl")
    try:
        with open(path, "rb") as fh:
            fh.seek(max(0, os.path.getsize(path) - 4096))
            last = fh.read().strip().splitlines()[-1]
        row = json.loads(last)
        row["ts"] = datetime.now().isoformat(timespec="milliseconds")  # distinct from the build it repeats
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row) + "\n")
    except (OSError, ValueError, IndexError):
        pass


def read_status():
    try:
        with open(os.path.join(OUTPUT_DIR, ".status.json"), encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _arch_dir_stamp(root):
    arch_dir = os.path.join(root, ".agent-spec", "arch")
    if not os.path.isdir(arch_dir):
        return []
    out = []
    for name in sorted(os.listdir(arch_dir)):
        if not name.endswith(".md"):
            continue
        try:
            st = os.stat(os.path.join(arch_dir, name))
            out.append([name, int(st.st_mtime), st.st_size])
        except OSError:
            pass
    return out


def _parse_arch_frontmatter(path):
    try:
        with open(path, encoding="utf-8") as fh:
            raw = fh.read()
    except OSError:
        return None
    m = re.match(r"---\r?\n(.*?)\r?\n---", raw, re.S)
    if not m:
        return None
    meta = {"topic": "", "updated": "", "files": [], "modules": []}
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
            elif cur_key in ("topic", "updated"):
                meta[cur_key] = v.strip("\"'")
    return meta


def _collect_arch_briefs(root, valid_files):
    arch_dir = os.path.join(root, ".agent-spec", "arch")
    if not os.path.isdir(arch_dir):
        return []
    out = []
    for name in sorted(os.listdir(arch_dir)):
        if not name.endswith(".md"):
            continue
        meta = _parse_arch_frontmatter(os.path.join(arch_dir, name))
        if not meta:
            continue
        resolved = []
        for f in meta["files"]:
            norm = f.lstrip("./")
            if norm in valid_files or os.path.exists(os.path.join(root, norm)):
                resolved.append(norm)
        out.append({
            "path": ".agent-spec/arch/" + name,
            "slug": name[:-3],
            "topic": meta["topic"] or name[:-3],
            "modules": [mod.strip("/") for mod in meta["modules"] if mod.strip("/")],
            "files": sorted(set(resolved)),
            "updated": meta["updated"],
        })
    return out


def unchanged_since_last_build(files, cache):
    """True when the last build succeeded and every file, stamp and the git state match it."""
    status = read_status()
    if status.get("state") != "ok" or not os.path.isfile(os.path.join(OUTPUT_DIR, "knowledge-graph.json")):
        return False
    if len(files) != len(cache) or status.get("files") is None:
        return False
    if (status.get("arch_stamp") or []) != _arch_dir_stamp(PROJECT_ROOT):
        return False
    for rel in files:
        hit = cache.get(rel)
        if not hit:
            return False
        try:
            st = os.stat(os.path.join(PROJECT_ROOT, rel))
        except OSError:
            return False
        if hit.get("stamp") != [int(st.st_mtime), st.st_size]:
            return False
    return git_state(PROJECT_ROOT) == (status.get("git") or {})


def write_status(status):
    """`.status.json` for the digest, the doctor and the dashboard. A failure is kept as
    `last_failure` after later successful builds, so a background error stays visible."""
    path = os.path.join(OUTPUT_DIR, ".status.json")
    try:
        with open(path, encoding="utf-8") as fh:
            prev = json.load(fh)
    except (OSError, ValueError):
        prev = {}
    if status.get("state") == "failed":
        status["last_failure"] = {"finished": status["finished"], "error": status.get("error")}
    elif isinstance(prev, dict) and prev.get("last_failure"):
        status["last_failure"] = prev["last_failure"]
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    _atomic_write_text(path, json.dumps(status))
    log_automation_outcome(status)


def log_automation_outcome(status):
    """HA-006: a build started by an automation (the stop hook sets AGENT_SPEC_AUTOMATION)
    records how it ended, so the dashboard counts finished builds, not launches."""
    name = os.environ.get("AGENT_SPEC_AUTOMATION")
    if not name:
        return
    failed = status.get("state") == "failed"
    row = {"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "name": name,
           "status": "failed" if failed else "ok",
           "reason": status.get("error") if failed else
           ("graph already current" if status.get("noop") else "graph rebuilt (%s files re-parsed)" % status.get("reparsed", 0)),
           "source": "hook"}
    if isinstance(status.get("duration_ms"), int):
        row["duration_ms"] = status["duration_ms"]
    if os.environ.get("AGENT_SPEC_AUTOMATION_SESSION"):
        row["session"] = os.environ["AGENT_SPEC_AUTOMATION_SESSION"][:128]
    try:
        metrics = os.path.join(os.getcwd(), ".agent-spec", "metrics")
        os.makedirs(metrics, exist_ok=True)
        with open(os.path.join(metrics, "automation.jsonl"), "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, separators=(",", ":")) + "\n")
    except OSError:
        pass


def main():
    parser = argparse.ArgumentParser(description="Build the Graphify knowledge graph")
    parser.add_argument("--quiet", action="store_true")
    parser.add_argument("--rebuild", action="store_true",
                        help="Ignore the incremental cache and re-parse every file")
    parser.add_argument("--out", metavar="DIR",
                        help="Write the graph, cache and reports to DIR instead of .agent-spec/graph, "
                             "and leave the project's PROJECT-INDEX.md alone (P3-001 mesh members)")
    args = parser.parse_args()
    if args.out:
        global OUTPUT_DIR, CACHE_PATH
        OUTPUT_DIR = os.path.abspath(args.out)
        CACHE_PATH = os.path.join(OUTPUT_DIR, ".cache.json")

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    started = time.monotonic()

    # Process concurrency lock — prevent race conditions between background Git hooks
    # and synchronous sessionStart indexing.
    lock_file = None
    try:
        import fcntl
        lock_path = os.path.join(OUTPUT_DIR, ".build.lock")
        lock_file = open(lock_path, "w")
        try:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (BlockingIOError, OSError):
            if args.quiet:
                # Another build is already running; exit without colliding. Exit code 3
                # tells the digest the graph may lag (git hooks ignore exit codes).
                sys.exit(3)
            # If interactive, wait for the running build to complete
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
    except Exception:
        # Fail-open if fcntl is not available (e.g. non-POSIX Windows fallback)
        pass

    stack = detect_stack()
    files = collect_files()
    by_path, by_dotted = build_index(files)
    service_roots = detect_services()
    cache = load_cache(args.rebuild)

    # H-043 fast path: nothing changed since the last good build — same files, same stamps,
    # same git state — so the graph on disk is already right. Re-encoding it costs ~2 s on a
    # 20,000-file repo, which is most of the sessionStart budget.
    # A graph from before the style profile existed is rebuilt once, so an upgrade gets one too.
    if not args.rebuild and os.path.isfile(os.path.join(OUTPUT_DIR, "style.json")) \
            and unchanged_since_last_build(files, cache):
        status = read_status()
        write_status(dict(status, finished=datetime.now().isoformat(), reparsed=0,
                          duration_ms=int((time.monotonic() - started) * 1000), noop=True))
        repeat_history_line()  # the trend line keeps one row per build, changed or not
        if not args.quiet:
            print("unchanged: %d files, graph left as built" % len(files))
        return

    nodes, edges = [], []
    external = Counter()
    unresolved = defaultdict(list)  # P3-001: full tokens the mesh can resolve in another repo
    lang_counts = Counter()
    test_files = 0
    reparsed = 0
    adjacency = defaultdict(set)
    layer_of, service_by_file, file_signals, fresh_cache = {}, {}, {}, {}
    endpoint_index = []
    symbols_by_file = {}
    files_set = set(files)
    by_basename = defaultdict(list)
    for f in files:
        if f.endswith(INVOKE_SUFFIXES):
            by_basename[os.path.basename(f)].append(f)
    invoke_edges = []

    for rel in files:
        ext = os.path.splitext(rel)[1]
        lang_counts[LANG_BY_EXT.get(ext, "other")] += 1
        is_test = is_test_file(rel)
        if is_test:
            test_files += 1

        entry, was_parsed = parse_file(rel, cache)
        fresh_cache[rel] = entry
        reparsed += 1 if was_parsed else 0
        signals = entry["signals"]
        file_signals[rel] = signals
        if entry.get("symbols"):
            symbols_by_file[rel] = entry["symbols"]

        layer = classify_layer(rel, is_test)
        service = service_of(rel, service_roots)
        layer_of[rel] = layer
        service_by_file[rel] = service
        if signals["endpoints"]:
            endpoint_index.append((rel, signals["endpoints"]))

        nodes.append({"id": rel, "type": "test" if is_test else "file",
                      "path": rel, "lang": LANG_BY_EXT.get(ext, "other"),
                      "layer": layer, "service": service,
                      "endpoints": signals["endpoints"],
                      "routes": signals.get("routes", []),
                      "http_calls": signals.get("http_calls", []),
                      "produces": signals["produces"],
                      "consumes": signals["consumes"]})

        for token in entry["imports"]:
            target = resolve(token, rel, by_path, by_dotted)
            if isinstance(target, str):
                edges.append({"source": rel, "target": target, "type": "imports"})
                adjacency[rel].add(target)
            elif isinstance(target, list):
                # Ambiguous: recorded low-confidence, kept out of the confident graph
                # (cycles, layer violations and stats all filter on type=="imports").
                for cand in target[:4]:
                    edges.append({"source": rel, "target": cand,
                                  "type": "imports_ambiguous", "detail": token,
                                  "confidence": "low"})
            else:
                external[token.split(".")[0].split("/")[0]] += 1
                if mesh_candidate(token) and len(unresolved[token]) < 25:
                    unresolved[token].append(rel)

        imported = adjacency.get(rel, set())
        seen_targets = set()
        for token in entry.get("invokes", []):
            target = resolve_invocation(token, rel, files_set, by_basename)
            if target and target not in imported and target not in seen_targets:
                seen_targets.add(target)
                invoke_edges.append({"source": rel, "target": target, "type": "invokes", "detail": token})

    save_cache(fresh_cache, cache)

    descriptor_routes = web_xml_routes(by_dotted)
    if descriptor_routes:
        for node in nodes:
            extra = descriptor_routes.get(node["id"])
            if extra:
                node["routes"] = sorted(set(node["routes"]) | extra)[:MAX_ROUTES_PER_FILE]
                node["endpoints"] = sorted({r.split(" ", 1)[1] for r in node["routes"]})
        endpoint_index = [(n["id"], n["endpoints"]) for n in nodes if n["endpoints"]]

    integration_edges, topics = wire_edges(file_signals, service_by_file, service_roots,
                                           load_service_aliases())
    edges.extend(integration_edges)
    edges.extend(invoke_edges)
    violations = layer_violations(edges, layer_of)

    # Symbols and `calls` live in their own arrays so file-level consumers (fan-in, cycles,
    # layer checks, graphify-cli) never see them.
    symbol_nodes = [{"id": "%s::%s" % (rel, s["name"]), "type": "symbol", "kind": s["kind"],
                     "file": rel, "line": s["line"]}
                    for rel, syms in symbols_by_file.items() for s in syms]
    call_edges = resolve_calls(symbols_by_file, adjacency)

    stack = with_dominant_language(stack, {k: v for k, v in lang_counts.items() if k != "other"})
    fan_in = Counter(e["target"] for e in edges if e["type"] == "imports")
    fan_out = Counter(e["source"] for e in edges if e["type"] == "imports")
    connected = set(fan_in) | set(fan_out) | {e[k] for e in invoke_edges for k in ("source", "target")}
    orphans = [f for f in files if f not in connected]
    cycles = find_cycles(adjacency)
    import_edges = [e for e in edges if e["type"] == "imports"]
    hot = [(e["source"], e["target"]) for e in import_edges
           if fan_in[e["target"]] >= 2][:25] or [(e["source"], e["target"]) for e in import_edges[:25]]

    stats = {
        "files": len(nodes),
        "internal_edges": len(import_edges),
        "integration_edges": len(integration_edges),
        "invoke_edges": len(invoke_edges),
        "external_packages": len(external),
        "test_files": test_files,
        "cycles": len(cycles),
        "cycle_files": sum(len(c) for c in cycles),
        "services": len(set(service_roots.values())),
        "endpoints": sum(len(e) for _, e in endpoint_index),
        "topics": len(topics),
        "layer_violations": len(violations),
        "languages": dict(lang_counts.most_common()),
        "layers": dict(Counter(layer_of.values()).most_common()),
        "most_depended": fan_in.most_common(10),
        "top_external": external.most_common(10),
        "orphans": orphans,
    }

    conventions = detect_conventions(files)
    arch_briefs = _collect_arch_briefs(PROJECT_ROOT, files_set)

    graph = {
        "version": "5.3",
        "project": os.path.basename(PROJECT_ROOT),
        "generated": datetime.now().isoformat(),
        "generator": "graphify-build",
        "git": git_state(PROJECT_ROOT),
        "stack": stack,
        "stats": {k: v for k, v in stats.items() if k != "orphans"},
        "orphan_count": len(orphans),
        "services": service_roots,
        "layer_violations": violations,
        "topics": {t: ends for t, ends in sorted(topics.items())},
        "conventions": conventions,
        "nodes": nodes,
        "edges": edges,
        "symbols": symbol_nodes,
        "calls": call_edges,
        "external": external.most_common(50),
        "unresolved_imports": {t: unresolved[t] for t in sorted(unresolved)},
        "note": ("Edges are resolved to node ids. type=imports is a confident source "
                 "dependency; type=http and type=message are integration edges recovered "
                 "from call and broker signals, which no import graph can see; "
                 "type=invokes is a script run by its path (subprocess, importlib), "
                 "kept out of stats and cycles like the integration edges; "
                 "type=imports_ambiguous is a low-confidence import that matched several "
                 "files and is excluded from stats, cycles and layer violations."),
    }
    if arch_briefs:
        graph["arch_briefs"] = arch_briefs
    target_graph = os.path.join(OUTPUT_DIR, "knowledge-graph.json")
    if not graph_unchanged(target_graph, graph):
        _atomic_write_text(target_graph, json.dumps(graph, indent=2))

    if not args.out:
        write_project_index(stack, top_modules(files), stats,
                            os.path.join(PROJECT_ROOT, ".agent-spec", "PROJECT-INDEX.md"))
    write_graph_md(stack, stats, hot, cycles,
                   os.path.join(OUTPUT_DIR, "KNOWLEDGE-GRAPH.md"))
    write_conventions(conventions, service_roots, endpoint_index, violations,
                      os.path.join(OUTPUT_DIR, "CONVENTIONS.md"), measured_style(files))

    # Freshness signal for the digest and the doctor: what this run did and how long it took.
    write_status({"state": "ok", "finished": datetime.now().isoformat(),
                  "duration_ms": int((time.monotonic() - started) * 1000),
                  "reparsed": reparsed, "files": len(nodes), "git": graph["git"],
                  "arch_stamp": _arch_dir_stamp(PROJECT_ROOT)})

    # Platform trend line (D-006): one JSON line per successful build; fail-silent.
    try:
        import hashlib
        with open(target_graph, "rb") as fh:
            graph_sha = hashlib.sha1(fh.read()).hexdigest()
        with open(os.path.join(OUTPUT_DIR, "stats-history.jsonl"), "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"ts": datetime.now().isoformat(timespec="seconds"),
                                 "files": len(nodes), "edges": len(import_edges), "symbols": len(symbol_nodes),
                                 "cycles": len(cycles), "sha": graph_sha, "age_s": 0}) + "\n")
    except Exception:
        pass

    if not args.quiet:
        resolved_pct = 100 * len(import_edges) / max(len(import_edges) + sum(external.values()), 1)
        print("Stack: %s" % stack)
        print("%d files (%d re-parsed), %d internal edges (%.0f%% of imports are internal), "
              "%d external packages, %d cycles"
              % (len(nodes), reparsed, len(import_edges), resolved_pct, len(external), len(cycles)))
        print("%d services, %d integration edges, %d endpoints, %d topics, %d layer violations"
              % (stats["services"], len(integration_edges), stats["endpoints"],
                 stats["topics"], len(violations)))


if __name__ == "__main__":
    try:
        main()
    except (SystemExit, KeyboardInterrupt):
        raise
    except Exception as exc:  # H-021: git-hook builds discard output; leave the error on disk
        try:
            write_status({"state": "failed", "finished": datetime.now().isoformat(),
                          "error": ("%s: %s" % (type(exc).__name__, exc))[:300]})
        except OSError:
            pass
        raise
