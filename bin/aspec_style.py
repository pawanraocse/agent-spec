#!/usr/bin/env python3
"""Measure how this project's code is actually written, so the agent can match it. Stdlib only.

graphify-build.py calls measure() on every build and writes the result to
`.agent-spec/graph/style.json` and CONVENTIONS.md; the digest prints line() at the start of
each chat. Everything is counted from the source and recounted on each build, so a project
that changes its style corrects the profile without anyone editing a rule.

A pattern is reported only when at least MIN_FILES files (or MIN_HITS definitions) show a
preference and SHARE of them agree. A mixed code base therefore gets a short profile, never
a guess.

    CLI: aspec_style.py <project root>     print the profile for the tracked files
"""
import json
import os
import re
import subprocess
import sys
from collections import Counter

SHARE = 0.75
MIN_FILES = 4
MIN_HITS = 12
SAMPLE = 200            # files read per language
MAX_BYTES = 200_000     # larger files are generated or data
MIXED = "mixed"         # a vote against every pattern: this file follows none
LINE_CAP = 240          # bytes of the digest line

LANGS = {".py": "Python", ".ts": "TypeScript", ".tsx": "TypeScript", ".js": "JavaScript", ".jsx": "JavaScript",
         ".mjs": "JavaScript", ".java": "Java", ".kt": "Kotlin", ".go": "Go", ".cs": "C#", ".rb": "Ruby", ".php": "PHP"}
TEST_PATH = re.compile(r"(^|/)(tests?|__tests__|spec)/|(^|/)test_[^/]+$|[._](test|spec)\.[a-z]+$|_test\.[a-z]+$|Tests?\.(java|kt|cs)$")

SNAKE = re.compile(r"^_*[a-z][a-z0-9]*(_[a-z0-9]+)+$")
CAMEL = re.compile(r"^_*[a-z]+[a-z0-9]*([A-Z][a-z0-9]*)+$")


def _winner(votes, least):
    """The value most votes agree on, or None when there are too few votes or no clear one."""
    total = sum(votes.values())
    if total < least:
        return None
    name, n = votes.most_common(1)[0]
    return name if n / total >= SHARE and name != MIXED else None


def _indent(text):
    """"tabs", "2-space", "4-space" or MIXED for one file; None when it has too few indented lines."""
    widths = Counter()
    for line in text.split("\n"):
        if line.startswith("\t"):
            widths["tabs"] += 1
        else:
            n = len(line) - len(line.lstrip(" "))
            if n and line.strip() and not line.lstrip().startswith(("*", "#", "//")):
                widths[n] += 1
    if not widths:
        return None
    if widths["tabs"] > sum(v for k, v in widths.items() if k != "tabs"):
        return "tabs"
    spaces = {k: v for k, v in widths.items() if k != "tabs"}
    total = sum(spaces.values())
    if total < 3:
        return None
    for step in (4, 2):
        if sum(v for k, v in spaces.items() if k % step == 0) / total >= 0.9:
            return "%d-space" % step
    return MIXED


def _quotes(text):
    text = re.sub(r'""".*?"""|\'\'\'.*?\'\'\'', "", text, flags=re.S)  # docstrings follow their own rule
    double, single = len(re.findall(r'"[^"\n]*"', text)), len(re.findall(r"'[^'\n]*'", text))
    if double + single < 6:
        return None
    return "double quotes" if double >= 2 * single else "single quotes" if single >= 2 * double else MIXED


def _names(names):
    return Counter("snake_case" if SNAKE.match(n) else "camelCase" for n in names if SNAKE.match(n) or CAMEL.match(n))


def _python(text, hits):
    heads = re.findall(r"(?m)^[ \t]*(?:async )?def (\w+)\(([^)]*)\)([^:\n]*):[^\n]*\n\s*(\"\"\"|''')?", text)
    hits["functions"].update(_names(h[0] for h in heads))
    for name, params, ret, doc in heads:
        if name.startswith("test"):
            continue
        args = re.sub(r"\b(self|cls)\b,?", "", params).strip()
        if args or ret.strip():
            hits["types"]["type hints" if ":" in args or "->" in ret else "no type hints"] += 1
        hits["docs"]["docstrings" if doc else "few docstrings"] += 1
    hits["format"]["f-strings"] += len(re.findall(r"\bf[\"']", text))
    hits["format"]["%-formatting"] += len(re.findall(r"[\"'] %\s*[\w(]", text))
    hits["format"][".format()"] += len(re.findall(r"[\"']\.format\(", text))


def _script(text, hits):
    found = re.findall(r"\bfunction (\w+)|\bconst (\w+)\s*=\s*(?:async\s*)?\(", text)
    hits["functions"].update(_names(a or b for a, b in found))
    ends = Counter("semicolons" if ln.rstrip().endswith(";") else "no semicolons"
                   for ln in text.split("\n")
                   if re.match(r"\s*(?:import|const|let|return)\b", ln) and not re.search(r"[({\[,=>]\s*$", ln))
    if sum(ends.values()) >= 4:
        hits["semicolons"][ends.most_common(1)[0][0]] += 1
    hits["exports"]["default exports"] += len(re.findall(r"(?m)^export default\b", text))
    hits["exports"]["named exports"] += len(re.findall(r"(?m)^export (?!default\b)", text))


def _test_layout(files):
    tests = [f for f in files if TEST_PATH.search(f)]
    if len(tests) < MIN_FILES:
        return None
    names = Counter()
    for f in tests:
        base, ext = os.path.splitext(os.path.basename(f))
        for pattern, label in ((r"^test_", "test_*"), (r"_test$", "*_test"), (r"\.test$", "*.test"),
                               (r"\.spec$", "*.spec"), (r"Tests?$", "*Test")):
            if re.search(pattern, base):
                names[label + ext] += 1
                break
    name = _winner(names, MIN_FILES)
    tops = Counter((m.group(0) if m else "beside the source") for f in tests
                   for m in [re.match(r"(?:.*?/)?(?:tests?|__tests__|spec)(?=/)", f)])
    place = _winner(tops, MIN_FILES)
    if not (name or place):
        return None
    where = "" if not place else " " + place if place == "beside the source" else " in %s/" % place
    return "tests%s%s" % (where, " named %s" % name if name else "")


def own_files(root, files):
    """The git-tracked ones among `files`, or all of them when none is tracked (a new project, or no
    git). Untracked folders hold downloads: one project had 2,949 third-party files beside 127 of
    its own, and the profile described the download."""
    try:
        res = subprocess.run(["git", "-C", root, "ls-files", "-z"], capture_output=True, text=True, timeout=10)
        tracked = set(res.stdout.split("\0")) if res.returncode == 0 else set()
    except (OSError, subprocess.SubprocessError, ValueError):
        tracked = set()
    return [f for f in files if f in tracked] or list(files)


def measure(root, files):
    """{"languages": {name: [pattern, ...]}, "tests": str | None} for project-relative `files`."""
    by_lang = {}
    for rel in files:
        lang = LANGS.get(os.path.splitext(rel)[1].lower())
        if lang:
            by_lang.setdefault(lang, []).append(rel)
    out = {"languages": {}, "tests": _test_layout(files)}
    for lang, rels in sorted(by_lang.items(), key=lambda kv: -len(kv[1])):
        step = max(1, -(-len(rels) // SAMPLE))
        hits = {k: Counter() for k in ("indent", "quotes", "functions", "types", "docs", "format", "semicolons", "exports")}
        for rel in sorted(rels)[::step]:
            path = os.path.join(root, rel)
            try:
                if os.path.getsize(path) > MAX_BYTES:
                    continue
                with open(path, encoding="utf-8", errors="ignore") as fh:
                    text = fh.read()
            except OSError:
                continue
            for key, value in (("indent", _indent(text)), ("quotes", _quotes(text))):
                if value:
                    hits[key][value] += 1
            if lang == "Python":
                _python(text, hits)
            elif lang in ("TypeScript", "JavaScript"):
                _script(text, hits)
            elif lang in ("Java", "Kotlin", "C#"):
                hits["quotes"].clear()
        found = []
        for key in ("indent", "quotes", "semicolons", "functions", "types", "format", "docs", "exports"):
            value = _winner(hits[key], MIN_FILES if key in ("indent", "quotes", "semicolons") else MIN_HITS)
            if value:
                found.append(value + (" functions" if key == "functions" else ""))
        if found:
            out["languages"][lang] = found
    return out


def line(profile):
    """One digest line, "" when nothing dominates. The two largest languages, then the tests."""
    parts = ["%s %s" % (lang, ", ".join(found)) for lang, found in list((profile.get("languages") or {}).items())[:2]]
    if profile.get("tests"):
        parts.append(profile["tests"])
    text = "match this project's style (measured): "
    for n, part in enumerate(parts):
        piece = ("; " if n else "") + part
        if len((text + piece).encode("utf-8")) > LINE_CAP:
            break
        text += piece
    return text if parts and not text.endswith(": ") else ""


def main(argv):
    root = os.path.realpath(argv[0] if argv else ".")
    res = subprocess.run(["git", "-C", root, "ls-files"], capture_output=True, text=True)
    profile = measure(root, [f for f in res.stdout.split("\n") if f])
    print(json.dumps(profile, indent=1))
    print(line(profile))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
