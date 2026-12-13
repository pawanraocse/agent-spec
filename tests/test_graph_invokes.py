#!/usr/bin/env python3
"""Scripts run by path (subprocess, importlib) are graph edges, so their blast radius is real.

Before type=invokes, `graphify-cli.py query --file bin/agent-spec-memory.py` reported
"0 files import this ... safe to change in isolation, or dead code" while nine files ran it.

Run: python3 tests/test_graph_invokes.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(REPO_DIR, "bin")

FILES = {
    "bin/tool.py": "X = 1\n",
    "bin/helper.py": "Y = 2\n",
    # Runs tool.py two ways: next to itself, and as the installed copy.
    "hooks/caller.py": (
        "import os, subprocess, sys\n"
        "HERE = os.path.dirname(os.path.abspath(__file__))\n"
        "subprocess.run([sys.executable, os.path.join(HERE, '..', 'bin', 'tool.py')])\n"
        "subprocess.run([sys.executable, '.agent-spec/bin/tool.py'])\n"
    ),
    # Loads helper.py through importlib and also imports it: one import edge, no duplicate.
    "bin/both.py": (
        "import importlib.util, os\n"
        "import helper\n"
        "spec = importlib.util.spec_from_file_location('h', os.path.join('bin', 'helper.py'))\n"
    ),
    # Prose that names a script is not a call; neither is a common name with no directory.
    "bin/prose.py": (
        "HELP = 'run tool.py rotate after each snapshot'\n"
        "EXPECTED = ['routes.py']\n"
    ),
    "app/routes.py": "R = []\n",
}


def build(root):
    subprocess.run([sys.executable, os.path.join(BIN, "graphify-build.py"), "--quiet"], cwd=root,
                   check=True, capture_output=True)
    with open(os.path.join(root, ".agent-spec", "graph", "knowledge-graph.json")) as fh:
        return json.load(fh)


class InvokeEdges(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = tempfile.mkdtemp()
        os.makedirs(os.path.join(cls.root, ".agent-spec", "graph"))
        for rel, body in FILES.items():
            path = os.path.join(cls.root, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(body)
        subprocess.run(["git", "init", "-q", "-b", "main"], cwd=cls.root, check=True)
        cls.graph = build(cls.root)
        cls.invokes = {(e["source"], e["target"]) for e in cls.graph["edges"] if e["type"] == "invokes"}

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.root, ignore_errors=True)

    def test_path_and_installed_copy_resolve_to_one_edge(self):
        self.assertIn(("hooks/caller.py", "bin/tool.py"), self.invokes)
        self.assertEqual(1, sum(1 for s, t in self.invokes if s == "hooks/caller.py"))

    def test_an_import_is_not_also_an_invoke(self):
        self.assertNotIn(("bin/both.py", "bin/helper.py"), self.invokes)

    def test_prose_and_generic_names_are_not_calls(self):
        self.assertFalse([e for e in self.invokes if e[0] == "bin/prose.py"])

    def test_invokes_stay_out_of_import_stats(self):
        imports = [e for e in self.graph["edges"] if e["type"] == "imports"]
        self.assertEqual(len(imports), self.graph["stats"]["internal_edges"])
        self.assertEqual(len(self.invokes), self.graph["stats"]["invoke_edges"])

    def test_query_counts_runners_in_the_blast_radius(self):
        out = subprocess.run([sys.executable, os.path.join(BIN, "graphify-cli.py"), "query", "--file", "bin/tool.py"],
                             cwd=self.root, check=True, capture_output=True, text=True).stdout
        self.assertIn("[BLAST RADIUS] 1 files import or run this", out)
        self.assertIn("hooks/caller.py  (runs it by path)", out)
        self.assertNotIn("dead code", out)


if __name__ == "__main__":
    unittest.main()
