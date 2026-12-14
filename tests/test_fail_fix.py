#!/usr/bin/env python3
"""H-075: a failed tool call later got through in the same chat becomes one experience line."""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("receipt_ff", os.path.join(REPO, "bin", "agent-spec-receipt.py"))
receipt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(receipt)
RECALL = os.path.join(REPO, "bin", "agent-spec-recall.py")


def rows(conv="conv-1", code=1):
    base = {"conversation_id": conv, "generation_id": "gen-1"}
    return [
        dict(base, event="beforeSubmitPrompt", prompt="make the login tests pass, token=abcd1234secret"),
        dict(base, event="postToolUseFailure", tool_name="Shell", target="command=npm test",
             error_message="exit %d\nFAIL src/login.test.ts" % code),
        dict(base, event="postToolUseFailure", tool_name="Shell", target="command=npm test", error_message="exit 1"),
        dict(base, event="afterFileEdit", file_path="/WS/src/login.ts"),
        dict(base, event="postToolUse", tool_name="Read", target="file_path=/WS/src/other.ts"),
        dict(base, event="postToolUse", tool_name="Shell", target="command=npm test", ts="2026-12-14T08:00:00.000Z"),
    ]


class FailFixTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        os.makedirs(os.path.join(self.root, ".agent-spec", "metrics"))
        os.makedirs(os.path.join(self.root, "src"))

    def write(self, events):
        with open(os.path.join(self.root, ".agent-spec", "metrics", "events.jsonl"), "w") as fh:
            for r in events:
                fh.write(json.dumps(json.loads(json.dumps(r).replace("/WS", self.root))) + "\n")

    def test_one_line_per_fixed_failure(self):
        self.write(rows() + rows(conv="conv-2"))
        got = receipt.fail_fix_experiences(self.root, "conv-1")
        self.assertEqual(len(got), 1)
        line = got[0]
        self.assertEqual(line["kind"], "fail-fix")
        self.assertEqual(line["failed"], {"tool": "Shell", "target": "command=npm test", "error": "exit N"})
        self.assertEqual(line["files"], ["src/login.ts"], "only files edited between the failure and the fix")
        self.assertEqual(line["retries"], 2)
        self.assertNotIn("abcd1234secret", json.dumps(line), "the task is redacted")

    def test_the_same_failure_fixed_again_keeps_one_line(self):
        self.write(rows())
        first = receipt.fail_fix_experiences(self.root, "conv-1")[0]
        self.write(rows(conv="conv-9", code=2))
        again = receipt.fail_fix_experiences(self.root, "conv-9")[0]
        self.assertEqual(first["exp_id"], again["exp_id"], "deduplicated by target and error signature")
        receipt.upsert_experience(self.root, first)
        receipt.upsert_experience(self.root, again)
        with open(os.path.join(self.root, ".agent-spec", "experience.jsonl")) as fh:
            self.assertEqual(len(fh.readlines()), 1)

    def test_an_unfixed_failure_writes_nothing(self):
        self.write(rows()[:3])
        self.assertEqual(receipt.fail_fix_experiences(self.root, "conv-1"), [])

    def test_recall_finds_it_by_the_failing_command(self):
        self.write(rows())
        receipt.upsert_experience(self.root, receipt.fail_fix_experiences(self.root, "conv-1")[0])
        out = subprocess.run([sys.executable, RECALL, "--project", self.root, "--no-log", "npm test fails on login"],
                             capture_output=True, text=True, timeout=20)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("fix:", out.stdout)
        self.assertIn("Shell command=npm test failed (exit N); it worked after editing src/login.ts", out.stdout)


if __name__ == "__main__":
    unittest.main()
