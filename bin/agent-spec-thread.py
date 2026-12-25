#!/usr/bin/env python3
"""Per-session thread record: the user's intent verbatim, consolidated at every turn.

A new chat used to lose the previous one's thread: the snapshot was written only when a skill
ran (or a follow-up fired on a long chat), the original question survived only as a
model-written heading, and nothing kept per-turn state. This module is the one record a new
chat resumes from.

    .agent-spec/sessions/<conversation>/thread.json   the source of truth
    .agent-spec/sessions/<conversation>/thread.md     a rendered view for humans and `show`
    .agent-spec/sessions/<conversation>/history.jsonl every prompt in full, and whatever a capped
                                                      list dropped or a newer plan replaced
    .agent-spec/sessions/archive.jsonl                one line per pruned thread; `search` reads it

Writers:
  * hooks/cursor-event.py calls apply_event() on beforeSubmitPrompt (the prompt, verbatim),
    postToolUse / postToolUseFailure / afterFileEdit (what was tried and how it went, error
    strings verbatim), afterAgentResponse (the reply's Next / Decision / Blocker lines) and
    stop (how the turn ended). So a chat that crashes or is abandoned still leaves its state.
  * `agent-spec-thread.py note` and `agent-spec-memory.py handoff` (the snapshot and compact
    skills) add what only the agent knows: decisions, open items, the next step.

Reader: agent-spec-digest.py renders digest_block() first in the sessionStart digest, within
its own byte budget, so the global cut never reaches it.

Bounded by design: the intent and each prompt are capped, only the last MAX_TURNS turns keep
their detail (older ones are already folded into the consolidated lists), every list has a
cap, and only KEEP_THREADS thread folders are kept. Bounded is not lossy: what leaves the record
goes to history.jsonl, and a pruned thread to archive.jsonl, both outside the digest.

Stdlib only. Every public entry point is fail-open for its callers: hooks wrap it, and a bad
record is treated as absent, never as an error.

    CLI: agent-spec-thread.py show [--id ID] [--json] [--all]   --all adds history.jsonl
         agent-spec-thread.py list
         agent-spec-thread.py search <words>    every chat, pruned ones included
         agent-spec-thread.py note [--id ID] [--tried T --result R] [--decided D] [--next N]
                                   [--open O] [--load L] [--status S] [--intent I] [--file F]
         agent-spec-thread.py close [--id ID] [--status done|abandoned]
         agent-spec-thread.py digest
"""
from __future__ import annotations

import argparse
import calendar
import json
import os
import re
import subprocess
import sys
import time

VERSION = 1
SESSIONS = os.path.join(".agent-spec", "sessions")
KEEP_THREADS = 40
MAX_TURNS = 6
INTENT_MAX = 8000          # chars of the first prompt kept, verbatim
HISTORY_PROMPT_MAX = 400000  # chars of one prompt kept in history.jsonl: a pasted log, not a whole disk
PROMPT_MAX = 2000          # chars of each later prompt kept, verbatim
ERROR_MAX = 400            # chars of one error string, verbatim
WHAT_MAX = 200             # chars of one "tried" description
ITEM_MAX = 300             # chars of one decided / next / open item
CAPS = {"tried": 12, "errors": 5, "files": 15, "decided": 8, "corrected": 4, "next": 4, "open": 6, "done": 8,
        "asks": 6}
TURN_TRIED_MAX = 10
RECENT_S = 900             # a CLI call with no --id picks the thread updated this recently
CALLER_S = 30              # the preToolUse hook's caller marker is trusted this long, for its own command
GOAL_MAX = 200             # chars of a handoff's `### Goal` line
NAMED_BRANCHES_MAX = 5     # branches a handoff names that the digest checks still exist
CALLER_FILE = ".caller.json"
HISTORY_FILE = "history.jsonl"
ARCHIVE_FILE = "archive.jsonl"
RESOLVED_OVERLAP = 0.7     # share of an open item's words a "done" line must carry to close it
OTHER_DAYS = 14            # other open threads listed in the digest, by age
LINK_S = 12 * 3600         # a new chat links to an open thread this recent on evidence alone
CLUSTER_GAP = 3            # `Next:` / `Open:` lines further apart start a new cluster; the last wins

# Same pattern as hooks/cursor-event.py (core hooks never import the platform extra); a test
# keeps the two in step. key=value secrets, private keys, AWS key ids, bearer tokens, URL
# credentials, sk- style keys.
_SECRET = re.compile(
    r"(?i)((?:password|passwd|pwd|secret|token|api[_-]?key|apikey|authorization|credentials?)\S*?\s*[:=]\s*)"
    r"(?:Bearer\s+|Basic\s+)?[\"']?[^\s\"',;]+[\"']?"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)"
    r"|\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"
    r"|(?i:\bBearer\s+)[A-Za-z0-9._~+/=-]{8,}"
    r"|(?<=://)[^/\s:@]+:[^@\s/]+(?=@)"
    r"|\b(?:sk|pk|rk|ghp|gho|xox[abp])[-_][A-Za-z0-9_-]{16,}")


def redact(text) -> str:
    return _SECRET.sub(lambda m: (m.group(1) or "") + "[REDACTED]", str(text))


# Tools whose call is an attempt worth recording; reads and searches are not.
SHELL_TOOLS = frozenset({"Shell", "run_terminal_cmd", "Bash"})
EDIT_TOOLS = frozenset({"Write", "Edit", "StrReplace", "MultiEdit", "search_replace", "edit_file", "write"})
DELETE_TOOLS = frozenset({"Delete", "delete_file"})
TASK_TOOLS = frozenset({"Task"})

# A first prompt that only asks to carry on: the thread inherits the previous one's intent.
CONTINUE = re.compile(
    r"^\W*(?:continue|resume|carry on|go on|keep going|proceed|pick (?:it |this |that )?up|next step|"
    r"where were we|what were we doing|finish (?:it|that|this|the)|same task|back to (?:it|that|work))\b"
    r"|\b(?:last|previous|prior|earlier) (?:session|chat|conversation|work|task)\b|\bwhere (?:we|i|you) left off\b",
    re.I)
# A longer first prompt links only when its opening names the earlier work outright ("check if
# the last work is done, then ..."): it keeps its own intent and gains the parent's as the root.
CONTINUE_LONG = re.compile(
    r"\b(?:last|previous|prior|earlier|yesterday'?s?) (?:session|chat|conversation|work|task)\b"
    r"|\bwhere (?:we|i|you) left off\b|\b(?:continue|resume) (?:the |from the |where )", re.I)
# A short first prompt that is nothing but a pointer back ("fix gaps", "do it", "ok, go ahead with
# those") only makes sense as a follow-up. Users do not say "continue"; this links them anyway, but
# only to a recent open thread (LINK_S) on the same branch. The whole prompt must match: "fix the
# login bug" or "what does this repo do?" names its own subject, so it stays a candidate until an
# edit of a shared file confirms the link. A wrong link costs more than a late one: it hands over
# the old goal and marks the old chat `continued`.
ANAPHOR_MAX = 120
_ACK = r"(?:yes|yep|yeah|ok(?:ay)?|sure|go ahead|ship it|lgtm|approved?|sounds good|looks good|great|thanks)"
_VERB = (r"(?:do|fix|finish|complete|implement|apply|address|resolve|handle|close|tighten|commit|push|ship|"
         r"merge|test|verify|check|review|run|start|try|retry|go(?: ahead)? with|work on|proceed with)")
_OBJECT = (r"(?:(?:all|both|each)(?: of)? )?(?:it|that|this|those|these|them|both|all|"
           r"(?:(?:the|all|any|those|these|your|other|open|remaining|above|same|last) ){0,4}"
           r"(?:rest|remaining|same|gaps?|findings?|suggestions?|recommendations?|fix(?:es)?|issues|problems|"
           r"failures|failing tests?|todos?|follow-?ups?)(?: (?:above|you (?:found|listed|suggested|mentioned)))?)")
ANAPHOR = re.compile(
    r"\W*(?:%(ack)s\b\W*){0,3}(?:(?:please|now|also|then|just|and|so|can you|let'?s) ){0,3}"
    r"(?:%(verb)s(?:(?:,| and| then|, then) %(verb)s){0,2} %(obj)s)?(?: (?:please|now|too|first|all|again)){0,2}\W*"
    % {"ack": _ACK, "verb": _VERB, "obj": _OBJECT}, re.I)


def refers_back(prompt: str) -> bool:
    """True when the whole prompt is a short pointer back, with no subject of its own."""
    text = " ".join(str(prompt or "").split())
    return len(text) <= ANAPHOR_MAX and bool(re.search(r"\w", text)) and bool(ANAPHOR.fullmatch(text))


# Labelled lines in a reply: `Next: ...`, `**Decision.** ...`, `- Blocker — ...`.
LABEL = re.compile(
    r"^\s*(?:[-*]\s+|\d+\.\s+)?(?:\*\*|__)?(next steps?|next|plan|decision|decided|blockers?|open|"
    r"done|result|verify|verified|cause|fix|rejected)(?:\*\*|__)?\s*(?:[:.\u2014-]|\*\*)\s*(?:\*\*)?\s*(.+)$",
    re.I | re.M)
LABEL_KIND = {"next": "next", "next step": "next", "next steps": "next", "plan": "next",
              "decision": "decided", "decided": "decided", "cause": "decided", "fix": "decided",
              "rejected": "decided",
              "blocker": "open", "blockers": "open", "open": "open",
              "done": "result", "result": "result", "verify": "result", "verified": "result"}


# ---------------------------------------------------------------- storage

def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _age(ts) -> float | None:
    """Seconds since a thread timestamp, or None when it does not parse."""
    try:
        return time.time() - calendar.timegm(time.strptime(str(ts), "%Y-%m-%dT%H:%M:%SZ"))
    except (ValueError, TypeError):
        return None


def git_branch(root: str) -> str | None:
    """The checked-out branch, read from .git/HEAD (no subprocess: this runs on every prompt).
    A worktree's `.git` file is followed; a detached HEAD gives `detached@<sha8>`. None when
    the folder is not a git checkout or the file cannot be read."""
    try:
        git = os.path.join(root, ".git")
        if os.path.isfile(git):
            with open(git, encoding="utf-8") as fh:
                m = re.match(r"gitdir:\s*(.+)", fh.read().strip())
            if not m:
                return None
            git = m.group(1).strip()
            git = git if os.path.isabs(git) else os.path.join(root, git)
        with open(os.path.join(git, "HEAD"), encoding="utf-8") as fh:
            head = fh.read().strip()
    except OSError:
        return None
    if head.startswith("ref: refs/heads/"):
        return head[len("ref: refs/heads/"):][:120] or None
    return "detached@" + head[:8] if re.fullmatch(r"[0-9a-f]{40,64}", head) else None


def _git(root: str, *args) -> str | None:
    """stdout of one git command, or None when git is missing, fails or is slow. Only the
    handoff and the digest call it (once each), never the per-prompt hook path."""
    try:
        res = subprocess.run(["git", "-C", root, *args], capture_output=True, text=True, timeout=2)
    except (OSError, subprocess.SubprocessError):
        return None
    return res.stdout.strip() if res.returncode == 0 else None


def git_head(root: str) -> str | None:
    head = _git(root, "rev-parse", "--verify", "-q", "HEAD")
    return head if head and re.fullmatch(r"[0-9a-f]{40,64}", head) else None


def local_branches(root: str) -> set | None:
    out = _git(root, "for-each-ref", "--format=%(refname:short)", "refs/heads")
    return None if out is None else {b for b in out.splitlines() if b}


def named_branches(root: str, text: str) -> list:
    """The local branches, other than the checked-out one, that `text` names as a whole word.
    A handoff that says "push release-x" is stale once release-x is merged and deleted, and the
    digest can only say so if the record kept the name while it was a branch."""
    branches = local_branches(root) or set()
    current = git_branch(root)
    found = [b for b in sorted(branches) if b != current
             and re.search(r"(?<![\w./-])%s(?![\w/-])" % re.escape(b), text or "")]
    return found[:NAMED_BRANCHES_MAX]


def moved_line(root: str, t: dict) -> str:
    """What changed in git since the record was written: commits on top of the HEAD it saw, and
    branches it named that are gone. "" when nothing moved or git cannot answer. Found
    2026-12-25: a record two days old told two chats to push a branch already merged."""
    parts = []
    then = t.get("head")
    now = git_head(root) if then else None
    if then and now and then != now:
        if _git(root, "merge-base", "--is-ancestor", then, now) is not None:
            n = _git(root, "rev-list", "--count", "%s..%s" % (then, now))
            if n and n.isdigit():
                parts.append("%s commit%s on %s (%s → %s)" % (n, "" if n == "1" else "s",
                                                             git_branch(root) or "HEAD", then[:7], now[:7]))
        else:
            parts.append("HEAD moved from %s to %s, which does not contain it" % (then[:7], now[:7]))
    names = t.get("named_branches") or []
    branches = local_branches(root) if names else None
    if branches is not None:
        parts += ["`%s` is no longer a branch" % b for b in names if b not in branches]
    return "  since its handoff: %s; re-check its next and open items" % "; ".join(parts) if parts else ""


def _safe_id(conv) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]", "_", str(conv or ""))[:120].strip("._")


def sessions_dir(root: str) -> str:
    return os.path.join(root, SESSIONS)


def thread_path(root: str, conv: str) -> str:
    return os.path.join(sessions_dir(root), _safe_id(conv), "thread.json")


def load(root: str, conv: str) -> dict | None:
    try:
        with open(thread_path(root, conv), encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and data.get("conversation_id") else None


def new_thread(conv: str, now: str | None = None) -> dict:
    now = now or _now()
    return {"version": VERSION, "conversation_id": str(conv)[:128], "started": now, "updated": now,
            "status": "open", "intent": None, "intent_source": None, "parent": None,
            "root_intent": None, "root_started": None, "turn_count": 0, "turns": [],
            "consolidated": {k: [] for k in CAPS}, "status_note": None, "load": None,
            "snapshot": None, "branch": None, "candidate": None, "link_reason": None}


def save(root: str, thread: dict, render_md: bool = True) -> None:
    """Atomic write of thread.json (and thread.md): a reader never sees half a record."""
    folder = os.path.join(sessions_dir(root), _safe_id(thread["conversation_id"]))
    os.makedirs(folder, exist_ok=True)
    spilled = thread.pop("_spill", None)
    if spilled:  # before thread.json: a crash between the two repeats a line, never loses one
        with open(os.path.join(folder, HISTORY_FILE), "a", encoding="utf-8") as fh:
            fh.write("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in spilled))
    out = [("thread.json", json.dumps(thread, indent=1, ensure_ascii=False) + "\n")]
    if render_md:
        out.append(("thread.md", render(thread)))
    for name, text in out:
        tmp = os.path.join(folder, "%s.%d.tmp" % (name, os.getpid()))
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp, os.path.join(folder, name))


def _spill(thread: dict, kind: str, item) -> None:
    """Queue one item for history.jsonl; save() writes it."""
    thread.setdefault("_spill", []).append({"ts": _now(), "kind": kind, "item": item})


def _read_jsonl(path: str) -> list:
    out = []
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict):
                    out.append(row)
    except OSError:
        pass
    return out


def history(root: str, conv: str) -> list:
    """Everything a thread's capped record let go of, oldest first."""
    return _read_jsonl(os.path.join(sessions_dir(root), _safe_id(conv), HISTORY_FILE))


def archived(root: str) -> list:
    """Pruned threads, oldest first; each has the fields render() needs."""
    return [t for t in _read_jsonl(os.path.join(sessions_dir(root), ARCHIVE_FILE)) if t.get("conversation_id")]


def _archive(root: str, t: dict) -> None:
    """Append a thread to archive.jsonl before its folder goes: all of it except the per-turn log,
    plus every prompt and dropped item from its history. Raises OSError, so a thread that could
    not be archived is not deleted."""
    row = {k: v for k, v in t.items() if k != "turns"}
    row["turns"] = []
    row["history"] = history(root, t["conversation_id"])
    with open(os.path.join(sessions_dir(root), ARCHIVE_FILE), "a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")


class _Lock:
    """Per-thread exclusive lock (fcntl where it exists). Parallel tool calls fire hooks at the
    same time; without it two read-modify-writes lose one update. Gives up after ~1 s and
    proceeds: the write is atomic, so the worst case is one lost event, never a torn file."""

    def __init__(self, root, conv):
        self.path = os.path.join(sessions_dir(root), _safe_id(conv), "thread.lock")
        self.fh = None

    def __enter__(self):
        try:
            import fcntl
        except ImportError:
            return self
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            self.fh = open(self.path, "a")
            for _ in range(50):
                try:
                    fcntl.flock(self.fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    return self
                except OSError:
                    time.sleep(0.02)
        except OSError:
            self.fh = None
        return self

    def __exit__(self, *exc):
        if self.fh:
            try:
                self.fh.close()
            except OSError:
                pass
        return False


def all_threads(root: str) -> list:
    """Every readable thread, newest `updated` first."""
    base = sessions_dir(root)
    try:
        names = os.listdir(base)
    except OSError:
        return []
    out = []
    for name in names:
        t = load(root, name)
        if t:
            out.append(t)
    out.sort(key=lambda t: str(t.get("updated") or ""), reverse=True)
    return out


def trivial(t: dict) -> bool:
    """A one-turn chat that tried nothing, hit no error and recorded no note: a question that
    was answered, with nothing to resume."""
    c = t.get("consolidated") or {}
    return (int(t.get("turn_count") or 0) <= 1 and not c.get("tried") and not c.get("errors")
            and not c.get("decided") and not c.get("corrected") and not c.get("next") and not c.get("open")
            and not c.get("done") and not t.get("status_note") and not t.get("goal"))


def prune(root: str, keep: int | None = None, protect: str | None = None) -> int:
    """Keep the newest `keep` thread folders; an open, non-trivial thread outlives closed and
    trivial ones. `protect` (the thread just created) is always kept: a new chat is trivial
    until its first attempt, and threads stay open unless a skill closes them, so without it
    a full store would delete each new chat's thread, and its verbatim intent, on creation.
    A pruned thread moves to archive.jsonl first. Returns how many were removed."""
    keep = KEEP_THREADS if keep is None else keep
    threads = all_threads(root)
    if len(threads) <= keep:
        return 0
    ranked = sorted(threads, key=lambda t: (t["conversation_id"] == protect,
                                            t.get("status") == "open" and not trivial(t),
                                            str(t.get("updated") or "")), reverse=True)
    removed = 0
    for t in ranked[keep:]:
        folder = os.path.join(sessions_dir(root), _safe_id(t["conversation_id"]))
        try:
            _archive(root, t)
            for name in os.listdir(folder):
                os.remove(os.path.join(folder, name))
            os.rmdir(folder)
            removed += 1
        except OSError:
            pass
    return removed


# ---------------------------------------------------------------- consolidation helpers

def _clip(text, cap: int) -> str:
    s = str(text or "")
    return s if len(s) <= cap else s[:cap - 1].rstrip() + "…"


def _push(lst: list, item, cap: int, key=None) -> list:
    """Append `item`, dropping an earlier equal one (by `key`), keep the newest `cap`. Returns what
    was lost: entries past the cap, and an earlier equal one whose content differed."""
    k = key(item) if key else item
    lost = [x for x in lst if key and key(x) == k and x != item]
    lst[:] = [x for x in lst if (key(x) if key else x) != k]
    lst.append(item)
    lost += lst[:-cap]
    del lst[:-cap]
    return lost


def _keep(thread: dict, kind: str, item, key=None) -> None:
    """_push onto a consolidated list; whatever it drops goes to the history."""
    for lost in _push(thread["consolidated"][kind], item, CAPS[kind], key=key):
        if kind not in ("asks", "files"):  # every ask is logged on arrival; files are in git
            _spill(thread, kind, lost)


def _put_first(thread: dict, kind: str, items) -> None:
    """A handoff's list, in its own order, ahead of what the record already had. A handoff puts
    what matters most first, so past the cap the tail leaves for the history, never the head:
    _keep's newest-last order once kept bullets 3-10 of a Done list and dropped the session's
    main work (review 2026-12-25). An empty or "none" list changes nothing."""
    c = thread["consolidated"]
    new = list(dict.fromkeys(_clip(i, ITEM_MAX) for i in _real(items)))
    if not new:
        return
    kept = new + [x for x in c.get(kind) or [] if x not in new]
    c[kind] = kept[:CAPS[kind]]
    for x in kept[CAPS[kind]:]:
        _spill(thread, kind, x)


NONE_RE = re.compile(r"(?i)^\W*(?:none|nothing(?: (?:open|left|pending|else))?|n/?a|no (?:open items|blockers))\W*$")
_WORD = re.compile(r"[A-Za-z0-9_./-]{3,}")
# A "done" line that also says something is not done closes nothing.
_PARTIAL = re.compile(r"(?i)\b(?:not|no|never|still|except|but|partly|partial|fail\w*|todo|pending|without)\b|n't\b")


def _real(items) -> list:
    """`items` without "none" / "nothing left", which say the list is empty, not what is on it."""
    return [i for i in items or () if not NONE_RE.match(str(i))]


def _set_plan(thread: dict, kind: str, items, merge: bool) -> None:
    """Put `items` first in `next` or `open`. A handoff states the whole list (merge=False); a
    reply's `Open:` line usually names only what that turn met, so the earlier open items stay
    behind it (merge=True) until a `Done:` line or a handoff closes them. "none" empties the
    list. Whatever leaves goes to the history."""
    c = thread["consolidated"]
    new = list(dict.fromkeys(_clip(i, ITEM_MAX) for i in _real(items)))
    old = list(c.get(kind) or [])
    kept = new + [x for x in old if x not in new] if merge and new else new
    c[kind] = kept[:CAPS[kind]]
    for x in list(dict.fromkeys(old + new)):
        if x not in c[kind]:
            _spill(thread, kind, x)


def _close_open(thread: dict, done) -> None:
    """Drop the open items a "done" line covers: RESOLVED_OVERLAP of the item's words, and at least
    three of them, so "Done: tests" never closes "tests for the retry path are missing"."""
    c = thread["consolidated"]
    words = [set(w.lower().strip("./-") for w in _WORD.findall(str(d))) for d in done or ()
             if not _PARTIAL.search(str(d))]
    left = []
    for item in c.get("open") or []:
        mine = set(w.lower().strip("./-") for w in _WORD.findall(item))
        if any(len(mine & w) >= max(3, RESOLVED_OVERLAP * len(mine)) for w in words):
            _spill(thread, "open-closed", item)
        else:
            left.append(item)
    c["open"] = left


def _as_dict(val):
    if isinstance(val, str):
        try:
            val = json.loads(val)
        except ValueError:
            return None
    return val if isinstance(val, dict) else None


def _rel(root: str, path) -> str:
    p = str(path or "")
    if not p:
        return ""
    try:
        full = os.path.realpath(p if os.path.isabs(p) else os.path.join(root, p))
        base = os.path.realpath(root)
        if full.startswith(base + os.sep):
            return os.path.relpath(full, base).replace(os.sep, "/")
    except (OSError, ValueError):
        pass
    return p


EXIT_RE = re.compile(r"(?i)\bexit(?:ed)?(?: with)?(?: code| status)?[:= ]\s*(-?\d+)")
ERRLINE_RE = re.compile(r"(?i)(error|exception|traceback|assert|not found|denied|fatal|cannot|no such)")
FAILLINE_RE = re.compile(r"(?i)\bfail")


def shell_outcome(tool_output) -> tuple:
    """(result, error) for a shell call: "ok", "fail (exit N)" or "ran" when the output does not
    say; the error is the output's last error-looking line, verbatim."""
    obj = _as_dict(tool_output)
    code = None
    text = ""
    if obj is not None:
        for key in ("exitCode", "exit_code", "returncode", "code"):
            if isinstance(obj.get(key), int) and not isinstance(obj.get(key), bool):
                code = obj[key]
                break
        text = "\n".join(str(obj.get(k) or "") for k in ("stderr", "output", "stdout"))
    else:
        text = str(tool_output or "")
        m = None
        for m in EXIT_RE.finditer(text[-2000:]):
            pass
        if m:
            code = int(m.group(1))
    if code is None:
        return "ran", ""
    if code == 0:
        return "ok", ""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    # The last error-looking line names the cause; the last line (often "1 failed in 0.4s") the
    # outcome. Both verbatim, the cause first.
    cause = next((ln for ln in reversed(lines) if ERRLINE_RE.search(ln)), "")
    summary = next((ln for ln in reversed(lines) if FAILLINE_RE.search(ln)), lines[-1] if lines else "")
    err = "\n".join(x for x in dict.fromkeys((cause, summary)) if x)
    return "fail (exit %d)" % code, err


def extract_labels(text: str) -> dict:
    """{"next": [...], "decided": [...], "open": [...], "result": [...]} from labelled reply lines;
    "closed" repeats the result lines labelled Done or Verified, the ones that may close open items.

    Lines inside ``` fences are skipped: a quoted log, doc or example is not this reply's plan.
    `next` and `open` replace the plan, so only their last cluster counts (labelled lines with at
    most CLUSTER_GAP other lines between them): a `Next:` mentioned early in an explanation does
    not overwrite the plan the reply ends with. Decisions and results are added, not replaced."""
    lines = str(text or "").splitlines()
    fenced, inside = set(), False
    for i, line in enumerate(lines):
        if line.lstrip().startswith(("```", "~~~")):
            inside = not inside
            fenced.add(i)
        elif inside:
            fenced.add(i)
    hits = []  # (line index, kind, body)
    for i, line in enumerate(lines):
        if i in fenced:
            continue
        m = LABEL.match(line)
        if not m:
            continue
        kind = LABEL_KIND.get(m.group(1).lower())
        body = m.group(2).strip().strip("*_").strip()
        if kind and m.group(1).lower() in ("cause", "fix", "rejected"):
            body = "%s: %s" % (m.group(1).lower(), body)
        if kind and len(body) >= 3:
            hits.append((i, kind, body))
            if m.group(1).lower() in ("done", "verified"):
                hits.append((i, "closed", body))
    out = {}
    for kind in ("next", "open"):
        idx = [i for i, k, _ in hits if k == kind]
        start = idx[-1] if idx else 0
        for j in range(len(idx) - 1, 0, -1):
            if idx[j] - idx[j - 1] - 1 > CLUSTER_GAP:
                break
            start = idx[j - 1]
        hits = [h for h in hits if h[1] != kind or h[0] >= start]
    for _, kind, body in hits:
        out.setdefault(kind, [])
        body = _clip(body, ITEM_MAX)
        if body not in out[kind]:
            out[kind].append(body)
    return out


def _first_line(text: str) -> str:
    for line in str(text or "").splitlines():
        s = line.strip().lstrip("#").strip()
        if s:
            return _clip(s, 300)
    return ""


def _turn(thread: dict) -> dict:
    """The current turn, created when an event arrives before any prompt was seen."""
    if not thread["turns"]:
        thread["turn_count"] = int(thread.get("turn_count") or 0) + 1
        thread["turns"].append({"n": thread["turn_count"], "ts": thread["updated"], "prompt": None,
                                "tried": [], "errors": [], "reply": None, "stop": None, "result": None})
    return thread["turns"][-1]


def _turn_result(turn: dict) -> str:
    if turn.get("errors") or any(str(t.get("result", "")).startswith("fail") for t in turn.get("tried") or []):
        return "fail"
    if turn.get("tried"):
        return "ok" if all(t.get("result") == "ok" for t in turn["tried"]) else "ran"
    return "answered"


def _record_try(thread: dict, what: str, result: str, error: str = "") -> None:
    turn = _turn(thread)
    entry = {"what": _clip(what, WHAT_MAX), "result": result, "turn": turn["n"]}
    _push(turn["tried"], entry, TURN_TRIED_MAX, key=lambda x: x["what"])
    _keep(thread, "tried", dict(entry), key=lambda x: x["what"])
    if error:
        err = {"what": entry["what"], "error": _clip(error, ERROR_MAX), "turn": turn["n"]}
        _push(turn["errors"], err, 5, key=lambda x: x["error"])
        _keep(thread, "errors", dict(err), key=lambda x: x["error"])


def _compact_turns(thread: dict) -> None:
    """Only the last MAX_TURNS turns keep their detail; their attempts and errors are already in
    the consolidated lists, so older turns are dropped whole."""
    if len(thread["turns"]) > MAX_TURNS:
        for t in thread["turns"][:-MAX_TURNS]:
            _spill(thread, "turn", {k: t.get(k) for k in ("n", "ts", "result", "reply", "stop", "said") if t.get(k)})
        del thread["turns"][:-MAX_TURNS]


# ---------------------------------------------------------------- hook entry

def _set_intent(root: str, thread: dict, prompt: str, source: str) -> None:
    thread["intent"] = _clip(prompt, INTENT_MAX)
    thread["intent_chars"] = len(prompt)
    thread["intent_source"] = source
    if len(prompt) > INTENT_MAX and source != "prompt":
        # A prompt is logged in full on arrival ("ask"); a handoff's or a note's intent only here,
        # so `show --all` really has the rest that thread.md points to.
        _spill(thread, "intent", _clip(prompt, HISTORY_PROMPT_MAX))
    if source not in ("prompt", "note", "snapshot"):
        return
    branch = thread.get("branch") or git_branch(root)
    if CONTINUE.search(prompt) if len(prompt) <= 300 else CONTINUE_LONG.search(prompt[:300]):
        # The user named the earlier work: link to it whatever its age.
        parent = primary(root, exclude=thread["conversation_id"], branch=branch)
        if parent:
            _link_parent(root, thread, parent, "the first prompt asks to continue")
        return
    # Users rarely say "continue". The likely parent is the newest open thread on this branch
    # from the last LINK_S; link now when the prompt itself points back at it, else keep it as a
    # candidate that the chat's first edit of one of its files confirms (_link_by_file).
    cand = _recent_candidate(root, thread["conversation_id"], branch)
    if not cand:
        return
    words = prompt.lower()
    named = [f for f in (cand.get("consolidated") or {}).get("files") or []
             if len(os.path.basename(f)) >= 5 and os.path.basename(f).lower() in words]
    if refers_back(prompt):
        _link_parent(root, thread, cand, "a short first prompt that refers back")
    elif named:
        _link_parent(root, thread, cand, "the first prompt names %s, which it changed" % named[-1])
    else:
        thread["candidate"] = cand["conversation_id"]


def _recent_candidate(root: str, conv: str, branch: str | None) -> dict | None:
    """The open, non-trivial thread a new chat most likely continues: newest on this branch,
    updated within LINK_S. None when there is none (no guess across branches)."""
    for t in all_threads(root):
        if t["conversation_id"] == conv or t.get("status") != "open" or trivial(t):
            continue
        age = _age(t.get("updated"))
        if age is None or age > LINK_S:
            return None  # newest first: every later one is older
        if branch and t.get("branch") and t["branch"] != branch:
            continue
        return t
    return None


def _link_by_file(root: str, thread: dict, path: str) -> None:
    """A chat with a candidate parent and no parent yet links once it edits a file the candidate
    changed: that is the evidence that it carries the same work on."""
    cand_id = thread.get("candidate")
    if not cand_id or thread.get("parent") or not path:
        return
    cand = load(root, cand_id)
    if not cand or cand.get("status") != "open":
        thread["candidate"] = None
        return
    if path in ((cand.get("consolidated") or {}).get("files") or []):
        _link_parent(root, thread, cand, "it edited %s, which the previous chat changed" % path)


def _link_parent(root: str, thread: dict, parent: dict, reason: str) -> None:
    """Make `parent` this thread's parent and carry its state over, merged under this chat's own.

    The root intent (the first chat's words, verbatim) comes along, so a chain of chats never
    loses what the user set out to do. Attempts and errors come too, so nothing tried is tried
    again blind; their `turn` names the earlier chat (`<chat>#<turn>`) so they read as history.
    The plan (`next`, `open`) is the parent's only while this chat has none of its own. An ask
    the parent never answered (it crashed mid-turn) becomes the first open item, verbatim."""
    thread["parent"] = parent["conversation_id"]
    thread["candidate"] = None
    thread["link_reason"] = reason
    thread["root_intent"] = parent.get("root_intent") or parent.get("intent")
    thread["root_started"] = parent.get("root_started") or parent.get("started")
    c = thread["consolidated"]
    pc = parent.get("consolidated") or {}
    plabel = _label(parent)
    for key in ("tried", "errors"):
        older = [dict(x, turn=x["turn"] if "#" in str(x.get("turn")) else "%s#%s" % (plabel, x.get("turn")))
                 for x in pc.get(key) or [] if isinstance(x, dict)]
        c[key] = (older + list(c.get(key) or []))[-CAPS[key]:]
    for key in ("decided", "files"):
        own = list(c.get(key) or [])
        c[key] = ([x for x in pc.get(key) or [] if x not in own] + own)[-CAPS[key]:]
    for key in ("done", "corrected"):  # most important first (_put_first): this chat's, then the parent's
        own = list(c.get(key) or [])
        c[key] = (own + [x for x in pc.get(key) or [] if x not in own])[:CAPS[key]]
    thread["goal"] = thread.get("goal") or parent.get("goal")
    for key in ("next", "open"):
        if not c.get(key):
            c[key] = list(pc.get(key) or [])
    last = (parent.get("turns") or [None])[-1]
    if last and last.get("prompt") and not last.get("reply") and not last.get("stop") \
            and last.get("prompt") != parent.get("intent"):
        item = _clip("unanswered ask from the previous chat: " + last["prompt"], ITEM_MAX)
        c["open"] = ([item] + [x for x in c["open"] if x != item])[:CAPS["open"]]
    thread["load"] = thread.get("load") or parent.get("load")
    parent["status"] = "continued"
    parent["continued_by"] = thread["conversation_id"]
    save(root, parent)


def apply_event(root: str, row: dict, data: dict, redact_fn=None) -> dict | None:
    """Fold one hook event into its conversation's thread. Returns the thread, or None when the
    event is not one a thread records (a subagent's own calls, an unknown conversation)."""
    if not isinstance(row, dict) or not isinstance(data, dict):
        return None
    conv = row.get("conversation_id")
    event = row.get("event")
    if not conv or conv == "unknown" or not _safe_id(conv) or row.get("parent_tool_call_id"):
        return None
    if event not in ("beforeSubmitPrompt", "postToolUse", "postToolUseFailure", "afterFileEdit",
                     "afterAgentResponse", "stop"):
        return None
    tool = str(data.get("tool_name") or "")
    if event == "postToolUse" and tool not in SHELL_TOOLS | EDIT_TOOLS | DELETE_TOOLS | TASK_TOOLS:
        return None  # reads, searches, MCP lookups: not attempts (their failures still are)
    rd = redact_fn or redact
    with _Lock(root, conv):
        thread = load(root, conv)
        created = thread is None
        if created:
            thread = new_thread(conv)
        thread["updated"] = _now()
        if thread.get("status") in ("done", "abandoned", "continued") and event == "beforeSubmitPrompt":
            thread["status"] = "open"  # the chat came back to life
        render_md = event in ("beforeSubmitPrompt", "afterAgentResponse", "stop", "postToolUseFailure")
        had_parent = bool(thread.get("parent"))

        if event == "beforeSubmitPrompt":
            prompt = rd(str(data.get("prompt") or ""))
            thread["turn_count"] = int(thread.get("turn_count") or 0) + 1
            thread["turns"].append({"n": thread["turn_count"], "ts": thread["updated"],
                                    "prompt": _clip(prompt, PROMPT_MAX), "tried": [], "errors": [],
                                    "reply": None, "stop": None, "result": None})
            _compact_turns(thread)
            if prompt.strip():  # in full, whatever the record's caps keep of it
                _spill(thread, "ask", {"turn": thread["turn_count"], "prompt": _clip(prompt, HISTORY_PROMPT_MAX)})
            # Every prompt: the user may switch branch mid-chat, and resume matches on the latest.
            thread["branch"] = git_branch(root) or thread.get("branch")
            if thread.get("intent") is None and prompt.strip():
                _set_intent(root, thread, prompt, "prompt")
            elif prompt.strip():
                _keep(thread, "asks", {"turn": thread["turn_count"], "prompt": _clip(prompt, 1000)},
                      key=lambda x: x["turn"])
        elif event in ("postToolUse", "postToolUseFailure"):
            obj = _as_dict(data.get("tool_input")) or {}
            failed = event == "postToolUseFailure"
            error = rd(str(data.get("error_message") or "")) if failed else ""
            if tool in SHELL_TOOLS:
                what = "$ " + rd(str(obj.get("command") or "")).strip()
                result, err = ("fail", error) if failed else shell_outcome(data.get("tool_output"))
                _record_try(thread, what, result, error or rd(err))
            elif tool in EDIT_TOOLS | DELETE_TOOLS:
                path = _rel(root, obj.get("file_path") or obj.get("path") or obj.get("target_file"))
                verb = "delete" if tool in DELETE_TOOLS else "edit"
                _record_try(thread, "%s %s" % (verb, path or "?"), "fail" if failed else "ok", error)
                if path and not failed:
                    _keep(thread, "files", path)
                    _link_by_file(root, thread, path)
            elif tool in TASK_TOOLS:
                what = "subagent %s: %s" % (obj.get("subagent_type") or "?", rd(str(obj.get("description") or "")))
                _record_try(thread, what, "fail" if failed else "ok", error)
            else:  # a failed read, search or MCP call: the error matters, the call itself less so
                target = next((str(obj[k]) for k in ("file_path", "path", "command", "pattern", "query", "url",
                                                     "description") if obj.get(k)), "")
                _record_try(thread, ("%s %s" % (tool or "tool", rd(target)[:120])).strip(), "fail", error)
        elif event == "afterFileEdit":
            path = _rel(root, data.get("file_path"))
            if path:
                turn = _turn(thread)
                if not any(t["what"] == "edit " + path for t in turn["tried"]):
                    _record_try(thread, "edit " + path, "ok")
                _keep(thread, "files", path)
                _link_by_file(root, thread, path)
        elif event == "afterAgentResponse":
            text = rd(str(data.get("text") or ""))
            turn = _turn(thread)
            turn["reply"] = _first_line(text)
            labels = extract_labels(text)
            if labels.get("next"):
                _set_plan(thread, "next", labels["next"], merge=False)  # the latest plan replaces the old one
            for item in labels.get("decided", []):
                _keep(thread, "decided", item)
            if labels.get("result"):
                turn["said"] = labels["result"][:2]
                _close_open(thread, labels.get("closed"))
            if labels.get("open"):
                _set_plan(thread, "open", labels["open"], merge=True)
            turn["result"] = _turn_result(turn)
        elif event == "stop":
            turn = _turn(thread)
            turn["stop"] = str(data.get("status") or "completed")[:32]
            turn["result"] = _turn_result(turn)

        save(root, thread, render_md=render_md or created or bool(thread.get("parent")) != had_parent)
    if created:
        prune(root, protect=thread["conversation_id"])
    return thread


# ---------------------------------------------------------------- agent notes

SECTION_KIND = {"intent": "intent", "original intent": "intent", "goal": "goal", "done": "done",
                "corrections": "corrected", "correction": "corrected",
                "decisions": "decided", "decided": "decided", "open": "open", "open items": "open",
                "still open": "open", "next": "next", "next step": "next", "next steps": "next",
                "plan": "next", "load next session": "load", "files to load": "load", "load": "load",
                "tried": "tried", "status": "status"}


def parse_section(text: str) -> dict:
    """A snapshot / HANDOFF.md section -> {kind: [items]} by its `### Heading` blocks. Bullets
    that wrap onto indented lines are joined; a block with no bullets is one paragraph item."""
    out = {}
    heading = re.match(r"^##\s+(.+)$", text.strip(), re.M)
    if heading:
        out["heading"] = [heading.group(1).strip()]
    for m in re.finditer(r"^###\s+(.+?)\s*$([\s\S]*?)(?=^###?\s|\Z)", text, re.M):
        kind = SECTION_KIND.get(m.group(1).strip().rstrip(":").lower())
        if not kind:
            continue
        items, para = [], []
        for line in m.group(2).splitlines():
            s = line.strip()
            if not s:
                continue
            b = re.match(r"^(?:[-*]|\d+\.)\s+(.*)$", s)
            if b:
                items.append(b.group(1).strip())
            elif items and line.startswith((" ", "\t")):
                items[-1] += " " + s
            else:
                para.append(s)
        if kind == "intent":
            # Verbatim: the quoted block as written, minus a leading `> `.
            raw = [re.sub(r"^\s*> ?", "", ln) for ln in m.group(2).strip("\n").splitlines()]
            items = ["\n".join(raw).strip()] if any(r.strip() for r in raw) else []
        elif not items and para:
            items = [" ".join(para)]
        if items:
            out.setdefault(kind, []).extend(items)
    return out


def apply_note(thread: dict, *, tried=None, result=None, decided=(), next_=(), open_=(), done=(),
               load=None, status=None, intent=None, corrected=(), goal=None) -> dict:
    c = thread.setdefault("consolidated", {k: [] for k in CAPS})
    for k in CAPS:
        c.setdefault(k, [])
    thread["updated"] = _now()
    if intent and not thread.get("intent"):
        thread["intent"] = _clip(intent, INTENT_MAX)
        thread["intent_chars"] = len(intent)
        thread["intent_source"] = "note"
        if len(intent) > INTENT_MAX:  # so `show --all` has the rest thread.md points to
            _spill(thread, "intent", _clip(intent, HISTORY_PROMPT_MAX))
    if tried:
        res = (result or "noted").strip()
        _record_try(thread, tried, "fail" if res.lower().startswith(("fail", "error")) else res,
                    res if res.lower().startswith(("fail", "error")) else "")
    for item in _real(decided):
        _keep(thread, "decided", _clip(item, ITEM_MAX))
    _put_first(thread, "corrected", corrected)
    _put_first(thread, "done", done)
    if goal:
        thread["goal"] = _clip(" ".join(str(goal).split()), GOAL_MAX)
    if done and not open_:  # with an Open list the section itself says what is left
        _close_open(thread, done)
    if next_:
        _set_plan(thread, "next", next_, merge=False)
    if open_:
        _set_plan(thread, "open", open_, merge=False)
    if load:
        thread["load"] = _clip(load, ITEM_MAX)
    if status:
        thread["status_note"] = _clip(status, ITEM_MAX)
    return thread


def fold_section(root: str, section: str, conv: str | None = None) -> dict | None:
    """Fold a snapshot section (the /agent-spec-snapshot format) into the thread it describes, so
    the snapshot skill and the hooks write one record. A section with no known chat gets a
    `manual-` thread: the digest still finds it. The record keeps the branch, the HEAD and the
    branches the section names, so a later digest can say when git has moved past it."""
    parts = parse_section(section)
    if not any(k in parts for k in ("done", "decided", "corrected", "open", "next", "load", "intent", "status",
                                    "tried", "goal")):
        return None
    # Redacted like `note`: a handoff section is agent-written, but it may quote a command or
    # an error that carried a secret.
    red = {k: [redact(x) for x in v] for k, v in parts.items() if k != "heading"}
    intent = (red.get("intent") or [None])[0]
    conv = conv or resolve_section(root, intent)
    created = False
    if not conv:
        conv, created = _manual_id(root), True
    branch, head, named = git_branch(root), git_head(root), named_branches(root, section)
    with _Lock(root, conv):
        thread = load(root, conv) or new_thread(conv)
        heading = (parts.get("heading") or [""])[0]
        if intent and not thread.get("intent"):
            _set_intent(root, thread, intent, "snapshot")  # links a parent, as a prompt would
        elif intent and thread.get("intent_source") == "snapshot" and _first_prompt(intent) == \
                _first_prompt(thread["intent"]) and len(intent) > int(thread.get("intent_chars") or 0):
            # The same chat's later handoff: its verbatim intent carries the prompts since the last one.
            thread["intent"], thread["intent_chars"] = _clip(intent, INTENT_MAX), len(intent)
            if len(intent) > INTENT_MAX:
                _spill(thread, "intent", _clip(intent, HISTORY_PROMPT_MAX))
        if not thread.get("intent") and not intent and heading:
            thread["intent"] = heading
            thread["intent_source"] = "snapshot heading (not verbatim)"
        apply_note(thread, decided=red.get("decided", ()), corrected=red.get("corrected", ()),
                   next_=red.get("next", ()), open_=red.get("open", ()), done=red.get("done", ()),
                   load=" ".join(red.get("load", [])) or None,
                   status=" ".join(red.get("status", [])) or None,
                   goal=" ".join(red.get("goal", [])) or None, intent=intent)
        for item in red.get("tried", ()):
            what, _, res = item.partition(" → ")
            _record_try(thread, what, (res or "noted").strip())
        thread["branch"] = branch or thread.get("branch")
        if head:
            thread["head"] = head
        thread["named_branches"] = named
        thread["snapshot"] = {"ts": thread["updated"], "heading": _clip(heading, 200)}
        save(root, thread)
    if created:
        prune(root, protect=thread["conversation_id"])
    return thread


def _manual_id(root: str) -> str:
    """A new `manual-<UTC time>` id; two handoffs in the same second get `-2`, `-3`, not one thread."""
    base = "manual-" + time.strftime("%Y%m%d-%H%M%S", time.gmtime())
    n, conv = 1, base
    while os.path.exists(os.path.dirname(thread_path(root, conv))):
        n += 1
        conv = "%s-%d" % (base, n)
    return conv


def _first_prompt(text) -> str:
    """The first non-blank line of an intent, whitespace collapsed: in a handoff's verbatim intent
    it is the chat's first prompt, whatever came after."""
    return next((" ".join(ln.split()) for ln in str(text or "").splitlines() if ln.strip()), "")


def resolve_section(root: str, intent: str | None) -> str | None:
    """The thread a handoff with no chat id folds into. Steps 1-3 of resolve(), never its
    "newest thread" guess: where every thread is a handoff (an editor without hooks), the newest
    is often another chat's, and one chat's handoff once folded into another's (review
    2026-12-25). Then the same chat's earlier handoff: an open thread on this branch, updated in
    the last LINK_S, whose intent opens with the same first prompt. None means a new thread."""
    conv = resolve(root, newest=False)
    if conv:
        return conv
    first = _first_prompt(intent)
    if len(first) < 20 or refers_back(first):  # "continue" opens many chats; it names no one
        return None
    branch = git_branch(root)
    for t in all_threads(root):  # newest first
        age = _age(t.get("updated"))
        if age is None or age > LINK_S:
            return None
        if t.get("status") == "open" and t.get("branch") in (None, branch) and _first_prompt(t.get("intent")) == first:
            return t["conversation_id"]
    return None


def resolve(root: str, explicit: str | None = None, newest: bool = True) -> str | None:
    """The chat a CLI call belongs to, so `note` and `handoff` never write into another chat's
    thread when two run at once:

      1. --id, then $AGENT_SPEC_CONVERSATION_ID;
      2. the caller marker the preToolUse hook wrote for this very command (read_caller);
      3. among threads updated in the last RECENT_S, the only one with a turn in progress (the
         calling chat is mid-turn: its prompt is recorded, its stop is not), preferring this branch;
      4. with `newest`, the newest thread updated in the last RECENT_S."""
    for cand in (explicit, os.environ.get("AGENT_SPEC_CONVERSATION_ID")):
        if cand and _safe_id(cand):
            return str(cand)[:128]
    marker = read_caller(root)
    if marker:
        return marker
    recent = [t for t in all_threads(root) if 0 <= (_age(t.get("updated")) or -1) <= RECENT_S]
    if not recent:
        return None
    busy = [t for t in recent if _in_progress(t)]
    branch = git_branch(root)
    if branch and len(busy) > 1:
        busy = [t for t in busy if t.get("branch") in (None, branch)] or busy
    if len(busy) == 1:
        return busy[0]["conversation_id"]
    return recent[0]["conversation_id"] if newest else None


def _in_progress(t: dict) -> bool:
    last = (t.get("turns") or [None])[-1]
    return bool(last and last.get("prompt") is not None and not last.get("stop"))


def caller_path(root: str) -> str:
    return os.path.join(sessions_dir(root), CALLER_FILE)


def _own_command() -> list:
    """The words a caller marker must carry to be this process's: the script's file name and its
    sub-command (`agent-spec-thread.py note`, `agent-spec-memory.py handoff`)."""
    argv = sys.argv or [""]
    return [w for w in (os.path.basename(argv[0]), argv[1] if len(argv) > 1 else "") if w]


def read_caller(root: str) -> str | None:
    """The chat the preToolUse hook named for this shell call: written under CALLER_S ago, and for
    this command. A marker written for another call (`show`, in another chat) is not this call's:
    trusting it once sent one chat's `note` into another's thread (review 2026-12-25). A marker
    with no command (an older hook) is judged by its age alone."""
    try:
        with open(caller_path(root), encoding="utf-8") as fh:
            data = json.load(fh)
        age = time.time() - float(data.get("ts"))
    except (OSError, ValueError, TypeError, AttributeError):
        return None
    conv = data.get("conversation_id")
    command = data.get("command")
    if command is not None and not all(w in str(command) for w in _own_command()):
        return None
    return str(conv) if conv and _safe_id(conv) and 0 <= age <= CALLER_S else None


# ---------------------------------------------------------------- rendering

def primary(root: str, exclude: str | None = None, branch: str | None = None) -> dict | None:
    """The thread a new chat resumes: the newest open non-trivial one on `branch` (updated in the
    last OTHER_DAYS), else the newest open non-trivial one anywhere, else the newest open one.
    A chat started after `git checkout -b feature` still finds the work begun on main; two
    branches worked in parallel each resume their own thread."""
    open_ = [t for t in all_threads(root) if t.get("status") == "open" and t["conversation_id"] != exclude]
    real = [t for t in open_ if not trivial(t)]
    if branch:
        mine = next((t for t in real if t.get("branch") == branch
                     and (_age(t.get("updated")) or 0) <= OTHER_DAYS * 86400), None)
        if mine:
            return mine
    return real[0] if real else (open_[0] if open_ else None)


def state_line(t: dict) -> str:
    turns = t.get("turns") or []
    last = turns[-1] if turns else None
    parts = []
    if t.get("status_note"):
        parts.append(t["status_note"])
    if last and last.get("prompt") is not None and not last.get("reply") and not last.get("stop"):
        parts.append("turn %d got no reply: the chat crashed or was closed mid-turn" % last["n"])
    elif last:
        res = last.get("result") or _turn_result(last)
        parts.append("turn %d %s%s" % (last["n"], res,
                                       "" if last.get("stop") in (None, "completed") else ", stop=" + str(last["stop"])))
    if not parts and t.get("snapshot"):
        # A thread written only by a snapshot (hooks off, e.g. another editor): say where it came from.
        snap = t["snapshot"]
        heading = re.sub(r"^\d{4}-\d{2}-\d{2}\S*\s*(?:\([^)]*\)\s*)?[—-]?\s*", "", str(snap.get("heading") or ""))
        parts.append("from the snapshot of %s%s" % (str(snap.get("ts") or "")[:10], ": " + heading if heading else ""))
    return "; ".join(parts) or "no turns recorded"


def _quote(text: str, prefix: str) -> list:
    return [prefix + ln if ln.strip() else prefix.rstrip() for ln in str(text).splitlines()] or [prefix.rstrip()]


def render(t: dict) -> str:
    """thread.md: the full record, newest state first."""
    c = t.get("consolidated") or {}
    out = ["# Thread %s" % t["conversation_id"], "",
           "<!-- generated from thread.json by agent-spec-thread.py; edit with `note`, not by hand -->", "",
           "started %s | updated %s | status %s | turns %s%s" % (
               t.get("started"), t.get("updated"), t.get("status"), t.get("turn_count"),
               " | branch %s" % t["branch"] if t.get("branch") else ""), ""]
    if t.get("parent") and t.get("link_reason"):
        out += ["Continues chat %s: %s." % (t["parent"], t["link_reason"]), ""]
    if t.get("goal"):
        out += ["Goal: %s" % t["goal"], ""]
    if t.get("head"):
        out += ["Recorded at %s%s." % (t["head"][:12], "; branches it names: " + ", ".join(
            "`%s`" % b for b in t["named_branches"]) if t.get("named_branches") else ""), ""]
    if t.get("root_intent") and t.get("root_intent") != t.get("intent"):
        out += ["## Original intent (from %s, chat %s)" % (t.get("root_started"), t.get("parent")), ""]
        out += _quote(t["root_intent"], "> ") + [""]
    out += ["## " + intent_label(t).capitalize(), ""]
    out += _quote(t.get("intent") or "(not captured)", "> ") + [""]
    if t.get("intent_chars") and t["intent_chars"] > len(t.get("intent") or ""):
        out += ["(first %d of %d chars; `agent-spec-thread.py show --all` has the rest)"
                % (len(t["intent"]), t["intent_chars"]), ""]
    out += ["## State", "", state_line(t), ""]
    for title, key in (("Next", "next"), ("Open", "open"), ("Corrections", "corrected"), ("Decided", "decided"),
                       ("Done", "done")):
        if c.get(key):
            out += ["## " + title, ""] + ["- " + i for i in c[key]] + [""]
    if t.get("load"):
        out += ["## Load next session", "", t["load"], ""]
    if c.get("errors"):
        out += ["## Errors (verbatim)", ""]
        for e in c["errors"]:
            out += ["- turn %s, `%s`:" % (e.get("turn"), e.get("what"))] + _quote(e.get("error", ""), "  > ")
        out.append("")
    if c.get("tried"):
        out += ["## Tried", ""] + ["- turn %s: `%s` → %s" % (x.get("turn"), x.get("what"), x.get("result"))
                                   for x in c["tried"]] + [""]
    if c.get("files"):
        out += ["## Files changed", "", ", ".join("`%s`" % f for f in c["files"]), ""]
    if c.get("asks"):
        out += ["## Later asks (verbatim)", ""]
        for a in c["asks"]:
            out += ["- turn %s:" % a.get("turn")] + _quote(a.get("prompt", ""), "  > ")
        out.append("")
    if t.get("turns"):
        out += ["## Last turns", ""]
        for turn in t["turns"]:
            out.append("- turn %s (%s): %s, %d tried, %d errors%s" % (
                turn.get("n"), turn.get("ts"), turn.get("result") or "in progress", len(turn.get("tried") or []),
                len(turn.get("errors") or []), "; reply: " + turn["reply"] if turn.get("reply") else ""))
        out.append("")
    return "\n".join(out)


DIGEST_CAP = 1300     # bytes of the digest the thread may use; laid out first, so never cut
INTENT_CAP = 700      # chars of the intent shown in the digest; the rest is one `show` away
LINE_CAP = 260


ROOT_INTENT_CAP = 300 # the first chat's intent, when the resumed chat has a long one of its own
INTENT_STATE = 400    # the intent's shown part gives way to errors and decisions down to this
STATE_BYTES = 360     # room kept for them
INTENT_MIN = 200      # the intent shrinks to this before the top next / open item is dropped
INTENT_TAIL = 200     # chars of a cut intent's end that stay shown: its latest prompt, or the question
                      # a pasted log ends with


def _bytes(lines: list) -> int:
    return sum(len(ln.encode("utf-8")) + 1 for ln in lines)


def _fit(lines: list, cap: int) -> tuple:
    """(group, line) pairs in priority order -> whole lines within `cap` bytes. Once a line of a
    group does not fit, the rest of that group is dropped too, so a short third open item never
    shows while the first is hidden; another group's smaller line may still fit. Never cuts a
    line in half."""
    out, used, skipped, closed = [], 0, 0, set()
    for group, line in lines:
        n = len(line.encode("utf-8")) + 1
        if group in closed or used + n > cap:
            closed.add(group)
            skipped += 1
            continue
        out.append(line)
        used += n
    return out, skipped


def _intent_lines(text: str, label: str, limit: int = INTENT_CAP) -> list:
    """The intent, verbatim, within `limit` chars. A longer one shows its start and its end: a
    handoff's intent lists the chat's prompts oldest first, and a pasted log ends with the actual
    question, so the start alone hid the latest direction (review 2026-12-25)."""
    text = str(text or "")
    if len(text) <= limit:
        return ["  %s:" % label] + _quote(text, "    > ")
    body = text.rstrip()
    rows = body.splitlines()
    tail_cap = max(40, min(INTENT_TAIL, limit // 3))
    tail = _clip(rows[-1].strip(), tail_cap) if len(rows) > 1 else ""
    if not tail or body.rfind(rows[-1]) < limit - len(tail):  # one long prompt, or a last line already shown
        end = body[-tail_cap:]
        tail = "…" + (end.split(" ", 1)[1] if " " in end.strip() else end).strip()
    cut = text[:max(0, limit - len(tail))]
    space = max(cut.rfind(" "), cut.rfind("\n"))
    head = cut[:space] if space >= len(cut) - 40 else cut  # a word end, unless a long token follows it
    hidden = max(0, len(text) - len(head) - len(tail))
    return (["  %s:" % label] + _quote(head, "    > ")
            + ["    [+%d chars: agent-spec-thread.py show]" % hidden] + _quote(tail, "    > "))


INTENT_LABELS = {"prompt": "intent (verbatim)", "snapshot": "intent (verbatim, from the snapshot)",
                 "note": "intent (recorded by the agent)"}


def intent_label(t: dict) -> str:
    src = t.get("intent_source")
    return INTENT_LABELS.get(src) or "intent (%s)" % (src or "not captured")


def _label(t: dict) -> str:
    """The chat as the digest names it: 8 chars of a Cursor UUID; any other id (`manual-...`,
    `claude-...`) whole, since its first 8 chars are shared."""
    sid = _safe_id(t["conversation_id"])
    return sid[:8] if re.match(r"^[0-9a-f]{8}-[0-9a-f]{4}-", sid) else sid[:40]


def digest_block(root: str, cap: int = DIGEST_CAP) -> list:
    """The resume block for the sessionStart digest: [] when there is no thread to resume.

    Layout by priority: the head line, the intent (verbatim, up to INTENT_CAP chars), and the top
    `next` and `open` items are always shown; when they do not fit, the intent's shown part
    shrinks (down to INTENT_MIN, with a pointer to the rest) before either item is dropped.
    Everything else fills what is left, group by group."""
    branch = git_branch(root)
    t = primary(root, branch=branch)
    if not t:
        return []
    c = t.get("consolidated") or {}
    short = _safe_id(t["conversation_id"])
    turns = int(t.get("turn_count") or 0)
    # Another branch's thread is still the right resume (a feature branch cut after the chat),
    # but the agent must know the files it names may differ here.
    where = (", on branch %s; checked out now: %s" % (t["branch"], branch)
             if branch and t.get("branch") and t["branch"] != branch else "")
    head = "last session: %s (chat %s%s%s) — %s" % (
        str(t.get("updated") or "")[:16].replace("T", " "), _label(t),
        ", %d turn%s" % (turns, "" if turns == 1 else "s") if turns else "", where, _clip(state_line(t), 160))
    tail = "  full record: .agent-spec/sessions/%s/thread.md" % short
    reserve = len(tail.encode("utf-8")) + 30  # the tail and its "(+N lines not shown)"

    # A linked chat with a long ask of its own: the ask is what is being worked on, so the first
    # chat's words take less room and the tried, error and decided lines still fit.
    own_long = len(str(t.get("intent") or "")) > ROOT_INTENT_CAP

    def intent_block(limit):
        if t.get("root_intent") and t.get("root_intent") != t.get("intent"):
            return (_intent_lines(t["root_intent"], "original intent (verbatim, from %s)" % str(t.get("root_started"))[:10],
                                  min(limit, ROOT_INTENT_CAP) if own_long else limit)
                    # "continue" is short; a long linked prompt is a real ask and gets the same room.
                    + _intent_lines(t.get("intent"), "this chat asked (verbatim)", limit))
        return _intent_lines(t.get("intent") or "(not captured)", intent_label(t), limit)

    nexts = ["  next: " + _clip(i, LINE_CAP) for i in c.get("next") or []]
    opens = ["  open: " + _clip(i, LINE_CAP) for i in c.get("open") or []]
    top = nexts[:1] + opens[:1]
    limit = INTENT_CAP
    # "last session" must not pass off an older open thread as the latest work.
    later = next((x for x in all_threads(root) if x.get("status") == "done" and not trivial(x)
                  and str(x.get("updated") or "") > str(t.get("updated") or "")), None)
    if later:
        head += "\n  newer chat, finished %s (chat %s): %s" % (
            str(later["updated"])[:10], _label(later), _clip(" ".join(str(later.get("intent") or "?").split()), 100))
    # Before the intent, and never dropped: whether git moved past the record (its next step may
    # already be done or moot), and the main task in one line.
    lead = [head] + [ln for ln in (moved_line(root, t), "  goal: " + _clip(t["goal"], LINE_CAP)
                                   if t.get("goal") else "") if ln]
    must = lead + intent_block(limit)
    # What failed, was corrected or was decided stops the next chat from repeating work, so a long
    # intent gives up some of its shown part for it, down to INTENT_STATE chars. The rest is in `show`.
    state = min(STATE_BYTES, 120 * len((c.get("errors") or [])[-1:] + (c.get("tried") or [])[-1:]
                                       + (c.get("corrected") or [])[:1] + (c.get("decided") or [])[-2:]))
    while limit > INTENT_STATE and _bytes(must + top) + reserve + state > cap:
        limit = max(INTENT_STATE, limit - 100)
        must = lead + intent_block(limit)
    while _bytes(must + top) + reserve > cap and limit > INTENT_MIN:
        limit = max(INTENT_MIN, limit - 100)
        must = lead + intent_block(limit)
    top_fit, _ = _fit([("top%d" % i, ln) for i, ln in enumerate(top)], max(0, cap - reserve - _bytes(must)))

    # Priority order: a correction outranks the third next step (review 2026-12-25).
    rest = []
    if c.get("asks"):
        a = c["asks"][-1]
        more = ", %d earlier in `show`" % (len(c["asks"]) - 1) if len(c["asks"]) > 1 else ""
        rest.append(("ask", "  latest ask (turn %s%s): %s" % (a.get("turn"), more, _clip(" ".join(str(a.get("prompt")).split()),
                                                                                LINE_CAP))))
    for e in (c.get("errors") or [])[-2:][::-1]:  # newest first
        rest.append(("error", "  error (turn %s, `%s`): %s" % (
            e.get("turn"), _clip(e.get("what"), 60),
            _clip(" | ".join(ln.strip() for ln in str(e.get("error")).splitlines() if ln.strip()), LINE_CAP))))
    for item in (c.get("corrected") or [])[:2]:  # most important first
        rest.append(("corrected", "  correction: " + _clip(item, LINE_CAP)))
    for item in (c.get("decided") or [])[-3:][::-1]:  # newest first
        rest.append(("decided", "  decided: " + _clip(item, LINE_CAP)))
    rest += [("next", ln) for ln in nexts[1:]] + [("open", ln) for ln in opens[1:]]
    tried = c.get("tried") or []
    if tried:
        rest.append(("tried", "  tried: " + _clip("; ".join("`%s` → %s" % (_clip(x["what"], 70), x["result"])
                                                          for x in reversed(tried[-5:])), LINE_CAP + 120)))
    if c.get("done"):  # the first is the session's main work (_put_first)
        rest.append(("done", "  done: " + _clip(c["done"][0], LINE_CAP)))
    if t.get("load"):
        rest.append(("load", "  load: " + _clip(t["load"], LINE_CAP)))
    elif c.get("files"):
        rest.append(("load", "  files: " + _clip(", ".join("`%s`" % f for f in reversed(c["files"][-6:])), LINE_CAP)))
    others = [o for o in all_threads(root) if o.get("status") == "open" and not trivial(o)
              and o["conversation_id"] != t["conversation_id"]
              and str(o.get("updated") or "") >= time.strftime("%Y-%m-%d", time.gmtime(time.time() - OTHER_DAYS * 86400))]
    if others:
        rest.append(("others", "  other open threads: " + " | ".join(
            "%s %s \"%s\"" % (str(o.get("updated"))[:10], _label(o),
                              _clip(" ".join(str(o.get("intent") or "?").split()), 60)) for o in others[:2])))
    rest_fit, skipped = _fit(rest, max(0, cap - reserve - _bytes(must) - _bytes(top_fit)))
    skipped += len(top) - len(top_fit)
    if skipped:
        tail += " (+%d lines not shown)" % skipped
    return "\n".join(must).split("\n") + top_fit + rest_fit + [tail]


# ---------------------------------------------------------------- search

def _texts(t: dict, hist: list):
    """(label, text) for everything a thread says, the intent first."""
    yield "intent", str(t.get("intent") or "")
    if t.get("root_intent"):
        yield "original intent", str(t["root_intent"])
    if t.get("goal"):
        yield "goal", str(t["goal"])
    c = t.get("consolidated") or {}
    for kind in ("next", "open", "corrected", "decided", "done", "errors", "tried", "files"):
        for x in c.get(kind) or []:
            yield kind, " ".join(str(v) for v in x.values()) if isinstance(x, dict) else str(x)
    for h in hist:
        item = h.get("item")
        yield str(h.get("kind")), " ".join(str(v) for v in item.values()) if isinstance(item, dict) else str(item)


def search(root: str, query: str, limit: int = 5) -> list:
    """Chats matching `query`, best first: [(thread, label, line)], where line is the best matching
    text. Reads live threads, their history, and pruned threads, so nothing recorded is unfindable.
    A chat needs at least half of the query's words."""
    words = list(dict.fromkeys(w.lower() for w in re.findall(r"[A-Za-z0-9_]{3,}", query)))
    if not words:
        return []
    pool = [(t, history(root, t["conversation_id"])) for t in all_threads(root)]
    pool += [(t, t.get("history") or []) for t in archived(root)[::-1]]
    hits = []
    for n, (t, hist) in enumerate(pool):
        seen, best = set(), (0, "", "")
        for label, text in _texts(t, hist):
            low = text.lower()
            found = {w for w in words if w in low}
            seen |= found
            if len(found) > best[0]:
                best = (len(found), label, " ".join(text.split()))
        if seen and len(seen) * 2 >= len(words):
            hits.append((-len(seen), -best[0], n, t, best[1], best[2]))
    hits.sort(key=lambda h: h[:3])
    return [(h[3], h[4], h[5]) for h in hits[:limit]]


# ---------------------------------------------------------------- CLI

def _root() -> str:
    return os.getcwd()


def _pick(root: str, ident: str | None) -> dict | None:
    if ident:
        t = load(root, ident)
        if t:
            return t
        return next((x for x in all_threads(root) + archived(root)[::-1]
                     if _safe_id(x["conversation_id"]).startswith(_safe_id(ident))), None)
    return primary(root, branch=git_branch(root)) or (all_threads(root) or [None])[0]


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="agent-spec-thread.py", description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("show")
    s.add_argument("--id")
    s.add_argument("--json", action="store_true")
    s.add_argument("--all", action="store_true", help="also print history.jsonl: every prompt, every dropped item")
    sub.add_parser("list")
    f = sub.add_parser("search", help="find an earlier chat by words from it, pruned ones included")
    f.add_argument("words", nargs="+")
    sub.add_parser("digest")
    n = sub.add_parser("note")
    n.add_argument("--id")
    n.add_argument("--tried")
    n.add_argument("--result")
    n.add_argument("--decided", action="append", default=[])
    n.add_argument("--next", action="append", default=[])
    n.add_argument("--open", action="append", default=[])
    n.add_argument("--done", action="append", default=[])
    n.add_argument("--load")
    n.add_argument("--status")
    n.add_argument("--intent")
    n.add_argument("--file", help="a snapshot-format section (### Done / Open / Next / ...) to fold in")
    c = sub.add_parser("close")
    c.add_argument("--id")
    c.add_argument("--status", default="done", choices=("done", "abandoned", "open"))
    args = p.parse_args(argv)
    root = _root()

    if args.cmd == "show":
        t = _pick(root, args.id)
        if not t:
            print("no thread recorded in %s" % SESSIONS, file=sys.stderr)
            return 1
        sys.stdout.write(json.dumps(t, indent=1, ensure_ascii=False) + "\n" if args.json else render(t))
        if args.all and not args.json:
            print("\n## History (all prompts, and items that left the record)\n")
            for h in t.get("history") or history(root, t["conversation_id"]):
                item = h.get("item")
                text = json.dumps(item, ensure_ascii=False) if isinstance(item, dict) else str(item)
                print("- %s %s: %s" % (h.get("ts"), h.get("kind"), text))
        return 0
    if args.cmd == "search":
        hits = search(root, " ".join(args.words))
        for t, label, line in hits:
            print("%s  %s  %s\n    %s: %s" % (str(t.get("updated"))[:10], _label(t), t.get("status"), label, _clip(line, 200)))
        if not hits:
            print("(no chat matches)")
        return 0
    if args.cmd == "list":
        for t in all_threads(root):
            print("%s  %-8s %-9s %2s turns  %s" % (str(t.get("updated"))[:16], _label(t),
                                                  t.get("status"), t.get("turn_count") or 0,
                                                  _clip(" ".join(str(t.get("intent") or "").split()), 70)))
        return 0
    if args.cmd == "digest":
        print("\n".join(digest_block(root)))
        return 0
    if args.cmd == "note":
        if args.file:
            try:
                with open(args.file, encoding="utf-8") as fh:
                    section = fh.read()
            except OSError as exc:
                print("cannot read %s: %s" % (args.file, exc), file=sys.stderr)
                return 2
            t = fold_section(root, section, resolve(root, args.id))
            if not t:
                print("%s has no ### Done / Open / Next / Load section" % args.file, file=sys.stderr)
                return 2
        else:
            conv = resolve(root, args.id) or "manual-" + time.strftime("%Y%m%d-%H%M%S", time.gmtime())
            with _Lock(root, conv):
                t = load(root, conv) or new_thread(conv)
                if args.intent and not t.get("intent"):
                    # A chat without prompt hooks (hooks off, another editor): the agent records
                    # the user's words, and the thread links to the one it continues, as a hook would.
                    _set_intent(root, t, redact(args.intent), "note")
                apply_note(t, tried=args.tried and redact(args.tried), result=args.result,
                           decided=[redact(x) for x in args.decided], next_=[redact(x) for x in args.next],
                           open_=[redact(x) for x in args.open], done=[redact(x) for x in args.done],
                           load=args.load, status=args.status and redact(args.status),
                           intent=args.intent and redact(args.intent))
                save(root, t)
        print("thread: %s updated" % os.path.join(SESSIONS, _safe_id(t["conversation_id"]), "thread.md"))
        return 0
    if args.cmd == "close":
        conv = resolve(root, args.id)
        if not conv or not load(root, conv):
            print("no thread to close (pass --id)", file=sys.stderr)
            return 1
        with _Lock(root, conv):  # the hooks write this record too
            t = load(root, conv)
            t["status"] = args.status
            t["updated"] = _now()
            save(root, t)
        print("thread %s: %s" % (_safe_id(t["conversation_id"])[:8], args.status))
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
