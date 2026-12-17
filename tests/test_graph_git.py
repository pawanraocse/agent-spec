#!/usr/bin/env python3
"""H-011 branch-aware graph and H-021 build-failure status.

Run: python3 tests/test_graph_git.py
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(REPO_DIR, "bin")


def git(root, *args):
    subprocess.run(["git", "-C", root, "-c", "user.email=t@example.invalid", "-c", "user.name=t"] + list(args),
                   check=True, capture_output=True)


def make_repo():
    t = tempfile.mkdtemp()
    os.makedirs(os.path.join(t, ".agent-spec", "graph"))
    with open(os.path.join(t, "a.py"), "w") as fh:
        fh.write("import b\n")
    with open(os.path.join(t, "b.py"), "w") as fh:
        fh.write("X = 1\n")
    git(t, "init", "-q", "-b", "main")
    git(t, "add", "-A")
    git(t, "commit", "-q", "-m", "init")
    return t


def build(root):
    subprocess.run([sys.executable, os.path.join(BIN, "graphify-build.py"), "--quiet"], cwd=root,
                   check=True, capture_output=True)
    with open(os.path.join(root, ".agent-spec", "graph", "knowledge-graph.json")) as fh:
        return json.load(fh)


def digest_module(root):
    spec = importlib.util.spec_from_file_location("digest_under_test", os.path.join(BIN, "agent-spec-digest.py"))
    mod = importlib.util.module_from_spec(spec)
    cwd = os.getcwd()
    os.chdir(root)
    try:
        spec.loader.exec_module(mod)
    finally:
        os.chdir(cwd)
    mod.ROOT = root
    mod.SPEC = os.path.join(root, ".agent-spec")
    return mod


def test_graph_records_branch_and_sha():
    t = make_repo()
    try:
        g = build(t)["git"]
        head = subprocess.run(["git", "-C", t, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        assert g["branch"] == "main" and g["head_sha"] == head, g
        assert g["dirty"] is False and g["operation"] is None and g["conflicts"] == 0, g
    finally:
        shutil.rmtree(t)


def test_digest_flags_a_branch_switch():
    t = make_repo()
    try:
        build(t)
        git(t, "checkout", "-q", "-b", "feature")
        with open(os.path.join(t, "c.py"), "w") as fh:
            fh.write("import a\n")
        git(t, "add", "-A")
        git(t, "commit", "-q", "-m", "c")
        d = digest_module(t)
        line = d.graph_line()
        assert "graph reflects: main @" in line, line
        assert "HEAD is now" in line, line
        g = build(t)["git"]
        assert g["branch"] == "feature", g
        assert "HEAD is now" not in d.graph_line()
    finally:
        shutil.rmtree(t)


def test_merge_in_progress_is_labelled():
    t = make_repo()
    try:
        git(t, "checkout", "-q", "-b", "other")
        with open(os.path.join(t, "b.py"), "w") as fh:
            fh.write("X = 2\n")
        git(t, "commit", "-qam", "other")
        git(t, "checkout", "-q", "main")
        with open(os.path.join(t, "b.py"), "w") as fh:
            fh.write("X = 3\n")
        git(t, "commit", "-qam", "main")
        subprocess.run(["git", "-C", t, "-c", "user.email=t@example.invalid", "-c", "user.name=t",
                        "merge", "other"], capture_output=True)  # conflicts on purpose
        g = build(t)["git"]
        assert g["operation"] == "merge" and g["conflicts"] == 1, g
        label = digest_module(t).git_label(g)
        assert "built during a merge with 1 conflicted file(s)" in label, label
    finally:
        shutil.rmtree(t)


def test_failed_build_is_recorded_and_kept():
    t = tempfile.mkdtemp()
    try:
        spec = importlib.util.spec_from_file_location("gb", os.path.join(BIN, "graphify-build.py"))
        gb = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(gb)
        gb.OUTPUT_DIR = t
        gb.write_status({"state": "failed", "finished": "2026-11-18T10:00:00", "error": "ValueError: boom"})
        gb.write_status({"state": "ok", "finished": "2026-11-18T10:05:00", "files": 2})
        with open(os.path.join(t, ".status.json")) as fh:
            status = json.load(fh)
        assert status["state"] == "ok"
        assert status["last_failure"]["error"] == "ValueError: boom", status
    finally:
        shutil.rmtree(t)


def test_crash_writes_failed_status():
    t = make_repo()
    try:
        # A graph dir that is a file makes the build crash after argument parsing.
        graph = os.path.join(t, ".agent-spec", "graph")
        shutil.rmtree(graph)
        out = os.path.join(t, "out")
        os.makedirs(out)
        os.makedirs(os.path.join(out, "knowledge-graph.json"))  # a directory where the file goes
        res = subprocess.run([sys.executable, os.path.join(BIN, "graphify-build.py"), "--quiet", "--out", out],
                             cwd=t, capture_output=True, text=True)
        assert res.returncode != 0
        with open(os.path.join(out, ".status.json")) as fh:
            status = json.load(fh)
        assert status["state"] == "failed" and status["error"], status
    finally:
        shutil.rmtree(t)



def test_unchanged_tree_takes_the_fast_path():
    """H-043: a second build with nothing changed leaves the graph alone; a change, or a new
    commit, does the real build."""
    t = make_repo()
    try:
        build(t)
        graph = os.path.join(t, ".agent-spec", "graph", "knowledge-graph.json")
        before = os.path.getmtime(graph)
        build(t)
        with open(os.path.join(t, ".agent-spec", "graph", ".status.json")) as fh:
            assert json.load(fh).get("noop") is True
        assert os.path.getmtime(graph) == before
        with open(os.path.join(t, "b.py"), "a") as fh:
            fh.write("Y = 2\n")
        build(t)
        with open(os.path.join(t, ".agent-spec", "graph", ".status.json")) as fh:
            status = json.load(fh)
        assert not status.get("noop") and status["reparsed"] == 1, status
    finally:
        shutil.rmtree(t)


def test_commit_without_structural_change_leaves_tracked_files_alone():
    """A rebuild after committing the graph changes only the build time and the git block;
    the committed files keep their bytes, so the tree stays clean, and the digest still
    reports the new HEAD from .status.json."""
    t = make_repo()
    try:
        build(t)
        gdir = os.path.join(t, ".agent-spec", "graph")
        names = ("knowledge-graph.json", "KNOWLEDGE-GRAPH.md")
        before = {}
        for n in names:
            with open(os.path.join(gdir, n), "rb") as fh:
                before[n] = fh.read()
        git(t, "add", "-A")
        git(t, "commit", "-q", "-m", "graph")
        build(t)
        for n in names:
            with open(os.path.join(gdir, n), "rb") as fh:
                assert fh.read() == before[n], n + " was rewritten"
        line = digest_module(t).graph_line()
        assert "HEAD is now" not in line, line
    finally:
        shutil.rmtree(t)

def test_automation_build_logs_its_outcome():
    """HA-006: a build the stop hook launched (AGENT_SPEC_AUTOMATION set) appends how it ended
    to metrics/automation.jsonl; a build run by hand appends nothing."""
    t = make_repo()
    try:
        log = os.path.join(t, ".agent-spec", "metrics", "automation.jsonl")
        build(t)
        assert not os.path.exists(log)
        env = dict(os.environ, AGENT_SPEC_AUTOMATION="graph-refresh", AGENT_SPEC_AUTOMATION_SESSION="s1")
        for _ in range(2):
            subprocess.run([sys.executable, os.path.join(BIN, "graphify-build.py"), "--quiet"], cwd=t,
                           check=True, capture_output=True, env=env)
        rows = [json.loads(l) for l in open(log)]
        assert [r["status"] for r in rows] == ["ok", "ok"], rows
        assert rows[-1]["reason"] == "graph already current" and rows[-1]["session"] == "s1", rows
        assert all(r["name"] == "graph-refresh" and isinstance(r["duration_ms"], int) for r in rows), rows
    finally:
        shutil.rmtree(t)


def status(root):
    with open(os.path.join(root, ".agent-spec", "graph", ".status.json")) as fh:
        return json.load(fh)


def test_branch_round_trip_reparses_nothing():
    """Gap 1: switching back to a branch serves its files from the displaced-version store."""
    t = make_repo()
    try:
        build(t)
        git(t, "checkout", "-q", "-b", "feature")
        with open(os.path.join(t, "b.py"), "w") as fh:
            fh.write("X = 1\nY = 2\n")
        git(t, "commit", "-q", "-am", "feature")
        build(t)
        assert status(t)["reparsed"] == 1, status(t)
        git(t, "checkout", "-q", "main")
        g = build(t)
        assert status(t)["reparsed"] == 0, status(t)
        assert g["git"]["branch"] == "main", g["git"]
        git(t, "checkout", "-q", "feature")
        build(t)
        assert status(t)["reparsed"] == 0, status(t)
    finally:
        shutil.rmtree(t)


def test_touched_unchanged_file_is_not_reparsed():
    t = make_repo()
    try:
        build(t)
        path = os.path.join(t, "b.py")
        st = os.stat(path)
        os.utime(path, (st.st_atime, st.st_mtime + 5))
        build(t)
        assert status(t)["reparsed"] == 0, status(t)
    finally:
        shutil.rmtree(t)


def onboard_done(root):
    subprocess.run([sys.executable, os.path.join(BIN, "agent-spec-memory.py"), "onboard-done"], cwd=root,
                   check=True, capture_output=True)


def test_onboard_done_stamps_and_clears_flag():
    t = make_repo()
    try:
        flag = os.path.join(t, ".agent-spec", ".onboarding-needed")
        open(flag, "w").close()
        onboard_done(t)
        assert not os.path.exists(flag)
        with open(os.path.join(t, ".agent-spec", ".onboarded.json")) as fh:
            stamp = json.load(fh)
        assert stamp["branch"] == "main" and len(stamp["head_sha"]) == 40, stamp
    finally:
        shutil.rmtree(t)


def test_digest_flags_onboarding_docs_from_another_branch():
    """Gap 2: docs written on main, chat opened on feature, are called out; small drift on the
    same branch is not."""
    t = make_repo()
    try:
        onboard_done(t)
        mod = digest_module(t)
        assert mod.onboard_drift_line() == ""
        with open(os.path.join(t, "c.py"), "w") as fh:
            fh.write("Z = 3\n")
        git(t, "add", "-A")
        git(t, "commit", "-q", "-m", "small")
        assert mod.onboard_drift_line() == "", "one file on the same branch is not drift"
        git(t, "checkout", "-q", "-b", "feature")
        with open(os.path.join(t, "d.py"), "w") as fh:
            fh.write("W = 4\n")
        git(t, "add", "-A")
        git(t, "commit", "-q", "-m", "feature")
        line = mod.onboard_drift_line()
        assert "onboarding docs describe main @" in line and " file(s) differ from feature @" in line, line
        assert "/agent-spec-onboard" in line, line
    finally:
        shutil.rmtree(t)


def test_onboarding_drift_says_nothing_when_git_cannot_answer():
    """Finding 3: a git timeout is unknown, not "that commit is no longer in this history"."""
    t = make_repo()
    try:
        onboard_done(t)
        git(t, "checkout", "-q", "-b", "feature")
        with open(os.path.join(t, "d.py"), "w") as fh:
            fh.write("W = 4\n")
        git(t, "add", "-A")
        git(t, "commit", "-q", "-m", "feature")
        mod = digest_module(t)
        real = mod.subprocess.run

        def slow_diff(cmd, *a, **kw):
            if "diff" in cmd:
                raise subprocess.TimeoutExpired(cmd, 2)
            return real(cmd, *a, **kw)
        mod.subprocess.run = slow_diff
        try:
            assert mod.onboard_drift_line() == ""
        finally:
            mod.subprocess.run = real
        with open(os.path.join(t, ".agent-spec", ".onboarded.json"), "w") as fh:
            json.dump({"branch": "main", "head_sha": "0" * 40}, fh)
        assert "no longer in this history" in mod.onboard_drift_line()
    finally:
        shutil.rmtree(t)


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for fn in tests:
        fn()
        print("  ok", fn.__name__)
    print("%d graph git tests passed" % len(tests))
