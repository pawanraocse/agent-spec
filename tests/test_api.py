#!/usr/bin/env python3
"""Tests for the dashboard JSON API (D-020): read-only endpoints over a seeded platform.db.

Run: python3 tests/test_api.py
"""
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _api_support import REPO_DIR, ApiCase  # noqa: E402


class ApiTest(ApiCase):
    def test_health_reports_schema_and_counts(self):
        data = self.get_json("/api/health")
        self.assertEqual(data["ok"], True)
        self.assertGreaterEqual(data["schema"], 1)
        self.assertEqual(data["rows"]["requests"], 2)
        self.assertEqual(data["rows"]["tasks"], 2)

    def test_runs_list_newest_first_with_token_totals(self):
        data = self.get_json("/api/runs")
        ids = [r["request_id"] for r in data["runs"]]
        self.assertEqual(ids, ["R2", "R1"])
        r1 = data["runs"][1]
        self.assertEqual(r1["tokens_total"], 150)
        self.assertEqual(r1["step_count"], 2)

    def test_runs_filter_by_status_and_limit(self):
        data = self.get_json("/api/runs?status=failed")
        self.assertEqual([r["request_id"] for r in data["runs"]], ["R2"])
        data = self.get_json("/api/runs?limit=1")
        self.assertEqual(len(data["runs"]), 1)

    def test_run_detail_has_ordered_steps(self):
        data = self.get_json("/api/runs/R1")
        self.assertEqual(data["run"]["request_id"], "R1")
        self.assertEqual([s["name"] for s in data["steps"]], ["Read", "agent-spec-implement"])

    def test_unknown_run_is_404_json(self):
        status, headers, body = self.request("/api/runs/NOPE")
        self.assertEqual(status, 404)
        self.assertIn("application/json", headers["content-type"])

    def test_sql_injection_in_params_is_inert(self):
        data = self.get_json("/api/runs?status=%27%3B%20DROP%20TABLE%20requests%3B--")
        self.assertEqual(data["runs"], [])
        self.assertEqual(self.get_json("/api/health")["rows"]["requests"], 2)

    def test_missing_database_gives_503_not_traceback(self):
        os.remove(self.dbpath)
        status, _, body = self.request("/api/health")
        self.assertEqual(status, 503)
        self.assertNotIn(b"Traceback", body)

    def test_index_served_with_token_and_has_no_external_urls(self):
        dist = os.path.join(REPO_DIR, "bin", "aspec_platform", "ui", "dist", "index.html")
        if not os.path.isfile(dist):
            self.skipTest("ui dist not built; run: (cd ui-src && npm run build)")
        status, headers, body = self.request("/?token=%s" % self.token, token=False)
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers["content-type"])
        self.assertIsNone(re.search(rb"(?:src|href)=[\"']https?://", body))

    def test_server_module_imports_stdlib_only(self):
        with open(os.path.join(REPO_DIR, "bin", "aspec_platform", "serve.py"), encoding="utf-8") as fh:
            text = fh.read()
        mods = set(re.findall(r"^(?:from|import)\s+([A-Za-z_][\w]*)", text, re.M))
        allowed = set(sys.stdlib_module_names) if hasattr(sys, "stdlib_module_names") else None
        local = {"common", "db", "aspec_platform"}
        for mod in mods - local - {"__future__"}:
            if allowed is not None:
                self.assertIn(mod, allowed, mod)
            self.assertNotIn(mod, {"flask", "fastapi", "requests", "uvicorn", "aiohttp"})


    def test_v2_index_injects_aspec_token_meta(self):
        dist = os.path.join(REPO_DIR, "bin", "aspec_platform", "ui", "dist", "index.html")
        if not os.path.isfile(dist):
            self.skipTest("ui dist not built; run: (cd ui-src && npm run build)")
        status, _, body = self.request("/?token=%s" % self.token, token=False)
        self.assertEqual(status, 200)
        self.assertIn(b'name="aspec-token"', body)
        self.assertIn(self.token.encode(), body)

    def test_spa_fallback_serves_index_on_client_route(self):
        dist = os.path.join(REPO_DIR, "bin", "aspec_platform", "ui", "dist", "index.html")
        if not os.path.isfile(dist):
            self.skipTest("ui dist not built; run: (cd ui-src && npm run build)")
        status, headers, body = self.request("/sessions")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers.get("content-type", ""))
        self.assertIn(b'id="root"', body)

    def test_status_bar_endpoint(self):
        data = self.get_json("/api/status_bar")
        self.assertIn("graph", data)
        self.assertIn("hooks", data)
        self.assertIn("doctor", data)
        self.assertIn("active_jobs", data)

    def test_graph_endpoints_work_without_database_and_validate_inputs(self):
        import json as _json
        gdir = os.path.join(self.project, ".agent-spec", "graph")
        os.makedirs(gdir, exist_ok=True)
        with open(os.path.join(self.project, "app.py"), "w", encoding="utf-8") as fh:
            fh.write("def main():\n    return 1\n")
        with open(os.path.join(gdir, "knowledge-graph.json"), "w", encoding="utf-8") as fh:
            _json.dump({
                "version": "5.3",
                "stats": {"files": 1, "internal_edges": 0, "languages": {"python": 1}, "layers": {"util": 1}},
                "nodes": [{"id": "app.py", "type": "file", "path": "app.py", "lang": "python", "layer": "util"}],
                "edges": [],
                "symbols": [{"id": "app.py::main", "type": "symbol", "kind": "function", "file": "app.py", "line": 1}],
                "calls": [],
                "external": [],
            }, fh)

        # Even when platform.db is missing, /api/graph* must remain available (read from disk)
        os.remove(self.dbpath)
        g = self.get_json("/api/graph?include=all")
        self.assertTrue(g["built"])
        self.assertEqual(g["symbols_count"], 1)
        self.assertIn("pipeline", g)

        s = self.get_json("/api/graph/search?q=main&kind=symbol")
        self.assertEqual(len(s["hits"]), 1)
        self.assertEqual(s["hits"][0]["file"], "app.py")

        n = self.get_json("/api/graph/node?file=app.py")
        self.assertEqual(n["node"]["id"], "app.py")
        self.assertIn("token_proof", n)

        self.assertEqual(self.request("/api/graph/search?kind=bad")[0], 400)
        self.assertEqual(self.request("/api/graph/node")[0], 400)
        self.assertEqual(self.request("/api/graph/node?file=missing.py")[0], 404)
        self.assertEqual(self.request("/api/graph/search?q=app", method="POST")[0], 405)
        self.assertEqual(self.request("/api/graph/search?q=app", token=False)[0], 401)
        # /api/ask* routes are removed in favor of /index + /api/search + /api/graph/search
        self.assertEqual(self.request("/api/ask?q=app")[0], 404)
        self.assertEqual(self.request("/api/ask/answer", method="POST")[0], 405)
        ctx = self.get_json("/api/graph/search?q=app&mode=context")
        self.assertIn("pack_text", ctx)
        self.assertIn("edges", ctx)

    def test_today_and_cursor_workspaces_without_db(self):
        os.remove(self.dbpath)
        ws = self.get_json("/api/cursor/workspaces")
        self.assertIn("workspaces", ws)
        self.assertIn("total_sessions", ws)
        today = self.get_json("/api/today")
        self.assertIn("value", today)
        self.assertIn("attention", today)

    def test_session_detail_falls_back_to_cursor_store(self):
        from unittest import mock
        from aspec_platform import cursor_sessions

        sample_cs = {
            "composerId": "cs-fallback-1",
            "contextTokensUsed": 1234,
            "tools": [{"case": "read_file_v2", "status": "completed", "path": "a.py"}],
            "messages": [
                {"role": "user", "text": "hello cursor", "turn": 1},
                {"role": "assistant", "text": "hi", "turn": 1},
            ],
            "evaluation": None,
        }
        with mock.patch.object(cursor_sessions, "get_cursor_session_detail", return_value=sample_cs):
            res = self.get_json("/api/sessions/cs-fallback-1")
        self.assertEqual(res["session_id"], "cs-fallback-1")
        self.assertEqual(res["turns"], 1)
        self.assertEqual(res["story"][0]["prompt"], "hello cursor")

    def test_no_token_mode_allows_direct_loopback_but_keeps_host_and_origin_guards(self):
        import http.client
        import json
        import threading

        dist = os.path.join(REPO_DIR, "bin", "aspec_platform", "ui", "dist", "index.html")
        if not os.path.isfile(dist):
            self.skipTest("ui dist not built; run: (cd ui-src && npm run build)")

        httpd, tok = self.serve.make_server(self.project, "127.0.0.1", 0, require_token=False)
        self.assertIsNone(tok)
        port = httpd.server_address[1]
        t = threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        t.start()
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("GET", "/")
            r_idx = conn.getresponse()
            idx_body = r_idx.read()
            self.assertEqual(r_idx.status, 200)
            self.assertNotIn(b'name="aspec-token"', idx_body)
            self.assertIsNone(r_idx.getheader("Set-Cookie"))
            conn.close()

            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("GET", "/api/runs")
            r_api = conn.getresponse()
            self.assertEqual(r_api.status, 200)
            self.assertEqual([r["request_id"] for r in json.loads(r_api.read())["runs"]], ["R2", "R1"])
            conn.close()

            # DNS rebinding Host guard still rejects non-loopback Host
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.putrequest("GET", "/api/runs", skip_host=True)
            conn.putheader("Host", "evil.example")
            conn.endheaders()
            self.assertEqual(conn.getresponse().status, 403)
            conn.close()

            # Cross-origin POST still rejected
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("POST", "/api/automations", body=b'{"id":"x","enabled":true}',
                         headers={"Content-Type": "application/json", "Origin": "https://evil.example"})
            self.assertEqual(conn.getresponse().status, 403)
            conn.close()
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_cli_serve_no_token_prints_clean_url(self):
        import io
        from unittest import mock

        class FakeServer:
            server_address = ("127.0.0.1", 8765)
            def serve_forever(self):
                raise KeyboardInterrupt()
            def server_close(self):
                pass

        sys.path.insert(0, os.path.join(REPO_DIR, "bin"))
        import importlib
        cli = importlib.import_module("agent-spec-platform")
        buf = io.StringIO()
        with mock.patch.object(self.serve, "make_server", return_value=(FakeServer(), None)) as ms, \
             mock.patch.object(self.serve, "start_platform_sync", return_value=None), \
             mock.patch.object(self.serve, "ensure_db", return_value=None), \
             mock.patch("sys.stdout", buf):
            rc = cli.main(["serve", "--project", self.project, "--no-token"])
        self.assertEqual(rc, 0)
        ms.assert_called_once_with(self.project, "127.0.0.1", 8765, token=None, require_token=False)
        self.assertIn("http://127.0.0.1:8765/", buf.getvalue())
        self.assertNotIn("?token=", buf.getvalue())

    def test_source_fingerprint_covers_every_fast_source(self):
        # One path per input each FAST_LIVE source reads in ingest.py, written out by hand so a
        # watch list that drifts from ingest fails here.
        reads = {
            "events": ["metrics/events.jsonl"],
            "memory": ["memory/facts/f1.md", "team-facts/t1.md", "metrics/receipts/r1.json",
                       "metrics/injections.jsonl", "memory/links.json"],
            "graph": ["graph/stats-history.jsonl"],
            "gates": ["sdlc/STATE.json", "pipeline/p1/STATE.json"],
            "runs": ["runs/r1/run.json", "runs/r1/result.json", "runs/r1/events.jsonl"],
            "experiences": ["experience.jsonl"],
            "quarantine": ["metrics/quarantine.jsonl"],
        }
        self.assertEqual(sorted(reads), sorted(self.serve.FAST_LIVE))
        spec = os.path.join(self.project, ".agent-spec")
        self.assertEqual(self.serve._source_fingerprint(self.project), self.serve._source_fingerprint(self.project))
        for source, rels in reads.items():
            for rel in rels:
                path = os.path.join(spec, *rel.split("/"))
                os.makedirs(os.path.dirname(path), exist_ok=True)
                for content in ("{}\n", '{"changed": true}\n'):  # create, then rewrite in place
                    with self.subTest(source=source, path=rel, content=content):
                        before = self.serve._source_fingerprint(self.project)
                        with open(path, "w", encoding="utf-8") as fh:
                            fh.write(content)
                        self.assertNotEqual(before, self.serve._source_fingerprint(self.project))

    def test_ingest_failsoft_logs_source_error_once(self):
        import io
        from unittest import mock
        from aspec_platform import ingest
        self.serve._SYNC_WARNED.clear()
        err = io.StringIO()
        with mock.patch.object(ingest, "run", side_effect=[{"memory": {"errors": 2}}, {"memory": {"errors": 3}}]), \
             mock.patch("sys.stderr", err):
            self.serve._ingest_failsoft(self.project, ["memory"])
            self.serve._ingest_failsoft(self.project, ["memory"])
        self.assertEqual(err.getvalue().count("dashboard sync memory reported"), 1)


if __name__ == "__main__":
    unittest.main()
