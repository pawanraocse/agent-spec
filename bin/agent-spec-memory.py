#!/usr/bin/env python3
"""agent-spec project memory.

A session snapshot is a narrative: good for a human catching up, useless for an agent
that needs one fact. This is the other half — one fact per file, typed, dated, sourced,
and small enough that the whole set can be put in front of a session without reading it.

  add     record one fact
  promote record the bullets of the newest snapshot section as facts (no shell quoting)
  handoff insert a section written to .agent-spec/HANDOFF.md into the snapshot, promote, rotate
  list    what is remembered
  search  find a fact by keyword
  show    one fact in full
  lint    flag duplicate keys, opposing constraints, expired facts, dangling/cyclic supersedes
  index   write memory/INDEX.md — one line per active fact; the only memory file audited for size
  digest  the bounded block the SessionStart hook prints
  forget  retire one fact by id (moved to memory/forgotten/)
  prune   drop stale facts
  rotate  archive old snapshot sections so SESSION-SNAPSHOT.md stays readable
  merge-team <dir>  import shared team facts into .agent-spec/team-facts/ (read-only namespace)

Bounded on purpose. Memory that grows without limit is the problem it was meant to fix:
past a point every session pays for facts nobody reads. `digest` enforces a byte cap,
and `list` says when the store is over its fact cap so someone prunes it deliberately
rather than discovering it as a truncation.
"""
import argparse
import hashlib
import json
import glob
import math
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta

ROOT = os.getcwd()
SPEC = os.path.join(ROOT, ".agent-spec")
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
STATUSES = ("active", "superseded", "expired", "deprecated")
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


# --- LL-005: crux format --------------------------------------------------------------------
# A fact body is one rule line (what to do or avoid, readable alone) of at most RULE_CHARS, then
# optionally "**Why:**" and "**How to apply:**" lines; the whole body at most CRUX_BYTES. The
# digest injects only the rule line; the rest is read on demand (`show`, the Memory page).
RULE_CHARS = 160
CRUX_BYTES = 400
LINK_RE = re.compile(r"\[\[([^\]\s]+)\]\]")


def rule_line(body):
    """The line the digest injects: the body's first line, or for an older one-paragraph fact,
    its opening cut at a sentence or word end within RULE_CHARS and marked with an ellipsis."""
    first = next((l.strip() for l in (body or "").strip().split("\n") if l.strip()), "")
    if len(first) <= RULE_CHARS:
        return first
    cut = first[:RULE_CHARS - 1]
    end = max(cut.rfind(". "), cut.rfind("; "))
    cut = cut[:end + 1] if end >= 60 else cut[:cut.rfind(" ")] if " " in cut else cut
    return cut.rstrip(" ,;:—-") + "…"


def crux_issues(body):
    """Why a body is outside the crux format; [] when it is inside."""
    body = (body or "").strip()
    first = next((l.strip() for l in body.split("\n") if l.strip()), "")
    out = []
    if len(first) > RULE_CHARS:
        out.append("rule line is %d characters (limit %d)" % (len(first), RULE_CHARS))
    size = len(body.encode("utf-8"))
    if size > CRUX_BYTES:
        out.append("body is %d bytes (limit %d)" % (size, CRUX_BYTES))
    return out


def lint_v2(facts):
    """Schema-v2 findings. Facts without v2 fields produce none.

    EXPIRED             `expires` is before today (the fact is treated as non-active).
    MISSING-SUPERSEDES  `supersedes` names a fact that is not in the store.
    SUPERSEDE-CYCLE     following `supersedes` pointers returns to the starting fact.
    BAD-FIELD           confidence/expires/status/version holds an unusable value.
    BAD-LINK            a `[[id]]` link in the body names no fact, live or retired (LL-005).
    """
    findings = []
    # A replacement may point at a fact that has since been archived or forgotten: it still
    # exists on disk, so the link is not missing.
    ids = {f.get("id") for f in facts} | _retired_ids()
    today = _today()
    for f in facts:
        fid = f.get("id", "?")
        conf, exp, st, ver = (f.get(k) for k in ("confidence", "expires", "status", "version"))
        if conf is not None and conf not in CONFIDENCES:
            findings.append(("BAD-FIELD", fid, "-", "confidence '%s' not in %s" % (conf, "|".join(CONFIDENCES))))
        if exp is not None and not valid_date(exp):
            findings.append(("BAD-FIELD", fid, "-", "expires '%s' is not a YYYY-MM-DD date" % exp))
        if st is not None and st not in STATUSES:
            findings.append(("BAD-FIELD", fid, "-", "status '%s' not in %s" % (st, "|".join(STATUSES))))
        if ver is not None and not re.match(r"\d+$", ver):
            findings.append(("BAD-FIELD", fid, "-", "version '%s' is not an integer" % ver))
        if valid_date(exp) and exp < today:
            findings.append(("EXPIRED", fid, "-", "expired %s" % exp))
        for link in LINK_RE.findall(f.get("body") or ""):
            if link not in ids:
                findings.append(("BAD-LINK", fid, link, "[[%s]] names no fact" % link))
        targets = [f.get("supersedes")] + [m for m in re.split(r"[,\s]+", f.get("merges") or "") if m]
        for target in targets:
            if target and target not in ids:
                findings.append(("MISSING-SUPERSEDES", fid, target, "supersedes target not found"))
    by_id = {f.get("id"): f.get("supersedes") for f in facts}
    reported = set()
    for start in by_id:
        seen, cur = [], start
        while cur in by_id and cur not in seen:
            seen.append(cur)
            cur = by_id[cur]
        if cur in seen:
            cycle = seen[seen.index(cur):]
            key = frozenset(cycle)
            if key not in reported:
                reported.add(key)
                findings.append(("SUPERSEDE-CYCLE", cycle[0], cycle[-1],
                                 "cycle: %s" % " -> ".join(cycle + [cycle[0]])))
    return findings


def _print_findings(findings):
    for kind, ida, idb, msg in findings:
        print("%-8s %s <> %s  (%s)" % (kind, ida, idb, msg))


def crux_violations(facts):
    return [(f["id"], crux_issues(f.get("body"))) for f in facts if is_active(f) and crux_issues(f.get("body"))]


def cmd_lint(args):
    local = load_facts()
    facts = local + load_team_facts()
    off = crux_violations(local)
    if getattr(args, "format", False):
        # Advisory (LL-005): older facts predate the format; consolidation rewrites them.
        for fid, issues in off:
            print("FORMAT   %s  (%s)" % (fid, "; ".join(issues)))
        print("%d fact(s) outside the crux format (rule line <= %d characters, body <= %d bytes)"
              % (len(off), RULE_CHARS, CRUX_BYTES))
        return 1 if off else 0
    findings = lint_facts(facts)
    note = ("%d fact(s) outside the crux format (`lint --format` lists them; consolidation rewrites them)"
            % len(off)) if off else ""
    if not findings:
        print("lint: clean (%d facts)" % len(facts))
        if note:
            print(note)
        return 0
    _print_findings(findings)
    print("\n%d finding(s). Resolve by deleting or rewording one fact of each pair." % len(findings))
    if note:
        print(note)
    return 1


def index_text(facts):
    """One short line per fact. Bodies stay in facts/; this is what is cheap to load."""
    lines = ["# Memory index (generated by agent-spec-memory.py index; do not edit)", ""]
    for f in facts:
        if not is_active(f):  # superseded, deprecated or expired: kept on disk, never injected
            continue
        # The id's trailing hash is unique and `show` matches substrings, so the
        # date and slug (a copy of the subject) are not repeated here.
        short = f.get("id", "?").rsplit("-", 1)[-1]
        line = "- %s | %s | %s | %s" % (
            short, f.get("type", "?"), f.get("subject", "")[:40],
            f["body"].split("\n")[0])
        lines.append(line[:INDEX_LINE_MAX])
    return "\n".join(lines) + "\n"


def write_index():
    os.makedirs(os.path.dirname(INDEX), exist_ok=True)
    with open(INDEX, "w", encoding="utf-8") as fh:
        fh.write(index_text(load_facts()))


def cmd_index(args):
    if args.check:
        facts = load_facts()
        current = open(INDEX, encoding="utf-8").read() if os.path.exists(INDEX) else ""
        if not facts and not current:
            return 0
        if current != index_text(facts):
            print("INDEX.md is stale — run ./.agent-spec/bin/agent-spec-memory.py index")
            return 1
        print("INDEX.md is current (%d facts)" % len(facts))
        return 0
    write_index()
    print("wrote %s (%d B)" % (os.path.relpath(INDEX, ROOT), os.path.getsize(INDEX)))
    return 0


def set_status(path, status):
    """Set `status:` in a fact's frontmatter (replace the line, or add it); body untouched."""
    raw = open(path, encoding="utf-8").read()
    m = re.match(r"(---\n)(.*?)(\n---\n.*)", raw, re.S)
    if not m:
        return
    lines = [l for l in m.group(2).split("\n") if not l.startswith("status:")]
    lines.append("status: %s" % status)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(m.group(1) + "\n".join(lines) + m.group(3))


PROPOSED = os.path.join(SPEC, "memory", "proposed")


def cmd_propose(args):
    """PI-009: queue a fact for a person to approve in the dashboard's Proposals inbox.
    Nothing is remembered until someone clicks Approve; the review and learn skills use this
    instead of `add` when the developer has not confirmed the fact yet."""
    text = " ".join(args.text).strip()
    if not 10 <= len(text) <= 600:
        print("A proposed fact is one sentence of 10-600 characters.", file=sys.stderr)
        return 2
    os.makedirs(PROPOSED, exist_ok=True)
    pid = "%s-%s" % (datetime.now().strftime("%Y%m%d"),
                     hashlib.sha1((args.subject + text).encode("utf-8")).hexdigest()[:8])
    row = {"id": pid, "type": args.type, "subject": args.subject, "text": text, "source": args.source,
           "addresses": args.addresses, "evidence": args.evidence, "proposed_at": datetime.now().isoformat(timespec="seconds")}
    with open(os.path.join(PROPOSED, pid + ".json"), "w", encoding="utf-8") as fh:
        json.dump(row, fh, indent=1)
    print("proposed %s — approve it in the dashboard (Project > Proposals)" % pid)
    return 0


def cmd_add(args):
    args.subject = " ".join(args.subject.split())  # one line: a newline would forge frontmatter keys
    if args.type not in TYPES:
        print("type must be one of: %s" % ", ".join(TYPES), file=sys.stderr)
        return 2
    text = " ".join(args.text).strip()
    if len(text) < 10:
        print("A fact needs to be a sentence. Too short to be worth remembering.", file=sys.stderr)
        return 2
    if len(text) > 600:
        print("Too long for a fact (%d chars, cap 600). That is a snapshot section, "
              "not a fact — split it or put it in the snapshot." % len(text), file=sys.stderr)
        return 2

    if args.confidence is not None and args.confidence not in CONFIDENCES:
        print("confidence must be one of: %s" % ", ".join(CONFIDENCES), file=sys.stderr)
        return 2
    if args.expires is not None and not valid_date(args.expires):
        print("expires must be a YYYY-MM-DD date", file=sys.stderr)
        return 2

    existing = load_facts()
    # --supersedes takes one id or several (a consolidation): full ids, or the unique
    # trailing hash `list`/INDEX.md show. Every named fact is kept on disk as superseded.
    olds = []
    for want in [w for w in re.split(r"[,\s]+", args.supersedes or "") if w]:
        found = [f for f in existing if f.get("id") == want] or \
                [f for f in existing if f.get("id", "").endswith("-" + want)]
        if len(found) != 1:
            print("--supersedes: %s fact with id '%s'" % ("no" if not found else "more than one", want),
                  file=sys.stderr)
            return 2
        if found[0] not in olds:
            olds.append(found[0])
    replaced = {f.get("id") for f in olds}

    for f in existing:
        # An edit (--supersedes) may keep the text and change only the subject or type.
        if f["body"].strip().lower() == text.lower() and f.get("id") not in replaced:
            print("Already recorded as %s — not duplicated." % f.get("id"))
            return 0
    old = olds[0] if olds else None

    os.makedirs(FACTS, exist_ok=True)
    fid = fact_id(args.subject, text)
    path = os.path.join(FACTS, fid + ".md")
    extra = ""
    if args.confidence:
        extra += "confidence: %s\n" % args.confidence
    if args.expires:
        extra += "expires: %s\n" % args.expires
    if args.provenance:
        extra += "provenance: %s\n" % " ".join(args.provenance.split())
    addresses = [a for a in re.split(r"[,\s]+", (getattr(args, "addresses", None) or "").lower()) if a]
    if addresses:
        # DV-050: which review-finding classes this fact should make rarer. The model picks them
        # at /agent-spec-remember; the dashboard only counts findings before and after `created`.
        extra += "addresses: %s\n" % ", ".join(re.sub(r"[^a-z0-9_]", "_", a) for a in addresses)
    if old is not None:
        old_version = int(old["version"]) if re.match(r"\d+$", old.get("version", "")) else 1
        extra += "version: %d\nsupersedes: %s\n" % (old_version + 1, old["id"])
        if len(olds) > 1:
            extra += "merges: %s\n" % ", ".join(f["id"] for f in olds[1:])
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("---\nid: %s\ntype: %s\nsubject: %s\ncreated: %s\nsource: %s\n%s---\n%s\n"
                 % (fid, args.type, args.subject, datetime.now().strftime("%Y-%m-%d"),
                    args.source or "conversation", extra, text))
    for f in olds:
        set_status(f["path"], "superseded")
    print("remembered: %s" % fid)
    issues = crux_issues(text)
    if issues:
        print("note: outside the crux format (%s); only the first %d characters reach the digest. "
              "Shape: one rule line, then **Why:** and **How to apply:**." % ("; ".join(issues), RULE_CHARS))
    write_index()
    related = [x for x in lint_facts(load_facts()) if fid in (x[1], x[2])]
    if related:
        print("! this fact overlaps an existing one — review:")
        _print_findings(related)
    active = sum(1 for f in load_facts() if is_active(f))  # superseded facts stay on disk, uncounted
    if active > FACT_CAP:
        print("! %d active facts, cap is %d. Consolidate (add --supersedes id1,id2,...) or forget "
              "some: the digest shows only what fits its byte cap, ranked by the files in play, "
              "then constraints, then age." % (active, FACT_CAP))
    if autostart_consolidation():
        print("! over %d active facts: started a background consolidation run" % AUTO_CONSOLIDATE_AT)
    return 0


def autostart_consolidation():
    """LL-021: past AUTO_CONSOLIDATE_AT active facts, start one detached `consolidate --run --log`.
    At most one start per BACKLOG_COOLDOWN_H (a mark file), never from inside a run, and off with
    AGENT_SPEC_AUTO_CONSOLIDATE=0 or the dashboard's learn-consolidate switch. True when started."""
    if _NO_AUTOSTART or os.environ.get("AGENT_SPEC_AUTO_CONSOLIDATE") == "0" \
            or not _automation_enabled("learn-consolidate") or _effective_active() <= AUTO_CONSOLIDATE_AT:
        return False
    try:
        if time.time() - os.path.getmtime(AUTOSTART_MARK) < BACKLOG_COOLDOWN_H * 3600:
            return False
    except OSError:
        pass
    try:
        os.makedirs(os.path.dirname(AUTOSTART_MARK), exist_ok=True)
        with open(AUTOSTART_MARK, "w", encoding="utf-8") as fh:
            fh.write(_now() + "\n")
        subprocess.Popen([sys.executable, os.path.abspath(__file__), "consolidate", "--run", "--log"],
                         cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        return False
    return True


def cmd_list(args):
    facts = load_facts()
    if args.type:
        facts = [f for f in facts if f.get("type") == args.type]
    print("=== %d facts ===" % len(facts))
    for f in facts[: args.limit]:
        print("  [%-10s] %-12s %s%s" % (f.get("type", "?"), f.get("created", "?"),
                                       f.get("subject", ""), _status_tag(f)))
        print("      %s" % f["body"].split("\n")[0][:110])
    active = sum(1 for f in load_facts() if is_active(f))
    if active > FACT_CAP:
        print("\n! %d active facts, over the cap of %d — consolidate or prune." % (active, FACT_CAP))
    return 0


def _stem(word):
    """Fold plural and tense so 'costs', 'costed' and 'cost' meet on one key."""
    for suf in ("ings", "ing", "ies", "ed", "es", "s"):
        if word.endswith(suf) and len(word) - len(suf) >= 3:
            word = word[: -len(suf)] + ("y" if suf == "ies" else "")
            break
    if word.endswith("e") and len(word) >= 4:
        word = word[:-1]
    return word


def search_facts(query, facts):
    """Rank facts for a free-text query.

    An exact substring match of the whole query leads. Otherwise each query term the fact
    carries scores its inverse document frequency, doubled when it is in the subject, so
    'why does the harness cost more' finds a fact about bench billing without the user
    knowing its exact wording. Active facts always rank above retired ones.
    """
    needle = query.lower().strip()
    terms = {_stem(w) for w in _words(query)}
    docs = []
    for f in facts:
        subj = {_stem(w) for w in _words(f.get("subject", ""))}
        body = {_stem(w) for w in _words(f.get("body", ""))}
        docs.append((f, subj, body))
    n = max(1, len(docs))
    df = {t: sum(1 for _, su, bo in docs if t in su or t in bo) for t in terms}
    scored = []
    for f, subj, body in docs:
        text = (f.get("subject", "") + "\n" + f.get("body", "")).lower()
        score = 100.0 if needle and needle in text else 0.0
        for t in terms:
            if df[t] and (t in subj or t in body):
                score += math.log(1 + n / df[t]) * (2 if t in subj else 1)
        if score > 0:
            scored.append((score, is_active(f), f))
    # Active facts first: a superseded fact is kept for its history, and its replacement
    # restates it, so at any score the live wording is the one to read.
    scored.sort(key=lambda x: (x[1], x[0]), reverse=True)
    return [f for _, _, f in scored]


def cmd_search(args):
    hits = search_facts(args.keyword, load_facts())
    print("=== '%s' — %d facts ===" % (args.keyword, len(hits)))
    for f in hits[: args.limit]:
        print("  %s  [%s]  %s%s" % (f.get("id"), f.get("type"), f.get("subject"), _status_tag(f)))
        print("      %s" % f["body"].replace("\n", " ")[:200])
    if not hits:
        print("  (none)")
    return 0


def cmd_show(args):
    for f in load_facts():
        if f.get("id") == args.id or args.id in f.get("id", ""):
            print(open(f["path"], encoding="utf-8").read())
            return 0
    print("no fact matching '%s'" % args.id, file=sys.stderr)
    return 1


_TOKEN = re.compile(r"[A-Za-z][A-Za-z0-9_]{2,}")
_GENERIC = {"py", "ts", "tsx", "js", "md", "json", "src", "bin", "lib", "test", "tests", "index", "main",
            "agent", "spec", "the", "and", "for", "with", "from", "this", "that", "init"}


def _words(text):
    out = set()
    for tok in _TOKEN.findall(text or ""):
        for part in re.split(r"_|(?<=[a-z])(?=[A-Z])", tok):
            part = part.lower()
            if len(part) > 2 and part not in _GENERIC:
                out.add(part)
    return out


def _git(*a):
    try:
        res = subprocess.run(["git"] + list(a), cwd=ROOT, capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.SubprocessError):
        return ""
    return res.stdout if res.returncode == 0 else ""


def working_paths():
    """Repository paths this checkout is working on: uncommitted, then the last 5 commits'.
    Empty outside git or when AGENT_SPEC_DIGEST_RELEVANCE=0."""
    if os.environ.get("AGENT_SPEC_DIGEST_RELEVANCE", "1") == "0":
        return []
    status = [line[3:].split(" -> ")[-1].strip('"') for line in _git("status", "--porcelain").splitlines()
              if len(line) > 3]
    out = []
    for p in status + _git("log", "-5", "--name-only", "--format=").split():
        if p not in out:
            out.append(p)
    return out[:200]


def working_set(paths=None):
    """Words from what this checkout is working on: the working paths and the branch name."""
    if os.environ.get("AGENT_SPEC_DIGEST_RELEVANCE", "1") == "0":
        return set()
    words = set()
    for p in working_paths() if paths is None else paths:
        words |= _words(p.replace("/", " ").replace(".", " ").replace("-", "_"))
    words |= _words(_git("symbolic-ref", "--short", "-q", "HEAD").replace("/", " ").replace("-", "_"))
    return words


_CONF_RANK = {"HIGH": 2, "MEDIUM": 1, None: 1, "LOW": 0}


def rank_for_digest(facts, words, fact_files=None, paths=(), stats=None):
    """Facts linked to the files in play first (LL-018: a path the fact names or cites), then
    facts sharing working-set words, then constraints. Ties go to what measurement backs
    (LL-007): a fact whose linked mistake recurs less since it was written, then higher
    confidence, then more measured hits, then the newest."""
    fact_files, in_play, stats = fact_files or {}, set(paths), stats or {}

    def score(f):
        linked = len(fact_files.get(f.get("id"), set()) & in_play)
        hits = len(_words(f.get("subject", "") + " " + f.get("body", "")) & words) if words else 0
        st = stats.get(f.get("id")) or {}
        return (min(linked, 3), min(hits, 5), f.get("type") == "constraint", st.get("verdict") == "fewer",
                _CONF_RANK.get(f.get("confidence"), 1), min(len(st.get("hits") or []), 5), f.get("created", ""))
    return sorted(facts, key=score, reverse=True)


# --- LL-018: memory-to-code links -------------------------------------------------------------
# Derived, rebuildable edges from facts and snapshot sections to repository files. A path counts
# only when it is a real file in this repository (or a basename that names exactly one), so
# prose like "e.g." or a deleted file never becomes a link. No new store: links.json is a cache
# the digest and `ingest` read; delete it and the next digest rebuilds it.
LINKS = os.path.join(SPEC, "memory", "links.json")
LINK_EXT = ("py|pyi|ts|tsx|js|jsx|mjs|cjs|json|md|mdc|sh|ps1|sql|yaml|yml|toml|css|html|java|kt|go|rs|rb|"
            "php|cs|c|h|cpp|hpp|swift|scala|gradle|xml|properties")
_PATH_RE = re.compile(r"(?<![\w/-])((?:\.{0,2}/)?(?:[\w.-]+/)*[\w-][\w.-]*\.(?:%s))(?::\d+(?:-\d+)?)?(?![\w/-])"
                      % LINK_EXT)
RELATED_MAX = 2
_REPO_FILES = None


def _repo_files():
    """(paths, basename -> [paths]) for tracked and untracked-but-not-ignored files."""
    global _REPO_FILES
    if _REPO_FILES is None:
        paths = set(p for p in _git("ls-files", "--cached", "--others", "--exclude-standard", "-z").split("\0") if p)
        by_base = {}
        for p in paths:
            by_base.setdefault(os.path.basename(p), []).append(p)
        _REPO_FILES = (paths, by_base)
    return _REPO_FILES


def resolve_paths(text):
    """Repository files a piece of text names, sorted. Ambiguous basenames are dropped."""
    files, by_base = _repo_files()
    out = set()
    for m in _PATH_RE.finditer(text or ""):
        p = m.group(1)
        while p.startswith(("./", "../")):
            p = p.split("/", 1)[1]
        if p in files:
            out.add(p)
        elif "/" not in p:
            hits = by_base.get(p, [])
            if len(hits) == 1:
                out.add(hits[0])
        else:
            hits = [f for f in files if f.endswith("/" + p)]
            if len(hits) == 1:
                out.add(hits[0])
    return sorted(out)


def _snapshot_files():
    files = [SNAPSHOT] if os.path.exists(SNAPSHOT) else []
    if os.path.isdir(ARCHIVE):
        files += sorted(os.path.join(ARCHIVE, n) for n in os.listdir(ARCHIVE)
                        if n.endswith(".md") and n != "ARCHIVE-INDEX.md")
    return files


def build_links():
    items = []
    for f in load_facts():
        edges = [["mentions", p] for p in resolve_paths(f.get("subject", "") + " " + f.get("body", ""))]
        src = f.get("source") or ""
        derived = re.match(r"SESSION-SNAPSHOT (.+)$", src)
        if derived:
            edges.append(["derived", derived.group(1).strip()])
        else:
            edges += [["source", p] for p in resolve_paths(src)]
        edges += [["addresses", a] for a in re.split(r"[,\s]+", f.get("addresses") or "") if a]
        items.append({"kind": "fact", "id": f.get("id"), "title": f.get("subject", ""),
                      "where": os.path.relpath(f["path"], ROOT), "status": fact_status(f), "edges": edges})
    chats = None
    for path in _snapshot_files():
        text = open(path, encoding="utf-8", errors="replace").read()
        for head, body in _sections(text):
            edges = [["mentions", p] for p in resolve_paths(body)]
            stamp = CONV_MARK.search(body)
            if stamp:
                # touched: the files the section's own chat read, edited or ran (from its events),
                # which a section's prose often leaves unnamed.
                if chats is None:
                    chats = chat_files()
                edges += [["touched", p] for p in sorted(chats.get(stamp.group(1), ("", set()))[1])]
            items.append({"kind": "section", "id": _heading_name(head), "title": _summary_line(body)[:140],
                          "where": os.path.relpath(path, ROOT), "edges": edges})
    return {"version": 1, "built": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"), "items": items}


def _sources_mtime():
    newest = 0.0
    for d in (FACTS,):
        if os.path.isdir(d):
            newest = max([newest, os.path.getmtime(d)] +
                         [e.stat().st_mtime for e in os.scandir(d) if e.name.endswith(".md")])
    for p in _snapshot_files():
        newest = max(newest, os.path.getmtime(p))
    if os.path.isdir(ARCHIVE):
        newest = max(newest, os.path.getmtime(ARCHIVE))
    return newest


def write_links():
    data = build_links()
    os.makedirs(os.path.dirname(LINKS), exist_ok=True)
    tmp = LINKS + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=0, ensure_ascii=False)
    os.replace(tmp, LINKS)
    return data


def load_links():
    """links.json, rebuilt when a fact or snapshot file is newer than it."""
    try:
        if os.path.getmtime(LINKS) >= _sources_mtime():
            with open(LINKS, encoding="utf-8") as fh:
                return json.load(fh)
    except (OSError, ValueError):
        pass
    try:
        return write_links()
    except OSError:
        return build_links()


def _clip(text, cap):
    text = " ".join((text or "").split())
    return text if len(text) <= cap else text[:cap - 1].rstrip() + "…"


def related_sessions(links, paths, limit=RELATED_MAX):
    """Archived snapshot sections that name the files in play, most overlap then newest first.
    Live sections are left out: the digest's resume lines already carry the newest one."""
    live = os.path.relpath(SNAPSHOT, ROOT)
    in_play = set(paths)
    scored = []
    for item in links.get("items", []):
        if item.get("kind") != "section" or item.get("where") == live:
            continue
        hits = {e[1] for e in item.get("edges", []) if e[0] in ("mentions", "touched")} & in_play
        if hits:
            scored.append((len(hits), item.get("id", ""), item))
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return [s[2] for s in scored[:limit]]


def cmd_links(args):
    data = write_links()
    facts = [i for i in data["items"] if i["kind"] == "fact"]
    secs = [i for i in data["items"] if i["kind"] == "section"]
    print("links: %d facts (%d linked to files), %d snapshot sections (%d linked), %d edges -> %s"
          % (len(facts), sum(1 for i in facts if any(e[0] in ("mentions", "source") for e in i["edges"])),
             len(secs), sum(1 for i in secs if i["edges"]), sum(len(i["edges"]) for i in data["items"]),
             os.path.relpath(LINKS, ROOT)))
    return 0


def cmd_digest(args):
    """The bounded block the SessionStart hook prints.

    Facts that mention the files and branch in play first, then constraints (the facts that
    make a session's work wrong if it does not know them), then the rest by recency, until
    the byte cap.
    """
    # Non-active facts (superseded, deprecated, expired, past `expires`) are never injected.
    # team_not_overridden still sees the full local list: a retired local fact keeps
    # shadowing a team fact on the same (type, subject), as before.
    all_local = load_facts()
    facts = [f for f in all_local if is_active(f)]
    org = [f for f in team_not_overridden(all_local, load_team_facts())
           if f.get("type") == "constraint" and is_active(f)]
    lines, org_used = [], 0
    for f in org:
        line = "- [org] %s: %s" % (f.get("subject", ""), rule_line(f["body"]))
        if org_used + len(line) > TEAM_DIGEST_BYTES:
            lines.append("- [org] (more org constraints — see .agent-spec/team-facts/)")
            break
        lines.append(line)
        org_used += len(line)
    if not facts:
        if lines:
            print("\n".join(lines))
        return 0
    # Self-learning digest: past the byte cap, which facts are shown is decided by what this
    # checkout is working on, not only by age. LL-018: a fact linked to a file in play leads.
    paths = working_paths()
    links = load_links() if paths else {"items": []}
    fact_files = {i["id"]: {e[1] for e in i["edges"] if e[0] in ("mentions", "source")}
                  for i in links.get("items", []) if i.get("kind") == "fact"}
    ordered = rank_for_digest(facts, working_set(paths), fact_files, paths, _load_stats()["facts"])
    related = related_sessions(links, paths)
    related_line = ""
    if related:
        # Whole entries only: a cut entry names a section nobody can find.
        head = "- related sessions in %s/: " % os.path.relpath(ARCHIVE, ROOT)
        entries = ["%s (%s)" % (_clip(i["id"], 60), os.path.basename(i["where"])) for i in related]
        while entries and len(head + "; ".join(entries)) > 240:
            entries.pop()
        related_line = head + "; ".join(entries) if entries else ""
    due_line = consolidation_digest_line()
    budget = DIGEST_BYTES - sum(len(x) + 1 for x in (related_line, due_line) if x)
    used, org_lines = 0, len(lines)
    for f in ordered:
        line = "- [%s] %s: %s" % (f.get("type", "?"), f.get("subject", ""), rule_line(f["body"]))
        if used + len(line) > budget:
            lines.append("- (%d more facts — ./.agent-spec/bin/agent-spec-memory.py list)"
                         % (len(ordered) - (len(lines) - org_lines)))
            break
        lines.append(line)
        used += len(line)
    if related_line:
        lines.append(related_line)
    if due_line:
        lines.append(due_line)
    print("\n".join(lines))
    return 0


def cmd_merge_team(args):
    """Replace .agent-spec/team-facts/ with the valid facts from <dir>. Invalid, oversized or
    excess files are skipped and named; the previous team facts are removed only after the
    source has been read. A git submodule at team-facts/ is used as-is, never overwritten."""
    src = os.path.abspath(args.source)
    if not os.path.isdir(src):
        print("merge-team: %s is not a directory" % args.source)
        return 1
    if os.path.exists(os.path.join(TEAM_DIR, ".git")) and os.path.realpath(src) != os.path.realpath(TEAM_DIR):
        print("merge-team: %s is a git checkout (submodule); update it with git, not merge-team"
              % os.path.relpath(TEAM_DIR, ROOT))
        return 0
    keep, skipped = [], []
    for path in team_source_files(src):
        fact, reason = valid_team_fact(path)
        if not fact:
            skipped.append("%s (%s)" % (os.path.basename(path), reason))
        elif len(keep) >= TEAM_FACT_CAP:
            skipped.append("%s (over the %d-fact cap)" % (os.path.basename(path), TEAM_FACT_CAP))
        else:
            keep.append((path, fact))
    if os.path.realpath(src) != os.path.realpath(TEAM_DIR):
        os.makedirs(TEAM_DIR, exist_ok=True)
        for name in os.listdir(TEAM_DIR):
            if name.endswith(".md") or name == TEAM_SYNCED:
                os.remove(os.path.join(TEAM_DIR, name))
        for path, _ in keep:
            with open(path, encoding="utf-8") as s, open(
                    os.path.join(TEAM_DIR, os.path.basename(path)), "w", encoding="utf-8") as d:
                d.write(s.read())
        with open(os.path.join(TEAM_DIR, TEAM_SYNCED), "w") as fh:
            fh.write(datetime.now().replace(microsecond=0).isoformat() + "\n")
    team = [f for _, f in keep]
    local = load_facts()
    overridden = len(team) - len(team_not_overridden(local, team))
    print("merge-team: %d team fact(s) from %s; %d skipped; %d overridden by local facts"
          % (len(team), os.path.basename(src), len(skipped), overridden))
    for s in skipped:
        print("  skipped: " + s)
    findings = lint_facts(local + team)
    if findings:
        _print_findings(findings)
        print("  %d lint finding(s) across local + team facts; local facts win in the digest."
              % len(findings))
    return 0


FORGOTTEN = os.path.join(SPEC, "memory", "forgotten")
ARCHIVED = os.path.join(SPEC, "memory", "archived")


def _retired_ids():
    ids = set()
    for d in (ARCHIVED, FORGOTTEN):
        if os.path.isdir(d):
            ids.update(n[:-3] for n in os.listdir(d) if n.endswith(".md"))
    return ids


def _move(path, directory):
    os.makedirs(directory, exist_ok=True)
    os.replace(path, os.path.join(directory, os.path.basename(path)))


def retired_facts(facts, today=None):
    """(fact, reason) for every fact that no longer belongs in facts/: expired, deprecated, or
    superseded more than SUPERSEDED_GRACE_DAYS ago. The supersede date is the replacement's
    `created`; with no replacement on disk, the file's last write (set_status rewrote it)."""
    today = today or _today()
    grace = (datetime.strptime(today, "%Y-%m-%d") - timedelta(days=SUPERSEDED_GRACE_DAYS)).strftime("%Y-%m-%d")
    replaced_on = {}
    for f in facts:
        for target in [f.get("supersedes")] + [m for m in re.split(r"[,\s]+", f.get("merges") or "") if m]:
            if target:
                replaced_on[target] = max(replaced_on.get(target, ""), f.get("created", ""))
    out = []
    for f in facts:
        status = fact_status(f, today)
        if status in ("expired", "deprecated"):
            out.append((f, status))
        elif status == "superseded":
            when = replaced_on.get(f.get("id")) or datetime.fromtimestamp(
                os.path.getmtime(f["path"])).strftime("%Y-%m-%d")
            if when < grace:
                out.append((f, status))
    return out


def archive_retired(dry_run=False):
    """Move retired facts to memory/archived/ (LL-001). Returns the (fact, reason) list."""
    doomed = retired_facts(load_facts())
    if doomed and not dry_run:
        for f, _ in doomed:
            _move(f["path"], ARCHIVED)
        write_index()
    return doomed


def cmd_archive_retired(args):
    doomed = archive_retired(args.dry_run)
    if not doomed:
        print("no retired facts to archive.")
        return 0
    for f, why in doomed:
        print("  %-10s %s  [%s] %s" % (why, f.get("id"), f.get("type"), f.get("subject")))
    print("%s %d retired fact(s) %s memory/archived/"
          % ("would archive" if args.dry_run else "archived", len(doomed),
             "to" if args.dry_run else "into"))
    return 0


def cmd_forget(args):
    """Retire one fact by its exact id: the file moves to memory/forgotten/ (recoverable by
    moving it back), the index is rewritten, and the digest stops carrying it."""
    fact = next((f for f in load_facts() if f.get("id") == args.id), None)
    if fact is None:
        print("no fact with id '%s'" % args.id, file=sys.stderr)
        return 2
    os.makedirs(FORGOTTEN, exist_ok=True)
    os.replace(fact["path"], os.path.join(FORGOTTEN, os.path.basename(fact["path"])))
    write_index()
    print("forgot %s  [%s] %s" % (fact["id"], fact.get("type"), fact.get("subject")))
    return 0


def cmd_restore(args):
    """LL-013: bring a retired fact back. It moves from memory/archived/ or memory/forgotten/ (or
    stays in facts/ when it was only superseded) and becomes active; an active fact that
    replaced it is marked superseded, so one version of the fact is live."""
    path = None
    for directory in (FACTS, ARCHIVED, FORGOTTEN):
        cand = os.path.join(directory, os.path.basename(args.id) + ".md")
        if os.path.isfile(cand):
            path = cand
            break
    if path is None:
        print("no fact with id '%s' in facts/, archived/ or forgotten/" % args.id, file=sys.stderr)
        return 2
    if os.path.dirname(path) != FACTS:
        _move(path, FACTS)
        path = os.path.join(FACTS, os.path.basename(path))
    set_status(path, "active")
    newer = [f for f in load_facts() if is_active(f) and f["id"] != args.id
             and args.id in [f.get("supersedes")] + re.split(r"[,\s]+", f.get("merges") or "")]
    for f in newer:
        set_status(f["path"], "superseded")
    write_index()
    print("restored %s%s" % (args.id, "; superseded %s" % ", ".join(f["id"] for f in newer) if newer else ""))
    return 0


def cmd_extend(args):
    """LL-013: push a fact's `expires` out to today + N days (0 removes the expiry)."""
    fact = next((f for f in load_facts() if f.get("id") == args.id), None)
    if fact is None:
        print("no fact with id '%s'" % args.id, file=sys.stderr)
        return 2
    if args.days == 0:
        raw = open(fact["path"], encoding="utf-8").read()
        m = re.match(r"(---\n)(.*?)(\n---\n.*)", raw, re.S)
        if m:
            kept = [l for l in m.group(2).split("\n") if not l.startswith("expires:")]
            _write_atomic(fact["path"], m.group(1) + "\n".join(kept) + m.group(3))
        print("extended %s: no expiry" % args.id)
    else:
        until = (datetime.now() + timedelta(days=args.days)).strftime("%Y-%m-%d")
        set_field(fact["path"], "expires", until)
        print("extended %s to %s" % (args.id, until))
    write_index()
    return 0


def cmd_prune(args):
    facts = load_facts()
    cutoff = (datetime.now() - timedelta(days=args.older_than)).strftime("%Y-%m-%d")
    doomed = [f for f in facts
              if f.get("created", "9999") < cutoff and f.get("type") != "constraint"]
    if not doomed:
        print("nothing to prune (constraints are never pruned by age).")
        return 0
    for f in doomed:
        print("%s %s  [%s] %s" % ("would archive" if args.dry_run else "archived",
                                  f.get("id"), f.get("type"), f.get("subject")))
        if not args.dry_run:
            _move(f["path"], ARCHIVED)  # reversible: move the file back into facts/
    if args.dry_run:
        print("\n--dry-run: nothing was moved. Re-run without it to apply.")
    else:
        write_index()
    return 0


# The snapshot skill has written three heading shapes over time: '# Session Snapshot …',
# '## <date> …' and '## Session <date> …'. All three start a section. '## Archived
# sections' starts the index a rotation leaves behind; later snapshots append after it,
# so it can sit mid-file.
SECTION_RE = re.compile(r"(?m)^(?=# Session Snapshot\b"
                        r"|##[ \t]+(?:Session[ \t]+)?\d{4}-\d{2}-\d{2}"
                        r"|## Archived sections[ \t]*$)")
INDEX_HEADING = "## Archived sections"


def _split_snapshot(text):
    """Split a snapshot file into (preamble, sections, index_lines).

    Each section keeps its heading line and its trailing newlines, so joining the
    preamble and the sections reproduces the file minus the index blocks. Every
    '## Archived sections' block is pulled out, so a rotation rebuilds one index
    instead of stacking a new one after each run.
    """
    chunks = SECTION_RE.split(text)
    preamble, sections, index = chunks[0], [], []
    for chunk in chunks[1:]:
        if chunk.startswith(INDEX_HEADING):
            index.extend(l for l in chunk.split("\n")[1:] if l.strip())
        else:
            sections.append(chunk)
    return preamble, sections, index


def _heading_name(heading):
    return re.sub(r"^#+\s*(?:Session Snapshot|Session)?\s*", "", heading).strip(" —")


def _sections(text):
    """Split a snapshot file into (heading, body) pairs, index blocks excluded."""
    return [sec.partition("\n")[::2] for sec in _split_snapshot(text)[1]]


def _summary_line(body):
    """The first real sentence of a section, for an index line.

    Older sections carry a '## Session Summary'; dated sections start straight into
    '### Done' and a bullet list, so fall back to the first line of content.
    """
    m = re.search(r"(?ms)^## Session Summary\s*\n+(.+?)(?:\n\s*\n|\Z)", body)
    if m:
        return " ".join(m.group(1).split())
    for line in body.split("\n"):
        line = line.strip()
        if line and not line.startswith(("#", ">", "<!--")):
            return " ".join(line.lstrip("-* ").replace("**", "").split())
    return ""


def snapshot_bullets(text):
    """(heading, items) for the newest snapshot section: its top-level bullets, wrapped lines
    joined, bold markers stripped. Sections append before the archive index, so the newest is
    the last one `_split_snapshot` returns."""
    sections = _sections(text)
    if not sections:
        return "", []
    heading, body = sections[-1]
    items = []
    for line in body.split("\n"):
        bullet = re.match(r"^(?:[-*]|\d+\.)\s+(.*)$", line)
        if bullet:
            items.append(bullet.group(1).strip())
        elif items and items[-1] is not None and line.startswith((" ", "\t")) and line.strip():
            items[-1] += " " + line.strip()  # a wrapped bullet continues on an indented line
        elif line.strip():
            items.append(None)  # prose or a heading ends the previous item
    return _heading_name(heading), [i.replace("**", "").strip() for i in items if i]


def cmd_promote(args):
    """Record snapshot bullets as facts, read from the file rather than passed on a command line.

    A model that writes `add ... "uses `serve.py`"` gets the backticks run as command
    substitution: in a real shell the fact is silently mangled (and `serve.py` executed), and a
    permission-gated agent has the call refused. Taking the text from the file it already wrote
    also means each fact is written once, not twice, which is most of a handoff's output cost.
    """
    if not os.path.exists(SNAPSHOT):
        print("no SESSION-SNAPSHOT.md — write the section first", file=sys.stderr)
        return 2
    heading, items = snapshot_bullets(open(SNAPSHOT, encoding="utf-8").read())
    if not items:
        print("the newest snapshot section has no bullets to promote", file=sys.stderr)
        return 2
    return _promote_items(heading, items, args.pick, args.all, args.type, args.expires_days)


def _split_lead(text):
    """(subject, body) for a snapshot bullet. A 'Subject: rest' or 'Subject — rest' lead becomes
    the subject and leaves the body (LL-002: the body used to repeat it, 'subject: subject: body').
    A lead ending in a period is the first sentence, not a label, so the body keeps all of it."""
    lead = re.match(r"^([^.:;—]{3,60}?)([.:;]| — )\s+", text)
    if not lead:
        return " ".join(text.split()[:6]), text
    subject = lead.group(1).strip()
    rest = text[lead.end():].strip()
    if lead.group(2) != "." and len(rest) >= 10:
        return subject, rest
    return subject, text


def _default_expiry(ftype, days=None):
    """YYYY-MM-DD a promoted fact expires on: `days` when given (0 = never), else by type."""
    if days is None:
        days = DEFAULT_TTL_DAYS.get(ftype)
    if not days:
        return None
    return (datetime.now() + timedelta(days=days)).strftime("%Y-%m-%d")


def _promote_items(heading, items, pick, every, ftype, expires_days=None):
    if pick:
        try:
            picks = sorted({int(n) for n in re.split(r"[,\s]+", pick) if n})
        except ValueError:
            print("--pick takes bullet numbers, e.g. 1,3", file=sys.stderr)
            return 2
        bad = [n for n in picks if not 1 <= n <= len(items)]
        if bad:
            print("--pick: no bullet %s (the section has %d)" % (bad[0], len(items)), file=sys.stderr)
            return 2
    elif every:
        picks = list(range(1, len(items) + 1))
    else:
        print("newest section: %s" % heading)
        for n, item in enumerate(items, 1):
            print("%3d. %s" % (n, item[:160]))
        print("record with: promote --all | --pick 1,3  [--type %s]" % "|".join(TYPES))
        return 0
    # One summary line, not add's per-fact chatter: an agent reads every line a tool prints, and
    # five copies of the cap warning cost more output explaining them than the facts did.
    import contextlib
    import io
    worst, added, dupes, failed = 0, [], 0, []
    for n in picks:
        text = items[n - 1]
        subject, body = _split_lead(text)
        one = argparse.Namespace(type=ftype, subject=subject, text=[body],
                                 source="SESSION-SNAPSHOT %s" % heading, confidence=None,
                                 expires=_default_expiry(ftype, expires_days),
                                 provenance=None, addresses=None, supersedes=None)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cmd_add(one)
        worst = max(worst, code)
        m = re.search(r"^remembered: (\S+)", out.getvalue(), re.M)
        if m:
            added.append(m.group(1))
        elif "not duplicated" in out.getvalue():
            dupes += 1
        else:
            failed.append("bullet %d: %s" % (n, (err.getvalue() or out.getvalue()).strip().splitlines()[0]))
    print("remembered %d fact(s)%s%s" % (len(added), ": " + ", ".join(added) if added else "",
                                         "; %d already recorded" % dupes if dupes else ""))
    for line in failed:
        print("! " + line, file=sys.stderr)
    active = sum(1 for f in load_facts() if is_active(f))
    if added and active > FACT_CAP:
        print("! %d active facts, cap is %d: consolidate later with add --supersedes" % (active, FACT_CAP))
    return worst


HANDOFF = os.path.join(SPEC, "HANDOFF.md")
# LL-018: handoff stamps a section with the chat that wrote it, so links can join the section
# to the files that chat touched. An HTML comment: invisible when rendered, skipped by summaries.
CONV_MARK = re.compile(r"<!-- conversation: ([A-Za-z0-9._:-]{1,128}) -->")
CONV_RECENT_S = 900


def current_conversation():
    """The chat running this command: $AGENT_SPEC_CONVERSATION_ID, else the conversation of the
    newest event in events.jsonl when that event is under 15 minutes old (the hook logs the shell
    call that runs handoff before it runs). None when neither holds: no stamp beats a wrong one."""
    env = (os.environ.get("AGENT_SPEC_CONVERSATION_ID") or "").strip()
    if env:
        return env[:128] if CONV_MARK.fullmatch("<!-- conversation: %s -->" % env[:128]) else None
    newest, conv = "", None
    for row in _jsonl(os.path.join(METRICS, "events.jsonl")):
        ts, cid = str(row.get("ts") or ""), str(row.get("conversation_id") or "")
        if cid and cid != "unknown" and ts >= newest:
            newest, conv = ts, cid
    if not conv:
        return None
    try:
        when = datetime.fromisoformat(newest.replace("Z", "+00:00"))
        if when.tzinfo is None:
            when = when.astimezone()
        age = (datetime.now(when.tzinfo) - when).total_seconds()
    except ValueError:
        return None
    if not 0 <= age <= CONV_RECENT_S or not CONV_MARK.fullmatch("<!-- conversation: %s -->" % conv):
        return None
    return conv


def cmd_handoff(args):
    """Put a new section into SESSION-SNAPSHOT.md without the agent reading or editing it.

    Appending by hand means reading a large file to place the section above the archive index
    and editing it with a long anchor: measured at 8 tool calls and about 3x the output of
    writing a fresh file. Here the agent Writes only its new section to HANDOFF.md, and one call
    with no quoted text inserts it, records the facts and rotates.
    """
    src = args.file or HANDOFF
    if not os.path.isfile(src):
        print("no %s — Write the section there first" % os.path.relpath(src, ROOT), file=sys.stderr)
        return 2
    section = open(src, encoding="utf-8").read().strip()
    if len(section) < 20:
        print("%s is empty" % os.path.relpath(src, ROOT), file=sys.stderr)
        return 2
    if not re.match(r"^## \d{4}-\d{2}-\d{2}", section):  # rotate and the digest find dated headings
        section = "## %s — handoff\n\n%s" % (datetime.now().strftime("%Y-%m-%d"),
                                               re.sub(r"^#+ .*\n+", "", section, count=1)
                                               if section.startswith("#") else section)
    conv = getattr(args, "conversation", None) or current_conversation()
    if conv and not CONV_MARK.search(section):
        head, _, rest = section.partition("\n")
        section = "%s\n<!-- conversation: %s -->\n%s" % (head, conv[:128], rest)
    text = open(SNAPSHOT, encoding="utf-8").read() if os.path.exists(SNAPSHOT) else ""
    at = re.search(r"(?m)^" + re.escape(INDEX_HEADING) + r"\s*$", text)
    if at:
        text = text[:at.start()].rstrip("\n") + "\n\n" + section + "\n\n" + text[at.start():]
    else:
        text = (text.rstrip("\n") + "\n\n" if text.strip() else "") + section + "\n"
    os.makedirs(SPEC, exist_ok=True)
    with open(SNAPSHOT, "w", encoding="utf-8") as fh:
        fh.write(text)
    if os.path.abspath(src) == os.path.abspath(HANDOFF):
        os.remove(src)  # a one-shot input; its content now lives in the snapshot
    print("snapshot: section added to %s" % os.path.relpath(SNAPSHOT, ROOT))
    code = 0
    if args.promote and args.promote != "none":
        heading, items = snapshot_bullets(text)
        if items:
            every = args.promote == "all"
            code = _promote_items(heading, items, None if every else args.promote, every, args.type,
                                  args.expires_days)
    cmd_rotate(argparse.Namespace(force=False))
    return code


def cmd_snapshots(args):
    """Every snapshot section, live and archived, so the record can be reviewed
    without opening a 29 KB file to find out what is in it.
    """
    rows = []
    if os.path.exists(SNAPSHOT):
        text = open(SNAPSHOT, encoding="utf-8").read()
        for head, body in _sections(text):
            rows.append(("live", _heading_name(head),
                         len(body.encode("utf-8")), _summary_line(body)))
    for f in sorted(glob.glob(os.path.join(ARCHIVE, "*.md"))):
        text = open(f, encoding="utf-8").read()
        for head, body in _sections(text):
            rows.append((os.path.basename(f)[:28],
                         _heading_name(head),
                         len(body.encode("utf-8")), _summary_line(body)))
    if not rows:
        print("no snapshot sections")
        return 0
    total = sum(r[2] for r in rows)
    print("%-30s %-24s %8s  %s" % ("where", "section", "bytes", "summary"))
    for where, name, size, summary in rows:
        print("%-30s %-24s %8d  %s" % (where, name[:24], size, summary[:70]))
    print("\n%d sections, %d B total. Live file: %d B (rotate above %d B)."
          % (len(rows), total,
             os.path.getsize(SNAPSHOT) if os.path.exists(SNAPSHOT) else 0,
             SNAPSHOT_BYTES))
    return 0


ARCHIVE_INDEX = os.path.join(ARCHIVE, "ARCHIVE-INDEX.md")
ARCHIVE_INDEX_HEAD = ("# Snapshot archive index\n\n"
                      "> Every section rotated out of SESSION-SNAPSHOT.md, oldest first, except the newest\n"
                      "> %d, which the live file still lists. `agent-spec-memory.py snapshots` shows sizes.\n\n"
                      % SNAPSHOT_INDEX_KEEP)


def _index_pointer():
    return "> Older sections: `%s`." % os.path.relpath(ARCHIVE_INDEX, ROOT)


def _append_archive_index(lines):
    if not lines:
        return
    os.makedirs(ARCHIVE, exist_ok=True)
    head = "" if os.path.exists(ARCHIVE_INDEX) else ARCHIVE_INDEX_HEAD
    with open(ARCHIVE_INDEX, "a", encoding="utf-8") as fh:
        fh.write(head + "\n".join(lines) + "\n")


def _write_atomic(path, text):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(tmp, path)


def cmd_rotate(args):
    """Archive old snapshot sections so the live file stays small enough to read.

    The snapshot is append-only by design — the record of reversed decisions is the
    point — but an unbounded file gets truncated by whatever loads it, silently, and the
    oldest entries are the ones that vanish. Rotating moves them somewhere they can still
    be read on purpose.

    The one-line index of what left is split the same way (LL-003): the live file lists the
    newest SNAPSHOT_INDEX_KEEP bullets and points at memory/snapshots/ARCHIVE-INDEX.md, which
    holds the rest. Each index line lives in exactly one of the two files.
    """
    if not os.path.exists(SNAPSHOT):
        print("no SESSION-SNAPSHOT.md")
        return 0
    text = open(SNAPSHOT, encoding="utf-8").read()
    size = len(text.encode("utf-8"))
    preamble, sections, old_index = _split_snapshot(text)
    # Rotate on count as well as size: a section past SNAPSHOT_KEEP has no reader in the live file.
    if size <= SNAPSHOT_BYTES and len(sections) <= SNAPSHOT_KEEP and not args.force:
        print("%d B, %d section(s), under the %d B threshold — nothing to rotate."
              % (size, len(sections), SNAPSHOT_BYTES))
        return 0

    pointer = _index_pointer()
    old_index = [l for l in old_index if l.strip() != pointer]
    archived = sections[:-SNAPSHOT_KEEP] if len(sections) > SNAPSHOT_KEEP else []
    kept = sections[len(archived):]
    bullets_in = [i for i, l in enumerate(old_index) if l.startswith("- ")]
    if not archived and len(bullets_in) <= SNAPSHOT_INDEX_KEEP and len(bullets_in) == len(old_index):
        print("only %d sections and %d index lines — nothing to archive." % (len(sections), len(old_index)))
        return 0

    new_lines = []
    target = None
    if archived:
        os.makedirs(ARCHIVE, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        target = os.path.join(ARCHIVE, "snapshots-through-%s.md" % stamp)
        _write_atomic(target, "# Archived session snapshots\n\n"
                              "> Rotated out of SESSION-SNAPSHOT.md on %s, so the live file stays small enough to\n"
                              "> load in full. Retention later distils it into LEARNINGS.md.\n\n"
                              % datetime.now().strftime("%Y-%m-%d") + "".join(archived))
        # Each bullet names its file, so it stays findable after it leaves the live file.
        for sec in archived:
            h, _, body = sec.partition("\n")
            new_lines.append("- **%s** — %s → `%s`" % (_heading_name(h),
                                                       (_summary_line(body) or "no summary")[:110],
                                                       os.path.basename(target)))
    lines = old_index + new_lines
    bullet_at = [i for i, l in enumerate(lines) if l.startswith("- ")]
    live_from = bullet_at[-SNAPSHOT_INDEX_KEEP] if len(bullet_at) >= SNAPSHOT_INDEX_KEEP else (
        bullet_at[0] if bullet_at else len(lines))
    # Older lines (and every '> Moved to' note) go to ARCHIVE-INDEX.md; the newest bullets stay.
    moved = lines[:live_from] + [l for l in lines[live_from:] if not l.startswith("- ")]
    live = [l for l in lines[live_from:] if l.startswith("- ")]
    _append_archive_index(moved)
    index = [INDEX_HEADING] + live
    if moved or os.path.exists(ARCHIVE_INDEX):
        index.append(pointer)
    _write_atomic(SNAPSHOT, preamble + "".join(kept).rstrip("\n") + "\n\n" + "\n".join(index) + "\n")
    if archived:
        print("archived %d sections to %s; %d kept."
              % (len(archived), os.path.relpath(target, ROOT), SNAPSHOT_KEEP))
    else:
        print("moved %d index lines to %s; %d sections kept."
              % (len(moved), os.path.relpath(ARCHIVE_INDEX, ROOT), len(kept)))
    return 0


THROUGH_RE = re.compile(r"^snapshots-through-(\d{4})(\d{2})(\d{2})-\d{6}\.md$")


def consolidate_snapshots(keep_recent=3, older_than_days=14, dry_run=False):
    """LL-004: fold interim rotation files into one file per month. Returns {month: [names]}.

    The newest `keep_recent` files and any file younger than `older_than_days` stay as they
    are. A section already present in the month file (same text) is not written twice; index
    blocks found inside an interim file move to ARCHIVE-INDEX.md; every reference to a folded
    file in ARCHIVE-INDEX.md or the live snapshot is rewritten to its month file.
    """
    if not os.path.isdir(ARCHIVE):
        return {}
    names = sorted(n for n in os.listdir(ARCHIVE) if THROUGH_RE.match(n))
    candidates = names[:-keep_recent] if keep_recent > 0 else names
    cutoff = (datetime.now() - timedelta(days=older_than_days)).strftime("%Y%m%d")
    groups = {}
    for n in candidates:
        y, m, d = THROUGH_RE.match(n).groups()
        if y + m + d < cutoff:
            groups.setdefault("%s-%s" % (y, m), []).append(n)
    if dry_run or not groups:
        return groups
    renames = {}
    for month, files in sorted(groups.items()):
        target = os.path.join(ARCHIVE, "snapshots-%s.md" % month)
        text = open(target, encoding="utf-8").read() if os.path.exists(target) else (
            "# Archived session snapshots — %s\n\n> Rotation files from this month, rolled into one. "
            "Retention distils it into LEARNINGS.md %d days after the month ends.\n\n"
            % (month, RETAIN_DAYS))
        seen = {sec.strip() for sec in _split_snapshot(text)[1]}
        carried = []
        for n in files:
            pre, secs, idx = _split_snapshot(open(os.path.join(ARCHIVE, n), encoding="utf-8").read())
            # Anything in the preamble besides the standard header is content: keep it.
            extra = [l for l in pre.split("\n") if l.strip() and not l.startswith(("# Archived session", ">"))]
            if extra:
                text = text.rstrip("\n") + "\n\n" + "\n".join(extra) + "\n\n"
            for sec in secs:
                if sec.strip() not in seen:
                    seen.add(sec.strip())
                    text = text.rstrip("\n") + "\n\n" + sec.rstrip("\n") + "\n"
            carried.extend(idx)
            renames[n] = os.path.basename(target)
        _write_atomic(target, text)
        _append_archive_index(carried)
        for n in files:
            os.remove(os.path.join(ARCHIVE, n))
    for path in (ARCHIVE_INDEX, SNAPSHOT):
        if os.path.exists(path):
            body = open(path, encoding="utf-8").read()
            new = body
            for old, month_file in renames.items():
                new = new.replace(old, month_file)
            if new != body:
                _write_atomic(path, new)
    return groups


def cmd_consolidate_snapshots(args):
    groups = consolidate_snapshots(args.keep_recent, args.older_than_days, args.dry_run)
    count = sum(len(v) for v in groups.values())
    if not count:
        print("nothing to roll up (newest %d files and files under %d days are kept)."
              % (args.keep_recent, args.older_than_days))
        return 0
    print("%s %d snapshot file(s) into %s"
          % ("would roll" if args.dry_run else "rolled", count,
             ", ".join("snapshots-%s.md" % m for m in sorted(groups))))
    return 0


# LL-019: archive retention. A month file holds whole sessions: what was done, what was open,
# which files to load next. Months later almost none of it is worth reading, and .agent-spec/ is
# not in git, so it is never pruned by anything else. What a later session can act on is the
# decisions, the corrections to earlier work and the gotchas. Retention keeps those bullets in
# LEARNINGS.md, stages the strongest few for P2 to propose as facts, and removes the month file.
# The removal is final: only the distilled bullets and the archive index lines survive.
RETAIN_DAYS = 30          # a month file is distilled once its month ended this many days ago
RETAIN_STAGE_MAX = 5      # new bullets staged for P2 per run (P2 is due at DUE_STAGED)
LEARNINGS = os.path.join(ARCHIVE, "LEARNINGS.md")
LEARNINGS_HEAD = ("# Learnings distilled from archived snapshots\n\n"
                  "> Decisions, corrections and gotchas kept from month files that retention removed\n"
                  "> (`agent-spec-memory.py retain-snapshots`). The rest of each session's text is gone.\n")
MONTH_RE = re.compile(r"^snapshots-(\d{4})-(\d{2})\.md$")
LEARN_HEAD_RE = re.compile(r"(?i)\b(correction|mistake|wrong|regress|root cause|gotcha|lesson|pitfall|"
                           r"learn|decision|decided|constraint|rejected)")
LEARN_OPEN_RE = re.compile(r"(?i)\b(open|pending|undecided|to decide|next|todo|not done)\b")
LEARN_LEAD_RE = re.compile(r"(?i)^\**(gotcha|lesson|decision|correction|constraint|root cause)\b")
LEARNED_LINE_RE = re.compile(r"^- \*\*\w+\*\* \([^)]*\) ")
LEARN_ORDER = {"correction": 0, "gotcha": 1, "constraint": 2, "decision": 3}


def _learn_kind(word):
    w = word.lower()
    if re.search(r"correction|mistake|wrong|regress|root cause", w):
        return "correction"
    if w in ("gotcha", "lesson", "pitfall") or w.startswith("learn"):
        return "gotcha"
    return "constraint" if w == "constraint" else "decision"


def _learning_bullets(section):
    """[(kind, text)] for the bullets of one snapshot section a later session can act on: those
    under a decision, correction or gotcha subheading, and any bullet that leads with such a label.
    'Done', 'Open items', 'Decisions open' and 'Load these files' are narrative or open questions
    and drop out."""
    body = section.partition("\n")[2]
    out, kind, cur = [], None, None
    for line in body.split("\n"):
        if line.startswith("#"):
            m = None if LEARN_OPEN_RE.search(line) else LEARN_HEAD_RE.search(line)  # 'Decisions open' asks
            kind, cur = (_learn_kind(m.group(1)) if m else None), None
            continue
        bullet = re.match(r"^(?:[-*]|\d+\.)\s+(.*)$", line)
        if bullet:
            text = bullet.group(1).strip()
            lead = LEARN_LEAD_RE.match(text)
            k = kind or (_learn_kind(lead.group(1)) if lead else None)
            cur = [k, text] if k else None
            if cur:
                out.append(cur)
        elif cur is not None and line.startswith((" ", "\t")) and line.strip():
            cur[1] += " " + line.strip()  # a wrapped or nested line continues the bullet
        elif line.strip():
            cur = None
    out = [(k, " ".join(t.replace("**", "").split())) for k, t in out]
    return [(k, t) for k, t in out if len(t) >= 15 and not t.endswith("?")]  # a question decides nothing


def _words(text):
    return set(re.findall(r"[a-z0-9_./-]{3,}", (text or "").lower()))


def _covered(text, known):
    """True when `text` says what a known fact or kept bullet already says (word-set overlap)."""
    w = _words(text)
    return not w or any(k and len(w & k) / len(w | k) >= 0.6 for k in known)


def retain_snapshots(older_than_days=RETAIN_DAYS, dry_run=False, stage=True):
    """LL-019: distil month files whose month ended `older_than_days` or more ago into
    LEARNINGS.md, move their index blocks to ARCHIVE-INDEX.md, point index references at
    LEARNINGS.md, remove the month files, and stage the strongest new bullets for P2.
    Returns {"files": [...], "sections": n, "kept": n, "staged": n}."""
    res = {"files": [], "sections": 0, "kept": 0, "staged": 0}
    if not os.path.isdir(ARCHIVE):
        return res
    today = datetime.now().date()
    for n in sorted(os.listdir(ARCHIVE)):
        m = MONTH_RE.match(n)
        if not m:
            continue
        y, mo = int(m.group(1)), int(m.group(2))
        month_end = (datetime(y + mo // 12, mo % 12 + 1, 1) - timedelta(days=1)).date()
        if (today - month_end).days >= older_than_days:
            res["files"].append(n)
    if dry_run or not res["files"]:
        return res
    learned = open(LEARNINGS, encoding="utf-8").read() if os.path.exists(LEARNINGS) else LEARNINGS_HEAD
    known = [_words(f.get("body")) for f in load_facts() if is_active(f)]
    known += [_words(LEARNED_LINE_RE.sub("", l)) for l in learned.split("\n") if l.startswith("- ")]
    fresh = []
    for n in res["files"]:
        _pre, sections, index = _split_snapshot(open(os.path.join(ARCHIVE, n), encoding="utf-8").read())
        block = []
        for sec in sections:
            res["sections"] += 1
            name = _heading_name(sec.partition("\n")[0])[:60]
            for kind, text in _learning_bullets(sec):
                if _covered(text, known):
                    continue
                known.append(_words(text))
                block.append("- **%s** (%s) %s" % (kind, re.sub(r"[()]", "", name), text[:500]))
                fresh.append((kind, text, name))
        if block:
            learned = learned.rstrip("\n") + "\n\n## %s\n\n" % n[len("snapshots-"):-len(".md")] + \
                "\n".join(block) + "\n"
        res["kept"] += len(block)
        _append_archive_index(index)
    _write_atomic(LEARNINGS, learned)
    for path in (ARCHIVE_INDEX, SNAPSHOT):
        if os.path.exists(path):
            body = open(path, encoding="utf-8").read()
            new = body
            for n in res["files"]:
                new = new.replace(n, os.path.basename(LEARNINGS))
            if new != body:
                _write_atomic(path, new)
    for n in res["files"]:
        os.remove(os.path.join(ARCHIVE, n))
    if stage and fresh:
        res["staged"] = _stage_learnings(fresh)
    return res


def _stage_learnings(fresh):
    """Queue the strongest new bullets (corrections first, then gotchas, constraints, decisions;
    newest first within a kind) in staged-candidates.jsonl, where P2 reads them and proposes the
    ones still true as facts for a person to approve. Returns how many were added."""
    picked = sorted(reversed(fresh), key=lambda f: LEARN_ORDER.get(f[0], 9))[:RETAIN_STAGE_MAX]
    rows = []
    try:
        with open(STAGED, encoding="utf-8") as fh:
            for line in fh:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict):
                    rows.append(row)
    except OSError:
        pass
    have = {str(r.get("candidate") or "") for r in rows}
    ts = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    added = 0
    for kind, text, name in picked:
        cand = ("%s (archived session %s): %s" % (kind, name, text))[:300]
        if cand in have:
            continue
        rows.append({"session_id": "archive:%s" % name, "ts": ts, "task": "snapshot retention",
                     "candidate": cand, "status": "pending", "kind": "archive-%s" % kind})
        added += 1
    if added:
        os.makedirs(os.path.dirname(STAGED), exist_ok=True)
        _write_atomic(STAGED, "".join(json.dumps(r, sort_keys=True) + "\n" for r in rows))
    return added


def cmd_retain_snapshots(args):
    res = retain_snapshots(args.older_than_days, args.dry_run, stage=not args.no_stage)
    if not res["files"]:
        print("nothing to distil (month files are kept until their month ended %d days ago)."
              % args.older_than_days)
        return 0
    if args.dry_run:
        print("would distil %s into %s" % (", ".join(res["files"]), os.path.relpath(LEARNINGS, ROOT)))
        return 0
    print("distilled %d month file(s) (%d sections) into %s: %d bullet(s) kept, %d staged for P2; removed %s"
          % (len(res["files"]), res["sections"], os.path.relpath(LEARNINGS, ROOT), res["kept"],
             res["staged"], ", ".join(res["files"])))
    return 0


HANDOFF_SALVAGE_S = 120  # younger than this, another chat may be about to run `handoff` itself


def salvage_handoff(session=None):
    """An orphan HANDOFF.md: the agent wrote its section and the chat ended before `handoff` ran.
    The next chat's Write would overwrite it unread, so hygiene inserts it instead (no promote).
    An empty one is removed. Returns "inserted", "removed" or None."""
    import contextlib
    import io
    try:
        age = time.time() - os.path.getmtime(HANDOFF)
    except OSError:
        return None
    if age < HANDOFF_SALVAGE_S:
        return None
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        code = cmd_handoff(argparse.Namespace(file=None, promote="none", type="reference",
                                              expires_days=None, conversation=session))
    if code == 0:
        return "inserted"
    try:
        os.remove(HANDOFF)
        return "removed"
    except OSError:
        return None


def _automation_enabled(name):
    """The dashboard's Automations switch (HA-006): .agent-spec/automation.json {"disabled": [...]}."""
    try:
        with open(os.path.join(SPEC, "automation.json"), encoding="utf-8") as fh:
            return name not in (json.load(fh).get("disabled") or [])
    except (OSError, ValueError, AttributeError):
        return True


def cmd_hygiene(args):
    """P1 upkeep at sessionEnd (LL-001, LL-004): archive retired facts, roll old snapshot files
    into months, then (with --log, i.e. from the hook) count the session and run P2 consolidation
    when due (LL-006). The P1 steps are deterministic; P2 calls a model only when due. With --log,
    one row in metrics/automation.jsonl when something changed or failed, none when nothing did."""
    started = datetime.now()
    parts, status = [], "ok"
    try:
        salvaged = salvage_handoff(args.session)
        if salvaged:
            parts.append("%s an orphan HANDOFF.md" % salvaged)
        doomed = archive_retired()
        if doomed:
            parts.append("archived %d retired fact(s)" % len(doomed))
        groups = consolidate_snapshots()
        rolled = sum(len(v) for v in groups.values())
        if rolled:
            parts.append("rolled %d snapshot file(s) into %s"
                         % (rolled, ", ".join("snapshots-%s.md" % m for m in sorted(groups))))
        if _automation_enabled("snapshot-retention"):
            kept = retain_snapshots()
            if kept["files"]:
                parts.append("distilled %d month file(s) into LEARNINGS.md (%d bullet(s) kept, %d staged)"
                             % (len(kept["files"]), kept["kept"], kept["staged"]))
    except (OSError, ValueError) as exc:
        status = "failed"
        parts.append("%s: %s" % (type(exc).__name__, exc))
    try:
        r = reinforce()
        if r["rewarded"] or r["decaying"]:
            parts.append("reinforced %d fact(s), %d decaying" % (len(r["rewarded"]), len(r["decaying"])))
    except (OSError, ValueError) as exc:
        status = "failed"
        parts.append("reinforce: %s: %s" % (type(exc).__name__, exc))
    if args.log and _automation_enabled("learn-consolidate"):
        # sessionEnd only (--log): count the session, and run P2 when it is due. Before the links
        # rebuild, so the links describe the facts this run leaves behind.
        try:
            consolidation_tick()
            consolidate_run(log=True, session=args.session)
        except (OSError, ValueError) as exc:
            _log_automation("learn-consolidate", "failed", "%s: %s" % (type(exc).__name__, exc), started, args.session)
    try:
        write_links()  # derived; rebuilt every run so ingest and the digest read current links
    except OSError as exc:
        status = "failed"
        parts.append("links: %s" % exc)
    reason = "; ".join(parts) or "nothing to do"
    print(reason)
    if args.log and parts:
        row = {"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "name": "memory-hygiene",
               "status": status, "reason": reason[:200], "source": "hook",
               "duration_ms": int((datetime.now() - started).total_seconds() * 1000)}
        if args.session:
            row["session"] = str(args.session)[:128]
        try:
            metrics = os.path.join(SPEC, "metrics")
            os.makedirs(metrics, exist_ok=True)
            with open(os.path.join(metrics, "automation.jsonl"), "a", encoding="utf-8") as fh:
                fh.write(json.dumps(row, separators=(",", ":")) + "\n")
        except OSError:
            pass
    return 0 if status == "ok" else 1


# --- LL-007: reinforcement and decay --------------------------------------------------------
# A hit is measured: the fact was injected into a chat (metrics/injections.jsonl) and that chat
# then read, edited or ran a file the fact links to (metrics/events.jsonl x links.json). Counts
# accumulate in memory/fact-stats.json, so log retention never lowers them. Every 3 new hits raise
# `confidence` one level and push `expires` out 90 days. A linked, non-constraint fact older than
# 60 days with no hit in 60 days, in a project that had at least 5 working chats in that time,
# gets `expires` today+14: it shows as expiring soon and leaves on its own unless it is used.
# Unlinked facts cannot be measured this way and are left to their TTL and to consolidation.
FACT_STATS = os.path.join(SPEC, "memory", "fact-stats.json")
METRICS = os.path.join(SPEC, "metrics")
REWARD_EVERY = 3
REWARD_DAYS = 90
DECAY_AFTER_DAYS = 60
DECAY_TO_DAYS = 14
DECAY_MIN_CHATS = 5
STATS_KEEP = 200
CONFIDENCE_UP = {"LOW": "MEDIUM", "MEDIUM": "HIGH", None: "HIGH", "HIGH": "HIGH"}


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


def chat_files():
    """{conversation_id: (date, {repository paths it read, edited or ran})} from events.jsonl."""
    root = os.path.realpath(ROOT)
    files, _ = _repo_files()
    out = {}
    for row in _jsonl(os.path.join(METRICS, "events.jsonl")):
        conv = row.get("conversation_id")
        if not conv:
            continue
        found = set()
        target = str(row.get("target") or "")
        if target.startswith("file_path="):
            found.add(target[len("file_path="):])
        elif target.startswith("command="):
            found.update(resolve_paths(target[len("command="):]))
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
    here = os.path.dirname(os.path.abspath(__file__))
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
    chats = chat_files()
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
STAGED = os.path.join(SPEC, "memory", "staged-candidates.jsonl")
DUE_SESSIONS = 10
DUE_DAYS = 7
DUE_STAGED = 5
RUN_COOLDOWN_H = 24
# Over FACT_CAP the digest picks its ~5 facts out of noise, and one 12-action run spends most of its
# actions on rewrites, which shrink nothing. Backlog mode sends one prompt per fact type (disjoint
# batches, so a merge in one cannot invalidate another), asks for merges and retirements only, and
# may run hourly until the count is under the cap.
BACKLOG_PASSES = 4
# A "retire" action is a proposal: the fact stays active until a person approves it in Inbox ›
# Proposals, which runs `forget`. Before LL-020 it was only written to consolidation-runs.jsonl,
# which no approval screen reads, so every proposed retirement was lost and the count never fell.
RETIRE_PROPOSED = os.path.join(SPEC, "memory", "proposed-retire")
# LL-021: the model decides like a maintainer. A retirement or the losing side of a conflict (the older
# fact) is applied at once and recorded with an Undo, so memory shrinks without a person in the loop.
# Constraints still wait for a person, and at most AUTO_RETIRE_MAX facts leave per run.
AUTO_RETIRE_MAX = 8        # per run, across all backlog passes
# Who may retire without a person. A live run on 2026-12-13 showed why: qwen2.5-coder:7b retired 12
# sound facts in one run, giving "No longer relevant." or "covered by the merged fact" for merges the
# validator had rejected. A local model's retirements are proposals unless AGENT_SPEC_TRUST_LOCAL_MODEL=1.
TRUSTED_RETIRE = ("in-chat", "cursor-agent")
RETIRE_REASON_MIN = 25     # "No longer relevant." is not a reason
# Past this many active facts, whatever writes one (a Cursor chat, Claude Code, the CLI) starts a
# detached consolidation run at once instead of waiting for Cursor's sessionEnd.
AUTO_CONSOLIDATE_AT = 70
AUTOSTART_MARK = os.path.join(SPEC, "memory", ".consolidate-autostart")
_NO_AUTOSTART = []  # non-empty while apply_actions writes merged facts: no run starts another
BACKLOG_COOLDOWN_H = 1
LOCK_STALE_S = 900
PROMPT_BYTES = 12000
MAX_ACTIONS = 12
CLUSTER_MIN, CLUSTER_MAX = 3, 8
AUTO_OPS = ("merge", "rewrite")
PROPOSAL_OPS = ("conflict", "retire", "remember", "rule")
_BACKTICK = re.compile(r"`([^`\n]{1,80})`")

CONSOLIDATE_SYSTEM = """You consolidate a software project's memory facts. Facts are injected into every new
coding-agent chat, so fewer, sharper facts are better. Return ONLY a JSON object:
{"actions": [ ... ]}  with at most %d actions. Allowed actions:
  {"op":"merge","ids":["id1","id2",...],"type":"constraint|decision|gotcha|reference","subject":"...","text":"...","addresses":"category"}
     one fact replaces several that say the same thing or belong together
  {"op":"rewrite","id":"id","subject":"...","text":"..."}   a sharper version of one fact
  {"op":"conflict","ids":["id1","id2"],"note":"..."}         two facts disagree; the newer one is kept and the older retired
  {"op":"retire","id":"id","reason":"..."}                    stale, history, covered by another fact (name its id), or unused;
     the reason says why in a full sentence. Never retire a fact you also merge in this answer
  {"op":"remember","type":"...","subject":"...","text":"...","addresses":"category","evidence":"..."}  a new fact from a staged correction or repeated friction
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


def _now():
    return datetime.now().isoformat(timespec="seconds")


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
    """(due, reason). Due on any of: 10 sessions, 7 days, over the fact cap, 5 staged candidates (corrections, repeated friction)."""
    state = _read_state() if state is None else state
    reasons = []
    if int(state.get("sessions_since") or 0) >= DUE_SESSIONS:
        reasons.append("%d sessions since the last run" % int(state["sessions_since"]))
    age = _age_days(state.get("last_run_at") or state.get("created_at"))
    if age is not None and age >= DUE_DAYS:
        reasons.append("%d days since the last run" % int(age))
    active = sum(1 for f in load_facts() if is_active(f)) if cands is None else cands["active"]
    active -= len(_pending_retires() & ({f["id"] for f in load_facts() if is_active(f)} if cands is None
                                        else set(cands["facts"])))
    if active > FACT_CAP:
        reasons.append("%d active facts over the cap of %d" % (active, FACT_CAP))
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
    for n, s in enumerate(cands["staged"][:10]):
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
history, no longer true, or unused (used=0/N). Use "conflict" for two facts that disagree: the newer is
kept. Do not "rewrite" a fact you are not merging. Skip what you are unsure of."""


def _fact_age(f):
    """Sort key, oldest first: the created date. File times are not used: any status edit rewrites
    them, so two facts of the same day have no reliable order and a conflict between them is refused."""
    return f.get("created") or ""


def _effective_active():
    """Active facts that are not waiting for approval to retire."""
    ids = {f["id"] for f in load_facts() if is_active(f)}
    return len(ids - _pending_retires())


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
    over = cands["active"] - len(waiting) - cands["cap"]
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
            prompts.append(BACKLOG_HEAD % (cands["active"] - len(waiting), cands["cap"], over, part)
                           + (" %d more already wait for approval to retire and are not shown." % len(waiting)
                              if waiting else "")
                           + "\n\nFacts (type %s):\n" % ftype + "".join(chunk))
    return prompts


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


def _check_text(new_text, olds):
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
    return None


def _trusted_to_retire(model):
    return str(model or "").startswith(TRUSTED_RETIRE) or os.environ.get("AGENT_SPEC_TRUST_LOCAL_MODEL") == "1"


def apply_actions(actions, model="in-chat", mark_staged=True, retire_budget=None):
    """Validate and apply. Returns the run record written to consolidation-runs.jsonl.
    `mark_staged=False` for a backlog pass, whose prompt did not show the staged candidates."""
    import contextlib
    import io
    active = {f["id"]: f for f in load_facts() if is_active(f)}
    used = set()
    auto_retired = retire_budget if retire_budget is not None else [0]  # shared across a run's passes
    trusted = _trusted_to_retire(model)
    # An id the same answer also merges or rewrites is that action's to decide: a separate
    # retirement of it would stand even when the merge is rejected.
    merging = {str(i) for x in (actions or []) if isinstance(x, dict) and x.get("op") in AUTO_OPS
               for i in (x.get("ids") or ([x["id"]] if x.get("id") else []))}
    run = {"ts": _now(), "model": model, "applied": [], "proposed": [], "rejected": []}
    _NO_AUTOSTART.append(1)

    def reject(a, why):
        run["rejected"].append({"op": str(a.get("op"))[:20], "ids": a.get("ids") or [a.get("id")], "why": why})

    for a in (actions or [])[:MAX_ACTIONS * 2]:
        op = a.get("op")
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
            if target.get("type") == "constraint" or not trusted or auto_retired[0] >= AUTO_RETIRE_MAX:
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
        why = _check_text(text, olds)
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
                                 source="consolidation %s (%s)" % (run["ts"][:10], model), confidence=None,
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
    run["staged_reviewed"] = _mark_staged_reviewed() if mark_staged else 0
    return run


def _mark_staged_reviewed():
    """After the model has answered, the staged rows it was shown are `reviewed`, so the same
    candidate is not sent again. A signature that recurs later starts a new pending row."""
    shown = {(s["session_id"], s["candidate"]) for s in _staged_pending()}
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
    here = os.path.dirname(os.path.abspath(__file__))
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


def consolidate_run(force=False, log=False, session=None):
    """One P2 run when due (or forced): returns the line it prints."""
    started = datetime.now()
    state = _read_state()
    cands = consolidation_candidates()
    due, reason = consolidation_due(state, cands)
    if not due and not force:
        return "not due (%d sessions since the last run)" % int(state.get("sessions_since") or 0)
    backlog = cands["active"] - len(_pending_retires() & set(cands["facts"])) > FACT_CAP
    cooldown = BACKLOG_COOLDOWN_H if backlog else RUN_COOLDOWN_H
    last = _age_days(state.get("last_attempt_at"))
    if not force and last is not None and last * 24 < cooldown:
        return "due (%s) but in the %d h cooldown" % (reason, cooldown)
    if not _take_lock():
        return "another consolidation is running"
    try:
        state["last_attempt_at"] = _now()
        _write_state(state)
        nothing = not (cands["pairs"] or cands["dup_prefix"] or cands["clusters"] or cands["staged"]
                       or cands.get("ineffective") or cands.get("crux")) \
            and cands["active"] <= FACT_CAP
        if nothing:
            line, status, model = "nothing to consolidate", "ok", None
        else:
            prompts = (backlog_prompts(cands)[:BACKLOG_PASSES] if backlog else []) or [consolidation_prompt(cands)]
            totals, answered, model, status = [0, 0, 0], 0, None, "ok"
            budget = [0]
            for n, prompt in enumerate(prompts):
                try:
                    text, model = _ask_model(CONSOLIDATE_SYSTEM, prompt)
                except RuntimeError as exc:
                    if n:
                        break  # keep what the earlier passes applied
                    state.update(needs_chat=True, due_reason=reason)
                    _write_state(state)
                    line = "no model answered (%s); the digest will ask once for /agent-spec-learn consolidate" \
                        % str(exc)[:120]
                    if log:
                        _log_automation("learn-consolidate", "skipped", line, started, session)
                    return line
                actions = _parse_actions(text)
                if actions is None:
                    continue
                answered += 1
                run = apply_actions(actions, model, mark_staged=not backlog, retire_budget=budget)
                for i, k in enumerate(("applied", "proposed", "rejected")):
                    totals[i] += len(run[k])
                if backlog and _effective_active() <= FACT_CAP:
                    break
            if not answered:
                line, status = "%s answered without a JSON actions object; nothing changed" % model, "failed"
            else:
                line = "%s: applied %d, proposed %d, rejected %d" % ((model,) + tuple(totals))
                if backlog:
                    line += " (backlog: %d of %d pass(es), %d active facts not awaiting retirement, cap %d)" % (
                        answered, len(prompts), _effective_active(), FACT_CAP)
        if status == "ok":
            state.update(sessions_since=0, last_run_at=_now(), needs_chat=False, flag_shown=False, due_reason=None)
            _write_state(state)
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
    if fact is None and os.path.isfile(retired):  # LL-021: a retirement is undone by bringing the fact back
        os.makedirs(FACTS, exist_ok=True)
        os.replace(retired, os.path.join(FACTS, new_id + ".md"))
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
        if _effective_active() > FACT_CAP:  # the in-chat path drains a backlog the same way the job does
            batches = backlog_prompts(cands)
            n = min(max(1, args.batch), len(batches)) if batches else 0
            if batches:
                print(CONSOLIDATE_SYSTEM + "\n\n" + batches[n - 1] + "\n\n(Backlog batch %d of %d. After --apply, "
                      "run --prompt --batch %d for the next one, until the count is under the cap.)"
                      % (n, len(batches), n + 1 if n < len(batches) else 1))
                return 0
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
        backlog = _effective_active() > FACT_CAP  # its prompt showed no staged rows
        run = apply_actions(actions, "in-chat", mark_staged=not backlog)
        state = _read_state()
        state.update(sessions_since=0, last_run_at=_now(), needs_chat=False, flag_shown=False, due_reason=None)
        _write_state(state)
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


def main():
    parser = argparse.ArgumentParser(description="agent-spec project memory")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("add", aliases=["remember"])
    p.add_argument("--type", required=True, choices=TYPES)
    p.add_argument("--subject", required=True)
    p.add_argument("--source", default=None, help="file:line, a commit, or a URL")
    p.add_argument("--confidence", default=None, help="HIGH|MEDIUM|LOW (optional)")
    p.add_argument("--expires", default=None, help="YYYY-MM-DD; non-active after this date (optional)")
    p.add_argument("--provenance", default=None, help="session/run id or file this came from (optional)")
    p.add_argument("--addresses", default=None,
                   help="comma-separated review finding categories this fact should prevent (optional)")
    p.add_argument("--supersedes", default=None,
                   help="id(s) this replaces, comma-separated to consolidate; each is kept as superseded, version bumps")
    p.add_argument("text", nargs="+")
    p.set_defaults(func=cmd_add)

    p = sub.add_parser("promote", help="record the newest snapshot section's bullets as facts; "
                       "no arguments lists them, so no fact text goes through shell quoting")
    p.add_argument("--pick", default=None, help="bullet numbers, comma-separated")
    p.add_argument("--all", action="store_true", help="every bullet of the newest section")
    p.add_argument("--type", default="reference", choices=TYPES)
    p.add_argument("--expires-days", type=int, default=None,
                   help="days until the facts expire; default by type (90 reference, 120 decision/gotcha, "
                        "none for constraint); 0 = never")
    p.set_defaults(func=cmd_promote)

    p = sub.add_parser("handoff", help="insert .agent-spec/HANDOFF.md into SESSION-SNAPSHOT.md above the "
                       "archive index, promote its bullets, rotate; the snapshot is never read by the agent")
    p.add_argument("file", nargs="?", default=None, help="section file (default .agent-spec/HANDOFF.md)")
    p.add_argument("--promote", default="none", help="all | none | bullet numbers like 1,3")
    p.add_argument("--type", default="reference", choices=TYPES)
    p.add_argument("--expires-days", type=int, default=None, help="as for promote")
    p.add_argument("--conversation", default=None,
                   help="chat id to stamp (default: $AGENT_SPEC_CONVERSATION_ID, else the newest event's "
                        "chat if under 15 minutes old)")
    p.set_defaults(func=cmd_handoff)

    p = sub.add_parser("propose", help="queue a fact for approval in the dashboard (PI-009)")
    p.add_argument("--type", required=True, choices=TYPES)
    p.add_argument("--subject", required=True)
    p.add_argument("--source", default=None)
    p.add_argument("--addresses", default=None)
    p.add_argument("--evidence", default=None, help="why: review ids, span ids, a measurement")
    p.add_argument("text", nargs="+")
    p.set_defaults(func=cmd_propose)

    p = sub.add_parser("list")
    p.add_argument("--type", choices=TYPES)
    p.add_argument("--limit", type=int, default=40)
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("search", help="rank facts for a keyword or a free-text question")
    p.add_argument("keyword")
    p.add_argument("--limit", type=int, default=8)
    p.set_defaults(func=cmd_search)

    p = sub.add_parser("show")
    p.add_argument("id")
    p.set_defaults(func=cmd_show)

    p = sub.add_parser("lint", help="flag duplicate keys, near-identical bodies, opposing constraints")
    p.add_argument("--format", action="store_true",
                   help="list facts outside the crux format instead (rule line, Why, How to apply)")
    p.set_defaults(func=cmd_lint)

    p = sub.add_parser("index", help="write memory/INDEX.md, one line per fact")
    p.add_argument("--check", action="store_true", help="exit 1 if INDEX.md is stale")
    p.set_defaults(func=cmd_index)

    p = sub.add_parser("merge-team", help="import shared team facts into .agent-spec/team-facts/")
    p.add_argument("source", help="directory holding fact files (or a facts/ subdirectory)")
    p.set_defaults(func=cmd_merge_team)

    sub.add_parser("digest").set_defaults(func=cmd_digest)
    sub.add_parser("snapshots").set_defaults(func=cmd_snapshots)

    p = sub.add_parser("forget", help="retire one fact by id (moved to memory/forgotten/)")
    p.add_argument("id")
    p.set_defaults(func=cmd_forget)

    p = sub.add_parser("restore", help="bring an archived, forgotten or superseded fact back")
    p.add_argument("id")
    p.set_defaults(func=cmd_restore)
    p = sub.add_parser("extend", help="set expires to today + N days (0: never expires)")
    p.add_argument("id")
    p.add_argument("--days", type=int, default=90)
    p.set_defaults(func=cmd_extend)

    p = sub.add_parser("prune", help="move non-constraint facts older than N days to memory/archived/")
    p.add_argument("--older-than", type=int, default=90, help="days")
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(func=cmd_prune)

    p = sub.add_parser("archive-retired", help="move expired, deprecated and superseded (> %d days) facts "
                       "to memory/archived/" % SUPERSEDED_GRACE_DAYS)
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(func=cmd_archive_retired)

    p = sub.add_parser("consolidate-snapshots", help="roll old snapshots-through-*.md files into one per month")
    p.add_argument("--keep-recent", type=int, default=3)
    p.add_argument("--older-than-days", type=int, default=14)
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(func=cmd_consolidate_snapshots)

    p = sub.add_parser("retain-snapshots", help="distil month archives older than --older-than-days into "
                       "LEARNINGS.md, stage the strongest bullets for P2, remove the month files")
    p.add_argument("--older-than-days", type=int, default=RETAIN_DAYS)
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--no-stage", action="store_true", help="keep the bullets in LEARNINGS.md only")
    p.set_defaults(func=cmd_retain_snapshots)

    p = sub.add_parser("rule-apply", help="apply an approved rule proposal (the dashboard's Proposals calls this)")
    p.add_argument("id")
    p.set_defaults(func=cmd_rule_apply)
    p = sub.add_parser("rule-remove", help="remove a learned rule and restore the facts it retired")
    p.add_argument("id")
    p.set_defaults(func=cmd_rule_remove)

    p = sub.add_parser("reinforce", help="count measured hits per fact; reward used facts, decay unused ones")
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(func=cmd_reinforce)

    sub.add_parser("links", help="rebuild memory/links.json: facts and snapshot sections -> repository files"
                   ).set_defaults(func=cmd_links)

    p = sub.add_parser("consolidate", help="memory consolidation (LL-006): candidates, due state, "
                       "model run, in-chat apply, undo")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--json", action="store_true", help="deterministic candidates as JSON")
    g.add_argument("--due", action="store_true", help="whether a run is due, and why")
    g.add_argument("--prompt", action="store_true", help="print the model prompt (in-chat path)")
    g.add_argument("--apply", metavar="FILE", help="validate and apply a {\"actions\": [...]} file")
    g.add_argument("--undo", metavar="FACT_ID", help="restore the facts a consolidated fact replaced")
    g.add_argument("--dismiss", action="store_true", help="reset the counters without running")
    g.add_argument("--tick", action="store_true", help="count one session, then run if due (sessionEnd)")
    g.add_argument("--run", action="store_true", help="run now if due (or with --force)")
    p.add_argument("--force", action="store_true")
    p.add_argument("--batch", type=int, default=1, help="with --prompt over the cap: which backlog batch (1-based)")
    p.add_argument("--log", action="store_true", help="append one row to metrics/automation.jsonl")
    p.add_argument("--session", default=None)
    p.set_defaults(func=cmd_consolidate)

    p = sub.add_parser("hygiene", help="sessionEnd upkeep: archive-retired + consolidate-snapshots")
    p.add_argument("--log", action="store_true", help="append one row to metrics/automation.jsonl")
    p.add_argument("--session", default=None)
    p.set_defaults(func=cmd_hygiene)

    p = sub.add_parser("rotate")
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=cmd_rotate)

    args = parser.parse_args()
    sys.exit(args.func(args))


if __name__ == "__main__":
    main()
