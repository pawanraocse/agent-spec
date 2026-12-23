#!/usr/bin/env python3
"""Background upkeep (bin/agent-spec-upkeep.py): what a pass runs, when one starts, and that a project
is set up, loaded and given its digest by the one command the raw-code skill runs.

Run: python3 -m pytest -q tests/test_upkeep.py
"""
import importlib.util
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(REPO, "bin")
ON = dict(os.environ, AGENT_SPEC_UPKEEP="1", AGENT_SPEC_LLM="none")

_spec = importlib.util.spec_from_file_location("upkeep_test", os.path.join(BIN, "agent-spec-upkeep.py"))
upkeep = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(upkeep)


@pytest.fixture
def project(tmp_path):
    spec_bin = tmp_path / ".agent-spec" / "bin"
    spec_bin.mkdir(parents=True)
    for name in ("agent-spec-upkeep.py", "agent-spec-memory.py", "agent-spec-thread.py", "agent-spec-digest.py",
                 "agent-spec-platform.py", "agent-spec-phantoms.py"):
        shutil.copy(os.path.join(BIN, name), spec_bin)
    for package in ("aspec_memory", "aspec_platform"):
        shutil.copytree(os.path.join(BIN, package), spec_bin / package,
                        ignore=shutil.ignore_patterns("__pycache__", "ui"))
    facts = tmp_path / ".agent-spec" / "memory" / "facts"
    facts.mkdir(parents=True)
    (facts / "f1.md").write_text("---\nid: f1\ntype: gotcha\nsubject: clock\ncreated: 2026-12-01\nsource: t\n---\n"
                                 "The clock is mocked in every test.\n")
    (tmp_path / "app.py").write_text("def total(rows):\n    return sum(rows)\n")
    return str(tmp_path)


def script(root, *args, env=ON):
    return subprocess.run([sys.executable, os.path.join(root, ".agent-spec", "bin", "agent-spec-upkeep.py"), *args],
                          cwd=root, capture_output=True, text=True, env=env, timeout=120)


def wait_for(path, seconds=60):
    end = time.time() + seconds
    while time.time() < end:
        if os.path.exists(path):
            return True
        time.sleep(0.2)
    return False


def test_a_pass_runs_every_step_and_loads_the_database(project):
    out = script(project).stdout
    assert out.count(": ok") == 4, out
    conn = sqlite3.connect(os.path.join(project, ".agent-spec", "platform", "platform.db"))
    assert conn.execute("SELECT COUNT(*) FROM memory_facts").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0] >= 1
    conn.close()
    with open(os.path.join(project, ".agent-spec", "metrics", "automation.jsonl")) as fh:
        assert any(json.loads(ln)["name"] == "db-ingest" and json.loads(ln)["status"] == "ok" for ln in fh)
    assert "not due" in script(project, "--if-stale", "24").stdout
    assert "ingest   ok" in script(project, "--status").stdout


def test_switches_lock_and_missing_platform(project):
    spec = os.path.join(project, ".agent-spec")
    with open(os.path.join(spec, "automation.json"), "w") as fh:
        json.dump({"disabled": ["db-ingest"]}, fh)
    assert "ingest: off" in script(project, "--steps", "ingest").stdout
    os.remove(os.path.join(spec, "automation.json"))
    os.remove(os.path.join(spec, "bin", "agent-spec-platform.py"))
    assert "ingest: not installed" in script(project, "--steps", "ingest").stdout
    open(os.path.join(spec, ".upkeep.lock"), "w").close()
    assert "another pass is running" in script(project, "--steps", "rotate").stdout
    old = time.time() - upkeep.LOCK_STALE_S - 60
    os.utime(os.path.join(spec, ".upkeep.lock"), (old, old))  # left by a killed pass
    assert "rotate: ok" in script(project, "--steps", "rotate").stdout
    assert "off" in script(project, env=dict(ON, AGENT_SPEC_UPKEEP="0")).stdout


def test_one_failing_step_does_not_stop_the_next(project):
    with open(os.path.join(project, ".agent-spec", "bin", "agent-spec-platform.py"), "w") as fh:
        fh.write("import sys\nsys.exit('boom')\n")
    out = script(project, "--steps", "ingest,rotate").stdout
    assert "ingest: failed: boom" in out and "rotate: ok" in out


def test_rotate_and_retain_log_a_row_only_when_they_moved_something(project):
    spec = os.path.join(project, ".agent-spec")
    log = os.path.join(spec, "metrics", "automation.jsonl")

    def rows():
        if not os.path.exists(log):
            return {}
        with open(log) as fh:
            return {r["name"]: r for r in map(json.loads, fh)}

    script(project, "--steps", "rotate,retain", "--session", "c1")
    assert rows() == {}, "nothing to do: no row"
    with open(os.path.join(spec, "SESSION-SNAPSHOT.md"), "w") as fh:
        for day in range(28, 0, -1):
            fh.write("## 2026-11-%02d\n\n%s\n\n" % (day, "Worked on the parser. " * 200))
    with open(os.path.join(spec, "retention.json"), "w") as fh:
        json.dump({"max_bytes": 100000, "days": 1}, fh)
    os.makedirs(os.path.join(spec, "metrics"), exist_ok=True)
    with open(os.path.join(spec, "metrics", "events.jsonl"), "w") as fh:
        for n in range(6000):
            fh.write(json.dumps({"ts": "2026-01-01T00:00:00Z", "id": n, "pad": "x" * 200}) + "\n")
    out = script(project, "--steps", "rotate,retain", "--session", "c1").stdout
    assert "rotate: ok" in out and "retain: ok" in out, out
    got = rows()
    assert got["snapshot-rotate"]["reason"].startswith("archived ") and got["snapshot-rotate"]["session"] == "c1", got
    assert "events.jsonl: 6000 rows" in got["log-retention"]["reason"], got


def test_chat_start_begins_a_pass_only_when_the_last_one_is_old(project):
    state = os.path.join(project, ".agent-spec", ".upkeep.json")
    digest = [sys.executable, os.path.join(project, ".agent-spec", "bin", "agent-spec-digest.py")]
    subprocess.run(digest, cwd=project, capture_output=True, env=ON, check=True)
    assert wait_for(state), "the digest did not start the first pass"
    first = os.path.getmtime(state)
    subprocess.run(digest, cwd=project, capture_output=True, env=ON, check=True)
    time.sleep(1)
    assert os.path.getmtime(state) == first


def test_session_end_runs_every_step(project):
    subprocess.run([sys.executable, os.path.join(REPO, "hooks", "cursor-session-end.py")], cwd=project, text=True,
                   input=json.dumps({"hook_event_name": "sessionEnd", "conversation_id": "c1"}),
                   capture_output=True, env=ON, check=True)
    state = os.path.join(project, ".agent-spec", ".upkeep.json")
    assert wait_for(state)
    with open(state) as fh:
        assert json.load(fh)["steps"] == {"update": "current", "rotate": "ok", "hygiene": "ok", "retain": "ok",
                                         "ingest": "ok"}


def test_a_newer_clone_reaches_the_project_at_chat_end(project, tmp_path_factory):
    home, clone = tmp_path_factory.mktemp("home"), tmp_path_factory.mktemp("clone")
    skills = home / ".cursor" / "skills"
    skills.mkdir(parents=True)
    (skills / ".agent-spec-root").write_text(str(clone))
    (clone / "VERSION").write_text("9.9.9\n")
    (clone / "bin").mkdir()
    (clone / "bin" / "agent-spec-ensure.py").write_text("open('ensured', 'w').close()\n")
    rules = os.path.join(project, ".cursor", "rules")
    os.makedirs(rules)
    env = dict(ON, HOME=str(home), USERPROFILE=str(home))
    for stamp, expect in (("9.9.9", "update: current"), ("2.0.0", "update: ok")):
        with open(os.path.join(rules, "agent-spec.mdc"), "w") as fh:
            fh.write("---\nversion: %s\n---\n" % stamp)
        assert expect in script(project, "--steps", "update", env=env).stdout
        assert os.path.exists(os.path.join(project, "ensured")) == (stamp == "2.0.0")
    assert "update" not in script(project, "--steps", "rotate", env=env).stdout


def test_one_command_readies_a_new_project(tmp_path):
    """What /agent-spec-raw-code runs in a project that has never seen agent-spec."""
    home, root = tmp_path / "home", tmp_path / "app"
    home.mkdir()
    root.mkdir()
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    for n in range(6):
        (root / ("mod_%d.py" % n)).write_text('def load_row(row_id):\n    if row_id:\n        return {"id": row_id, "a": "b", '
                                              '"c": "d", "e": "f"}\n    return {"id": "none"}\n')
    res = subprocess.run([sys.executable, os.path.join(BIN, "agent-spec-ensure.py")], cwd=root, capture_output=True,
                         text=True, env=dict(ON, HOME=str(home)), timeout=240)
    out = json.loads(res.stdout)
    assert res.returncode == 0 and out["registered"] == "installed" and out["database"] == "loading", out
    assert out["next"] == "/agent-spec-onboard"
    assert "Python 4-space, double quotes" in out["digest"] and "ONBOARDING NEEDED" in out["digest"]
    assert wait_for(str(root / ".agent-spec" / ".upkeep.json"), 120)
    state = json.loads((root / ".agent-spec" / ".upkeep.json").read_text())
    assert set(state["steps"].values()) == {"ok"}, state
    assert (root / ".agent-spec" / "platform" / "platform.db").is_file()
