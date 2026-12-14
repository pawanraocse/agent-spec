#!/usr/bin/env python3
"""Per-request impact: tool categories, the token counterfactual, rule checks, injected facts."""
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TESTS_DIR)
sys.path.insert(0, os.path.join(REPO, "bin"))
from aspec_platform import impact, ingest, traces  # noqa: E402


def span(sid, kind, name, parent="t#root", **attrs):
    return {"span_id": sid, "trace_id": "t", "parent_span_id": parent, "kind": kind, "name": name, "attributes": attrs}


class ToolCategoryTest(unittest.TestCase):
    def test_graphify_shell_is_named_after_the_query(self):
        self.assertEqual(traces.tool_category("Shell", "./.agent-spec/bin/graphify-cli.py context --task x"),
                         ("graph", "graphify context"))
        self.assertEqual(traces.tool_category("Shell", "python3 .agent-spec/bin/agent-spec-memory.py search foo"),
                         ("memory", "memory search"))

    def test_edit_and_lint_tools_are_not_searches_or_reads(self):
        self.assertEqual(traces.tool_category("search_replace", "a.py"), ("edit", None))
        self.assertEqual(traces.tool_category("Write", "a.py"), ("edit", None))
        self.assertEqual(traces.tool_category("ReadLints", "a.py"), ("other", None))
        self.assertEqual(traces.tool_category("read_file", "a.py"), ("read", None))

    def test_plain_tools_keep_their_name(self):
        self.assertEqual(traces.tool_category("Shell", "git log"), ("shell", None))
        self.assertEqual(traces.tool_category("Shell", "grep -n x y"), ("search", None))
        self.assertEqual(traces.tool_category("Grep", "x"), ("search", None))
        self.assertEqual(traces.tool_category("Read", "f"), ("read", None))


class CursorStoreToolTest(unittest.TestCase):
    """Cursor's local store names and versions tools differently from the hooks."""

    def test_store_names_map_to_the_hook_categories(self):
        self.assertEqual(traces.tool_category("read_file_v2", "{}"), ("read", None))
        self.assertEqual(traces.tool_category("ripgrep_raw_search", ""), ("search", None))
        self.assertEqual(traces.tool_category("glob_file_search", ""), ("search", None))
        self.assertEqual(traces.tool_category("edit_file_v2", ""), ("edit", None))

    def test_store_shell_classifies_the_json_command(self):
        self.assertEqual(traces.tool_category("run_terminal_command_v2", '{"command":"rg -n foo"}'), ("search", None))
        self.assertEqual(traces.tool_category("run_terminal_command_v2",
                                              '{"command":"python3 .agent-spec/bin/graphify-cli.py context --task x"}'),
                         ("graph", "graphify context"))
        self.assertEqual(traces.tool_category("run_terminal_command_v2", '{"command":"git log"}'), ("shell", None))


class ImpactTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.root, ".agent-spec", "graph"))
        for name, size in (("a.py", 1000), ("b.py", 3000), ("c.py", 5000)):
            with open(os.path.join(self.root, name), "w") as fh:
                fh.write("x" * size)
        with open(os.path.join(self.root, ".agent-spec", "graph", "knowledge-graph.json"), "w") as fh:
            json.dump({"nodes": [{"path": "a.py"}, {"path": "b.py"}, {"path": "c.py"}]}, fh)

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def spans(self):
        return [
            span("g", "tool", "graphify context", category="graph", bytes_out=400),
            span("s", "tool", "Grep", category="search", bytes_out=200),
            span("r", "tool", "Read", category="read", target=os.path.join(self.root, "c.py"), ranged=True, read_chars=1000),
            span("w", "tool", "Read", category="read", target=os.path.join(self.root, "a.py"), ranged=False, read_chars=1000),
            span("sub", "subagent", "agent-spec-search"),
            span("sr", "tool", "Read", parent="sub", category="read", target=os.path.join(self.root, "b.py"), ranged=False, read_chars=3000),
        ]

    def test_counterfactual_counts_graph_ranged_and_subagent(self):
        out = impact.for_request(self.root, sqlite3.connect(":memory:"), {"trace_id": "t", "session_id": "c"}, self.spans())
        self.assertEqual(out["median_file_bytes"], 3000)
        # graph: 3000 - 400; ranged: 5000 - 1000; subagent: 3000 kept in the child context
        self.assertEqual(out["tokens"]["avoided_by"], {"graph": 650, "ranged_reads": 1000, "subagents": 750, "writes": 0})
        # main context: graph 400 + grep 200 + ranged 1000 + whole 1000
        self.assertEqual(out["tokens"]["context_in"], 650)
        self.assertEqual(out["tokens"]["plain_cursor"], 650 + 650 + 1000 + 750)
        self.assertEqual(out["tools"]["read_whole"], 1)
        self.assertEqual(out["tools"]["in_subagents"], 1)

    def test_edit_kind_wins_over_a_stored_category(self):
        spans = [span("e", "edit", "Write", category="other", target="a.py")]
        out = impact.for_request(self.root, None, {"trace_id": "t", "session_id": "c"}, spans)
        self.assertEqual(out["tools"]["edit"], 1)

    def test_unknown_range_is_neither_whole_nor_ranged(self):
        spans = [span("r", "tool", "Read", target=os.path.join(self.root, "c.py"))]
        out = impact.for_request(self.root, None, {"trace_id": "t", "session_id": "c"}, spans)
        self.assertEqual((out["tools"]["read_whole"], out["tools"]["read_ranged"]), (0, 0))
        self.assertEqual(out["tokens"]["context_in"], 0)
        self.assertTrue(next(r for r in out["rules"] if r["rule"].startswith("No whole-file"))["pass"])

    def test_store_read_arguments_decide_ranged_or_whole(self):
        c = os.path.join(self.root, "c.py")
        spans = [span("r1", "tool", "read_file_v2", target=json.dumps({"targetFile": c, "offset": 10, "limit": 40})),
                 span("r2", "tool", "read_file_v2", target=json.dumps({"targetFile": c, "charsLimit": 1000000})),
                 span("g", "tool", "ripgrep_raw_search", target="{}")]
        out = impact.for_request(self.root, None, {"trace_id": "t", "session_id": "c", "source": "cursor_store"}, spans)
        self.assertEqual((out["tools"]["read_ranged"], out["tools"]["read_whole"], out["tools"]["search"]), (1, 1, 1))
        self.assertFalse(out["sizes_recorded"])
        rules = {r["rule"]: r for r in out["rules"]}
        self.assertFalse(rules["No whole-file reads in the main context"]["pass"])
        self.assertFalse(rules["Query the graph before searching"]["pass"])
        self.assertIsNone(rules["Tool output capped"]["pass"])   # the store keeps no read/search sizes

    def test_hook_requests_record_sizes(self):
        out = impact.for_request(self.root, None, {"trace_id": "t", "session_id": "c", "source": "hook"}, self.spans())
        self.assertTrue(out["sizes_recorded"])

    def test_graph_rule_does_not_apply_without_a_search(self):
        spans = [span("e", "edit", "Write", target="a.py")]
        out = impact.for_request(self.root, None, {"trace_id": "t", "session_id": "c"}, spans)
        rules = {r["rule"]: r["pass"] for r in out["rules"]}
        self.assertIsNone(rules["Query the graph before searching"])
        self.assertNotIn("Guard rails held", rules)

    def test_injected_facts_are_read_live_from_the_hook_log(self):
        os.makedirs(os.path.join(self.root, ".agent-spec", "metrics"))
        with open(os.path.join(self.root, ".agent-spec", "metrics", "injections.jsonl"), "w") as fh:
            fh.write(json.dumps({"conversation_id": "other", "facts": ["- [decision] wrong: x"]}) + "\n")
            fh.write(json.dumps({"conversation_id": "c", "digest_bytes": 900,
                                 "facts": ["- [decision] known fact: body", "- [gotcha] not in db: body",
                                           "- (3 more facts)"]}) + "\n")
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE TABLE memory_facts (fact_id TEXT, type TEXT, subject TEXT)")
        conn.execute("INSERT INTO memory_facts VALUES ('f1', 'decision', 'known fact')")
        out = impact.for_request(self.root, conn, {"trace_id": "t", "session_id": "c"}, [])
        self.assertEqual(out["memory"]["digest_bytes"], 900)
        self.assertTrue(out["memory"]["recorded"])
        self.assertEqual([(f["fact_id"], f["subject"]) for f in out["memory"]["facts"]],
                         [("f1", "known fact"), ("digest:1", "not in db")])

    def test_rules_flag_the_whole_file_read(self):
        out = impact.for_request(self.root, sqlite3.connect(":memory:"), {"trace_id": "t", "session_id": "c"}, self.spans())
        rules = {r["rule"]: r["pass"] for r in out["rules"]}
        self.assertTrue(rules["Query the graph before searching"])
        self.assertFalse(rules["No whole-file reads in the main context"])

    def test_harness_breakdown_splits_agent_spec_other_and_cursor_builtins(self):
        from unittest import mock

        os.makedirs(os.path.join(self.root, ".cursor", "rules"))
        os.makedirs(os.path.join(self.root, ".cursor", "agents"))
        os.makedirs(os.path.join(self.root, ".cursor", "skills", "agent-spec-test"))
        os.makedirs(os.path.join(self.root, ".cursor", "skills", "other-skill"))
        with open(os.path.join(self.root, ".cursor", "rules", "agent-spec.mdc"), "w") as fh:
            fh.write("---\nalwaysApply: true\n---\n" + ("r" * 400))
        with open(os.path.join(self.root, ".cursor", "rules", "team-rule.mdc"), "w") as fh:
            fh.write("---\nalwaysApply: true\n---\n" + ("t" * 200))
        with open(os.path.join(self.root, ".cursor", "skills", "agent-spec-test", "SKILL.md"), "w") as fh:
            fh.write("---\ndescription: " + ("s" * 200) + "\n---\n" + ("b" * 800))
        with open(os.path.join(self.root, ".cursor", "skills", "other-skill", "SKILL.md"), "w") as fh:
            fh.write("---\ndescription: " + ("o" * 400) + "\n---\nbody")
        with open(os.path.join(self.root, ".cursor", "agents", "agent-spec-search.md"), "w") as fh:
            fh.write("a" * 400)
        with open(os.path.join(self.root, ".cursor", "agents", "custom-agent.md"), "w") as fh:
            fh.write("c" * 200)

        with mock.patch.dict(os.environ, {"HOME": self.root}):
            out = impact.for_request(
                self.root,
                None,
                {"trace_id": "t", "session_id": "c", "skills": ["agent-spec-test"]},
                [],
                context={"budget": {"breakdown": {"rules": 4313, "skills": 3957, "subagents": 1347}}},
            )
        bd = out["harness"]["breakdown"]
        self.assertIsNotNone(bd)
        self.assertEqual(out["harness"]["total"], 9617)
        self.assertEqual(bd["agent_spec_total"] + bd["other_total"] + bd["cursor_total"], 9617)
        self.assertGreater(bd["agent_spec_total"], 0)
        self.assertGreater(bd["other_total"], 0)
        self.assertGreater(bd["cursor_total"], 0)
        self.assertEqual(bd["categories"]["skills"]["agent_spec_count"], 1)
        self.assertEqual(bd["categories"]["skills"]["other_count"], 1)
        self.assertGreater(bd["categories"]["skills"]["invoked_body"], 0)
        self.assertEqual(bd["categories"]["subagents"]["agent_spec_count"], 1)
        self.assertEqual(bd["categories"]["subagents"]["other_count"], 1)


class IngestOrderTest(unittest.TestCase):
    def test_traces_are_ingested_before_memory(self):
        """memory joins injected facts to traces, so traces must be current first."""
        self.assertLess(ingest.ALL.index("traces"), ingest.ALL.index("memory"))


class InjectionTest(unittest.TestCase):
    def test_digest_lines_match_the_longest_subject(self):
        facts = {"f1": ("constraint", "index"), "f2": ("constraint", "index is per-workspace"), "f3": ("decision", "x")}
        lines = ["- [constraint] index is per-workspace: body", "- [decision] x: y", "- [gotcha] unknown: z"]
        self.assertEqual(ingest.match_facts(lines, facts), ["f2", "f3"])

    def test_session_start_hook_records_injected_facts(self):
        root = tempfile.mkdtemp()
        try:
            os.makedirs(os.path.join(root, ".agent-spec", "metrics"))
            os.makedirs(os.path.join(root, ".agent-spec", "bin"))
            with open(os.path.join(root, ".agent-spec", "bin", "agent-spec-digest.py"), "w") as fh:
                fh.write("def build_digest():\n    return 'stack: x\\nremembered:\\n- [constraint] a: b\\n- [decision] c: d\\nDo NOT open'\n")
            out = subprocess.run([sys.executable, os.path.join(REPO, "hooks", "cursor-session-start.py")], cwd=root,
                                 input=json.dumps({"conversation_id": "conv-1"}), capture_output=True, text=True, timeout=10)
            self.assertIn("additional_context", json.loads(out.stdout))
            with open(os.path.join(root, ".agent-spec", "metrics", "injections.jsonl")) as fh:
                row = json.loads(fh.readline())
            self.assertEqual(row["conversation_id"], "conv-1")
            self.assertEqual(row["facts"], ["- [constraint] a: b", "- [decision] c: d"])
        finally:
            shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
