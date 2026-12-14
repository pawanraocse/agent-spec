#!/usr/bin/env python3
"""Graphify arch-brief indexing and surfacing in query / context.

Run: python3 tests/test_graph_arch.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(REPO_DIR, "bin")


def _git(root, *args):
    subprocess.run(
        ["git", "-C", root, "-c", "user.email=t@example.invalid", "-c", "user.name=t"] + list(args),
        check=True,
        capture_output=True,
    )


def _make_repo():
    t = tempfile.mkdtemp()
    os.makedirs(os.path.join(t, ".agent-spec", "arch"), exist_ok=True)
    os.makedirs(os.path.join(t, "pkg"), exist_ok=True)
    with open(os.path.join(t, "a.py"), "w", encoding="utf-8") as fh:
        fh.write("import b\n")
    with open(os.path.join(t, "b.py"), "w", encoding="utf-8") as fh:
        fh.write("X = 1\n")
    with open(os.path.join(t, "pkg", "c.py"), "w", encoding="utf-8") as fh:
        fh.write("def alpha_flow():\n    return 2\n")
    with open(os.path.join(t, ".agent-spec", "arch", "alpha.md"), "w", encoding="utf-8") as fh:
        fh.write(
            "---\n"
            "topic: alpha-flow\n"
            "modules: [pkg]\n"
            "files: [a.py]\n"
            "updated: 2026-12-14\n"
            "---\n"
            "# Alpha flow\n\n"
            "- Keep a.py decoupled from pkg/c.py.\n"
        )
    _git(t, "init", "-q", "-b", "main")
    _git(t, "add", "-A")
    _git(t, "commit", "-q", "-m", "init")
    return t


def _run_py(root, script, *args):
    return subprocess.run(
        [sys.executable, os.path.join(BIN, script), *args],
        cwd=root,
        capture_output=True,
        text=True,
    )


def test_graphify_surfaces_matching_arch_briefs_and_rebuilds_on_brief_edit():
    t = _make_repo()
    try:
        build = _run_py(t, "graphify-build.py", "--quiet")
        assert build.returncode == 0, build.stderr
        graph_path = os.path.join(t, ".agent-spec", "graph", "knowledge-graph.json")
        graph = json.load(open(graph_path, encoding="utf-8"))
        assert len(graph.get("arch_briefs") or []) == 1, graph.get("arch_briefs")
        assert graph["arch_briefs"][0]["topic"] == "alpha-flow"

        q = _run_py(t, "graphify-cli.py", "query", "--file", "a.py")
        assert q.returncode == 0, q.stderr
        assert "[ARCH BRIEFS]" in q.stdout and ".agent-spec/arch/alpha.md" in q.stdout, q.stdout

        ctx = _run_py(t, "graphify-cli.py", "context", "--task", "alpha flow in a")
        assert ctx.returncode == 0, ctx.stderr
        assert "[ARCH BRIEFS]" in ctx.stdout and ".agent-spec/arch/alpha.md" in ctx.stdout, ctx.stdout

        # Updating the arch brief must invalidate unchanged_since_last_build and refresh topic
        brief_path = os.path.join(t, ".agent-spec", "arch", "alpha.md")
        raw = open(brief_path, encoding="utf-8").read().replace("alpha-flow", "alpha-flow-v2")
        open(brief_path, "w", encoding="utf-8").write(raw + "\n- Extra note.\n")
        build2 = _run_py(t, "graphify-build.py", "--quiet")
        assert build2.returncode == 0, build2.stderr
        graph2 = json.load(open(graph_path, encoding="utf-8"))
        assert graph2["arch_briefs"][0]["topic"] == "alpha-flow-v2", graph2["arch_briefs"]
    finally:
        shutil.rmtree(t)


if __name__ == "__main__":
    test_graphify_surfaces_matching_arch_briefs_and_rebuilds_on_brief_edit()
    print("1 graph arch test passed")
