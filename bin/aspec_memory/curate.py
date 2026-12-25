"""Curation health checks and hub-and-spoke architecture briefs (.agent-spec/ARCHITECT-CONTEXT.md + arch/*.md).

Thin deterministic plumbing only; synthesis belongs to `/agent-spec-learn health`."""
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime

from .common import (
    ARCHIVE,
    AUTO_CONSOLIDATE_AT,
    FACT_CAP,
    INDEX,
    ROOT,
    SNAPSHOT,
    SNAPSHOT_BYTES,
    SPEC,
    STAGED,
    is_active,
    load_facts,
    valid_date,
)
from .consolidate import RETIRE_PROPOSED, _pending_retires, consolidation_candidates, consolidation_due
from .links import LINKS, _repo_files, _sources_mtime, load_links
from .reinforce import PROPOSED_RULES, _digest_line, _rule_check, observed_sessions
from .snapshots import HANDOFF, HANDOFF_SALVAGE_S, LEARNED_LINE_RE, LEARNINGS, MONTH_RE, THROUGH_RE
from .store import PROPOSED, index_text, rule_line

ARCH_MASTER = os.path.join(SPEC, "ARCHITECT-CONTEXT.md")
ARCH_DIR = os.path.join(SPEC, "arch")
ARCH_MAX_BYTES = 3072

SKILL_PROPOSALS = os.path.join(SPEC, "skill-proposals")
PROPOSAL_DIRS = {
    "fact": (PROPOSED, ".json"),
    "retire": (RETIRE_PROPOSED, ".json"),
    "rule": (PROPOSED_RULES, ".json"),
    "skill": (SKILL_PROPOSALS, ".md"),
}

ARCH_MASTER_STUB = """# Architect Context

> AI-maintained master brief (keep <= 3 KB). Structure & commands live in `.agent-spec/PROJECT-INDEX.md`;
> hard project rules live in `.agent-spec/CONSTITUTION.md`. Active facts always win on conflict.
> Curate with `/agent-spec-learn health`.

## Cross-cutting invariants
- (Run `/agent-spec-learn health` to synthesize cross-cutting invariants from memory facts and snapshots.)

## Feature & task briefs (`.agent-spec/arch/`)
| Brief | Scope / modules | When to read |
|---|---|---|
| (none yet) | — | Add small `<= 3 KB` files under `.agent-spec/arch/<slug>.md` |
"""


def _parse_list_value(val):
    val = val.strip()
    if val.startswith("[") and val.endswith("]"):
        inner = val[1:-1].strip()
        if not inner:
            return []
        return [item.strip().strip("\"'") for item in inner.split(",") if item.strip()]
    if not val:
        return []
    return [val.strip("\"'")]


def parse_arch_brief(path):
    """Parse YAML frontmatter + body from `.agent-spec/arch/<slug>.md`."""
    try:
        with open(path, encoding="utf-8") as fh:
            raw = fh.read()
    except OSError:
        return None
    meta = {"topic": "", "updated": "", "files": [], "modules": [], "facts": []}
    body = raw
    m = re.match(r"---\r?\n(.*?)\r?\n---\r?\n?(.*)", raw, re.S)
    if m:
        body = m.group(2)
        cur_key = None
        for line in m.group(1).splitlines():
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            item_m = re.match(r"^\s+-\s+(.*)$", line)
            if item_m and cur_key in ("files", "modules", "facts"):
                val = item_m.group(1).strip().strip("\"'")
                if val:
                    meta[cur_key].append(val)
                continue
            if ":" in line and not line[0].isspace():
                k, v = line.split(":", 1)
                cur_key = k.strip()
                if cur_key in ("files", "modules", "facts"):
                    meta[cur_key] = _parse_list_value(v)
                elif cur_key in ("topic", "updated"):
                    meta[cur_key] = v.strip().strip("\"'")
    return {
        "slug": os.path.splitext(os.path.basename(path))[0],
        "path": path,
        "has_frontmatter": bool(m),
        "topic": meta["topic"],
        "updated": meta["updated"],
        "files": meta["files"],
        "modules": meta["modules"],
        "facts": meta["facts"],
        "body": body.strip(),
        "bytes": len(raw.encode("utf-8")),
    }


def iter_arch_briefs():
    if not os.path.isdir(ARCH_DIR):
        return []
    out = []
    for name in sorted(os.listdir(ARCH_DIR)):
        if name.endswith(".md"):
            brief = parse_arch_brief(os.path.join(ARCH_DIR, name))
            if brief:
                out.append(brief)
    return out


def _count_files(directory, ext):
    if not os.path.isdir(directory):
        return 0
    return sum(1 for n in os.listdir(directory)
               if n.endswith(ext) and os.path.isfile(os.path.join(directory, n)))


def _staged_counts():
    actionable, waiting_repeat = 0, 0
    if not os.path.isfile(STAGED):
        return {"actionable": 0, "waiting_repeat": 0, "total_pending": 0}
    try:
        with open(STAGED, encoding="utf-8") as fh:
            for line in fh:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(row, dict) or row.get("status") != "pending" or not row.get("candidate"):
                    continue
                if row.get("key") and int(row.get("count") or 1) < 2:
                    waiting_repeat += 1
                else:
                    actionable += 1
    except OSError:
        pass
    return {
        "actionable": actionable,
        "waiting_repeat": waiting_repeat,
        "total_pending": actionable + waiting_repeat,
    }


def _handoff_status():
    if not os.path.isfile(HANDOFF):
        return {"exists": False, "age_s": None, "salvageable": False}
    try:
        age_s = round(max(0.0, time.time() - os.path.getmtime(HANDOFF)), 1)
    except OSError:
        age_s = None
    return {
        "exists": True,
        "age_s": age_s,
        "salvageable": age_s is not None and age_s >= HANDOFF_SALVAGE_S,
    }


def _snapshot_status():
    live_bytes = os.path.getsize(SNAPSHOT) if os.path.isfile(SNAPSHOT) else 0
    month_files = 0
    snapshot_files = 0
    if os.path.isdir(ARCHIVE):
        names = os.listdir(ARCHIVE)
        month_files = sum(1 for n in names if MONTH_RE.match(n))
        snapshot_files = sum(1 for n in names if THROUGH_RE.match(n))
    learnings_bullets = 0
    if os.path.isfile(LEARNINGS):
        try:
            with open(LEARNINGS, encoding="utf-8") as fh:
                learnings_bullets = sum(1 for line in fh if LEARNED_LINE_RE.match(line))
        except OSError:
            pass
    return {
        "live_bytes": live_bytes,
        "rotate_at": SNAPSHOT_BYTES,
        "rotate_due": live_bytes > SNAPSHOT_BYTES,
        "archive_month_files": month_files,
        "archive_snapshot_files": snapshot_files,
        "learnings_bullets": learnings_bullets,
    }


def _rule_ready_singletons(facts, active_by_id):
    obs = observed_sessions(facts)
    ready = []
    for f in facts:
        fid = f.get("id")
        if not fid or fid not in active_by_id:
            continue
        preview = rule_line(f.get("body"))
        if _rule_check([fid], preview, active_by_id) is None:
            ready.append({
                "id": fid,
                "type": f.get("type", ""),
                "subject": f.get("subject", ""),
                "sessions": obs.get(fid, 0),
                "rule_bytes": len(preview.encode("utf-8")),
                "digest_bytes": len(_digest_line(f).encode("utf-8")) + 1,
                "preview": preview,
            })
    return ready


def _master_referenced_slugs():
    if not os.path.isfile(ARCH_MASTER):
        return set()
    try:
        with open(ARCH_MASTER, encoding="utf-8") as fh:
            text = fh.read()
    except OSError:
        return set()
    return set(re.findall(r"arch/([A-Za-z0-9_.-]+)\.md", text))


def _repo_path_exists(rel, repo_files):
    if rel in repo_files:
        return True
    return os.path.exists(os.path.join(ROOT, rel))


def _file_mtime_date(rel):
    try:
        ts = os.path.getmtime(os.path.join(ROOT, rel))
        return datetime.fromtimestamp(ts).strftime("%Y-%m-%d")
    except OSError:
        return ""


CONSTITUTION = os.path.join(SPEC, "CONSTITUTION.md")
_BACKTICK = re.compile(r"`([^`\n]+)`")
_PATHLIKE = re.compile(r"^(?:\./)?[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*/?$")
_FILE_EXT = re.compile(r"\.(?:py|sh|ps1|md|mdc|json|jsonl|toml|ya?ml|ts|tsx|js|sql|txt|cfg|ini)$")


def doc_missing_paths(path, repo_files=None):
    """Backticked repository paths in one onboarding document that no longer exist.

    A token counts as a path when it has a `/` or a file extension, and no spaces, globs or
    placeholders. A bare file name passes when any repository file has that name. Runtime paths
    under `.agent-spec/` are skipped: they are made on use and may not exist yet. Found 2026-12-25:
    CONSTITUTION.md cited three files that were gone and nothing checked it."""
    try:
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
    except OSError:
        return []
    if repo_files is None:
        repo_files, _ = _repo_files()
    bases = {os.path.basename(p) for p in repo_files}
    missing = []
    for token in _BACKTICK.findall(text):
        rel = re.sub(r":\d[\d,-]*$", "", token.strip())
        if not _PATHLIKE.match(rel) or rel.startswith((".agent-spec/", "~", "/")) or rel in missing:
            continue
        rel = rel[2:] if rel.startswith("./") else rel
        if "/" not in rel.rstrip("/"):
            if not _FILE_EXT.search(rel) or rel in bases or os.path.exists(os.path.join(ROOT, rel)):
                continue
        elif _repo_path_exists(rel.rstrip("/"), repo_files) or any(p.startswith(rel.rstrip("/") + "/") for p in repo_files):
            continue
        missing.append(rel)
    return missing


def _arch_check_data(facts=None, links_data=None):
    all_facts = load_facts() if facts is None else facts
    active_by_id = {f["id"]: f for f in all_facts if is_active(f) and f.get("id")}
    master_exists = os.path.isfile(ARCH_MASTER)
    master_bytes = os.path.getsize(ARCH_MASTER) if master_exists else 0
    master_refs = _master_referenced_slugs()
    repo_files, _ = _repo_files()

    fact_files = {}
    if links_data is None and os.path.isfile(LINKS):
        links_data = load_links()
    if isinstance(links_data, dict):
        for item in links_data.get("items") or []:
            if isinstance(item, dict) and item.get("kind") == "fact":
                fact_files[item.get("id")] = {
                    e[1] for e in item.get("edges") or []
                    if isinstance(e, list) and len(e) >= 2 and e[0] in ("mentions", "source")
                }

    briefs = []
    errors = []
    if not master_exists:
        errors.append("%s missing — run `agent-spec-memory.py arch-init`" % os.path.relpath(ARCH_MASTER, ROOT))
    elif master_bytes > ARCH_MAX_BYTES:
        errors.append("ARCHITECT-CONTEXT.md is %d B (limit %d B)" % (master_bytes, ARCH_MAX_BYTES))
    missing_master_links = sorted(
        slug for slug in master_refs
        if not os.path.isfile(os.path.join(ARCH_DIR, slug + ".md"))
    )
    if missing_master_links:
        errors.append("ARCHITECT-CONTEXT.md links missing brief(s): %s"
                      % ", ".join("arch/%s.md" % s for s in missing_master_links))

    stale_paths = {}
    for doc in (ARCH_MASTER, CONSTITUTION):
        gone = doc_missing_paths(doc, repo_files) if os.path.isfile(doc) else []
        if gone:
            stale_paths[os.path.basename(doc)] = gone
            errors.append("%s names path(s) that no longer exist: %s"
                          % (os.path.basename(doc), ", ".join(gone[:10]) + (" and %d more" % (len(gone) - 10)
                                                                             if len(gone) > 10 else "")))

    for brief in iter_arch_briefs():
        rel_path = os.path.relpath(brief["path"], ROOT)
        issues = []
        if brief["bytes"] > ARCH_MAX_BYTES:
            issues.append("over %d B (%d B)" % (ARCH_MAX_BYTES, brief["bytes"]))
        if not brief["has_frontmatter"]:
            issues.append("missing YAML frontmatter")
        if not brief["topic"]:
            issues.append("missing frontmatter 'topic'")
        if not valid_date(brief["updated"]):
            issues.append("missing or invalid 'updated' YYYY-MM-DD")
        if not brief["files"] and not brief["modules"]:
            issues.append("frontmatter needs at least one 'files' or 'modules' entry")

        missing_files = [p for p in brief["files"] if not _repo_path_exists(p, repo_files)]
        if missing_files:
            issues.append("missing repo file(s): %s" % ", ".join(missing_files))

        linked_in_master = brief["slug"] in master_refs
        if master_exists and not linked_in_master:
            issues.append("orphan brief (not linked in ARCHITECT-CONTEXT.md)")

        retired_facts = [fid for fid in brief["facts"] if fid not in active_by_id]
        if retired_facts:
            issues.append("references non-active fact(s) — facts win on conflict: %s" % ", ".join(retired_facts))

        stale = bool(retired_facts)
        if valid_date(brief["updated"]):
            for p in brief["files"]:
                if _file_mtime_date(p) > brief["updated"]:
                    stale = True
                    break
            if not stale and (brief["files"] or brief["modules"]):
                b_files = set(brief["files"])
                b_mods = tuple(m.rstrip("/") + "/" for m in brief["modules"])
                for fid, f in active_by_id.items():
                    if (f.get("created") or "") <= brief["updated"]:
                        continue
                    ff = fact_files.get(fid, set())
                    if (ff & b_files) or any(p.startswith(b_mods) for p in ff):
                        stale = True
                        break

        for msg in issues:
            errors.append("%s: %s" % (rel_path, msg))
        briefs.append({
            "slug": brief["slug"],
            "path": rel_path,
            "topic": brief["topic"],
            "updated": brief["updated"],
            "bytes": brief["bytes"],
            "over_cap": brief["bytes"] > ARCH_MAX_BYTES,
            "linked_in_master": linked_in_master,
            "missing_files": missing_files,
            "retired_facts": retired_facts,
            "stale": stale,
            "issues": issues,
        })

    return {
        "ok": not errors,
        "cap_bytes": ARCH_MAX_BYTES,
        "master_exists": master_exists,
        "master_bytes": master_bytes,
        "master_over_cap": master_bytes > ARCH_MAX_BYTES,
        "missing_master_links": missing_master_links,
        "stale_doc_paths": stale_paths,
        "briefs": briefs,
        "errors": errors,
    }


def arch_init():
    """Create master brief stub and arch/ directory if missing (safe for existing projects)."""
    os.makedirs(ARCH_DIR, exist_ok=True)
    created = False
    if not os.path.exists(ARCH_MASTER):
        with open(ARCH_MASTER, "w", encoding="utf-8") as fh:
            fh.write(ARCH_MASTER_STUB)
        created = True
    return {
        "master": os.path.relpath(ARCH_MASTER, ROOT),
        "arch_dir": os.path.relpath(ARCH_DIR, ROOT),
        "created_master": created,
    }


def gather_health():
    all_facts = load_facts()
    active_facts = [f for f in all_facts if is_active(f)]
    active_by_id = {f["id"]: f for f in active_facts if f.get("id")}
    cands = consolidation_candidates()
    due, due_reason = consolidation_due(cands=cands)
    proposals = {k: _count_files(d, ext) for k, (d, ext) in PROPOSAL_DIRS.items()}

    if os.path.isfile(INDEX):
        with open(INDEX, encoding="utf-8") as fh:
            current_idx = fh.read()
    else:
        current_idx = ""
    index_stale = current_idx != index_text(all_facts)
    try:
        links_stale = (not os.path.isfile(LINKS)) or (os.path.getmtime(LINKS) < _sources_mtime())
    except OSError:
        links_stale = True

    arch_data = _arch_check_data(facts=all_facts)
    return {
        "facts": {
            "active": cands["active"],
            "cap": FACT_CAP,
            "auto_consolidate_at": AUTO_CONSOLIDATE_AT,
            "over_cap": cands["active"] > FACT_CAP,
            "pending_retires": len(_pending_retires() & set(active_by_id)),
            "crux_count": len(cands["crux"]),
            "ineffective_ids": cands["ineffective"],
            "pair_count": len(cands["pairs"]),
            "cluster_count": len(cands["clusters"]),
        },
        "consolidation": {
            "due": due,
            "reason": due_reason,
        },
        "handoff": _handoff_status(),
        "snapshots": _snapshot_status(),
        "staged": _staged_counts(),
        "proposals": proposals,
        "indexes": {
            "index_stale": index_stale,
            "links_stale": links_stale,
        },
        "arch": arch_data,
        "rule_ready": _rule_ready_singletons(active_facts, active_by_id),
    }


def cmd_health(args):
    data = gather_health()
    if getattr(args, "json", False):
        print(json.dumps(data, indent=2))
        return 0
    f = data["facts"]
    c = data["consolidation"]
    h = data["handoff"]
    sn = data["snapshots"]
    st = data["staged"]
    pr = data["proposals"]
    ar = data["arch"]
    print("memory health:")
    print("  facts: %d active (cap %d, auto %d), %d crux, %d ineffective, %d pair(s), %d cluster(s)"
          % (f["active"], f["cap"], f["auto_consolidate_at"], f["crux_count"],
             len(f["ineffective_ids"]), f["pair_count"], f["cluster_count"]))
    print("  consolidation: %s" % ("DUE — " + c["reason"] if c["due"] else "not due"))
    if h["exists"]:
        print("  handoff: pending (age %.0fs, %s)"
              % (h["age_s"] or 0.0, "hygiene-salvageable with --promote none" if h["salvageable"] else "run `handoff` to promote"))
    else:
        print("  handoff: none")
    print("  snapshots: live %d/%d B%s, %d month + %d interim archive(s), %d LEARNINGS bullet(s)"
          % (sn["live_bytes"], sn["rotate_at"], " (rotate due)" if sn["rotate_due"] else "",
             sn["archive_month_files"], sn["archive_snapshot_files"], sn["learnings_bullets"]))
    print("  staged: %d actionable, %d waiting repeat (count<2)"
          % (st["actionable"], st["waiting_repeat"]))
    print("  proposals: fact=%d retire=%d rule=%d skill=%d"
          % (pr["fact"], pr["retire"], pr["rule"], pr["skill"]))
    print("  indexes: INDEX.md=%s, links.json=%s"
          % ("stale" if data["indexes"]["index_stale"] else "current",
             "stale" if data["indexes"]["links_stale"] else "current"))
    stale_briefs = [b["slug"] for b in ar["briefs"] if b["stale"] or b["issues"]]
    print("  arch: master=%s (%d B), %d brief(s)%s"
          % ("present" if ar["master_exists"] else "missing", ar["master_bytes"], len(ar["briefs"]),
             " (%d need attention: %s)" % (len(stale_briefs), ", ".join(stale_briefs)) if stale_briefs else ""))
    print("  rule_ready (singletons): %d" % len(data["rule_ready"]))
    for r in data["rule_ready"]:
        print("    - %s [%s] (%d sessions, %d/%d B): %s"
              % (r["id"], r["subject"], r["sessions"], r["rule_bytes"], r["digest_bytes"], r["preview"]))
    return 0


ONBOARDED = os.path.join(SPEC, ".onboarded.json")


def _git(*args):
    try:
        res = subprocess.run(["git", "-C", ROOT] + list(args), capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return ""
    return res.stdout.strip() if res.returncode == 0 else ""


def onboard_done():
    """Record the branch and commit the onboarding docs describe, then clear the installer's
    flag. The digest compares this stamp with HEAD to say when the docs lag the code."""
    stamp = {"branch": _git("symbolic-ref", "--short", "-q", "HEAD") or "(detached)",
             "head_sha": _git("rev-parse", "HEAD"), "at": datetime.now().isoformat(timespec="seconds")}
    os.makedirs(SPEC, exist_ok=True)
    with open(ONBOARDED, "w", encoding="utf-8") as fh:
        json.dump(stamp, fh)
    flag = os.path.join(SPEC, ".onboarding-needed")
    if os.path.exists(flag):
        os.remove(flag)
    return stamp


def cmd_onboard_done(args):
    stamp = onboard_done()
    print("onboarded at %s @ %s" % (stamp["branch"], (stamp["head_sha"] or "no git")[:7]))
    return 0


def cmd_arch_init(args):
    res = arch_init()
    print("%s %s and %s/" % ("created" if res["created_master"] else "verified", res["master"], res["arch_dir"]))
    return 0


def cmd_arch_check(args):
    data = _arch_check_data()
    if getattr(args, "json", False):
        print(json.dumps(data, indent=2))
        return 0 if data["ok"] else 1
    if not data["master_exists"]:
        print("arch-check: %s missing — run `agent-spec-memory.py arch-init`" % os.path.relpath(ARCH_MASTER, ROOT))
        return 1
    if data["ok"]:
        print("arch-check: ok (master %d B, %d brief(s), limit %d B each)"
              % (data["master_bytes"], len(data["briefs"]), data["cap_bytes"]))
        return 0
    for err in data["errors"]:
        print("arch-check: " + err, file=sys.stderr)
    return 1
