#!/usr/bin/env python3
"""Fail-open hook event spine for Cursor (DEC-16 / DV-001).

Registered for beforeSubmitPrompt, postToolUse, postToolUseFailure, subagentStart,
subagentStop, afterFileEdit, afterAgentResponse, preCompact and stop. Reads only the
fields Cursor documents (cursor.com/docs/hooks): the common schema on every hook
(`hook_event_name`, `conversation_id`, `generation_id`, `model`, `cursor_version`,
`workspace_roots`, `transcript_path`) plus each event's own fields. Appends one redacted,
truncated row to `<workspace_roots[0]>/.agent-spec/metrics/events.jsonl`.

The dashboard builds traces from these rows: `generation_id` is the request (trace),
`conversation_id` the session, and each row becomes a span.

`AGENT_SPEC_HOOK_RECORD=1` additionally saves the raw payload of each event type to
`.agent-spec/metrics/hook-payloads/<event>.json` (prompt and response text redacted), which
is how DV-002 records live fixtures.

Allowed-code reason: plumbing (and latency: the hook runs on every tool call, so it must
be cheap and never block the agent). Prompt, edit, shell, failure, reply and stop events also
update the chat's thread record through agent-spec-thread.py (`update_thread`). It always exits
0, and prints nothing except H-074's
first-touch fact: `{"additional_context": ...}` on the postToolUse of the first read or edit
of a file in a chat, when an active fact is linked to that file.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import uuid

# Tools whose effect may add, move or delete files the graph indexes (HA-002). afterFileEdit
# covers agent edits; these cover a new file, a delete and anything a shell command does.
GRAPH_CHANGING_TOOLS = frozenset({"Shell", "run_terminal_cmd", "Write", "Delete", "delete_file"})
MAX_STDIN = 1 << 20
TEXT_CAP = {"prompt": 500, "text": 2000, "task": 500, "summary": 2000, "description": 200,
            "error_message": 500}
# H-074: tools whose postToolUse names a file the agent just read or changed.
TOUCH_TOOLS = frozenset({"Read", "read_file", "ReadFile", "Write", "Edit", "StrReplace", "MultiEdit",
                         "search_replace", "edit_file", "write"})
TOUCH_EDGES = ("mentions", "touched")
TYPE_ORDER = {"constraint": 0, "gotcha": 1, "decision": 2}
FACT_MAX = 400
EVENTS = ("beforeSubmitPrompt", "postToolUse", "postToolUseFailure", "subagentStart",
          "subagentStop", "afterFileEdit", "afterAgentResponse", "preCompact", "stop")

# Core hooks never import the platform extra (test_platform_guard), so redaction is inline:
# key=value secrets, private keys, AWS key ids, bearer tokens, URL credentials, sk- style keys.
_SECRET = re.compile(
    r"(?i)((?:password|passwd|pwd|secret|token|api[_-]?key|apikey|authorization|credentials?)\S*?\s*[:=]\s*)"
    r"(?:Bearer\s+|Basic\s+)?[\"']?[^\s\"',;]+[\"']?"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)"
    r"|\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"
    r"|(?i:\bBearer\s+)[A-Za-z0-9._~+/=-]{8,}"
    r"|(?<=://)[^/\s:@]+:[^@\s/]+(?=@)"
    r"|\b(?:sk|pk|rk|ghp|gho|xox[abp])[-_][A-Za-z0-9_-]{16,}")


def _redact(text) -> str:
    return _SECRET.sub(lambda m: (m.group(1) or "") + "[REDACTED]", str(text))


def _utc(epoch: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(epoch)) + ".%03dZ" % int((epoch % 1) * 1000)


def _int(val):
    return int(val) if isinstance(val, (int, float)) and not isinstance(val, bool) else None


def _clip(redact, val, cap: int) -> str:
    s = redact(str(val or ""))
    return s if len(s) <= cap else s[:cap] + "…"


def _as_dict(tool_input):
    if isinstance(tool_input, str):
        try:
            parsed = json.loads(tool_input)
            return parsed if isinstance(parsed, dict) else None
        except ValueError:
            return None
    return tool_input if isinstance(tool_input, dict) else None


def _tool_target(tool_input) -> str:
    """One short description of what a tool call touched (redacted by the caller)."""
    obj = _as_dict(tool_input)
    if obj is None:
        return str(tool_input or "")[:200]
    for key in ("file_path", "path", "target_file", "command", "pattern", "query", "url",
                "glob_pattern", "target_directory", "subagent_type", "description"):
        if obj.get(key):
            return "%s=%s" % (key, str(obj[key])[:200])
    return json.dumps(obj, sort_keys=True)[:200]


WHOLE_READ_RATIO = 0.9
CHAR_COUNT_MAX_BYTES = 4 * 1024 * 1024  # above this, compare with bytes instead of decoding


def _read_extent(tool_input: dict, tool_output) -> dict:
    """Whether a Read returned the whole file, from what Cursor reports after the read.

    Cursor drops offset/limit from a Read's tool_input (recorded live 2026-11-13, see
    docs/archive/PHASE1-VERIFICATION.md §F), so the range is judged by the result instead:
    tool_output carries content_length, a count of characters, which is compared with the
    file's length in characters (bytes would make any multi-byte UTF-8 file look partly
    read). A read returning at least 90% of the file counts as whole. Returns {} when either
    is unknown."""
    out = _as_dict(tool_output)
    n = _int(out.get("content_length")) if out else None
    path = tool_input.get("file_path") or tool_input.get("path") or tool_input.get("target_file")
    if n is None or not path:
        return {}
    try:
        size = os.path.getsize(str(path))
        if size <= CHAR_COUNT_MAX_BYTES:
            with open(str(path), "rb") as fh:
                length = len(fh.read().decode("utf-8", errors="replace"))
        else:
            length = size
    except OSError:
        return {}
    extent = {"read_chars": n, "file_bytes": size, "file_chars": length}
    if length > 0:
        extent["ranged"] = n < WHOLE_READ_RATIO * length
    return extent


def _ranged_extent(tool_input, tool_output) -> dict:
    """{read_chars, file_bytes} for a ranged read, from a stat only; {} when unknown."""
    out = _as_dict(tool_output)
    n = _int(out.get("content_length")) if out else None
    path = tool_input.get("file_path") or tool_input.get("path") or tool_input.get("target_file")
    extent = {}
    if n is not None:
        extent["read_chars"] = n
    if path:
        try:
            extent["file_bytes"] = os.path.getsize(str(path))
        except OSError:
            pass
    return extent


def handle_event(raw: str, default_event: str = "", redact=None, now: float | None = None) -> dict | None:
    """Payload text -> one events.jsonl row, or None when the payload is unusable."""
    if not raw or not raw.strip():
        return None
    try:
        data = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    redact = redact or _redact
    now = time.time() if now is None else now
    event = str(data.get("hook_event_name") or default_event or "unknown")[:48]
    row = {
        "id": uuid.uuid4().hex[:16],
        "ts": _utc(now),
        "event": event,
        "conversation_id": str(data.get("conversation_id") or data.get("session_id") or "unknown")[:128],
        "generation_id": str(data.get("generation_id") or "")[:128] or None,
    }
    for key in ("model", "cursor_version"):
        if data.get(key):
            row[key] = str(data[key])[:80]
    # A subagent's own tool calls arrive under its child conversation id; this field (Cursor
    # 3.30, recorded 2026-11-13) equals the parent's subagentStart `subagent_id`.
    if data.get("parent_tool_call_id"):
        row["parent_tool_call_id"] = str(data["parent_tool_call_id"])[:128]
    if data.get("transcript_path"):
        row["transcript_path"] = str(data["transcript_path"])[:400]

    if event == "beforeSubmitPrompt":
        row["prompt"] = _clip(redact, data.get("prompt"), TEXT_CAP["prompt"])
        row["prompt_chars"] = len(str(data.get("prompt") or ""))
        if isinstance(data.get("attachments"), list):
            row["attachments"] = len(data["attachments"])
    elif event in ("postToolUse", "postToolUseFailure"):
        tool_input = data.get("tool_input")
        obj = _as_dict(tool_input)
        row["tool_name"] = str(data.get("tool_name") or "unknown")[:64]
        if data.get("tool_use_id"):
            row["tool_use_id"] = str(data["tool_use_id"])[:128]
        row["target"] = _clip(redact, _tool_target(tool_input), 240)
        if obj is not None and row["tool_name"] in ("Read", "read_file", "ReadFile"):
            row["ranged"] = any(k in obj for k in ("offset", "limit", "start_line", "end_line"))
            if row["ranged"]:
                # An explicit range is ranged whatever it returned; only the file's size is
                # needed, so the file is never read or decoded here (hooks have a 5 s budget).
                row.update(_ranged_extent(obj, data.get("tool_output")))
            else:
                row.update(_read_extent(obj, data.get("tool_output")))
        row["input_bytes"] = len(json.dumps(tool_input)) if tool_input is not None else 0
        if "tool_output" in data:
            row["output_bytes"] = len(str(data.get("tool_output") or ""))
        if _int(data.get("duration")) is not None:
            row["duration_ms"] = _int(data["duration"])
        if event == "postToolUseFailure":
            row["status"] = "error"
            row["error_message"] = _clip(redact, data.get("error_message"), TEXT_CAP["error_message"])
            if data.get("failure_type"):
                row["failure_type"] = str(data["failure_type"])[:32]
            if isinstance(data.get("is_interrupt"), bool):
                row["is_interrupt"] = data["is_interrupt"]
        else:
            row["status"] = "ok"
    elif event in ("subagentStart", "subagentStop"):
        for key in ("subagent_id", "subagent_type", "parent_conversation_id", "tool_call_id",
                    "subagent_model", "status", "child_conversation_id"):
            if data.get(key) is not None:
                row[key] = str(data[key])[:128]
        for key in ("task", "description", "summary"):
            if data.get(key):
                row[key] = _clip(redact, data[key], TEXT_CAP[key])
                row[key + "_bytes"] = len(str(data[key]))
        for key in ("duration_ms", "message_count", "tool_call_count", "loop_count"):
            if _int(data.get(key)) is not None:
                row[key] = _int(data[key])
        if isinstance(data.get("is_parallel_worker"), bool):
            row["is_parallel_worker"] = data["is_parallel_worker"]
        if isinstance(data.get("modified_files"), list):
            row["modified_files"] = [str(f)[:300] for f in data["modified_files"][:50]]
        if data.get("agent_transcript_path"):
            row["agent_transcript_path"] = str(data["agent_transcript_path"])[:400]
    elif event == "afterFileEdit":
        row["file_path"] = str(data.get("file_path") or "")[:400]
        edits = [e for e in data.get("edits") or [] if isinstance(e, dict)] if isinstance(data.get("edits"), list) else []
        row["edit_count"] = len(edits)
        row["chars_added"] = sum(len(str(e.get("new_string") or "")) for e in edits)
        row["chars_removed"] = sum(len(str(e.get("old_string") or "")) for e in edits)
    elif event == "afterAgentResponse":
        row["text"] = _clip(redact, data.get("text"), TEXT_CAP["text"])
        row["text_chars"] = len(str(data.get("text") or ""))
        # Not in the hooks docs; recorded from Cursor 3.6.21 (DV-002): measured, not estimated.
        for key in ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens"):
            if _int(data.get(key)) is not None:
                row[key] = _int(data[key])
    elif event == "preCompact":
        if data.get("trigger"):
            row["trigger"] = str(data["trigger"])[:16]
        for key in ("context_usage_percent", "context_tokens", "context_window_size", "message_count",
                    "messages_to_compact"):
            if _int(data.get(key)) is not None:
                row[key] = _int(data[key])
        if isinstance(data.get("is_first_compaction"), bool):
            row["is_first_compaction"] = data["is_first_compaction"]
    elif event == "stop":
        if data.get("status"):
            row["status"] = str(data["status"])[:32]
        if _int(data.get("loop_count")) is not None:
            row["loop_count"] = _int(data["loop_count"])
    return row


def workspace_root(data) -> str:
    """workspace_roots[0] (documented), then CURSOR_PROJECT_DIR, then cwd."""
    roots = data.get("workspace_roots") if isinstance(data, dict) else None
    if isinstance(roots, list) and roots and isinstance(roots[0], str) and os.path.isdir(roots[0]):
        return roots[0]
    env = os.environ.get("CURSOR_PROJECT_DIR")
    if env and os.path.isdir(env):
        return env
    return os.getcwd()


def _redact_value(redact, val, cap=400):
    if isinstance(val, str):
        return _clip(redact, val, cap)
    if isinstance(val, dict):
        return {k: _redact_value(redact, v, cap) for k, v in val.items()}
    if isinstance(val, list):
        return [_redact_value(redact, v, cap) for v in val[:50]]
    return val


def _record(metrics: str, event: str, data: dict, redact) -> None:
    """DV-002: keep the latest raw payload per event type, free-text fields redacted."""
    safe = dict(data)
    for key in ("prompt", "text", "summary", "task", "tool_output", "user_email",
                "error_message", "tool_input", "edits"):
        if safe.get(key) is not None:
            safe[key] = _redact_value(redact, safe[key], 400)
    out = os.path.join(metrics, "hook-payloads")
    os.makedirs(out, exist_ok=True)
    name = re.sub(r"[^A-Za-z]", "", event) or "unknown"
    with open(os.path.join(out, name + ".json"), "w", encoding="utf-8") as fh:
        json.dump(safe, fh, indent=2, sort_keys=True)
        fh.write("\n")


def _transcript_reply(path) -> str:
    """H-065 fallback: last assistant text from transcript_path when afterAgentResponse omits text."""
    if not isinstance(path, str) or not path or not os.path.isfile(path):
        return ""
    try:
        with open(path, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            fh.seek(max(0, size - 65536))
            raw = fh.read().decode("utf-8", "replace")
    except OSError:
        return ""
    lines = raw.splitlines()
    if size > 65536 and lines:
        lines = lines[1:]  # first line may be a partial UTF-8/JSON line after seek
    for line in reversed(lines):
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if not isinstance(entry, dict):
            continue
        msg = entry.get("message") if isinstance(entry.get("message"), dict) else {}
        if entry.get("role") != "assistant" and msg.get("role") != "assistant":
            continue
        content = msg.get("content") if "content" in msg else entry.get("content")
        if isinstance(content, str) and content.strip():
            return content
        if isinstance(content, list):
            parts = [b.get("text", "") for b in content
                     if isinstance(b, dict) and b.get("type") == "text" and isinstance(b.get("text"), str)]
            joined = "\n".join(p for p in parts if p)
            if joined.strip():
                return joined
    return ""


def check_reply(root: str, row: dict, text) -> bool:
    """H-065: start the phantom-name check on the full reply, detached; the hook never waits.

    `agent-spec-phantoms.py` writes its own row to metrics/phantoms.jsonl. Fail-open: no script,
    no text or a spawn error records nothing. True when the check was started."""
    script = os.path.join(root, ".agent-spec", "bin", "agent-spec-phantoms.py")
    if not text or "`" not in str(text) or not os.path.isfile(script) or os.environ.get("AGENT_SPEC_PHANTOMS") == "0":
        return False
    cmd = [sys.executable, script, "check", "--project", root, "--event-id", str(row.get("id") or "")]
    for key, flag in (("generation_id", "--generation-id"), ("conversation_id", "--conversation-id")):
        if row.get(key):
            cmd += [flag, str(row[key])]
    try:
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                start_new_session=True)
        proc.stdin.write(str(text)[:MAX_STDIN].encode("utf-8", "replace"))
        proc.stdin.close()
    except (OSError, ValueError):
        return False
    return True


def _read_json(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def _fact(root: str, where: str):
    """(type, digest-style line ≤ FACT_MAX bytes) from a fact file, or None if it is not active."""
    path = os.path.realpath(os.path.join(root, where))
    if not path.startswith(os.path.realpath(root) + os.sep):
        return None
    try:
        with open(path, encoding="utf-8") as fh:
            text = fh.read(8192)
    except OSError:
        return None
    meta, body = {}, text
    if text.startswith("---\n") and "\n---" in text[4:]:
        head, body = text[4:].split("\n---", 1)
        for line in head.splitlines():
            key, sep, val = line.partition(":")
            if sep:
                meta[key.strip()] = val.strip()
    if (meta.get("status") or "active") != "active" or not meta.get("subject"):
        return None
    lines = [ln.strip() for ln in body.splitlines() if ln.strip()]
    if not lines:
        return None
    line = "- [%s] %s: %s" % (meta.get("type") or "fact", meta["subject"], lines[0])
    apply = next((ln for ln in lines[1:] if ln.startswith("**How to apply:**")), None)
    if apply and len((line + " " + apply).encode("utf-8")) <= FACT_MAX:
        line += " " + apply
    raw = line.encode("utf-8")
    if len(raw) > FACT_MAX:
        cut = raw[:FACT_MAX - 3].decode("utf-8", "ignore")
        line = cut[:cut.rfind(" ")] if " " in cut[len(line.split(":")[0]):] else cut
        line = line.rstrip(" ,;:") + "…"
    return meta.get("type") or "fact", line


def _touched_path(root: str, data: dict):
    obj = _as_dict(data.get("tool_input")) or {}
    path = obj.get("file_path") or obj.get("path") or obj.get("target_file")
    if not isinstance(path, str) or not path:
        return None
    full = os.path.realpath(path if os.path.isabs(path) else os.path.join(root, path))
    base = os.path.realpath(root)
    if not full.startswith(base + os.sep):
        return None
    return os.path.relpath(full, base).replace(os.sep, "/")


def _digest_prefixes(metrics: str, conv: str) -> list:
    """The `- [type] subject:` prefixes sessionStart already put in this chat, so the same fact
    is never sent twice. Read once per chat, when its first-touch state is created."""
    out, needle = [], conv.encode()
    try:
        with open(os.path.join(metrics, "injections.jsonl"), "rb") as fh:
            for raw in fh:
                if needle not in raw:
                    continue
                try:
                    r = json.loads(raw)
                except ValueError:
                    continue
                if r.get("conversation_id") == conv:
                    out += [str(x).split(": ", 1)[0] + ":" for x in r.get("facts") or []]
    except OSError:
        pass
    return out


def first_touch(root: str, row: dict, data: dict):
    """H-074: on the first read or edit of a file in a chat, the one active fact linked to it
    (`memory/links.json` mentions/touched edges, LL-018), ≤ FACT_MAX bytes, once per file per
    chat. Records the injection in metrics/injections.jsonl (source "first-touch") so LL-007
    reinforcement and the request's Impact tab count it. Returns the context text or None."""
    if os.environ.get("AGENT_SPEC_FIRST_TOUCH") == "0" or row.get("event") != "postToolUse":
        return None
    conv = row.get("conversation_id")
    if row.get("tool_name") not in TOUCH_TOOLS or not conv or not isinstance(data, dict):
        return None
    rel = _touched_path(root, data)
    spec = os.path.join(root, ".agent-spec")
    links = _read_json(os.path.join(spec, "memory", "links.json")) if rel else None
    if not isinstance(links, dict):
        return None
    cands = [i for i in links.get("items") or [] if isinstance(i, dict) and i.get("kind") == "fact"
             and (i.get("status") or "active") == "active" and i.get("where")
             and any(isinstance(e, list) and len(e) == 2 and e[0] in TOUCH_EDGES and e[1] == rel
                     for e in i.get("edges") or [])]
    if not cands:
        return None
    metrics = os.path.join(spec, "metrics")
    state_path = os.path.join(metrics, "touched", re.sub(r"[^A-Za-z0-9_.-]", "_", str(conv))[:120] + ".json")
    state = _read_json(state_path)
    if not isinstance(state, dict):
        state = {"files": [], "sent": _digest_prefixes(metrics, str(conv))}
    if rel in state["files"]:
        return None
    state["files"].append(rel)
    pick = None
    for item in sorted(cands, key=lambda i: str(i.get("id") or ""), reverse=True):
        fact = _fact(root, item["where"])
        if fact and fact[1].split(": ", 1)[0] + ":" not in state["sent"]:
            if pick is None or TYPE_ORDER.get(fact[0], 9) < TYPE_ORDER.get(pick[0], 9):
                pick = fact
    if pick:
        state["sent"].append(pick[1].split(": ", 1)[0] + ":")
    os.makedirs(os.path.dirname(state_path), exist_ok=True)
    tmp = state_path + ".%d.tmp" % os.getpid()
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(state, fh)
    os.replace(tmp, state_path)
    if not pick:
        return None
    with open(os.path.join(metrics, "injections.jsonl"), "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"ts": row.get("ts"), "conversation_id": conv, "generation_id": row.get("generation_id"),
                             "source": "first-touch", "file": rel, "tool_name": row.get("tool_name"),
                             "facts": [pick[1]]}) + "\n")
    return "Remembered about %s:\n%s" % (rel, pick[1])


THREAD_EVENTS = frozenset({"beforeSubmitPrompt", "postToolUse", "postToolUseFailure", "afterFileEdit",
                           "afterAgentResponse", "stop"})


def _thread_module(root: str):
    """agent-spec-thread.py loaded by path: the project's installed copy, else the package
    checkout this hook runs from. None when absent or broken (the event row is still written)."""
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for path in (os.path.join(root, ".agent-spec", "bin", "agent-spec-thread.py"),
                 os.path.join(here, "bin", "agent-spec-thread.py")):
        if os.path.isfile(path):
            try:
                import importlib.util
                spec = importlib.util.spec_from_file_location("agent_spec_thread", path)
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                return mod
            except Exception:
                return None
    return None


def update_thread(root: str, row: dict, data, redact) -> None:
    """Fold this event into the chat's thread record (.agent-spec/sessions/<id>/thread.json): the
    first prompt verbatim, then what each turn tried and how it went. Every turn, not only at
    session end, so a chat that crashes still leaves its state. Fail-open, isolated from the rest
    of the hook; skipped with AGENT_SPEC_THREAD=0."""
    if row.get("event") not in THREAD_EVENTS or os.environ.get("AGENT_SPEC_THREAD") == "0":
        return
    if not isinstance(data, dict):
        return
    try:
        mod = _thread_module(root)
        if mod is None:
            return
        mod.apply_event(root, row, data, redact)
    except Exception:
        pass


def main() -> int:
    try:
        default_event = sys.argv[1].lstrip("-") if len(sys.argv) > 1 else ""
        raw = sys.stdin.read(MAX_STDIN)
        try:
            data = json.loads(raw) if raw.strip() else {}
        except ValueError:
            data = {}
        root = workspace_root(data)
        if not os.path.isdir(os.path.join(root, ".agent-spec")):
            return 0  # not a harnessed workspace: write nothing
        redact = _redact
        row = handle_event(raw, default_event, redact)
        if not row:
            return 0
        metrics = os.path.join(root, ".agent-spec", "metrics")
        os.makedirs(metrics, exist_ok=True)
        with open(os.path.join(metrics, "events.jsonl"), "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, separators=(",", ":")) + "\n")
        if row["event"] == "afterFileEdit" or row.get("tool_name") in GRAPH_CHANGING_TOOLS:
            # HA-002: the session-end hook rebuilds the graph on the next stop. An empty file;
            # opening it is the whole cost on the per-tool-call path.
            open(os.path.join(root, ".agent-spec", ".graph-dirty"), "a").close()
        seen = data  # what the readers below see; `data` stays the raw payload for _record
        if row["event"] == "afterAgentResponse" and isinstance(data, dict):
            if not data.get("text"):  # read the transcript once, for both readers below
                seen = dict(data, text=_transcript_reply(data.get("transcript_path")))
            check_reply(root, row, seen.get("text"))
        update_thread(root, row, seen, redact)
        context = first_touch(root, row, data) if row["event"] == "postToolUse" else None
        if context:
            sys.stdout.write(json.dumps({"additional_context": context}))
        if os.environ.get("AGENT_SPEC_HOOK_RECORD") and isinstance(data, dict):
            _record(metrics, row["event"], data, redact)
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
