#!/usr/bin/env python3
"""Tests for the rule router (LL-009). Consolidation may propose turning facts into a learned
rule; code admits the proposal only when the facts were observed in at least 3 sessions (measured
hits or review findings in their `addresses` category) and the rule is no larger than the digest
lines it retires. Approving it in the Proposals inbox writes .cursor/rules/agent-spec-learned.mdc
and retires the facts; `rule-remove` reverses both.

Run: python3 tests/test_rules.py
"""
import json
import os
import subprocess
import sys
import tempfile

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(REPO_DIR, "bin")
MEMORY = os.path.join(BIN, "agent-spec-memory.py")
sys.path.insert(0, BIN)
from aspec_platform import proposals  # noqa: E402

LONG_A = ("Never read a file over 300 lines without a range: query the graph first with "
          "`graphify-cli.py context --task`, then read only the lines it names.")
LONG_B = ("A whole-file Read of a large module costs more context than the task needs; use "
          "`grep -n` or a graph query, then a ranged Read of the matching lines.")
RULE = "Never read a file over 300 lines whole: query the graph or `grep -n`, then read a range."


def run(cwd, *args):
    return subprocess.run([sys.executable, MEMORY, *args], cwd=cwd, capture_output=True, text=True,
                          env=dict(os.environ, AGENT_SPEC_LLM="none"))


def spec(t, *parts):
    return os.path.join(t, ".agent-spec", *parts)


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def fact(t, fid, subject, body, extra=""):
    write(spec(t, "memory", "facts", fid + ".md"),
          "---\nid: %s\ntype: gotcha\nsubject: %s\ncreated: 2026-11-01\nsource: test\n%s---\n%s\n"
          % (fid, subject, extra, body))


def seed(t, hit_sessions=("c1", "c2"), reviews=1):
    fact(t, "fa", "ranged reads", LONG_A, "addresses: whole_file_read\n")
    fact(t, "fb", "large modules", LONG_B)
    fact(t, "fc", "unrelated", "Keep commits small and scoped to one change.")
    write(spec(t, "memory", "fact-stats.json"), json.dumps({"facts": {
        "fa": {"injected": list(hit_sessions), "hits": list(hit_sessions), "rewarded": 0},
        "fb": {"injected": ["c2"], "hits": ["c2"], "rewarded": 0}}}))
    for n in range(reviews):
        write(spec(t, "metrics", "reviews", "r%d.json" % n), json.dumps({
            "conversation_id": "r%d" % n, "findings": [{"category": "whole_file_read"}]}))


def apply(t, actions):
    write(os.path.join(t, "a.json"), json.dumps({"actions": actions}))
    res = run(t, "consolidate", "--apply", "a.json")
    assert res.returncode == 0, res.stdout + res.stderr
    return json.loads(open(spec(t, "memory", "consolidation-runs.jsonl")).read().splitlines()[-1])


def test_candidates_carry_observed_sessions():
    with tempfile.TemporaryDirectory() as t:
        seed(t)
        cands = json.loads(run(t, "consolidate", "--json").stdout)
        assert cands["sessions"]["fa"] == 3 and cands["sessions"]["fb"] == 1, cands["sessions"]  # 2 hits + 1 review
        assert "fc" not in cands["sessions"]


def test_rule_proposal_is_gated_on_sessions_and_bytes():
    with tempfile.TemporaryDirectory() as t:
        seed(t, hit_sessions=("c1",), reviews=0)
        r = apply(t, [{"op": "rule", "ids": ["fa", "fb"], "text": RULE}])
        assert r["rejected"] and "sessions" in r["rejected"][0]["why"], r  # 1 session observed
    with tempfile.TemporaryDirectory() as t:
        seed(t)
        r = apply(t, [{"op": "rule", "ids": ["fc"], "text": "Keep every commit small, scoped to one change, "
                                                            "and described in the imperative mood always."}])
        assert r["rejected"], r  # fc alone: 0 sessions, and the rule is longer than its line
        r = apply(t, [{"op": "rule", "ids": ["fa", "fb"], "text": RULE + "\n" + RULE + "\n" + RULE}])
        assert r["rejected"] and "line" in r["rejected"][0]["why"], r  # at most 2 lines
        r = apply(t, [{"op": "rule", "ids": ["fa", "fb"], "text": RULE}])
        assert r["proposed"] and r["proposed"][0]["op"] == "rule", r
        files = os.listdir(spec(t, "memory", "proposed-rules"))
        assert len(files) == 1
        row = json.load(open(spec(t, "memory", "proposed-rules", files[0])))
        assert row["retire_facts"] == ["fa", "fb"] and row["text"] == RULE and row["rule_bytes"] <= row["retired_bytes"]


def test_approve_writes_learned_rules_and_retires_facts_and_remove_reverses():
    with tempfile.TemporaryDirectory() as t:
        seed(t)
        apply(t, [{"op": "rule", "ids": ["fa", "fb"], "text": RULE}])
        pending = [p for p in proposals.overview(t)["pending"] if p["kind"] == "rule"]
        assert len(pending) == 1 and pending[0]["body"] == RULE and "fa" in pending[0]["evidence"], pending
        res = proposals.decide(t, "rule", pending[0]["id"], "approve")
        assert res["ok"] and "retired 2" in res["result"], res
        mdc = open(os.path.join(t, ".cursor", "rules", "agent-spec-learned.mdc")).read()
        assert "alwaysApply: true" in mdc and RULE in mdc, mdc
        assert sorted(os.listdir(spec(t, "memory", "facts"))) == ["fc.md"]
        assert sorted(os.listdir(spec(t, "memory", "forgotten"))) == ["fa.md", "fb.md"]
        assert "ranged reads" not in run(t, "digest").stdout
        assert not os.listdir(spec(t, "memory", "proposed-rules"))
        log = open(spec(t, "metrics", "proposals.jsonl")).read()
        assert '"kind":"rule"' in log
        rid = pending[0]["id"]
        out = run(t, "rule-remove", rid)
        assert out.returncode == 0 and "restored 2" in out.stdout, out.stdout + out.stderr
        assert sorted(os.listdir(spec(t, "memory", "facts"))) == ["fa.md", "fb.md", "fc.md"]
        assert not os.path.exists(os.path.join(t, ".cursor", "rules", "agent-spec-learned.mdc"))


def test_approve_refuses_when_a_fact_is_gone_and_reject_moves_aside():
    with tempfile.TemporaryDirectory() as t:
        seed(t)
        apply(t, [{"op": "rule", "ids": ["fa", "fb"], "text": RULE}])
        rid = [p for p in proposals.overview(t)["pending"] if p["kind"] == "rule"][0]["id"]
        run(t, "forget", "fb")
        try:
            proposals.decide(t, "rule", rid, "approve")
            raise AssertionError("approve must refuse a rule whose facts changed")
        except ValueError as exc:
            assert "fb" in str(exc), exc
        assert not os.path.exists(os.path.join(t, ".cursor", "rules", "agent-spec-learned.mdc"))
        proposals.decide(t, "rule", rid, "reject")
        assert os.listdir(spec(t, "memory", "proposed-rules", "rejected"))


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for fn in tests:
        fn()
        print("  ok", fn.__name__)
    print("%d rule tests passed" % len(tests))
