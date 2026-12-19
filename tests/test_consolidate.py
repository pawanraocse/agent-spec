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
import shutil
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
        # The c1/r1 conflict is refused: both are from the same day, so neither is the newer one.
        assert "applied 2" in res.stdout and "rejected 6" in res.stdout and "proposed 1" in res.stdout, res.stdout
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
        assert len(runs) == 1 and len(runs[0]["applied"]) == 2 and len(runs[0]["rejected"]) == 6, runs
        why = " ".join(r["why"] for r in runs[0]["rejected"])
        assert "negation" in why and "identifier" in why, why
        assert "unknown op" in why and "not an active fact" in why and "already used" in why, why
        assert "same age" in why, why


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


def test_an_over_long_merge_is_put_into_the_crux_format_not_rejected():
    """74 merges in this repo's own runs were refused only because the rule line was too long."""
    with tempfile.TemporaryDirectory() as t:
        seed(t)
        text = ("Never block the stop hook on the graph build. The hook has a 5 s budget and the build takes "
                "longer than that on a large repository, so the chat would wait for it at the end of every turn.")
        assert len(text) > 160
        actions = {"actions": [{"op": "merge", "ids": ["a1", "a2"], "type": "gotcha", "subject": "hook budget", "text": text}]}
        with open(spec(t, "memory", "a.json"), "w") as fh:
            json.dump(actions, fh)
        res = run(t, "consolidate", "--apply", spec(t, "memory", "a.json"))
        assert "applied 1" in res.stdout, res.stdout + res.stderr
        facts = [read(os.path.join(spec(t, "memory", "facts"), n)) for n in os.listdir(spec(t, "memory", "facts"))]
        body = next(f for f in facts if "supersedes:" in f)
        assert "\nNever block the stop hook on the graph build.\n**Why:** The hook has a 5 s budget" in body, body


def test_facts_over_the_cap_are_archived_findable_and_restorable():
    """No model is reachable here, the case in which the fact count used to grow without limit."""
    with tempfile.TemporaryDirectory() as t:
        for n in range(6):
            write_fact(t, "c%02d" % n, "constraint", "rule %02d" % n, "Never skip rule number %d of the module." % n)
        for n in range(40):
            write_fact(t, "g%02d" % n, "gotcha", "gotcha %02d" % n, "Gotcha number %d is about module%02d only." % (n, n))
        write_fact(t, "young", "gotcha", "fresh trap", "A trap found today about the exporter.",
                   created=datetime.now().strftime("%Y-%m-%d"))
        write_fact(t, "proven", "gotcha", "used trap", "A trap that matched a chat's files.", created="2026-01-01")
        with open(spec(t, "memory", "fact-stats.json"), "w") as fh:
            json.dump({"facts": {"proven": {"hits": ["s1"], "injected": ["s1"]}}}, fh)
        set_state(t, last_attempt_at=datetime.now().isoformat(timespec="seconds"))
        res = run(t, "hygiene", "--log", "--session", "s1")
        assert "archived 8 unused fact(s) over the cap" in res.stdout, res.stdout + res.stderr
        live, gone = set(os.listdir(spec(t, "memory", "facts"))), os.listdir(spec(t, "memory", "archived"))
        assert len(live) == 40 and len(gone) == 8
        assert {"young.md", "proven.md"} | {"c%02d.md" % n for n in range(6)} <= live
        fid = sorted(gone)[0][:-3]
        assert fid in run(t, "search", "module" + fid[1:]).stdout
        assert "active again" in run(t, "consolidate", "--undo", fid).stdout
        res = run(t, "hygiene", "--log", "--session", "s2")  # one over again; the restored one stays
        assert fid + ".md" in os.listdir(spec(t, "memory", "facts")), res.stdout
        with open(spec(t, "automation.json"), "w") as fh:
            json.dump({"disabled": ["learn-consolidate"]}, fh)
        write_fact(t, "extra", "gotcha", "extra", "One more old trap about something else.")
        before = len(os.listdir(spec(t, "memory", "facts")))
        run(t, "hygiene", "--log", "--session", "s3")
        assert len(os.listdir(spec(t, "memory", "facts"))) == before


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for fn in tests:
        fn()
        print("  ok", fn.__name__)
    print("%d consolidate tests passed" % len(tests))


class _MergeFirstTwo(_FakeOllama):
    """Answers each prompt with one merge of the first two fact ids it shows."""

    def do_POST(self):
        import re
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        prompt = body["messages"][1]["content"]
        _MergeFirstTwo.prompts.append(prompt)
        _MergeFirstTwo.options.append(body.get("options") or {})
        ids = re.findall(r"^- id=(\S+)", prompt, re.M)[:2]
        reply = json.dumps({"actions": [{"op": "merge", "ids": ids, "subject": "merged %s" % ids[0],
                                         "text": "Facts %s and %s say one specific thing about the module." % tuple(ids)}]})
        out = json.dumps({"message": {"content": reply}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)


def test_backlog_over_the_cap_runs_one_pass_per_type_until_under_it():
    """Over FACT_CAP a run sends one prompt per fact type (merges and retirements only), stops once
    the count is under the cap, keeps staged candidates pending (no backlog prompt showed them),
    sizes Ollama's context to the prompt, and waits 1 h between runs instead of 24 h."""
    with tempfile.TemporaryDirectory() as t:
        for n in range(30):
            write_fact(t, "g%02d" % n, "gotcha", "gotcha %02d" % n, "Gotcha number %d is about part %d of the module." % (n, n))
        for n in range(12):
            write_fact(t, "d%02d" % n, "decision", "decision %02d" % n, "Decision number %d chose option %d for the module." % (n, n))
        with open(spec(t, "memory", "staged-candidates.jsonl"), "w") as fh:
            fh.write(json.dumps({"session_id": "s1", "candidate": "a correction from a chat", "status": "pending"}) + "\n")
        set_state(t, last_attempt_at=(datetime.now() - timedelta(hours=2)).isoformat(timespec="seconds"))
        _MergeFirstTwo.prompts, _MergeFirstTwo.options = [], []
        res = run(t, "consolidate", "--due")
        assert '"due": true' in res.stdout and "42 active facts" in res.stdout, res.stdout
        server = http.server.HTTPServer(("127.0.0.1", 0), _MergeFirstTwo)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            env = {"AGENT_SPEC_LLM": "ollama:fake", "AGENT_SPEC_OLLAMA_URL": "http://127.0.0.1:%d" % server.server_port}
            res = run(t, "consolidate", "--run", env=env)
        finally:
            server.shutdown()
        assert res.returncode == 0, res.stdout + res.stderr
        assert "applied 2" in res.stdout and "backlog: 2 of 2 pass(es), 40 active facts not awaiting retirement, cap 40" \
            in res.stdout, res.stdout
        first, second = _MergeFirstTwo.prompts
        assert "the 30 gotcha facts" in first and "id=d00" not in first, first[:300]
        assert "the 12 decision facts" in second and "id=g02" not in second
        assert "2 too many" in first and "Do not \"rewrite\"" in first
        assert all(o.get("num_ctx", 0) >= 4096 for o in _MergeFirstTwo.options), _MergeFirstTwo.options
        assert '"status": "pending"' in read(spec(t, "memory", "staged-candidates.jsonl"))
        again = run(t, "consolidate", "--run", env={"AGENT_SPEC_LLM": "none"})
        assert "not due" in again.stdout, again.stdout  # under the cap and counters reset


def test_backlog_skips_facts_that_already_wait_to_be_retired():
    """A pending retirement counts as gone for the cap and is not shown again, so the in-chat
    path and the job both move on to other facts instead of re-proposing the same ones."""
    with tempfile.TemporaryDirectory() as t:
        for n in range(42):  # constraints: their retirement waits for a person
            write_fact(t, "g%02d" % n, "constraint", "rule %02d" % n, "Rule number %d is about part %d of the module." % (n, n))
        with open(spec(t, "memory", "a.json"), "w") as fh:
            json.dump({"actions": [{"op": "retire", "id": "g00", "reason": "Stale: the module part it names is gone."}]}, fh)
        assert "proposed 1" in run(t, "consolidate", "--apply", spec(t, "memory", "a.json")).stdout
        assert os.path.isfile(spec(t, "memory", "proposed-retire", "g00.json"))
        prompt = run(t, "consolidate", "--prompt").stdout
        assert "id=g00" not in prompt and "id=g01" in prompt, prompt[-400:]
        assert "41 active facts, cap 40, so 1 too many" in prompt and "1 more already wait" in prompt
        assert "Backlog batch 1 of 1" in prompt
        with open(spec(t, "memory", "a.json"), "w") as fh:
            json.dump({"actions": [{"op": "retire", "id": "g01", "reason": "Stale: the module part it names is gone."}]}, fh)
        run(t, "consolidate", "--apply", spec(t, "memory", "a.json"))
        due = json.loads(run(t, "consolidate", "--due").stdout)
        assert "over the cap" not in due["reason"], due  # 42 active, 2 awaiting retirement: at the cap


def test_model_decides_retirements_and_conflicts_keep_the_newer_fact():
    """LL-021: a retirement is applied at once with an Undo; the older side of a conflict is
    retired; a constraint and anything past AUTO_RETIRE_MAX wait for a person; usage reaches
    the prompt as used=hits/injected."""
    with tempfile.TemporaryDirectory() as t:
        write_fact(t, "old", "decision", "port", "The dashboard listens on port 8000.", created="2026-09-01")
        write_fact(t, "new", "decision", "port now", "The dashboard listens on port 8765.", created="2026-11-01")
        write_fact(t, "hist", "gotcha", "old bug", "The Mac chats once showed empty; both causes are fixed.")
        write_fact(t, "rule", "constraint", "secrets", "Never read `.env` files in a hook.")
        write_fact(t, "spare", "gotcha", "spare", "A gotcha the model retires without a real reason.")
        stats = {"facts": {"hist": {"hits": [], "injected": ["c1", "c2", "c3"]}}}
        os.makedirs(spec(t, "memory"), exist_ok=True)
        with open(spec(t, "memory", "fact-stats.json"), "w") as fh:
            json.dump(stats, fh)
        assert "id=hist" in run(t, "consolidate", "--prompt").stdout
        assert "used=0/3" in run(t, "consolidate", "--prompt").stdout
        path = _actions(t, [{"op": "conflict", "ids": ["new", "old"], "note": "port changed"},
                            {"op": "retire", "id": "hist", "reason": "A bug report whose causes are both fixed: history only."},
                            {"op": "retire", "id": "rule", "reason": "Unsure whether hooks still read env files."},
                            {"op": "retire", "id": "spare", "reason": "No longer relevant."}])
        res = run(t, "consolidate", "--apply", path)
        assert "applied 2, proposed 1, rejected 1" in res.stdout, res.stdout + res.stderr
        assert "reason of at least" in res.stdout
        facts = sorted(os.listdir(spec(t, "memory", "facts")))
        assert facts == ["new.md", "rule.md", "spare.md"], facts
        assert sorted(os.listdir(spec(t, "memory", "forgotten"))) == ["hist.md", "old.md"]
        assert os.listdir(spec(t, "memory", "proposed-retire")) == ["rule.json"]
        last = json.loads(open(spec(t, "memory", "consolidation-runs.jsonl")).readlines()[-1])
        conflict = next(a for a in last["applied"] if a["op"] == "conflict")
        assert conflict["new_id"] == "old" and conflict["kept"] == "new" and "newer new" in conflict["reason"], conflict
        undo = run(t, "consolidate", "--undo", "old")
        assert undo.returncode == 0 and "active again" in undo.stdout, undo.stdout + undo.stderr
        assert os.path.isfile(spec(t, "memory", "facts", "old.md"))


def test_writing_past_70_facts_starts_one_background_run():
    # The started consolidation is detached and may still write here after the test returns, so the
    # cleanup must tolerate files appearing mid-removal (macOS CI raced on rmtree without this).
    t = tempfile.mkdtemp()
    try:
        for n in range(70):
            write_fact(t, "f%02d" % n, "gotcha", "gotcha %02d" % n, "Gotcha number %d is about part %d of the module." % (n, n))
        mark = spec(t, "memory", ".consolidate-autostart")
        off = run(t, "add", "--type", "gotcha", "--subject", "one more", "--", "A seventy-first fact about the module.",
                  env={"AGENT_SPEC_AUTO_CONSOLIDATE": "0"})
        assert off.returncode == 0 and "started a background" not in off.stdout and not os.path.exists(mark), off.stdout
        res = run(t, "add", "--type", "gotcha", "--subject", "two more", "--", "A seventy-second fact about the module.")
        assert "started a background consolidation run" in res.stdout and os.path.exists(mark), res.stdout
        again = run(t, "add", "--type", "gotcha", "--subject", "three more", "--", "A seventy-third fact about the module.")
        assert "started a background" not in again.stdout, again.stdout  # one start per hour
    finally:
        shutil.rmtree(t, ignore_errors=True)



class _RetireFirst(_FakeOllama):
    """Answers each prompt by retiring its first fact, and by merging and retiring its second."""

    def do_POST(self):
        import re
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        ids = re.findall(r"^- id=(\S+)", body["messages"][1]["content"], re.M)
        reply = json.dumps({"actions": [
            {"op": "retire", "id": ids[0], "reason": "Only history of a bug that has been fixed since."},
            {"op": "merge", "ids": ids[1:3], "subject": "merged", "text": "x" * 200},
            {"op": "retire", "id": ids[1], "reason": "Covered by the merged fact in this same answer."}]})
        out = json.dumps({"message": {"content": reply}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)


def test_a_local_model_only_proposes_retirements_and_merged_ids_are_not_retired():
    """The 2026-12-13 live run: qwen2.5-coder:7b retired 12 sound facts, some 'covered by' merges the
    validator rejected. A local model's retirements are proposals unless AGENT_SPEC_TRUST_LOCAL_MODEL=1,
    an id the same answer merges is never retired separately, and the cap holds across passes."""
    for trust in ("", "1"):
        with tempfile.TemporaryDirectory() as t:
            for n in range(45):
                write_fact(t, "g%02d" % n, "gotcha", "gotcha %02d" % n, "Gotcha number %d is about part %d." % (n, n))
            server = http.server.HTTPServer(("127.0.0.1", 0), _RetireFirst)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                env = {"AGENT_SPEC_LLM": "ollama:fake", "AGENT_SPEC_TRUST_LOCAL_MODEL": trust,
                       "AGENT_SPEC_OLLAMA_URL": "http://127.0.0.1:%d" % server.server_port}
                res = run(t, "consolidate", "--run", "--force", env=env)
            finally:
                server.shutdown()
            assert res.returncode == 0, res.stdout + res.stderr
            runs = [json.loads(l) for l in open(spec(t, "memory", "consolidation-runs.jsonl"))]
            why = " ".join(r["why"] for x in runs for r in x["rejected"])
            assert "that action decides it" in why, why
            retired = [a for x in runs for a in x["applied"] if a["op"] == "retire"]
            proposed = os.listdir(spec(t, "memory", "proposed-retire")) if os.path.isdir(
                spec(t, "memory", "proposed-retire")) else []
            if trust:
                assert len(retired) >= 1 and not proposed, (retired, proposed)
            else:
                assert not retired and proposed == ["g00.json"], (retired, proposed)
