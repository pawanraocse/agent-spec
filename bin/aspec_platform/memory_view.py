"""Memory page: every remembered fact with its text and how often the digest injected it, plus
the controls to add, edit, forget and prune facts from the dashboard.

Reads the fact files directly, so a fact added from Cursor a minute ago is listed without an
ingest; the injection counts come from the database. Every change goes through
agent-spec-memory.py (the one writer of fact files), is re-ingested so the Impact and Learning
views agree, and leaves an audit row in metrics/proposals.jsonl beside the other decisions on
what the agent learns (P3-012).

Ids from the client are only matched against the listing, never joined into a path. Team facts
are synced wholesale by `merge-team`, so they are read-only here.

LL-013/LL-015: the listing also carries retired facts (superseded, archived, forgotten) for
history and Restore, each fact's measured evidence (hits from memory/fact-stats.json, injections
per week, linked files from memory/links.json), the consolidation state and its last runs, and the
footprint_history series. LL-014: `draft` asks llm.py to turn pasted text into a crux fact the
developer then saves; nothing is written until they do.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from datetime import date, datetime, timedelta

from . import common, ingest, proposals, redact

TYPES = ("decision", "constraint", "gotcha", "reference")
INDEX_LIMIT = 8000  # bytes; the same limit agent-spec-doctor.py checks (MEMORY_INDEX_LIMIT)
TEXT_MIN, TEXT_MAX = 10, 600  # agent-spec-memory.py add refuses anything outside this
SUBJECT_MAX = 80
PRUNE_LINE = re.compile(r"^(?:would archive|archived|would remove|removed) (\S+)\s+\[(\w+)\] (.*)$")


def _body(path: str) -> str:
    with open(path, encoding="utf-8", errors="replace") as fh:
        raw = fh.read()
    m = re.match(r"---\n.*?\n---\n(.*)", raw, re.S)
    return (m.group(1) if m else raw).strip()


WEEKS = 12  # injection sparkline length


def _files(project: str):
    """(scope, path, retired-as) for live, archived and forgotten local facts, then team facts."""
    spec = common.agent_spec_dir(project)
    for scope, directory, retired in (("local", os.path.join(spec, "memory", "facts"), None),
                                      ("local", os.path.join(spec, "memory", "archived"), "archived"),
                                      ("local", os.path.join(spec, "memory", "forgotten"), "forgotten"),
                                      ("team", os.path.join(spec, "team-facts"), None)):
        if os.path.isdir(directory):
            for path in ingest._fact_files(directory):
                yield scope, path, retired


def _read_json(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def _jsonl(path, last=None):
    rows = []
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict):
                    rows.append(row)
    except OSError:
        pass
    return rows[-last:] if last else rows


def _injections(conn) -> tuple:
    """({fact_id: total}, {fact_id: [count per week, oldest first, WEEKS long]})."""
    if conn is None:
        return {}, {}
    try:
        rows = conn.execute(
            "SELECT f.fact_id, substr(COALESCE(r.started, t.start, ''), 1, 10) AS day, COUNT(*) "
            "FROM fact_injections f LEFT JOIN requests r ON r.request_id = f.request_id "
            "LEFT JOIN traces t ON t.trace_id = f.request_id GROUP BY f.fact_id, day").fetchall()
    except Exception:  # noqa: BLE001 — an old or missing table just means no counts yet
        try:
            return {r[0]: r[1] for r in conn.execute(
                "SELECT fact_id, COUNT(*) FROM fact_injections GROUP BY fact_id")}, {}
        except Exception:  # noqa: BLE001
            return {}, {}
    totals, weeks = {}, {}
    this_week = date.today() - timedelta(days=date.today().weekday())
    for fid, day, n in rows:
        totals[fid] = totals.get(fid, 0) + n
        try:
            d = date.fromisoformat(day)
        except ValueError:
            continue
        back = (this_week - (d - timedelta(days=d.weekday()))).days // 7
        if 0 <= back < WEEKS:
            weeks.setdefault(fid, [0] * WEEKS)[WEEKS - 1 - back] += n
    return totals, weeks


def _linked_files(spec) -> dict:
    data = _read_json(os.path.join(spec, "memory", "links.json")) or {}
    out = {}
    for item in data.get("items") or []:
        if isinstance(item, dict) and item.get("kind") == "fact":
            out[item.get("id")] = sorted({e[1] for e in item.get("edges") or []
                                          if isinstance(e, list) and len(e) >= 2 and e[0] in ("mentions", "source")})[:12]
    return out


def facts(project: str, conn=None) -> list:
    spec = common.agent_spec_dir(project)
    counts, weekly = _injections(conn)
    stats = (_read_json(os.path.join(spec, "memory", "fact-stats.json")) or {}).get("facts") or {}
    links = _linked_files(spec)
    today = date.today().isoformat()
    out = []
    for scope, path, retired in _files(project):
        try:
            meta = ingest._frontmatter(path)
            body = _body(path)
        except OSError:
            continue
        fid = meta.get("id") or os.path.splitext(os.path.basename(path))[0]
        status = retired or meta.get("status") or "active"
        if status == "active" and meta.get("expires") and meta["expires"] < today:
            status = "expired"
        st = stats.get(fid) or {}
        out.append({"fact_id": fid, "type": meta.get("type", ""), "subject": meta.get("subject", ""),
                    "body": body, "scope": scope, "status": status,
                    "confidence": meta.get("confidence"), "created": meta.get("created", ""),
                    "updated": meta.get("updated") or meta.get("created") or "",
                    "expires": meta.get("expires"), "addresses": meta.get("addresses"),
                    "source": meta.get("source"), "provenance": meta.get("provenance"),
                    "supersedes": meta.get("supersedes"), "merges": meta.get("merges"),
                    "bytes": os.path.getsize(path), "path": os.path.relpath(path, project),
                    "injections_count": counts.get(fid, 0), "injections_weekly": weekly.get(fid) or [0] * WEEKS,
                    "hits": len(st.get("hits") or []), "last_hit": st.get("last_hit"),
                    "recurrence": st.get("verdict"), "files": links.get(fid, [])})
    out.sort(key=lambda f: f["created"], reverse=True)
    return out


_DUE_CACHE: dict = {}


def _due(project: str, mem: str) -> dict:
    """`consolidate --due`, re-asked only when one of its inputs changed: the listing is polled
    every 30 s and a subprocess per poll is the slowest part of the page."""
    key = []
    for name in ("facts", "staged-candidates.jsonl", ".consolidation-state.json", "consolidation-runs.jsonl"):
        try:
            key.append(os.stat(os.path.join(mem, name)).st_mtime_ns)
        except OSError:
            key.append(0)
    key.append(date.today().isoformat())  # day-based triggers move without a file changing
    hit = _DUE_CACHE.get(project)
    if hit and hit[0] == key:
        return hit[1]
    try:
        due = json.loads(_run(project, "consolidate", "--due"))
    except (ValueError, OSError, subprocess.SubprocessError):
        due = {}
    _DUE_CACHE[project] = (key, due)
    return due


def consolidation(project: str, conn=None) -> dict:
    """LL-015: the background consolidation's state, its last runs and what waits for it."""
    spec = common.agent_spec_dir(project)
    mem = os.path.join(spec, "memory")
    state = _read_json(os.path.join(mem, ".consolidation-state.json")) or {}
    due = _due(project, mem)
    staged = [r for r in _jsonl(os.path.join(mem, "staged-candidates.jsonl")) if r.get("status") == "pending"]
    rules = os.path.join(mem, "proposed-rules")
    proposed = os.path.join(mem, "proposed")
    footprint = []
    if conn is not None:
        try:
            footprint = [dict(zip(("ts", "snapshot_bytes", "active_facts", "db_bytes", "doc_chunks", "total_chunks"), r))
                         for r in conn.execute("SELECT ts, snapshot_bytes, active_facts, db_bytes, doc_chunks, "
                                               "total_chunks FROM footprint_history ORDER BY ts DESC LIMIT 90")][::-1]
        except Exception:  # noqa: BLE001 — a pre-v6 database has no footprint yet
            footprint = []
    return {"state": state, "due": bool(due.get("due")), "reason": due.get("reason") or "",
            "runs": _jsonl(os.path.join(mem, "consolidation-runs.jsonl"), last=5)[::-1],
            "pending": {"staged": len(staged), "repeated": sum(1 for r in staged if int(r.get("count") or 1) >= 2),
                        "rules": len([n for n in os.listdir(rules) if n.endswith(".json")]) if os.path.isdir(rules) else 0,
                        "facts": len([n for n in os.listdir(proposed) if n.endswith(".json")]) if os.path.isdir(proposed) else 0},
            "footprint": footprint, "provenance": "measured"}


def learned_week(project: str, days: int = 7) -> dict:
    """LL-016: what memory gained and lost in the last `days`, from the files that record it."""
    spec = common.agent_spec_dir(project)
    since = (date.today() - timedelta(days=days)).isoformat()
    listing = facts(project)
    added = [f for f in listing if f["scope"] == "local" and f["created"] >= since and f["provenance"] != "learn-consolidate"]
    merged = [a for r in _jsonl(os.path.join(spec, "memory", "consolidation-runs.jsonl"))
              if str(r.get("ts") or "")[:10] >= since for a in r.get("applied") or []]
    cutoff = (datetime.now() - timedelta(days=days)).timestamp()
    retired = []
    for f in listing:
        if f["status"] in ("archived", "forgotten"):
            try:
                if os.path.getmtime(os.path.join(project, f["path"])) >= cutoff:
                    retired.append(f)
            except OSError:
                continue
    reinforced = [f for f in listing if f["status"] == "active" and (f["last_hit"] or "") >= since]
    brief = lambda f: {"fact_id": f["fact_id"], "type": f["type"], "subject": f["subject"]}  # noqa: E731
    return {"days": days, "added": [brief(f) for f in added][:20],
            "merged": [{"fact_id": a.get("new_id"), "op": a.get("op"), "subject": a.get("subject"),
                        "replaced": a.get("replaced") or []} for a in merged][:20],
            "retired": [dict(brief(f), status=f["status"]) for f in retired][:20],
            "reinforced": [dict(brief(f), hits=f["hits"]) for f in reinforced][:20],
            "provenance": "measured"}


def overview(project: str, conn=None) -> dict:
    index = os.path.join(common.agent_spec_dir(project), "memory", "INDEX.md")
    listing = facts(project, conn)
    return {"facts": listing, "types": list(TYPES),
            "index": {"bytes": os.path.getsize(index) if os.path.isfile(index) else 0, "limit": INDEX_LIMIT},
            "active": sum(1 for f in listing if f["scope"] == "local" and f["status"] == "active"),
            "consolidation": consolidation(project, conn),
            "provenance": "measured"}


def _cli(project: str) -> str:
    path = proposals._bin(project, "agent-spec-memory.py")
    if not path:
        raise ValueError("agent-spec-memory.py is not installed in this project")
    return path


def _run(project: str, *argv) -> str:
    res = subprocess.run([sys.executable, _cli(project)] + list(argv), cwd=project, capture_output=True,
                         text=True, timeout=30)
    if res.returncode != 0:
        raise ValueError((res.stderr or res.stdout).strip()[:300] or "agent-spec-memory.py failed")
    return res.stdout


def _local(project: str, fact_id: str) -> dict:
    fact = next((f for f in facts(project) if f["fact_id"] == fact_id), None)
    if fact is None:
        raise ValueError("no fact %r" % fact_id)
    if fact["scope"] != "local":
        raise ValueError("team facts are synced by merge-team; change them at their source")
    return fact


def _fields(body: dict):
    kind = str(body.get("type") or "")
    subject = " ".join(str(body.get("subject") or "").split())
    text = _clean(body.get("text"))
    if kind not in TYPES:
        raise ValueError("type must be one of %s" % ", ".join(TYPES))
    if not 3 <= len(subject) <= SUBJECT_MAX:
        raise ValueError("subject must be 3-%d characters" % SUBJECT_MAX)
    if not TEXT_MIN <= len(text) <= TEXT_MAX:
        raise ValueError("a fact is one sentence of %d-%d characters" % (TEXT_MIN, TEXT_MAX))
    return kind, subject, text


def _clean(text) -> str:
    """Spaces collapsed inside each line; line breaks kept (crux format: rule, Why, How to apply)."""
    lines = [" ".join(l.split()) for l in str(text or "").strip().splitlines()]
    out = []
    for line in lines:
        if line or (out and out[-1]):
            out.append(line)
    return "\n".join(out).strip()


def _days(value) -> int:
    try:
        days = int(value)
    except (TypeError, ValueError):
        raise ValueError("older_than must be a whole number of days") from None
    if not 1 <= days <= 3650:
        raise ValueError("older_than must be 1-3650 days")
    return days


def change(project: str, body: dict) -> dict:
    """body.action: add {type, subject, text} | edit {id, type, subject, text} | forget {id} |
    prune {older_than, apply}. A prune without apply is a preview and changes nothing."""
    action = str(body.get("action") or "")
    if action == "add":
        kind, subject, text = _fields(body)
        out = _run(project, "add", "--type", kind, "--subject", subject, "--source", "dashboard", "--", text)
        target = subject
    elif action == "edit":
        old = _local(project, str(body.get("id") or ""))
        kind, subject, text = _fields(body)
        if (kind, subject, text) == (old["type"], old["subject"], _clean(old["body"])):
            raise ValueError("nothing changed")
        out = _run(project, "add", "--type", kind, "--subject", subject, "--source", "dashboard",
                   "--supersedes", old["fact_id"], "--", text)
        target = old["fact_id"]
    elif action == "forget":
        target = _local(project, str(body.get("id") or ""))["fact_id"]
        out = _run(project, "forget", target)
    elif action == "prune":
        days, apply = _days(body.get("older_than")), body.get("apply") is True
        out = _run(project, "prune", "--older-than", str(days), *([] if apply else ["--dry-run"]))
        doomed = [{"fact_id": m.group(1), "type": m.group(2), "subject": m.group(3)}
                  for m in (PRUNE_LINE.match(l.strip()) for l in out.splitlines()) if m]
        if not apply:
            return {"ok": True, "action": "prune", "preview": True, "older_than": days, "facts": doomed}
        target = "%d facts older than %d days" % (len(doomed), days)
    elif action == "restore":
        target = str(body.get("id") or "")
        if not any(f["fact_id"] == target and f["scope"] == "local" and f["status"] != "active"
                   for f in facts(project)):
            raise ValueError("no retired fact %r" % target)
        out = _run(project, "restore", target)
    elif action == "extend":
        target = _local(project, str(body.get("id") or ""))["fact_id"]
        days = 0 if body.get("days") in (0, "0") else _days(body.get("days") or 90)
        out = _run(project, "extend", target, "--days", str(days))
    elif action == "undo":
        target = str(body.get("id") or "")
        if not re.match(r"^[\w.-]{1,120}$", target):
            raise ValueError("id is not a fact id")
        out = _run(project, "consolidate", "--undo", target)
    elif action == "dismiss":
        target = "consolidation"
        out = _run(project, "consolidate", "--dismiss")
    elif action == "consolidate":
        # Detached like the sessionEnd job: a model run takes minutes, the request must not.
        subprocess.Popen([sys.executable, _cli(project), "consolidate", "--run", "--force", "--log"], cwd=project,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
        proposals.audit(project, {"kind": "memory", "id": "consolidation", "decision": action, "result": "started"})
        return {"ok": True, "action": action, "result": "consolidation started in the background"}
    elif action == "draft":
        return draft(body.get("text"))
    else:
        raise ValueError("action must be add, edit, forget, prune, restore, extend, undo, dismiss, consolidate or draft")
    result = next((l.strip() for l in out.splitlines() if l.strip()), "done")
    ingest.run(project, ["memory"])  # immediate read-back; background sync also ingests memory
    proposals.audit(project, {"kind": "memory", "id": target, "decision": action, "result": result})
    return {"ok": True, "action": action, "result": result}


DRAFT_SYSTEM = """You turn a developer's note into one memory fact for a coding agent's project memory.
Return ONLY a JSON object {"type": "...", "subject": "...", "text": "..."}.
type: constraint (makes work wrong if unknown), decision (a choice and its reason), gotcha (a trap
that already cost time) or reference (where an external thing lives).
subject: a short noun phrase, at most 60 characters.
text: the first line is the rule itself, what to do or avoid, readable on its own, at most 160
characters. Then optionally a line "**Why:** ..." and a line "**How to apply:** ...". At most 400
characters in all. Keep every negation and every file path or identifier the note names; invent
nothing the note does not say."""


def draft(text) -> dict:
    """LL-014: a drafted fact for the developer to edit and save; nothing is written here."""
    from . import llm  # the answer chain (cursor-agent ask mode, then local Ollama)
    note = redact.redact(_clean(text))
    if not 10 <= len(note) <= 2000:
        raise ValueError("paste 10-2000 characters to draft a fact from")
    try:
        res = llm.complete(DRAFT_SYSTEM, note, ollama_timeout=90.0)
    except llm.LLMError as exc:
        return {"ok": False, "action": "draft", "error": "no model answered: %s" % exc}
    raw = res.get("text") or ""
    m = re.search(r"\{.*\}", raw, re.S)
    try:
        data = json.loads(m.group(0)) if m else {}
    except ValueError:
        data = {}
    kind = data.get("type") if data.get("type") in TYPES else "gotcha"
    subject = " ".join(str(data.get("subject") or "").split())[:SUBJECT_MAX]
    body = _clean(data.get("text"))[:TEXT_MAX]
    if len(subject) < 3 or len(body) < TEXT_MIN:
        return {"ok": False, "action": "draft", "error": "the model's answer was not a fact; write it by hand"}
    return {"ok": True, "action": "draft", "draft": {"type": kind, "subject": subject, "text": body},
            "model": res.get("model"), "fallback_from": res.get("fallback_from")}
