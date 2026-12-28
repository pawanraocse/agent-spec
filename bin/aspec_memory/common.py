"""Paths, fact files, team facts, shared helpers, and the duplicate/conflict lint.

Split from bin/agent-spec-memory.py (H-083); the command line is unchanged."""
import functools
import hashlib
import json
import os
import re
from datetime import datetime

ROOT = os.getcwd()
SPEC = os.path.join(ROOT, ".agent-spec")
BIN_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # bin/ (or .agent-spec/bin/)
ENTRY = os.path.join(BIN_DIR, "agent-spec-memory.py")
FACTS = os.path.join(SPEC, "memory", "facts")
ARCHIVE = os.path.join(SPEC, "memory", "snapshots")
SNAPSHOT = os.path.join(SPEC, "SESSION-SNAPSHOT.md")

TYPES = ("decision", "constraint", "gotcha", "reference")

# A fact the digest prints every session has to earn its place. These caps are what
# stops the store becoming a second file nobody can afford to load.
DIGEST_BYTES = 1200
FACT_CAP = 40
SNAPSHOT_BYTES = 12000     # above this, rotate: keep the newest sections, archive the rest
# Every reader of the live file takes only its newest section (digest resume lines, promote,
# handoff, the "newest ## section" instruction), so a second kept section is bytes nobody reads.
# Older sections stay one hop away: ARCHIVE-INDEX.md, `snapshots`, and the retrieval index.
SNAPSHOT_KEEP = 1          # sections left in the live file after a rotation
SNAPSHOT_INDEX_KEEP = 5    # archived-section bullets left in the live file; the rest go to ARCHIVE-INDEX.md
# LL-001: a promoted fact ages out unless it is refreshed or is a constraint. Architecture
# decisions stay relevant across a quarter, so they get longer than plain references.
DEFAULT_TTL_DAYS = {"reference": 90, "decision": 120, "gotcha": 120, "constraint": None}
SUPERSEDED_GRACE_DAYS = 7  # a superseded fact stays beside its replacement this long, for review


def slugify(text, limit=40):
    out = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return out[:limit] or "fact"


def fact_id(subject, text):
    digest = hashlib.sha1((subject + text).encode("utf-8")).hexdigest()[:6]
    return "%s-%s-%s" % (datetime.now().strftime("%Y%m%d"), slugify(subject, 24), digest)


def parse_fact(path):
    try:
        raw = open(path, encoding="utf-8").read()
    except OSError:
        return None
    m = re.match(r"---\n(.*?)\n---\n(.*)", raw, re.S)
    if not m:
        return None
    meta = {}
    for line in m.group(1).split("\n"):
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip()
    meta["body"] = m.group(2).strip()
    meta["path"] = path
    return meta


# Fact schema v2 (L-005): every field below is OPTIONAL, so a v1 fact (no such keys) loads
# and behaves exactly as before: status defaults to active, nothing expires.
CONFIDENCES = ("HIGH", "MEDIUM", "LOW")
STATUSES = ("active", "superseded", "expired", "deprecated", "archived")
_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}$")


def _today():
    return datetime.now().strftime("%Y-%m-%d")


def valid_date(value):
    """True for a real YYYY-MM-DD calendar date."""
    if not _DATE_RE.match(value or ""):
        return False
    try:
        datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        return False
    return True


def fact_status(fact, today=None):
    """Effective status: 'expired' once `expires` is in the past, else the stored status
    (default active). An unknown stored status or an unparseable date never hides a fact;
    lint reports them instead."""
    status = fact.get("status") or "active"
    if status not in STATUSES:
        status = "active"
    expires = fact.get("expires")
    if status == "active" and valid_date(expires) and expires < (today or _today()):
        return "expired"
    return status


def is_active(fact, today=None):
    return fact_status(fact, today) == "active"


def _status_tag(fact):
    status = fact_status(fact)
    return "" if status == "active" else " (%s)" % status


def load_facts():
    if not os.path.isdir(FACTS):
        return []
    out = []
    for name in sorted(os.listdir(FACTS)):
        if not name.endswith(".md"):
            continue
        fact = parse_fact(os.path.join(FACTS, name))
        if fact:
            out.append(fact)
    out.sort(key=lambda f: f.get("created", ""), reverse=True)
    return out


# Shared team facts (T-053): same file format as local facts, kept in their own directory so
# they never count against the local fact cap or INDEX.md, and so a sync can replace them
# wholesale. Local facts win on a (type, subject) collision.
TEAM_DIR = os.path.join(SPEC, "team-facts")
TEAM_FACT_CAP = 40
TEAM_FACT_BYTES = 2000
TEAM_DIGEST_BYTES = 500
TEAM_SYNCED = ".synced"


def team_source_files(src):
    """Fact files in a team-facts source: <src>/facts/*.md if that directory exists, else <src>/*.md."""
    base = os.path.join(src, "facts") if os.path.isdir(os.path.join(src, "facts")) else src
    try:
        return [os.path.join(base, n) for n in sorted(os.listdir(base))
                if n.endswith(".md") and n.lower() != "readme.md"]
    except OSError:
        return []


def valid_team_fact(path):
    """(fact, reason). A team fact needs a known type, a subject and a body, within the size cap."""
    try:
        if os.path.getsize(path) > TEAM_FACT_BYTES:
            return None, "over %d B" % TEAM_FACT_BYTES
    except OSError:
        return None, "unreadable"
    fact = parse_fact(path)
    if not fact:
        return None, "no front matter"
    if fact.get("type") not in TYPES:
        return None, "unknown type '%s'" % fact.get("type", "")
    if not fact.get("subject") or not fact["body"]:
        return None, "missing subject or body"
    fact.setdefault("id", os.path.basename(path)[:-3])
    fact["team"] = True
    return fact, ""


def load_team_facts():
    out = []
    for path in team_source_files(TEAM_DIR)[:TEAM_FACT_CAP]:
        fact, _ = valid_team_fact(path)
        if fact:
            out.append(fact)
    out.sort(key=lambda f: f.get("created", ""), reverse=True)
    return out


def _key(fact):
    return (fact.get("type"), slugify(fact.get("subject", ""), 60))


def team_not_overridden(local, team):
    """Team facts minus any whose (type, subject) a local fact already states: local wins."""
    mine = {_key(f) for f in local}
    return [f for f in team if _key(f) not in mine]


INDEX = os.path.join(SPEC, "memory", "INDEX.md")
INDEX_LINE_MAX = 104

# Words that carry no topic. Negations and modals are here too: lint compares what a
# fact is *about*, then separately compares whether it affirms or forbids.
_NEGATIONS = {"never", "not", "no", "dont", "avoid", "forbid", "forbidden", "ban",
              "banned", "disable", "disabled", "without", "stop"}
_STOPWORDS = _NEGATIONS | {
    "the", "a", "an", "to", "of", "in", "on", "for", "and", "or", "is", "are", "be", "must",
    "should", "always", "do", "does", "use", "using", "used", "enable", "enabled", "all",
    "any", "with", "by", "at", "as", "it", "this", "that", "we", "our", "from", "when",
}
DUP_BODY_SIMILARITY = 0.8
CONFLICT_SIMILARITY = 0.5


def _tokens(text):
    cleaned = text.lower().replace("'", "")
    return re.findall(r"[a-z0-9]+(?:[._][a-z0-9]+)*", cleaned)


def _topic(text):
    return {t for t in _tokens(text) if t not in _STOPWORDS}


def _is_negative(text):
    return any(t in _NEGATIONS for t in _tokens(text))


def _jaccard(a, b):
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def lint_facts(facts):
    """Return (kind, id_a, id_b, message) for every duplicate or opposing pair.

    DUP-KEY   same type and same subject once normalized (two facts, one key).
    DUP-BODY  bodies are near-identical, whatever their type or subject.
    CONFLICT  constraints/decisions about the same topic where one affirms and the
              other forbids. Compared on topic words, so "always use Jackson" and
              "never log bodies" are not flagged.
    """
    from .store import lint_v2  # deferred: store imports this module
    findings = []
    # Only live facts are compared pairwise: a superseded fact is expected to resemble (or
    # contradict) the one that replaced it.
    live = [f for f in facts if is_active(f)]
    for i, a in enumerate(live):
        for b in live[i + 1:]:
            ida, idb = a.get("id", "?"), b.get("id", "?")
            if (a.get("type") == b.get("type")
                    and slugify(a.get("subject", ""), 60) == slugify(b.get("subject", ""), 60)):
                findings.append(("DUP-KEY", ida, idb,
                                 "same type+subject '%s'" % a.get("subject", "")))
            if _jaccard(set(_tokens(a["body"])), set(_tokens(b["body"]))) >= DUP_BODY_SIMILARITY:
                findings.append(("DUP-BODY", ida, idb, "near-identical bodies"))
            if (a.get("type") in ("constraint", "decision")
                    and b.get("type") in ("constraint", "decision")
                    and _is_negative(a["body"]) != _is_negative(b["body"])
                    and _jaccard(_topic(a["body"]), _topic(b["body"])) >= CONFLICT_SIMILARITY):
                findings.append(("CONFLICT", ida, idb, "opposing statements on the same topic"))
    return findings + lint_v2(facts)
# LL-018: handoff stamps a section with the chat that wrote it, so links can join the section
# to the files that chat touched. An HTML comment: invisible when rendered, skipped by summaries.
CONV_MARK = re.compile(r"<!-- conversation: ([A-Za-z0-9._:-]{1,128}) -->")


def _write_atomic(path, text):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(tmp, path)


def _automation_enabled(name):
    """The dashboard's Automations switch (HA-006): .agent-spec/automation.json {"disabled": [...]}."""
    try:
        with open(os.path.join(SPEC, "automation.json"), encoding="utf-8") as fh:
            return name not in (json.load(fh).get("disabled") or [])
    except (OSError, ValueError, AttributeError):
        return True
METRICS = os.path.join(SPEC, "metrics")


def set_field(path, key, value):
    """Set one frontmatter key (replace the line, or add it); body untouched."""
    raw = open(path, encoding="utf-8").read()
    m = re.match(r"(---\n)(.*?)(\n---\n.*)", raw, re.S)
    if not m:
        return
    lines = [l for l in m.group(2).split("\n") if not l.startswith(key + ":")]
    lines.append("%s: %s" % (key, value))
    _write_atomic(path, m.group(1) + "\n".join(lines) + m.group(3))


def _jsonl(path):
    # Regular files only. A log that is a device or a pipe (the fail-open test points them at
    # /dev/full) would never end: /dev/full reads NUL bytes forever with no newline.
    if not os.path.isfile(path):
        return
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict):
                    yield row
    except OSError:
        return
STAGED = os.path.join(SPEC, "memory", "staged-candidates.jsonl")
# Every writer of staged-candidates.jsonl reads, changes and rewrites the whole file: the stop
# hook (receipt friction, each turn), hygiene (re-check), consolidation and snapshot retention.
# Without one lock two of them racing lost a row (review of c068280). Same lock file in
# agent-spec-receipt.py, which runs outside this package.
_STAGED_HELD = [0]


def with_staged_lock(fn):
    """Run `fn` holding the staged-candidates lock (flock; best effort where fcntl is missing).
    Re-entrant within one process, so a locked writer may call another."""
    @functools.wraps(fn)
    def locked(*args, **kwargs):
        if _STAGED_HELD[0]:
            return fn(*args, **kwargs)
        os.makedirs(os.path.dirname(STAGED), exist_ok=True)
        with open(STAGED + ".lock", "a+") as lock:
            try:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX)
            except (ImportError, OSError):
                pass
            _STAGED_HELD[0] += 1
            try:
                return fn(*args, **kwargs)
            finally:
                _STAGED_HELD[0] -= 1
    return locked
# At this many active facts, whatever writes one (a Cursor chat, Claude Code, the CLI) starts a
# detached consolidation run at once instead of waiting for Cursor's sessionEnd:
# similar facts are merged, redundant ones retired, and the rest trimmed to FACT_CAP.
AUTO_CONSOLIDATE_AT = 70
AUTOSTART_MARK = os.path.join(SPEC, "memory", ".consolidate-autostart")
_NO_AUTOSTART = []  # non-empty while apply_actions writes merged facts: no run starts another
BACKLOG_COOLDOWN_H = 1


def _now():
    return datetime.now().isoformat(timespec="seconds")
