#!/usr/bin/env python3
"""Keep agent-spec's per-machine state out of git in a project. Stdlib only, fail-open for callers.

Any code that creates .agent-spec/ (or the .cursor/ and .memory/ state beside it) in a repo calls
ensure_ignored(root). In a git repo it appends each entry in ENTRIES that git does not already
ignore to .gitignore, under one note line. Outside git it does nothing.

Returns None (not a git repo, or git/IO error), "ok" (all already ignored), "needed" (check only,
would add) or "added".

    CLI: aspec_gitignore.py <project root> [--check]    always exits 0
"""
import os
import subprocess
import sys

ENTRIES = (".agent-spec/", ".cursor/", ".memory/")
NOTE = "# agent-spec per-machine harness state (never committed)"


def _read(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return ""


def _ignored(root, entry):
    """True/False from `git check-ignore`, or None when the repo is not usable."""
    try:
        probe = subprocess.run(["git", "-C", root, "check-ignore", "-q", entry],
                               capture_output=True, timeout=5, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    if probe.returncode == 0:
        return True
    if probe.returncode == 1:
        return False
    return None  # 128 and friends: not a usable repo


def ensure_ignored(root, check_only=False):
    if not root or not os.path.exists(os.path.join(root, ".git")):
        return None
    missing = []
    for entry in ENTRIES:
        state = _ignored(root, entry)
        if state is None:
            return None
        if not state:
            missing.append(entry)
    if not missing:
        return "ok"
    if check_only:
        return "needed"
    path = os.path.join(root, ".gitignore")
    text = _read(path)
    lead = "" if not text or text.endswith("\n") else "\n"
    try:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write("%s\n%s\n%s\n" % (lead, NOTE, "\n".join(missing)))
    except OSError:
        return None
    return "added"


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    check_only = "--check" in args
    args = [a for a in args if a != "--check"]
    if not args:
        print("usage: aspec_gitignore.py <project root> [--check]")
        return 0
    result = ensure_ignored(os.path.realpath(args[0]), check_only)
    print(result or "skipped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
