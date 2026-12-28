"""Reinforcement and decay from injections and reviews, and the rule router.

Split from bin/agent-spec-memory.py (H-083); the command line is unchanged."""
import glob
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timedelta

from .common import (
    BIN_DIR,
    FACTS,
    METRICS,
    ROOT,
    SPEC,
    _jsonl,
    _now,
    _today,
    _write_atomic,
    is_active,
    load_facts,
    set_field,
)
from .store import rule_line, write_index
from .links import FORGOTTEN, _move, _repo_files, load_links, resolve_paths


# --- LL-007: reinforcement and decay --------------------------------------------------------
# A hit is measured: the fact was injected into a chat (metrics/injections.jsonl) and that chat
# then used a file the fact links to (metrics/events.jsonl x links.json). Used means edited, read
# directly, or run by a command that names at most DIRECT_MAX files; a search (grep, find, ...),
# a sweep naming more files, a subagent's own call and a failed call are not use: before
# 2026-12-28 any of them scored, so a fact got credit for a file a search happened to open
# (review 2026-12-25, goal 3, finding 4). Counts
# accumulate in memory/fact-stats.json, so log retention never lowers them. Every 3 new hits raise
# `confidence` one level and push `expires` out 90 days. A linked, non-constraint fact older than
# 60 days with no hit in 60 days, in a project that had at least 5 working chats in that time,
# gets `expires` today+14: it shows as expiring soon and leaves on its own unless it is used.
# Unlinked facts cannot be measured this way and are left to their TTL and to consolidation.
FACT_STATS = os.path.join(SPEC, "memory", "fact-stats.json")
REWARD_EVERY = 3
REWARD_DAYS = 90
DECAY_AFTER_DAYS = 60
DECAY_TO_DAYS = 14
DECAY_MIN_CHATS = 5
STATS_KEEP = 200
CONFIDENCE_UP = {"LOW": "MEDIUM", "MEDIUM": "HIGH", None: "HIGH", "HIGH": "HIGH"}
DIRECT_MAX = 2      # a command naming more repository files than this is a sweep, not use
SEARCH_COMMANDS = frozenset(("grep", "egrep", "fgrep", "rg", "ag", "ack", "find", "fd", "ls", "tree",
                             "wc", "du", "stat", "file", "diff", "cmp", "graphify-cli.py"))
# Tools that look files up rather than use them; Cursor's Grep often logs its target as file_path=.
SEARCH_TOOLS = frozenset(("Grep", "Glob", "grep_search", "codebase_search", "SemanticSearch", "LS", "list_dir",
                          "file_search", "glob_file_search", "ToolSearch", "WebSearch"))
INTERPRETERS = frozenset(("python", "python3", "node", "bash", "sh", "zsh", "env"))
_SEGMENT = re.compile(r"&&|\|\||[;|\n]")
_ENV_WORD = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")


def _program(segment):
    """The program a shell segment runs, without env assignments, sudo/time and a path prefix."""
    words = [w for w in segment.strip().split() if not _ENV_WORD.match(w)]
    while words and words[0] in ("sudo", "time", "nice", "exec", "command", "xargs"):
        words = words[1:]
    # An interpreter is judged by what it runs: `python3 graphify-cli.py query ...` is a lookup.
    while words and os.path.basename(words[0]) in INTERPRETERS:
        words = words[1:]
        while words and words[0].startswith("-") and words[0] != "-c":
            words = words[1:]
        if words and words[0] == "-c":
            words = " ".join(words[1:]).strip("'\"").split()
    if not words:
        return "", []
    return os.path.basename(words[0]), words[1:]


def used_by_command(command):
    """Repository files a command used directly: its non-search parts, when they name few files."""
    found = set()
    for seg in _SEGMENT.split(command or ""):
        prog, _ = _program(seg)
        # git looks files up (grep, log, diff) or records them (add, commit, stash); neither is
        # use, whatever options come first (`git -C dir grep`), and staged files must not push a
        # real use in the same command past DIRECT_MAX.
        if not prog or prog in SEARCH_COMMANDS or prog in ("git", "cd"):
            continue
        found.update(resolve_paths(seg))
    return found if len(found) <= DIRECT_MAX else set()


def chat_files(used_only=False):
    """{conversation_id: (date, {repository paths it read, edited or ran})} from events.jsonl.
    used_only: only the files each chat used itself (edits, direct reads, commands naming at most
    DIRECT_MAX files), for reinforcement; the links graph keeps every file a chat touched."""
    root = os.path.realpath(ROOT)
    files, _ = _repo_files()
    out = {}
    for row in _jsonl(os.path.join(METRICS, "events.jsonl")):
        conv = row.get("conversation_id")
        if not conv:
            continue
        if used_only and (row.get("status") == "error" or row.get("event") == "postToolUseFailure"
                          or row.get("parent_tool_call_id")):
            continue
        found = set()
        target = str(row.get("target") or "")
        if used_only and row.get("tool_name") in SEARCH_TOOLS:
            target = ""
        if target.startswith("file_path="):
            found.add(target[len("file_path="):])
        elif target.startswith("command="):
            command = target[len("command="):]
            found.update(used_by_command(command) if used_only else resolve_paths(command))
        if row.get("file_path"):
            found.add(str(row["file_path"]))
        for f in row.get("modified_files") or []:
            found.add(str(f))
        rel = set()
        for p in found:
            if os.path.isabs(p):
                real = os.path.realpath(p)
                if not real.startswith(root + os.sep):
                    continue
                p = os.path.relpath(real, root)
            if p in files:
                rel.add(p)
        date, seen = out.get(conv, ("", set()))
        out[conv] = (max(date, str(row.get("ts") or "")[:10]), seen | rel)
    return out


def _injected_facts(facts):
    """[(conversation_id, date, [fact ids])] from injections.jsonl, matched by '- [type] subject:'."""
    keys = sorted((("- [%s] %s:" % (f.get("type"), f.get("subject"))), f["id"]) for f in facts)
    keys.sort(key=lambda k: -len(k[0]))  # the longest subject wins a shared prefix
    out = []
    for row in _jsonl(os.path.join(METRICS, "injections.jsonl")):
        ids = []
        for line in row.get("facts") or []:
            hit = next((fid for prefix, fid in keys if str(line).startswith(prefix)), None)
            if hit and hit not in ids:
                ids.append(hit)
        if row.get("conversation_id") and ids:
            out.append((row["conversation_id"], str(row.get("ts") or "")[:10], ids))
    return out


def _recurrence_verdicts():
    """{fact id: fewer|more|flat|insufficient data} from the platform's review recurrence, or {}
    without the platform (loaded at run time, DEC-03)."""
    here = BIN_DIR
    if here not in sys.path:
        sys.path.insert(0, here)
    try:
        import importlib
        observe = importlib.import_module("aspec_platform.observe")
        return {r["id"]: r["verdict"] for r in observe.recurrence(ROOT) if r.get("kind") == "fact"}
    except Exception:
        return {}


def _load_stats():
    try:
        with open(FACT_STATS, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) and isinstance(data.get("facts"), dict) else {"facts": {}}
    except (OSError, ValueError):
        return {"facts": {}}


def reinforce(dry_run=False):
    today = _today()
    facts = [f for f in load_facts() if is_active(f)]
    by_id = {f["id"]: f for f in facts}
    links = load_links()
    linked = {i["id"]: {e[1] for e in i["edges"] if e[0] in ("mentions", "source")}
              for i in links.get("items", []) if i.get("kind") == "fact"}
    chats = chat_files(used_only=True)
    data = _load_stats()
    stats = data["facts"]
    for conv, date, ids in _injected_facts(facts):
        touched = chats.get(conv, ("", set()))[1]
        for fid in ids:
            st = stats.setdefault(fid, {"injected": [], "hits": [], "rewarded": 0})
            if conv not in st["injected"]:
                st["injected"] = (st["injected"] + [conv])[-STATS_KEEP:]
            st["last_injected"] = max(st.get("last_injected") or "", date)
            if touched & linked.get(fid, set()) and conv not in st["hits"]:
                st["hits"] = (st["hits"] + [conv])[-STATS_KEEP:]
                st["last_hit"] = max(st.get("last_hit") or "", date)
    for fid, verdict in _recurrence_verdicts().items():
        if fid in by_id:
            stats.setdefault(fid, {"injected": [], "hits": [], "rewarded": 0})["verdict"] = verdict
    window = (datetime.now() - timedelta(days=DECAY_AFTER_DAYS)).strftime("%Y-%m-%d")
    active_chats = sum(1 for date, files in chats.values() if files and date >= window)
    rewarded, decaying = [], []
    for fid, f in by_id.items():
        st = stats.get(fid) or {}
        n = len(st.get("hits") or [])
        if n - int(st.get("rewarded") or 0) >= REWARD_EVERY:
            rewarded.append(fid)
            if not dry_run:
                up = CONFIDENCE_UP.get(f.get("confidence"), "HIGH")
                if up != f.get("confidence"):
                    set_field(f["path"], "confidence", up)
                if f.get("expires"):
                    longer = (datetime.now() + timedelta(days=REWARD_DAYS)).strftime("%Y-%m-%d")
                    if longer > f["expires"]:
                        set_field(f["path"], "expires", longer)
                st["rewarded"] = n - n % REWARD_EVERY
        soon = (datetime.now() + timedelta(days=DECAY_TO_DAYS)).strftime("%Y-%m-%d")
        if (f.get("type") != "constraint" and linked.get(fid) and active_chats >= DECAY_MIN_CHATS
                and (f.get("created") or today) <= window and (st.get("last_hit") or "") < window
                and (not f.get("expires") or f["expires"] > soon)):
            decaying.append(fid)
            if not dry_run:
                set_field(f["path"], "expires", soon)
    if not dry_run:
        data["facts"] = {k: v for k, v in stats.items() if k in by_id}
        data["updated"] = _now()
        os.makedirs(os.path.dirname(FACT_STATS), exist_ok=True)
        _write_atomic(FACT_STATS, json.dumps(data, indent=1, sort_keys=True))
    verdicts = [v.get("verdict") for v in stats.values()]
    return {"hits": sum(len(v.get("hits") or []) for k, v in stats.items() if k in by_id),
            "chats": len(chats), "rewarded": rewarded, "decaying": decaying,
            "effective": verdicts.count("fewer"), "ineffective": verdicts.count("more") + verdicts.count("flat")}


def cmd_reinforce(args):
    r = reinforce(args.dry_run)
    print("reinforce%s: %d hits over %d chats; rewarded %d, decaying %d; effective %d, ineffective %d"
          % (" (dry run)" if args.dry_run else "", r["hits"], r["chats"], len(r["rewarded"]),
             len(r["decaying"]), r["effective"], r["ineffective"]))
    for fid in r["rewarded"]:
        print("  rewarded %s" % fid)
    for fid in r["decaying"]:
        print("  decaying %s (expires in %d days unless used)" % (fid, DECAY_TO_DAYS))
    return 0


# --- LL-009: rule router --------------------------------------------------------------------
# Consolidation may propose that facts become a learned rule. Code admits the proposal only on
# counts: the facts were observed in RULE_MIN_SESSIONS sessions (measured hits, LL-007, plus
# session reviews with a finding in a fact's `addresses` category), and the rule is no larger
# than the digest lines it retires, so moving it into an always-applied rule never costs a chat
# more bytes. A person approves it in Proposals; `rule-apply` writes the managed rules file and
# retires the facts to memory/forgotten/; `rule-remove` reverses both.
PROPOSED_RULES = os.path.join(SPEC, "memory", "proposed-rules")
LEARNED_RULES = os.path.join(SPEC, "memory", "learned-rules.json")
LEARNED_MDC = os.path.join(ROOT, ".cursor", "rules", "agent-spec-learned.mdc")
RULE_MIN_SESSIONS = 3
RULE_MAX_BYTES = 300


def _review_sessions():
    """{category: {session ids}} from metrics/reviews/*.json findings."""
    out = {}
    for path in glob.glob(os.path.join(METRICS, "reviews", "*.json")):
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        sid = str(data.get("conversation_id") or data.get("session_id") or os.path.basename(path)[:-5])
        for f in data.get("findings") or []:
            if isinstance(f, dict) and f.get("category"):
                out.setdefault(str(f["category"]), set()).add(sid)
    return out


def _session_sets(facts):
    stats = _load_stats()["facts"]
    reviews = _review_sessions()
    out = {}
    for f in facts:
        seen = set((stats.get(f["id"]) or {}).get("hits") or [])
        for cat in re.split(r"[,\s]+", f.get("addresses") or ""):
            seen |= reviews.get(cat, set()) if cat else set()
        if seen:
            out[f["id"]] = seen
    return out


def observed_sessions(facts):
    """{fact id: sessions it was observed in} for facts with any: measured hits plus reviewed
    sessions with a finding in its `addresses` category. Counts only; no judgement."""
    return {fid: len(s) for fid, s in _session_sets(facts).items()}


def _digest_line(f):
    return "- [%s] %s: %s" % (f.get("type", "?"), f.get("subject", ""), rule_line(f.get("body")))


def _rule_check(ids, text, active):
    """None when a rule proposal passes the counts, else why not."""
    if not ids:
        return "rule needs the ids of the facts it replaces"
    lines = [l for l in text.split("\n") if l.strip()]
    if not lines or len(text) < 10:
        return "rule text must be at least 10 characters"
    if len(lines) > 2:
        return "a rule is at most 2 lines (%d given)" % len(lines)
    size = len(text.encode("utf-8"))
    if size > RULE_MAX_BYTES:
        return "rule is %d bytes (limit %d)" % (size, RULE_MAX_BYTES)
    seen = set()
    for s in _session_sets([active[i] for i in ids]).values():
        seen |= s
    if len(seen) < RULE_MIN_SESSIONS:
        return "facts observed in %d sessions (a rule needs %d)" % (len(seen), RULE_MIN_SESSIONS)
    retired = sum(len(_digest_line(active[i]).encode("utf-8")) + 1 for i in ids)
    if size > retired:
        return "rule is %d bytes, more than the %d bytes of digest lines it retires" % (size, retired)
    return None


def write_rule_proposal(ids, text, active, model):
    pid = "rule-%s-%s" % (datetime.now().strftime("%Y%m%d"),
                          hashlib.sha1((text + ",".join(ids)).encode("utf-8")).hexdigest()[:8])
    seen = set()
    for s in _session_sets([active[i] for i in ids]).values():
        seen |= s
    row = {"id": pid, "text": text, "retire_facts": ids,
           "retired": [_digest_line(active[i]) for i in ids],
           "rule_bytes": len(text.encode("utf-8")),
           "retired_bytes": sum(len(_digest_line(active[i]).encode("utf-8")) + 1 for i in ids),
           "sessions": len(seen), "model": model, "proposed_at": _now()}
    os.makedirs(PROPOSED_RULES, exist_ok=True)
    _write_atomic(os.path.join(PROPOSED_RULES, pid + ".json"), json.dumps(row, indent=1))
    return pid


def _load_learned():
    try:
        with open(LEARNED_RULES, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) and isinstance(data.get("rules"), list) else {"rules": []}
    except (OSError, ValueError):
        return {"rules": []}


def _write_learned(data):
    """learned-rules.json is the source; the .mdc is generated from it (and removed when empty)."""
    os.makedirs(os.path.dirname(LEARNED_RULES), exist_ok=True)
    _write_atomic(LEARNED_RULES, json.dumps(data, indent=1))
    if not data["rules"]:
        if os.path.exists(LEARNED_MDC):
            os.remove(LEARNED_MDC)
        return
    body = ["---", "description: Rules this project learned from its memory facts (managed by agent-spec; "
            "change them through the dashboard's Proposals, not by hand)", "alwaysApply: true", "---",
            "# Learned rules", ""]
    body += ["- " + r["text"].replace("\n", "\n  ") for r in data["rules"]]
    os.makedirs(os.path.dirname(LEARNED_MDC), exist_ok=True)
    _write_atomic(LEARNED_MDC, "\n".join(body) + "\n")


def cmd_rule_apply(args):
    path = os.path.join(PROPOSED_RULES, os.path.basename(args.id) + ".json")
    try:
        with open(path, encoding="utf-8") as fh:
            row = json.load(fh)
    except (OSError, ValueError):
        print("no rule proposal '%s'" % args.id, file=sys.stderr)
        return 2
    active = {f["id"]: f for f in load_facts() if is_active(f)}
    gone = [i for i in row.get("retire_facts") or [] if i not in active]
    if gone:
        print("fact %s is no longer active; reject this proposal and let consolidation propose again"
              % ", ".join(gone), file=sys.stderr)
        return 2
    why = _rule_check(row["retire_facts"], row["text"], active)
    if why:
        print("rule no longer passes: %s" % why, file=sys.stderr)
        return 2
    data = _load_learned()
    data["rules"].append({"id": row["id"], "text": row["text"], "retired": row["retire_facts"],
                          "applied": _now()})
    _write_learned(data)
    for fid in row["retire_facts"]:
        _move(active[fid]["path"], FORGOTTEN)
    os.remove(path)
    write_index()
    print("rule %s applied to %s: retired %d facts (%d bytes of digest lines), rule %d bytes"
          % (row["id"], os.path.relpath(LEARNED_MDC, ROOT), len(row["retire_facts"]),
             row.get("retired_bytes", 0), len(row["text"].encode("utf-8"))))
    return 0


def cmd_rule_remove(args):
    data = _load_learned()
    rule = next((r for r in data["rules"] if r["id"] == args.id), None)
    if rule is None:
        print("no learned rule '%s'" % args.id, file=sys.stderr)
        return 2
    restored = 0
    for fid in rule.get("retired") or []:
        src = os.path.join(FORGOTTEN, fid + ".md")
        if os.path.exists(src):
            _move(src, FACTS)
            restored += 1
    data["rules"] = [r for r in data["rules"] if r["id"] != args.id]
    _write_learned(data)
    write_index()
    print("removed rule %s; restored %d facts" % (args.id, restored))
    return 0
