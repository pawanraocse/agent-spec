"""Interactive Context Explorer & per-turn token breakdown read model. Stdlib only.

Unifies Cursor's local `promptTokenBreakdown` + `promptContextUsageTree` (schemaVersion 2)
with bounded JSONL transcript parsing, ordered `bubbleId` rows, and SQLite `requests`/`steps`.
Reuses `context_budget` math and `retrieval`/`ollama` helpers so Coach, RequestView, and
Context Explorer stay consistent and null-DB safe.
"""
from __future__ import annotations

import json
import os
import re
from collections import Counter

from . import context_budget, cursor_sessions, ingest, llm, ollama, redact, retrieval, traces

CONVERSATION_ID = re.compile(r"^[\w.:-]{1,160}$")
NODE_CAP_DEFAULT = 1200
MAX_NODES_HARD = 2000
MAX_PREVIEW_CHARS = 220
TRANSCRIPT_MAX_BYTES = 16 * 1024 * 1024

RULE_BLOAT_TOKENS = 2000
RESULT_BLOAT_TOKENS = 8000
READ_BLOAT_TOKENS = 4000
TURN_BLOAT_TOKENS = 20000

CATEGORY_DEFS = (
    ("system_prompt", "System prompt", True,
     "Cursor's core system instructions sent on every chat."),
    ("tools", "Tool definitions", True,
     "Schemas describing built-in IDE tools available to the agent."),
    ("rules", "Rules", True,
     "Standing instructions loaded from .cursor/rules and team/user config on every turn."),
    ("skills", "Skills", True,
     "Reusable workflow/domain prompts registered in workspace or user skill directories."),
    ("mcp", "MCP & dynamic tools", True,
     "Connected MCP servers and dynamic tool descriptors."),
    ("subagents", "Subagent definitions", True,
     "Agent/subagent personas exposed to task delegation."),
    ("summarized_conversation", "Summarized conversation", False,
     "Compacted history retained after Cursor summarized earlier turns."),
    ("conversation", "Conversation", False,
     "Your prompts, assistant replies, tool arguments, and tool outputs accumulated across turns."),
)


def _clean_text(text: str, limit: int = MAX_PREVIEW_CHARS) -> str:
    collapsed = re.sub(r"\s+", " ", redact.redact(str(text or ""))).strip()
    return collapsed if len(collapsed) <= limit else collapsed[: limit - 1] + "…"


def _find_transcript_path(project: str, session_id: str, db_path: str | None = None) -> str | None:
    if not session_id or not CONVERSATION_ID.match(session_id):
        return None
    roots = [os.path.realpath(os.path.join(os.path.expanduser("~"), ".cursor"))]
    roots += [os.path.realpath(d) for d in ingest.cursor_projects_dirs()]
    override = os.environ.get("AGENT_SPEC_TRANSCRIPT_ROOT")
    if override:
        roots.append(os.path.realpath(override))

    def _allowed(candidate: str) -> str | None:
        if not candidate or not candidate.endswith(".jsonl"):
            return None
        real = os.path.realpath(candidate)
        if not any(real.startswith(r + os.sep) for r in roots):
            return None
        return real if os.path.isfile(real) else None

    if db_path:
        hit = _allowed(db_path)
        if hit:
            return hit

    for troot in ingest.transcript_roots(project):
        for cand in (
            os.path.join(troot, session_id, session_id + ".jsonl"),
            os.path.join(troot, session_id + ".jsonl"),
        ):
            hit = _allowed(cand)
            if hit:
                return hit
    return None


def _make_turn(
    turn_num: int,
    *,
    preview: str = "",
    label: str | None = None,
    prompt_tokens: int = 0,
    chars: int = 0,
    assistant_tokens: int = 0,
    tool_call_tokens: int = 0,
    tool_result_tokens: int = 0,
    children: list[dict] | None = None,
) -> dict:
    """Construct a normalized Conversation turn tree node across all fallbacks."""
    total_tok = prompt_tokens + assistant_tokens + tool_call_tokens + tool_result_tokens
    return {
        "id": f"turn:{turn_num}",
        "turn": turn_num,
        "kind": "turn",
        "label": label or ("Before first user message" if turn_num == 0 else f"Turn {turn_num}"),
        "preview": preview,
        "tokens": total_tok,
        "chars": chars,
        "prompt_tokens": prompt_tokens,
        "assistant_tokens": assistant_tokens,
        "tool_call_tokens": tool_call_tokens,
        "tool_result_tokens": tool_result_tokens,
        "children": list(children or []),
    }


def _parse_jsonl_turns(path: str) -> list[dict]:
    """Extract ordered Conversation turns and paired tool calls/results from a Cursor JSONL transcript."""
    turns: list[dict] = []
    pre_turn_items: list[dict] = []
    cur: dict | None = None
    pending_tools: dict[str, dict] = {}
    turn_num = 0

    def _start_turn(prompt_text: str, tok: int, ch: int) -> dict:
        nonlocal turn_num
        turn_num += 1
        t = _make_turn(
            turn_num,
            preview=_clean_text(prompt_text, 160),
            prompt_tokens=tok,
            chars=ch,
            children=[{
                "id": f"turn:{turn_num}:prompt",
                "kind": "user_message",
                "label": _clean_text(prompt_text, 120) or "User Prompt",
                "tokens": tok,
                "chars": ch,
                "bloat": [],
            }],
        )
        turns.append(t)
        return t

    try:
        with open(path, "rb") as fh:
            raw = fh.read(TRANSCRIPT_MAX_BYTES)
    except OSError:
        return []

    for idx, line in enumerate(raw.decode("utf-8", "replace").splitlines()):
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if not isinstance(entry, dict):
            continue
        role = entry.get("role")
        msg = entry.get("message") or {}
        content = msg.get("content")
        blocks = content if isinstance(content, list) else ([{"type": "text", "text": str(content)}] if content else [])

        text_parts = []
        tool_uses = []
        tool_results = []
        for b in blocks:
            if not isinstance(b, dict):
                continue
            btype = b.get("type")
            if btype == "text" and b.get("text"):
                text_parts.append(str(b["text"]))
            elif btype == "tool_use":
                tool_uses.append(b)
            elif btype == "tool_result":
                tool_results.append(b)

        joined_text = "\n".join(text_parts).strip()
        # Clean Cursor wrapper tags (<user_query>...</user_query>, <timestamp>)
        uq = re.search(r"<user_query>\s*(.*?)\s*</user_query>", joined_text, flags=re.S)
        if uq:
            joined_text = uq.group(1).strip()
        else:
            joined_text = re.sub(r"<timestamp>.*?</timestamp>", "", joined_text, flags=re.S).strip()

        if role == "user" and joined_text and not tool_results:
            tok = len(joined_text) // 4
            cur = _start_turn(joined_text, tok, len(joined_text))
            continue

        if cur is None and (joined_text or tool_uses or tool_results):
            # System/preamble before Turn 1
            ch = len(joined_text)
            pre_turn_items.append({
                "id": f"pre:{idx}",
                "kind": "system_message",
                "label": _clean_text(joined_text, 120) or "Pre-turn message",
                "tokens": ch // 4,
                "chars": ch,
                "bloat": [],
            })
            continue

        if cur is None:
            continue

        if role == "assistant" and joined_text:
            ch = len(joined_text)
            tok = ch // 4
            cur["assistant_tokens"] += tok
            cur["tokens"] += tok
            cur["chars"] += ch
            cur["children"].append({
                "id": f"turn:{cur['turn']}:asst:{idx}",
                "kind": "assistant_message",
                "label": _clean_text(joined_text, 100) or "Agent Message",
                "tokens": tok,
                "chars": ch,
                "bloat": [],
            })

        for tu in tool_uses:
            tname = str(tu.get("name") or "Tool")[:64]
            tid = str(tu.get("id") or f"{idx}:{len(pending_tools)}")
            inp_raw = json.dumps(tu.get("input") or {}, ensure_ascii=False)
            ch = len(inp_raw)
            tok = ch // 4
            pair = {
                "id": f"turn:{cur['turn']}:tool:{tid}",
                "kind": "tool_call_pair",
                "label": f"{tname} Tool",
                "tool_name": tname,
                "tokens": tok,
                "chars": ch,
                "bloat": [],
                "children": [{
                    "id": f"turn:{cur['turn']}:tool:{tid}:call",
                    "kind": "tool_call",
                    "label": f"Call: {_clean_text(inp_raw, 90)}" if inp_raw != "{}" else "Call",
                    "tokens": tok,
                    "chars": ch,
                    "bloat": [],
                }],
            }
            cur["tool_call_tokens"] += tok
            cur["tokens"] += tok
            cur["chars"] += ch
            cur["children"].append(pair)
            pending_tools[tid] = (pair, cur)

        for tr in tool_results:
            tc_raw = tr.get("content")
            if isinstance(tc_raw, list):
                res_text = "".join(str(p.get("text") or "") for p in tc_raw if isinstance(p, dict))
            else:
                res_text = str(tc_raw or "")
            ch = len(res_text)
            tok = ch // 4
            tid = str(tr.get("tool_use_id") or f"orphan:{idx}")
            pair_info = pending_tools.get(tid)
            target_turn = pair_info[1] if pair_info else cur
            res_node = {
                "id": f"turn:{target_turn['turn']}:res:{tid}",
                "kind": "tool_result",
                "label": f"Result: {_clean_text(res_text, 80)}" if res_text.strip() else "Result",
                "tokens": tok,
                "chars": ch,
                "bloat": _item_bloat("tool_result", pair_info[0].get("tool_name", "") if pair_info else "", tok),
            }
            target_turn["tool_result_tokens"] += tok
            target_turn["tokens"] += tok
            target_turn["chars"] += ch
            if pair_info:
                pair = pair_info[0]
                pair["tokens"] += tok
                pair["chars"] += ch
                pair["children"].append(res_node)
                pair["bloat"] = _item_bloat("tool_call_pair", pair.get("tool_name", ""), pair["tokens"])
            else:
                target_turn["children"].append(res_node)

    if pre_turn_items:
        turns.insert(
            0,
            _make_turn(
                0,
                chars=sum(i["chars"] for i in pre_turn_items),
                assistant_tokens=sum(i["tokens"] for i in pre_turn_items),
                children=pre_turn_items,
            ),
        )
    return turns


def _bubbles_to_turns(bubbles: list[dict]) -> list[dict]:
    """Synthesize Turn 1..N hierarchy from ordered Cursor bubbleId entries."""
    turns: list[dict] = []
    cur: dict | None = None
    turn_num = 0
    for idx, b in enumerate(bubbles):
        btype = b.get("type")
        txt = b.get("text") or ""
        tchars = b.get("text_chars") or len(txt)
        tool = b.get("tool")
        if btype == 1:
            turn_num += 1
            tok = tchars // 4
            cur = _make_turn(
                turn_num,
                preview=_clean_text(txt, 160),
                prompt_tokens=tok,
                chars=tchars,
                children=[{
                    "id": f"turn:{turn_num}:prompt",
                    "kind": "user_message",
                    "label": _clean_text(txt, 120) or "User Prompt",
                    "tokens": tok,
                    "chars": tchars,
                    "bloat": [],
                }],
            )
            turns.append(cur)
        else:
            if cur is None:
                turn_num = 0
                cur = _make_turn(0)
                turns.append(cur)
            if tchars > 0:
                tok = tchars // 4
                cur["assistant_tokens"] += tok
                cur["tokens"] += tok
                cur["chars"] += tchars
                cur["children"].append({
                    "id": f"turn:{cur['turn']}:asst:{idx}",
                    "kind": "assistant_message",
                    "label": _clean_text(txt, 100) or "Agent Message",
                    "tokens": tok,
                    "chars": tchars,
                    "bloat": [],
                })
            if isinstance(tool, dict):
                tname = tool.get("name") or "Tool"
                p_bytes = tool.get("params_bytes") or 0
                r_bytes = tool.get("result_bytes") or 0
                p_tok, r_tok = p_bytes // 4, r_bytes // 4
                pair_tok = p_tok + r_tok
                cur["tool_call_tokens"] += p_tok
                cur["tool_result_tokens"] += r_tok
                cur["tokens"] += pair_tok
                cur["chars"] += p_bytes + r_bytes
                cur["children"].append({
                    "id": f"turn:{cur['turn']}:btool:{idx}",
                    "kind": "tool_call_pair",
                    "label": f"{tname} Tool",
                    "tool_name": tname,
                    "tokens": pair_tok,
                    "chars": p_bytes + r_bytes,
                    "bloat": _item_bloat("tool_call_pair", tname, pair_tok),
                    "children": [
                        {"id": f"turn:{cur['turn']}:btool:{idx}:call", "kind": "tool_call",
                         "label": f"Call: {_clean_text(tool.get('params') or '', 80)}" if tool.get("params") else "Call",
                         "tokens": p_tok, "chars": p_bytes, "bloat": []},
                        {"id": f"turn:{cur['turn']}:btool:{idx}:res", "kind": "tool_result",
                         "label": f"Result: {_clean_text(tool.get('result_preview') or '', 80)}" if tool.get("result_preview") else "Result",
                         "tokens": r_tok, "chars": r_bytes,
                         "bloat": _item_bloat("tool_result", tname, r_tok)},
                    ],
                })
    return turns


def _db_rows_to_turns(reqs: list[dict], steps_by_req: dict[str, list[dict]]) -> list[dict]:
    """Last-resort Turn breakdown from ingested DB `requests` + `steps`."""
    turns: list[dict] = []
    for idx, r in enumerate(reqs, 1):
        rid = r["request_id"]
        ptxt = r.get("prompt_redacted") or ""
        p_tok = len(ptxt) // 4
        steps = steps_by_req.get(rid) or []
        children = [{
            "id": f"turn:{idx}:prompt",
            "kind": "user_message",
            "label": _clean_text(ptxt, 120) or "User Prompt",
            "tokens": p_tok,
            "chars": len(ptxt),
            "bloat": [],
        }]
        tc_tok = tr_tok = asst_tok = 0
        for s_idx, s in enumerate(steps):
            skind = s.get("kind")
            if skind == "response":
                txt = s.get("response_text") or ""
                rtok = int(s.get("tokens_output") or (len(txt) // 4))
                asst_tok += rtok
                children.append({
                    "id": f"turn:{idx}:resp:{s_idx}",
                    "kind": "assistant_message",
                    "label": _clean_text(txt, 100) or "Agent Message",
                    "tokens": rtok,
                    "chars": s.get("bytes_in") or len(txt) or rtok * 4,
                    "bloat": [],
                })
            elif skind in ("tool", "subagent", "skill", "edit"):
                in_b = s.get("bytes_in") or 0
                pt = int(s.get("tokens_input") or 0)
                rt = int(s.get("tokens_output") or 0)
                if pt == 0 and rt == 0 and in_b > 0:
                    rt = in_b // 4
                tc_tok += pt
                tr_tok += rt
                bloat = _item_bloat("tool_call_pair", s.get("name") or "", pt + rt)
                if s.get("whole_file") and "whole_file_read" not in bloat:
                    bloat.append("whole_file_read")
                children.append({
                    "id": f"turn:{idx}:step:{s_idx}",
                    "kind": "tool_call_pair" if skind in ("tool", "edit") else skind,
                    "label": f"{s.get('name') or 'step'}",
                    "tool_name": s.get("name") or "",
                    "tokens": pt + rt,
                    "chars": in_b or (pt + rt) * 4,
                    "bloat": bloat,
                    "children": [],
                })
        turns.append(
            _make_turn(
                idx,
                preview=_clean_text(ptxt, 160),
                prompt_tokens=p_tok,
                chars=len(ptxt) + (asst_tok + tc_tok + tr_tok) * 4,
                assistant_tokens=asst_tok,
                tool_call_tokens=tc_tok,
                tool_result_tokens=tr_tok,
                children=children,
            )
        )
    return turns


def _item_bloat(kind: str, label: str, tokens: int) -> list[str]:
    flags = []
    if kind == "rule" and tokens >= RULE_BLOAT_TOKENS:
        flags.append("heavy_rule")
    elif kind in ("tool_result", "tool_call_pair"):
        if tokens >= RESULT_BLOAT_TOKENS:
            flags.append("heavy_tool_result")
        if tokens >= READ_BLOAT_TOKENS and re.search(r"\bRead\b", label or "", re.I):
            flags.append("whole_file_read")
    return flags


def _subgroup_label(cat_id: str, label: str) -> str:
    low = (label or "").lower()
    if cat_id == "rules":
        if "/.cursor/rules/" in low or ".mdc" in low and ("/users/" not in low or "/workspace/" in low or "/development/" in low):
            if "/.cursor/rules/" in low and "/users/" in low and "/development/" not in low and "/prototype/" not in low:
                return "User Rules"
            return "Project Rules"
        return "Team / Other Rules"
    if cat_id == "skills":
        return "Workspace Skills" if "/.cursor/skills/" in low and "/.cursor/skills-cursor/" not in low else "Built-in / User Skills"
    if cat_id == "mcp":
        if low.startswith("plugin-"):
            return "Plugin MCPs"
        if "cursor" in low:
            return "Cursor MCPs"
        return "User / Other MCPs"
    return "Items"


def _build_fixed_children(cat_id: str, nodes: list[dict]) -> list[dict]:
    items = []
    for n in nodes:
        tok = int(n.get("estimatedTokens") or 0)
        ch = int(n.get("characterCount") or tok * 4)
        kind = str(n.get("kind") or "item")
        raw_lbl = str(n.get("label") or n.get("id") or "item")
        preview = _clean_text(n.get("inlineContent") or "", 180)
        items.append({
            "id": str(n.get("id") or raw_lbl),
            "kind": kind,
            "label": _clean_text(raw_lbl, 160),
            "preview": preview,
            "tokens": tok,
            "chars": ch,
            "bloat": _item_bloat(kind, raw_lbl, tok),
            "children": [],
        })
    items.sort(key=lambda x: (-x["tokens"], x["label"]))

    if cat_id in ("rules", "skills", "mcp") and items:
        groups: dict[str, list[dict]] = {}
        for it in items:
            grp = _subgroup_label(cat_id, it["label"])
            groups.setdefault(grp, []).append(it)
        if len(groups) >= 1:
            grouped = []
            for gname, gitems in groups.items():
                grouped.append({
                    "id": f"{cat_id}:group:{gname}",
                    "kind": "group",
                    "label": gname,
                    "tokens": sum(i["tokens"] for i in gitems),
                    "chars": sum(i["chars"] for i in gitems),
                    "bloat": [b for i in gitems for b in i["bloat"]][:2],
                    "children": gitems,
                })
            grouped.sort(key=lambda g: -g["tokens"])
            return grouped
    return items


def _build_tree_turns(conv_nodes: list[dict]) -> list[dict]:
    """Reconstruct Turn 1..N + tool_call_pair hierarchy from `promptContextUsageTree.nodes`."""
    children_by_parent: dict[str, list[dict]] = {}
    top_seq: list[dict] = []
    for idx, n in enumerate(conv_nodes):
        if not isinstance(n, dict):
            continue
        pid = n.get("parentId") or ""
        node_rec = (idx, n)
        if pid.startswith("tool_call_pair:"):
            children_by_parent.setdefault(pid, []).append(n)
        else:
            top_seq.append(n)

    def _msg_idx(node: dict, fallback_idx: int) -> int:
        src = node.get("source")
        if isinstance(src, dict) and isinstance(src.get("messageIndex"), int):
            return src["messageIndex"]
        return fallback_idx

    top_seq_sorted = [n for _i, n in sorted(enumerate(top_seq), key=lambda x: (_msg_idx(x[1], x[0]), x[0]))]

    turns: list[dict] = []
    pre_items: list[dict] = []
    cur: dict | None = None
    turn_num = 0

    for idx, n in enumerate(top_seq_sorted):
        kind = str(n.get("kind") or "item")
        tok = int(n.get("estimatedTokens") or 0)
        ch = int(n.get("characterCount") or tok * 4)
        lbl = _clean_text(n.get("label") or kind, 140)
        nid = str(n.get("id") or f"conv:{idx}")

        if kind == "user_message":
            turn_num += 1
            cur = _make_turn(
                turn_num,
                preview=lbl,
                prompt_tokens=tok,
                chars=ch,
                children=[{
                    "id": nid,
                    "kind": "user_message",
                    "label": lbl or "User Message",
                    "tokens": tok,
                    "chars": ch,
                    "bloat": [],
                }],
            )
            turns.append(cur)
            continue

        item_node: dict = {
            "id": nid,
            "kind": kind,
            "label": lbl,
            "tokens": tok,
            "chars": ch,
            "bloat": [],
            "children": [],
        }

        if kind == "tool_call_pair":
            sub_nodes = children_by_parent.get(nid) or []
            pair_tok = tok
            pair_ch = ch
            p_tok = r_tok = 0
            sub_children = []
            for s in sub_nodes:
                skind = str(s.get("kind") or "item")
                stok = int(s.get("estimatedTokens") or 0)
                sch = int(s.get("characterCount") or stok * 4)
                pair_tok += stok
                pair_ch += sch
                if skind == "tool_call":
                    p_tok += stok
                elif skind == "tool_result":
                    r_tok += stok
                sub_children.append({
                    "id": str(s.get("id") or f"{nid}:{skind}"),
                    "kind": skind,
                    "label": _clean_text(s.get("label") or skind, 100),
                    "tokens": stok,
                    "chars": sch,
                    "bloat": _item_bloat(skind, lbl, stok),
                })
            item_node["tokens"] = pair_tok
            item_node["chars"] = pair_ch
            item_node["tool_name"] = lbl.replace(" Tool", "")
            item_node["children"] = sub_children
            item_node["bloat"] = _item_bloat("tool_call_pair", lbl, pair_tok)
            if cur is not None:
                cur["tool_call_tokens"] += p_tok
                cur["tool_result_tokens"] += r_tok
                cur["tokens"] += pair_tok
                cur["chars"] += pair_ch
                cur["children"].append(item_node)
            else:
                pre_items.append(item_node)
            continue

        if cur is not None:
            if kind == "assistant_message":
                cur["assistant_tokens"] += tok
            cur["tokens"] += tok
            cur["chars"] += ch
            cur["children"].append(item_node)
        else:
            pre_items.append(item_node)

    if pre_items:
        pre_tok = sum(i["tokens"] for i in pre_items)
        turns.insert(
            0,
            _make_turn(
                0,
                chars=sum(i["chars"] for i in pre_items),
                assistant_tokens=pre_tok,
                children=pre_items,
            ),
        )
    return turns


def _scan_workspace_rules(workspace: str | None) -> list[dict]:
    """Fallback inventory of workspace `.cursor/rules/*.mdc` when Cursor summary omits child rule nodes."""
    if not workspace or not os.path.isdir(workspace):
        return []
    rdir = os.path.join(workspace, ".cursor", "rules")
    if not os.path.isdir(rdir):
        return []
    out = []
    try:
        for fn in sorted(os.listdir(rdir)):
            if not fn.endswith((".mdc", ".md")):
                continue
            full = os.path.join(rdir, fn)
            if not os.path.isfile(full):
                continue
            try:
                sz = os.path.getsize(full)
            except OSError:
                continue
            tok = sz // 4
            out.append({
                "id": f"ws_rule:{fn}",
                "kind": "rule",
                "label": f".cursor/rules/{fn} (workspace scan)",
                "tokens": tok,
                "chars": sz,
                "estimator": "workspace_scan",
                "bloat": _item_bloat("rule", fn, tok),
                "children": [],
            })
    except OSError:
        return []
    out.sort(key=lambda x: -x["tokens"])
    return out


def _annotate_turn_diagnosis(turns: list[dict], fixed_tokens: int) -> None:
    total_real_turns = sum(1 for t in turns if t["turn"] > 0)
    for t in turns:
        tnum = t["turn"]
        kids = t.get("children") or []
        t["item_count"] = sum(max(1, len(c.get("children") or [])) for c in kids)
        flat_offenders = []
        tool_counts: Counter[str] = Counter()
        for c in kids:
            if c.get("kind") == "tool_call_pair":
                tool_counts[c.get("tool_name") or c.get("label") or "Tool"] += 1
            flat_offenders.append({"label": c.get("label"), "kind": c.get("kind"), "tokens": c.get("tokens", 0)})
        flat_offenders.sort(key=lambda x: -x["tokens"])
        top3 = flat_offenders[:3]

        ttok = max(1, t["tokens"])
        res_pct = round(100.0 * t["tool_result_tokens"] / ttok, 1)
        flags = set()
        if t["tokens"] >= TURN_BLOAT_TOKENS:
            flags.add("heavy_turn")
        if t["tool_result_tokens"] >= RESULT_BLOAT_TOKENS:
            flags.add("heavy_tool_result")
        for c in kids:
            for f in c.get("bloat") or []:
                flags.add(f)
        repeated = [name for name, cnt in tool_counts.items() if cnt >= 5]
        if repeated:
            flags.add("repeated_tool")

        resend_mult = max(1, (total_real_turns - tnum + 1)) if tnum > 0 else max(1, total_real_turns)
        recs = []
        if "whole_file_read" in flags:
            recs.append("Use `graphify-cli.py` or ranged reads instead of whole-file Read calls.")
        if "heavy_tool_result" in flags:
            recs.append("Isolate large command/search outputs inside a subagent so raw bytes stay out of main context.")
        if "repeated_tool" in flags:
            recs.append(f"Batch or index repeated calls ({', '.join(repeated[:3])}) rather than polling step-by-step.")
        if fixed_tokens >= 10000:
            recs.append(f"Standing base ({fixed_tokens:,} tok) is re-sent every call — keep `.cursor/rules/` lean.")
        if not recs:
            recs.append("Turn footprint is compact; no bloat flags triggered.")

        prompt_ref = t.get("preview") or t["label"]
        t["bloat"] = sorted(flags)
        t["diagnosis"] = {
            "top_offenders": top3,
            "result_share_pct": res_pct,
            "resend_multiplier": resend_mult,
            "bloat_flags": sorted(flags),
            "recommendations": recs,
            "debug_prompt": (
                f"Analyze context usage for Turn {tnum} ('{prompt_ref[:100]}'): "
                f"{t['tokens']:,} tokens ({t['tool_result_tokens']:,} from tool results, "
                f"top offender: {top3[0]['label'] if top3 else 'none'} at {top3[0]['tokens'] if top3 else 0:,} tok). "
                "Suggest how to reduce tool output and rule overhead next time."
            ),
        }


def _apply_node_cap(categories: list[dict], node_cap: int) -> tuple[int, bool]:
    """Count total rendered nodes and truncate deepest child lists cleanly above `node_cap`."""
    total = 0

    def count_nodes(items: list[dict]) -> int:
        n = 0
        for it in items:
            n += 1 + count_nodes(it.get("children") or [])
        return n

    for cat in categories:
        total += 1 + count_nodes(cat.get("children") or [])

    if total <= node_cap:
        return total, False

    budget_left = max(len(categories) + 20, node_cap)
    for cat in categories:
        budget_left -= 1
        kids = cat.get("children") or []
        kept = []
        for child in kids:
            if budget_left <= 0:
                break
            budget_left -= 1
            sub = child.get("children") or []
            if sub:
                take = max(0, min(len(sub), budget_left))
                if take < len(sub):
                    child["truncated_children"] = len(sub) - take
                trimmed_sub = []
                for s in sub[:take]:
                    s_copy = dict(s)
                    s_kids = s_copy.get("children") or []
                    if s_kids and budget_left - len(trimmed_sub) <= len(s_kids):
                        s_copy["children"] = s_kids[:2]
                    trimmed_sub.append(s_copy)
                child["children"] = trimmed_sub
                budget_left -= len(trimmed_sub)
            kept.append(child)
        if len(kept) < len(kids):
            cat["truncated_children"] = len(kids) - len(kept)
        cat["children"] = kept
    return total, True


def _load_db_session(conn, session_id: str, project: str | None = None) -> tuple[list[dict], dict[str, list[dict]], list[dict], dict]:
    reqs: list[dict] = []
    if conn is not None:
        try:
            reqs = [dict(r) for r in conn.execute(
                "SELECT request_id, ordinal, substr(prompt_redacted, 1, 500) AS prompt_redacted, "
                "started, status, transcript_path, tokens_input, tokens_output, tokens_cache_read "
                "FROM requests WHERE session_id = ? ORDER BY ordinal, started", (session_id,)).fetchall()]
        except Exception:
            reqs = []

    trace_rows: list[dict] = []
    spans_by_tid: dict[str, list[dict]] = {}
    if conn is not None:
        try:
            trace_rows = [dict(t) for t in conn.execute(
                "SELECT trace_id, workspace, model, substr(prompt, 1, 500) AS prompt, start, status, transcript_path "
                "FROM traces WHERE session_id = ? ORDER BY start, trace_id",
                (session_id,),
            ).fetchall()]
        except Exception:
            trace_rows = []
    if not trace_rows and project:
        try:
            h_traces, h_spans = traces.hook_traces(project)
            trace_rows = [t for t in h_traces if t.get("session_id") == session_id]
            trace_rows.sort(key=lambda t: (t.get("start") or "", t.get("trace_id") or ""))
            tid_set = {t.get("trace_id") for t in trace_rows}
            for sp in h_spans:
                if sp.get("trace_id") in tid_set:
                    spans_by_tid.setdefault(sp["trace_id"], []).append(sp)
        except Exception:
            pass
    trace_meta: dict = dict(trace_rows[0]) if trace_rows else {}

    steps_by_req: dict[str, list[dict]] = {}
    pts = []
    if reqs and conn is not None:
        for r in reqs:
            rid = r["request_id"]
            try:
                steps = [dict(s) for s in conn.execute(
                    "SELECT step_id, kind, name, status, duration_ms, tokens_input, tokens_output, bytes_in, whole_file "
                    "FROM steps WHERE request_id = ? ORDER BY ordinal", (rid,)).fetchall()]
            except Exception:
                steps = []
            steps_by_req[rid] = steps
            if isinstance(r.get("tokens_input"), int) and r["tokens_input"] > 0:
                pts.append({
                    "ts": r.get("started"),
                    "generation_id": rid,
                    "input": context_budget.request_tokens({
                        "input_tokens": r.get("tokens_input"),
                        "cache_read_tokens": r.get("tokens_cache_read"),
                    }) or r["tokens_input"],
                    "output": r.get("tokens_output") or 0,
                    "cache_read": r.get("tokens_cache_read") or 0,
                })
    elif trace_rows:
        for idx, tr in enumerate(trace_rows, 1):
            tid = tr["trace_id"]
            reqs.append({
                "request_id": tid,
                "ordinal": idx,
                "prompt_redacted": tr.get("prompt") or "",
                "started": tr.get("start"),
                "status": tr.get("status"),
                "transcript_path": tr.get("transcript_path"),
                "tokens_input": 0,
                "tokens_output": 0,
                "tokens_cache_read": 0,
            })
            mapped_steps: list[dict] = []
            raw_spans = spans_by_tid.get(tid)
            if raw_spans is None and conn is not None:
                try:
                    raw_spans = conn.execute(
                        "SELECT span_id, kind, name, status, duration_ms, attributes "
                        "FROM spans WHERE trace_id = ? ORDER BY seq",
                        (tid,),
                    ).fetchall()
                except Exception:
                    raw_spans = []
            for sp in (raw_spans or []):
                raw_attr = sp["attributes"]
                if isinstance(raw_attr, dict):
                    attrs = raw_attr
                elif isinstance(raw_attr, str):
                    try:
                        attrs = json.loads(raw_attr or "{}")
                    except Exception:
                        attrs = {}
                else:
                    attrs = {}
                if not isinstance(attrs, dict):
                    attrs = {}
                skind = sp["kind"]
                if skind == "response":
                    txt = str(attrs.get("text") or "")
                    tch = int(attrs.get("text_chars") or len(txt))
                    mapped_steps.append({
                        "step_id": sp["span_id"],
                        "kind": "response",
                        "name": sp["name"] or "response",
                        "response_text": redact.redact(txt[:400]) if txt else "",
                        "tokens_input": 0,
                        "tokens_output": int(attrs.get("output_tokens") or (tch // 4)),
                        "bytes_in": tch,
                        "whole_file": 0,
                    })
                    tin = attrs.get("input_tokens")
                    if isinstance(tin, int) and tin > 0:
                        pts.append({
                            "ts": tr.get("start"),
                            "generation_id": tid,
                            "input": context_budget.request_tokens({
                                "input_tokens": tin,
                                "cache_read_tokens": attrs.get("cache_read_tokens"),
                            }) or tin,
                            "output": attrs.get("output_tokens") or 0,
                            "cache_read": attrs.get("cache_read_tokens") or 0,
                        })
                elif skind in ("tool", "subagent", "skill", "edit"):
                    bytes_in = int(attrs.get("bytes_in") or attrs.get("output_bytes") or attrs.get("file_bytes") or 0)
                    mapped_steps.append({
                        "step_id": sp["span_id"],
                        "kind": skind,
                        "name": sp["name"] or skind,
                        "tokens_input": int(attrs.get("input_tokens") or 0),
                        "tokens_output": int(attrs.get("output_tokens") or (bytes_in // 4)),
                        "bytes_in": bytes_in,
                        "whole_file": 1 if attrs.get("ranged") is False else 0,
                    })
            steps_by_req[tid] = mapped_steps
    return reqs, steps_by_req, pts, trace_meta


def build(project: str, conn, session_id: str, store_path: str | None = None, node_cap: int = NODE_CAP_DEFAULT) -> dict | None:
    """Build complete Context Explorer payload for one session (Cursor store + JSONL + DB fallback)."""
    if not session_id or not CONVERSATION_ID.match(session_id):
        return None
    node_cap = max(20, min(int(node_cap), MAX_NODES_HARD))

    cursor_disabled = os.environ.get("AGENT_SPEC_CURSOR_STORE", "1") == "0" and store_path is None
    comp = None if cursor_disabled else cursor_sessions.composer_context_data(session_id, path=store_path)
    reqs, steps_by_req, billed_pts, trace_meta = _load_db_session(conn, session_id, project=project)
    db_tpath = next((r.get("transcript_path") for r in reqs if r.get("transcript_path")), None) or trace_meta.get("transcript_path")
    tpath = _find_transcript_path(project, session_id, db_tpath)

    if comp is None and not reqs and not tpath:
        return None

    # Gather promptContextUsageTree nodes grouped by categoryId
    raw_tree_nodes = ((comp or {}).get("tree") or {}).get("nodes") or []
    tree_by_cat: dict[str, list[dict]] = {}
    for n in raw_tree_nodes:
        if not isinstance(n, dict) or n.get("kind") == "category":
            continue
        cid = str(n.get("categoryId") or "")
        if cid:
            tree_by_cat.setdefault(cid, []).append(n)

    # Decide conversation turns source cleanly: tree -> JSONL -> ordered bubbles -> DB
    conv_nodes = tree_by_cat.get("conversation") or []
    has_tree_turns = any(n.get("kind") in ("user_message", "assistant_message", "tool_call_pair") for n in conv_nodes)
    turns_estimator = "cursor_tree"
    if has_tree_turns:
        turns = _build_tree_turns(conv_nodes)
    elif tpath:
        turns = _parse_jsonl_turns(tpath)
        turns_estimator = "chars_div_4"
    elif (comp or {}).get("bubbles"):
        turns = _bubbles_to_turns(comp["bubbles"])
        turns_estimator = "chars_div_4"
    elif reqs:
        turns = _db_rows_to_turns(reqs, steps_by_req)
        turns_estimator = "chars_div_4"
    else:
        turns = []

    # Totals & budget via single context_budget truth
    breakdown = dict((comp or {}).get("breakdown") or {})
    if not breakdown and turns:
        breakdown["conversation"] = sum(t["tokens"] for t in turns)
    used = (comp or {}).get("used") or 0
    if not used and breakdown:
        used = sum(breakdown.values())
    if not used and billed_pts:
        used = max(p["input"] for p in billed_pts)

    limit = (comp or {}).get("limit")
    fixed = context_budget.fixed_tokens(breakdown)
    m_floor = (comp or {}).get("machine_floor")
    is_subagent = bool((comp or {}).get("is_subagent"))
    floor = fixed or (None if is_subagent else m_floor)
    budget = context_budget.budget(used, floor, limit)
    if budget:
        budget["floor_source"] = "this chat's fixed categories" if fixed else "smallest chat on this machine"
        budget["breakdown"] = breakdown or None

    _annotate_turn_diagnosis(turns, fixed or (budget["floor"] if budget else 0))

    # Build ordered 8 categories matching Cursor's Context Explorer
    workspace = (comp or {}).get("workspace") or trace_meta.get("workspace")
    ws_scan_root = workspace if (workspace and os.path.isdir(workspace)) else project
    cats_raw_map = {str(c.get("id")): c for c in ((comp or {}).get("categories_raw") or []) if isinstance(c, dict)}
    categories = []
    denom_used = max(1, used or sum(breakdown.values()))
    denom_win = max(1, limit or denom_used)

    for cid, label, is_fixed, desc in CATEGORY_DEFS:
        raw_entry = cats_raw_map.get(cid) or {}
        tok = breakdown.get(cid)
        if tok is None and cid == "conversation":
            tok = sum(t["tokens"] for t in turns)
        tok = int(tok or 0)
        ch = int(raw_entry.get("characterCount") or (sum(t["chars"] for t in turns) if cid == "conversation" else tok * 4))

        if cid == "conversation":
            children = turns
            item_est = turns_estimator
        else:
            nodes_for_cat = tree_by_cat.get(cid) or []
            children = _build_fixed_children(cid, nodes_for_cat)
            item_est = "cursor_tree" if children else "cursor_breakdown"
            if cid == "rules" and not children and tok > 0:
                ws_rules = _scan_workspace_rules(ws_scan_root)
                if ws_rules:
                    children = [{"id": "rules:ws", "kind": "group", "label": "Workspace .cursor/rules (disk scan)",
                                 "tokens": sum(r["tokens"] for r in ws_rules),
                                 "chars": sum(r["chars"] for r in ws_rules),
                                 "estimator": "workspace_scan", "bloat": [], "children": ws_rules}]
                    item_est = "workspace_scan"

        bloat = []
        if cid == "rules" and tok >= 8000:
            bloat.append("heavy_rules_total")
        for c in children:
            for b in c.get("bloat") or []:
                if b not in bloat:
                    bloat.append(b)

        categories.append({
            "id": cid,
            "label": label,
            "description": desc,
            "fixed": is_fixed,
            "tokens": tok,
            "chars": ch,
            "pct_of_used": round(100.0 * tok / denom_used, 1) if tok else 0.0,
            "pct_of_window": round(100.0 * tok / denom_win, 1) if tok else 0.0,
            "provenance": "estimated",
            "estimator": item_est,
            "count": sum(len(g.get("children") or []) or 1 for g in children) if cid != "conversation" else sum(t.get("item_count", 1) for t in turns),
            "bloat": bloat,
            "children": children,
        })

    # Per-turn growth chart series
    turns_chart = []
    running = fixed or (budget["floor"] if budget else 0)
    for t in turns:
        running += t["tokens"]
        turns_chart.append({
            "turn": t["turn"],
            "label": "Pre" if t["turn"] == 0 else f"T{t['turn']}",
            "title": t["label"],
            "prompt_tokens": t["prompt_tokens"],
            "assistant_tokens": t["assistant_tokens"],
            "tool_call_tokens": t["tool_call_tokens"],
            "tool_result_tokens": t["tool_result_tokens"],
            "total_tokens": t["tokens"],
            "cumulative_tokens": running,
            "item_count": t.get("item_count", 1),
            "has_bloat": bool(t.get("bloat")),
            "provenance": "estimated",
            "estimator": turns_estimator,
        })

    total_nodes, truncated = _apply_node_cap(categories, node_cap)

    title = (comp or {}).get("name") or next((r.get("prompt_redacted") for r in reqs if r.get("prompt_redacted")), None) or session_id
    model = (comp or {}).get("model") or trace_meta.get("model")
    pct_full = (comp or {}).get("percent")
    if pct_full is None and budget:
        pct_full = budget.get("percent")

    billed_summary = context_budget.series_summary(billed_pts)
    sources_used = []
    if comp:
        sources_used.append("Cursor store" + (" (tree v2)" if raw_tree_nodes else ""))
    if tpath:
        sources_used.append("JSONL transcript")
    if reqs:
        sources_used.append("Hook DB")

    return {
        "session_id": session_id,
        "header": {
            "session_id": session_id,
            "title": _clean_text(title, 140),
            "repository": os.path.basename(workspace.rstrip("/")) if workspace else None,
            "workspace": workspace,
            "model": model,
            "context_limit": limit,
            "tokens_used": used,
            "percent_full": pct_full,
            "fixed_tokens": fixed or (budget["floor"] if budget else 0),
            "is_subagent": is_subagent,
            "verdict": budget["verdict"] if (budget and not is_subagent) else ("subagent" if is_subagent else "unknown"),
            "verdict_note": "Subagent session — excluded from standalone fresh-chat baseline." if is_subagent else None,
            "breakeven_calls": budget.get("breakeven_calls") if budget else None,
            "saving_per_call": budget.get("saving_per_call") if budget else None,
            "source_label": " + ".join(sources_used) if sources_used else "unavailable",
        },
        "budget": budget,
        "categories": categories,
        "turns_chart": turns_chart,
        "billed": billed_summary,
        "total_nodes": total_nodes,
        "truncated": truncated,
        "turns_estimator": turns_estimator,
        "provenance": "estimated" if (comp or turns_estimator != "db_requests") else "measured",
    }


EXPLAIN_SYSTEM = "You explain AI coding assistant token usage concisely and accurately using only the provided facts."


def _resolve_chat_model() -> tuple[str, str] | None:
    """The Ollama fallback (url, model): AGENT_SPEC_LLM=ollama:<model> pins it, else the first local chat model."""
    return llm.ollama_model()


def explain_turn(project: str, conn, session_id: str, turn_number: int, store_path: str | None = None) -> dict | None:
    """Analyze one conversation turn: deterministic breakdown, then prose from cursor-agent or the local Ollama (llm.py)."""
    data = build(project, conn, session_id, store_path=store_path, node_cap=MAX_NODES_HARD)
    if data is None:
        return None
    conv_cat = next((c for c in data["categories"] if c["id"] == "conversation"), None)
    turns = (conv_cat or {}).get("children") or []
    target = next((t for t in turns if t.get("turn") == turn_number), None)
    if target is None:
        raise ValueError(f"turn {turn_number} not found")

    diag = target.get("diagnosis") or {}
    fallback_prompt = diag.get("debug_prompt") or f"Analyze Turn {turn_number} in session {session_id}"
    hdr = data["header"]

    offenders_text = "\n".join(
        f"- {o['kind']}: {o['label']} (~{o['tokens']:,} tokens)"
        for o in (diag.get("top_offenders") or [])
    )
    user_msg = (
        f"Conversation: {hdr['title']} (model: {hdr.get('model') or 'unknown'}, "
        f"standing fixed base: {hdr.get('fixed_tokens', 0):,} tokens, total chat used: {hdr.get('tokens_used', 0):,}).\n"
        f"Inspect Turn {turn_number}: total ~{target['tokens']:,} tokens "
        f"(prompt {target.get('prompt_tokens', 0):,}, assistant {target.get('assistant_tokens', 0):,}, "
        f"tool args {target.get('tool_call_tokens', 0):,}, tool outputs {target.get('tool_result_tokens', 0):,}; "
        f"re-sent across ~{diag.get('resend_multiplier', 1)} later turns).\n"
        f"Prompt preview: {target.get('preview') or '(none)'}\n"
        f"Top token drivers:\n{offenders_text or '- none'}\n"
        "In 3 concise bullet points (Summary, Why tokens spiked, How to shrink next time), explain this turn plainly."
    )
    skipped = None
    if llm.cursor_wanted() and llm.cursor_cli():
        try:
            res = llm.cursor_complete(EXPLAIN_SYSTEM, user_msg, timeout=60.0)
            return {"ok": True, "mode": "cursor", "model": res["model"], "turn": turn_number, "diagnosis": diag,
                    "explanation": res["text"], "fallback_prompt": fallback_prompt}
        except llm.LLMError as exc:
            skipped = "cursor-agent: %s" % exc

    model_info = _resolve_chat_model()
    if not model_info:
        return {
            "ok": True,
            "mode": "fallback",
            "model": None,
            "fallback_from": skipped,
            "turn": turn_number,
            "diagnosis": diag,
            "explanation": None,
            "fallback_prompt": fallback_prompt,
        }

    url, model = model_info
    try:
        resp = ollama.chat_json(
            url.rstrip("/") + "/api/chat",
            {
                "model": model,
                "stream": False,
                "options": {"temperature": 0},
                "messages": [
                    {"role": "system", "content": EXPLAIN_SYSTEM},
                    {"role": "user", "content": user_msg},
                ],
            },
            timeout=25.0,
        )
        raw_content = ((resp.get("message") or {}).get("content")) or ""
        cleaned = re.sub(r"<think>.*?</think>", "", raw_content, flags=re.S).strip()
        if cleaned:
            return {
                "ok": True,
                "mode": "ollama",
                "model": f"ollama:{model}",
                "fallback_from": skipped,
                "turn": turn_number,
                "diagnosis": diag,
                "explanation": cleaned,
                "fallback_prompt": fallback_prompt,
            }
    except ollama.OllamaError as exc:
        return {
            "ok": True,
            "mode": "fallback",
            "model": f"ollama:{model}",
            "error": str(exc)[:160],
            "turn": turn_number,
            "diagnosis": diag,
            "explanation": None,
            "fallback_prompt": fallback_prompt,
        }

    return {
        "ok": True,
        "mode": "fallback",
        "model": f"ollama:{model}",
        "turn": turn_number,
        "diagnosis": diag,
        "explanation": None,
        "fallback_prompt": fallback_prompt,
    }
