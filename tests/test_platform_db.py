#!/usr/bin/env python3
"""Tests for bin/aspec_platform/db.py (D-001, P2.3): schema, WAL, migrations, path override.

Run: python3 tests/test_platform_db.py
"""
import os
import subprocess
import sys
import tempfile
import unittest

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_DIR, "bin"))

from aspec_platform import db  # noqa: E402

REQUIRED_TABLES = {
    "requests", "steps", "subagent_runs", "events", "gate_events", "tasks", "memory_facts",
    "fact_injections", "experiences", "graph_stats", "ingest_offsets", "chunks", "chunks_fts",
    "memory_links", "footprint_history", "quarantine_events", "meta",
}


class DbTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.path = os.path.join(self.tmp, "sub", "platform.db")
        os.environ.pop("AGENT_SPEC_DB", None)

    def tables(self, conn):
        rows = conn.execute("SELECT name FROM sqlite_master WHERE type IN ('table','view')").fetchall()
        return {r[0] for r in rows}

    def test_migrate_creates_every_table_and_sets_version(self):
        conn = db.connect(self.path)
        db.migrate(conn)
        self.assertTrue(REQUIRED_TABLES <= self.tables(conn), REQUIRED_TABLES - self.tables(conn))
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], db.SCHEMA_VERSION)
        # contract: schema version == migration count
        self.assertEqual(db.SCHEMA_VERSION, len(db.MIGRATIONS))

    def test_wal_and_foreign_keys(self):
        conn = db.connect(self.path)
        self.assertEqual(conn.execute("PRAGMA journal_mode").fetchone()[0].lower(), "wal")
        self.assertEqual(conn.execute("PRAGMA foreign_keys").fetchone()[0], 1)

    def test_migrate_is_idempotent(self):
        conn = db.connect(self.path)
        db.migrate(conn)
        conn.execute("INSERT INTO meta(key, value) VALUES ('k', 'v')")
        conn.commit()
        db.migrate(conn)
        self.assertEqual(conn.execute("SELECT value FROM meta WHERE key='k'").fetchone()[0], "v")

    def test_migrate_survives_a_concurrent_writer(self):
        """Writer A read version 0, then writer B migrated first: A must skip, not fail."""
        a, b = db.connect(self.path), db.connect(self.path)
        db.migrate(b)
        real, stale_reads = db.schema_version, [0]  # A's first read predates B's migration
        db.schema_version = lambda conn: stale_reads.pop() if conn is a and stale_reads else real(conn)
        try:
            self.assertEqual(db.migrate(a), db.SCHEMA_VERSION)
        finally:
            db.schema_version = real
        self.assertTrue(REQUIRED_TABLES <= self.tables(a))

    def test_migrate_v1_to_latest_preserves_existing_steps(self):
        conn = db.connect(self.path)
        with open(os.path.join(REPO_DIR, "bin", "aspec_platform", db.MIGRATIONS[0]), encoding="utf-8") as fh:
            conn.executescript(fh.read())
        conn.execute("PRAGMA user_version = 1")
        conn.execute("INSERT INTO requests (request_id, source, status) VALUES ('r1', 'ide', 'success')")
        conn.execute("INSERT INTO steps (step_id, request_id, ordinal, kind, name) VALUES ('s1', 'r1', 0, 'tool', 'Read')")
        conn.commit()
        self.assertEqual(db.migrate(conn), db.SCHEMA_VERSION)
        self.assertEqual(conn.execute("SELECT request_id FROM steps WHERE step_id='s1'").fetchone()[0], "r1")
        self.assertEqual(conn.execute("PRAGMA foreign_keys").fetchone()[0], 1)

    def test_demo_rows_of_an_older_version_are_deleted(self):
        conn = db.connect(self.path)
        latest, db.SCHEMA_VERSION = db.SCHEMA_VERSION, 6
        try:
            db.migrate(conn)
        finally:
            db.SCHEMA_VERSION = latest
        for rid, source in (("demo-seed-r1", "demo_seed"), ("r1", "ide")):
            conn.execute("INSERT INTO requests (request_id, source, status) VALUES (?, ?, 'success')", (rid, source))
            conn.execute("INSERT INTO steps (step_id, request_id, ordinal, kind, name) VALUES (?, ?, 0, 'tool', 'Read')",
                         ("s-" + rid, rid))
        conn.execute("INSERT INTO graph_stats (ts, files, edges, symbols, cycles, age_s, sha) "
                     "VALUES ('2026-01-01', 42, 88, 120, 0, 3600, 'demo')")
        conn.execute("INSERT INTO memory_facts (fact_id, type, subject, bytes, confidence, scope, updated) "
                     "VALUES ('demo-fact-1', 'gotcha', 'demo seed', 120, 'HIGH', 'local', '2026-01-01')")
        conn.execute("INSERT INTO experiences (exp_id, title, tier, confidence, uses, successes, created, record_json) "
                     "VALUES ('demo-exp-1', 'Demo journey', 'candidate', 0.5, 1, 1, '2026-01-01', '{}')")
        conn.commit()
        self.assertEqual(db.migrate(conn), latest)
        self.assertEqual([r[0] for r in conn.execute("SELECT request_id FROM requests")], ["r1"])
        self.assertEqual([r[0] for r in conn.execute("SELECT step_id FROM steps")], ["s-r1"])
        for table in ("graph_stats", "memory_facts", "experiences"):
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM %s" % table).fetchone()[0], 0, table)

    def test_newer_database_is_refused(self):
        conn = db.connect(self.path)
        db.migrate(conn)
        conn.execute("PRAGMA user_version = %d" % (db.SCHEMA_VERSION + 5))
        with self.assertRaises(db.SchemaError):
            db.migrate(conn)

    def test_env_override_wins(self):
        os.environ["AGENT_SPEC_DB"] = os.path.join(self.tmp, "x.db")
        try:
            self.assertEqual(db.db_path(self.tmp), os.path.join(self.tmp, "x.db"))
        finally:
            os.environ.pop("AGENT_SPEC_DB", None)
        self.assertEqual(db.db_path(self.tmp),
                         os.path.join(self.tmp, ".agent-spec", "platform", "platform.db"))

    def test_fts5_round_trip(self):
        """Search runs on chunks/chunks_fts since v4; v6 drops the unused v1 fts_docs (LL-012)."""
        conn = db.connect(self.path)
        db.migrate(conn)
        self.assertNotIn("fts_docs", self.tables(conn))
        conn.execute("INSERT INTO chunks (kind, source, ref, title, body, terms) "
                     "VALUES ('code', 'a.py', 'a.py:1-1', 'a', 'graph blast radius', 'graph blast radius')")
        hit = conn.execute("SELECT c.ref FROM chunks_fts JOIN chunks c ON c.chunk_id = chunks_fts.rowid "
                           "WHERE chunks_fts MATCH 'blast'").fetchall()
        self.assertEqual([r[0] for r in hit], ["a.py:1-1"])

    def test_cli_init_creates_db(self):
        proj = tempfile.mkdtemp()
        os.makedirs(os.path.join(proj, ".agent-spec"))
        cli = os.path.join(REPO_DIR, "bin", "agent-spec-platform.py")
        r = subprocess.run([sys.executable, cli, "init", "--project", proj],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(os.path.isfile(os.path.join(proj, ".agent-spec", "platform", "platform.db")))
        r2 = subprocess.run([sys.executable, cli, "init", "--project", proj],
                            capture_output=True, text=True)
        self.assertEqual(r2.returncode, 0, r2.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=1)
