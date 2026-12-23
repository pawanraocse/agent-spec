#!/usr/bin/env python3
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "bin"))
from aspec_platform import platform_data  # noqa: E402


def _make_sample_project():
    root = tempfile.mkdtemp()
    gdir = os.path.join(root, ".agent-spec", "graph")
    os.makedirs(gdir)
    os.makedirs(os.path.join(root, "src"))
    with open(os.path.join(root, "src", "api.py"), "w", encoding="utf-8") as fh:
        fh.write("from src.svc import compute_plan\n\n\ndef handle_graph():\n    return compute_plan()\n" + ("# pad\n" * 80))
    with open(os.path.join(root, "src", "svc.py"), "w", encoding="utf-8") as fh:
        fh.write("def compute_plan():\n    return 42\n" + ("# svc\n" * 80))
    graph = {
        "version": "5.3",
        "stack": "Python (FastAPI)",
        "stats": {
            "files": 2,
            "internal_edges": 1,
            "integration_edges": 1,
            "external_packages": 1,
            "cycles": 0,
            "services": 1,
            "endpoints": 1,
            "topics": 1,
            "layer_violations": 0,
            "languages": {"python": 2},
            "layers": {"controller": 1, "service": 1},
        },
        "services": {"src": "core-api"},
        "layer_violations": [],
        "topics": {"graph.rebuilt": {"producers": ["src/svc.py"], "consumers": ["src/api.py"]}},
        "conventions": {"tests": "pytest"},
        "nodes": [
            {"id": "src/api.py", "type": "file", "path": "src/api.py", "lang": "python",
             "layer": "controller", "service": "core-api", "endpoints": ["/api/graph"], "routes": ["GET /api/graph"]},
            {"id": "src/svc.py", "type": "file", "path": "src/svc.py", "lang": "python",
             "layer": "service", "service": "core-api", "endpoints": [], "routes": []},
            {"id": "bin/run.py", "type": "file", "path": "bin/run.py", "lang": "python",
             "layer": "unknown", "service": None, "endpoints": [], "routes": []},
        ],
        "edges": [
            {"source": "src/api.py", "target": "src/svc.py", "type": "imports"},
            {"source": "src/svc.py", "target": "src/api.py", "type": "message", "detail": "topic:graph.rebuilt"},
            {"source": "src/api.py", "target": "bin/run.py", "type": "invokes", "detail": ".agent-spec/bin/run.py"},
        ],
        "symbols": [
            {"id": "src/api.py::handle_graph", "type": "symbol", "kind": "function", "file": "src/api.py", "line": 4},
            {"id": "src/svc.py::compute_plan", "type": "symbol", "kind": "function", "file": "src/svc.py", "line": 1},
        ],
        "calls": [
            {"source": "src/api.py::handle_graph", "target": "src/svc.py::compute_plan", "type": "calls"},
        ],
        "external": [["json", 2]],
        "unresolved_imports": {},
    }
    with open(os.path.join(gdir, "knowledge-graph.json"), "w", encoding="utf-8") as fh:
        json.dump(graph, fh)
    with open(os.path.join(gdir, ".status.json"), "w", encoding="utf-8") as fh:
        json.dump({"state": "ok", "duration_ms": 18, "reparsed": 1, "files": 2}, fh)
    return root


class PlatformDataTest(unittest.TestCase):
    def test_graph_overview_search_and_node_detail(self):
        proj = _make_sample_project()
        self.addCleanup(shutil.rmtree, proj, True)

        # Null-DB resilience: conn=None still serves full graph + pipeline metadata
        ov = platform_data.api_graph(proj, None, include="all")
        self.assertTrue(ov["built"])
        self.assertEqual(ov["symbols_count"], 2)
        self.assertEqual(ov["calls_count"], 1)
        self.assertEqual(len(ov["edges"]), 2)
        self.assertEqual(ov["pipeline"]["parser_breakdown"]["ast_files"], 2)
        self.assertEqual(len(ov["pipeline"]["stages"]), 5)

        # Instant find across files, symbols, endpoints, topics
        res_sym = platform_data.api_graph_search(proj, "compute_plan", kind="symbol")
        self.assertEqual(res_sym["hits"][0]["id"], "src/svc.py::compute_plan")
        res_ep = platform_data.api_graph_search(proj, "/api/graph", kind="endpoint")
        self.assertEqual(res_ep["hits"][0]["file"], "src/api.py")
        res_topic = platform_data.api_graph_search(proj, "graph.rebuilt", kind="topic")
        self.assertEqual(res_topic["hits"][0]["label"], "graph.rebuilt")

        # Task context pack mode with measured token proof (scores the graph once, not twice)
        from unittest import mock
        from aspec_platform import graph_view
        cli_mod = graph_view.graphify_cli()
        with mock.patch.object(cli_mod, "_score_files", wraps=cli_mod._score_files) as score_spy:
            ctx = platform_data.api_graph_search(proj, "compute plan controller", mode="context")
        self.assertEqual(score_spy.call_count, 1)
        self.assertGreaterEqual(len(ctx["context_files"]), 1)
        self.assertGreater(ctx["context_files"][0]["score"], 0)
        self.assertGreater(ctx["token_proof"]["raw_bytes"], ctx["token_proof"]["graphify_bytes"])

        # The copied command runs as pasted, quotes and all, and names the files the page shows.
        tricky = 'compute "plan" $HOME controller\'s `id`'
        ctx = platform_data.api_graph_search(proj, tricky, mode="context")
        argv = shlex.split(ctx["cli_command"])
        cli = os.path.join(REPO, "bin", "graphify-cli.py")
        run = subprocess.run([sys.executable, cli] + argv[2:], cwd=proj, capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("=== context for: %s ===" % tricky, run.stdout)
        shown = [ln.strip() for ln in run.stdout.splitlines() if re.match(r"  \S", ln)]
        self.assertEqual(shown[: len(ctx["context_files"])], [f["file"] for f in ctx["context_files"]])

        # Node detail with callers, integration wires, and traversal rejection
        detail = platform_data.api_graph_node(proj, "src/svc.py", depth=3)
        self.assertIsNotNone(detail)
        self.assertEqual(detail["direct_dependents"], ["src/api.py"])
        self.assertEqual(detail["symbols"][0]["callers"][0]["source"], "src/api.py::handle_graph")
        self.assertEqual(detail["integration"][0]["type"], "message")
        self.assertGreater(detail["token_proof"]["reduction_pct"], 0)
        self.assertIsNone(platform_data.api_graph_node(proj, "../../etc/passwd"))

        # Validation guards
        with self.assertRaises(ValueError):
            platform_data.api_graph_search(proj, "x", kind="bogus")
        with self.assertRaises(ValueError):
            platform_data.api_graph_search(proj, "x", mode="bogus")

    def test_graph_view_keeps_invokes_edges(self):
        """H-068: a script run by path is its own edge type, shown and not an orphan."""
        proj = _make_sample_project()
        self.addCleanup(shutil.rmtree, proj, True)
        ov = platform_data.api_graph(proj, None)
        self.assertEqual(ov["invoke_edges"], [{"source": "src/api.py", "target": "bin/run.py", "type": "invokes",
                                               "detail": ".agent-spec/bin/run.py"}])
        self.assertNotIn("bin/run.py", ov["orphans"], "invoked by path is wired")
        self.assertTrue(all(e["type"] == "imports" for e in ov["edges"]), "imports stay in their own list")
        detail = platform_data.api_graph_node(proj, "bin/run.py")
        self.assertEqual([(w["type"], w["direction"], w["other"]) for w in detail["integration"]],
                         [("invokes", "incoming", "src/api.py")])

    def test_graph_cache_invalidates_on_rewrite(self):
        proj = _make_sample_project()
        self.addCleanup(shutil.rmtree, proj, True)
        self.assertEqual(platform_data.api_graph_search(proj, "extra_fn")["hits"], [])
        gpath = os.path.join(proj, ".agent-spec", "graph", "knowledge-graph.json")
        data = json.load(open(gpath, encoding="utf-8"))
        data["symbols"].append({"id": "src/svc.py::extra_fn", "type": "symbol", "kind": "function", "file": "src/svc.py", "line": 9})
        with open(gpath, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        st = os.stat(gpath)
        os.utime(gpath, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))
        hits = platform_data.api_graph_search(proj, "extra_fn", kind="symbol")["hits"]
        self.assertEqual(len(hits), 1)

    def test_gates_structure(self):
        gates = platform_data.api_gates(os.getcwd())
        self.assertIn("current_gate", gates)
        self.assertIn("gates", gates)
        self.assertEqual(len(gates["gates"]), 9)

    def test_nonblocking_doctor_and_hook_coverage_when_cold(self):
        from unittest import mock

        proj = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, proj, True)
        key = os.path.abspath(proj)
        with platform_data._doctor_lock:
            platform_data._doctor_cache.pop(key, None)
        with platform_data._hook_cov_lock:
            platform_data._HOOK_COVERAGE_CACHE.pop(key, None)

        with mock.patch.object(platform_data, "_run_doctor", return_value={"ok": True, "checks": []}) as doc_fn, \
             mock.patch.object(platform_data, "_compute_hook_coverage", return_value={"registered": 1, "fired": 1, "missing": [], "hints": {}, "failing_now": 0, "failing_events": [], "action_needed": False, "fix": ""}):
            doc = platform_data.api_doctor(proj, wait=False)
            self.assertTrue(doc.get("pending"))
            cov = platform_data._hook_coverage(proj, wait=False)
            self.assertIsNone(cov)
            # Wait briefly for background threads to populate caches
            for _ in range(40):
                with platform_data._doctor_lock:
                    d_ready = key in platform_data._doctor_cache
                with platform_data._hook_cov_lock:
                    h_ready = key in platform_data._HOOK_COVERAGE_CACHE
                if d_ready and h_ready:
                    break
                platform_data.time.sleep(0.02)
            self.assertFalse(platform_data.api_doctor(proj, wait=False).get("pending"))
            self.assertEqual(platform_data._hook_coverage(proj, wait=False)["fired"], 1)
            self.assertEqual(doc_fn.call_count, 1)



if __name__ == "__main__":
    unittest.main()
