#!/usr/bin/env python3
"""H-079: the cross-repo golden set over examples/mesh-demo, scored per answering repo."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEMO = os.path.join(REPO, "examples", "mesh-demo")
CLI = os.path.join(REPO, "bin", "agent-spec-platform.py")
GOLDEN = os.path.join(DEMO, "rag-golden-repos.jsonl")
MEMBERS = ("acme-common", "orders-api", "orders-worker", "shop-ui")


class CrossRepoEvalTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.hub = os.path.join(cls.tmp, "hub")
        os.makedirs(os.path.join(cls.hub, ".agent-spec"))
        env = dict(os.environ, AGENT_SPEC_CURSOR_STORE="0", AGENT_SPEC_OLLAMA_URL="http://127.0.0.1:9")
        env.pop("AGENT_SPEC_DB", None)
        cls.env = env
        repos = []
        for name in MEMBERS:  # copies: the eval writes each repo's own index, never into examples/
            dst = os.path.join(cls.tmp, name)
            shutil.copytree(os.path.join(DEMO, name), dst)
            os.makedirs(os.path.join(dst, ".agent-spec"), exist_ok=True)
            subprocess.run([sys.executable, CLI, "ingest", "index", "--project", dst], env=env, check=True,
                           capture_output=True, timeout=120)
            repos.append({"repo_id": name, "path": dst})
        with open(os.path.join(cls.hub, ".agent-spec", "mesh.json"), "w") as fh:
            json.dump({"version": 1, "repos": repos}, fh)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def run_eval(self, *extra):
        out = subprocess.run([sys.executable, CLI, "rag-eval", "--project", self.hub, "--repos", "all",
                              "--golden", GOLDEN, "--json", *extra], env=self.env, capture_output=True, text=True,
                             timeout=120)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        return json.loads(out.stdout)

    def test_golden_set_asks_from_another_repo(self):
        with open(GOLDEN) as fh:
            rows = [json.loads(line) for line in fh]
        self.assertGreaterEqual(len(rows), 12)
        for r in rows:
            self.assertNotEqual(r["asked_from"], r["expect"].split(":", 1)[0], r["q"])
            repo, path = r["expect"].split(":", 1)
            self.assertTrue(os.path.isfile(os.path.join(DEMO, repo, path)), r["expect"])

    def test_scores_per_repo_and_overall(self):
        res = self.run_eval()
        self.assertTrue(res["ok"])
        self.assertEqual(set(res["repos"]), set(MEMBERS))
        self.assertEqual(sum(r["cases"] for r in res["repos"].values()), res["cases"])
        for sc in list(res["repos"].values()) + [res["all"]]:
            self.assertLessEqual(sc["hit1"], sc["hitk"])
        self.assertGreaterEqual(res["all"]["hitk"], 0.75, res["misses"])  # floors, not targets:
        self.assertGreaterEqual(res["all"]["hit1"], 0.6, res["misses"])   # 75% measured; 42% before the tie-break

    def test_unknown_repo_is_refused(self):
        out = subprocess.run([sys.executable, CLI, "rag-eval", "--project", self.hub, "--repos", "nope",
                              "--golden", GOLDEN], env=self.env, capture_output=True, text=True, timeout=60)
        self.assertNotEqual(out.returncode, 0)
        self.assertIn("unknown repo id", out.stderr + out.stdout)


if __name__ == "__main__":
    unittest.main()
