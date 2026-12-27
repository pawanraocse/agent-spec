#!/usr/bin/env python3
"""Point Claude Code's agent-spec hooks at the linked repo hooks: `./install.sh --claude-code`.

Usage: merge-claude-settings.py <settings.json> [--remove]

Our entries are found by the command naming `agent-spec-session-start` or
`agent-spec-pre-tool-use`; they are replaced, and every other hook and setting is kept as it is.
`--remove` drops ours only. The file is written atomically, with the previous version kept as
`settings.json.agent-spec.bak` the first time. Exit 0 when the file is as wanted.
"""
import json
import os
import shutil
import sys

SESSION_START = "~/.claude/hooks/agent-spec-session-start.py"
PRE_TOOL_USE = "~/.claude/hooks/agent-spec-pre-tool-use.py"
PRE_TOOL_MATCHER = "Read|Write|Edit|Bash"
OURS = ("agent-spec-session-start", "agent-spec-pre-tool-use")


def _ours(entry):
    return any(isinstance(h, dict) and any(m in str(h.get("command") or "") for m in OURS)
               for h in (entry.get("hooks") or []))


def merge(settings, remove=False):
    hooks = settings.setdefault("hooks", {})
    for event in ("SessionStart", "PreToolUse"):
        kept = [e for e in hooks.get(event) or [] if isinstance(e, dict) and not _ours(e)]
        if not remove:
            if event == "SessionStart":
                kept.append({"hooks": [{"type": "command", "command": SESSION_START, "timeout": 10}]})
            else:
                kept.append({"matcher": PRE_TOOL_MATCHER,
                             "hooks": [{"type": "command", "command": PRE_TOOL_USE, "timeout": 5}]})
        if kept:
            hooks[event] = kept
        else:
            hooks.pop(event, None)
    if not hooks:
        settings.pop("hooks", None)
    return settings


def main(argv):
    if not argv:
        print(__doc__.strip().splitlines()[2], file=sys.stderr)
        return 2
    path, remove = argv[0], "--remove" in argv[1:]
    try:
        with open(path, encoding="utf-8") as fh:
            settings = json.load(fh)
    except FileNotFoundError:
        settings = {}
    except ValueError as exc:
        print("%s is not valid JSON (%s); left unchanged" % (path, exc), file=sys.stderr)
        return 1
    if not isinstance(settings, dict):
        print("%s does not hold a JSON object; left unchanged" % path, file=sys.stderr)
        return 1
    before = json.dumps(settings, sort_keys=True)
    merge(settings, remove)
    if json.dumps(settings, sort_keys=True) == before:
        return 0
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    backup = path + ".agent-spec.bak"
    if os.path.isfile(path) and not os.path.exists(backup):
        shutil.copy2(path, backup)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(settings, fh, indent=2)
        fh.write("\n")
    os.replace(tmp, path)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
