"""Crux format, lint and index, propose/add/list/search/show, and digest ranking.

Split from bin/agent-spec-memory.py (H-083); the command line is unchanged."""
import hashlib
import json
import math
import os
import re
import subprocess
import sys
import time
from datetime import datetime

from .common import (
    AUTOSTART_MARK,
    AUTO_CONSOLIDATE_AT,
    BACKLOG_COOLDOWN_H,
    CONFIDENCES,
    ENTRY,
    FACTS,
    FACT_CAP,
    INDEX,
    INDEX_LINE_MAX,
    ROOT,
    SPEC,
    STATUSES,
    TYPES,
    _NO_AUTOSTART,
    _automation_enabled,
    _now,
    _status_tag,
    _today,
    fact_id,
    is_active,
    lint_facts,
    load_facts,
    load_team_facts,
    parse_fact,
    valid_date,
)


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
    # Sentence or clause end (H-066, the same rule as the digest's _clip_text), else a word end.
    end = max(cut.rfind(sep) + (1 if sep[0] in ".;:" else 0) for sep in (". ", "; ", ": ", " — "))
    if end >= 60:
        cut = cut[:end]
    elif first[RULE_CHARS - 1] != " " and " " in cut:
        cut = cut[:cut.rfind(" ")]
    return cut.rstrip(" ,;:—-") + "…"


# A sentence that states a rule: a modal or a "never / only", "X, not Y", or an imperative opening.
_RULE_WORD = re.compile(r"(?i)\b(?:never|must|should|always|only|do not|don't|cannot|can't|avoid|instead of|"
                        r"rather than)\b|, not\b")
_IMPERATIVE = re.compile(r"^(?:Use|Keep|Run|Call|Prefer|Put|Write|Check|Pass|Ask|Avoid|Insert|Rank|Query|"
                         r"Treat|Leave|Make|Give|Quote|Skip|Don't|Do not|Never|Only|Always)\b")
_CONNECTIVE = re.compile(r"^(?:So|Because|Since|Which|Then|That|Thus|Hence|Otherwise|This|It|Here|Also|And|But)\b")
# Text that limits where a rule holds. A rule after such an opening stays where it is.
_CONDITION = re.compile(r"(?i)^(?:when|whenever|if|unless|while|before|after|once|until|only|in|on|for|"
                        r"with|without|during|outside|inside|under|within|on top of|as long as)\b")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z`*\"(\[])")
_CLAUSE_END = re.compile(r"(?:;|:| —)\s+")


def _units(paragraph):
    """Sentences of a paragraph, and the clauses (split at `;`, `:` or ` —`) of any sentence over
    RULE_CHARS, in order."""
    out = []
    for sent in _SENTENCE_END.split(paragraph.strip()):
        if len(sent) <= RULE_CHARS:
            out.append(sent)
        else:
            out += [c for c in _CLAUSE_END.split(sent) if c.strip()]
    return [u.strip() for u in out if u.strip()]


def _as_sentence(text):
    """Trailing separators trimmed and a full stop added; the case is never changed, since a fact
    often opens with a file or a command (`npm`, `traces.py`)."""
    text = text.strip().rstrip(" ,;:—-")
    return text if text.endswith((".", "!", "?", "`", ")")) else text + "."


def _states_rule(unit):
    if unit.count("(") != unit.count(")") or unit.count("`") % 2:
        return False  # a cut through a parenthesis or a code span is not a sentence
    return bool(_RULE_WORD.search(unit) or _IMPERATIVE.match(unit))


def crux_reshape(body):
    """`body` with its rule first, by moving text and never rewording it (no model).

    A body whose first line fits RULE_CHARS is left alone. Otherwise the rule is the first
    sentence or clause that fits and states one (*must, never, only, X not Y*, or an imperative
    opening): the opening one when it does, else the first later one that does not start with a
    connective (*So, Because…*). It becomes line 1, the rest of the paragraph follows under
    **Why:**, and later paragraphs are kept as they are. No such sentence: the body is returned
    unchanged, and rule_line() cuts it as before. Found 2026-12-25: rule_line() kept the first
    sentence, most facts open with background, and 20 of 68 injected lines lost a negation."""
    body = (body or "").strip()
    first, _, later = body.partition("\n")
    if len(first.strip()) <= RULE_CHARS:
        return body
    units = [u for u in _units(first) if len(_as_sentence(u)) <= RULE_CHARS and len(u) >= 30]
    if not units:
        return body
    opening = _units(first)[0]
    if units[0] == opening and _states_rule(opening):
        pick = opening
    else:
        pick = next((u for u in units if _states_rule(u) and not _CONNECTIVE.match(u)), None)
    if pick is None:
        return body
    at = first.find(pick)
    if _CONDITION.match(first[:at].strip()):
        return body  # "When X: never Y" moved to "Never Y" would drop the condition the rule holds under
    rest = (first[:at] + " " + first[at + len(pick):]).strip()
    rest = re.sub(r"\s+([.,;:])", r"\1", re.sub(r"\s{2,}", " ", rest)).strip(" ,;:—-")
    out = _as_sentence(pick)
    if rest:
        out += "\n\n**Why:** " + _as_sentence(rest)
    if later.strip():
        out += "\n\n" + later.strip()
    return out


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
    from .links import _retired_ids  # deferred: links imports this module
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


def cmd_reshape(args):
    """Put the rule first in existing facts (crux_reshape), once; `--apply` writes, else a dry run."""
    changed = 0
    for f in load_facts():
        if not is_active(f) or not f.get("path"):
            continue
        new = crux_reshape(f.get("body") or "")
        if new == (f.get("body") or "").strip():
            continue
        changed += 1
        print("%s\n  was: %s\n  now: %s" % (f.get("id"), rule_line(f.get("body")), rule_line(new)))
        if args.apply:
            with open(f["path"], encoding="utf-8") as fh:
                raw = fh.read()
            head, mark, _ = raw.partition("\n---\n")
            if not mark:
                continue
            tmp = f["path"] + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                fh.write(head + mark + new + "\n")
            os.replace(tmp, f["path"])
    print("%d fact(s) %s" % (changed, "reshaped" if args.apply else "would be reshaped (--apply writes)"))
    if args.apply and changed:
        write_index()
    return 0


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
    shaped = crux_reshape(text)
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
        if f["body"].strip().lower() in (text.lower(), shaped.lower()) and f.get("id") not in replaced:
            print("Already recorded as %s — not duplicated." % f.get("id"))
            return 0
    old = olds[0] if olds else None
    text = shaped  # the rule first, so the digest line keeps it (and its negation)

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
    if active >= AUTO_CONSOLIDATE_AT:
        print("! %d active facts, cap is %d. Consolidate (add --supersedes id1,id2,...) or forget "
              "some: the digest shows only what fits its byte cap, ranked by the files in play, "
              "then constraints, then age." % (active, FACT_CAP))
    if autostart_consolidation():
        print("! %d or more active facts: started a background consolidation run" % AUTO_CONSOLIDATE_AT)
    return 0


def autostart_consolidation():
    """LL-021: at AUTO_CONSOLIDATE_AT active facts, start one detached `consolidate --run --log`.
    At most one start per BACKLOG_COOLDOWN_H (a mark file), never from inside a run or while the last
    run's cooldown lasts, and off with
    AGENT_SPEC_AUTO_CONSOLIDATE=0 or the dashboard's learn-consolidate switch. True when started."""
    from .consolidate import _read_state, active_count, in_cooldown  # deferred: consolidate imports this module
    if _NO_AUTOSTART or os.environ.get("AGENT_SPEC_AUTO_CONSOLIDATE") == "0" \
            or not _automation_enabled("learn-consolidate") or active_count() < AUTO_CONSOLIDATE_AT \
            or in_cooldown(_read_state(), backlog=True):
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
        subprocess.Popen([sys.executable, ENTRY, "consolidate", "--run", "--log"],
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
    if active >= AUTO_CONSOLIDATE_AT:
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
    from .links import ARCHIVED  # deferred: links imports this module
    from .snapshots import _thread_module, search_sections
    if not isinstance(args.keyword, str):  # the digest says `search <words>`, and agents leave the quotes out
        args.keyword = " ".join(args.keyword)
    facts = load_facts()
    have = {f.get("id") for f in facts}
    if os.path.isdir(ARCHIVED):  # out of the digest, still findable: `restore <id>` brings one back
        for name in sorted(os.listdir(ARCHIVED)):
            f = parse_fact(os.path.join(ARCHIVED, name)) if name.endswith(".md") else None
            if f and f.get("id") not in have:
                facts.append(dict(f, status="archived"))
    hits = search_facts(args.keyword, facts)
    print("=== '%s' — %d facts ===" % (args.keyword, len(hits)))
    for f in hits[: args.limit]:
        print("  %s  [%s]  %s%s" % (f.get("id"), f.get("type"), f.get("subject"), _status_tag(f)))
        print("      %s" % f["body"].replace("\n", " ")[:200])
    if not hits:
        print("  (none)")
    mod = _thread_module()
    chats = mod.search(ROOT, args.keyword, 3) if mod and hasattr(mod, "search") else []
    if chats:
        print("=== earlier chats (agent-spec-thread.py show --id <chat> --all) ===")
        for t, label, line in chats:
            print("  %s  %s  %s\n      %s: %s" % (str(t.get("updated"))[:10], mod._label(t), t.get("status"),
                                                 label, line[:200]))
    sections = search_sections(args.keyword)
    if sections:
        print("=== snapshot sections ===")
        for head, path, summary in sections:
            print("  %s  (%s)%s" % (head, path, "\n      " + summary[:200] if summary else ""))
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
