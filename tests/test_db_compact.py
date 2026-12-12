#!/usr/bin/env python3
"""Tests for LL-012: schema v6, vector cleanup and float16 storage, database compaction.

Run: python3 tests/test_db_compact.py
"""
import array
import os
import sqlite3
import sys
import tempfile

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_DIR, "bin"))
from aspec_platform import db, retention, retrieval  # noqa: E402


def project():
    t = tempfile.mkdtemp()
    os.makedirs(os.path.join(t, ".agent-spec", "memory", "facts"))
    for fid, extra in (("a", ""), ("b", "status: superseded\n"), ("c", "expires: 2000-01-01\n")):
        with open(os.path.join(t, ".agent-spec", "memory", "facts", fid + ".md"), "w") as fh:
            fh.write("---\nid: %s\ntype: gotcha\nsubject: s\n%s---\nbody text\n" % (fid, extra))
    with open(os.path.join(t, ".agent-spec", "SESSION-SNAPSHOT.md"), "w") as fh:
        fh.write("# Snapshot\n" + "x" * 100)
    return t


def open_db(t):
    return db.open_ready(db.db_path(t))


def chunk(conn, kind="doc", source="docs/a.md"):
    cur = conn.execute("INSERT INTO chunks (kind, source, ref, title, body, terms) VALUES (?,?,?,?,?,?)",
                       (kind, source, source + ":1-2", source, "body", "body"))
    return cur.lastrowid


def test_v6_drops_dead_fts_tables_and_adds_footprint():
    t = project()
    conn = open_db(t)
    names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master")}
    assert "fts_docs" not in names and "fts_state" not in names, names
    assert "footprint_history" in names and "chunks_fts" in names
    assert conn.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION == 6


def test_float16_round_trip_and_mixed_rows_still_rank():
    vec = [0.6, 0.8, 0.0]
    blob = retrieval._pack(vec)
    assert len(blob) == 6
    assert all(abs(a - b) < 1e-3 for a, b in zip(retrieval._unpack(blob, 3), vec))
    old = array.array("f", vec).tobytes()
    assert list(retrieval._unpack(old, 3)) == list(array.array("f", vec))

    class Emb:
        name = "ollama:test"

        def embed(self, texts, role=None):
            return [[0.6, 0.8, 0.0]]
    t = project()
    conn = open_db(t)
    a, b = chunk(conn, source="docs/a.md"), chunk(conn, source="docs/b.md")
    conn.execute("INSERT INTO chunk_vectors VALUES (?,?,?,?)", (a, "ollama:test", 3, old))
    conn.execute("INSERT INTO chunk_vectors VALUES (?,?,?,?)", (b, "ollama:test", 3, retrieval._pack([0.0, 0.0, 1.0])))
    hits = retrieval.vector_hits(conn, Emb(), "q", {}, 5)
    assert [h["source"] for h in hits] == ["docs/a.md", "docs/b.md"], hits


def test_other_model_vectors_are_dropped_and_float32_shrinks():
    t = project()
    conn = open_db(t)
    ids = [chunk(conn, source="docs/%d.md" % n) for n in range(3)]
    f32 = array.array("f", [0.1] * 8).tobytes()
    conn.executemany("INSERT INTO chunk_vectors VALUES (?,?,?,?)",
                     [(i, "ollama:old", 8, f32) for i in ids] + [(i, "ollama:new", 8, f32) for i in ids])
    assert retrieval.drop_other_models(conn, "ollama:new") == 3
    assert retrieval.shrink_vectors(conn) == 3 and retrieval.shrink_vectors(conn) == 0
    assert {r[0] for r in conn.execute("SELECT length(vec) FROM chunk_vectors")} == {16}


def test_compaction_trims_vacuums_and_writes_one_footprint_row_a_day():
    t = project()
    conn = open_db(t)
    with conn:
        conn.executemany("INSERT INTO graph_stats (ts, files, sha) VALUES (?,?,?)",
                         [("2026-%02d-%02dT00:00:%02dZ" % (1 + n // 600 % 12, 1 + n // 20 % 28, n % 60), n, "s%d" % n)
                          for n in range(450)])
        for n in range(300):
            cid = chunk(conn, source="docs/%d.md" % n)
            conn.execute("INSERT INTO chunk_vectors VALUES (?,?,?,?)",
                         (cid, "ollama:m", 256, array.array("f", [0.01] * 256).tobytes()))
        chunk(conn, kind="code", source="a.py")
    with conn:
        conn.execute("DELETE FROM chunks WHERE source LIKE 'docs/1%'")  # frees pages
    conn.close()
    plan = retention.plan(t)
    db_plan = next(a for a in plan if a["file"] == "platform/platform.db")
    assert db_plan["graph_stats_trim"] == 250 and db_plan["vectors_to_float16"] > 0, db_plan
    before = os.path.getsize(db.db_path(t))
    done = next(a for a in retention.apply(t) if a["file"] == "platform/platform.db")
    assert done["graph_stats_trimmed"] == 250 and done["vectors_to_float16"] > 0, done
    assert done["vacuumed"] is True and done["bytes_after"] < before, done
    conn = sqlite3.connect(db.db_path(t))
    assert conn.execute("SELECT COUNT(*) FROM graph_stats").fetchone()[0] == 200
    rows = conn.execute("SELECT snapshot_bytes, active_facts, doc_chunks, total_chunks FROM footprint_history").fetchall()
    assert len(rows) == 1 and rows[0][1] == 1 and rows[0][0] > 100 and rows[0][3] == rows[0][2] + 1, rows
    conn.close()
    again = [a for a in retention.apply(t) if a["file"] == "platform/platform.db"]
    assert again == [], again  # already compact: no action, so the automation log stays quiet
    assert sqlite3.connect(db.db_path(t)).execute("SELECT COUNT(*) FROM footprint_history").fetchone()[0] == 1


def test_no_database_is_never_created():
    t = project()
    assert all(a["file"] != "platform/platform.db" for a in retention.apply(t))
    assert not os.path.exists(db.db_path(t))


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for fn in tests:
        fn()
        print("  ok", fn.__name__)
    print("%d db-compact tests passed" % len(tests))
