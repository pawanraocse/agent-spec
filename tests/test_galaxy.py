#!/usr/bin/env python3
"""H-080 / H-081: the context galaxy and mesh graph payloads."""
import json
import os
import shutil
import sys
import tempfile
import time
import unittest

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, TESTS_DIR)
import _api_support  # noqa: E402,F401 - puts bin/ on sys.path
from aspec_platform import mesh_view, traces, views  # noqa: E402
from test_traces import hook_rows  # noqa: E402


class GalaxyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        metrics = os.path.join(self.tmp, ".agent-spec", "metrics")
        os.makedirs(metrics)
        traces._CACHE.clear()
        with open(os.path.join(metrics, "events.jsonl"), "w") as fh:
            for r in hook_rows(t0=int(time.time() * 1000)):
                fh.write(json.dumps(r) + "\n")

    def test_files_that_entered_the_chat_with_how_and_size(self):
        g = views.session_galaxy(self.tmp, None, "conv-1")
        kinds = {n["kind"] for n in g["nodes"]}
        self.assertTrue({"chat", "request", "file"} <= kinds)
        f = next(n for n in g["nodes"] if n["kind"] == "file" and "a.py" in n["label"])
        # the fixture's /p/a.py does not exist and the hook recorded no size: unsized, not a measured 0
        self.assertEqual((f["how"], f["trace_id"], f["sized"]), ("whole", "gen-1", False))
        self.assertGreaterEqual(g["totals"]["unsized"], 1)
        self.assertTrue(f["span_id"])
        self.assertEqual(g["totals"]["files"], len([n for n in g["nodes"] if n["kind"] == "file"]))
        self.assertIn({"source": "req:gen-1", "target": f["id"]}, g["links"])
        self.assertIsNone(views.session_galaxy(self.tmp, None, "nope"))

    def test_a_file_on_disk_is_sized_from_its_bytes(self):
        path = os.path.join(self.tmp, "big.py")
        with open(path, "w") as fh:
            fh.write("x" * 4000)
        rows = [r for r in hook_rows(t0=int(time.time() * 1000))]
        for r in rows:
            if r.get("target") == "file_path=/p/a.py":
                r["target"] = path
        with open(os.path.join(self.tmp, ".agent-spec", "metrics", "events.jsonl"), "w") as fh:
            fh.write("".join(json.dumps(r) + "\n" for r in rows))
        traces._CACHE.clear()
        f = next(n for n in views.session_galaxy(self.tmp, None, "conv-1")["nodes"] if n.get("label") == path)
        self.assertEqual((f["sized"], f["tokens"], f["provenance"]), (True, 1000, "measured"))  # a whole read of a file on disk: its stat size

    def test_mesh_graph_keeps_types_and_cross_repo_flags(self):
        gdir = os.path.join(self.tmp, ".agent-spec", "graph")
        os.makedirs(gdir)
        with open(os.path.join(gdir, "mesh-graph.json"), "w") as fh:
            json.dump({"nodes": [{"id": "a:x.py", "repo": "a", "path": "x.py"}, {"id": "b:y.py", "repo": "b", "path": "y.py"}],
                       "edges": [{"source": "a:x.py", "target": "b:y.py", "type": "http", "cross_repo": True},
                                 {"source": "a:x.py", "target": "c:gone.py", "type": "imports"}]}, fh)
        g = mesh_view.graph(self.tmp)
        self.assertEqual(g["repos"], ["a", "b"])
        self.assertEqual(g["edges"], [{"source": "a:x.py", "target": "b:y.py", "type": "http", "cross_repo": True}])
        self.assertFalse(mesh_view.graph(tempfile.mkdtemp())["built"])


if __name__ == "__main__":
    unittest.main()
