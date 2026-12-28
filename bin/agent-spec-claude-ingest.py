#!/usr/bin/env python3
"""Feed the learning loop from Claude Code transcripts (wave A of the 2026-12-25 review).

Only Cursor hooks wrote the rows the readers take, so chats in Claude Code taught the project
nothing: reinforcement and decay had no injections after 2026-12-14, standing instructions never
ran, and friction staging skipped Claude lines. Each Claude Code transcript already holds what
those readers need. This step, run by agent-spec-upkeep.py, reads the new part of every transcript
of this project (`~/.claude/projects/<slug>/*.jsonl`, plus the Windows profile under WSL) and
writes, in the shapes the Cursor hooks use:

  metrics/injections.jsonl   the facts each session's digest carried (skipped when the live
                             SessionStart hook already recorded that session);
  metrics/events.jsonl       the user's own prompts (`beforeSubmitPrompt`), and each tool call
                             with its target, ok or failed with the error (`postToolUse`,
                             `postToolUseFailure`), built by the Cursor event hook's own
                             handle_event(), so redaction and caps are the same;
  memory/staged-candidates   friction (the same tool failing the same way twice) for each
                             session that has gone quiet, through agent-spec-receipt.py.

Text the harness injects is skipped: meta rows, `<system-reminder>` blocks, slash-command
wrappers, task notifications, and anything not marked as typed by a person (51 of 63 user text
turns in one transcript were injected). Every row carries `"source": "claude-transcript"`.

It reads each transcript from the byte offset it reached last time
(`metrics/claude-ingest.json`), so a run costs only the new lines. Fail-open: an unreadable
transcript is skipped. No model is called.

  agent-spec-claude-ingest.py            ingest the new lines, print one summary line
  agent-spec-claude-ingest.py --dry-run  count what would be written, write nothing
"""
import argparse
import calendar
import importlib.util
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
STATE_FILE = "claude-ingest.json"
SOURCE = "claude-transcript"
QUIET_S = 1800            # a session with no new line for this long is done: stage its friction
FACT_LINE_MAX = 160       # the same cap the SessionStart hook puts on a recorded fact line
MAX_NEW_BYTES = 64 << 20  # per run; the rest waits for the next one
GONE_DAYS = 30            # a transcript missing this long loses its saved offset
_COMMAND_NAME = re.compile(r"<command-name>\s*(/?[^<\s]+)\s*</command-name>")
_COMMAND_ARGS = re.compile(r"<command-args>(.*?)</command-args>", re.S)
_REMINDER = re.compile(r"<system-reminder>.*?</system-reminder>", re.S)
_INJECTED_START = ("<command-", "<local-command", "<task-notification", "<bash-", "Caveat:",
                   "[Request interrupted", "<user-memory-input", "<ide_",
                   "This session is being continued from a previous conversation")
# A call our own preToolUse hook stopped is a nudge the model retries, not friction.
_HOOK_NUDGE = re.compile(r"^\s*(?:PreToolUse|PostToolUse)\S*\s+hook error\b")


def _load(name, *candidates):
    for path in candidates:
        if path and os.path.isfile(path):
            try:
                spec = importlib.util.spec_from_file_location(name, path)
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                return mod
            except Exception:  # noqa: BLE001 — fail-open: a helper that will not load is skipped
                return None
    return None


def _event_module(root):
    """The Cursor event hook, for handle_event(): the project's copy, else the clone's."""
    return _load("aspec_cursor_event", os.path.join(root, ".cursor", "hooks", "agent-spec-cursor-event.py"),
                 os.path.join(os.path.dirname(HERE), "hooks", "cursor-event.py"))


def transcripts(root):
    tokens = _load("aspec_tokens", os.path.join(HERE, "agent-spec-tokens.py"))
    if tokens is None:
        return []
    try:
        return sorted(tokens.claude_transcripts(root))
    except Exception:  # noqa: BLE001
        return []


def _text(content):
    """The plain text of a message's content (a string, or a list of blocks)."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(str(b.get("text") or "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    return ""


def typed_prompt(entry):
    """What a person typed in this user row, or None for harness text and tool results."""
    if (entry.get("type") != "user" or entry.get("isMeta") or entry.get("isSidechain")
            or entry.get("isCompactSummary") or entry.get("isVisibleInTranscriptOnly")):
        return None
    origin = entry.get("origin")
    kind = origin.get("kind") if isinstance(origin, dict) else entry.get("turnOrigin")
    if kind is not None and kind != "human":
        return None
    content = (entry.get("message") or {}).get("content")
    if isinstance(content, list) and any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content):
        return None
    text = _REMINDER.sub("", _text(content)).strip()
    name = _COMMAND_NAME.search(text)
    if name:  # a slash command the person typed, stored as wrappers: give it back as typed
        args = _COMMAND_ARGS.search(text)
        cmd = "/" + name.group(1).lstrip("/")
        return (cmd + " " + args.group(1).strip()).strip() if args else cmd
    if not text or text.startswith(_INJECTED_START):
        return None
    return text


def remembered_lines(text):
    lines = text.splitlines()
    if "remembered:" not in lines:
        return []
    out = []
    for line in lines[lines.index("remembered:") + 1:]:
        if not line.startswith("- "):
            break
        out.append(line[:FACT_LINE_MAX] if ":" in line[:FACT_LINE_MAX] else line)
    return out


def _epoch(ts):
    try:
        return calendar.timegm(time.strptime(str(ts)[:19], "%Y-%m-%dT%H:%M:%S"))  # UTC; mktime shifts by DST
    except (ValueError, TypeError):
        return None


def _result_text(block):
    content = block.get("content")
    if isinstance(content, list):
        return "\n".join(str(b.get("text") or "") for b in content if isinstance(b, dict))
    return str(content or "")


def read_new(path, offset):
    """(entries, new offset) for the complete lines after `offset`."""
    try:
        size = os.path.getsize(path)
        if size < offset:  # rewritten: read again from the start
            offset = 0
        with open(path, "rb") as fh:
            fh.seek(offset)
            data = fh.read(min(size - offset, MAX_NEW_BYTES))
    except OSError:
        return [], offset
    end = data.rfind(b"\n") + 1
    entries = []
    for line in data[:end].splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            entries.append(row)
    return entries, offset + end


def convert(entries, pending, handle_event):
    """(events, injections, sessions) from transcript entries. `pending` maps a tool_use id to
    (name, input) and carries across runs, since a call and its result can land in two runs."""
    events, injections, sessions = [], [], {}
    for e in entries:
        sid = str(e.get("sessionId") or "")
        ts = e.get("timestamp")
        if not sid:
            continue
        sessions[sid] = max(sessions.get(sid, ""), str(ts or ""))
        now = _epoch(ts)
        kind = e.get("type")
        if kind == "attachment":
            att = e.get("attachment") or {}
            body = att.get("content") if isinstance(att.get("content"), str) else ""
            if att.get("hookEvent") == "SessionStart" and "<agent-spec-digest>" in body:
                injections.append({"ts": str(ts or ""), "conversation_id": sid, "source": SOURCE,
                                   "digest_bytes": len(body.encode("utf-8")), "facts": remembered_lines(body)})
            continue
        if kind == "assistant":
            for b in (e.get("message") or {}).get("content") or []:
                if isinstance(b, dict) and b.get("type") == "tool_use" and b.get("id"):
                    pending[b["id"]] = (str(b.get("name") or "tool"), b.get("input") or {})
            continue
        if kind != "user":
            continue
        prompt = typed_prompt(e)
        if prompt is not None:
            payload = {"hook_event_name": "beforeSubmitPrompt", "session_id": sid, "prompt": prompt}
            row = handle_event(json.dumps(payload), now=now)
            if row:
                events.append(dict(row, source=SOURCE))
            continue
        if e.get("isSidechain"):
            continue
        for b in (e.get("message") or {}).get("content") or []:
            if not (isinstance(b, dict) and b.get("type") == "tool_result" and b.get("tool_use_id") in pending):
                continue
            name, tool_input = pending.pop(b["tool_use_id"])
            failed = bool(b.get("is_error"))
            if failed and _HOOK_NUDGE.match(_result_text(b)):
                continue
            payload = {"hook_event_name": "postToolUseFailure" if failed else "postToolUse", "session_id": sid,
                       "tool_name": name, "tool_input": tool_input, "tool_use_id": b["tool_use_id"]}
            if failed:
                payload["error_message"] = _result_text(b)
            row = handle_event(json.dumps(payload), now=now)
            if row:
                events.append(dict(row, source=SOURCE))
    return events, injections, sessions


def _recorded_sessions(path):
    out = set()
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                try:
                    out.add(json.loads(line).get("conversation_id"))
                except (ValueError, AttributeError):
                    continue
    except OSError:
        pass
    return out


def _append(path, rows):
    if not rows:
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, separators=(",", ":")) + "\n")


def run(root, dry_run=False, now=None):
    spec = os.path.join(root, ".agent-spec")
    metrics = os.path.join(spec, "metrics")
    state_path = os.path.join(metrics, STATE_FILE)
    try:
        with open(state_path, encoding="utf-8") as fh:
            state = json.load(fh)
    except (OSError, ValueError):
        state = {}
    offsets = state.get("offsets") or {}
    pending = {k: tuple(v) for k, v in (state.get("pending") or {}).items()}
    staged = set(state.get("staged") or [])
    last_seen = dict(state.get("last_seen") or {})
    events_mod = _event_module(root)
    if events_mod is None or not hasattr(events_mod, "handle_event"):
        return {"error": "the Cursor event hook was not found"}
    found = transcripts(root)
    events, injections = [], []
    for path in found:
        entries, offsets[path] = read_new(path, int(offsets.get(path) or 0))
        ev, inj, sessions = convert(entries, pending, events_mod.handle_event)
        events += ev
        injections += inj
        for sid, ts in sessions.items():
            last_seen[sid] = max(last_seen.get(sid, ""), ts)
    known = _recorded_sessions(os.path.join(metrics, "injections.jsonl"))
    injections = [r for r in injections if r["conversation_id"] not in known]
    now = time.time() if now is None else now
    quiet = sorted(sid for sid, ts in last_seen.items()
                   if sid not in staged and (_epoch(ts) or now) < now - QUIET_S)
    out = {"transcripts": len(found), "events": len(events), "injections": len(injections),
           "prompts": sum(1 for r in events if r.get("event") == "beforeSubmitPrompt"),
           "failures": sum(1 for r in events if r.get("event") == "postToolUseFailure"), "friction": 0}
    if dry_run:
        return out
    _append(os.path.join(metrics, "events.jsonl"), events)
    _append(os.path.join(metrics, "injections.jsonl"), injections)
    receipt = _load("aspec_receipt", os.path.join(HERE, "agent-spec-receipt.py")) if quiet else None
    for sid in quiet:
        try:
            out["friction"] += int(receipt.stage_friction(root, {"session_id": sid}) or 0) if receipt else 0
        except Exception:  # noqa: BLE001 — friction is best effort
            pass
        staged.add(sid)
        last_seen.pop(sid, None)
    os.makedirs(metrics, exist_ok=True)
    tmp = state_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        # A transcript that is missing now keeps its offset: the Windows profile is reached through
        # a WSL mount that can be away for a run, and a dropped offset re-read it all (review of
        # 9a199f6). It is forgotten after GONE_DAYS.
        gone = dict(state.get("gone") or {})
        for path in list(offsets):
            if os.path.exists(path):
                gone.pop(path, None)
            else:
                gone.setdefault(path, now)
                if now - gone[path] > GONE_DAYS * 86400:
                    offsets.pop(path)
                    gone.pop(path)
        json.dump({"offsets": offsets, "gone": gone,
                   "pending": {k: list(v) for k, v in list(pending.items())[-500:]},
                   "staged": sorted(staged)[-2000:], "last_seen": last_seen}, fh)
    os.replace(tmp, state_path)
    return out


def main(argv=None):
    p = argparse.ArgumentParser(description="Feed the learning loop from Claude Code transcripts.")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--project", default=".")
    args = p.parse_args(argv)
    root = os.path.realpath(args.project)
    if not os.path.isdir(os.path.join(root, ".agent-spec")):
        print("not an agent-spec project: %s" % root)
        return 0
    res = run(root, dry_run=args.dry_run)
    if res.get("error"):
        print("claude ingest skipped: %s" % res["error"])
        return 0
    print("claude transcripts: %(transcripts)d read; %(prompts)d prompt(s), %(events)d event(s), "
          "%(failures)d failure(s), %(injections)d digest injection(s), %(friction)d friction signature(s)" % res)
    return 0


if __name__ == "__main__":
    sys.exit(main())
