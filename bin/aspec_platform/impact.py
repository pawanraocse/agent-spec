"""Per-request impact: what the harness changed in one request, against a plain Cursor chat.

Read-only and derived from the request's spans, the memory tables and Cursor's own context
breakdown. Every number carries its provenance:

- measured:  counted from hook rows (tool calls, read extents, guard blocks, injected facts).
- estimated: a counterfactual. A graph query is priced as the one whole-file read of the
  median indexed file it replaced; a ranged read as the rest of the file it did not read; a
  subagent as the tool output that stayed in its own context instead of the parent's.

Bytes become tokens at `BYTES_PER_TOKEN`, the same default the savings calculator uses.
"""
from __future__ import annotations

import json
import os
import re
import statistics
import threading

from . import common
from .traces import tool_category

BYTES_PER_TOKEN = 4.0
LARGE_OUTPUT_BYTES = 8000     # a tool result this big should have been capped (| head, -q)
HARNESS_PARTS = ("rules", "skills", "subagents")

_median_cache: dict = {}
_median_lock = threading.Lock()


def median_file_bytes(project) -> int | None:
    """Median size of the files in the project's dependency graph; None without a graph."""
    path = os.path.join(common.agent_spec_dir(project), "graph", "knowledge-graph.json")
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return None
    with _median_lock:
        hit = _median_cache.get(path)
        if hit and hit[0] == mtime:
            return hit[1]
    try:
        with open(path, encoding="utf-8") as fh:
            nodes = json.load(fh).get("nodes") or []
    except (OSError, ValueError):
        return None
    sizes = []
    for n in nodes:
        rel = n.get("path") if isinstance(n, dict) else None
        if not rel:
            continue
        try:
            sizes.append(os.path.getsize(os.path.join(project, rel)))
        except OSError:
            continue
    value = int(statistics.median(sizes)) if sizes else None
    with _median_lock:
        _median_cache[path] = (mtime, value)
    return value


def _int(v):
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None


def _file_bytes(project, attrs):
    known = _int(attrs.get("file_bytes"))
    if known is not None:
        return known
    target = attrs.get("target")
    if not target:
        return None
    path = target if os.path.isabs(str(target)) else os.path.join(project, str(target))
    try:
        return os.path.getsize(path)
    except OSError:
        return None


def _store_args(target):
    """The JSON arguments Cursor's local store records for a tool call, or {}."""
    if not isinstance(target, str) or not target.startswith("{"):
        return {}
    try:
        out = json.loads(target)
    except ValueError:
        return {}
    return out if isinstance(out, dict) else {}


def _category(span):
    if span.get("kind") in ("edit", "subagent"):
        return span["kind"]
    attrs = span.get("attributes") or {}
    if attrs.get("category"):
        return attrs["category"]
    return tool_category(attrs.get("tool_name") or span.get("name"), attrs.get("target"))[0]


def _subagent_of(spans):
    """span_id -> id of the subagent span it ran under (None for the parent context)."""
    by_id = {s["span_id"]: s for s in spans}
    out = {}
    for s in spans:
        cur, seen = s.get("parent_span_id"), set()
        owner = None
        while cur and cur in by_id and cur not in seen:
            seen.add(cur)
            if by_id[cur].get("kind") == "subagent":
                owner = cur
                break
            cur = by_id[cur].get("parent_span_id")
        out[s["span_id"]] = owner
    return out


def _tok(b):
    return int(round(b / BYTES_PER_TOKEN)) if b is not None else None


def tool_rows(project, spans):
    """One dict per tool span: category, where it ran, bytes it put into a context, bytes avoided.
    Cursor's local store keeps result text for shell and glob calls but not for file reads or
    ripgrep, so a store request's figures are a lower bound; ranged-read savings need the hooks'
    read_chars and stay 0 there."""
    median = median_file_bytes(project)
    owner = _subagent_of(spans)
    rows = []
    for s in spans:
        if s.get("kind") not in ("tool", "edit"):
            continue
        attrs = s.get("attributes") or {}
        cat = _category(s)
        out_b = _int(attrs.get("bytes_out"))
        row = {"span_id": s["span_id"], "name": s.get("name"), "category": cat, "target": attrs.get("target"),
               "in_subagent": owner.get(s["span_id"]) is not None, "status": s.get("status"),
               "bytes": out_b, "avoided": 0, "basis": None}
        if cat == "read":
            ranged = attrs.get("ranged") if isinstance(attrs.get("ranged"), bool) else None
            store_args = _store_args(attrs.get("target"))
            if store_args.get("targetFile"):
                # Cursor's store keeps the read's arguments: offset or limit means a ranged read.
                attrs = dict(attrs, target=store_args["targetFile"])
                row["target"] = store_args["targetFile"]
                if ranged is None:
                    ranged = "offset" in store_args or "limit" in store_args
            size = _file_bytes(project, attrs)
            chars = _int(attrs.get("read_chars"))
            # None = the source did not say (older hook rows): neither ranged nor whole.
            row.update(file_bytes=size, ranged=ranged is True, whole=ranged is False)
            row["bytes"] = chars if chars is not None else (size if ranged is False else None)
            if ranged and size is not None and chars is not None and size > chars:
                row["avoided"], row["basis"] = size - chars, "rest of the file left unread"
        elif cat == "graph" and median and out_b is not None:
            row["avoided"] = max(0, median - (out_b or 0))
            row["basis"] = "one median file read (%d B) replaced by the query answer" % median
        rows.append(row)
    return rows


def rule_checks(rows, spans):
    """The raw-code-full rules this request can be checked against, from its spans."""
    main = [r for r in rows if not r["in_subagent"]]
    first = lambda cat: next((i for i, r in enumerate(main) if r["category"] == cat), None)
    g, srch = first("graph"), first("search")
    whole = [r for r in main if r["category"] == "read" and r.get("whole")]
    big = [r for r in main if (r.get("bytes") or 0) > LARGE_OUTPUT_BYTES and r["category"] in ("shell", "search", "graph")]
    subs = [s for s in spans if s.get("kind") == "subagent"]
    if srch is None:
        graph_first = {"pass": None, "detail": "no search in the main context" + (
            "" if g is None else "; first graph query is call %d" % (g + 1))}
    elif g is None:
        graph_first = {"pass": False, "detail": "searched (call %d) without a graph query" % (srch + 1)}
    else:
        graph_first = {"pass": g <= srch, "detail": "first graph query is call %d, first search call %d" % (g + 1, srch + 1)}
    # "pass": None means the rule did not apply to this request; it is left out of the score.
    checks = [
        dict(rule="Query the graph before searching", **graph_first),
        {"rule": "No whole-file reads in the main context",
         "pass": not whole,
         "detail": "%d whole-file read%s" % (len(whole), "" if len(whole) == 1 else "s")},
        {"rule": "Broad sweeps run in a subagent",
         "pass": bool(subs) or sum(1 for r in main if r["category"] == "search") <= 10,
         "detail": "%d subagent%s, %d searches in the main context" % (
             len(subs), "" if len(subs) == 1 else "s", sum(1 for r in main if r["category"] == "search"))},
        {"rule": "Tool output capped",
         "pass": not big,
         "detail": "%d result%s over %d B" % (len(big), "" if len(big) == 1 else "s", LARGE_OUTPUT_BYTES)},
    ]
    return checks


DIGEST_LINE = re.compile(r"^- \[([\w-]+)\] (.+?): ")


def injection_row(project, session_id):
    """The sessionStart hook's latest injections.jsonl row for one conversation, or None.
    Read live, not from `fact_injections`: the server never re-ingests memory, and a request
    shown while its chat is open must still list what the digest injected."""
    if not session_id:
        return None
    path = os.path.join(common.agent_spec_dir(project), "metrics", "injections.jsonl")
    needle = session_id.encode()
    last = None
    try:
        with open(path, "rb") as fh:
            for line in fh:
                if needle not in line:
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if (isinstance(row, dict) and row.get("conversation_id") == session_id
                        and row.get("source") != "first-touch"):
                    last = row
    except OSError:
        return None
    return last


def touch_rows(project, request_id):
    """H-074: the first-touch fact injections of one request (injections.jsonl rows with
    source "first-touch" and this generation_id), oldest first."""
    if not request_id:
        return []
    path = os.path.join(common.agent_spec_dir(project), "metrics", "injections.jsonl")
    needle, out = request_id.encode(), []
    try:
        with open(path, "rb") as fh:
            for line in fh:
                if needle not in line:
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if (isinstance(row, dict) and row.get("source") == "first-touch"
                        and row.get("generation_id") == request_id):
                    out.append(row)
    except OSError:
        return []
    return out


def injected_facts(conn, lines):
    """Digest lines -> [{fact_id, type, subject}], matched to memory_facts when the database has
    them; a line no fact matches is still listed, parsed from the digest text itself."""
    known = {}
    if conn is not None:
        try:
            known = {r[0]: (r[1], r[2]) for r in conn.execute("SELECT fact_id, type, subject FROM memory_facts")}
        except Exception:
            known = {}
    from .ingest import match_facts
    out = []
    for line in lines or []:
        fid = (match_facts([line], known) or [None])[0]
        if fid:
            out.append({"fact_id": fid, "type": known[fid][0], "subject": known[fid][1]})
            continue
        m = DIGEST_LINE.match(str(line))
        if m:
            out.append({"fact_id": "digest:%d" % len(out), "type": m.group(1), "subject": m.group(2)})
    return sorted(out, key=lambda f: 0 if f["type"] == "constraint" else 1)


def _split_bucket(total: int, raw_aspec: int, raw_other: int) -> tuple[int, int, int]:
    """Allocate a Cursor-measured bucket across agent-spec, other workspace/installed items,
    and Cursor built-ins without exceeding Cursor's total."""
    aspec = min(total, max(0, raw_aspec))
    other = min(max(0, total - aspec), max(0, raw_other))
    cursor_builtin = max(0, total - aspec - other)
    return aspec, other, cursor_builtin


def _harness_breakdown(project: str, harness: dict, invoked_skills: list) -> dict | None:
    """Estimate how much of Cursor's rules/skills/subagents buckets come from agent-spec
    versus other workspace/installed items and Cursor built-ins (chars // 4 on disk)."""
    if not harness:
        return None
    parts = {}

    if isinstance(harness.get("rules"), int):
        total = harness["rules"]
        raw_aspec = raw_other = 0
        rules_dir = os.path.join(project, ".cursor", "rules")
        if os.path.isdir(rules_dir):
            try:
                for fn in sorted(os.listdir(rules_dir)):
                    fp = os.path.join(rules_dir, fn)
                    if not os.path.isfile(fp) or not fn.endswith(".mdc"):
                        continue
                    try:
                        with open(fp, encoding="utf-8", errors="replace") as fh:
                            txt = fh.read()
                    except OSError:
                        continue
                    if "alwaysApply: false" in txt and "alwaysApply: true" not in txt:
                        continue  # on-demand workflow rules aren't in the always-on prefix
                    tok = len(txt) // BYTES_PER_TOKEN
                    if fn.startswith("agent-spec"):
                        raw_aspec += tok
                    else:
                        raw_other += tok
            except OSError:
                pass
        agents_md = os.path.join(project, "AGENTS.md")
        if os.path.isfile(agents_md):
            try:
                raw_other += os.path.getsize(agents_md) // BYTES_PER_TOKEN
            except OSError:
                pass
        a_tok, o_tok, c_tok = _split_bucket(total, raw_aspec, raw_other)
        parts["rules"] = {"total": total, "agent_spec": a_tok, "other_workspace": o_tok, "cursor_builtin": c_tok}

    if isinstance(harness.get("skills"), int):
        total = harness["skills"]
        raw_aspec = raw_other = 0
        aspec_cnt = other_cnt = 0
        seen_skills = set()
        for root in (os.path.join(project, ".cursor", "skills"), os.path.expanduser("~/.cursor/skills")):
            if not os.path.isdir(root):
                continue
            try:
                for d in sorted(os.listdir(root)):
                    if d in seen_skills:
                        continue
                    md = os.path.join(root, d, "SKILL.md")
                    if not os.path.isfile(md):
                        continue
                    seen_skills.add(d)
                    try:
                        with open(md, encoding="utf-8", errors="replace") as fh:
                            txt = fh.read()
                    except OSError:
                        continue
                    fm = txt.split("---", 2)[1] if txt.startswith("---") and txt.count("---") >= 2 else ""
                    tok = len(fm) // BYTES_PER_TOKEN
                    if d.startswith("agent-spec"):
                        aspec_cnt += 1
                        raw_aspec += tok
                    else:
                        other_cnt += 1
                        raw_other += tok
            except OSError:
                pass
        invoked_aspec = 0
        for name in set(invoked_skills or []):
            for root in (os.path.join(project, "skills"), os.path.join(project, ".cursor", "skills"), os.path.expanduser("~/.cursor/skills")):
                md = os.path.join(root, name, "SKILL.md")
                if os.path.isfile(md):
                    try:
                        tok = os.path.getsize(md) // BYTES_PER_TOKEN
                    except OSError:
                        tok = 0
                    if name.startswith("agent-spec"):
                        raw_aspec += tok
                        invoked_aspec += tok
                    else:
                        raw_other += tok
                    break
        a_tok, o_tok, c_tok = _split_bucket(total, raw_aspec, raw_other)
        parts["skills"] = {
            "total": total, "agent_spec": a_tok, "other_installed": o_tok, "cursor_builtin": c_tok,
            "agent_spec_count": aspec_cnt, "other_count": other_cnt, "invoked_body": min(a_tok, invoked_aspec),
        }

    if isinstance(harness.get("subagents"), int):
        total = harness["subagents"]
        raw_aspec = raw_other = 0
        aspec_cnt = other_cnt = 0
        agents_dir = os.path.join(project, ".cursor", "agents")
        if os.path.isdir(agents_dir):
            try:
                for fn in sorted(os.listdir(agents_dir)):
                    fp = os.path.join(agents_dir, fn)
                    if not os.path.isfile(fp) or not fn.endswith(".md"):
                        continue
                    try:
                        tok = os.path.getsize(fp) // BYTES_PER_TOKEN
                    except OSError:
                        continue
                    if fn.startswith("agent-spec"):
                        aspec_cnt += 1
                        raw_aspec += tok
                    else:
                        other_cnt += 1
                        raw_other += tok
            except OSError:
                pass
        a_tok, o_tok, c_tok = _split_bucket(total, raw_aspec, raw_other)
        parts["subagents"] = {
            "total": total, "agent_spec": a_tok, "other_workspace": o_tok, "cursor_builtin": c_tok,
            "agent_spec_count": aspec_cnt, "other_count": other_cnt,
        }

    aspec_total = sum(v["agent_spec"] for v in parts.values())
    other_total = sum(v.get("other_workspace", 0) + v.get("other_installed", 0) for v in parts.values())
    cursor_total = sum(v["cursor_builtin"] for v in parts.values())
    return {
        "categories": parts,
        "agent_spec_total": aspec_total,
        "other_total": other_total,
        "cursor_total": cursor_total,
        "provenance": "estimated",
    }


def for_request(project, conn, trace, spans, context=None) -> dict:
    rows = tool_rows(project, spans)
    main = [r for r in rows if not r["in_subagent"]]
    sub = [r for r in rows if r["in_subagent"]]
    count = lambda rs, cat: sum(1 for r in rs if r["category"] == cat)
    ctx_bytes = sum(r["bytes"] or 0 for r in main)
    # H-077: the request's savings are the ledger's, priced by skill_savings.for_session over
    # this one request (kept-out tokens per lever do not depend on the rest of the chat).
    from . import skill_savings  # here, not at the top: skill_savings imports this module
    ledger_rows = skill_savings.for_session(project, conn, [trace], {trace.get("trace_id"): spans})["requests"]
    by_lever = ledger_rows[0]["by_lever"] if ledger_rows else {}
    avoided_tok = {k: int(by_lever.get(k) or 0) for k in skill_savings.LEVERS}
    breakdown = ((context or {}).get("budget") or {}).get("breakdown") or {}
    harness = {k: breakdown.get(k) for k in HARNESS_PARTS if isinstance(breakdown.get(k), int)}
    injection = injection_row(project, trace.get("session_id") or "")
    facts = injected_facts(conn, (injection or {}).get("facts"))
    touched = []
    for r in touch_rows(project, trace.get("trace_id") or ""):
        for f in injected_facts(conn, r.get("facts")):
            touched.append(dict(f, file=r.get("file"), tool_name=r.get("tool_name")))
    # Only the hooks record every tool-output size. Cursor's local store keeps result text for
    # shell and glob calls but not file reads or ripgrep, so a per-request figure would be a
    # false zero; the page says "not recorded" instead.
    sizes_recorded = trace.get("source") == "hook"
    rules = rule_checks(rows, spans)
    if not sizes_recorded:
        for r in rules:
            if r["rule"] == "Tool output capped":
                r.update({"pass": None, "detail": "output sizes not recorded for this request"})
    return {
        "sizes_recorded": sizes_recorded,
        "bytes_per_token": BYTES_PER_TOKEN,
        "median_file_bytes": median_file_bytes(project),
        "tools": {
            "graph": count(main, "graph"), "memory": count(main, "memory"), "search": count(main, "search"),
            "read_whole": sum(1 for r in main if r["category"] == "read" and r.get("whole")),
            "read_ranged": sum(1 for r in main if r["category"] == "read" and r.get("ranged")),
            "shell": count(main, "shell"), "edit": count(main, "edit"), "in_subagents": len(sub),
            "subagents": sum(1 for s in spans if s.get("kind") == "subagent"),
            "guard_blocks": sum(1 for s in spans if s.get("kind") == "guard"),
        },
        "tokens": {
            "context_in": _tok(ctx_bytes), "avoided": sum(avoided_tok.values()),
            "avoided_by": avoided_tok, "model": "savings-ledger",
            "plain_cursor": _tok(ctx_bytes) + sum(avoided_tok.values()),
            "provenance": "estimated",
        },
        "rules": rules,
        "memory": {"facts": facts, "touched": touched, "digest_bytes": _int((injection or {}).get("digest_bytes")),
                   "recorded": injection is not None, "provenance": "measured"},
        "harness": {"tokens": harness, "total": sum(harness.values()) if harness else None,
                    "breakdown": _harness_breakdown(project, harness, trace.get("skills") or []),
                    "provenance": "measured" if harness else None},
        "graph_queries": [{"name": r["name"], "target": r["target"], "bytes": r["bytes"], "avoided": r["avoided"]}
                          for r in main if r["category"] in ("graph", "memory")][:20],
        "whole_reads": [{"target": r["target"], "file_bytes": r.get("file_bytes")}
                        for r in main if r["category"] == "read" and r.get("whole")][:20],
    }
