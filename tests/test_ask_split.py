"""Ask split into instant retrieval and an on-demand answer: the Ollama probe-once rule, the
Cursor fallback, the trail counts, and the POST /api/ask/answer validation."""
import os
import sys
import time
import unittest
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "bin"))

from aspec_platform import llm, retrieval  # noqa: E402


class AskOllamaProbeOnce(unittest.TestCase):
    def setUp(self):
        self.saved = os.environ.get("AGENT_SPEC_LLM")
        os.environ["AGENT_SPEC_LLM"] = "auto"
        llm.reset_ask()

    def tearDown(self):
        llm.reset_ask()
        if self.saved is None:
            os.environ.pop("AGENT_SPEC_LLM", None)
        else:
            os.environ["AGENT_SPEC_LLM"] = self.saved

    def test_unreachable_ollama_is_probed_once_not_per_question(self):
        with mock.patch.object(llm, "ollama_model", return_value=None) as om, \
                mock.patch.object(llm, "cursor_cli", return_value=None):
            for _ in range(3):
                with self.assertRaises(llm.LLMError):
                    llm.ask_complete("system", "user")
        self.assertEqual(om.call_count, 1, "a missing Ollama costs one probe, not one per question")

    def test_reachable_ollama_answers_first_and_cursor_is_not_called(self):
        with mock.patch.object(llm, "ollama_model", return_value=("http://127.0.0.1:11434", "m")), \
                mock.patch.object(llm, "ollama_complete", return_value={"text": "hi", "model": "ollama:m"}), \
                mock.patch.object(llm, "cursor_complete") as cc:
            out = llm.ask_complete("system", "user")
        self.assertEqual(out["model"], "ollama:m")
        self.assertIsNone(out["fallback_from"])
        cc.assert_not_called()

    def test_failed_ollama_falls_back_to_cursor_and_is_not_retried(self):
        with mock.patch.object(llm, "ollama_model", return_value=("http://127.0.0.1:11434", "m")) as om, \
                mock.patch.object(llm, "ollama_complete", side_effect=llm.LLMError("refused")) as oc, \
                mock.patch.object(llm, "cursor_cli", return_value="/usr/bin/cursor-agent"), \
                mock.patch.object(llm, "cursor_complete", return_value={"text": "ok", "model": "cursor-agent"}):
            first = llm.ask_complete("system", "user")
            second = llm.ask_complete("system", "user")
        self.assertEqual(first["model"], "cursor-agent")
        self.assertIn("ollama: refused", first["fallback_from"], "the page says why Cursor answered")
        self.assertEqual(second["model"], "cursor-agent")
        self.assertEqual(oc.call_count, 1, "a failed Ollama is not tried again on later questions")
        self.assertEqual(om.call_count, 1)

    def test_reset_probes_again(self):
        with mock.patch.object(llm, "ollama_model", return_value=None) as om, \
                mock.patch.object(llm, "cursor_cli", return_value=None):
            llm.ask_status()
            llm.ask_status()
            llm.reset_ask()
            llm.ask_status()
        self.assertEqual(om.call_count, 2, "Retry clears the cached probe; the next status checks again")

    def test_cursor_pinned_never_touches_ollama(self):
        os.environ["AGENT_SPEC_LLM"] = "cursor"
        with mock.patch.object(llm, "ollama_model") as om, \
                mock.patch.object(llm, "cursor_cli", return_value="/usr/bin/cursor-agent"), \
                mock.patch.object(llm, "cursor_complete", return_value={"text": "ok", "model": "cursor-agent"}):
            out = llm.ask_complete("system", "user")
        self.assertEqual(out["model"], "cursor-agent")
        om.assert_not_called()

    def test_none_answers_nothing(self):
        os.environ["AGENT_SPEC_LLM"] = "none"
        with self.assertRaises(llm.LLMError):
            llm.ask_complete("system", "user")


class TrailTest(unittest.TestCase):
    def test_trail_counts_are_measured_and_semantic_is_off_without_embeddings(self):
        result = {"mode": "keyword", "hits": [{"source": "a"}, {"source": "b"}]}
        hits = [{"source": "a", "kind": "code", "matched_by": ["keyword"]},
                {"source": "b", "kind": "code", "matched_by": ["keyword"]},
                {"source": "c", "kind": "doc", "matched_by": ["graph:neighbour"]}]
        graph = [{"path": "c", "role": "neighbour", "dependents": 1}]
        trail = retrieval._trail(result, graph, hits, time.monotonic())
        self.assertEqual(trail["provenance"], "measured")
        self.assertEqual(trail["keyword_hits"], 2)
        self.assertIsNone(trail["semantic_hits"], "embeddings off: the page shows off, not 0")
        self.assertEqual(trail["graph_added"], 1)
        self.assertEqual(trail["graph_neighbours"], 1)
        self.assertEqual(trail["graph_matched"], 0)
        self.assertEqual(trail["index_sources"], 3)
        self.assertEqual(trail["by_kind"], {"code": 2, "doc": 1})

    def test_trail_counts_semantic_hits_when_hybrid(self):
        result = {"mode": "hybrid", "hits": []}
        hits = [{"source": "a", "kind": "code", "matched_by": ["keyword", "semantic"]},
                {"source": "b", "kind": "code", "matched_by": ["semantic"]}]
        self.assertEqual(retrieval._trail(result, [], hits, time.monotonic())["semantic_hits"], 2)


if __name__ == "__main__":
    unittest.main()
