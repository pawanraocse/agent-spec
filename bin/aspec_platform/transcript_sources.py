"""Cursor transcript folders for the dashboard: which `~/.cursor/projects/<slug>` folders feed
this project, which look like this project from another machine, and add/remove. Stdlib only.

Cursor names each folder after the workspace path, so transcripts copied from a Mac
(`Users-me-dev-app`) never match a WSL workspace (`home-me-dev-app`). The alias list lives in
`.agent-spec/transcript-slugs.txt` (see `ingest.read_aliases`); adding one re-runs the
transcript ingest so the chats appear at once. Every change is a row in
`metrics/automation.jsonl`, never `events.jsonl`.
"""
from __future__ import annotations

import json
import os
import time

from . import cursor_sessions, ingest

STATES = ("this project", "added", "matched by name", "excluded", "other")


def _newest(root: str) -> str | None:
    newest = 0.0
    for main, subs in ingest.discover(root):
        for path in [main] + subs:
            try:
                newest = max(newest, os.path.getmtime(path))
            except OSError:
                continue
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(newest)) if newest else None


def _ingested(conn, root: str) -> int | None:
    if conn is None:
        return None
    try:
        rows = conn.execute("SELECT transcript_path FROM requests WHERE transcript_path IS NOT NULL")
        prefix = root.rstrip(os.sep) + os.sep
        return sum(1 for (p,) in rows if p.startswith(prefix))
    except Exception:
        return None


def overview(project: str, conn=None) -> dict:
    """Every Cursor projects folder on this machine (WSL, Windows profiles, imports) that holds
    agent transcripts, with its state for this project. Matched folders are read automatically."""
    added, excluded = ingest._read_alias_file(project)
    override = os.environ.get("AGENT_SPEC_TRANSCRIPT_ROOT")
    folders = []
    for base in ingest.cursor_projects_dirs():
        try:
            names = sorted(os.listdir(base))
        except OSError:
            continue
        for slug in names:
            root = os.path.join(base, slug, "agent-transcripts")
            sessions = len(ingest.discover(root))
            state = ingest.slug_state(project, slug, added, excluded)
            if state is None:
                state = "excluded" if slug in excluded else "other"
            if not sessions and state in ("other", "excluded"):
                continue
            folders.append({"slug": slug, "location": base, "state": state, "sessions": sessions,
                            "newest": _newest(root),
                            "requests": _ingested(conn, root) if state in STATES[:3] else None})
    folders.sort(key=lambda f: (STATES.index(f["state"]), -f["sessions"], f["slug"], f["location"]))
    return {"cursor_projects": ingest.cursor_projects_dirs(), "own_slug": ingest.project_slug(project),
            "alias_file": ingest.alias_path(project), "override": override or None, "folders": folders,
            "stores": stores(), "imports_dir": cursor_sessions.imports_dir()}


def stores() -> list:
    """Cursor stores read for full conversations: this machine's, then each imported copy."""
    out = []
    for name, user_dir in cursor_sessions.store_dirs():
        path = os.path.join(user_dir, "globalStorage", "state.vscdb")
        chats = None
        conn = cursor_sessions._connect_ro(path)
        if conn is not None:
            try:
                chats = conn.execute("SELECT COUNT(*) FROM cursorDiskKV WHERE key >= 'composerData:' AND key < 'composerData;'").fetchone()[0]
            except Exception:
                chats = None
            finally:
                conn.close()
        try:
            size = os.path.getsize(path)
        except OSError:
            size = None
        out.append({"name": name, "path": user_dir, "chats": chats, "bytes": size})
    return out


def _log(project: str, row: dict) -> None:
    metrics = os.path.join(project, ".agent-spec", "metrics")
    os.makedirs(metrics, exist_ok=True)
    row = dict({"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "source": "dashboard"}, **row)
    with open(os.path.join(metrics, "automation.jsonl"), "a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, separators=(",", ":")) + "\n")


def change(project: str, body: dict) -> dict:
    """{"action": "add"|"remove", "slug": "<folder>"}. Add reads a folder (or lifts its
    exclusion) and ingests; remove stops reading it (an automatic name match becomes an
    exclusion) and drops its ingested chats."""
    action, slug = str(body.get("action") or ""), str(body.get("slug") or "")
    if action not in ("add", "remove"):
        raise ValueError("action must be add or remove")
    if not ingest.valid_slug(slug):
        raise ValueError("slug must be a Cursor projects folder name")
    if ingest.slug_state(project, slug, [], []) == ingest.OWN:
        raise ValueError("that folder is this project's own; it is always read")
    added, excluded = ingest._read_alias_file(project)
    roots = [os.path.join(b, slug, "agent-transcripts") for b in ingest.cursor_projects_dirs()]
    if action == "add":
        if not any(os.path.isdir(r) for r in roots):
            raise ValueError("no agent-transcripts under that folder")
        if slug in excluded:
            excluded.remove(slug)
        if ingest.slug_state(project, slug, added, excluded) is None:
            added.append(slug)
    else:
        if slug in added:
            added.remove(slug)
        if ingest.slug_state(project, slug, added, excluded) and slug not in excluded:
            excluded.append(slug)
    ingest.write_aliases(project, added, excluded)
    started = time.time()
    if action == "add":
        report = ingest.run(project, ["transcripts"]).get("transcripts", {})
    else:
        report = {"forgotten": sum(ingest.forget_root(project, r) for r in roots)}
    duration = int((time.time() - started) * 1000)
    _log(project, {"name": "transcripts-" + action, "status": "ok", "reason": slug, "duration_ms": duration})
    return {"action": action, "slug": slug, "ingest": report, "duration_ms": duration}
