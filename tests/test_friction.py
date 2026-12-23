#!/usr/bin/env python3
"""Tests for friction staging and the trivial-session filter (LL-008).

A one-prompt, no-tool session never reaches experience.jsonl. Friction a session hit (the same
tool failing the same way more than once, a path that does not exist, a large file read whole)
is staged in memory/staged-candidates.jsonl, one row per signature across sessions, at most 15
pending; consolidation sees a friction row only once it repeats in a second session.

Run: python3 tests/test_friction.py
"""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MEMORY = os.path.join(REPO_DIR, "bin", "agent-spec-memory.py")
_spec = importlib.util.spec_from_file_location("receipt", os.path.join(REPO_DIR, "bin", "agent-spec-receipt.py"))
receipt = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(receipt)


def spec(t, *parts):
    return os.path.join(t, ".agent-spec", *parts)


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def fail(t, conv, tool, target, error):
    return {"event": "postToolUseFailure", "conversation_id": conv, "tool_name": tool,
            "target": target, "error_message": error, "status": "error", "ts": "2026-12-01T10:00:00Z"}


def events(t, rows):
    path = spec(t, "metrics", "events.jsonl")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r) + "\n")


def rec(sid, prompts=3, tools=4, whole=()):
    return {"session_id": sid, "ts": "2026-12-01T10:00:00", "prompts": prompts, "tool_calls_total": tools,
            "tokens": {"input": 1, "output": 1, "cache_read": 0},
            "whole_file_reads": {"count": len(whole), "files": [{"path": p, "bytes": 90000} for p in whole]}}


def staged(t):
    with open(spec(t, "memory", "staged-candidates.jsonl"), encoding="utf-8") as fh:
        return [json.loads(l) for l in fh if l.strip()]


def test_trivial_session_never_reaches_experience():
    with tempfile.TemporaryDirectory() as t:
        assert receipt.is_trivial(rec("a", prompts=1, tools=0))
        assert not receipt.is_trivial(rec("b", prompts=1, tools=2))
        assert not receipt.is_trivial(rec("c", prompts=2, tools=0))
        assert receipt.build_experience(t, rec("a", prompts=1, tools=0), "a") is None
        assert receipt.build_experience(t, rec("b", prompts=1, tools=2), "b")["exp_id"] == "session:b"


def test_friction_rows_are_deduplicated_across_sessions():
    with tempfile.TemporaryDirectory() as t:
        write(os.path.join(t, "docs", "here.md"), "x\n")
        write(os.path.join(t, "guides", "gone.md"), "x\n")  # where docs/gone.md moved to
        subprocess.run(["git", "init", "-q", t], check=True)
        gone = os.path.join(t, "docs", "gone.md")
        events(t, [fail(t, "s1", "Read", "file_path=" + gone, "File not found: " + gone),
                   fail(t, "s1", "Shell", "command=pytest -q tests/test_a.py", "exit 1: 3 failed in 0.4s"),
                   fail(t, "s1", "Shell", "command=pytest -q tests/test_a.py", "exit 1: 2 failed in 0.9s"),
                   fail(t, "s1", "Grep", "file_path=" + t, "no matches"),
                   fail(t, "s1", "Read", "file_path=" + os.path.join(t, "docs", "here.md"), "File not found: x"),
                   fail(t, "other", "Read", "file_path=" + gone, "File not found: " + gone)])
        n = receipt.stage_friction(t, rec("s1", whole=["bin/big.py"]))
        rows = staged(t)
        kinds = sorted(r["kind"] for r in rows)
        assert kinds == ["failed_tool_retry", "missing_path", "whole_file_read"], rows
        assert n == 3
        miss = next(r for r in rows if r["kind"] == "missing_path")
        assert miss["candidate"].startswith("`docs/gone.md` does not exist; the file is `guides/gone.md`") and miss["addresses"] is None, miss
        retry = next(r for r in rows if r["kind"] == "failed_tool_retry")
        assert retry["addresses"] == "failed_tool_retry" and "Shell" in retry["candidate"], retry
        assert all(r["count"] == 1 and r["sessions"] == ["s1"] for r in rows)
        receipt.stage_friction(t, rec("s1", whole=["bin/big.py"]))  # the stop hook fires every turn
        assert [r["count"] for r in staged(t)] == [1, 1, 1]
        events(t, [fail(t, "s2", "Read", "file_path=" + gone, "File not found: " + gone)])
        receipt.stage_friction(t, rec("s2", whole=["bin/big.py"]))
        by_kind = {r["kind"]: r for r in staged(t)}
        assert by_kind["missing_path"]["count"] == 2 and by_kind["whole_file_read"]["count"] == 2
        assert by_kind["failed_tool_retry"]["count"] == 1
        assert len(staged(t)) == 3


def test_pending_rows_are_capped_and_repeats_survive():
    with tempfile.TemporaryDirectory() as t:
        for n in range(3):
            receipt.stage_friction(t, rec("keep%d" % n, whole=["bin/hot.py"]))
        for n in range(20):
            receipt.stage_friction(t, rec("s%d" % n, whole=["bin/f%02d.py" % n]))
        rows = [r for r in staged(t) if r["status"] == "pending"]
        assert len(rows) == receipt.STAGED_CAP == 15, len(rows)
        assert any(r["key"] == "whole:bin/hot.py" and r["count"] == 3 for r in rows)
        assert any(r["key"] == "whole:bin/f19.py" for r in rows)  # newest kept
        assert not any(r["key"] == "whole:bin/f00.py" for r in rows)  # oldest one-off dropped


def test_consolidation_sees_repeated_friction_only():
    with tempfile.TemporaryDirectory() as t:
        receipt.stage_friction(t, rec("s1", whole=["bin/once.py", "bin/twice.py"]))
        receipt.stage_friction(t, rec("s2", whole=["bin/twice.py"]))
        res = subprocess.run([sys.executable, MEMORY, "consolidate", "--json"], cwd=t,
                             capture_output=True, text=True, env=dict(os.environ, AGENT_SPEC_LLM="none"))
        cands = json.loads(res.stdout)
        texts = [s["candidate"] for s in cands["staged"]]
        assert len(texts) == 1 and "bin/twice.py" in texts[0], cands["staged"]
        assert cands["staged"][0]["sessions"] == 2 and cands["staged"][0]["addresses"] == "whole_file_read"


def test_apply_marks_shown_rows_reviewed():
    with tempfile.TemporaryDirectory() as t:
        receipt.stage_friction(t, rec("s1", whole=["bin/twice.py"]))
        receipt.stage_friction(t, rec("s2", whole=["bin/twice.py"]))
        receipt.stage_friction(t, rec("s3", whole=["bin/once.py"]))
        write(os.path.join(t, "a.json"), json.dumps({"actions": []}))
        res = subprocess.run([sys.executable, MEMORY, "consolidate", "--apply", "a.json"], cwd=t,
                             capture_output=True, text=True, env=dict(os.environ, AGENT_SPEC_LLM="none"))
        assert res.returncode == 0, res.stdout + res.stderr
        status = {r["key"]: r["status"] for r in staged(t)}
        assert status == {"whole:bin/twice.py": "reviewed", "whole:bin/once.py": "pending"}, status
        receipt.stage_friction(t, rec("s4", whole=["bin/twice.py"]))  # recurs after review: a new row
        assert sum(1 for r in staged(t) if r["key"] == "whole:bin/twice.py") == 2


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for fn in tests:
        fn()
        print("  ok", fn.__name__)
    print("%d friction tests passed" % len(tests))
