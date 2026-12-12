#!/usr/bin/env python3
"""Tests for background memory consolidation (LL-006): the deterministic candidate report, the due
state, the validator that guards every model-written change, undo, and the no-model fallback.

Run: python3 tests/test_consolidate.py
Each test builds a throwaway project; agent-spec-memory.py resolves paths from cwd. The model is a
fake loopback Ollama, so the real llm.py chain runs without a real model.
"""
import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
from datetime import datetime, timedelta

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MEMORY = os.path.join(REPO_DIR, "bin", "agent-spec-memory.py")


def run(cwd, *args, env=None):
    e = dict(os.environ, AGENT_SPEC_LLM="none", AGENT_SPEC_DIGEST_RELEVANCE="0")
    e.update(env or {})
    return subprocess.run([sys.executable, MEMORY, *args], cwd=cwd, capture_output=True, text=True, env=e)


def spec(t, *parts):
    return os.path.join(t, ".agent-spec", *parts)


def write_fact(t, fid, ftype, subject, body, created="2026-10-01", extra=""):
    d = spec(t, "memory", "facts")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, fid + ".md"), "w", encoding="utf-8") as fh:
        fh.write("---\nid: %s\ntype: %s\nsubject: %s\ncreated: %s\nsource: test\n%s---\n%s\n"
                 % (fid, ftype, subject, created, extra, body))


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def state(t):
    try:
        return json.loads(read(spec(t, "memory", ".consolidation-state.json")))
    except OSError:
        return {}


def set_state(t, **kw):
    os.makedirs(spec(t, "memory"), exist_ok=True)
    s = state(t)
    s.update(kw)
    with open(spec(t, "memory", ".consolidation-state.json"), "w") as fh:
        json.dump(s, fh)


def seed(t):
    write_fact(t, "a1", "gotcha", "hook budget", "The stop hook must finish in 5 s; never block it on the graph build.")
    write_fact(t, "a2", "gotcha", "hook-budget", "Never block the stop hook on the graph build; it has a 5 s budget.")
    write_fact(t, "p1", "decision", "dashboard port", "dashboard port: the server listens on 8765 by default.")
    write_fact(t, "c1", "constraint", "secrets", "Never read `.env` files or key material in any hook.")
    write_fact(t, "r1", "reference", "graph cli", "Use `graphify-cli.py context` before reading files over 300 lines.")


def test_consolidate_json_reports_deterministic_candidates():
    with tempfile.TemporaryDirectory() as t:
        seed(t)
        os.makedirs(spec(t, "memory"), exist_ok=True)
        with open(spec(t, "memory", "staged-candidates.jsonl"), "w") as fh:
            fh.write(json.dumps({"session_id": "s1", "candidate": "no, use the graph first", "status": "pending"}) + "\n")
            fh.write(json.dumps({"session_id": "s0", "candidate": "old", "status": "done"}) + "\n")
        res = run(t, "consolidate", "--json")
        assert res.returncode == 0, res.stderr
        data = json.loads(res.stdout)
        assert data["active"] == 5 and data["cap"] == 40
        kinds = {(p["kind"], tuple(sorted(p["ids"]))) for p in data["pairs"]}
        assert ("DUP-KEY", ("a1", "a2")) in kinds, data["pairs"]
        assert data["dup_prefix"] == ["p1"], data["dup_prefix"]
        assert sorted(data["unlinked"]) == ["a1", "a2", "c1", "p1", "r1"]
        assert data["staged"] == [{"session_id": "s1", "candidate": "no, use the graph first",
                                   "kind": "correction", "sessions": 1, "addresses": None}]
        assert set(data["facts"]) >= {"a1", "a2", "p1"}


def test_due_reasons_tick_and_dismiss():
    with tempfile.TemporaryDirectory() as t:
        seed(t)
        due = json.loads(run(t, "consolidate", "--due").stdout)
        assert due["due"] is False, due
        for _ in range(3):
            assert run(t, "consolidate", "--tick").returncode == 0
        assert state(t)["sessions_since"] == 3
        set_state(t, sessions_since=10)
        due = json.loads(run(t, "consolidate", "--due").stdout)
        assert due["due"] and "10 sessions" in due["reason"], due
        set_state(t, sessions_since=1,
                  last_run_at=(datetime.now() - timedelta(days=8)).isoformat(timespec="seconds"))
        assert "days since" in json.loads(run(t, "consolidate", "--due").stdout)["reason"]
        assert run(t, "consolidate", "--dismiss").returncode == 0
        s = state(t)
        assert s["sessions_since"] == 0 and s["flag_shown"] is False and s.get("needs_chat") is False
        assert json.loads(run(t, "consolidate", "--due").stdout)["due"] is False


def _actions(t, actions):
    path = os.path.join(t, "actions.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({"actions": actions}, fh)
    return path


def test_apply_validates_every_action_and_records_the_run():
    with tempfile.TemporaryDirectory() as t:
        seed(t)
        path = _actions(t, [
            {"op": "merge", "ids": ["a1", "a2"], "type": "gotcha", "subject": "stop hook budget",
             "text": "Never block the stop hook on the graph build: it has a 5 s budget.",
             "addresses": "slow_hook"},
            {"op": "rewrite", "id": "p1", "subject": "dashboard port", "text": "The server listens on 8765 by default."},
            {"op": "rewrite", "id": "c1", "subject": "secrets", "text": "Read `.env` files only through the vault helper."},
            {"op": "rewrite", "id": "r1", "subject": "graph cli", "text": "Query the graph before reading files over 300 lines."},
            {"op": "rewrite", "id": "nope", "subject": "x", "text": "Something long enough to be a fact."},
            {"op": "merge", "ids": ["a1"], "type": "gotcha", "subject": "again", "text": "Reuses an id already merged."},
            {"op": "conflict", "ids": ["c1", "r1"], "note": "not really a conflict"},
            {"op": "remember", "type": "gotcha", "subject": "graph first", "text": "Query the graph before a wide grep.",
             "evidence": "staged s1"},
            {"op": "delete_everything"},
        ])
        res = run(t, "consolidate", "--apply", path)
        assert res.returncode == 0, res.stdout + res.stderr
        assert "applied 2" in res.stdout and "rejected 5" in res.stdout and "proposed 2" in res.stdout, res.stdout
        facts = spec(t, "memory", "facts")
        for old in ("a1", "a2", "p1"):
            assert "status: superseded" in read(os.path.join(facts, old + ".md")), old
        for kept in ("c1", "r1"):  # negation dropped / identifier dropped: untouched
            assert "status:" not in read(os.path.join(facts, kept + ".md")), kept
        merged = [read(os.path.join(facts, n)) for n in os.listdir(facts) if "stop-hook-budget" in n]
        assert len(merged) == 1 and "supersedes: a1" in merged[0] and "merges: a2" in merged[0], merged
        assert "addresses: slow_hook" in merged[0] and "provenance: learn-consolidate" in merged[0]
        assert len(os.listdir(spec(t, "memory", "proposed"))) == 1  # the remember op
        runs = [json.loads(l) for l in open(spec(t, "memory", "consolidation-runs.jsonl"))]
        assert len(runs) == 1 and len(runs[0]["applied"]) == 2 and len(runs[0]["rejected"]) == 5, runs
        why = " ".join(r["why"] for r in runs[0]["rejected"])
        assert "negation" in why and "identifier" in why, why
        assert "unknown op" in why and "not an active fact" in why and "already used" in why, why


def test_undo_restores_the_replaced_facts_even_after_archiving():
    with tempfile.TemporaryDirectory() as t:
        seed(t)
        path = _actions(t, [{"op": "merge", "ids": ["a1", "a2"], "type": "gotcha", "subject": "stop hook budget",
                             "text": "Never block the stop hook on the graph build: it has a 5 s budget."}])
        assert run(t, "consolidate", "--apply", path).returncode == 0
        new_id = json.loads(open(spec(t, "memory", "consolidation-runs.jsonl")).readline())["applied"][0]["new_id"]
        os.makedirs(spec(t, "memory", "archived"))
        os.replace(spec(t, "memory", "facts", "a2.md"), spec(t, "memory", "archived", "a2.md"))
        res = run(t, "consolidate", "--undo", new_id)
        assert res.returncode == 0, res.stdout + res.stderr
        facts = spec(t, "memory", "facts")
        assert os.path.isfile(os.path.join(facts, "a2.md"))
        for old in ("a1", "a2"):
            assert "status: superseded" not in read(os.path.join(facts, old + ".md"))
        assert not os.path.exists(os.path.join(facts, new_id + ".md"))
        assert os.path.isfile(spec(t, "memory", "forgotten", new_id + ".md"))
        assert run(t, "consolidate", "--undo", "missing").returncode == 2


class _FakeOllama(http.server.BaseHTTPRequestHandler):
    reply = ""
    prompts = []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        _FakeOllama.prompts.append(body["messages"][1]["content"])
        out = json.dumps({"message": {"content": _FakeOllama.reply}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *a):
        pass


def test_run_asks_the_model_applies_logs_and_resets_the_counter():
    with tempfile.TemporaryDirectory() as t:
        seed(t)
        set_state(t, sessions_since=12)
        _FakeOllama.reply = "Here you go:\n```json\n" + json.dumps({"actions": [
            {"op": "merge", "ids": ["a1", "a2"], "type": "gotcha", "subject": "stop hook budget",
             "text": "Never block the stop hook on the graph build: it has a 5 s budget."}]}) + "\n```"
        server = http.server.HTTPServer(("127.0.0.1", 0), _FakeOllama)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            env = {"AGENT_SPEC_LLM": "ollama:fake", "AGENT_SPEC_OLLAMA_URL": "http://127.0.0.1:%d" % server.server_port}
            res = run(t, "consolidate", "--run", "--log", env=env)
        finally:
            server.shutdown()
        assert res.returncode == 0, res.stdout + res.stderr
        assert "applied 1" in res.stdout, res.stdout
        prompt = _FakeOllama.prompts[-1]
        assert "a1" in prompt and "DUP-KEY" in prompt and len(prompt.encode()) <= 12000, len(prompt)
        s = state(t)
        assert s["sessions_since"] == 0 and s["last_run_at"] and not s.get("needs_chat"), s
        rows = [json.loads(l) for l in open(spec(t, "metrics", "automation.jsonl"))]
        assert rows[-1]["name"] == "learn-consolidate" and rows[-1]["status"] == "ok", rows
        assert "ollama:fake" in rows[-1]["reason"], rows[-1]
        again = run(t, "consolidate", "--run", env={"AGENT_SPEC_LLM": "none"})
        assert "not due" in again.stdout, again.stdout  # counter reset: nothing runs twice


def test_no_model_latches_one_digest_line():
    with tempfile.TemporaryDirectory() as t:
        seed(t)
        set_state(t, sessions_since=10)
        res = run(t, "consolidate", "--run")
        assert res.returncode == 0 and "no model" in res.stdout, res.stdout
        assert state(t)["needs_chat"] is True
        first = run(t, "digest").stdout
        assert "memory consolidation due" in first and "/agent-spec-learn consolidate" in first, first
        assert "memory consolidation due" not in run(t, "digest").stdout  # shown once
        set_state(t, last_attempt_at=datetime.now().isoformat(timespec="seconds"))
        assert "cooldown" in run(t, "consolidate", "--run").stdout


def test_prompt_is_printed_for_the_in_chat_path_and_stays_bounded():
    with tempfile.TemporaryDirectory() as t:
        for n in range(80):
            write_fact(t, "f%02d" % n, "decision", "topic %d" % n, ("Decision number %d about the build cache. " % n) * 8)
        res = run(t, "consolidate", "--prompt")
        assert res.returncode == 0
        assert len(res.stdout.encode()) <= 12000 and '"actions"' in res.stdout, len(res.stdout)


def test_sessionend_hygiene_counts_the_session_and_runs_when_due():
    with tempfile.TemporaryDirectory() as t:
        seed(t)
        set_state(t, sessions_since=9)
        assert run(t, "hygiene", "--log", "--session", "s9").returncode == 0
        s = state(t)
        assert s["sessions_since"] == 10 and s["needs_chat"] is True, s  # due, and no model configured
        rows = [json.loads(l) for l in open(spec(t, "metrics", "automation.jsonl"))]
        assert [r["name"] for r in rows] == ["learn-consolidate"] and rows[0]["status"] == "skipped", rows
        assert run(t, "hygiene").returncode == 0  # by hand (no --log): never counts a session
        assert state(t)["sessions_since"] == 10
        with open(spec(t, "automation.json"), "w") as fh:
            json.dump({"disabled": ["learn-consolidate"]}, fh)
        run(t, "hygiene", "--log")
        assert state(t)["sessions_since"] == 10  # switched off on the dashboard: not counted


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for fn in tests:
        fn()
        print("  ok", fn.__name__)
    print("%d consolidate tests passed" % len(tests))
