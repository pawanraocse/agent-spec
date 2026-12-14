#!/usr/bin/env python3
"""H-074: the first read or edit of a file in a chat injects the one active fact linked to it."""
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOOK = os.path.join(REPO, "hooks", "cursor-event.py")
sys.path.insert(0, os.path.join(REPO, "bin"))
from aspec_platform import impact, ingest  # noqa: E402

FACT = """---
id: {id}
type: {type}
subject: {subject}
status: {status}
---
{rule}
**Why:** it broke once.
**How to apply:** {apply}
"""


class FirstTouchTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.spec = os.path.join(self.root, ".agent-spec")
        os.makedirs(os.path.join(self.spec, "memory", "facts"))
        os.makedirs(os.path.join(self.root, "src"))
        self.items = []
        self.fact("f-gotcha", "gotcha", "auth tokens expire", "Refresh before the call.", "src/auth.py")
        self.fact("f-decision", "decision", "auth stays sync", "No async in auth.", "src/auth.py")
        self.fact("f-old", "constraint", "old rule", "Superseded.", "src/auth.py", status="superseded")
        self.fact("f-db", "decision", "db pool size", "Pool of 4.", "src/db.py")
        self.write_links()
        self.inj = os.path.join(self.spec, "metrics", "injections.jsonl")

    def fact(self, fid, ftype, subject, rule, target, status="active", apply="check it first."):
        where = ".agent-spec/memory/facts/%s.md" % fid
        with open(os.path.join(self.root, where), "w") as fh:
            fh.write(FACT.format(id=fid, type=ftype, subject=subject, status=status, rule=rule, apply=apply))
        self.items.append({"kind": "fact", "id": fid, "where": where, "status": status,
                           "edges": [["mentions", target]]})

    def write_links(self):
        with open(os.path.join(self.spec, "memory", "links.json"), "w") as fh:
            json.dump({"version": 1, "items": self.items}, fh)

    def touch(self, path, tool="Read", conv="conv-1", gen="gen-1", env=None):
        payload = {"hook_event_name": "postToolUse", "conversation_id": conv, "generation_id": gen,
                   "workspace_roots": [self.root], "tool_name": tool,
                   "tool_input": {"file_path": os.path.join(self.root, path)}, "tool_output": "x"}
        proc = subprocess.run([sys.executable, HOOK], input=json.dumps(payload), text=True, capture_output=True,
                              timeout=10, env=dict(os.environ, **(env or {})))
        self.assertEqual(proc.returncode, 0)
        return json.loads(proc.stdout)["additional_context"] if proc.stdout else None

    def rows(self):
        with open(self.inj) as fh:
            return [json.loads(line) for line in fh]

    def test_first_read_gets_one_fact_then_nothing(self):
        got = self.touch("src/auth.py")
        self.assertIn("- [gotcha] auth tokens expire: Refresh before the call.", got,
                      "a gotcha outranks a decision; a superseded constraint is never sent")
        self.assertIn("**How to apply:** check it first.", got)
        self.assertLessEqual(len(got.split("\n", 1)[1].encode()), 400)
        self.assertIsNone(self.touch("src/auth.py", tool="Edit"), "once per file per chat")
        self.assertIsNotNone(self.touch("src/auth.py", conv="conv-2"), "a new chat starts over")
        self.assertIsNone(self.touch("src/other.py"), "no fact links this file")
        row = self.rows()[0]
        self.assertEqual((row["source"], row["file"], row["generation_id"]), ("first-touch", "src/auth.py", "gen-1"))

    def test_a_fact_the_digest_carried_is_not_sent_again(self):
        os.makedirs(os.path.dirname(self.inj), exist_ok=True)
        with open(self.inj, "w") as fh:
            fh.write(json.dumps({"conversation_id": "conv-1", "facts": ["- [gotcha] auth tokens expire: Refresh…"]}) + "\n")
        self.assertIn("[decision] auth stays sync", self.touch("src/auth.py"))

    def test_off_switch_and_outside_paths(self):
        self.assertIsNone(self.touch("src/auth.py", env={"AGENT_SPEC_FIRST_TOUCH": "0"}))
        self.assertIsNone(self.touch("../etc/passwd"))
        self.assertIsNone(self.touch("src/db.py", tool="Grep"))

    def test_a_long_fact_is_capped_at_400_bytes(self):
        self.items = []
        self.fact("f-long", "gotcha", "long", "word " * 200, "src/auth.py")
        self.write_links()
        line = self.touch("src/auth.py").split("\n", 1)[1]
        self.assertLessEqual(len(line.encode()), 400)
        self.assertTrue(line.endswith("…"))

    def test_hook_cost_stays_small(self):
        started = time.monotonic()
        self.touch("src/auth.py")
        self.assertLess(time.monotonic() - started, 2.0)

    def test_impact_and_ingest_count_it_for_its_request_only(self):
        self.touch("src/auth.py")
        os.makedirs(os.path.dirname(self.inj), exist_ok=True)
        with open(self.inj, "a") as fh:  # the digest row comes first in real life; order must not matter
            fh.write(json.dumps({"conversation_id": "conv-1", "facts": ["- [decision] db pool size: Pool"]}) + "\n")
        self.assertNotEqual(impact.injection_row(self.root, "conv-1").get("source"), "first-touch")
        self.assertEqual([r["file"] for r in impact.touch_rows(self.root, "gen-1")], ["src/auth.py"])
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE TABLE traces (trace_id TEXT, session_id TEXT)")
        conn.execute("CREATE TABLE fact_injections (fact_id TEXT, request_id TEXT, UNIQUE(fact_id, request_id))")
        conn.executemany("INSERT INTO traces VALUES (?, 'conv-1')", [("gen-1",), ("gen-2",)])
        rows = {"f-gotcha": ("f-gotcha", "gotcha", "auth tokens expire"), "f-db": ("f-db", "decision", "db pool size")}
        ingest._ingest_injections(conn, self.spec, rows)
        got = sorted(conn.execute("SELECT fact_id, request_id FROM fact_injections"))
        self.assertEqual(got, [("f-db", "gen-1"), ("f-db", "gen-2"), ("f-gotcha", "gen-1")])


if __name__ == "__main__":
    unittest.main()
