#!/usr/bin/env python3
"""Tests for Context Explorer data readers, golden v2 tree parsing, JSONL fallback, and API guards."""
from __future__ import annotations

import http.client
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, TESTS_DIR)
sys.path.insert(0, os.path.join(os.path.dirname(TESTS_DIR), "bin"))
from _api_support import ApiCase  # noqa: E402
from aspec_platform import context_budget, context_explorer_view, cursor_sessions, db, ingest, ollama  # noqa: E402

FIXTURES = os.path.join(TESTS_DIR, "fixtures")


def make_vscdb(composers: dict, bubbles: dict | None = None):
    d = tempfile.mkdtemp()
    db_path = os.path.join(d, "state.vscdb")
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE cursorDiskKV (key TEXT PRIMARY KEY, value BLOB)")
    for cid, data in composers.items():
        conn.execute("INSERT INTO cursorDiskKV VALUES (?, ?)", (f"composerData:{cid}", json.dumps(data)))
    for key, bdata in (bubbles or {}).items():
        conn.execute("INSERT INTO cursorDiskKV VALUES (?, ?)", (key, json.dumps(bdata)))
    conn.commit()
    conn.close()
    return d, db_path


class CursorContextReaderTest(unittest.TestCase):
    def test_parse_breakdown_and_golden_v2_parity(self):
        golden = json.load(open(os.path.join(FIXTURES, "context_explorer_v2.json"), encoding="utf-8"))
        fallback_blob = json.load(open(os.path.join(FIXTURES, "context_explorer_fallback.json"), encoding="utf-8"))
        sub_blob = {"composerId": "conv-sub-1", "isSubagent": True, "subagentTypeName": "agent-spec-search",
                    "contextTokensUsed": 4200, "contextTokenLimit": 200000}
        fresh_blob = {"composerId": "conv-fresh", "contextTokensUsed": 18200, "contextTokenLimit": 200000}

        tmp, db_path = make_vscdb(
            {
                "conv-v2-golden": golden,
                "conv-partial-fallback": fallback_blob["composer"],
                "conv-sub-1": sub_blob,
                "conv-fresh": fresh_blob,
            },
            bubbles=fallback_blob["bubbles"],
        )
        self.addCleanup(shutil.rmtree, tmp, True)

        usage = cursor_sessions.context_usage(path=db_path)
        detail = cursor_sessions.composer_context_data("conv-v2-golden", path=db_path)
        self.assertIsNotNone(detail)
        self.assertEqual(detail["used"], usage["by_id"]["conv-v2-golden"]["used"])
        self.assertEqual(detail["breakdown"], usage["by_id"]["conv-v2-golden"]["breakdown"])
        self.assertEqual(detail["limit"], 200000)
        self.assertFalse(detail["is_subagent"])
        self.assertGreater(len((detail["tree"] or {}).get("nodes") or []), 20)

        # Shared fixed_tokens / floor parity
        expected_fixed = context_budget.fixed_tokens(detail["breakdown"])
        self.assertEqual(expected_fixed, 994 + 3200 + 5400 + 1200 + 900 + 706)
        self.assertEqual(detail["machine_floor"], expected_fixed)

        # Subagent is readable by ID, marked is_subagent=True, yet skipped by context_usage()
        self.assertNotIn("conv-sub-1", usage["by_id"])
        sub_detail = cursor_sessions.composer_context_data("conv-sub-1", path=db_path)
        self.assertIsNotNone(sub_detail)
        self.assertTrue(sub_detail["is_subagent"])

        # Partial tree + empty fullConversationHeadersOnly triggers ordered + redacted bubble fallback
        fb = cursor_sessions.composer_context_data("conv-partial-fallback", path=db_path)
        self.assertIsNotNone(fb)
        self.assertEqual(len(fb["bubbles"]), 3)
        self.assertEqual(fb["bubbles"][0]["type"], 1)  # b1 (10:00:01) sorted before b2 (10:00:05)
        self.assertEqual(fb["bubbles"][1]["tool"]["name"], "Read")
        joined = json.dumps(fb["bubbles"])
        self.assertNotIn("secretvalue12345", joined)


class ContextExplorerViewTest(unittest.TestCase):
    def setUp(self):
        env = mock.patch.dict(os.environ, {"AGENT_SPEC_CURSOR_CLI": ""})  # no real cursor-agent in tests
        env.start()
        self.addCleanup(env.stop)
        self.golden = json.load(open(os.path.join(FIXTURES, "context_explorer_v2.json"), encoding="utf-8"))
        self.fb = json.load(open(os.path.join(FIXTURES, "context_explorer_fallback.json"), encoding="utf-8"))
        self.tmp, self.vscdb = make_vscdb(
            {
                "conv-v2-golden": self.golden,
                "conv-partial-fallback": self.fb["composer"],
                "conv-sub-1": {"composerId": "conv-sub-1", "isSubagent": True, "contextTokensUsed": 4200, "contextTokenLimit": 200000},
            },
            bubbles=self.fb["bubbles"],
        )
        self.project = os.path.join(self.tmp, "proj")
        os.makedirs(os.path.join(self.project, ".cursor", "rules"), exist_ok=True)
        with open(os.path.join(self.project, ".cursor", "rules", "big-rule.mdc"), "w", encoding="utf-8") as fh:
            fh.write("---\nalwaysApply: true\n---\n" + ("rule detail line\n" * 600))
        self.troot = os.path.join(self.tmp, "transcripts")
        os.makedirs(os.path.join(self.troot, "conv-partial-fallback"), exist_ok=True)
        shutil.copyfile(
            os.path.join(FIXTURES, "transcripts", "fallback_turns.jsonl"),
            os.path.join(self.troot, "conv-partial-fallback", "conv-partial-fallback.jsonl"),
        )
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_full_v2_tree_and_shared_budget_math(self):
        with mock.patch.object(ingest, "transcript_root", return_value=self.troot):
            res = context_explorer_view.build(self.project, None, "conv-v2-golden", store_path=self.vscdb)
        self.assertIsNotNone(res)
        self.assertEqual(len(res["categories"]), 8)
        cat_ids = [c["id"] for c in res["categories"]]
        self.assertEqual(cat_ids[0], "system_prompt")
        self.assertEqual(cat_ids[-1], "conversation")
        hdr = res["header"]
        self.assertGreater(hdr["tokens_used"], 0)
        self.assertGreater(hdr["fixed_tokens"], 0)
        self.assertEqual(hdr["fixed_tokens"], res["budget"]["floor"])
        self.assertEqual(res["turns_estimator"], "cursor_tree")
        self.assertGreaterEqual(len(res["turns_chart"]), 1)
        self.assertEqual(res["turns_chart"][0]["estimator"], "cursor_tree")
        self.assertFalse(res["truncated"])

    def test_jsonl_fallback_turns_redaction_and_workspace_rules_scan(self):
        with mock.patch.object(ingest, "transcript_root", return_value=self.troot):
            res = context_explorer_view.build(self.project, None, "conv-partial-fallback", store_path=self.vscdb)
        self.assertIsNotNone(res)
        self.assertEqual(res["turns_estimator"], "chars_div_4")
        self.assertEqual(len(res["turns_chart"]), 1)
        t1 = res["turns_chart"][0]
        self.assertEqual(t1["estimator"], "chars_div_4")
        self.assertEqual(t1["provenance"], "estimated")
        self.assertGreater(t1["tool_result_tokens"], 0)

        rules_cat = next(c for c in res["categories"] if c["id"] == "rules")
        self.assertEqual(rules_cat["estimator"], "workspace_scan")
        self.assertTrue(rules_cat["children"])
        self.assertNotIn("secretvalue12345", json.dumps(res))

    def test_ordered_bubble_fallback_without_jsonl(self):
        empty_troot = os.path.join(self.tmp, "empty_troot")
        os.makedirs(empty_troot, exist_ok=True)
        with mock.patch.object(ingest, "transcript_root", return_value=empty_troot):
            res = context_explorer_view.build(self.project, None, "conv-partial-fallback", store_path=self.vscdb)
        self.assertIsNotNone(res)
        self.assertEqual(res["turns_estimator"], "chars_div_4")
        conv = next(c for c in res["categories"] if c["id"] == "conversation")
        self.assertEqual(len(conv["children"]), 1)
        self.assertGreaterEqual(len(conv["children"][0]["children"]), 2)
        self.assertNotIn("secretvalue12345", json.dumps(res))

    def test_db_requests_only_fallback_and_missing_session(self):
        dbp = os.path.join(self.tmp, "p.db")
        conn = db.open_ready(dbp)
        conn.executescript("""
            INSERT INTO requests (request_id, session_id, ordinal, prompt_redacted, status, started, tokens_input, tokens_output, tokens_cache_read)
              VALUES ('R-only-1', 'db-only-sess', 1, 'optimize context budget please', 'success', '2026-12-01T10:00:00Z', 12000, 300, 1000);
            INSERT INTO steps (step_id, request_id, ordinal, kind, name, bytes_in, whole_file)
              VALUES ('ST-1', 'R-only-1', 1, 'tool', 'Read', 24000, 1);
        """)
        conn.commit()
        try:
            with mock.patch.object(ingest, "transcript_root", return_value=self.tmp):
                res = context_explorer_view.build(self.project, conn, "db-only-sess", store_path=os.path.join(self.tmp, "missing.vscdb"))
                missing = context_explorer_view.build(self.project, conn, "unknown-sess", store_path=os.path.join(self.tmp, "missing.vscdb"))
        finally:
            conn.close()
        self.assertIsNotNone(res)
        self.assertIsNone(missing)
        self.assertEqual(res["turns_estimator"], "chars_div_4")
        self.assertEqual(len(res["turns_chart"]), 1)
        self.assertGreater(res["turns_chart"][0]["tool_result_tokens"], 1000)

    def test_node_cap_truncation(self):
        with mock.patch.object(ingest, "transcript_root", return_value=self.troot):
            res = context_explorer_view.build(self.project, None, "conv-v2-golden", store_path=self.vscdb, node_cap=20)
        self.assertIsNotNone(res)
        self.assertTrue(res["truncated"])
        self.assertGreater(res["total_nodes"], 20)

    def test_explain_turn_fallback_and_mocked_ollama(self):
        with mock.patch.object(ingest, "transcript_root", return_value=self.troot), \
                mock.patch.object(context_explorer_view, "_resolve_chat_model", return_value=None):
            fb = context_explorer_view.explain_turn(self.project, None, "conv-v2-golden", 1, store_path=self.vscdb)
        self.assertEqual(fb["mode"], "fallback")
        self.assertTrue(fb["diagnosis"]["top_offenders"])
        self.assertIn("Turn 1", fb["fallback_prompt"])

        fake_resp = {"message": {"content": "<think>hidden chain</think>\n- **Summary**: Checked plan.\n- **Spike**: Large output.\n- **Fix**: Slice files."}}
        with mock.patch.object(ingest, "transcript_root", return_value=self.troot), \
                mock.patch.object(context_explorer_view, "_resolve_chat_model", return_value=("http://127.0.0.1:11434", "qwen2.5:7b")), \
                mock.patch.object(ollama, "chat_json", return_value=fake_resp):
            ai = context_explorer_view.explain_turn(self.project, None, "conv-v2-golden", 1, store_path=self.vscdb)
        self.assertEqual(ai["mode"], "ollama")
        self.assertEqual(ai["model"], "ollama:qwen2.5:7b")
        self.assertNotIn("<think>", ai["explanation"])
        self.assertIn("Summary", ai["explanation"])

        # cursor-agent explains first; when it fails, Ollama answers and the reason is labelled.
        with mock.patch.object(ingest, "transcript_root", return_value=self.troot), \
                mock.patch.object(context_explorer_view.llm, "cursor_cli", return_value="/x/cursor-agent"), \
                mock.patch.object(context_explorer_view.llm, "cursor_complete",
                                  return_value={"text": "- Summary: from Cursor", "model": "cursor-agent"}):
            cur = context_explorer_view.explain_turn(self.project, None, "conv-v2-golden", 1, store_path=self.vscdb)
        self.assertEqual((cur["mode"], cur["model"]), ("cursor", "cursor-agent"))
        with mock.patch.object(ingest, "transcript_root", return_value=self.troot), \
                mock.patch.object(context_explorer_view.llm, "cursor_cli", return_value="/x/cursor-agent"), \
                mock.patch.object(context_explorer_view.llm, "cursor_complete",
                                  side_effect=context_explorer_view.llm.LLMError("Cursor usage limit reached")), \
                mock.patch.object(context_explorer_view, "_resolve_chat_model", return_value=("http://127.0.0.1:11434", "qwen2.5:7b")), \
                mock.patch.object(ollama, "chat_json", return_value=fake_resp):
            fb2 = context_explorer_view.explain_turn(self.project, None, "conv-v2-golden", 1, store_path=self.vscdb)
        self.assertEqual(fb2["mode"], "ollama")
        self.assertEqual(fb2["fallback_from"], "cursor-agent: Cursor usage limit reached")

        # Populated fullConversationHeadersOnly path + explain_turn build cap coverage
        hdr_tmp, hdr_db = make_vscdb(
            {
                "conv-hdr": {
                    "composerId": "conv-hdr",
                    "contextTokensUsed": 5000,
                    "contextTokenLimit": 200000,
                    "fullConversationHeadersOnly": [{"bubbleId": "h1"}, {"bubbleId": "h2"}],
                }
            },
            bubbles={
                "bubbleId:conv-hdr:h1": {"type": 1, "text": "hello header flow"},
                "bubbleId:conv-hdr:h2": {"type": 2, "text": "hi back"},
            },
        )
        self.addCleanup(shutil.rmtree, hdr_tmp, True)
        hdr_res = cursor_sessions.composer_context_data("conv-hdr", path=hdr_db)
        self.assertEqual([b["text"] for b in hdr_res["bubbles"]], ["hello header flow", "hi back"])


class ContextExplorerHttpTest(ApiCase):
    def post_json(self, path, payload, token=True, ctype="application/json"):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.putrequest("POST", path, skip_host=True)
        conn.putheader("Host", f"127.0.0.1:{self.port}")
        if token is True:
            conn.putheader("X-Agent-Spec-Token", self.token)
        elif token:
            conn.putheader("X-Agent-Spec-Token", token)
        conn.putheader("Content-Type", ctype)
        raw = json.dumps(payload).encode("utf-8") if not isinstance(payload, (bytes, str)) else (payload if isinstance(payload, bytes) else payload.encode("utf-8"))
        conn.putheader("Content-Length", str(len(raw)))
        conn.endheaders()
        conn.send(raw)
        resp = conn.getresponse()
        out = (resp.status, json.loads(resp.read().decode("utf-8") or "{}"))
        conn.close()
        return out

    def test_get_context_works_without_platform_db_and_validates_id(self):
        golden = json.load(open(os.path.join(FIXTURES, "context_explorer_v2.json"), encoding="utf-8"))
        tmp_v, vscdb = make_vscdb({"conv-v2-golden": golden})
        self.addCleanup(shutil.rmtree, tmp_v, True)
        # A real Cursor/User layout named by AGENT_SPEC_CURSOR_USER_DIR, so the test reads this
        # store alone. Patching global_vscdb() was not enough: with no Cursor installed (CI,
        # a redirected HOME) store_dirs() is empty and the lookup never reaches it.
        user_dir = os.path.join(tmp_v, "User")
        os.makedirs(os.path.join(user_dir, "globalStorage"))
        os.replace(vscdb, os.path.join(user_dir, "globalStorage", "state.vscdb"))
        store_env = {cursor_sessions.USER_DIR_ENV: user_dir}
        # Remove platform.db to prove null-DB fallback still serves store-only sessions!
        if os.path.exists(self.dbpath):
            os.unlink(self.dbpath)

        with mock.patch.dict(os.environ, {"AGENT_SPEC_CURSOR_STORE": "1", **store_env}):
            os.environ.pop(cursor_sessions.IMPORTS_ENV, None)  # restored by patch.dict
            st, _, raw = self.request("/api/sessions/conv-v2-golden/context")
            st_nf, _, _ = self.request("/api/sessions/nonexistent-id/context")
            st_bad, _, _ = self.request("/api/sessions/-bad/context")
        self.assertEqual(st, 200)
        body = json.loads(raw.decode("utf-8"))
        self.assertEqual(body["session_id"], "conv-v2-golden")
        self.assertEqual(len(body["categories"]), 8)
        self.assertEqual(st_nf, 404)
        self.assertEqual(st_bad, 400)

        with mock.patch.dict(os.environ, {"AGENT_SPEC_CURSOR_STORE": "0", **store_env}):
            st_off, _, _ = self.request("/api/sessions/conv-v2-golden/context")
        self.assertEqual(st_off, 404)

    def test_post_explain_turn_security_and_validation(self):
        self.assertEqual(self.post_json("/api/sessions/S1/explain-turn", {"turn": 1}, token=False)[0], 401)
        self.assertEqual(self.post_json("/api/sessions/S1/explain-turn", {"turn": 1}, ctype="text/plain")[0], 415)
        self.assertEqual(self.post_json("/api/sessions/S1/explain-turn", {"turn": True})[0], 400)
        self.assertEqual(self.post_json("/api/sessions/S1/explain-turn", {"turn": -1})[0], 400)
        self.assertEqual(self.post_json("/api/sessions/S1/explain-turn", {"turn": 501})[0], 400)
        self.assertEqual(self.post_json("/api/sessions/S1/explain-turn", {"turn": 99})[0], 404)

        with mock.patch.object(context_explorer_view, "_resolve_chat_model", return_value=None):
            st, body = self.post_json("/api/sessions/S1/explain-turn", {"turn": 1})
        self.assertEqual(st, 200)
        self.assertEqual(body["mode"], "fallback")
        self.assertEqual(body["turn"], 1)
        self.assertIn("diagnosis", body)


if __name__ == "__main__":
    unittest.main()
