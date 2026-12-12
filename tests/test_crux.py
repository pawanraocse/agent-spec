#!/usr/bin/env python3
"""Tests for the crux fact format (LL-005): one rule line of at most 160 characters, then
optionally **Why:** and **How to apply:**, the whole body at most 400 bytes. The digest injects
only the rule line; `lint --format` lists facts over the limits without failing plain `lint`;
consolidation must write within them and is handed the facts that are over; `[[id]]` links must
resolve.

Run: python3 tests/test_crux.py
"""
import json
import os
import subprocess
import sys
import tempfile

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MEMORY = os.path.join(REPO_DIR, "bin", "agent-spec-memory.py")

CRUX = ("Query the graph before reading any file over 300 lines.\n\n"
        "**Why:** whole-file reads were the most frequent review finding.\n\n"
        "**How to apply:** `graphify-cli.py context --task`, then a ranged Read.")
LONG = ("The stop hook has a five second budget and runs on every turn, so it must never wait on the "
        "graph build, which takes up to forty seconds on a cold cache; it launches the build detached "
        "and returns at once. " * 2).strip()


def run(cwd, *args):
    return subprocess.run([sys.executable, MEMORY, *args], cwd=cwd, capture_output=True, text=True,
                          env=dict(os.environ, AGENT_SPEC_LLM="none", AGENT_SPEC_DIGEST_RELEVANCE="0"))


def fact(t, fid, ftype, subject, body, created="2026-12-01"):
    path = os.path.join(t, ".agent-spec", "memory", "facts", fid + ".md")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("---\nid: %s\ntype: %s\nsubject: %s\ncreated: %s\nsource: test\n---\n%s\n"
                 % (fid, ftype, subject, created, body))


def test_digest_injects_only_the_rule_line():
    with tempfile.TemporaryDirectory() as t:
        fact(t, "c1", "gotcha", "graph first", CRUX)
        fact(t, "l1", "gotcha", "stop hook budget", LONG, "2026-11-01")
        out = run(t, "digest").stdout.splitlines()
        crux = next(l for l in out if "graph first" in l)
        assert crux == "- [gotcha] graph first: Query the graph before reading any file over 300 lines.", crux
        long_line = next(l for l in out if "stop hook budget" in l)
        rule = long_line.split(": ", 1)[1]
        assert len(rule) <= 161 and rule.endswith("…"), rule  # cut at a word, marked as cut
        assert "Why" not in "\n".join(out)


def test_lint_format_lists_violations_without_failing_plain_lint():
    with tempfile.TemporaryDirectory() as t:
        fact(t, "c1", "gotcha", "graph first", CRUX)
        fact(t, "l1", "gotcha", "stop hook budget", LONG)
        plain = run(t, "lint")
        assert plain.returncode == 0, plain.stdout
        assert "1 fact(s) outside the crux format" in plain.stdout, plain.stdout
        fmt = run(t, "lint", "--format")
        assert fmt.returncode == 1 and "l1" in fmt.stdout and "c1" not in fmt.stdout, fmt.stdout
        assert "rule line" in fmt.stdout and "bytes" in fmt.stdout, fmt.stdout


def test_dangling_link_is_a_lint_error():
    with tempfile.TemporaryDirectory() as t:
        fact(t, "c1", "gotcha", "graph first", CRUX + " See [[c2]].")
        fact(t, "c2", "gotcha", "ranged reads", "Read files over 300 lines with a range.")
        assert run(t, "lint").returncode == 0
        fact(t, "c3", "gotcha", "other", "Prefer a range. See [[nope-123]].")
        res = run(t, "lint")
        assert res.returncode == 1 and "BAD-LINK" in res.stdout and "nope-123" in res.stdout, res.stdout


def test_consolidation_gets_violators_and_must_write_within_limits():
    with tempfile.TemporaryDirectory() as t:
        fact(t, "c1", "gotcha", "graph first", CRUX)
        fact(t, "l1", "gotcha", "stop hook budget", LONG)
        cands = json.loads(run(t, "consolidate", "--json").stdout)
        assert cands["crux"] == ["l1"], cands["crux"]
        assert "l1" in run(t, "consolidate", "--prompt").stdout
        actions = {"actions": [
            {"op": "rewrite", "id": "l1", "subject": "stop hook budget", "text": LONG[:300]},
            {"op": "rewrite", "id": "l1", "subject": "stop hook budget",
             "text": "Never wait on the graph build in the stop hook; launch it detached.\n\n"
                     "**Why:** the hook has a five second budget and a cold graph build takes forty seconds."},
        ]}
        with open(os.path.join(t, "a.json"), "w") as fh:
            json.dump(actions, fh)
        res = run(t, "consolidate", "--apply", "a.json")
        assert "applied 1" in res.stdout and "rejected 1" in res.stdout, res.stdout
        runs = [json.loads(l) for l in open(os.path.join(t, ".agent-spec", "memory", "consolidation-runs.jsonl"))]
        assert "rule line" in runs[-1]["rejected"][0]["why"], runs[-1]
        assert json.loads(run(t, "consolidate", "--json").stdout)["crux"] == []


def test_add_warns_but_keeps_a_long_fact():
    with tempfile.TemporaryDirectory() as t:
        res = run(t, "add", "--type", "gotcha", "--subject", "long one", LONG)
        assert res.returncode == 0 and "remembered:" in res.stdout, res.stdout + res.stderr
        assert "crux format" in res.stdout, res.stdout


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for fn in tests:
        fn()
        print("  ok", fn.__name__)
    print("%d crux tests passed" % len(tests))
