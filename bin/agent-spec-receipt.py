#!/usr/bin/env python3
"""agent-spec-receipt.py — one JSON receipt per Cursor session (T-050).

Answers "what did this session cost, and did the harness do its job?" from data already
on disk: the session transcript, the pipeline STATE.json and the digest the session was
given. Nothing is uploaded and no transcript text is stored — only counts, sizes and the
paths of whole-file reads.

  agent-spec-receipt.py                       # latest session of this workspace
  agent-spec-receipt.py --session <id>        # a specific conversation id
  agent-spec-receipt.py --transcript <path>   # explicit transcript (Cursor hook payload)
  agent-spec-receipt.py --stdout              # print, do not write
  agent-spec-receipt.py --daily               # also upsert a row in metrics/daily.jsonl

Writes .agent-spec/metrics/receipts/<session_id>.json. Stdlib only. Fail-open: every
public function returns None or an empty value rather than raising, so a hook that calls
it can never break a session.
"""
import argparse
import datetime
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import time

SCHEMA = 1
READ_CAP = 20000
READ_TOOLS = ("Read", "read_file", "ReadFile")
RANGE_KEYS = ("limit", "offset", "start_line", "end_line", "line_start", "line_end", "lines",
              "range", "view_range", "startline", "endline", "line_range")
GRAPH_RE = re.compile(
    r"graphify-cli(?:\.py)?\s+(?:query|search|stats|cycles|module|flow|services|endpoints|layers|context)\b")
DIGEST_RE = re.compile(r"<agent-spec-digest\b[^>]*>(.*?)</agent-spec-digest>", re.S)
HERE = os.path.dirname(os.path.abspath(__file__))


def load_tokens():
    """The sibling agent-spec-tokens.py as a module, or None."""
    path = os.path.join(HERE, "agent-spec-tokens.py")
    try:
        spec = importlib.util.spec_from_file_location("agent_spec_tokens", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    except Exception:
        return None


def metrics_dir(project):
    return os.path.join(project, ".agent-spec", "metrics")


def is_ranged(args):
    if not isinstance(args, dict):
        return False
    for k, v in args.items():
        if str(k).lower() in RANGE_KEYS and v not in (None, "", False):
            return True
        if isinstance(v, dict) and is_ranged(v):
            return True
    return False


def scan_transcript(path, project):
    """One pass: graph-query count, whole-file reads, and the digest the session received."""
    graph = 0
    whole = []
    digest = None
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if digest is None and "<agent-spec-digest" in line:
                    m = DIGEST_RE.search(_flatten(entry))
                    if m:
                        digest = m.group(1)
                content = (entry.get("message") or {}).get("content")
                if not isinstance(content, list):
                    continue
                for block in content:
                    if not isinstance(block, dict) or block.get("type") != "tool_use":
                        continue
                    name = block.get("name", "")
                    args = block.get("input") or {}
                    if not isinstance(args, dict):
                        continue
                    if GRAPH_RE.search(str(args.get("command", ""))):
                        graph += 1
                    if name in READ_TOOLS and not is_ranged(args):
                        target = args.get("path") or args.get("file_path") or args.get("target_file") or ""
                        full = target if os.path.isabs(target) else os.path.join(project, target)
                        try:
                            size = os.path.getsize(full)
                        except OSError:
                            continue
                        if size >= READ_CAP:
                            whole.append({"path": os.path.relpath(full, project)
                                          if full.startswith(project + os.sep) else full,
                                          "bytes": size})
    except OSError:
        pass
    return graph, whole, digest


def _flatten(obj):
    if isinstance(obj, str):
        return obj
    if isinstance(obj, dict):
        return "\n".join(_flatten(v) for v in obj.values())
    if isinstance(obj, list):
        return "\n".join(_flatten(v) for v in obj)
    return ""


def facts_in_digest(digest):
    """Number of remembered-fact lines the digest carried; None when no digest was seen."""
    if digest is None:
        return None
    lines = digest.splitlines()
    if "remembered:" not in lines:
        return 0
    count = 0
    for line in lines[lines.index("remembered:") + 1:]:
        if not line.startswith("- "):
            break  # the fact list ends at the first non-bullet line (guidance follows it)
        if not line.startswith("- ("):  # "- (N more facts …)" is a pointer, not a fact
            count += 1
    return count


def gates(project):
    script = os.path.join(project, ".agent-spec", "bin", "agent-spec-gate.py")
    if not os.path.isfile(script):
        script = os.path.join(HERE, "agent-spec-gate.py")
    try:
        res = subprocess.run([sys.executable, script, "status", "--json"], cwd=project,
                             capture_output=True, text=True, timeout=3)
        data = json.loads(res.stdout)
    except Exception:
        return None
    return {"gate": data.get("gate"), "gate_name": data.get("gate_name"),
            "feature": data.get("feature"), "next_command": data.get("next_command"),
            "artifacts_present": sum(1 for a in data.get("artifacts") or []
                                     if a.get("status") != "MISSING")}


def find_transcript(tokens, project, session=None, explicit=None):
    if explicit and os.path.isfile(explicit):
        return explicit
    if tokens is None:
        return None
    found = tokens.cursor_transcripts(project)
    if session and session != "latest":
        for p in found:
            if os.path.basename(p) == session + ".jsonl":
                return p
        return None
    return found[0] if found else None


def build_receipt(project, session=None, transcript=None):
    """The receipt dict, or None when no transcript can be found."""
    tokens = load_tokens()
    path = find_transcript(tokens, project, session, transcript)
    if not path or tokens is None:
        return None
    try:
        usage = tokens.read_usage(path)
    except Exception:
        return None
    sid = os.path.basename(path)[:-len(".jsonl")]
    graph, whole, digest = scan_transcript(path, project)
    totals = usage["totals"]
    calls = dict(usage["tool_calls"])
    return {
        "schema": SCHEMA,
        "session_id": sid,
        "ts": datetime.datetime.now().replace(microsecond=0).isoformat(),
        "project": os.path.basename(os.path.abspath(project)),
        "turns": usage["turns"],
        "prompts": usage.get("prompts", 0),
        "tokens": {
            "input": totals.get("input_tokens", 0),
            "output": totals.get("output_tokens", 0),
            "cache_read": totals.get("cache_read_input_tokens", 0),
            "cache_write": totals.get("cache_creation_input_tokens", 0),
            "estimated": bool(usage["estimated"]),
        },
        "tool_calls": calls,
        "tool_calls_total": sum(calls.values()),
        "graph_queries": graph,
        "whole_file_reads": {"count": len(whole), "files": whole[:10]},
        "gates": gates(project),
        "facts_injected": facts_in_digest(digest),
    }


def write_receipt(project, receipt):
    """Write receipts/<session_id>.json atomically; returns the path or None."""
    try:
        out_dir = os.path.join(metrics_dir(project), "receipts")
        os.makedirs(out_dir, exist_ok=True)
        path = os.path.join(out_dir, receipt["session_id"] + ".json")
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(receipt, fh, indent=2)
            fh.write("\n")
        os.replace(tmp, path)
        return path
    except OSError:
        return None


def daily_row(receipt):
    t = receipt["tokens"]
    return {
        "date": receipt["ts"][:10],
        "session_id": receipt["session_id"],
        "turns": receipt["turns"],
        "tokens_total": t["input"] + t["output"] + t["cache_read"] + t["cache_write"],
        "tokens_output": t["output"],
        "estimated": t["estimated"],
        "tool_calls": receipt["tool_calls_total"],
        "graph_queries": receipt["graph_queries"],
        "whole_file_reads": receipt["whole_file_reads"]["count"],
        "gate": (receipt.get("gates") or {}).get("gate"),
    }


def upsert_daily(project, receipt):
    """Append the session's row to metrics/daily.jsonl, replacing an earlier row for the
    same session (the stop hook fires every turn, so the row is rewritten, not duplicated)."""
    try:
        os.makedirs(metrics_dir(project), exist_ok=True)
        path = os.path.join(metrics_dir(project), "daily.jsonl")
        row = daily_row(receipt)
        kept = []
        try:
            with open(path, encoding="utf-8") as fh:
                for line in fh:
                    try:
                        if json.loads(line).get("session_id") == row["session_id"]:
                            continue
                    except ValueError:
                        continue
                    kept.append(line.rstrip("\n"))
        except OSError:
            pass
        kept.append(json.dumps(row))
        fd, tmp = tempfile.mkstemp(dir=metrics_dir(project), prefix=".daily.", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write("\n".join(kept) + "\n")
            os.replace(tmp, path)
        except OSError:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        return path
    except OSError:
        return None


QUERY_RE = re.compile(r"<user_query>\s*(.*?)\s*</user_query>", re.S)
CORRECTION_RE = re.compile(r"^(no|nope|wrong|not|don'?t|stop|actually|instead|undo|revert)\b", re.I)
# The same thing said in a full sentence, looked for in the first two sentences of the message.
PUSHBACK_RE = re.compile(
    r"\b(that(?:'s| is|s)? (?:not|wrong|incorrect)|this is (?:wrong|incorrect|not (?:right|correct|what))"
    r"|not what i (?:asked|meant|want\w*|said)|i (?:already )?(?:said|told you|asked you|meant|did ?n[o']?t ask)"
    r"|you (?:did ?n[o']?t|missed|forgot|broke|removed|deleted|ignored|skipped|misunderstood|should ?n[o']?t have|should have)"
    r"|why (?:did|are|have) you|still (?:fail\w*|broken|wrong|not working|the same|does ?n[o']?t)|put (?:it|that) back)\b", re.I)
# Openers that start with a correction word and correct nothing.
NOT_CORRECTION_RE = re.compile(
    r"^(?:no (?:problem|worries|rush|issues?|thanks)|not (?:sure|bad|urgent|yet)|don'?t worry|actually,? (?:that|this|it)(?:'s| is)? "
    r"(?:good|fine|great|right|ok)|stop (?:the |all )?(?:server|process|container|service)|instead of\b.*\?$)", re.I)


def is_correction(body):
    """Whether a user message corrects the previous answer. Short openers ("no, use X") or a
    sentence that says so ("you removed the export", "still fails")."""
    body = " ".join(body.replace("\u2019", "'").split())
    if not body or body.startswith("/") or NOT_CORRECTION_RE.match(body):
        return False
    return bool(CORRECTION_RE.match(body) or PUSHBACK_RE.search(" ".join(re.split(r"(?<=[.!?])\s+", body)[:2])[:240]))


def scan_prompts(path, return_snippets=False):
    """(task, corrections) or (task, corrections, snippets): the first `<user_query>` text,
    the count of user turns opening with a correction word, and optional snippets."""
    task, corrections, snippets = None, 0, []
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if entry.get("role") != "user":
                    continue
                content = (entry.get("message") or {}).get("content")
                text = content if isinstance(content, str) else "\n".join(
                    b.get("text", "") for b in content or [] if isinstance(b, dict) and b.get("type") == "text")
                m = QUERY_RE.search(text)
                if task is None:
                    if m:
                        task = m.group(1)
                    continue
                body = (m.group(1) if m else text).strip()
                if is_correction(body):
                    corrections += 1
                    clean = " ".join(body.split())[:140]
                    if clean and len(snippets) < 3:
                        snippets.append(clean)
    except OSError:
        pass
    if return_snippets:
        return task, corrections, snippets
    return task, corrections


STAGED_CAP = 15  # pending rows kept; repeats outrank one-offs, then the newest
MISSING_RE = re.compile(r"no such file|not found|does not exist|cannot access|ENOENT", re.I)
NOT_FRICTION_RE = re.compile(r"^\s*no matches\b", re.I)  # a search that found nothing is an answer


def _read_staged(path):
    rows = []
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict):
                    rows.append(row)
    except OSError:
        pass
    return rows


def _staged_locked(fn):
    """Run fn(project, ...) holding the staged-candidates lock that aspec_memory's writers take
    (memory/staged-candidates.jsonl.lock, see with_staged_lock in aspec_memory/common.py)."""
    def locked(project, *args, **kwargs):
        path = os.path.join(project, ".agent-spec", "memory", "staged-candidates.jsonl.lock")
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            lock = open(path, "a+")
        except OSError:
            return fn(project, *args, **kwargs)
        with lock:
            try:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX)
            except (ImportError, OSError):
                pass
            return fn(project, *args, **kwargs)
    locked.__name__, locked.__doc__ = fn.__name__, fn.__doc__
    return locked


def _write_staged(path, rows):
    """At most STAGED_CAP pending rows (what the user said first, then friction seen in the most
    sessions, then the most recently seen: rows are in last-seen order) and the newest STAGED_CAP reviewed ones. Atomic."""
    pending = [(i, r) for i, r in enumerate(rows) if r.get("status") == "pending"]
    keep = {i for i, r in sorted(pending, key=lambda ir: (not ir[1].get("key"), int(ir[1].get("count") or 1), ir[0]),
                                  reverse=True)[:STAGED_CAP]}
    keep |= set([i for i, r in enumerate(rows) if r.get("status") != "pending"][-STAGED_CAP:])
    out = [r for i, r in enumerate(rows) if i in keep]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".staged.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write("".join(json.dumps(r, sort_keys=True) + "\n" for r in out))
        os.replace(tmp, path)
    except OSError:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _signature(text, project):
    """An error message with the run-specific parts taken out: the project root, digits."""
    first = " ".join(str(text or "").replace(project.rstrip(os.sep) + os.sep, "").split())
    return re.sub(r"\d+", "#", first)[:100]


def _where_now(project, rel):
    """The tracked files with the same name as a missing path, nearest folder match first."""
    try:
        res = subprocess.run(["git", "-C", project, "ls-files", "-z", "--cached", "--others", "--exclude-standard",
                              "--", ":(glob)**/" + os.path.basename(rel)], capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.SubprocessError, ValueError):
        return []
    if res.returncode != 0:
        return []
    want = set(rel.split("/")[:-1])
    found = [p for p in res.stdout.split("\0") if p and os.path.exists(os.path.join(project, p))]
    return sorted(found, key=lambda p: (-len(want & set(p.split("/")[:-1])), p))


def friction(project, receipt):
    """[(key, kind, addresses, candidate)] for one session, measured from metrics/events.jsonl and
    the receipt: the same tool failing the same way twice or more, a file a tool asked for that
    still does not exist, a file at least READ_CAP bytes read without a range."""
    sid = receipt.get("session_id")
    root = os.path.realpath(project)
    failures, out, seen = {}, [], set()
    for row in _read_staged(os.path.join(project, ".agent-spec", "metrics", "events.jsonl")):
        if row.get("conversation_id") != sid or row.get("event") != "postToolUseFailure":
            continue
        err, target = str(row.get("error_message") or ""), str(row.get("target") or "")
        if NOT_FRICTION_RE.match(err) or row.get("failure_type") == "permission_denied":
            continue
        if MISSING_RE.search(err) and target.startswith("file_path="):
            real = os.path.realpath(target[len("file_path="):])
            if real.startswith(root + os.sep) and not os.path.exists(real):
                rel = os.path.relpath(real, root)
                if "missing:" + rel not in seen:
                    seen.add("missing:" + rel)
                    # A fact must say where to look instead: "config.py does not exist" helps nobody.
                    now = _where_now(root, rel)
                    if now:  # else a guessed name: all 7 repeated rows in this repo were
                        out.append(("missing:" + rel, "missing_path", None, "`%s` does not exist; %s" % (
                            rel, "the file is `%s`" % now[0] if len(now) == 1 else
                            "files with that name: " + ", ".join("`%s`" % p for p in now[:3]))))
                continue
        tool = str(row.get("tool_name") or "tool")
        key = "retry:%s:%s" % (tool, _signature(err, project))
        failures.setdefault(key, [tool, _signature(err, project), _signature(target, project)[:80], 0])[3] += 1
    for key, (tool, sig, target, n) in failures.items():
        if n >= 2:
            out.append((key, "failed_tool_retry", "failed_tool_retry",
                        "`%s` failed %d times in one session with the same error: %s (%s)" % (tool, n, sig, target)))
    for f in (receipt.get("whole_file_reads") or {}).get("files") or []:
        path = str(f.get("path") or "")
        if path and not os.path.isabs(path) and "whole:" + path not in seen:
            seen.add("whole:" + path)
            out.append(("whole:" + path, "whole_file_read", "whole_file_read",
                        "`%s` (%s bytes) was read whole; read it with a range or a graph query"
                        % (path, f.get("bytes"))))
    return out


@_staged_locked
def stage_friction(project, receipt):
    """LL-008: stage this session's friction in memory/staged-candidates.jsonl, one pending row
    per signature across sessions (`count` = sessions that hit it). Idempotent per session, since
    the stop hook fires every turn. Returns the number of signatures this session hit."""
    sid = receipt.get("session_id")
    if not sid:
        return 0
    found = friction(project, receipt)
    if not found:
        return 0
    path = os.path.join(project, ".agent-spec", "memory", "staged-candidates.jsonl")
    rows = _read_staged(path)
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    for key, kind, addresses, text in found:
        hit = next((r for r in rows if r.get("key") == key and r.get("status") == "pending"), None)
        if hit is None:
            rows.append({"key": key, "kind": kind, "addresses": addresses, "candidate": text[:300],
                         "count": 1, "sessions": [sid], "session_id": sid, "first_ts": now, "ts": now,
                         "status": "pending"})
        elif sid not in hit.get("sessions", []):
            rows.remove(hit)
            hit["sessions"] = (hit.get("sessions", []) + [sid])[-10:]
            hit["count"] = int(hit.get("count") or 1) + 1
            hit["ts"], hit["candidate"] = now, text[:300]
            rows.append(hit)  # last-seen order: the cap drops the stalest first
    try:
        _write_staged(path, rows)
    except OSError:
        return 0
    return len(found)


@_staged_locked
def stage_candidates(project, session_id, task, snippets):
    """Stage candidate learnings in .agent-spec/memory/staged-candidates.jsonl for zero-touch distillation."""
    if not snippets or not session_id:
        return None
    try:
        mem_dir = os.path.join(project, ".agent-spec", "memory")
        os.makedirs(mem_dir, exist_ok=True)
        path = os.path.join(mem_dir, "staged-candidates.jsonl")
        kept = []
        try:
            with open(path, encoding="utf-8") as fh:
                for line in fh:
                    try:
                        row = json.loads(line)
                        if row.get("session_id") == session_id and not row.get("key"):
                            continue  # this session's corrections are re-staged below
                        if row.get("status") == "pending":
                            kept.append(line.rstrip("\n"))
                    except ValueError:
                        pass
        except OSError:
            pass
        now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        for s in snippets:
            kept.append(json.dumps({
                "session_id": session_id,
                "ts": now,
                "task": (task or "")[:100],
                "candidate": s,
                "status": "pending"
            }, sort_keys=True))
        _write_staged(path, [json.loads(k) for k in kept])
        return path
    except OSError:
        return None


def is_trivial(receipt):
    """One prompt and no tool call: a question answered from the digest, nothing to learn from."""
    return int(receipt.get("prompts") or 0) <= 1 and int(receipt.get("tool_calls_total") or 0) == 0


def build_experience(project, receipt, session=None, transcript=None):
    """The experience-store line (L-001) for a receipt. The task text is redacted and capped at 200
    characters; without the redactor it is dropped rather than stored raw. None for a trivial
    session (LL-008): one prompt and no tool call has nothing to learn from."""
    if is_trivial(receipt):
        return None
    try:  # loaded by path, like load_tokens: the core never imports the platform package (DEC-03)
        spec = importlib.util.spec_from_file_location(
            "aspec_redact", os.path.join(HERE, "aspec_platform", "redact.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        redact = mod.redact
    except Exception:
        redact = None
    path = find_transcript(load_tokens(), project, session, transcript)
    task, corrections, snippets = scan_prompts(path, return_snippets=True) if path else (None, 0, [])
    if snippets and receipt.get("session_id") and redact:
        redacted_snippets = [redact(s)[:140] for s in snippets]
        stage_candidates(project, receipt["session_id"], redact(task) if task else "", redacted_snippets)
    t = receipt["tokens"]
    return {"schema": 1, "exp_id": "session:" + receipt["session_id"], "kind": "session", "ts": receipt["ts"],
            "task": redact(" ".join(task.split()))[:200] if (task and redact) else "",
            "status": "success", "tokens": {"input": t["input"], "output": t["output"], "cache_read": t["cache_read"]},
            "gates": (receipt.get("gates") or {}).get("gate"), "retries": 0, "corrections": corrections,
            "facts_injected": receipt.get("facts_injected"), "run_id": None}


EDIT_TOOLS = ("Write", "Edit", "StrReplace", "MultiEdit", "search_replace", "edit_file", "write")


def _redactor():
    try:  # loaded by path: the core never imports the platform package (DEC-03)
        spec = importlib.util.spec_from_file_location("aspec_redact", os.path.join(HERE, "aspec_platform", "redact.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod.redact
    except Exception:
        return None


def error_signature(message):
    """The first line of an error with digits folded, so "exit 1" and "exit 2", or two line
    numbers, are the same failure."""
    first = next((ln.strip() for ln in str(message or "").splitlines() if ln.strip()), "")
    return re.sub(r"\d+", "N", first)[:120]


def fail_fix_experiences(project, session_id):
    """H-075 (extends LL-008): one experience line per failed tool call that a later call with the
    same tool and target in the same chat got through. Lines carry the request's prompt as the
    task, what failed, what worked and the files edited in between, redacted. `exp_id` hashes the
    target and the error signature, so the same failure fixed again replaces its line."""
    import hashlib
    path = os.path.join(project, ".agent-spec", "metrics", "events.jsonl")
    redact = _redactor()
    if not session_id or redact is None or not os.path.isfile(path):
        return []  # no redactor: nothing is stored rather than stored raw
    needle, rows = session_id.encode(), []
    with open(path, "rb") as fh:
        for raw in fh:
            if needle in raw:
                try:
                    r = json.loads(raw)
                except ValueError:
                    continue
                if isinstance(r, dict) and r.get("conversation_id") == session_id:
                    rows.append(r)
    prompts, pending, out = {}, {}, {}
    root = os.path.realpath(project)

    def rel(p):
        full = os.path.realpath(p) if os.path.isabs(p) else os.path.realpath(os.path.join(root, p))
        return os.path.relpath(full, root) if full.startswith(root + os.sep) else None

    for r in rows:
        ev, key = r.get("event"), (r.get("tool_name"), r.get("target"))
        if ev == "beforeSubmitPrompt":
            prompts[r.get("generation_id")] = r.get("prompt") or ""
            continue
        edited = None
        if ev == "afterFileEdit" and r.get("file_path"):
            edited = rel(str(r["file_path"]))
        elif ev == "postToolUse" and r.get("tool_name") in EDIT_TOOLS and str(r.get("target") or "").startswith("file_path="):
            edited = rel(str(r["target"])[len("file_path="):])
        if edited:
            for fail in pending.values():
                if edited not in fail["files"]:
                    fail["files"].append(edited)
        if ev == "postToolUseFailure" and key[1]:
            fail = pending.setdefault(key, {"row": r, "files": [], "attempts": 0})
            fail["attempts"] += 1
        elif ev == "postToolUse" and key in pending:
            fail = pending.pop(key)
            sig = error_signature(fail["row"].get("error_message"))
            target = str(key[1])
            exp_id = "fix:" + hashlib.sha1(("%s|%s" % (target, sig)).encode()).hexdigest()[:12]
            task = prompts.get(fail["row"].get("generation_id")) or prompts.get(r.get("generation_id")) or ""
            out[exp_id] = {
                "schema": 1, "exp_id": exp_id, "kind": "fail-fix", "ts": str(r.get("ts") or "")[:19],
                "session_id": session_id, "task": redact(" ".join(task.split()))[:200], "status": "success",
                "failed": {"tool": key[0], "target": redact(target)[:200], "error": redact(sig)},
                "worked": {"tool": r.get("tool_name"), "target": redact(target)[:200]},
                "files": sorted(set(fail["files"]))[:10], "retries": fail["attempts"], "corrections": 0,
                "tokens": {}, "gates": None, "run_id": None}
    return list(out.values())


def upsert_experience(project, line):
    """Replace this session's line in `.agent-spec/experience.jsonl` (the stop hook fires every turn)."""
    try:
        path = os.path.join(project, ".agent-spec", "experience.jsonl")
        kept = []
        try:
            with open(path, encoding="utf-8") as fh:
                for raw in fh:
                    try:
                        if json.loads(raw).get("exp_id") == line["exp_id"]:
                            continue
                    except ValueError:
                        pass
                    if raw.strip():
                        kept.append(raw.rstrip("\n"))
        except OSError:
            pass
        kept.append(json.dumps(line, sort_keys=True))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".exp.", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write("\n".join(kept) + "\n")
            os.replace(tmp, path)
        except OSError:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        return path
    except OSError:
        return None


def main(argv=None):
    ap = argparse.ArgumentParser(description="Write a per-session receipt")
    ap.add_argument("--session", help="conversation id, or 'latest' (default)")
    ap.add_argument("--transcript", help="explicit transcript path")
    ap.add_argument("--project", default=os.getcwd(), help="workspace root (default: cwd)")
    ap.add_argument("--stdout", action="store_true", help="print instead of writing")
    ap.add_argument("--daily", action="store_true", help="also upsert metrics/daily.jsonl")
    ap.add_argument("--experience", action="store_true", help="also upsert this session's experience.jsonl line")
    args = ap.parse_args(argv)

    receipt = build_receipt(args.project, args.session, args.transcript)
    if receipt is None:
        sys.stderr.write("no Cursor transcript found for %s\n" % args.project)
        return 1
    if args.stdout:
        print(json.dumps(receipt, indent=2))
        return 0
    path = write_receipt(args.project, receipt)
    if args.daily:
        upsert_daily(args.project, receipt)
    if args.experience:
        line = build_experience(args.project, receipt, args.session, args.transcript)
        if line:
            upsert_experience(args.project, line)
        stage_friction(args.project, receipt)
    print(path or "could not write receipt")
    return 0 if path else 1


if __name__ == "__main__":
    sys.exit(main())
