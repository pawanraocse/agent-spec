#!/usr/bin/env python3
"""Wave E of the 2026-12-25 review: bounded stores and token trims.

- the search index is optimized weekly, then vacuumed;
- ingest loads only the graph_stats rows retention keeps;
- consolidation-runs.jsonl, context-checked/ and the two snapshot indexes have a bound;
- upkeep logs the whole ingest error line;
- the token audit counts a hook's text once.

Run: python3 -m pytest tests/test_bounds.py
"""
import json
import os
import sqlite3
import sys
import tempfile
import time

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_DIR, "bin"))
from aspec_platform import db, ingest, retention  # noqa: E402


def project():
    t = tempfile.mkdtemp()
    os.makedirs(os.path.join(t, ".agent-spec", "memory", "facts"))
    with open(os.path.join(t, ".agent-spec", "SESSION-SNAPSHOT.md"), "w") as fh:
        fh.write("# Snapshot\n")
    return t


def test_fts_is_optimized_once_a_week_and_then_vacuumed():
    t = project()
    conn = db.open_ready(db.db_path(t))
    conn.close()
    first = next(a for a in retention.apply(t) if a["file"] == "platform/platform.db")
    assert first["fts_optimized"] is True and first["vacuumed"] is True, first
    stamp = os.path.join(t, ".agent-spec", "platform", ".fts-optimized")
    assert os.path.isfile(stamp)
    assert not [a for a in retention.apply(t) if a["file"] == "platform/platform.db"]  # not due again
    old = time.time() - 8 * 86400
    os.utime(stamp, (old, old))
    plan = next(a for a in retention.plan(t) if a["file"] == "platform/platform.db")
    assert plan["fts_optimize"] is True, plan


def test_ingest_loads_only_the_graph_stats_rows_retention_keeps():
    assert ingest.GRAPH_STATS_KEEP == retention.GRAPH_STATS_KEEP
    t = project()
    hist = os.path.join(t, ".agent-spec", "graph", "stats-history.jsonl")
    os.makedirs(os.path.dirname(hist))
    with open(hist, "w") as fh:
        for n in range(ingest.GRAPH_STATS_KEEP + 300):
            fh.write(json.dumps({"ts": "2026-12-%02dT00:%02d:%02dZ" % (1 + n // 3600, n // 60 % 60, n % 60),
                                 "files": n, "sha": "s%d" % n}) + "\n")
    ingest.run(t, ["graph"])
    conn = sqlite3.connect(db.db_path(t))
    count, low = conn.execute("SELECT COUNT(*), MIN(files) FROM graph_stats").fetchone()
    assert count == ingest.GRAPH_STATS_KEEP and low == 300, (count, low)


def test_unbounded_stores_now_have_a_bound():
    assert "memory/consolidation-runs.jsonl" in retention.JSONL
    assert "metrics/context-checked" in retention.DIRS
    t = project()
    spec = os.path.join(t, ".agent-spec")
    checked = os.path.join(spec, "metrics", "context-checked")
    os.makedirs(checked)
    stale = os.path.join(checked, "old-chat")
    open(stale, "w").close()
    old = time.time() - 200 * 86400
    os.utime(stale, (old, old))
    index = os.path.join(spec, "memory", "snapshots", "ARCHIVE-INDEX.md")
    os.makedirs(os.path.dirname(index))
    cap = retention.CAPPED_MD["memory/snapshots/ARCHIVE-INDEX.md"]
    with open(index, "w") as fh:
        fh.write("# Snapshot archive index\n\n> header note\n\n")
        fh.writelines("- **2026-%04d** — line %d\n" % (n, n) for n in range(cap + 25))
    actions = retention.apply(t)
    assert {"file": "metrics/context-checked", "archived_files": 1} in actions, actions
    assert not os.path.exists(stale)
    text = open(index).read().splitlines()
    assert text[0] == "# Snapshot archive index" and "> header note" in text
    bullets = [ln for ln in text if ln.startswith("- ")]
    assert len(bullets) == cap and bullets[0].endswith("line 25"), bullets[:2]
    moved = open(os.path.join(spec, "memory", "snapshots", "archive", "ARCHIVE-INDEX.md")).read().splitlines()
    assert len(moved) == 25 and moved[0].endswith("line 0")


def test_capped_learnings_repeat_the_heading_the_cut_runs_through():
    with tempfile.TemporaryDirectory() as t:
        path = os.path.join(t, "LEARNINGS.md")
        with open(path, "w") as fh:
            fh.write("# Learnings\n\n> note\n\n## 2026-08\n\n")
            fh.writelines("- **decision** (2026-08-%02d) item %d\n" % (n % 28 + 1, n) for n in range(10))
        assert retention.cap_markdown(path, 4, dry_run=False) == 8  # heading, blank line, 6 bullets
        text = open(path).read().splitlines()
        assert text[:4] == ["# Learnings", "", "> note", ""] and text[4] == "## 2026-08", text
        assert text[-1].endswith("item 9") and len([x for x in text if x.startswith("- ")]) == 4


def test_upkeep_keeps_the_whole_ingest_error_line():
    src = open(os.path.join(REPO_DIR, "bin", "agent-spec-upkeep.py"), encoding="utf-8").read()
    assert 'ln.split()[0] for ln in lines' not in src  # the first word alone hid the cause


def test_token_audit_counts_hook_text_once():
    import importlib.util
    spec = importlib.util.spec_from_file_location("tokens_e", os.path.join(REPO_DIR, "bin", "agent-spec-tokens.py"))
    tokens = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tokens)
    digest = "<agent-spec-digest>" + "x" * 3000 + "</agent-spec-digest>"
    fd, path = tempfile.mkstemp(suffix=".jsonl")
    with os.fdopen(fd, "w") as fh:
        for row in ({"type": "attachment", "attachment": {"type": "hook_success", "hookEvent": "SessionStart",
                                                          "content": digest, "stdout": digest}},
                    {"type": "assistant", "message": {"usage": {"input_tokens": 1}}}):
            fh.write(json.dumps(row) + "\n")
    _, rows = tokens.read_overhead(path)
    assert rows["hook_success:SessionStart"][1] == len(digest), rows
