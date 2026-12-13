"""llm.py: cursor-agent answers first, the local Ollama is the fallback, and the chain is labelled."""
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(TESTS_DIR, "..", "bin"))
from aspec_platform import llm  # noqa: E402

ENV_KEYS = ("AGENT_SPEC_LLM", "AGENT_SPEC_CURSOR_CLI", "AGENT_SPEC_OLLAMA_MODEL")

# A stand-in cursor-agent: records its argv and cwd, then answers or fails as FAKE_MODE says.
FAKE = r'''#!/usr/bin/env python3
import json, os, sys
log = os.environ["FAKE_LOG"]
with open(log, "a") as fh:
    fh.write(json.dumps({"argv": sys.argv[1:], "cwd": os.getcwd()}) + "\n")
mode = os.environ.get("FAKE_MODE", "ok")
if mode == "limit":
    sys.stderr.write("ActionRequiredError: You've hit your usage limit Get Cursor Pro for more Agent usage\n")
    sys.exit(1)
if mode == "is_error":
    print(json.dumps({"type": "result", "is_error": True, "result": "Authentication required: not logged in"}))
    sys.exit(0)
print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": "Traces are built in a.py [1]."}))
'''


class LLMChainTest(unittest.TestCase):
    def setUp(self):
        self._saved = {k: os.environ.get(k) for k in ENV_KEYS + ("FAKE_LOG", "FAKE_MODE")}
        for k in ENV_KEYS:
            os.environ.pop(k, None)
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.cli = os.path.join(self.tmp, "cursor-agent")
        with open(self.cli, "w") as fh:
            fh.write(FAKE)
        os.chmod(self.cli, os.stat(self.cli).st_mode | stat.S_IEXEC)
        self.log = os.path.join(self.tmp, "calls.jsonl")
        os.environ.update(AGENT_SPEC_CURSOR_CLI=self.cli, FAKE_LOG=self.log, FAKE_MODE="ok")
        llm.reset()
        self.addCleanup(llm.reset)
        self.addCleanup(self._restore)

    def _restore(self):
        for k, v in self._saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def calls(self):
        if not os.path.exists(self.log):
            return []
        return [json.loads(line) for line in open(self.log)]

    def test_spec_grammar(self):
        for raw, want in (("", ("auto", None)), ("auto", ("auto", None)), ("none", ("none", None)),
                          ("cursor", ("cursor", None)), ("cursor:sonnet-4", ("cursor", "sonnet-4")),
                          ("ollama:qwen3:4b", ("ollama", "qwen3:4b")), ("bogus:x", ("none", None))):
            os.environ["AGENT_SPEC_LLM"] = raw
            self.assertEqual(llm.spec(), want, raw)

    def test_cursor_answers_first_read_only_outside_the_workspace(self):
        with mock.patch.object(llm, "ollama_complete") as oll:
            res = llm.complete("SYSTEM", "Question: where?\nSources:\n[1] a.py\napi_key = sk-live-abcdefghijklmnopqrstuvwxyz0123")
        oll.assert_not_called()
        self.assertEqual(res["text"], "Traces are built in a.py [1].")
        self.assertEqual(res["model"], "cursor-agent")
        self.assertIsNone(res["fallback_from"])
        call = self.calls()[0]
        argv = call["argv"]
        self.assertEqual(argv[:6], ["-p", "--mode", "ask", "--output-format", "json", "--trust"])
        self.assertNotIn("sk-live-abcdefghijklmnopqrstuvwxyz0123", argv[-1], "secrets are redacted before leaving")
        self.assertTrue(os.path.basename(call["cwd"]).startswith("aspec-ask-"), "runs from a scratch dir, not the project")
        self.assertFalse(os.path.exists(call["cwd"]), "scratch dir is removed")

    def test_pinned_cursor_model_is_passed(self):
        os.environ["AGENT_SPEC_LLM"] = "cursor:sonnet-4"
        res = llm.complete("S", "U")
        self.assertEqual(res["model"], "cursor-agent:sonnet-4")
        self.assertEqual(self.calls()[0]["argv"][6:8], ["--model", "sonnet-4"])

    def test_usage_limit_falls_back_to_ollama_and_cools_down(self):
        os.environ["FAKE_MODE"] = "limit"
        ok = {"text": "From Ollama [1].", "model": "ollama:qwen2.5-coder:7b"}
        with mock.patch.object(llm, "ollama_model", return_value=("http://127.0.0.1:11434", "qwen2.5-coder:7b")), \
                mock.patch.object(llm, "ollama_complete", return_value=ok):
            first = llm.complete("S", "U")
            second = llm.complete("S", "U")
        self.assertEqual(first["model"], "ollama:qwen2.5-coder:7b")
        self.assertEqual(first["fallback_from"], "cursor-agent: Cursor usage limit reached")
        self.assertEqual(second["fallback_from"], "cursor-agent: Cursor usage limit reached")
        self.assertEqual(len(self.calls()), 1, "the cooldown skips Cursor on the next question")
        self.assertEqual(llm.status()["cursor_down"], "Cursor usage limit reached")

    def test_timeout_cools_cursor_down(self):
        ok = {"text": "From Ollama [1].", "model": "ollama:qwen2.5-coder:7b"}
        hang = subprocess.TimeoutExpired(cmd="cursor-agent", timeout=1)
        with mock.patch.object(llm.subprocess, "run", side_effect=hang) as run, \
                mock.patch.object(llm, "ollama_model", return_value=("http://127.0.0.1:11434", "qwen2.5-coder:7b")), \
                mock.patch.object(llm, "ollama_complete", return_value=ok):
            first = llm.complete("S", "U")
            llm.complete("S", "U")
        self.assertIn("timed out", first["fallback_from"])
        self.assertEqual(run.call_count, 1, "a hang is not paid for again on the next question")

    def test_json_error_result_is_a_failure(self):
        os.environ["FAKE_MODE"] = "is_error"
        with self.assertRaises(llm.LLMError) as ctx:
            llm.cursor_complete("S", "U")
        self.assertIn("not logged in", str(ctx.exception))

    def test_no_cursor_uses_ollama_without_a_fallback_label(self):
        os.environ["AGENT_SPEC_CURSOR_CLI"] = ""
        ok = {"text": "x", "model": "ollama:m"}
        with mock.patch.object(llm, "ollama_model", return_value=("u", "m")), \
                mock.patch.object(llm, "ollama_complete", return_value=ok):
            res = llm.complete("S", "U")
        self.assertIsNone(res["fallback_from"])
        self.assertEqual(res["model"], "ollama:m")

    def test_pinned_ollama_never_calls_cursor(self):
        os.environ["AGENT_SPEC_LLM"] = "ollama:m"
        with mock.patch.object(llm, "ollama_complete", return_value={"text": "x", "model": "ollama:m"}):
            llm.complete("S", "U")
        self.assertEqual(self.calls(), [])

    def test_none_answers_nothing(self):
        os.environ["AGENT_SPEC_LLM"] = "none"
        with self.assertRaises(llm.LLMError):
            llm.complete("S", "U")
        self.assertIsNone(llm.ollama_model())
        self.assertEqual(self.calls(), [])

    def test_everything_down_names_both_reasons(self):
        os.environ["FAKE_MODE"] = "limit"
        with mock.patch.object(llm, "ollama_model", return_value=None):
            with self.assertRaises(llm.LLMError) as ctx:
                llm.complete("S", "U")
        self.assertIn("usage limit", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()


def test_num_ctx_fits_the_prompt_and_the_answer():
    """Ollama's default window silently drops the start of a long prompt (the system text)."""
    from aspec_platform import llm
    assert llm.num_ctx("a", "b") == 4096
    n = llm.num_ctx("s" * 3000, "u" * 27000)
    assert n >= 30000 // 3 + 2048 and n % 2048 == 0, n
    assert llm.num_ctx("x", "y" * 10 ** 6) == 32768
