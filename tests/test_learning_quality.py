#!/usr/bin/env python3
"""Wave D of the 2026-12-25 review: facts say the rule they carry.

- add (and promote, which calls add) puts the rule sentence first, with its negation;
- `reshape --apply` does the same once for facts already stored;
- a reversed rule ("Push to main", against "Never push to main") is not a duplicate;
- hygiene retires staged rows the current guards would refuse;
- a model whose last 3 runs left nothing that lasted is not asked again;
- a background run marks reviewed only the staged rows an action names.

Run: python3 -m pytest tests/test_learning_quality.py
"""
import json
import os
import subprocess
import sys
import tempfile
import time

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(REPO_DIR, "bin")
MEMORY = os.path.join(BIN, "agent-spec-memory.py")
sys.path.insert(0, BIN)

from aspec_memory import store  # noqa: E402

BACKGROUND_FIRST = ("The preToolUse risk gate treats edits and shell writes to the risk files as a protected "
                    "tier that asks first. The deny text never names the CLI, because the gated agent can run "
                    "shell commands and would otherwise approve its own action.")


def run(cwd, *args, env=None):
    return subprocess.run([sys.executable, MEMORY, *args], cwd=cwd, capture_output=True, text=True, timeout=120,
                          env=dict(os.environ, AGENT_SPEC_LLM="none", AGENT_SPEC_DIGEST_RELEVANCE="0", **(env or {})))


def py(cwd, code, env=None):
    res = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, %r)\n%s" % (BIN, code)], cwd=cwd,
                         capture_output=True, text=True, timeout=120, env=dict(os.environ, **(env or {})))
    assert res.returncode == 0, res.stdout + res.stderr
    return res.stdout


def write_fact(t, fid, body, subject="s", ftype="gotcha"):
    path = os.path.join(t, ".agent-spec", "memory", "facts", fid + ".md")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("---\nid: %s\ntype: %s\nsubject: %s\ncreated: 2026-12-01\nsource: test\n---\n%s\n"
                 % (fid, ftype, subject, body))
    return path


# ---------------------------------------------------------------- crux reshape

def test_reshape_moves_the_negated_rule_first_and_keeps_every_word():
    out = store.crux_reshape(BACKGROUND_FIRST)
    rule, _, why = out.partition("\n\n**Why:** ")
    assert rule.startswith("The deny text never names the CLI") and len(rule) <= store.RULE_CHARS, out
    assert "protected tier that asks first" in why
    words = lambda s: sorted(w.strip(".,").lower() for w in s.replace("**Why:**", "").split())
    assert words(out) == words(BACKGROUND_FIRST)  # moved, never reworded
    assert not store.rule_line(out).endswith("…")


def test_reshape_never_cuts_the_condition_a_rule_holds_under():
    """Review of c068280: "When X: never Y" became the rule line "Never Y", which reads as always."""
    for body in (
        "When AGENT_SPEC_UPKEEP is set to 0 on a shared CI runner with several checkouts in parallel: never "
        "start the background upkeep from the digest, because two passes would race on the lock file.",
        "If the dashboard is open while a release build runs in another terminal on the same checkout; the "
        "build must not touch ui/dist, since the live server serves straight from that folder to every tab.",
    ):
        assert store.crux_reshape(body) == body, body


def test_reshape_leaves_short_or_ruleless_bodies_and_never_changes_case():
    short = "Never block the stop hook on the graph build."
    assert store.crux_reshape(short) == short
    plain = ("npm run build in ui-src runs vite without type checking and once hid forty one type errors in the "
             "dashboard sources, which shipped in a release and broke the Runs page for a day.")
    assert store.crux_reshape(plain) == plain  # no sentence states a rule: rule_line cuts it as before
    lower = ("agent-spec-recall.py finds peers through mesh.json and never writes to a peer repo; reuse is "
             "logged only in the calling project's experience-reuse.jsonl with the repo and the citation.")
    assert store.crux_reshape(lower).startswith("agent-spec-recall.py finds peers")


def test_add_stores_the_rule_first_and_reshape_fixes_old_facts_once():
    with tempfile.TemporaryDirectory() as t:
        res = run(t, "add", "--type", "gotcha", "--subject", "risk gate", BACKGROUND_FIRST)
        assert "remembered:" in res.stdout, res.stdout + res.stderr
        fdir = os.path.join(t, ".agent-spec", "memory", "facts")
        body = open(os.path.join(fdir, os.listdir(fdir)[0]), encoding="utf-8").read().split("---\n", 2)[2]
        assert body.startswith("The deny text never names the CLI"), body
        assert "already recorded" in run(t, "add", "--type", "gotcha", "--subject", "risk gate", BACKGROUND_FIRST
                                         ).stdout.lower()
        old = write_fact(t, "old1", BACKGROUND_FIRST)
        dry = run(t, "reshape")
        assert "1 fact(s) would be reshaped" in dry.stdout and BACKGROUND_FIRST in open(old).read(), dry.stdout
        assert "1 fact(s) reshaped" in run(t, "reshape", "--apply").stdout
        assert open(old).read().split("---\n", 2)[2].startswith("The deny text never names the CLI")
        assert "0 fact(s)" in run(t, "reshape", "--apply").stdout


# ---------------------------------------------------------------- polarity

def test_a_reversed_rule_is_not_already_said():
    with tempfile.TemporaryDirectory() as t:
        write_fact(t, "n1", "Never push to main directly from a feature chat.", subject="push policy")
        out = py(t, "from aspec_memory.consolidate import already_said\nfrom aspec_memory.common import load_facts\n"
                    "f = load_facts()\n"
                    "print(already_said('Push to main directly from a feature chat.', f),"
                    " already_said('Never push to main directly from a feature chat.', f))")
        assert out.split() == ["False", "True"], out


# ---------------------------------------------------------------- staged re-check

def test_hygiene_retires_staged_rows_the_current_guard_refuses():
    with tempfile.TemporaryDirectory() as t:
        os.makedirs(os.path.join(t, "bin"))
        open(os.path.join(t, "bin", "real.py"), "w").close()
        old = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 45 * 86400))
        new = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        rows = [
            {"key": "missing:bin/real.py", "kind": "missing_path", "candidate": "`bin/real.py` does not exist"},
            {"key": "missing:job_runner.py", "kind": "missing_path",
             "candidate": "`job_runner.py` does not exist; a chat asked for it (moved, renamed, or never there)"},
            {"key": "missing:x/real.py", "kind": "missing_path", "candidate": "`x/real.py` does not exist; the file is `bin/real.py`"},
            {"key": "whole:a.md", "kind": "whole_file_read", "count": 1, "first_ts": old, "candidate": "`a.md` read whole"},
            {"key": "whole:b.md", "kind": "whole_file_read", "count": 1, "first_ts": new, "candidate": "`b.md` read whole"},
            {"kind": "correction", "candidate": "a correction from a chat", "ts": old},
        ]
        path = os.path.join(t, ".agent-spec", "memory", "staged-candidates.jsonl")
        os.makedirs(os.path.dirname(path))
        with open(path, "w") as fh:
            for n, r in enumerate(rows):
                fh.write(json.dumps(dict(r, session_id="s%d" % n, status="pending")) + "\n")
        out = run(t, "hygiene").stdout
        assert "re-checked staged candidates: 1 expired, 2 stale" in out, out
        got = [json.loads(line)["status"] for line in open(path)]
        assert got == ["stale", "stale", "pending", "expired", "pending", "pending"], got


# ---------------------------------------------------------------- consolidation runs

def _runs(t, rows):
    path = os.path.join(t, ".agent-spec", "memory", "consolidation-runs.jsonl")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as fh:
        for r in rows:
            fh.write(json.dumps(r) + "\n")


def test_a_model_with_no_lasting_effect_is_detected():
    with tempfile.TemporaryDirectory() as t:
        write_fact(t, "kept", "Keep this fact about the module boundary in place.")
        undone = {"model": "ollama:small", "applied": [{"op": "merge", "new_id": "gone1", "replaced": ["a", "b"]}]}
        _runs(t, [undone, {"model": "ollama:small", "applied": []}, undone])
        code = ("from aspec_memory.consolidate import no_lasting_effect\n"
                "print(no_lasting_effect('ollama:small'), no_lasting_effect('ollama:other'))")
        assert py(t, code).split() == ["True", "False"]
        _runs(t, [undone, undone, {"model": "ollama:small", "applied": [{"op": "rewrite", "new_id": "kept"}]}])
        assert py(t, code).split() == ["False", "False"]  # one action still holds


def test_background_run_marks_only_the_staged_rows_an_action_names():
    with tempfile.TemporaryDirectory() as t:
        write_fact(t, "f1", "Keep this fact about the module boundary in place.")
        path = os.path.join(t, ".agent-spec", "memory", "staged-candidates.jsonl")
        with open(path, "w") as fh:
            for n in range(3):
                fh.write(json.dumps({"session_id": "s%d" % n, "candidate": "correction %d" % n, "status": "pending"}) + "\n")
        code = ("import json\nfrom aspec_memory.consolidate import apply_actions, _staged_pending\n"
                "shown = _staged_pending()\n"
                "r = apply_actions([{'op': 'skip', 'staged': [2]}], 'ollama:small', staged=shown, named_only=True)\n"
                "print(r['staged_reviewed'])")
        assert py(t, code).strip() == "1"
        assert [json.loads(line)["status"] for line in open(path)] == ["pending", "pending", "reviewed"]


def test_every_staged_writer_waits_for_the_shared_lock():
    """Review of c068280: five writers rewrote staged-candidates.jsonl without a lock, so the stop
    hook's friction row could be lost to a hygiene or consolidation pass running at the same time."""
    writers = {
        "receipt": ("import importlib.util, os\n"
                    "s = importlib.util.spec_from_file_location('r', %r)\n"
                    "m = importlib.util.module_from_spec(s); s.loader.exec_module(m)\n"
                    "m.stage_candidates(os.getcwd(), 's1', 'task', ['Use ranged reads for large files.'])\n")
                   % os.path.join(BIN, "agent-spec-receipt.py"),
        "hygiene": "from aspec_memory import consolidate\nconsolidate.recheck_staged()\n",
        "retention": "from aspec_memory import snapshots\nsnapshots._stage_learnings([('gotcha', 'x', 'n')])\n",
    }
    for name, code in writers.items():
        with tempfile.TemporaryDirectory() as t:
            lock = os.path.join(t, ".agent-spec", "memory", "staged-candidates.jsonl.lock")
            os.makedirs(os.path.dirname(lock))
            holder = subprocess.Popen([sys.executable, "-c", (
                "import fcntl, time\nfh = open(%r, 'a+')\nfcntl.flock(fh, fcntl.LOCK_EX)\n"
                "print('held', flush=True)\ntime.sleep(1.2)\n") % lock], stdout=subprocess.PIPE, text=True)
            assert holder.stdout.readline().strip() == "held"
            began = time.time()
            py(t, code)
            waited = time.time() - began
            holder.wait()
            assert waited >= 0.5, "%s did not wait for the lock (%.2fs)" % (name, waited)
