"""Standing instructions the user gives in chat, saved as facts in the user's own words.

The hooks keep every prompt in the session threads (`history.jsonl`). This reads the new ones
and saves a sentence as a fact in one of two cases:

  1. it says itself that it outlives the task: "from now on ...", "in this repo ...",
     "we always ...", "our convention is ...", "I prefer ...";
  2. it is a plain "always / never / don't / make sure ..." that came up in two different chats.
     Once may be about the task at hand ("never touch auth/legacy.py"); twice is a habit the
     user should not have to repeat. The same task sent again (its chat died, or was started
     over) is still once; the same rules above another task are twice.

Only the first TYPED_MAX characters of a prompt are read: past that it is a pasted log or
document, whose "we always ..." is not the user's instruction.

No model is involved, so nothing is paraphrased. A new instruction replaces an earlier learned
one it contradicts. One that a person retired is never saved again.
"""
import argparse
import contextlib
import io
import json
import os
import re

from .common import (
    CONFLICT_SIMILARITY,
    METRICS,
    SPEC,
    _NO_AUTOSTART,
    _is_negative,
    _jaccard,
    _jsonl,
    _now,
    _topic,
    _write_atomic,
    is_active,
    load_facts,
    parse_fact,
)
from .consolidate import USER_SOURCE as SOURCE
from .links import FORGOTTEN
from .store import RULE_CHARS, cmd_add

STATE = os.path.join(SPEC, "memory", ".directives-state.json")
PER_RUN = 5
SAME = 0.6          # two sentences this alike are the same instruction
RESENT = 0.6        # two prompts this alike, apart from their instructions, are one task sent twice
FILLER = frozenset(("please", "thanks", "thank", "kindly", "hi", "hello", "hey"))
TYPED_MAX = 8000    # chars of a prompt read for instructions; history.jsonl keeps far more
LEAD = r"(?i)^(?:and |also |but |so |please |note:? )*"
DURABLE = re.compile(LEAD + r"(?:from now on|going forward|in (?:the )?future|from here on|as a rule"
                     r"|(?:in|for|across) (?:this|our|the whole|all(?: of)? our) (?:repo|repository|project|projects|codebase|code base|team)"
                     r"|(?:i|we) (?:always|never|prefer|do not use|don'?t use|only use|usually use)"
                     r"|our (?:convention|standard|rule|policy|style)\b|remember that|keep in mind that)\b")
REPEATABLE = re.compile(LEAD + r"(?:always|never|don'?t|do not|make sure|ensure|stop \w+ing)\b"
                        r"|\b(?:should|must) (?:not|never|always)\b")
# About this task or this moment, not a standing rule.
MOMENT = re.compile(r"(?i)\b(?:this (?:time|task|pr|change|commit|file|chat|one|issue|bug)|for now|right now|today|yet|"
                    r"just now|already|still|above|below|again|anymore|(?:any|every|no)(?:thing)? (?:else|other)|nothing else)\b")
# "fix the test, but do not use lenient": the standing half is a clause of its own.
CLAUSE = re.compile(r"(?i)(?:[,;]| -+| —)\s*(?:but |and |also |please )*(?=(?:always|never|don'?t|do not|make sure)\b)")


def _strip_pasted(prompt):
    """Lines of a prompt outside code fences, quotes, pasted tags, headings and tables, cut at TYPED_MAX."""
    cut = len(prompt) > TYPED_MAX
    if cut:  # up to the last whole sentence: half of one can say the opposite
        prompt = re.sub(r"[^\n.!?]*\Z", "", prompt[:TYPED_MAX])
    text = re.sub(r"```.*?(?:```|\Z)", "\n", prompt, flags=re.S)
    # In a cut prompt a pasted tag may have lost its end; what follows it is still pasted.
    text = re.sub(r"<([a-zA-Z_][\w-]*)[^>]*>.*?(?:</\1>%s)" % (r"|\Z" if cut else ""), "\n", text, flags=re.S)
    return [ln for ln in text.split("\n") if not re.match(r"\s*[>|#]", ln)]


def sentences(prompt, lines=None):
    """Candidate sentences of a prompt, outside code fences, quotes, pasted tags and tables."""
    out = []
    for ln in (_strip_pasted(prompt) if lines is None else lines):
        whole = re.split(r"(?<=[.!?])\s+", re.sub(r"^\s*(?:[-*•]|\d+[.)])\s*", "", ln))
        for s in [p for w in whole for p in ([w] if DURABLE.match(w) or REPEATABLE.match(w) else CLAUSE.split(w))]:
            s = " ".join(s.split())
            if 15 <= len(s) <= RULE_CHARS and not s.endswith(("?", ":")) and "[REDACTED]" not in s:
                out.append(s)
    return out


def _same(a, b):
    return _is_negative(a) == _is_negative(b) and _jaccard(_topic(a), _topic(b)) >= SAME


def _resent(a, b, rule):
    """Whether two prompts, each as (words, topic words left without its instructions), are one task
    sent twice. The same rules above two different tasks are a habit. So is a prompt of nothing but
    rules, unless it is a copy and `rule` only describes a result ("the page should not reload")."""
    if not a[1] and not b[1]:
        return a[0] == b[0] and not REPEATABLE.match(rule)
    return _jaccard(a[1], b[1]) >= RESENT


def find(asks, since=""):
    """[(ts, sentence, chat)] said after `since` and worth saving, oldest first, from
    [(ts, chat, prompt)] oldest first. Older prompts only count as the first time something was said."""
    out, plain = [], []
    for ts, chat, prompt in asks:
        lines = _strip_pasted(prompt)
        said = [s for s in sentences(prompt, lines) if not MOMENT.search(s)]
        durable = [s for s in said if DURABLE.match(s)]
        rules = [(s, _topic(s), _is_negative(s)) for s in said if s not in durable and REPEATABLE.search(s)]
        if ts > since:
            out += [(ts, s, chat) for s in durable]
        if not rules:
            continue
        typed = "\n".join(lines)
        task = (re.findall(r"\w+", typed.lower()),
                _topic(typed).difference(FILLER, *[t for _, t, _ in rules], *[_topic(s) for s in durable]))
        if ts > since:
            out += [(ts, s, chat) for s, topic, negative in rules
                    if any(c != chat and n == negative and _jaccard(topic, t) >= SAME and not _resent(task, k, s)
                           for t, n, c, k in plain)]
        plain += [(topic, negative, chat, task) for _, topic, negative in rules]
    return out


def _asks(mod, root):
    """Every recorded prompt as (ts, chat, text), from live and pruned threads."""
    rows = []
    for t in mod.all_threads(root):
        rows += [(t["conversation_id"], h) for h in mod.history(root, t["conversation_id"])]
    for t in mod.archived(root):
        rows += [(t["conversation_id"], h) for h in t.get("history") or []]
    out = [(str(h.get("ts")), chat, str((h.get("item") or {}).get("prompt") or ""))
           for chat, h in rows if h.get("kind") == "ask" and isinstance(h.get("item"), dict)]
    # Claude Code chats have no prompt hook; agent-spec-claude-ingest.py logs their prompts to
    # events.jsonl (review 2026-12-25: standing instructions had never run).
    for row in _jsonl(os.path.join(METRICS, "events.jsonl")):
        if row.get("event") == "beforeSubmitPrompt" and row.get("source") == "claude-transcript" and row.get("prompt"):
            out.append((str(row.get("ts")), str(row.get("conversation_id") or ""), str(row["prompt"])))
    return sorted(out, key=lambda r: r[0])


def _settled(facts):
    """Facts an instruction must not repeat: the active ones, those a person or the model retired,
    and those merged into another fact. One that a newer instruction replaced is not settled: the
    user may change their mind back."""
    changed = {i for f in facts if f.get("provenance") == "learn-directives"
               for i in re.split(r"[,\s]+", "%s %s" % (f.get("supersedes") or "", f.get("merges") or "")) if i}
    out = [f for f in facts if is_active(f) or f["id"] not in changed]
    for name in os.listdir(FORGOTTEN) if os.path.isdir(FORGOTTEN) else []:
        f = parse_fact(os.path.join(FORGOTTEN, name)) if name.endswith(".md") else None
        if f:
            out.append(f)
    return out


def learn(mod, root):
    """Save the new standing instructions; returns their subjects."""
    asks = _asks(mod, root)
    try:
        with open(STATE, encoding="utf-8") as fh:
            since = str(json.load(fh).get("upto") or "")
    except (OSError, ValueError, AttributeError):
        since = ""
    if not asks or asks[-1][0] <= since:
        return []
    saved = []
    for ts, text, chat in find(asks, since):
        if len(saved) >= PER_RUN:
            break
        facts = load_facts()
        if any(_same(text, f.get("body", "").split("\n")[0]) for f in _settled(facts)):
            continue
        against = [f["id"] for f in facts if is_active(f) and str(f.get("source") or "").startswith(SOURCE)
                   and _is_negative(f["body"]) != _is_negative(text)
                   and _jaccard(_topic(f["body"]), _topic(text)) >= CONFLICT_SIMILARITY]
        lead = DURABLE.match(text) or REPEATABLE.match(text)
        rest = text[lead.end():].strip(" ,.;:") if lead and len(text) - lead.end() > 12 else text
        subject = " ".join(rest.split()[:7])[:80].strip(" ,.;:`")
        one = argparse.Namespace(
            type="constraint" if _is_negative(text) or re.search(r"(?i)\b(always|must|make sure|ensure)\b", text) else "decision",
            subject=subject, text=[text[0].upper() + text[1:]], source="%s, chat %s" % (SOURCE, str(chat)[:40]),
            confidence="HIGH", expires=None, provenance="learn-directives", addresses=None,
            supersedes=",".join(against) or None)
        _NO_AUTOSTART.append(1)
        try:
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                code = cmd_add(one)
        finally:
            _NO_AUTOSTART.clear()
        if code == 0:
            saved.append(subject)
    if len(saved) < PER_RUN:  # at the limit the rest waits for the next pass
        os.makedirs(os.path.dirname(STATE), exist_ok=True)
        _write_atomic(STATE, json.dumps({"upto": asks[-1][0], "ran": _now()}))
    return saved


def cmd_learn_directives(args):
    from .common import ROOT
    from .snapshots import _thread_module
    mod = _thread_module()
    saved = learn(mod, ROOT) if mod is not None and hasattr(mod, "history") else []
    print("learned %d standing instruction(s)%s" % (len(saved), ": " + "; ".join(saved) if saved else ""))
    return 0
