#!/usr/bin/env python3
"""H-071: a step's `writes` derived from the blast radius of its `targets`; overlapping steps run
in sequence, disjoint ones in parallel, and the parallel-steps automation can force a sequence.

Run: python3 tests/test_step_writes.py
"""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _run_helpers import Sandbox  # noqa: E402

WORKFLOW = """---
name: "agent-spec-wf-t"
description: >-
  Test workflow.
---

# t

```steps
- id: a
  ai: true
  targets: [src/x.py]
- id: b
  ai: true
  targets: [src/y.py]
- id: c
  ai: true
  targets: [src/z.py]
- id: d
  ai: true
  writes: [docs/d.md]
```
"""

GRAPH = {
    "nodes": [{"id": p, "type": "file", "path": p, "lang": "python", "layer": "unknown"}
              for p in ("src/x.py", "src/y.py", "src/z.py", "src/w.py")],
    "edges": [{"source": "src/y.py", "target": "src/x.py", "type": "imports"},
              {"source": "src/w.py", "target": "src/z.py", "type": "imports"}],
    "symbols": [], "calls": [], "stats": {}, "services": {}, "topics": {},
}


class StepWritesTest(unittest.TestCase):
    def setUp(self):
        self.sb = Sandbox()
        self.addCleanup(self.sb.cleanup)
        self.sb.write_workflow(WORKFLOW)
        gdir = os.path.join(self.sb.root, ".agent-spec", "graph")
        os.makedirs(gdir)
        with open(os.path.join(gdir, "knowledge-graph.json"), "w") as fh:
            json.dump(GRAPH, fh)

    def status(self, rid):
        code, out, err = self.sb.run("status", rid)
        self.assertEqual(code, 0, err)
        return out

    def test_writes_come_from_the_blast_radius_of_the_targets(self):
        code, out, err = self.sb.run("start", "--workflow", "t", "--request", "r", "--workflow-file", self.sb.wf)
        self.assertEqual(code, 0, err)
        self.assertEqual(out["writes"]["a"], {"files": ["src/x.py", "src/y.py"], "from": "blast radius of src/x.py"})
        self.assertEqual(out["writes"]["b"]["files"], ["src/y.py"])
        self.assertEqual(out["writes"]["c"]["files"], ["src/w.py", "src/z.py"])
        self.assertEqual(out["writes"]["d"], {"files": ["docs/d.md"], "from": "declared"})
        self.assertFalse(out["sequential"])
        with open(os.path.join(self.sb.root, ".agent-spec", "metrics", "automation.jsonl")) as fh:
            row = json.loads(fh.readlines()[-1])
        self.assertEqual((row["name"], row["status"], row["reason"]), ("parallel-steps", "ok", "writes derived for a, b, c"))

    def test_overlapping_steps_wait_and_disjoint_steps_run_in_parallel(self):
        rid = self.sb.start("r")
        st = self.status(rid)
        # a and b share src/y.py: b waits behind a. c and d are disjoint from a and each other.
        self.assertEqual(st["ready"], ["a", "c", "d"])
        self.assertEqual(st["waiting"], {"b": {"behind": "a", "shared": ["src/y.py"], "reason": "writes overlap"}})
        self.sb.run("step-start", rid, "a")
        self.assertEqual(self.status(rid)["waiting"]["b"]["behind"], "a", "a running still holds b")
        self.sb.run("step-end", rid, "a", "--status", "success", "--output-json", "{}")
        st = self.status(rid)
        self.assertIn("b", st["ready"])
        self.assertEqual(st["waiting"], {})
        for sid in ("c", "b"):
            self.sb.run("step-start", rid, sid)
            self.sb.run("step-end", rid, sid, "--status", "success", "--output-json", "{}")
        done = {e["step_id"]: e["payload"] for e in self.sb.events(rid) if e["type"] == "step.finished"}
        # What the run page reads: the measured wait, with the shared file; c waited for nothing.
        self.assertEqual(done["b"]["waited_for"], [{"step": "a", "shared": ["src/y.py"]}])
        self.assertEqual(done["c"]["waited_for"], [])
        self.assertEqual(done["b"]["writes"], ["src/y.py"])

    def test_a_clock_set_back_mid_run_does_not_hide_a_wait(self):
        """WSL sets its clock back by up to a second: a step can then end "before" the run began."""
        import importlib.util
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "agent-spec-run.py")
        spec = importlib.util.spec_from_file_location("agent_spec_run_clock", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        run = {"started": "2026-12-19T09:00:01.000Z"}
        end = mod._iso_ms("2026-12-19T09:00:00.400Z")
        checkpoint = {"a": {"started_ms": end - 100, "finished_ms": end, "writes": ["src/y.py"]}}
        self.assertEqual(mod._waited_behind(run, checkpoint, "b", [], ["src/y.py"]),
                         [{"step": "a", "shared": ["src/y.py"]}])

    def test_a_step_that_finished_before_the_needs_were_met_held_nothing_back(self):
        self.sb.write_workflow(WORKFLOW.replace("- id: b\n  ai: true\n", "- id: b\n  needs: [c]\n  ai: true\n"))
        rid = self.sb.start("r")
        for sid in ("a", "c", "b"):  # a (shares src/y.py with b) is done before c, b's need, finishes
            self.sb.run("step-start", rid, sid)
            self.sb.run("step-end", rid, sid, "--status", "success", "--output-json", "{}")
        done = {e["step_id"]: e["payload"] for e in self.sb.events(rid) if e["type"] == "step.finished"}
        self.assertEqual(done["b"]["waited_for"], [], "b waited for its need c, not for a")

    def test_run_page_gets_the_derived_set_and_the_wait(self):
        """End to end: run CLI -> ingest -> run_detail, the data the run page draws."""
        from _ingest_support import REPO_DIR  # noqa: F401  (puts bin/ on sys.path)
        from aspec_platform import db, ingest, insights
        os.environ["AGENT_SPEC_DB"] = dbp = os.path.join(self.sb.root, "platform.db")
        self.addCleanup(os.environ.pop, "AGENT_SPEC_DB", None)
        rid = self.sb.start("r")
        for sid in ("a", "b"):
            self.sb.run("step-start", rid, sid)
            self.sb.run("step-end", rid, sid, "--status", "success", "--output-json", "{}")
        ingest.run(self.sb.root, ["runs"])
        conn = db.connect(dbp)
        try:
            steps = {s["name"]: s for s in insights.run_detail(conn, rid)["steps"]}
        finally:
            conn.close()
        self.assertEqual((steps["a"]["writes"], steps["a"]["writes_from"]),
                         (["src/x.py", "src/y.py"], "blast radius of src/x.py"))
        self.assertEqual(steps["b"]["waited_for"], [{"step": "a", "shared": ["src/y.py"]}])

    def test_parallel_steps_automation_off_runs_the_next_run_in_sequence(self):
        with open(os.path.join(self.sb.root, ".agent-spec", "automation.json"), "w") as fh:
            json.dump({"disabled": ["parallel-steps"]}, fh)
        rid = self.sb.start("r")
        st = self.status(rid)
        self.assertEqual(st["ready"], ["a"])
        self.assertEqual({k: v["reason"] for k, v in st["waiting"].items()},
                         {"b": "run in sequence", "c": "run in sequence", "d": "run in sequence"})

    def test_no_graph_keeps_the_targets_and_says_so(self):
        os.remove(os.path.join(self.sb.root, ".agent-spec", "graph", "knowledge-graph.json"))
        code, out, err = self.sb.run("start", "--workflow", "t", "--request", "r", "--workflow-file", self.sb.wf)
        self.assertEqual(code, 0, err)
        self.assertEqual(out["writes"]["a"], {"files": ["src/x.py"],
                                              "from": "targets only (no graph answer for src/x.py)"})


if __name__ == "__main__":
    unittest.main()
