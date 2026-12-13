#!/usr/bin/env python3
"""Tests for showcase.harness_bench: the measured harness on-vs-off control arm, per feature.

Run: python3 tests/test_harness_bench.py
"""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin"))
from aspec_platform import showcase  # noqa: E402


def row(run, arm, feature, ts, cost, tools, correct=True, graph_calls=0, compare="harness"):
    return {"run_id": run, "arm": arm, "feature": feature, "ts": ts, "cost_usd": cost, "tools": tools,
            "correct": correct, "graph_calls": graph_calls, "seconds": 10, "compare": compare,
            "agent": "claude", "model": "m"}


class HarnessBenchTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.project = self.tmp.name
        os.makedirs(os.path.join(self.project, ".agent-spec", "eval"))
        self.path = os.path.join(self.project, ".agent-spec", "eval", "cursor-bench-results.jsonl")

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, rows, extra=""):
        with open(self.path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(json.dumps(r) for r in rows) + "\n" + extra)

    def by_feature(self):
        return {f["feature"]: f for f in showcase.harness_bench(self.project)["features"]}

    def test_no_file_is_none(self):
        self.assertIsNone(showcase.harness_bench(self.project))

    def test_graph_row_and_deltas(self):
        self.write([row("A", "bare", "graph", "2026-11-01", 0.10, 10),
                    row("A", "harness", "graph", "2026-11-01", 0.08, 8, graph_calls=3),
                    row("A", "harness", "graph", "2026-11-01", None, 1)])
        g = self.by_feature()["graph"]
        self.assertEqual(g["bare"]["cost_usd"], 0.10)
        self.assertEqual(g["harness"]["cost_usd"], 0.08)
        self.assertEqual(g["harness"]["cost_missing"], 1)  # never counted as $0
        self.assertEqual(g["harness"]["graph_calls"], 3)
        self.assertEqual(g["delta_pct"]["cost_usd"], -20.0)
        self.assertEqual(g["delta_pct"]["tools"], -10.0)

    def test_each_feature_comes_from_its_latest_complete_run(self):
        # Run B is newer but a partial `--only` run: it replaces "subagent" and leaves "graph" alone.
        # Run C ran graph in one arm only, so it cannot replace A's graph row.
        self.write([row("A", "bare", "graph", "2026-11-01", 0.10, 10), row("A", "harness", "graph", "2026-11-01", 0.08, 8),
                    row("B", "bare", "subagent", "2026-11-02", 0.01, 1), row("B", "harness", "subagent", "2026-11-02", 0.03, 3),
                    row("C", "harness", "graph", "2026-11-03", 0.50, 50)])
        f = self.by_feature()
        self.assertEqual(f["graph"]["run_id"], "A")
        self.assertEqual(f["subagent"]["run_id"], "B")

    def test_full_compare_arm_names_and_other_compares_ignored(self):
        self.write([row("F", "bare", "graph", "2026-11-01", 0.10, 10, compare="full"),
                    row("F", "full", "graph", "2026-11-01", 0.05, 5, compare="full"),
                    row("S", "plain", "graph", "2026-11-05", 1.0, 1, compare="skill"),
                    row("S", "skill", "graph", "2026-11-05", 2.0, 1, compare="skill")],
                   extra="not json\n")
        g = self.by_feature()["graph"]
        self.assertEqual((g["run_id"], g["harness"]["cost_usd"]), ("F", 0.05))


if __name__ == "__main__":
    unittest.main()
