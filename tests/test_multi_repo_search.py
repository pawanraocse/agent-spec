#!/usr/bin/env python3
"""Search and ask across the hub's mesh: each repo searched in its own index, hits merged by
rank and tagged with their repo, repos named by id only, the API's `repos` parameter."""
import json
import os
import sys
import unittest
from unittest import mock

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, TESTS_DIR)
from _api_support import ApiCase  # noqa: E402
from aspec_platform import ingest, retrieval, traces  # noqa: E402


def write(root, rel, text):
    path = os.path.join(root, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def index(repo):
    """Build `repo`'s own index at its own path, the way ingest does in that repo."""
    with mock.patch.dict(os.environ, {"AGENT_SPEC_DB": retrieval.repo_db_path(repo), "AGENT_SPEC_CURSOR_STORE": "0"}):
        traces._CACHE.clear()
        ingest.run(repo, ["index"])


class MultiRepoTest(ApiCase):
    def setUp(self):
        super().setUp()
        write(self.project, "src/limiter.py", "class RateLimiter:\n    def allow(self):\n        return True\n")
        with mock.patch.dict(os.environ, {"AGENT_SPEC_CURSOR_STORE": "0"}):
            ingest.run(self.project, ["index"])
        self.api = os.path.join(self.tmp, "orders-api")
        write(self.api, "orders_api/routes.py",
              "def create_order(payload):\n    \"\"\"POST /api/orders: rate limiter guards order creation.\"\"\"\n    return payload\n")
        index(self.api)
        self.bare = os.path.join(self.tmp, "no-index")
        write(self.bare, "x.py", "rate = 1\n")
        mesh = {"version": 1, "repos": [{"repo_id": "orders-api", "path": self.api},
                                        {"repo_id": "no-index", "path": self.bare},
                                        {"repo_id": "gone", "path": os.path.join(self.tmp, "missing")}]}
        write(self.project, ".agent-spec/mesh.json", json.dumps(mesh))

    def test_repo_freshness_reports_age_and_head_drift(self):
        """H-078: each repo's index age and HEAD drift, read from the files, never from git."""
        write(self.api, ".git/HEAD", "ref: refs/heads/main\n")
        write(self.api, ".git/refs/heads/main", "a" * 40 + "\n")
        index(self.api)  # records HEAD = aaaa… in index:last
        fresh = retrieval.repo_freshness(self.api)
        self.assertEqual((fresh["indexed"], fresh["drift"], fresh["stale"], fresh["head"]), (True, False, False, "a" * 12))
        write(self.api, ".git/refs/heads/main", "b" * 40 + "\n")  # a pull moved HEAD
        moved = retrieval.repo_freshness(self.api)
        self.assertEqual((moved["drift"], moved["stale"], moved["current_head"]), (True, True, "b" * 12))
        self.assertIn("HEAD moved", moved["reason"])
        import time
        old = retrieval.repo_freshness(self.api, now=time.time() + 2 * 86400)
        self.assertIn("index older than a day", old["reason"])
        self.assertEqual(retrieval.repo_freshness(self.bare), {"indexed": False, "stale": True, "reason": "no index"})
        repos = {r["repo_id"]: r for r in self.get_json("/api/search/repos")["repos"]}
        self.assertTrue(repos["orders-api"]["freshness"]["drift"])
        self.assertFalse(repos["no-index"]["indexed"])

    def test_rebuild_reindexes_one_repo_and_logs_an_automation_row(self):
        write(self.bare, ".git/HEAD", "c" * 40 + "\n")
        out = retrieval.rebuild_repo(self.project, "no-index", timeout=120)
        self.assertTrue(out["ok"], out["output"])
        self.assertEqual((out["freshness"]["indexed"], out["freshness"]["head"]), (True, "c" * 12))
        with open(os.path.join(self.project, ".agent-spec", "metrics", "automation.jsonl")) as fh:
            row = json.loads(fh.readlines()[-1])
        self.assertEqual((row["name"], row["status"]), ("index-rebuild", "built"))
        with self.assertRaises(ValueError):
            retrieval.rebuild_repo(self.project, "../../etc")

    def test_mesh_repos_lists_the_hub_first_and_skips_missing_paths(self):
        ids = [r["repo_id"] for r in retrieval.mesh_repos(self.project)]
        self.assertEqual(ids, ["hub", "orders-api", "no-index"])

    def test_select_repos_rejects_unknown_ids(self):
        with self.assertRaises(ValueError):
            retrieval.select_repos(self.project, "orders-api,../../etc")

    def test_search_all_repos_merges_hits_with_repo_tags(self):
        data = self.get_json("/api/search?q=rate%20limiter&repos=all")
        repos = {h["repo"] for h in data["hits"]}
        self.assertEqual(repos, {"hub", "orders-api"})
        self.assertTrue(any(h["source"] == "orders_api/routes.py" and h["repo"] == "orders-api" for h in data["hits"]))
        self.assertEqual(len({h["chunk_id"] for h in data["hits"]}), len(data["hits"]))  # ids unique across repos
        self.assertTrue(any("no-index has no index" in w for w in data["warnings"]))

    def test_search_one_repo(self):
        data = self.get_json("/api/search?q=rate%20limiter&repos=orders-api")
        self.assertTrue(data["hits"])
        self.assertEqual({h["repo"] for h in data["hits"]}, {"orders-api"})

    def test_search_across_repos_reads_each_source_from_its_own_index(self):
        data = self.get_json("/api/search?q=rate%20limiter&repos=all")
        self.assertTrue(any(h["source"] == "orders_api/routes.py" for h in data["hits"]))
        conns, _, opened = retrieval.open_repos(retrieval.select_repos(self.project, "all"))
        try:
            block = retrieval._sources_block(conns, data["hits"])
        finally:
            for c in opened:
                c.close()
        self.assertIn("rate limiter guards order creation", block)
        self.assertIn("class RateLimiter", block)

    def test_a_failed_answer_model_is_a_warning_not_a_crash(self):
        """ask() logged the answer even when the model failed and left it None (TypeError)."""
        conns, _, opened = retrieval.open_repos(retrieval.select_repos(self.project, "hub"))
        try:
            with mock.patch.object(retrieval.llm, "spec", return_value=("ollama", "fake")), \
                 mock.patch.object(retrieval.llm, "ask_complete", side_effect=retrieval.llm.LLMError("down")):
                one = retrieval.ask(conns["hub"], self.project, "rate limiter")
                many = retrieval.ask_repos(conns, retrieval.select_repos(self.project, "hub"), "rate limiter",
                                           hub=self.project)
        finally:
            for c in opened:
                c.close()
        for out in (one, many):
            self.assertIsNone(out["answer"])
            self.assertTrue(any("answer model unavailable" in w for w in out["warnings"]))

    def test_phantom_names_are_checked_in_each_repo(self):
        """H-063: a repo-prefixed name is looked up only in that repo's index and files."""
        repos = retrieval.select_repos(self.project, "all")
        conns, _, opened = retrieval.open_repos(repos)
        text = ("[1] `orders-api:orders_api/routes.py` has `create_order`; `hub:orders_api/routes.py` "
                "and `cancel_order` do not exist.")
        try:
            with mock.patch.object(retrieval.llm, "spec", return_value=("ollama", "fake")), \
                 mock.patch.object(retrieval.llm, "ask_complete",
                                   return_value={"text": text, "model": "ollama:fake", "fallback_from": None}):
                out = retrieval.ask_repos(conns, repos, "rate limiter", hub=self.project)
        finally:
            for c in opened:
                c.close()
        self.assertEqual(out["answer"]["phantoms"], ["cancel_order", "hub:orders_api/routes.py"])
        with open(os.path.join(self.project, ".agent-spec", "metrics", "asks.jsonl")) as fh:
            self.assertEqual(json.loads(fh.readlines()[-1])["phantoms"], 2)

    def test_unknown_repo_is_a_400(self):
        status, _, _ = self.request("/api/search?q=x&repos=nope")
        self.assertEqual(status, 400)

    def test_without_repos_search_stays_on_the_hub(self):
        data = self.get_json("/api/search?q=rate%20limiter")
        self.assertTrue(data["hits"])
        self.assertFalse(any("repo" in h for h in data["hits"]))

    def test_repo_list_route(self):
        data = self.get_json("/api/search/repos")
        self.assertEqual([(r["repo_id"], r["indexed"]) for r in data["repos"]],
                         [("hub", True), ("orders-api", True), ("no-index", False)])


if __name__ == "__main__":
    unittest.main()
