"""Retention for the harness's append-only files (H-041).

Every hook appends; nothing trimmed. A file over its size cap has its rows older than the
retention window moved to a dated archive next to it (`metrics/archive/<name>.<YYYY-MM>.jsonl`),
so the live file stays small and nothing is deleted. Directories of per-session files
(hook payloads, receipts) move whole files by age. `graph/stats-history.jsonl` keeps its
newest MAX_HISTORY lines.

The platform database is compacted here too (LL-012): request details past 7 days are dropped
(ingest.compact), graph_stats keeps its newest GRAPH_STATS_KEEP rows, float32 vectors are
rewritten as float16, the WAL is checkpointed, and VACUUM runs when more than VACUUM_FREE of the
pages are free. One footprint_history row per day records what the harness costs the project.

Derived rows follow on their own: ingest rebuilds traces and spans whole from events.jsonl
on every run, so rows archived here drop out of platform.db on the next ingest.

Config: `.agent-spec/retention.json` {"days": 90, "max_bytes": 5242880}. Allowed-code reason
(DEC-15): *plumbing* — byte and date arithmetic, no judgement.
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import time
from datetime import datetime, timedelta, timezone

from . import common

DEFAULTS = {"days": 90, "max_bytes": 5 * 1024 * 1024}
JSONL = ("metrics/events.jsonl", "metrics/automation.jsonl", "metrics/injections.jsonl",
         "metrics/daily.jsonl", "memory/consolidation-runs.jsonl")
DIRS = ("metrics/hook-payloads", "metrics/receipts", "metrics/context-checked")
# Markdown indexes that only grow: the oldest lines past the cap move to an archive file next to
# them (nothing is deleted). Review 2026-12-25 found these, consolidation-runs.jsonl and
# context-checked/ with no bound at all.
CAPPED_MD = {"memory/snapshots/ARCHIVE-INDEX.md": 300, "memory/snapshots/LEARNINGS.md": 400}
FTS_OPTIMIZE_DAYS = 7
HISTORY = "graph/stats-history.jsonl"
MAX_HISTORY = 5000
GRAPH_STATS_KEEP = 200  # ingest.GRAPH_STATS_KEEP loads the same number (a test checks they match)
VACUUM_FREE = 0.25


def config(project: str) -> dict:
    cfg = dict(DEFAULTS)
    try:
        with open(os.path.join(common.agent_spec_dir(project), "retention.json"), encoding="utf-8") as fh:
            data = json.load(fh)
        for key in DEFAULTS:
            if isinstance(data.get(key), int) and data[key] > 0:
                cfg[key] = data[key]
    except (OSError, ValueError, AttributeError):
        pass
    return cfg


def _row_time(row: dict):
    """A row's timestamp as aware UTC, from `ts` (ISO, with or without offset) or epoch ms."""
    ts = row.get("ts") or row.get("timestamp") or row.get("time")
    if isinstance(ts, (int, float)):
        return datetime.fromtimestamp(ts / 1000 if ts > 1e11 else ts, tz=timezone.utc)
    if not isinstance(ts, str) or not ts:
        return None
    text = ts.replace("Z", "+00:00")
    if len(text) >= 5 and text[-5] in "+-" and text[-3] != ":":  # +0530 -> +05:30
        text = text[:-2] + ":" + text[-2:]
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _archive_path(spec: str, rel: str, month: str) -> str:
    base = os.path.basename(rel)
    stem = base[:-len(".jsonl")] if base.endswith(".jsonl") else base
    return os.path.join(spec, os.path.dirname(rel), "archive", "%s.%s.jsonl" % (stem, month))


def _split_jsonl(path: str, cutoff: datetime):
    """(keep_lines, {month: old_lines}, bytes_read). Undated or unreadable lines are kept."""
    keep, old = [], {}
    with open(path, "rb") as fh:
        data = fh.read()
    end = data.rfind(b"\n") + 1  # a partial last line is still being written: leave it
    for line in data[:end].splitlines(keepends=True):
        try:
            row = json.loads(line)
            when = _row_time(row) if isinstance(row, dict) else None
        except ValueError:
            when = None
        if when is not None and when < cutoff:
            old.setdefault(when.strftime("%Y-%m"), []).append(line)
        else:
            keep.append(line)
    return keep, old, end


def _rewrite(path: str, lines: list, read_upto: int) -> None:
    """Replace `path` with `lines`, carrying over anything appended after `read_upto`."""
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(path)), prefix=".retain.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as out:
            out.writelines(lines)
            with open(path, "rb") as src:
                src.seek(read_upto)
                shutil.copyfileobj(src, out)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def plan(project: str) -> list:
    """What `apply` would do, without changing anything."""
    return _run(project, dry_run=True)


def apply(project: str) -> list:
    return _run(project, dry_run=False)


def _run(project: str, dry_run: bool) -> list:
    spec = common.agent_spec_dir(project)
    cfg = config(project)
    cutoff = datetime.now(timezone.utc) - timedelta(days=cfg["days"])
    actions = []
    for rel in JSONL:
        path = os.path.join(spec, rel)
        try:
            size = os.path.getsize(path)
        except OSError:
            continue
        if size <= cfg["max_bytes"]:
            continue
        keep, old, upto = _split_jsonl(path, cutoff)
        moved = sum(len(v) for v in old.values())
        if not moved:
            actions.append({"file": rel, "bytes": size, "archived_rows": 0,
                            "note": "over the cap, but every row is inside the %d-day window" % cfg["days"]})
            continue
        archives = sorted(os.path.relpath(_archive_path(spec, rel, m), spec) for m in old)
        if not dry_run:
            for month, lines in old.items():
                target = _archive_path(spec, rel, month)
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with open(target, "ab") as fh:
                    fh.writelines(lines)
            _rewrite(path, keep, upto)
        actions.append({"file": rel, "bytes": size, "archived_rows": moved, "kept_rows": len(keep),
                        "archives": archives})
    horizon = time.time() - cfg["days"] * 86400
    for rel in DIRS:
        folder = os.path.join(spec, rel)
        if not os.path.isdir(folder):
            continue
        stale = []
        for name in os.listdir(folder):
            p = os.path.join(folder, name)
            try:
                if os.path.isfile(p) and os.path.getmtime(p) < horizon:
                    stale.append(name)
            except OSError:
                continue
        if not stale:
            continue
        if not dry_run:
            for name in stale:
                p = os.path.join(folder, name)
                month = datetime.fromtimestamp(os.path.getmtime(p)).strftime("%Y-%m")
                target = os.path.join(folder, "archive", month)
                os.makedirs(target, exist_ok=True)
                os.replace(p, os.path.join(target, name))
        actions.append({"file": rel, "archived_files": len(stale)})
    for rel, cap in CAPPED_MD.items():
        moved = cap_markdown(os.path.join(spec, rel), cap, dry_run)
        if moved:
            actions.append({"file": rel, "archived_lines": moved, "kept_lines": cap})
    db_action = compact_db(project, dry_run)
    if db_action:
        actions.append(db_action)
    hist = os.path.join(spec, HISTORY)
    if os.path.isfile(hist):
        with open(hist, "rb") as fh:
            data = fh.read()
        upto = data.rfind(b"\n") + 1
        lines = data[:upto].splitlines(keepends=True)
        if len(lines) > MAX_HISTORY:
            drop = lines[:-MAX_HISTORY]
            if not dry_run:
                target = os.path.join(spec, "graph", "archive", "stats-history.jsonl")
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with open(target, "ab") as fh:
                    fh.writelines(drop)
                _rewrite(hist, lines[-MAX_HISTORY:], upto)
            actions.append({"file": HISTORY, "archived_rows": len(drop), "kept_rows": MAX_HISTORY})
    return actions


def cap_markdown(path: str, cap: int, dry_run: bool) -> int:
    """Keep the header and the newest `cap` lines of an append-only markdown index; the older lines
    are appended to `archive/<name>` beside it. A `## ` heading whose lines straddle the cut is
    repeated above the kept ones. Returns the number of lines moved (0 when under the cap)."""
    try:
        with open(path, encoding="utf-8") as fh:
            lines = fh.read().splitlines(keepends=True)
    except OSError:
        return 0
    start = next((i for i, ln in enumerate(lines) if ln.startswith(("## ", "- "))), len(lines))
    header, body = lines[:start], lines[start:]
    if len(body) <= cap:
        return 0
    drop, keep = body[:-cap], body[-cap:]
    heading = next((ln for ln in reversed(drop) if ln.startswith("## ")), None)
    if heading and not keep[0].startswith("## "):
        keep = [heading] + keep
    if not dry_run:
        target = os.path.join(os.path.dirname(path), "archive", os.path.basename(path))
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "a", encoding="utf-8") as fh:
            fh.writelines(drop)
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".cap-")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.writelines(header + keep)
        os.replace(tmp, path)
    return len(drop)


def _fts_optimize_due(spec: str) -> bool:
    try:
        return time.time() - os.path.getmtime(os.path.join(spec, "platform", ".fts-optimized")) > FTS_OPTIMIZE_DAYS * 86400
    except OSError:
        return True


def _active_facts(spec: str) -> int:
    """Active fact files: no `status:` or `status: active`, and no `expires:` in the past."""
    today = datetime.now().strftime("%Y-%m-%d")
    n = 0
    folder = os.path.join(spec, "memory", "facts")
    for name in os.listdir(folder) if os.path.isdir(folder) else []:
        if not name.endswith(".md"):
            continue
        try:
            with open(os.path.join(folder, name), encoding="utf-8", errors="replace") as fh:
                head = fh.read(2000).split("\n---", 1)[0]
        except OSError:
            continue
        meta = dict(l.split(":", 1) for l in head.splitlines() if ":" in l)
        status = (meta.get("status") or "active").strip()
        expires = (meta.get("expires") or "").strip()
        if status == "active" and not (expires and expires < today):
            n += 1
    return n


def compact_db(project: str, dry_run: bool) -> dict | None:
    """LL-012 compaction of platform.db. Returns an action when anything was (or, dry, would be)
    compacted; None when the database is absent or already compact. Never creates the database."""
    from . import db, ingest, retrieval  # the platform's own modules; retention ships with them
    spec = common.agent_spec_dir(project)
    path = db.db_path(project)
    if not os.path.isfile(path):
        return None
    conn = db.connect(path, readonly=dry_run)
    try:
        if not dry_run:
            db.migrate(conn)
        pages = conn.execute("PRAGMA page_count").fetchone()[0] or 1
        free = conn.execute("PRAGMA freelist_count").fetchone()[0]
        extra = max(0, conn.execute("SELECT COUNT(*) FROM graph_stats").fetchone()[0] - GRAPH_STATS_KEEP)
        wide = conn.execute("SELECT COUNT(*) FROM chunk_vectors WHERE length(vec) = dim * 4").fetchone()[0]
        optimize = _fts_optimize_due(spec)
        if dry_run:
            if not (extra or wide or optimize or free / pages > VACUUM_FREE):
                return None
            return {"file": "platform/platform.db", "bytes": os.path.getsize(path), "graph_stats_trim": extra,
                    "vectors_to_float16": wide, "free_pages_pct": round(100.0 * free / pages, 1),
                    "fts_optimize": optimize}
        before = os.path.getsize(path)
        with conn:
            compacted = ingest.compact(conn)
            if extra:
                conn.execute("DELETE FROM graph_stats WHERE snapshot_id NOT IN (SELECT snapshot_id FROM graph_stats "
                             "ORDER BY ts DESC, snapshot_id DESC LIMIT ?)", (GRAPH_STATS_KEEP,))
            shrunk = 0
            while True:
                n = retrieval.shrink_vectors(conn)
                shrunk += n
                if not n:
                    break
        optimized = False
        if optimize:
            # Weekly: merge the search index's segments. Index churn grew the file from 22.1 to
            # 25.1 MB in two weeks with the chunk count flat; optimize plus VACUUM gave 19.2 MB
            # (review 2026-12-25). VACUUM alone never ran, with 0.8% of pages free.
            try:
                with conn:
                    conn.execute("INSERT INTO chunks_fts(chunks_fts) VALUES('optimize')")
                optimized = True
                stamp = os.path.join(spec, "platform", ".fts-optimized")
                with open(stamp, "w", encoding="utf-8") as fh:
                    fh.write(datetime.now().isoformat(timespec="seconds") + "\n")
            except Exception:  # noqa: BLE001 — no FTS table (older schema) or a busy file; retried next pass
                optimized = False
        pages = conn.execute("PRAGMA page_count").fetchone()[0] or 1
        free = conn.execute("PRAGMA freelist_count").fetchone()[0]
        vacuumed = False
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        # Shrinking a vector in place leaves its page partly empty without freeing it, so the
        # one-time float16 rewrite is followed by a VACUUM whatever the free-page count says.
        if free / pages > VACUUM_FREE or shrunk or optimized:
            try:
                conn.execute("VACUUM")
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")  # in WAL mode the file shrinks only here
                vacuumed = True
            except Exception:  # noqa: BLE001 — another reader holds the file; next sessionEnd retries
                vacuumed = False
        after = os.path.getsize(path)
        snap = os.path.join(spec, "SESSION-SNAPSHOT.md")
        doc, total = conn.execute("SELECT COALESCE(SUM(kind = 'doc'), 0), COUNT(*) FROM chunks").fetchone()
        with conn:
            conn.execute("INSERT OR REPLACE INTO footprint_history (ts, snapshot_bytes, active_facts, db_bytes, "
                         "doc_chunks, total_chunks) VALUES (?,?,?,?,?,?)",
                         (datetime.now().strftime("%Y-%m-%d"), os.path.getsize(snap) if os.path.isfile(snap) else 0,
                          _active_facts(spec), after, doc, total))
            conn.execute("DELETE FROM footprint_history WHERE ts NOT IN (SELECT ts FROM footprint_history "
                         "ORDER BY ts DESC LIMIT 400)")
        if not (compacted or extra or shrunk or vacuumed or optimized):
            return None
        return {"file": "platform/platform.db", "bytes": before, "bytes_after": after, "requests_compacted": compacted,
                "graph_stats_trimmed": extra, "vectors_to_float16": shrunk, "vacuumed": vacuumed,
                "fts_optimized": optimized,
                "archived_rows": extra + compacted}
    finally:
        conn.close()


def archives(project: str) -> list:
    """Every archive file, for the Index health panel."""
    spec = common.agent_spec_dir(project)
    out = []
    for dirpath, _, names in os.walk(spec):
        if os.sep + "archive" not in dirpath + os.sep and not dirpath.endswith("archive"):
            continue
        for name in sorted(names):
            p = os.path.join(dirpath, name)
            try:
                out.append({"path": os.path.relpath(p, spec), "bytes": os.path.getsize(p)})
            except OSError:
                pass
    return out
