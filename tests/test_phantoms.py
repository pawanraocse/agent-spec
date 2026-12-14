"""H-063: backticked names in an answer are checked against the graph, the disk and the index."""

import json
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, TESTS_DIR)
import _api_support  # noqa: E402,F401 - puts bin/ on sys.path
from aspec_platform import phantoms  # noqa: E402


def write(root, rel, text):
    path = os.path.join(root, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


class PhantomTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.project = os.path.join(self.tmp, "proj")
        write(self.project, "src/limiter.py", "class RateLimiter:\n    def allow(self):\n        burst_size = 3\n")
        write(self.project, "docs/GUIDE.md", "# Guide\n")
        graph = {"nodes": [{"id": "src/limiter.py", "path": "src/limiter.py", "type": "file"}],
                 "symbols": [{"id": "src/limiter.py::RateLimiter", "kind": "class"},
                             {"id": "src/limiter.py::RateLimiter.allow", "kind": "method"}],
                 "external": [["json", 3]]}
        write(self.project, ".agent-spec/graph/knowledge-graph.json", json.dumps(graph))
        self.conn = sqlite3.connect(":memory:")
        self.conn.execute("CREATE TABLE chunks (chunk_id TEXT, kind TEXT, source TEXT, body TEXT)")
        self.conn.execute("INSERT INTO chunks VALUES ('c1', 'code', 'src/limiter.py', ?)",
                          ("class RateLimiter:\n    def allow(self):\n        burst_size = 3\n",))
        self.conn.execute("INSERT INTO chunks VALUES ('c2', 'request', 'trace', 'made_up_helper')")

    def tearDown(self):
        self.conn.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def check(self, text, conn="default"):
        return phantoms.check(text, [(None, self.project, self.conn if conn == "default" else conn)])

    def test_one_real_and_one_invented_name(self):
        self.assertEqual(self.check("`RateLimiter` does it, not `TokenBucketLimiter`."), ["TokenBucketLimiter"])

    def test_paths_resolve_from_graph_disk_and_basename(self):
        text = "See `src/limiter.py:12-20`, `docs/GUIDE.md`, `limiter.py`, `src/` and `src/missing.py`."
        self.assertEqual(self.check(text), ["src/missing.py"])

    def test_an_unindexed_path_the_code_names_is_real(self):
        self.conn.execute("INSERT INTO chunks VALUES ('c3', 'code', 'src/log.py', 'open(\"metrics/asks.jsonl\")')")
        self.assertEqual(self.check("Rows land in `asks.jsonl` and `metrics/asks.jsonl`, not `metrics/answers.jsonl`."),
                         ["metrics/answers.jsonl"])

    def test_identifiers_resolve_from_symbols_modules_and_index_text(self):
        text = "`RateLimiter.allow()`, `json.loads`, `limiter`, `burst_size` are real; `made_up_helper` is only in a trace."
        self.assertEqual(self.check(text), ["made_up_helper"], "past requests are not proof a name exists")

    def test_an_invented_attribute_of_a_repo_module_is_a_phantom(self):
        text = "`limiter.allow` and `limiter.RateLimiter` are real; `limiter.burst_window` is not; `json.anything` is unchecked."
        self.assertEqual(self.check(text), ["limiter.burst_window"])

    def test_commands_literals_and_fences_are_not_names(self):
        text = ("Run `python3 bin/x.py --flag`, set `FOO=1`, pass `--repos`, `true`, `/etc/hosts`, `https://x.io/a`, `12`.\n"
                "```python\ndef `invented_in_fence`(): pass\n```")
        self.assertEqual(self.check(text), [])

    def test_repo_prefix_scopes_the_lookup(self):
        other = os.path.join(self.tmp, "other")
        write(other, "lib/only_here.py", "x = 1\n")
        sources = [("api", self.project, None), ("web", other, None)]
        text = "`web:lib/only_here.py` and `api:lib/only_here.py` and `lib/only_here.py`"
        self.assertEqual(phantoms.check(text, sources), ["api:lib/only_here.py"])

    def test_no_graph_no_index_is_fail_open_by_disk(self):
        bare = os.path.join(self.tmp, "bare")
        os.makedirs(bare)
        self.assertEqual(phantoms.check("`a.py` and `Thing`", [(None, bare, None)]), ["Thing", "a.py"])
        self.assertEqual(phantoms.check("`Thing`", "not a list"), [], "a bad call returns [] instead of raising")

    def test_graph_cache_follows_the_file(self):
        self.assertEqual(self.check("`NewThing`", conn=None), ["NewThing"])
        gpath = os.path.join(self.project, ".agent-spec", "graph", "knowledge-graph.json")
        write(self.project, ".agent-spec/graph/knowledge-graph.json",
              json.dumps({"nodes": [], "symbols": [{"id": "src/n.py::NewThing"}]}))
        os.utime(gpath, (os.path.getmtime(gpath) + 5,) * 2)
        self.assertEqual(self.check("`NewThing`", conn=None), [])


if __name__ == "__main__":
    unittest.main()
