"""Dashboard read models that combine traces with the measurements built on top of them.

traces.py is the lower layer: it reads events and the Cursor store into traces and
spans. signals, impact and skill_savings each read traces, so the views that show all of
them together live here, above every one of them, and traces imports none of them.
"""
from . import impact, signals, skill_savings
from . import traces as tr

SAVINGS_KEYS = ("kept_out", "resend_avoided", "net_kept_out", "net_resend_avoided",
                "skill_cost", "raw_code")


def _spans_by_trace(spans, wanted=None):
    by_trace = {}
    for s in spans:
        if wanted is None or s["trace_id"] in wanted:
            by_trace.setdefault(s["trace_id"], []).append(s)
    return by_trace


def list_conversations(project, conn, filters, limit=200, offset=0):
    loaded = tr.all_traces(project, conn)
    out = tr.list_conversations(project, conn, filters, limit, offset, loaded=loaded)
    if not out["conversations"]:
        return out
    traces, spans = loaded
    groups = tr.conversation_groups(traces, filters)
    by_trace = _spans_by_trace(spans)
    for row in out["conversations"]:
        sv = skill_savings.for_session(project, conn, groups[row["session_id"]], by_trace)
        row["savings"] = {k: sv[k] for k in SAVINGS_KEYS}
    return out


def request_detail(project, conn, trace_id):
    loaded = tr.all_traces(project, conn)
    detail = tr.request_detail(project, conn, trace_id, loaded=loaded)
    if detail is None:
        return None
    traces, spans = loaded
    trace, mine = detail["trace"], detail["spans"]
    session = [t for t in traces if t["session_id"] == trace["session_id"]]
    sids = {t["trace_id"] for t in session}
    detail["signals"] = signals.for_trace(trace, mine, session, [s for s in spans if s["trace_id"] in sids])
    try:
        detail["impact"] = impact.for_request(project, conn, trace, mine, detail["context"])
    except Exception as exc:  # the impact view is additive; never take the request page down with it
        detail["impact"] = {"error": str(exc)[:200]}
    try:
        detail["session_savings"] = skill_savings.for_session(project, conn, session, _spans_by_trace(spans, sids))
    except Exception as exc:  # additive, like impact
        detail["session_savings"] = {"error": str(exc)[:200]}
    return detail


def session_from_traces(project, conn, session_id):
    """A chat known only from hook traces (no `requests` rows yet, e.g. before the transcript is
    ingested): the story from its traces, so a ledger or Coach drill never lands on a 404."""
    traces, _ = tr.all_traces(project, conn)
    session = sorted((t for t in traces if t.get("session_id") == session_id), key=lambda t: t.get("start") or "")
    if not session:
        return None
    story = [{"request_id": t["trace_id"], "ordinal": i + 1, "prompt": (t.get("prompt") or "")[:400],
              "started": t.get("start"), "status": t.get("status"), "skills": list(t.get("skills") or []),
              "tools": [], "subagents": [], "workflow_id": None, "tokens_total": 0}
             for i, t in enumerate(session)]
    return {"session_id": session_id, "started": session[0].get("start"), "turns": len(story), "tokens": 0,
            "savings": {}, "story": story, "review": None, "flow": {"nodes": [], "edges": []}, "source": "hook"}


GALAXY_MAX_FILES = 400


def session_galaxy(project, conn, session_id):
    """H-080: what entered one chat's contexts, file by file, from the same tool rows the savings
    ledger prices. A file node is sized by the tokens it put in a context and tagged with how it
    got there (graph answer, ranged read, whole file, read inside a subagent); a `kept` node beside
    it is what the ledger counts as kept out (the unread rest of a ranged read, or a graph answer's
    avoided file read). Sizes are measured where the hook recorded them, estimated from the file
    size where it did not; a file with neither is `sized: False` (counted in `totals.unsized`),
    never a measured zero. None for an unknown chat."""
    traces, spans = tr.all_traces(project, conn)
    session = sorted((t for t in traces if t.get("session_id") == session_id), key=lambda t: t.get("start") or "")
    if not session:
        return None
    by_trace = _spans_by_trace(spans, {t["trace_id"] for t in session})
    nodes = {"chat": {"id": "chat", "kind": "chat", "label": "this chat"}}
    links, files = [], {}
    for i, t in enumerate(session):
        rid = "req:%s" % t["trace_id"]
        nodes[rid] = {"id": rid, "kind": "request", "label": "request #%d" % (i + 1), "trace_id": t["trace_id"]}
        links.append({"source": "chat", "target": rid})
        for r in impact.tool_rows(project, by_trace.get(t["trace_id"], [])):
            if r["category"] not in ("read", "graph"):
                continue
            how = ("subagent" if r["in_subagent"] else "graph" if r["category"] == "graph"
                   else "ranged" if r.get("ranged") else "whole" if r.get("whole") else "read")
            fid = ("graph: %s" % (r.get("target") or r.get("name")))[:160] if how == "graph" else str(r.get("target") or "")
            if not fid:
                continue
            size, prov = r.get("bytes"), "measured"
            if size is None and r.get("file_bytes") is not None:
                size, prov = r["file_bytes"], "estimated"
            sized = size is not None
            f = files.get(fid)
            if f is None:
                if len(files) >= GALAXY_MAX_FILES:
                    continue
                f = files[fid] = {"id": "file:" + fid, "kind": "file", "label": fid, "how": how, "tokens": 0,
                                  "kept_out": 0, "trace_id": t["trace_id"], "span_id": r["span_id"],
                                  "provenance": prov, "sized": False, "requests": []}
            f["sized"] = f["sized"] or sized
            f["tokens"] += impact._tok(size or 0)
            f["kept_out"] += impact._tok(r.get("avoided") or 0)
            if prov == "estimated":
                f["provenance"] = "estimated"
            if rid not in f["requests"]:
                f["requests"].append(rid)
                links.append({"source": rid, "target": f["id"]})
    for f in files.values():
        nodes[f["id"]] = f
        if f["kept_out"]:
            kid = "kept:" + f["label"]
            nodes[kid] = {"id": kid, "kind": "kept", "label": "%s (kept out)" % f["label"], "how": f["how"],
                          "tokens": f["kept_out"], "trace_id": f["trace_id"], "span_id": f["span_id"],
                          "provenance": "estimated"}
            links.append({"source": f["id"], "target": kid})
    return {"session_id": session_id, "nodes": list(nodes.values()), "links": links,
            "totals": {"files": len(files), "entered": sum(f["tokens"] for f in files.values()),
                       "kept_out": sum(f["kept_out"] for f in files.values()),
                       "unsized": sum(1 for f in files.values() if not f["sized"]),
                       "truncated": len(files) >= GALAXY_MAX_FILES},
            "provenance": "estimated" if any(f["provenance"] == "estimated" for f in files.values()) else "measured"}


def session_savings(project, conn, session_id):
    """One chat's savings, the same model the request page and the chat list use."""
    traces, spans = tr.all_traces(project, conn)
    session = [t for t in traces if t["session_id"] == session_id]
    if not session:
        return None
    sids = {t["trace_id"] for t in session}
    try:
        return skill_savings.for_session(project, conn, session, _spans_by_trace(spans, sids))
    except Exception as exc:  # additive: never take the chat page down with it
        return {"error": str(exc)[:200]}
