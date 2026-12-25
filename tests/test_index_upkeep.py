#!/usr/bin/env python3
"""Wave C of the 2026-12-25 review: the project index stays current.

- import cycles are reported as clusters, the same on every build;
- PROJECT-INDEX.md gets a machine block that every build rewrites, with notes kept;
- arch-check flags backticked paths in CONSTITUTION.md that no longer exist;
- a project onboarded before the stamp existed gets `.onboarded.json` backfilled.

Run: python3 -m pytest tests/test_index_upkeep.py
"""
import importlib.util
import json
import os
import random
import subprocess
import sys
import tempfile

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(REPO_DIR, "bin")
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}


def _load(name, filename):
    spec = importlib.util.spec_from_file_location(name, os.path.join(BIN, filename))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


build = _load("graphify_build_c", "graphify-build.py")
cli = _load("graphify_cli_c", "graphify-cli.py")
ensure = _load("agent_spec_ensure_c", "agent-spec-ensure.py")


def git(root, *args):
    res = subprocess.run(["git", "-C", root, "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", *args],
                         capture_output=True, text=True, timeout=20, env=dict(os.environ, **GIT_ENV))
    assert res.returncode == 0, res.stderr
    return res.stdout.strip()


# ---------------------------------------------------------------- cycles

def test_cycles_are_clusters_and_do_not_depend_on_order():
    edges = [("a", "b"), ("b", "c"), ("c", "a"), ("c", "d"), ("d", "e"), ("e", "d"), ("f", "f"), ("g", "a"),
             ("h", "i")]
    want = [["a", "b", "c"], ["d", "e"], ["f"]]
    for seed in range(6):  # the old walk gave a different count per insertion order
        shuffled = edges[:]
        random.Random(seed).shuffle(shuffled)
        adj = {}
        for src, dst in shuffled:
            adj.setdefault(src, set()).add(dst)
        assert build.find_cycles(adj) == want
        assert cli._clusters(adj) == want


def test_a_long_chain_does_not_hit_the_recursion_limit():
    adj = {"n%05d" % i: {"n%05d" % (i + 1)} for i in range(5000)}
    adj["n05000"] = {"n00000"}
    clusters = build.find_cycles(adj)
    assert len(clusters) == 1 and len(clusters[0]) == 5001


# ---------------------------------------------------------------- PROJECT-INDEX.md

STATS = {"files": 302, "internal_edges": 803, "external_packages": 4, "test_files": 127, "cycles": 2,
         "cycle_files": 15, "most_depended": [("bin/x.py", 9)], "top_external": [("react", 30)]}


def _block(files=302):
    from collections import Counter
    return build.project_index_block("Python", Counter({"bin/aspec_memory": 10}), dict(STATS, files=files))


def test_legacy_index_gets_the_block_and_loses_its_stale_scale_section():
    legacy = ("# Project Index\n\n> Written by /agent-spec-onboard.\n\n## Project Overview\n**Version**: 2.1.0\n\n"
              "## Scale (Graphify, 2026-12-06)\n| Source files | 235 |\n\n## Commands (verbatim)\n- `make`\n")
    merged = build.merge_project_index(legacy, _block())
    assert "| Source files | 302 |" in merged and "235" not in merged
    assert "**Version**: 2.1.0" in merged and "## Commands (verbatim)" in merged  # notes kept
    assert "`bin/aspec_memory/` 10" in merged
    assert merged.index(build.INDEX_START) < merged.index("## Project Overview")


def test_marked_block_is_rewritten_in_place_and_notes_around_it_are_kept():
    first = build.merge_project_index("# Project Index\n\n## Notes\nmine\n", _block(302))
    second = build.merge_project_index(first + "\n## More notes\nalso mine\n", _block(310))
    assert "| Source files | 310 |" in second and "| Source files | 302 |" not in second
    assert second.count(build.INDEX_START) == 1 and "mine" in second and "also mine" in second
    assert build.merge_project_index(second, _block(310)) == second  # nothing changed: no rewrite


# ---------------------------------------------------------------- CONSTITUTION.md paths

def test_arch_check_names_constitution_paths_that_are_gone():
    with tempfile.TemporaryDirectory() as t:
        git(t, "init", "-q")
        os.makedirs(os.path.join(t, "bin"))
        os.makedirs(os.path.join(t, ".agent-spec"))
        open(os.path.join(t, "bin", "real.py"), "w").close()
        with open(os.path.join(t, ".agent-spec", "CONSTITUTION.md"), "w", encoding="utf-8") as fh:
            fh.write("Uses `bin/real.py`, `real.py`, `bin/gone.sh:12`, `old_design.md`, `bin/`, "
                     "`.agent-spec/runtime.json`, `git log`, `<path>` and `*.py`.\n")
        res = subprocess.run([sys.executable, os.path.join(BIN, "agent-spec-memory.py"), "arch-check", "--json"],
                             cwd=t, capture_output=True, text=True, timeout=60)
        data = json.loads(res.stdout)
        assert data["stale_doc_paths"] == {"CONSTITUTION.md": ["bin/gone.sh", "old_design.md"]}, data
        assert any("CONSTITUTION.md names path(s) that no longer exist" in e for e in data["errors"])


# ---------------------------------------------------------------- onboarding stamp backfill

def _onboarded_repo(t, header):
    git(t, "init", "-q", "-b", "main")
    open(os.path.join(t, "a.py"), "w").close()
    git(t, "add", "a.py")
    git(t, "commit", "-q", "-m", "one")
    first = git(t, "rev-parse", "HEAD")
    os.makedirs(os.path.join(t, ".agent-spec"))
    with open(os.path.join(t, ".agent-spec", "PROJECT-INDEX.md"), "w", encoding="utf-8") as fh:
        fh.write(header)
    open(os.path.join(t, "b.py"), "w").close()
    git(t, "add", "b.py")
    git(t, "commit", "-q", "-m", "two")
    return first


def test_backfill_uses_the_commit_the_index_header_names():
    with tempfile.TemporaryDirectory() as t:
        first = _onboarded_repo(t, "# Project Index\n\n> against `main @ %s` and a fresh index.\n")
        first_short = first[:7]
        with open(os.path.join(t, ".agent-spec", "PROJECT-INDEX.md"), "w", encoding="utf-8") as fh:
            fh.write("# Project Index\n\n> against `main @ %s` and a fresh index.\n" % first_short)
        stamp = ensure.backfill_onboard_stamp(t, False)
        assert stamp and stamp["head_sha"] == first and stamp["backfilled"] is True
        assert json.load(open(os.path.join(t, ".agent-spec", ".onboarded.json")))["head_sha"] == first
        assert ensure.backfill_onboard_stamp(t, False) is None  # once


def test_backfill_falls_back_to_the_last_commit_before_the_docs():
    with tempfile.TemporaryDirectory() as t:
        git(t, "init", "-q", "-b", "main")
        base = 1_700_000_000
        shas = []
        for i, name in enumerate(("one", "two", "three")):
            os.environ["GIT_COMMITTER_DATE"] = os.environ["GIT_AUTHOR_DATE"] = "@%d +0000" % (base + i * 3600)
            try:
                git(t, "commit", "-q", "--allow-empty", "-m", name)
            finally:
                del os.environ["GIT_COMMITTER_DATE"], os.environ["GIT_AUTHOR_DATE"]
            shas.append(git(t, "rev-parse", "HEAD"))
        os.makedirs(os.path.join(t, ".agent-spec"))
        index = os.path.join(t, ".agent-spec", "PROJECT-INDEX.md")
        with open(index, "w", encoding="utf-8") as fh:
            fh.write("# Project Index\n")
        os.utime(index, (base + 3600 + 60, base + 3600 + 60))  # written just after "two"
        stamp = ensure.backfill_onboard_stamp(t, False)
        assert stamp and stamp["head_sha"] == shas[1], (stamp, shas)


def test_no_backfill_when_onboarding_is_still_needed_or_check_only():
    with tempfile.TemporaryDirectory() as t:
        _onboarded_repo(t, "# Project Index\n")
        assert ensure.backfill_onboard_stamp(t, True) is None
        open(os.path.join(t, ".agent-spec", ".onboarding-needed"), "w").close()
        assert ensure.backfill_onboard_stamp(t, False) is None
        assert not os.path.exists(os.path.join(t, ".agent-spec", ".onboarded.json"))
