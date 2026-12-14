"""Tokens the raw-code skills saved, per chat and across chats: the numbers that make the
`/agent-spec-raw-code-full` rules visible on the dashboard.

Four levers, each priced from a request's own spans (bytes / 4 = tokens, labelled estimated):

  graph         a graphify query instead of reading files: one median indexed file per query
  ranged_reads  the unread rest of each file read in a range
  subagents     tool output that stayed in a subagent's throwaway context
  writes        a targeted Edit instead of re-generating the file: file size minus the edit

The first three come from `impact.tool_rows`, the per-request Impact tab's own model, so the
chat total always equals the sum of its requests' Impact cards. `writes` is new here.

The multiplier is what makes the skill matter: whatever enters the context is re-read on every
later model call in that chat. `resend_avoided` multiplies each saving by the number of model
calls after it in the same chat: the tool calls left in its own request, plus every later
tool call and request (each tool result triggers one more call, each request at least one).
That count is measured; the result is still an estimate and is labelled so.

The skill is not free: invoking it puts its SKILL.md into the context, where it is re-sent on
every later call as well. `skill_cost` prices each invocation the same way (file size / 4, times
the calls after it, which includes every tool call of the invoking request), and `net_*` is savings minus that cost, so a chat where the mode did not pay
for itself shows a negative net instead of hiding it.

A chat is in raw-code mode from the first request that invoked `/agent-spec-raw-code` or
`/agent-spec-raw-code-full` until one invoked `/agent-spec-verbose`, matching the skill's own
"persists until /agent-spec-verbose" contract.
"""
from __future__ import annotations

import os
from collections import defaultdict

from . import impact

BYTES_PER_TOKEN = 4
RAW_CODE = ("agent-spec-raw-code", "agent-spec-raw-code-full")
VERBOSE = "agent-spec-verbose"
MIN_COMPARE = 5
SKILL_DIRS = (os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "skills"),
              os.path.join(os.path.expanduser("~"), ".cursor", "skills"))


def skill_bytes(name: str) -> int:
    """Size of the skill body Cursor loads on invocation (package copy, then the installed one)."""
    for root in SKILL_DIRS:
        try:
            return os.path.getsize(os.path.join(root, name, "SKILL.md"))
        except OSError:
            continue
    return 0
LEVERS = ("graph", "ranged_reads", "subagents", "writes")
LEVER_LABEL = {
    "graph": "Graph queries instead of file reads",
    "ranged_reads": "Ranged reads instead of whole files",
    "subagents": "Sweeps kept in subagents",
    "writes": "Targeted edits instead of rewrites",
}


def _tok(b) -> int:
    return int((b or 0) / BYTES_PER_TOKEN)


def _edit_avoided(project: str, attrs: dict) -> int:
    """Bytes a full rewrite would have generated beyond the edit itself."""
    path = attrs.get("file_path") or ""
    if not path:
        return 0
    full = path if os.path.isabs(path) else os.path.join(project, path)
    try:
        size = os.path.getsize(full)
    except OSError:
        return 0
    changed = (attrs.get("chars_added") or 0) + (attrs.get("chars_removed") or 0)
    return max(0, size - changed) if changed else 0


def _mode_timeline(traces: list) -> list:
    """raw-code on/off for each request in chat order."""
    on, out = False, []
    for t in traces:
        skills = set(t.get("skills") or [])
        if skills & set(RAW_CODE):
            on = True
        if VERBOSE in skills:
            on = False
        out.append(on)
    return out


def _active_skills(traces: list) -> list:
    """The skills steering each request: a raw-code mode from its invocation until
    /agent-spec-verbose, any other skill only in the request that invoked it."""
    modes = set()
    out = []
    for t in traces:
        skills = set(t.get("skills") or [])
        if VERBOSE in skills:
            modes.clear()
        modes |= skills & set(RAW_CODE)
        out.append(sorted(modes | (skills - {VERBOSE})))
    return out


def for_session(project: str, conn, traces: list, spans_by_trace: dict) -> dict:
    """`traces` are one chat's requests; returns the chat's savings, per lever and per request."""
    traces = sorted(traces, key=lambda t: t.get("start") or "")
    modes = _mode_timeline(traces)
    # Every saving with its position in the chat, so later calls can be counted after it.
    events = []           # (request index, lever, bytes, calls left in that request after it)
    calls_per_request = []
    unsized = {"ranged_reads": 0, "writes": 0}
    models = defaultdict(set)  # subagent source -> the models its spans recorded (H-070)
    for i, t in enumerate(traces):
        spans = spans_by_trace.get(t["trace_id"], [])
        rows = impact.tool_rows(project, spans)
        main = [r for r in rows if not r["in_subagent"]]
        owner = impact._subagent_of(spans)
        # Only main-context tool calls are followed by a main-context model call; a subagent's
        # calls run in its own context, which never carries the parent's (or the skill body).
        calls_per_request.append(sum(1 for s in spans if s.get("kind") == "tool" and not owner.get(s["span_id"])))
        for j, r in enumerate(main):
            left = len(main) - j - 1
            if r["category"] == "graph" and r["avoided"]:
                events.append((i, "graph", r["avoided"], left, "graphify"))
            elif r["category"] == "read" and r["avoided"]:
                events.append((i, "ranged_reads", r["avoided"], left, "ranged_reads"))
            elif r["category"] == "read" and r["bytes"] is None:
                unsized["ranged_reads"] += 1
        start = {s["span_id"]: s.get("start") or "" for s in spans}
        kept_by_sub = defaultdict(int)
        names = {s["span_id"]: s.get("name") for s in spans if s.get("kind") == "subagent"}
        model_of = {s["span_id"]: (s.get("attributes") or {}).get("subagent_model")
                    for s in spans if s.get("kind") == "subagent"}
        for r in rows:
            if r["in_subagent"]:
                kept_by_sub[owner.get(r["span_id"])] += r["bytes"] or 0
        for sub, kept in kept_by_sub.items():
            if not kept:
                continue
            # What the subagent read would have stayed in the parent for every main call after it returned.
            done = next((s.get("end") or s.get("start") or "" for s in spans if s["span_id"] == sub), "")
            left = sum(1 for r in main if start.get(r["span_id"], "") > done) if done else 0
            events.append((i, "subagents", kept, left, "subagent:" + (names.get(sub) or "unnamed")))
            if model_of.get(sub):
                models["subagent:" + (names.get(sub) or "unnamed")].add(model_of[sub])
        ids = [r["span_id"] for r in main]
        for s in spans:
            if s.get("kind") == "edit":
                a = s.get("attributes") or {}
                if not (a.get("chars_added") or a.get("chars_removed")):
                    unsized["writes"] += 1
                b = _edit_avoided(project, a)
                if b:
                    pos = ids.index(s["span_id"]) if s["span_id"] in ids else len(ids) - 1
                    events.append((i, "writes", b, max(0, len(ids) - pos - 1), "targeted_edits"))

    later_calls = []      # model calls after request i ends
    for i in range(len(traces)):
        later_calls.append(sum(calls_per_request[i + 1:]) + (len(traces) - i - 1))
    by_lever = {k: 0 for k in LEVERS}
    resend = 0
    per_request = defaultdict(lambda: {k: 0 for k in LEVERS})
    by_source = defaultdict(lambda: {"kept_out": 0, "resend_avoided": 0, "calls": 0})
    by_skill = defaultdict(lambda: {"kept_out": 0, "resend_avoided": 0, "cost": 0, "cost_resend": 0, "requests": 0})
    active = _active_skills(traces)
    for i, lever, b, left, source in events:
        tok = _tok(b)
        by_lever[lever] += tok
        per_request[i][lever] += tok
        again = tok * (later_calls[i] + left)
        resend += again
        row = by_source[source]
        row["kept_out"] += tok
        row["resend_avoided"] += again
        row["calls"] += 1
        # A saving belongs to every skill that was steering the request it happened in.
        for name in active[i]:
            by_skill[name]["kept_out"] += tok
            by_skill[name]["resend_avoided"] += again
    for i, t in enumerate(traces):
        for name in active[i]:
            by_skill[name]["requests"] += 1
        for name in set(t.get("skills") or []):
            tok = _tok(skill_bytes(name))
            by_skill[name]["cost"] += tok
            by_skill[name]["cost_resend"] += tok * (later_calls[i] + calls_per_request[i])
    kept_out = sum(by_lever.values())
    cost = cost_resend = 0
    for i, t in enumerate(traces):
        for name in set(t.get("skills") or []) & set(RAW_CODE):
            tok = _tok(skill_bytes(name))
            cost += tok
            # Loaded before the request's first tool call, so every one of them re-sends it.
            cost_resend += tok * (later_calls[i] + calls_per_request[i])
    mode_on = [i for i, m in enumerate(modes) if m]
    kept_on = sum(sum(per_request[i].values()) for i in mode_on)
    active_skills = sorted({name for t in traces for name in (t.get("skills") or []) if name in RAW_CODE})
    return {
        "kept_out": kept_out,
        "resend_avoided": resend,
        "skill_cost": {"tokens": cost, "resend": cost_resend},
        "net_kept_out": kept_out - cost,
        "net_resend_avoided": resend - cost_resend,
        "later_calls": sum(calls_per_request) + len(traces),
        # Hooks record tool sizes; Cursor's own history does not, so a chat with no hook request
        # can price the skill but cannot measure what it saved.
        "sizes_recorded": any(t.get("source") == "hook" for t in traces),
        "by_lever": by_lever,
        "by_source": {k: dict(v, models=sorted(models.get(k, ()))) if k.startswith("subagent:") else dict(v)
                      for k, v in by_source.items()},
        "by_skill": {k: dict(v, net_resend_avoided=v["resend_avoided"] - v["cost_resend"]) for k, v in by_skill.items()},
        # Calls the lever could not price because the source kept no size (Cursor's store).
        "unsized": unsized,
        "raw_code": {"active": bool(mode_on), "since_request": (mode_on[0] + 1) if mode_on else None,
                     "requests_on": len(mode_on), "requests": len(traces), "kept_out_while_on": kept_on,
                     "skills": active_skills},
        "requests": [{"trace_id": t["trace_id"], "raw_code": modes[i], "kept_out": sum(per_request[i].values()),
                      "by_lever": dict(per_request[i]), "later_calls": later_calls[i], "tools": calls_per_request[i],
                      "comparable": t.get("source") == "hook" and t.get("origin") != "local" and calls_per_request[i] > 0}
                     for i, t in enumerate(traces)],
        "provenance": "estimated",
    }


def overview(project: str, conn, traces: list, spans: list, limit: int = 12) -> dict:
    """Every chat's savings, the raw-code vs plain comparison and the top chats."""
    by_trace = defaultdict(list)
    for s in spans:
        by_trace[s["trace_id"]].append(s)
    chats = defaultdict(list)
    for t in traces:
        # Same population as Today and Impact: scripted CLI probes and demo seeds are not usage.
        if t.get("origin") == "cli" or t.get("status") == "demo_seed":
            continue
        if t.get("session_id"):
            chats[t["session_id"]].append(t)
    rows, totals = [], {k: 0 for k in LEVERS}
    unsized = {"ranged_reads": 0, "writes": 0}
    resend = cost = cost_resend = 0
    # The skill's price belongs only to the chats that loaded it: always-on rules cost nothing extra.
    skill = {"chats": 0, "kept_out": 0, "resend_avoided": 0, "cost_resend": 0, "unmeasured": 0}
    groups = {"raw_code": {"requests": 0, "kept_out": 0}, "plain": {"requests": 0, "kept_out": 0}}
    for sid, ts in chats.items():
        sv = for_session(project, conn, ts, by_trace)
        for k in LEVERS:
            totals[k] += sv["by_lever"][k]
        for k in unsized:
            unsized[k] += sv["unsized"][k]
        resend += sv["resend_avoided"]
        cost += sv["skill_cost"]["tokens"]
        cost_resend += sv["skill_cost"]["resend"]
        if sv["skill_cost"]["tokens"] and not sv["sizes_recorded"]:
            skill["unmeasured"] += 1   # one-sided: cost known, savings not; left out of the payback
        elif sv["skill_cost"]["tokens"]:
            skill["chats"] += 1
            skill["kept_out"] += sv["kept_out"]
            skill["resend_avoided"] += sv["resend_avoided"]
            skill["cost_resend"] += sv["skill_cost"]["resend"]
        for r in sv["requests"]:
            # Like for like: Cursor requests recorded by hooks that made at least one tool call.
            if not r["comparable"]:
                continue
            g = groups["raw_code" if r["raw_code"] else "plain"]
            g["requests"] += 1
            g["kept_out"] += r["kept_out"]
        first = min(ts, key=lambda t: t.get("start") or "")
        rows.append({"session_id": sid, "name": first.get("session_name"), "prompt": (first.get("prompt") or "")[:120],
                     "start": first.get("start"), "requests": len(ts), "kept_out": sv["kept_out"],
                     "resend_avoided": sv["resend_avoided"], "net_resend_avoided": sv["net_resend_avoided"],
                     "raw_code": sv["raw_code"]["active"],
                     "latest_trace_id": max(ts, key=lambda t: t.get("start") or "")["trace_id"]})
    for g in groups.values():
        g["per_request"] = round(g["kept_out"] / g["requests"]) if g["requests"] else None
    on, off = groups["raw_code"]["per_request"], groups["plain"]["per_request"]
    rows.sort(key=lambda r: -r["kept_out"])
    return {
        "kept_out": sum(totals.values()), "resend_avoided": resend, "by_lever": totals, "unsized": unsized,
        "skill_cost": {"tokens": cost, "resend": cost_resend},
        "net_kept_out": sum(totals.values()) - cost, "net_resend_avoided": resend - cost_resend,
        "skill_chats": dict(skill, net=skill["resend_avoided"] - skill["cost_resend"]),
        "labels": LEVER_LABEL, "chats": len(rows),
        "chats_with_raw_code": sum(1 for r in rows if r["raw_code"]),
        # A ratio from a handful of requests is noise; below MIN_COMPARE per group the UI shows counts only.
        "compare": dict(groups, min_requests=MIN_COMPARE,
                        lift=round(on / off, 1) if on and off and min(groups["raw_code"]["requests"],
                                                                     groups["plain"]["requests"]) >= MIN_COMPARE else None),
        "top": [r for r in rows if r["kept_out"]][:limit],
        "provenance": "estimated",
    }


SOURCE_LABEL = {
    "graphify": "Graphify answers instead of file reads",
    "ranged_reads": "Ranged reads instead of whole files",
    "targeted_edits": "Targeted edits instead of rewrites",
}


def _source_label(source: str) -> str:
    if source.startswith("subagent:"):
        return "Subagent %s kept its tool output out of the chat" % source.split(":", 1)[1]
    return SOURCE_LABEL.get(source, source)


def ledger(project: str, conn, traces: list, spans: list, top: int = 5) -> dict:
    """One savings ledger across chats: every row is a source (graphify, ranged reads, targeted
    edits, each subagent) or a skill, with what it kept out, what that avoided re-sending, and
    the chats it mattered most in, so each total on the dashboard drills down to a chat.

    The per-source figures are the same events `for_session` prices, so the ledger total equals
    the Impact hero's `kept_out`. Skills carry their own cost (body size times the calls after
    each invocation) and a net; a skill's savings are the events in the requests it steered,
    so one event can count for two skills, and the skill rows do not sum to the total.
    The unrealised side comes from `savings.savings`: whole-file reads a graph answer could
    still have replaced."""
    from . import savings as potential_mod

    by_trace = defaultdict(list)
    for s in spans:
        by_trace[s["trace_id"]].append(s)
    chats = defaultdict(list)
    for t in traces:
        if t.get("origin") == "cli" or t.get("status") == "demo_seed":
            continue
        if t.get("session_id"):
            chats[t["session_id"]].append(t)
    sources, skills = {}, {}
    by_lever, unsized = {k: 0 for k in LEVERS}, {"ranged_reads": 0, "writes": 0}
    drill = defaultdict(list)
    for sid, ts in chats.items():
        sv = for_session(project, conn, ts, by_trace)
        for k in LEVERS:
            by_lever[k] += sv["by_lever"][k]
        for k in unsized:
            unsized[k] += sv["unsized"][k]
        first = min(ts, key=lambda t: t.get("start") or "")
        chat = {"session_id": sid, "name": first.get("session_name"),
                "prompt": (first.get("prompt") or "")[:120], "start": first.get("start")}
        for key, row in sv["by_source"].items():
            acc = sources.setdefault(key, {"kept_out": 0, "resend_avoided": 0, "calls": 0, "chats": 0})
            for k in ("kept_out", "resend_avoided", "calls"):
                acc[k] += row[k]
            if "models" in row:
                acc["models"] = sorted(set(acc.get("models", [])) | set(row["models"]))
            acc["chats"] += 1
            drill[key].append(dict(chat, kept_out=row["kept_out"], resend_avoided=row["resend_avoided"]))
        for name, row in sv["by_skill"].items():
            acc = skills.setdefault(name, {"kept_out": 0, "resend_avoided": 0, "cost": 0, "cost_resend": 0,
                                           "requests": 0, "chats": 0})
            for k in ("kept_out", "resend_avoided", "cost", "cost_resend", "requests"):
                acc[k] += row[k]
            acc["chats"] += 1
            drill["skill:" + name].append(dict(chat, kept_out=row["kept_out"],
                                               resend_avoided=row["resend_avoided"] - row["cost_resend"]))

    def top_chats(key):
        return sorted(drill[key], key=lambda c: -c["resend_avoided"])[:top]

    source_rows = sorted(({"id": k, "label": _source_label(k),
                           "kind": "subagent" if k.startswith("subagent:") else "lever",
                           **v, "top_chats": top_chats(k)} for k, v in sources.items()),
                         key=lambda r: -r["resend_avoided"])
    skill_rows = sorted(({"id": "skill:" + k, "skill": k, **v,
                          "net_resend_avoided": v["resend_avoided"] - v["cost_resend"],
                          "top_chats": top_chats("skill:" + k)} for k, v in skills.items()),
                        key=lambda r: -r["net_resend_avoided"])
    pot = potential_mod.savings(conn, potential_mod.parse_weights({})) if conn is not None else None
    return {
        "kept_out": sum(r["kept_out"] for r in source_rows),
        "resend_avoided": sum(r["resend_avoided"] for r in source_rows),
        "chats": len(chats),
        # H-077: Today's card reads these, so its figures are this ledger's by construction.
        "by_lever": by_lever, "unsized": unsized, "labels": LEVER_LABEL,
        "sources": source_rows,
        "skills": skill_rows,
        "potential": {"saved_tokens": pot["saved_tokens"], "whole_file_reads": pot["measured"]["whole_file_reads"],
                      "basis": pot["basis"], "provenance": "estimated"} if pot else None,
        "provenance": "estimated",
    }
