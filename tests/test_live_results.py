#!/usr/bin/env python3
"""bin/agent-spec-live-results.py: a result folder per check, secrets redacted, JSON still JSON.

The 2026-12-13 live results came back with `"input_tokens": «redacted:secret»` in every row,
because the redactor ran over raw JSON text; this pins the value-by-value redaction."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COLLECT = os.path.join(REPO, "bin", "agent-spec-live-results.py")
KEY = "gsk_" + "A1b2C3d4" * 6


class LiveResultsTest(unittest.TestCase):
    def collect(self, check, project, *extra):
        out = os.path.join(self.tmp, "out")
        proc = subprocess.run([sys.executable, COLLECT, check, "--project", project, "--out", out, *extra],
                              capture_output=True, text=True, timeout=120)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        folders = [os.path.join(out, d) for d in os.listdir(out)]
        self.assertEqual(len(folders), 1, folders)
        return folders[0]

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.project = os.path.join(self.tmp, "proj")
        os.makedirs(os.path.join(self.project, ".agent-spec", "eval"))

    def test_bench_rows_keep_numbers_and_lose_keys(self):
        row = {"arm": "skill", "turn": 3, "usage": {"input_tokens": 57800, "cache_read_tokens": 536576},
               "answer": "key " + KEY}
        with open(os.path.join(self.project, ".agent-spec", "eval", "cursor-bench-results.jsonl"), "w") as fh:
            fh.write(json.dumps(row) + "\n")
        with open(os.path.join(self.project, ".agent-spec", "eval", "cursor-bench-run1.md"), "w") as fh:
            fh.write("| All input | 1 | 2 |\n")
        folder = self.collect("H-050", self.project)
        with open(os.path.join(folder, "cursor-bench-results.jsonl")) as fh:
            got = [json.loads(line) for line in fh]
        self.assertEqual(got[0]["usage"], row["usage"])
        self.assertNotIn(KEY, got[0]["answer"])
        for name in ("RESULT.md", "env.json", "cursor-bench-run1.md"):
            self.assertTrue(os.path.isfile(os.path.join(folder, name)), name)
        self.assertTrue(json.load(open(os.path.join(folder, "env.json")))["python"])

    def test_subagent_model_rows_are_collected(self):
        """H-070: the collector lists each subagentStart row's model, so the live check reads it, not a guess."""
        os.makedirs(os.path.join(self.project, ".agent-spec", "metrics"))
        rows = [{"event": "subagentStart", "ts": "t1", "subagent_type": "agent-spec-search", "subagent_model": "fast",
                 "conversation_id": "c1", "task": "find x"},
                {"event": "postToolUse", "ts": "t2", "tool_name": "Read"}]
        with open(os.path.join(self.project, ".agent-spec", "metrics", "events.jsonl"), "w") as fh:
            fh.writelines(json.dumps(r) + "\n" for r in rows)
        folder = self.collect("H-070", self.project)
        got = json.load(open(os.path.join(folder, "subagent-starts.json")))
        self.assertEqual(got, [{"ts": "t1", "subagent_type": "agent-spec-search", "subagent_model": "fast",
                                "conversation_id": "c1"}])
        self.assertFalse(os.path.exists(os.path.join(folder, "missing.txt")))

    def test_missing_artifacts_are_named_not_fatal(self):
        folder = self.collect("H-005", self.project, "--port", "9")  # nothing listens on port 9
        missing = open(os.path.join(folder, "missing.txt")).read()
        self.assertIn("injections.jsonl not found", missing)
        self.assertIn("gave no requests", missing)

    def test_attachments_are_redacted_and_result_md_survives_a_rerun(self):
        log = os.path.join(self.tmp, "dryrun1.log")
        with open(log, "w") as fh:
            fh.write("token " + KEY + "\nrun 1: PASS, network off\n")
        folder = self.collect("H-053", self.project, "--attach", log)
        self.assertNotIn(KEY, open(os.path.join(folder, "dryrun1.log")).read())
        with open(os.path.join(folder, "RESULT.md"), "a") as fh:
            fh.write("Verdict: PASS\n")
        self.collect("H-053", self.project)
        self.assertIn("Verdict: PASS\n", open(os.path.join(folder, "RESULT.md")).read())


if __name__ == "__main__":
    unittest.main()
