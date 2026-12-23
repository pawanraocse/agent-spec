#!/usr/bin/env python3
"""agent-spec-lint-refs.py — fail when the framework's own prose points at nothing.

Four separate defects of one kind reached main before this existed: CLAUDE.md named
two skills the installer prunes, AGENTS.md and GEMINI.md promised a SessionStart hook
that only Claude Code has, GEMINI.md linked a snapshot template at a path that never
existed, and two files still named a skill by its pre-rename directory. Each was found
by accident, and each fix was written for the one file where it was noticed.

The cost of that class of defect is unusual: an instruction the model cannot follow is
charged on every turn like any other, and then wastes a tool call proving itself wrong.

So this walks every file an agent is given and checks two things — that each repository
path it names exists, and that each /agent-spec-<skill> it names has a directory.

Runtime paths under .agent-spec/ are deliberately not checked: they belong to whatever
project the framework is installed into, not to this repository. CHANGELOG.md is not
checked either, because a changelog is supposed to name things that have since gone, and
neither is docs/archive/, which keeps superseded design documents unchanged as history,
nor tests/fixtures/, whose old documents are test input. A path under GENERATED is built by
install.sh, not committed, so a fresh clone does not have it yet.

Usage: agent-spec-lint-refs.py [repo-root]
"""
import os
import re
import sys

TOP = ("bin", "docs", "skills", "agents", "hooks", "personas",
       "coding-standards", "templates", "core", "rules", "sdlc",
       "memory", "pipeline", "context", "anti-hallucination")

# Both patterns demand a left boundary. Without one, "skillsdirectory.com/skills/x"
# matches as a repository path and "bin/agent-spec-gate.py" matches as a skill name.
BOUNDARY = r"(?<![A-Za-z0-9_./<-])"
PATH_RE = re.compile(
    BOUNDARY + r"(?:%s)/[A-Za-z0-9_.*<>-]+(?:/[A-Za-z0-9_.*<>-]+)*" % "|".join(TOP))
SKILL_RE = re.compile(BOUNDARY + r"/(agent-spec(?:-[a-z0-9]+)*)(?![A-Za-z0-9_./-])")

SKIP_DIRS = {".git", "node_modules", "__pycache__", ".agent-spec", ".agents"}
SKIP_PATHS = {os.path.join("docs", "archive"), os.path.join("tests", "fixtures")}
SKIP_FILES = {"CHANGELOG.md"}
GENERATED = ("bin/aspec_platform/ui/dist",)


def scan_files(root):
    for base, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS
                   and os.path.relpath(os.path.join(base, d), root) not in SKIP_PATHS]
        for name in names:
            if name.endswith(".md") and name not in SKIP_FILES:
                yield os.path.join(base, name)


def check(root):
    problems = []
    skills_dir = os.path.join(root, "skills")
    known_skills = {
        d for d in os.listdir(skills_dir)
        if os.path.isdir(os.path.join(skills_dir, d))
        and os.path.isfile(os.path.join(skills_dir, d, "SKILL.md"))
    } if os.path.isdir(skills_dir) else set()

    for path in sorted(scan_files(root)):
        rel = os.path.relpath(path, root)
        try:
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
        except OSError:
            continue

        for raw in set(PATH_RE.findall(text)):
            # A placeholder or a glob names a shape, not a file.
            if any(ch in raw for ch in "*<>"):
                continue
            # Prose that trails off mid-path ("skills/agent-spec-") is not a claim.
            if raw.endswith(("-", "/", ".")):
                continue
            target = raw.rstrip(".,;:)")
            if any(target == g or target.startswith(g + "/") for g in GENERATED):
                continue
            # A skill that ships its own subagents and scripts names them relative to its
            # own directory, not to the repository root. Both spellings are legitimate, so
            # a path is dangling only when neither resolves.
            if os.path.exists(os.path.join(root, target)):
                continue
            if os.path.exists(os.path.join(os.path.dirname(path), target)):
                continue
            problems.append("%s names %s, which does not exist" % (rel, raw))

        for name in set(SKILL_RE.findall(text)):
            if name in ("agent-spec",) and "skills/agent-spec" not in text:
                pass
            if known_skills and name not in known_skills:
                problems.append("%s names the skill /%s, which is not installed" % (rel, name))

    return problems


SKILL_WARN_BYTES = 4096  # H-067: past this a skill body should move detail to reference.md
SKILL_BUDGET_BYTES = 2048  # strict cap for non-workflow SKILL.md
WF_BUDGET_BYTES = 2560     # strict cap for agent-spec-wf-* SKILL.md
DESC_BUDGET_BYTES = 80     # strict cap for frontmatter description


def _skill_description(text):
    """Extract the single-line normalized frontmatter description from SKILL.md."""
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    if not m:
        return ""
    lines = m.group(1).splitlines()
    for i, line in enumerate(lines):
        if line.startswith("description:"):
            val = line.split(":", 1)[1].strip()
            if val in (">", ">-", "|", "|-"):
                block = []
                for nxt in lines[i + 1:]:
                    if nxt and not nxt.startswith(" "):
                        break
                    block.append(nxt.strip())
                return " ".join(block)
            return val.strip("\"'")
    return ""


def size_warnings(root):
    """A warning, not a failure, for each SKILL.md over SKILL_WARN_BYTES: the body is re-sent
    on every model call after the skill loads, so detail belongs in reference.md beside it."""
    skills_dir = os.path.join(root, "skills")
    out = []
    for d in sorted(os.listdir(skills_dir)) if os.path.isdir(skills_dir) else []:
        path = os.path.join(skills_dir, d, "SKILL.md")
        if os.path.isfile(path):
            size = os.path.getsize(path)
            if size > SKILL_WARN_BYTES:
                out.append("warning: skills/%s/SKILL.md is %d B (over %d B): move detail to reference.md"
                           % (d, size, SKILL_WARN_BYTES))
    return out


def budget_warnings(root, max_body=SKILL_BUDGET_BYTES, max_wf_body=WF_BUDGET_BYTES, max_desc=DESC_BUDGET_BYTES):
    """Strict per-skill body and description byte budgets."""
    skills_dir = os.path.join(root, "skills")
    out = []
    for d in sorted(os.listdir(skills_dir)) if os.path.isdir(skills_dir) else []:
        path = os.path.join(skills_dir, d, "SKILL.md")
        if not os.path.isfile(path):
            continue
        size = os.path.getsize(path)
        cap = max_wf_body if d.startswith("agent-spec-wf-") else max_body
        if size > cap:
            out.append("budget: skills/%s/SKILL.md is %d B (limit %d B)" % (d, size, cap))
        try:
            with open(path, encoding="utf-8") as fh:
                desc_bytes = len(_skill_description(fh.read()).encode("utf-8"))
        except OSError:
            desc_bytes = 0
        if desc_bytes > max_desc:
            out.append("budget: skills/%s/SKILL.md description is %d B (limit %d B)" % (d, desc_bytes, max_desc))
    return out


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    strict = False
    if "--strict" in args:
        strict = True
        args.remove("--strict")
    root = args[0] if args else "."
    problems = check(root)
    for w in size_warnings(root):
        print(w)
    if strict:
        problems.extend(budget_warnings(root))
    for p in problems:
        print(p)
    if problems:
        print("%d problem(s)" % len(problems))
        return 1
    print("every path and skill name resolves")
    return 0


if __name__ == "__main__":
    sys.exit(main())
