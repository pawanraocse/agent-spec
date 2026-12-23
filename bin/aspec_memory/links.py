"""Memory-to-code links, the digest, team merge, and forget/restore/extend/prune.

Split from bin/agent-spec-memory.py (H-083); the command line is unchanged."""
import json
import os
import re
import sys
from datetime import datetime, timedelta

from .common import (
    ARCHIVE,
    CONV_MARK,
    DIGEST_BYTES,
    FACTS,
    ROOT,
    SNAPSHOT,
    SPEC,
    SUPERSEDED_GRACE_DAYS,
    TEAM_DIGEST_BYTES,
    TEAM_DIR,
    TEAM_FACT_CAP,
    TEAM_SYNCED,
    _today,
    _write_atomic,
    fact_status,
    is_active,
    lint_facts,
    load_facts,
    load_team_facts,
    set_field,
    team_not_overridden,
    team_source_files,
    valid_team_fact,
)
from .store import (
    _git,
    _print_findings,
    rank_for_digest,
    rule_line,
    set_status,
    working_paths,
    working_set,
    write_index,
)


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
    from .snapshots import _heading_name, _sections, _summary_line  # deferred: snapshots imports this module
    from .reinforce import chat_files  # deferred: reinforce imports this module
    from .curate import iter_arch_briefs  # deferred: curate imports this module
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
    for brief in iter_arch_briefs():
        paths = resolve_paths(" ".join(brief["files"]) + "\n" + brief["body"])
        edges = [["mentions", p] for p in paths]
        edges += [["module", m] for m in brief["modules"]]
        edges += [["fact", fid] for fid in brief["facts"]]
        items.append({"kind": "arch", "id": brief["slug"], "title": brief["topic"] or brief["slug"],
                      "where": os.path.relpath(brief["path"], ROOT), "edges": edges})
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
    arch_dir = os.path.join(SPEC, "arch")
    if os.path.isdir(arch_dir):
        newest = max([newest, os.path.getmtime(arch_dir)] +
                     [e.stat().st_mtime for e in os.scandir(arch_dir) if e.name.endswith(".md")])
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
    arches = [i for i in data["items"] if i["kind"] == "arch"]
    extra = (", %d arch brief(s)" % len(arches)) if arches else ""
    print("links: %d facts (%d linked to files), %d snapshot sections (%d linked)%s, %d edges -> %s"
          % (len(facts), sum(1 for i in facts if any(e[0] in ("mentions", "source") for e in i["edges"])),
             len(secs), sum(1 for i in secs if i["edges"]), extra,
             sum(len(i["edges"]) for i in data["items"]), os.path.relpath(LINKS, ROOT)))
    return 0


def _digest_line(kind, f):
    """'- [kind] subject: rule'. A long subject cut from the body's own first words is not said twice."""
    subject, body = f.get("subject", ""), f["body"].strip()
    if len(subject) >= 20 and body.lower().startswith(subject.lower()) and not re.match(r"\w", body[len(subject):]):
        body = body[len(subject):].lstrip(" .:;,—") or body
    return "- [%s] %s: %s" % (kind, subject, rule_line(body))


def cmd_digest(args):
    """The bounded block the SessionStart hook prints.

    Facts that mention the files and branch in play first, then constraints (the facts that
    make a session's work wrong if it does not know them), then the rest by recency, until
    the byte cap.
    """
    from .reinforce import _load_stats  # deferred: reinforce imports this module
    from .consolidate import consolidation_digest_line  # deferred: consolidate imports this module
    # Non-active facts (superseded, deprecated, expired, past `expires`) are never injected.
    # team_not_overridden still sees the full local list: a retired local fact keeps
    # shadowing a team fact on the same (type, subject), as before.
    all_local = load_facts()
    facts = [f for f in all_local if is_active(f)]
    org = [f for f in team_not_overridden(all_local, load_team_facts())
           if f.get("type") == "constraint" and is_active(f)]
    lines, org_used = [], 0
    for f in org:
        line = _digest_line("org", f)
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
        line = _digest_line(f.get("type", "?"), f)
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
    from .consolidate import keep_restored  # deferred: consolidate imports this module
    keep_restored(args.id)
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
    from .consolidate import keep_restored  # deferred: consolidate imports this module
    keep_restored(args.id)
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
