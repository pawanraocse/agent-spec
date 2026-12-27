#!/usr/bin/env python3
"""Cursor sessionStart hook — agent-spec.

MARKER: agent-spec:sessionStart

Injects the project digest via {"additional_context": ...}. Fail-open: always
prints valid JSON. Safe outside an agent-spec project (empty {}).

Claude Code runs the same file (`./install.sh --claude-code` links it as
~/.claude/hooks/agent-spec-session-start.py). Its payload names the event "SessionStart", and
the answer goes in hookSpecificOutput.additionalContext. A resumed Claude Code session already
holds the digest it was shown, so `source: "resume"` gets none: about 3.3 KB saved per resume
(review 2026-12-25). A compaction (`source: "compact"`) gets a fresh one.
"""
import json
import os
import sys
import time


def remembered_lines(text):
    """The fact lines under the digest's `remembered:` heading, in order."""
    lines = text.splitlines()
    if "remembered:" not in lines:
        return []
    out = []
    for line in lines[lines.index("remembered:") + 1:]:
        if not line.startswith("- "):
            break
        out.append(line)
    return out


INJECTION_LINE_MAX = 160


def _cap(line):
    """Cut a digest fact line after its prefix; a line whose subject runs past the cap (no
    colon inside it) is kept whole so the prefix match still works."""
    return line[:INJECTION_LINE_MAX] if ":" in line[:INJECTION_LINE_MAX] else line


def record_injection(payload, text):
    """Append which facts this session's digest carried to metrics/injections.jsonl.

    Kept out of events.jsonl on purpose: every events.jsonl row becomes a dashboard
    conversation. Best effort; a failure here never blocks the digest."""
    try:
        conv = str(payload.get("conversation_id") or payload.get("session_id") or "")
        harness = os.path.join(os.getcwd(), ".agent-spec")
        metrics = os.path.join(harness, "metrics")
        if not conv or not os.path.isdir(harness):
            return
        # A freshly registered project has no metrics/ until some hook writes it; the first
        # chat's injection must not be lost to that (H-005).
        os.makedirs(metrics, exist_ok=True)
        row = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "conversation_id": conv,
               "digest_bytes": len(text.encode("utf-8")),
               # Readers match a line by its "- [type] subject:" prefix, so the body after it
               # is dead weight; capping each line keeps this log ~60% smaller.
               "facts": [_cap(line) for line in remembered_lines(text)]}
        with open(os.path.join(metrics, "injections.jsonl"), "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row) + "\n")
    except Exception:
        pass


def main():
    payload = {}
    try:
        if not sys.stdin.isatty():
            raw = sys.stdin.read()
            payload = json.loads(raw) if raw.strip() else {}
            if not isinstance(payload, dict):
                payload = {}
    except Exception:
        payload = {}

    claude = payload.get("hook_event_name") == "SessionStart"
    if claude and payload.get("source") == "resume":
        sys.stdout.write("{}")
        return 0

    # Prefer project bin; fall back to sibling digest in this hooks dir.
    candidates = [
        os.path.join(os.getcwd(), ".agent-spec", "bin", "agent-spec-digest.py"),
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "agent-spec-digest.py"),
    ]
    digest_path = next((p for p in candidates if os.path.isfile(p)), None)
    if not digest_path:
        sys.stdout.write("{}")
        return 0

    # Run as --cursor-hook by importing build path: execute module as subprocess
    # would re-read stdin; call build_digest via importlib instead.
    try:
        import importlib.util

        spec = importlib.util.spec_from_file_location("agent_spec_digest", digest_path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        text = mod.build_digest()
        if text:
            record_injection(payload, text)
        if not text:
            sys.stdout.write("{}")
        elif claude:
            sys.stdout.write(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart",
                                                                "additionalContext": text}}))
        else:
            sys.stdout.write(json.dumps({"additional_context": text}))
    except Exception:
        sys.stdout.write("{}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
