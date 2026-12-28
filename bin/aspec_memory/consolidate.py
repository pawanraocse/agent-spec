"""Background consolidation: candidates, the model prompt, applying and undoing actions.

Split from bin/agent-spec-memory.py (H-083); the command line is unchanged."""
import argparse
import json
import os
import re
import sys
import time
from datetime import datetime

from .common import (
    AUTO_CONSOLIDATE_AT,
    BACKLOG_COOLDOWN_H,
    BIN_DIR,
    FACTS,
    FACT_CAP,
    ROOT,
    SPEC,
    STAGED,
    with_staged_lock,
    TYPES,
    _NO_AUTOSTART,
    _is_negative,
    _now,
    _today,
    _topic,
    _write_atomic,
    is_active,
    lint_facts,
    load_facts,
)
from .store import (
    CRUX_BYTES,
    RULE_CHARS,
    cmd_add,
    cmd_propose,
    crux_issues,
    crux_violations,
    set_status,
    write_index,
)
from .links import ARCHIVED, FORGOTTEN, _PATH_RE, _move, load_links
from .reinforce import _load_stats, _rule_check, observed_sessions, write_rule_proposal


# --- LL-006: background consolidation (P2) ---------------------------------------------------
# Code finds candidates, decides when a run is due, and validates every change; a model decides
# what to merge or rewrite. The model is llm.py's chain (cursor-agent, then the local Ollama),
# called from the detached sessionEnd job, so it costs the chat nothing. With no model, the
# digest carries one latched line and the in-chat path (/agent-spec-learn consolidate) feeds the
# same validator through --prompt and --apply. Only reversible changes apply: merges and
# rewrites supersede (old facts stay on disk; --undo restores them). Conflicts, retirements and
# new facts from staged corrections become proposals.
CONSOLIDATION_STATE = os.path.join(SPEC, "memory", ".consolidation-state.json")
CONSOLIDATION_RUNS = os.path.join(SPEC, "memory", "consolidation-runs.jsonl")
CONSOLIDATION_LOCK = os.path.join(SPEC, "memory", ".consolidate.lock")
DUE_SESSIONS = 10
DUE_DAYS = 7
DUE_STAGED = 5
RUN_COOLDOWN_H = 24
# At AUTO_CONSOLIDATE_AT active facts a run works in backlog mode: one prompt per fact type (disjoint
# batches, so a merge in one cannot invalidate another) that asks for merges and retirements only,
# because one 12-action run spends most of its actions on rewrites, which shrink nothing. Then
# `archive_overflow` trims what is left to FACT_CAP. Starting at one number and trimming to a lower one
# keeps the slow model passes rare. When rules and recent facts keep the count over FACT_CAP the gap is
# gone (it can end at 69), so the next run waits RUN_COOLDOWN_H, not BACKLOG_COOLDOWN_H: the model has
# just judged every fact, and hygiene trims without one.
BACKLOG_PASSES = 4
# Where the retirement of a constraint waits for a person (Inbox › Proposals). A person's "reject"
# moves it to rejected/, and the fact is then never proposed, retired or trimmed again.
RETIRE_PROPOSED = os.path.join(SPEC, "memory", "proposed-retire")
# LL-021: the model decides like a maintainer. A retirement or the losing side of a conflict (the older
# fact) is applied at once and recorded with an Undo, so memory shrinks without a person in the loop.
# A constraint still waits for a person, and at most AUTO_RETIRE_MAX facts leave per run.
AUTO_RETIRE_MAX = 8        # per run, across all backlog passes
# Who may retire without a person. A live run on 2026-12-13 showed why: qwen2.5-coder:7b retired 12
# sound facts in one run, giving "No longer relevant." or "covered by the merged fact" for merges the
# validator had rejected. Its retirements used to wait for a person, and 19 of them piled up. Now it may
# retire only what code can check: the reason names an active fact that keeps KEEP_SHARE_UNTRUSTED of
# what the retired one says. AGENT_SPEC_TRUST_LOCAL_MODEL=1 lifts that.
TRUSTED_RETIRE = ("in-chat", "cursor-agent")
RETIRE_REASON_MIN = 25     # "No longer relevant." is not a reason
# Share of each replaced fact's topic words that a merge or rewrite must keep. Measured on this repo's
# own runs (2026-12-19): four merges by qwen2.5-coder:7b that glued unrelated facts together kept 5 to
# 38% of the fact they swallowed, while the sound ones by cursor-agent or in chat kept 42% or more. A
# model that may not retire a fact must not do it through a merge, so it has to keep more.
KEEP_SHARE = 0.4
KEEP_SHARE_UNTRUSTED = 0.6
STAGED_SHOWN = 10          # staged candidates one prompt lists
LOCK_STALE_S = 900
PROMPT_BYTES = 12000
MAX_ACTIONS = 12
CLUSTER_MIN, CLUSTER_MAX = 3, 8
AUTO_OPS = ("merge", "rewrite")
PROPOSAL_OPS = ("conflict", "retire", "remember", "rule")
NO_EFFECT_RUNS = 3         # a model whose last 3 runs left nothing that lasted is not asked again
_BACKTICK = re.compile(r"`([^`\n]{1,80})`")

CONSOLIDATE_SYSTEM = """You consolidate a software project's memory facts. Facts are injected into every new
coding-agent chat, so fewer, sharper facts are better. Return ONLY a JSON object:
{"actions": [ ... ]}  with at most %d actions. Allowed actions:
  {"op":"merge","ids":["id1","id2",...],"type":"constraint|decision|gotcha|reference","subject":"...","text":"...","addresses":"category"}
     one fact replaces several that say the same thing or belong together
  {"op":"rewrite","id":"id","subject":"...","text":"..."}   a sharper version of one fact
  {"op":"conflict","ids":["id1","id2"],"note":"..."}         two facts disagree; the newer one is kept and the older retired
  {"op":"retire","id":"id","reason":"..."}                    stale, history, covered by another fact (name its id), or unused;
     the reason says why in a full sentence and gives the id of the fact that covers it. Never retire a fact you also merge in this answer
  {"op":"remember","staged":N,"type":"...","subject":"...","text":"...","addresses":"category","evidence":"..."}  a new fact from staged candidate N
  {"op":"skip","staged":[N,...]}  staged candidates a later chat does not need (each one you leave unnamed is shown again)
  {"op":"rule","ids":["id1",...],"text":"..."}  facts that are a standing rule of this project, to move into
     the learned rules file (a person approves it). Only facts observed in 3+ sessions (see "sessions" below);
     one or two lines, no longer than the digest lines of the facts it replaces
Rules for "text": the first line is the rule itself, what to do or avoid, readable on its own (at most
160 characters; it is the only line injected into new chats). Then optionally "**Why:** ..." and
"**How to apply:** ...", each on its own line. The whole text at most 400 bytes. Keep every negation (never, not, no, avoid) and every
`backticked` identifier and file path of the facts you replace, or the change is rejected. Never invent
facts, numbers or paths. "subject" is a short noun phrase, never repeated at the start of "text".
Decide as a careful maintainer of this project would: keep what still prevents a mistake, merge what says
the same thing twice, retire what only records history or what `used=0/N` (injected N times, never relevant)
shows nobody needs. When two facts disagree, the newer one usually reflects the current code.
Skip anything you are unsure about: an empty "actions" list is a valid answer.""" % MAX_ACTIONS


def _read_state():
    try:
        with open(CONSOLIDATION_STATE, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_state(state):
    os.makedirs(os.path.dirname(CONSOLIDATION_STATE), exist_ok=True)
    _write_atomic(CONSOLIDATION_STATE, json.dumps(state, indent=1, sort_keys=True))


def _update_state(**changes):
    """Change these keys of the state as it is now. A run lasts minutes, and a copy read at its start
    would erase the fact a person extended or restored meanwhile (`keep_restored`)."""
    state = _read_state()
    state.update(changes)
    _write_state(state)


def in_cooldown(state, backlog):
    """The hours a run has to wait after the last one, or 0 when it may start."""
    hours = BACKLOG_COOLDOWN_H if backlog and not state.get("still_over") else RUN_COOLDOWN_H
    last = _age_days(state.get("last_attempt_at"))
    return hours if last is not None and last * 24 < hours else 0


def _age_days(iso):
    try:
        return (datetime.now() - datetime.fromisoformat(iso)).total_seconds() / 86400
    except (TypeError, ValueError):
        return None


def _pending_retires():
    """Fact ids with a retirement waiting for a person."""
    try:
        return {n[:-5] for n in os.listdir(RETIRE_PROPOSED) if n.endswith(".json")}
    except OSError:
        return set()


def _kept_by_person():
    """Fact ids whose retirement a person refused, or that a person restored or extended."""
    try:
        refused = {n[:-5] for n in os.listdir(os.path.join(RETIRE_PROPOSED, "rejected")) if n.endswith(".json")}
    except OSError:
        refused = set()
    return refused | set(_read_state().get("restored") or [])


def _keeps(text, other, share):
    """Whether fact `other` still says `text`: that share of its topic words, every name, path and
    number in it, and any negation."""
    words = _topic(text)
    exact = _identifiers(text) | set(re.findall(r"\d+", text))
    said = "%s %s" % (other.get("subject") or "", other.get("body") or "")
    return bool(words) and len(words & _topic(said)) / len(words) >= share \
        and all(re.search(r"(?<!\w)%s(?!\w)" % re.escape(x), said) for x in exact) \
        and _is_negative(text) <= _is_negative(said)


def _covered_by(fact, reason, active):
    """The active fact named in `reason` that keeps what `fact` says, or None."""
    for fid, other in active.items():
        if fid != fact["id"] and re.search(r"(?<![\w-])%s(?![\w-])" % re.escape(fid), reason) \
                and _keeps(fact.get("body", ""), other, KEEP_SHARE_UNTRUSTED):
            return fid
    return None


def already_said(text, facts):
    """Whether an active fact already says nearly all of `text`, so saving it again adds only tokens.
    Only a fact of the same polarity counts: "Push to main directly" reverses "Never push to main
    directly", it does not repeat it (review 2026-12-25; directives._same checks the same)."""
    neg = _is_negative(text)
    return any(is_active(f) and _is_negative("%s %s" % (f.get("subject") or "", f.get("body") or "")) == neg
               and _keeps(text, f, SAID_SHARE) for f in facts)


def settle_waiting():
    """Decide the retirements that older versions left waiting for a person: apply the ones today's
    rules would apply, drop the rest so the fact is an ordinary one again. A constraint keeps
    waiting, and so does what is past AUTO_RETIRE_MAX, for the next run. Returns (retired, dropped)."""
    if not _pending_retires() or not _take_lock():
        return 0, 0
    try:
        active = {f["id"]: f for f in load_facts() if is_active(f)}
        kept, retired, dropped = _kept_by_person(), [], 0
        for fid in sorted(_pending_retires()):
            path = os.path.join(RETIRE_PROPOSED, fid + ".json")
            fact = active.get(fid)
            if fact is not None and fact.get("type") == "constraint" and fid not in kept:
                continue
            try:
                with open(path, encoding="utf-8") as fh:
                    row = json.load(fh)
                row = row if isinstance(row, dict) else {}
            except (OSError, ValueError):
                row = {}
            reason = str(row.get("reason") or "")
            if fact is not None and fid not in kept and (
                    (_trusted_to_retire(row.get("model")) and len(reason) >= RETIRE_REASON_MIN)
                    or _covered_by(fact, reason, active)):
                if len(retired) >= AUTO_RETIRE_MAX:
                    continue
                _move(fact["path"], FORGOTTEN)
                del active[fid]
                retired.append({"op": "retire", "new_id": fid, "replaced": [fid], "subject": fact.get("subject"),
                                "reason": reason})
            else:
                dropped += 1
            os.remove(path)
        if retired:
            write_index()
            with open(CONSOLIDATION_RUNS, "a", encoding="utf-8") as fh:
                fh.write(json.dumps({"ts": _now(), "model": "waiting proposals", "applied": retired, "proposed": [],
                                     "rejected": []}, ensure_ascii=False) + "\n")
        return len(retired), dropped
    finally:
        try:
            os.remove(CONSOLIDATION_LOCK)
        except OSError:
            pass


def _propose_retire(fact, reason, model):
    """One file per fact; a second proposal for the same fact keeps the first. True when written."""
    os.makedirs(RETIRE_PROPOSED, exist_ok=True)
    path = os.path.join(RETIRE_PROPOSED, fact["id"] + ".json")
    if os.path.exists(path):
        return False
    _write_atomic(path, json.dumps({
        "fact_id": fact["id"], "type": fact.get("type"), "subject": fact.get("subject"),
        "body": fact.get("body"), "reason": " ".join(str(reason or "").split())[:300],
        "model": model, "proposed_at": _now()}, indent=1, ensure_ascii=False))
    return True


def _staged_pending():
    out = []
    try:
        with open(STAGED, encoding="utf-8") as fh:
            for line in fh:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if row.get("status") != "pending" or not row.get("candidate"):
                    continue
                if row.get("key") and int(row.get("count") or 1) < 2:
                    continue  # friction (LL-008) counts once it repeats in a second session
                out.append({"session_id": row.get("session_id"), "candidate": str(row["candidate"])[:300],
                            "kind": row.get("kind") or "correction", "sessions": int(row.get("count") or 1),
                            "addresses": row.get("addresses")})
    except OSError:
        pass
    return out


def _clusters(facts):
    """Groups of 3-8 active facts that share at least 3 topic words (words that are not in
    more than a third of all facts). A hint for the model, not a decision."""
    topics = {f["id"]: _topic(f.get("subject", "") + " " + f.get("body", "")) for f in facts}
    df = {}
    for words in topics.values():
        for w in words:
            df[w] = df.get(w, 0) + 1
    common = {w for w, n in df.items() if n > max(3, len(facts) / 3)}
    parent = {fid: fid for fid in topics}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    ids = list(topics)
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            if len((topics[a] & topics[b]) - common) >= 3:
                parent[find(a)] = find(b)
    groups = {}
    for fid in ids:
        groups.setdefault(find(fid), []).append(fid)
    out = []
    for members in groups.values():
        if len(members) >= CLUSTER_MIN:
            members = sorted(members)[:CLUSTER_MAX]
            shared = set.intersection(*(topics[m] for m in members)) - common
            sources = {next(f.get("source", "") for f in facts if f["id"] == m) for m in members}
            out.append({"ids": members, "words": sorted(shared)[:8], "sources": len(sources)})
    return sorted(out, key=lambda c: -len(c["ids"]))


def _usage(fid, stats):
    """'hits/injected' from fact-stats.json (chats where the fact was relevant / chats it rode the
    digest into), or None when it was never injected. The model's evidence for what nobody needs."""
    st = stats.get("facts", {}).get(fid) or {}
    injected = len(st.get("injected") or [])
    return "%d/%d" % (len(st.get("hits") or []), injected) if injected else None


def consolidation_candidates():
    facts = [f for f in load_facts() if is_active(f)]
    stats = _load_stats()
    pairs = [{"kind": k, "ids": [a, b], "note": msg} for k, a, b, msg in lint_facts(facts)
             if k in ("DUP-KEY", "DUP-BODY", "CONFLICT")]
    dup_prefix = []
    for f in facts:
        subj = (f.get("subject") or "").strip().lower()
        if subj and re.match(re.escape(subj) + r"\s*(?::|;| —)", f.get("body", "").strip().lower()):
            dup_prefix.append(f["id"])
    return {
        "active": len(facts), "cap": FACT_CAP, "pairs": pairs, "dup_prefix": sorted(dup_prefix),
        "sessions": observed_sessions(facts),
        "clusters": _clusters(facts), "unlinked": sorted(f["id"] for f in facts if not f.get("addresses")),
        "staged": _staged_pending(),
        "crux": [fid for fid, _ in crux_violations(facts)][:MAX_ACTIONS],
        "ineffective": sorted(fid for fid, st in _load_stats()["facts"].items()
                              if st.get("verdict") in ("more", "flat") and any(f["id"] == fid for f in facts)),
        "facts": {f["id"]: dict({k: f.get(k) for k in ("type", "subject", "body", "created", "addresses", "source")},
                                used=_usage(f["id"], stats)) for f in facts},
    }


def consolidation_due(state=None, cands=None):
    """(due, reason). Due on any of: 10 sessions, 7 days, AUTO_CONSOLIDATE_AT active facts, 5 staged candidates (corrections, repeated friction)."""
    state = _read_state() if state is None else state
    reasons = []
    if int(state.get("sessions_since") or 0) >= DUE_SESSIONS:
        reasons.append("%d sessions since the last run" % int(state["sessions_since"]))
    age = _age_days(state.get("last_run_at") or state.get("created_at"))
    if age is not None and age >= DUE_DAYS:
        reasons.append("%d days since the last run" % int(age))
    active = active_count() if cands is None else cands["active"]
    if active >= AUTO_CONSOLIDATE_AT:
        reasons.append("%d active facts, at or over %d" % (active, AUTO_CONSOLIDATE_AT))
    staged = len(_staged_pending()) if cands is None else len(cands["staged"])
    if staged >= DUE_STAGED:
        reasons.append("%d staged candidates" % staged)
    return bool(reasons), "; ".join(reasons)


def consolidation_prompt(cands):
    """The user message: candidates first, then the facts they name, then other facts, oldest
    first, until PROMPT_BYTES (system text included) is reached."""
    head = ["Active facts: %d (cap %d)." % (cands["active"], cands["cap"])]
    for p in cands["pairs"]:
        head.append("%s: %s" % (p["kind"], ", ".join(p["ids"])))
    if cands["dup_prefix"]:
        head.append("Subject repeated at the start of the body (rewrite): " + ", ".join(cands["dup_prefix"]))
    for c in cands["clusters"]:
        head.append("Cluster (%s): %s" % (" ".join(c["words"]) or "shared topic", ", ".join(c["ids"])))
    if cands.get("crux"):
        head.append("These facts are outside the crux format (rule line over %d characters or body over %d "
                    "bytes); rewrite each into it, keeping its meaning: %s"
                    % (RULE_CHARS, CRUX_BYTES, ", ".join(cands["crux"])))
    if cands.get("ineffective"):
        head.append("The mistake these facts address still recurs since they were written (rewrite them "
                    "sharper, or retire): " + ", ".join(cands["ineffective"]))
    for n, s in enumerate(cands["staged"][:STAGED_SHOWN]):
        head.append("Staged %s %d (seen in %d session%s%s): %s" % (
            s.get("kind", "correction").replace("_", " "), n, s.get("sessions", 1),
            "" if s.get("sessions", 1) == 1 else "s",
            ", addresses %s" % s["addresses"] if s.get("addresses") else "", s["candidate"]))
    named = []
    for p in cands["pairs"]:
        named += p["ids"]
    named += cands["dup_prefix"] + cands.get("ineffective", []) + cands.get("crux", [])
    for c in cands["clusters"]:
        named += c["ids"]
    facts = cands["facts"]
    order = [i for i in dict.fromkeys(named) if i in facts]
    order += sorted((i for i in facts if i not in order), key=lambda i: facts[i].get("created") or "")
    budget = PROMPT_BYTES - len(CONSOLIDATE_SYSTEM.encode("utf-8")) - 200
    text = "\n".join(head) + "\n\nFacts:\n"
    shown = 0
    for fid in order:
        f = facts[fid]
        block = "- id=%s type=%s subject=%s created=%s%s%s%s\n  %s\n" % (
            fid, f.get("type"), f.get("subject"), f.get("created"),
            " addresses=%s" % f["addresses"] if f.get("addresses") else "",
            " sessions=%d" % cands["sessions"][fid] if cands.get("sessions", {}).get(fid) else "",
            " used=%s" % f["used"] if f.get("used") else "",
            " ".join((f.get("body") or "").split()))
        if len((text + block).encode("utf-8")) > budget:
            break
        text += block
        shown += 1
    if shown < len(order):
        text += "(%d more facts not shown; leave them alone)\n" % (len(order) - shown)
    return text


BACKLOG_HEAD = """Memory is over its cap: %d active facts, cap %d, so %d too many. This batch is %s.
Reduce the count. Use "merge" for facts that say the same thing or belong together: the merged text
keeps every negation and `backticked` identifier of the facts it replaces and fits the format, so merge
two or three close facts rather than many loose ones. Use "retire" for a fact that is stale, only
history, no longer true, or unused (used=0/N); name the id of the fact that covers it when one does. Use "conflict" for two facts that disagree: the newer is
kept. Do not "rewrite" a fact you are not merging. Skip what you are unsure of."""


def _fact_age(f):
    """Sort key, oldest first: the created date. File times are not used: any status edit rewrites
    them, so two facts of the same day have no reliable order and a conflict between them is refused."""
    return f.get("created") or ""


def active_count():
    """Every active fact. One that waits for approval to retire is still injected, so it counts."""
    return sum(1 for f in load_facts() if is_active(f))


def backlog_prompts(cands):
    """Over the cap, one prompt per fact type, largest type first. Facts are sorted by subject so
    related ones sit together; a type too big for PROMPT_BYTES is split into more prompts."""
    facts = cands["facts"]
    waiting = _pending_retires() & set(facts)
    by_type = {}
    for fid, f in facts.items():
        if fid in waiting:
            continue
        by_type.setdefault(f.get("type") or "gotcha", []).append(fid)
    budget = PROMPT_BYTES - len(CONSOLIDATE_SYSTEM.encode("utf-8")) - 200
    over = cands["active"] - cands["cap"]
    if over <= 0:
        return []
    prompts = []
    for ftype, ids in sorted(by_type.items(), key=lambda kv: -len(kv[1])):
        if len(ids) < 2:
            continue
        ids.sort(key=lambda i: ((facts[i].get("subject") or "").lower(), i))
        blocks = []
        for fid in ids:
            f = facts[fid]
            blocks.append("- id=%s subject=%s created=%s%s%s\n  %s\n" % (
                fid, f.get("subject"), f.get("created"),
                " sessions=%d" % cands["sessions"][fid] if cands.get("sessions", {}).get(fid) else "",
                " used=%s" % f["used"] if f.get("used") else "",
                " ".join((f.get("body") or "").split())))
        size = len("".join(blocks).encode("utf-8"))
        parts = max(1, -(-size // (budget - 900)))
        per = -(-len(blocks) // parts)  # even parts: a one-fact tail can merge with nothing
        chunks = [blocks[i:i + per] for i in range(0, len(blocks), per)]
        for n, chunk in enumerate(chunks):
            part = "the %d %s facts" % (len(ids), ftype) + (
                " (part %d of %d)" % (n + 1, len(chunks)) if len(chunks) > 1 else "")
            prompts.append(BACKLOG_HEAD % (cands["active"], cands["cap"], over, part)
                           + (" %d of them wait for approval to retire and are not shown." % len(waiting)
                              if waiting else "")
                           + "\n\nFacts (type %s):\n" % ftype + "".join(chunk))
    return prompts


def staged_prompt(cands):
    """Over the cap, the prompt for the staged corrections and repeated friction, or None without any.
    The backlog prompts ask only for merges and retirements; without this pass a project that stays
    over the cap would never learn from a correction again."""
    if not cands["staged"]:
        return None
    return ("Only decide the staged candidates below: \"remember\" the ones a later chat needs (give its number as "
            "\"staged\"), and \"skip\" the rest by number. "
            "Leave the facts alone; they are listed so you do not repeat one.\n"
            + consolidation_prompt(dict(cands, pairs=[], dup_prefix=[], clusters=[], crux=[], ineffective=[])))


def _parse_actions(text):
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text or "", re.S)
    raw = m.group(1) if m else (text or "")[(text or "").find("{"):(text or "").rfind("}") + 1]
    try:
        data = json.loads(raw)
    except ValueError:
        return None
    acts = data.get("actions") if isinstance(data, dict) else None
    return [a for a in acts if isinstance(a, dict)] if isinstance(acts, list) else None


def _identifiers(text):
    found = {m.strip() for m in _BACKTICK.findall(text or "") if m.strip()}
    found |= {m.group(1) for m in _PATH_RE.finditer(text or "")}
    return found


def _check_text(new_text, olds, subject="", keep=KEEP_SHARE):
    """None when the new text keeps what the replaced facts said, else why not."""
    if len(new_text) < 10:
        return "text must be at least 10 characters"
    issues = crux_issues(new_text)
    if issues:
        return issues[0]
    old_bodies = [o.get("body", "") for o in olds]
    if any(_is_negative(b) for b in old_bodies) and not _is_negative(new_text):
        return "drops a negation the replaced fact carried"
    missing = [i for b in old_bodies for i in _identifiers(b)
               if i not in new_text and os.path.basename(i) not in new_text]
    if missing:
        return "drops identifier %s" % missing[0]
    said = _topic("%s %s" % (subject, new_text))
    for o in olds:
        words = _topic(o.get("body", ""))
        share = len(words & said) / len(words) if words else 1.0
        if share < keep:
            return "keeps %d%% of what %s says (at least %d%% needed)" % (share * 100, o.get("id"), keep * 100)
    return None


def _reshape(text):
    """Put an over-long rule line into the crux format instead of rejecting a sound merge for its
    layout: the first clause that fits is the rule, the rest moves under **Why:**. Words are only
    moved, so every check on content still applies; text that cannot be split is returned as is."""
    # A model often writes the labels inline; each belongs on its own line, where the digest and the
    # split below expect it.
    text = re.sub(r"[ \t]+(\*\*(?:Why|How to apply):\*\*)", r"\n\1", text)
    lines = [ln.strip() for ln in text.split("\n") if ln.strip()]
    text = "\n".join(lines)
    if not lines or len(lines[0]) <= RULE_CHARS:
        return text
    for pattern in (r"(?<=[.!?])\s+", r";\s+", r"\s+(?:—|--)\s+", r",?\s+(?=because |since |so that )"):
        cuts = [m for m in re.finditer(pattern, lines[0]) if 20 <= m.start() <= RULE_CHARS - 1]
        if not cuts:
            continue
        rule, rest = lines[0][:cuts[-1].start()].rstrip(), lines[0][cuts[-1].end():].strip()
        if rule.count("`") % 2 or not rest:
            continue
        tail = lines[1:]
        if tail and tail[0].startswith("**Why:**"):
            tail[0] = "**Why:** %s %s" % (rest, tail[0][len("**Why:**"):].strip())
        else:
            tail.insert(0, "**Why:** " + rest[0].upper() + rest[1:])
        return "\n".join([rule if rule[-1] in ".!?" else rule + "."] + tail)
    return text


# The trim that needs no model: without it a project with no cursor-agent grew without limit (this
# repo: 53 active facts, then 70, 72 and 73 over four runs, cap 40).
OVERFLOW_MIN_AGE_DAYS = 14
SAID_SHARE = 0.85
USER_SOURCE = "user instruction"  # how directives.py marks what the user said


def _is_rule(f):
    """A constraint, or an instruction the user gave in chat (`directives.SOURCE`), merged or not."""
    return f.get("type") == "constraint" or str(f.get("source") or "").startswith(USER_SOURCE)


def archive_overflow(dry_run=False, force=False):
    """At AUTO_CONSOLIDATE_AT active facts (or with `force`, after a backlog run), move the facts with the
    least evidence behind them to memory/archived/, where `search` still finds them and `restore`
    brings them back. Returns the facts moved.

    First the old ones that never matched a chat, down to FACT_CAP. If that leaves AUTO_CONSOLIDATE_AT or
    more, the newer and used facts and then the rules too, but only until the count is under it, so
    memory stays bounded. Never a fact a person restored, extended or refused to retire. An `expires`
    date does not protect: promotion and decay set one too. Waits while a run is merging."""
    facts = [f for f in load_facts() if is_active(f)]
    if len(facts) <= FACT_CAP or (not force and (len(facts) < AUTO_CONSOLIDATE_AT or _running())):
        return []
    stats = _load_stats()["facts"]
    kept = _kept_by_person()

    linked = {i["id"] for i in load_links().get("items", []) if i.get("kind") == "fact"
              and any(e[0] in ("mentions", "source") for e in i["edges"])}

    def used(f):
        return len((stats.get(f["id"]) or {}).get("hits") or [])

    def evidence(f):
        # A hit needs a file link, so only a linked fact that was shown and never matched has
        # evidence against it; a fact about no file says nothing either way and goes by age.
        shown = len((stats.get(f["id"]) or {}).get("injected") or []) if f["id"] in linked else 0
        return (f.get("confidence") == "HIGH", -shown, bool(f.get("addresses")), f.get("created") or "")

    pool = [f for f in facts if f["id"] not in kept]
    first = [f for f in pool if not _is_rule(f) and not used(f)
             and (_age_days(f.get("created")) or 0) >= OVERFLOW_MIN_AGE_DAYS]
    doomed = sorted(first, key=evidence)[:len(facts) - FACT_CAP]
    still_over = len(facts) - len(doomed) - (AUTO_CONSOLIDATE_AT - 1)
    if still_over > 0:
        gone = {f["id"] for f in doomed}
        rest = [f for f in pool if f["id"] not in gone]
        doomed += sorted(rest, key=lambda f: (_is_rule(f), used(f), evidence(f)))[:still_over]
    if doomed and not dry_run:
        run = {"ts": _now(), "model": "cap", "applied": [], "proposed": [], "rejected": []}
        for f in doomed:
            _move(f["path"], ARCHIVED)
            run["applied"].append({"op": "archive", "new_id": f["id"], "replaced": [f["id"]], "subject": f.get("subject"),
                                   "reason": "trimmed: %d active facts, and this one had the least evidence behind it; "
                                             "still in search, `restore %s` brings it back" % (len(facts), f["id"])})
        write_index()
        with open(CONSOLIDATION_RUNS, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(run, ensure_ascii=False) + "\n")
    return doomed


def keep_restored(fid):
    """Remember that a person brought `fid` back or extended it, so the trim never archives it."""
    _update_state(restored=sorted(set(_read_state().get("restored") or []) | {fid}))


def _trusted_to_retire(model):
    return str(model or "").startswith(TRUSTED_RETIRE) or os.environ.get("AGENT_SPEC_TRUST_LOCAL_MODEL") == "1"


def apply_actions(actions, model="in-chat", staged=(), retire_budget=None, named_only=False):
    """Validate and apply. Returns the run record written to consolidation-runs.jsonl.
    `staged` is the staged candidates the prompt showed: only those become `reviewed`. With
    `named_only` (a background model run), only the ones an action names ("staged": N on a
    remember, or a skip) do: a 7B model that answered nothing once marked every row it saw."""
    import contextlib
    import io
    active = {f["id"]: f for f in load_facts() if is_active(f)}
    used = set()
    auto_retired = retire_budget if retire_budget is not None else [0]  # shared across a run's passes
    trusted = _trusted_to_retire(model)
    kept_ids = _kept_by_person()
    # An id the same answer also merges or rewrites is that action's to decide: a separate
    # retirement of it would stand even when the merge is rejected.
    merging = {str(i) for x in (actions or []) if isinstance(x, dict) and x.get("op") in AUTO_OPS
               for i in (x.get("ids") or ([x["id"]] if x.get("id") else []))}
    # One reason pasted on several facts judges none of them (live run 2026-12-19: six retirements,
    # all "no longer relevant as the issue has been resolved"). A person would have to sort them out.
    reasons = [" ".join(str(x.get("reason") or "").lower().split()) for x in actions or []
               if isinstance(x, dict) and x.get("op") == "retire"]
    run = {"ts": _now(), "model": model, "applied": [], "proposed": [], "rejected": []}
    _NO_AUTOSTART.append(1)

    def reject(a, why):
        run["rejected"].append({"op": str(a.get("op"))[:20], "ids": a.get("ids") or [a.get("id")], "why": why})

    named_staged = set()
    for a in (actions or [])[:MAX_ACTIONS * 2]:
        op = a.get("op")
        if op in ("remember", "skip"):
            raw = a.get("staged")
            for n in (raw if isinstance(raw, list) else [raw]):
                if isinstance(n, int) or (isinstance(n, str) and n.isdigit()):
                    named_staged.add(int(n))
        if op == "skip":
            continue
        if op not in AUTO_OPS + PROPOSAL_OPS:
            reject(a, "unknown op %r" % str(op)[:20])
            continue
        ids = [str(i) for i in (a.get("ids") or ([a["id"]] if a.get("id") else []))]
        if op != "remember":
            again = [i for i in ids if i in used]
            if again:
                reject(a, "id %s already used in this run" % again[0])
                continue
            gone = [i for i in ids if i not in active]
            if gone:
                reject(a, "%s is not an active fact" % gone[0])
                continue
        if op == "rule":
            why = _rule_check(ids, str(a.get("text") or "").strip(), active)
            if why:
                reject(a, why)
                continue
            pid = write_rule_proposal(ids, str(a.get("text")).strip(), active, model)
            run["proposed"].append({"op": op, "ids": ids, "id": pid, "note": str(a.get("text"))[:300]})
            used.update(ids)
            continue
        if op in ("retire", "conflict"):
            reason = " ".join(str(a.get("reason") or a.get("note") or "").split())[:300]
            if op == "conflict":
                if len(ids) != 2:
                    reject(a, "conflict takes two ids")
                    continue
                pair = sorted((active[i] for i in ids), key=_fact_age)
                if _fact_age(pair[0]) == _fact_age(pair[1]):
                    reject(a, "conflict between facts of the same age: no newer one to keep")
                    continue
                target, kept = pair[0], pair[1]
                reason = "conflicts with the newer %s%s" % (kept["id"], ": " + reason if reason else "")
            else:
                target, kept = active[ids[0]], None
                if target["id"] in merging:
                    reject(a, "%s is also in a merge or rewrite in this answer; that action decides it" % target["id"])
                    continue
                if len(reason) < RETIRE_REASON_MIN:
                    reject(a, "a retirement needs a reason of at least %d characters that says why" % RETIRE_REASON_MIN)
                    continue
                if not trusted and reasons.count(reason.lower()) > 1:
                    reject(a, "the same reason was given for %d facts" % reasons.count(reason.lower()))
                    continue
            if target["id"] in kept_ids:
                reject(a, "a person chose to keep %s" % target["id"])
                continue
            still = {i: f for i, f in active.items() if i not in used and i not in merging}
            if not trusted and op == "retire" and not _covered_by(target, reason, still):
                reject(a, "the reason names no active fact that says what %s says" % target["id"])
                continue
            if not trusted and op == "conflict":
                reject(a, "a local model may not decide which of two facts is right")
                continue
            if target.get("type") != "constraint" and auto_retired[0] >= AUTO_RETIRE_MAX:
                reject(a, "over the limit of %d retirements a run; the next one decides it" % AUTO_RETIRE_MAX)
                continue
            if target.get("type") == "constraint":
                if not _propose_retire(target, reason, model):
                    reject(a, "a retirement of %s is already waiting for approval" % target["id"])
                    continue
                run["proposed"].append({"op": op, "ids": ids, "note": reason})
            else:
                _move(target["path"], FORGOTTEN)
                auto_retired[0] += 1
                entry = {"op": op, "new_id": target["id"], "replaced": [target["id"]],
                         "subject": target.get("subject"), "reason": reason}
                if kept:
                    entry["kept"] = kept["id"]
                run["applied"].append(entry)
            used.update(ids)
            continue
        if op in PROPOSAL_OPS:
            if op == "remember":
                if already_said(str(a.get("text") or ""), active.values()):
                    reject(a, "an active fact already says this")
                    continue
                one = argparse.Namespace(type=a.get("type") if a.get("type") in TYPES else "gotcha",
                                         subject=" ".join(str(a.get("subject") or "learned").split())[:80],
                                         text=[str(a.get("text") or "")], source="learn-consolidate",
                                         addresses=a.get("addresses"), evidence=str(a.get("evidence") or "")[:300])
                out = io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                    code = cmd_propose(one)
                if code:
                    reject(a, "proposal refused (text must be 10-600 characters)")
                    continue
            run["proposed"].append({"op": op, "ids": ids, "note": str(a.get("note") or a.get("reason")
                                                                     or a.get("subject") or "")[:300]})
            used.update(ids)
            continue
        if len(run["applied"]) >= MAX_ACTIONS:
            reject(a, "over the %d-action limit" % MAX_ACTIONS)
            continue
        if op == "merge" and len(ids) < 2:
            reject(a, "merge needs at least two ids")
            continue
        if op == "rewrite" and len(ids) != 1:
            reject(a, "rewrite takes one id")
            continue
        olds = [active[i] for i in ids]
        ftype = a.get("type") if a.get("type") in TYPES else olds[0].get("type")
        subject = " ".join(str(a.get("subject") or olds[0].get("subject") or "").split())
        raw = str(a.get("text") or "").strip()
        # Crux format keeps its line breaks (rule, **Why:**, **How to apply:**); plain text is one line.
        text = raw if "**" in raw else " ".join(raw.split())
        if not 3 <= len(subject) <= 80:
            reject(a, "subject must be 3-80 characters")
            continue
        if op == "merge":  # a rewrite exists to fix the format, so one that does not is refused
            text = _reshape(text)
        why = _check_text(text, olds, subject, KEEP_SHARE if trusted else KEEP_SHARE_UNTRUSTED)
        if why is None and op == "rewrite" and text.strip() == olds[0].get("body", "").strip() \
                and subject == olds[0].get("subject"):
            why = "no change"
        if why:
            reject(a, why)
            continue
        addresses = sorted({x for o in olds for x in re.split(r"[,\s]+", o.get("addresses") or "") if x}
                           | {x for x in re.split(r"[,\s]+", str(a.get("addresses") or "").lower()) if x})
        # The replacement lives as long as the longest-lived fact it replaces; a constraint or a
        # fact with no expiry makes it permanent.
        permanent = ftype == "constraint" or any(not o.get("expires") for o in olds)
        expires = None if permanent else max(o["expires"] for o in olds)
        one = argparse.Namespace(type=ftype, subject=subject, text=[text],
                                 source="%sconsolidation %s (%s)" % (
                                     USER_SOURCE + ", " if any(str(o.get("source") or "").startswith(USER_SOURCE)
                                                               for o in olds) else "", run["ts"][:10], model),
                                 confidence=None,
                                 expires=expires, provenance="learn-consolidate",
                                 addresses=",".join(addresses) or None, supersedes=",".join(ids))
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = cmd_add(one)
        m = re.search(r"^remembered: (\S+)", out.getvalue(), re.M)
        if code or not m:
            reject(a, (out.getvalue().strip().splitlines() or ["add refused"])[0][:120])
            continue
        used.update(ids)
        run["applied"].append({"op": op, "new_id": m.group(1), "replaced": ids, "subject": subject})
    _NO_AUTOSTART.clear()
    if auto_retired[0]:
        write_index()
    os.makedirs(os.path.dirname(CONSOLIDATION_RUNS), exist_ok=True)
    with open(CONSOLIDATION_RUNS, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(run, ensure_ascii=False) + "\n")
    staged = list(staged or [])
    if named_only:
        staged = [s for i, s in enumerate(staged) if i in named_staged]
    run["staged_reviewed"] = _mark_staged_reviewed(staged)
    return run


STAGED_SINGLE_DAYS = 30   # a friction row seen in one session only expires after this many days


@with_staged_lock
def recheck_staged():
    """Retire pending staged rows the current guards would refuse, so the backlog is not stale
    forever. Found 2026-12-25: 14 of 20 rows came from one pass before the guard in
    agent-spec-receipt.py friction(), 12 named files that exist nowhere, and 7 one-session rows
    could never reach the two sessions friction needs. Returns {status: count}."""
    try:
        with open(STAGED, encoding="utf-8") as fh:
            rows = [json.loads(line) for line in fh if line.strip()]
    except (OSError, ValueError):
        return {}
    cutoff = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - STAGED_SINGLE_DAYS * 86400))
    changed = {}
    for r in rows:
        if not isinstance(r, dict) or r.get("status") != "pending":
            continue
        why = None
        key = str(r.get("key") or "")
        if r.get("kind") == "missing_path" and key.startswith("missing:"):
            rel = key[len("missing:"):]
            named = [p for p in re.findall(r"`([^`]+)`", str(r.get("candidate") or "")) if p != rel]
            if os.path.exists(os.path.join(ROOT, rel)):
                why = "stale: the path exists now"
            elif not named:
                why = "stale: says where to look nowhere (staged before the guard)"
            elif not any(os.path.exists(os.path.join(ROOT, p)) for p in named):
                why = "stale: the files it points to are gone"
        elif key and int(r.get("count") or 1) < 2 and str(r.get("first_ts") or r.get("ts") or "") < cutoff:
            why = "expired: seen in one session only, over %d days ago" % STAGED_SINGLE_DAYS
        if why:
            status = why.split(":")[0]
            r["status"], r["reviewed"], r["why"] = status, _today(), why
            changed[status] = changed.get(status, 0) + 1
    if changed:
        _write_atomic(STAGED, "".join(json.dumps(r, sort_keys=True) + "\n" for r in rows))
    return changed


@with_staged_lock
def _mark_staged_reviewed(staged):
    """After the model has answered, the staged rows it was shown are `reviewed`, so the same
    candidate is not sent again. Rows past STAGED_SHOWN, or staged while the model was thinking, stay
    pending. A signature that recurs later starts a new pending row."""
    shown = {(s["session_id"], s["candidate"]) for s in staged}
    if not shown:
        return 0
    rows = []
    try:
        with open(STAGED, encoding="utf-8") as fh:
            for line in fh:
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    continue
    except OSError:
        return 0
    n = 0
    for r in rows:
        if r.get("status") == "pending" and (r.get("session_id"), str(r.get("candidate") or "")[:300]) in shown:
            r["status"], r["reviewed"] = "reviewed", _today()
            n += 1
    _write_atomic(STAGED, "".join(json.dumps(r, sort_keys=True) + "\n" for r in rows))
    return n


def _ask_model(system, user):
    """(text, model) from llm.py's chain; raises RuntimeError when nothing answers. The platform
    package sits next to this script both in the clone (bin/) and installed (.agent-spec/bin/)."""
    here = BIN_DIR
    if here not in sys.path:
        sys.path.insert(0, here)
    try:
        # Loaded at run time, as the session-end hook loads platform modules: the harness must
        # keep working when the platform extra is not installed (DEC-03), so no static import.
        import importlib
        llm = importlib.import_module("aspec_platform.llm")
    except Exception as exc:
        raise RuntimeError("platform not installed: %s" % type(exc).__name__)
    try:
        out = llm.complete(system, user)
    except llm.LLMError as exc:
        raise RuntimeError(str(exc))
    return out["text"], out.get("model") or "model"


def _running():
    """Whether another process is in the middle of a consolidation run."""
    try:
        return time.time() - os.path.getmtime(CONSOLIDATION_LOCK) <= LOCK_STALE_S
    except OSError:
        return False


def _take_lock():
    try:
        if time.time() - os.path.getmtime(CONSOLIDATION_LOCK) > LOCK_STALE_S:
            os.remove(CONSOLIDATION_LOCK)
    except OSError:
        pass
    try:
        os.makedirs(os.path.dirname(CONSOLIDATION_LOCK), exist_ok=True)
        os.close(os.open(CONSOLIDATION_LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
        return True
    except OSError:
        return False


def _log_automation(name, status, reason, started, session=None):
    row = {"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "name": name, "status": status,
           "reason": reason[:200], "source": "hook",
           "duration_ms": int((datetime.now() - started).total_seconds() * 1000)}
    if session:
        row["session"] = str(session)[:128]
    try:
        metrics = os.path.join(SPEC, "metrics")
        os.makedirs(metrics, exist_ok=True)
        with open(os.path.join(metrics, "automation.jsonl"), "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, separators=(",", ":")) + "\n")
    except OSError:
        pass


def _lasting(entry, active_ids):
    """Whether one applied action still holds: a retirement or archive whose fact is still out, or
    a merge / rewrite whose new fact is still active (an undo moves it out)."""
    if entry.get("op") in ("retire", "archive"):
        return not any(i in active_ids for i in entry.get("replaced") or [])
    return entry.get("new_id") in active_ids


def no_lasting_effect(model, runs=NO_EFFECT_RUNS):
    """True when `model`'s last `runs` runs all left nothing that lasted. Measured 2026-12-25:
    qwen2.5-coder:7b ran 23 times (29.4 minutes of model time), and all 16 actions it applied
    were later undone, while the in-chat path that works was never offered."""
    if not model or model in ("in-chat", "cap", "waiting proposals"):
        return False
    rows = []
    try:
        with open(CONSOLIDATION_RUNS, encoding="utf-8") as fh:
            for line in fh:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict) and row.get("model") == model:
                    rows.append(row)
    except OSError:
        return False
    if len(rows) < runs:
        return False
    active_ids = {f.get("id") for f in load_facts() if is_active(f)}
    return not any(_lasting(e, active_ids) for row in rows[-runs:] for e in row.get("applied") or []
                   if isinstance(e, dict))


def _next_model():
    """The model llm.complete() would use, without calling it, when that is a local Ollama model;
    None when cursor-agent goes first (its model is named only in its answer) or it is unknown."""
    try:
        if BIN_DIR not in sys.path:
            sys.path.insert(0, BIN_DIR)
        import importlib
        st = importlib.import_module("aspec_platform.llm").status()
    except Exception:
        return None
    if st.get("provider") == "none" or (st.get("cursor") and not st.get("cursor_down")):
        return None
    return st.get("ollama")


def consolidate_run(force=False, log=False, session=None):
    """One P2 run when due (or forced): returns the line it prints."""
    started = datetime.now()
    settle_waiting()
    state = _read_state()
    cands = consolidation_candidates()
    due, reason = consolidation_due(state, cands)
    if not due and not force:
        return "not due (%d sessions since the last run)" % int(state.get("sessions_since") or 0)
    backlog = cands["active"] >= AUTO_CONSOLIDATE_AT or (force and cands["active"] > FACT_CAP)
    cooldown = in_cooldown(state, backlog)
    if not force and cooldown:
        return "due (%s) but in the %d h cooldown" % (reason, cooldown)
    if not _take_lock():
        return "another consolidation is running"
    try:
        _update_state(last_attempt_at=_now(), still_over=False)
        nothing = not (cands["pairs"] or cands["dup_prefix"] or cands["clusters"] or cands["staged"]
                       or cands.get("ineffective") or cands.get("crux")) \
            and cands["active"] <= FACT_CAP
        if nothing:
            line, status, model = "nothing to consolidate", "ok", None
        else:
            shown = cands["staged"][:STAGED_SHOWN]
            prompts = [(p, ()) for p in (backlog_prompts(cands)[:BACKLOG_PASSES] if backlog else [])]
            if not prompts:
                prompts = [(consolidation_prompt(cands), shown)]
            elif shown:  # first: a pass that brings the count under the cap ends the run
                prompts.insert(0, (staged_prompt(cands), shown))
            totals, answered, model, status = [0, 0, 0], 0, None, "ok"
            budget = [0]
            weak = None if force else _next_model()
            if weak and no_lasting_effect(weak):
                _update_state(needs_chat=True, due_reason=reason)
                line = ("%s left nothing that lasted in its last %d runs; not asked. The digest will ask once "
                        "for /agent-spec-learn consolidate" % (weak, NO_EFFECT_RUNS))
                if backlog:
                    line += "; trimmed %d" % len(archive_overflow(force=True))
                if log:
                    _log_automation("learn-consolidate", "skipped", line, started, session)
                return line
            for n, (prompt, staged) in enumerate(prompts):
                try:
                    text, model = _ask_model(CONSOLIDATE_SYSTEM, prompt)
                except RuntimeError as exc:
                    if n:
                        break  # keep what the earlier passes applied
                    _update_state(needs_chat=True, due_reason=reason)
                    line = "no model answered (%s); the digest will ask once for /agent-spec-learn consolidate" \
                        % str(exc)[:120]
                    if backlog:
                        line += "; trimmed %d" % len(archive_overflow(force=True))
                    if log:
                        _log_automation("learn-consolidate", "skipped", line, started, session)
                    return line
                actions = _parse_actions(text)
                if actions is None:
                    continue
                answered += 1
                if backlog and staged:  # this pass was told to leave the facts alone
                    actions = [a for a in actions if a.get("op") == "remember"]
                run = apply_actions(actions, model, staged=staged, retire_budget=budget, named_only=True)
                for i, k in enumerate(("applied", "proposed", "rejected")):
                    totals[i] += len(run[k])
                if backlog and active_count() <= FACT_CAP:
                    break
            trimmed = len(archive_overflow(force=True)) if backlog else 0  # after the model: a merge keeps more
            if backlog and answered:
                _update_state(still_over=active_count() > FACT_CAP)
            if not answered:
                line, status = "%s answered without a JSON actions object; nothing changed" % model, "failed"
            else:
                line = "%s: applied %d, proposed %d, rejected %d" % ((model,) + tuple(totals))
                if backlog:
                    line += " (backlog: %d of %d pass(es), trimmed %d, %d active facts, cap %d)" % (
                        answered, len(prompts), trimmed, active_count(), FACT_CAP)
        if status == "ok":
            _update_state(sessions_since=0, last_run_at=_now(), needs_chat=False, flag_shown=False, due_reason=None)
        if log:
            _log_automation("learn-consolidate", status, line, started, session)
        return line
    finally:
        try:
            os.remove(CONSOLIDATION_LOCK)
        except OSError:
            pass


def consolidation_tick():
    state = _read_state()
    state.setdefault("created_at", _now())
    state["sessions_since"] = int(state.get("sessions_since") or 0) + 1
    _write_state(state)
    return state


def consolidation_digest_line():
    """One line, once, when a run is due and no model could do it."""
    state = _read_state()
    if not state.get("needs_chat") or state.get("flag_shown"):
        return ""
    state["flag_shown"] = True
    try:
        _write_state(state)
    except OSError:
        return ""
    return ("- memory consolidation due (%s): run /agent-spec-learn consolidate, or "
            "agent-spec-memory.py consolidate --dismiss" % (state.get("due_reason") or "see the dashboard"))[:240]


def undo_consolidation(new_id):
    fact = next((f for f in load_facts() if f.get("id") == new_id), None)
    retired = os.path.join(FORGOTTEN, new_id + ".md")
    if fact is None and not os.path.isfile(retired):  # moved out by archive_overflow
        retired = os.path.join(ARCHIVED, new_id + ".md")
    if fact is None and os.path.isfile(retired):  # LL-021: a retirement is undone by bringing the fact back
        os.makedirs(FACTS, exist_ok=True)
        os.replace(retired, os.path.join(FACTS, new_id + ".md"))
        keep_restored(new_id)
        write_index()
        return "undid the retirement of %s: it is active again" % new_id, 0
    if fact is None:
        return "no fact with id '%s' in memory/facts/" % new_id, 2
    targets = [fact.get("supersedes")] + [m for m in re.split(r"[,\s]+", fact.get("merges") or "") if m]
    restored = []
    for target in [t for t in targets if t]:
        path = os.path.join(FACTS, target + ".md")
        archived = os.path.join(ARCHIVED, target + ".md")
        if not os.path.exists(path) and os.path.exists(archived):
            os.replace(archived, path)
        if os.path.exists(path):
            set_status(path, "active")
            restored.append(target)
    _move(fact["path"], FORGOTTEN)
    write_index()
    return "undid %s: restored %s" % (new_id, ", ".join(restored) or "nothing"), 0


def _remember_shown(staged):
    """Which staged rows the in-chat prompt listed, so --apply marks those and no others."""
    state = _read_state()
    state["staged_shown"] = [{"session_id": s["session_id"], "candidate": s["candidate"]} for s in staged]
    _write_state(state)


def cmd_consolidate(args):
    if args.json:
        print(json.dumps(consolidation_candidates(), indent=1, ensure_ascii=False))
        return 0
    if args.due:
        due, reason = consolidation_due()
        print(json.dumps({"due": due, "reason": reason, "state": _read_state()}))
        return 0
    if args.prompt:
        cands = consolidation_candidates()
        if active_count() > FACT_CAP:  # the in-chat path drains a backlog the same way the job does
            batches = backlog_prompts(cands)
            staged_at = len(batches) if batches and cands["staged"] else None  # the last batch
            if staged_at is not None:
                batches.append(staged_prompt(cands))
            n = min(max(1, args.batch), len(batches)) if batches else 0
            if batches:
                _remember_shown(cands["staged"][:STAGED_SHOWN] if n - 1 == staged_at else [])
                print(CONSOLIDATE_SYSTEM + "\n\n" + batches[n - 1] + "\n\n(Backlog batch %d of %d. After --apply, "
                      "run --prompt --batch %d for the next one, until the count is under the cap.)"
                      % (n, len(batches), n + 1 if n < len(batches) else 1))
                return 0
        _remember_shown(cands["staged"][:STAGED_SHOWN])
        print(CONSOLIDATE_SYSTEM + "\n\n" + consolidation_prompt(cands))
        return 0
    if args.apply:
        try:
            with open(args.apply, encoding="utf-8") as fh:
                actions = _parse_actions(fh.read())
        except OSError as exc:
            print("cannot read %s: %s" % (args.apply, exc), file=sys.stderr)
            return 2
        if actions is None:
            print("%s holds no {\"actions\": [...]} object" % args.apply, file=sys.stderr)
            return 2
        shown = _read_state().get("staged_shown")
        if shown is None:  # the actions were written from --json, which lists them all
            shown = [] if active_count() > FACT_CAP else _staged_pending()[:STAGED_SHOWN]
        run = apply_actions(actions, "in-chat", staged=shown)
        _update_state(staged_shown=None, sessions_since=0, last_run_at=_now(), needs_chat=False, flag_shown=False,
                      due_reason=None)
        print("applied %d, proposed %d, rejected %d" % (len(run["applied"]), len(run["proposed"]),
                                                        len(run["rejected"])))
        for r in run["rejected"]:
            print("  rejected %s %s: %s" % (r["op"], ",".join(str(i) for i in r["ids"] if i), r["why"]))
        return 0
    if args.undo:
        line, code = undo_consolidation(args.undo)
        print(line, file=sys.stderr if code else sys.stdout)
        return code
    if args.dismiss:
        state = _read_state()
        state.update(sessions_since=0, last_run_at=_now(), needs_chat=False, flag_shown=False, due_reason=None)
        _write_state(state)
        print("consolidation dismissed; the next one is due after %d sessions or %d days" % (DUE_SESSIONS, DUE_DAYS))
        return 0
    if args.tick:
        consolidation_tick()
    if args.run or args.tick:
        print(consolidate_run(args.force, args.log, args.session))
    return 0
