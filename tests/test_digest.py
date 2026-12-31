#!/usr/bin/env python3
"""Tests for the sessionStart digest: graph freshness (T-003), onboarding nudge (T-004),
team defaults (T-032) and doctor line (T-054).

Run: python3 tests/test_digest.py
"""
import fcntl
import importlib.util
import json
import os
import shutil
import subprocess
import time
import sys
import tempfile

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(REPO_DIR, "bin")


def make_project():
    t = tempfile.mkdtemp()
    spec = os.path.join(t, ".agent-spec")
    os.makedirs(os.path.join(spec, "bin"))
    os.makedirs(os.path.join(spec, "graph"))
    for name in ("agent-spec-digest.py", "graphify-build.py", "agent-spec-memory.py",
                 "agent-spec-doctor.py"):
        src = os.path.join(BIN, name)
        if os.path.exists(src):
            shutil.copy(src, os.path.join(spec, "bin", name))
    shutil.copytree(os.path.join(BIN, "aspec_memory"), os.path.join(spec, "bin", "aspec_memory"),  # H-083
                    ignore=shutil.ignore_patterns("__pycache__"))
    with open(os.path.join(t, "app.py"), "w") as fh:
        fh.write("import os\n\ndef main():\n    return os.getcwd()\n")
    return t


def digest(project, env=None):
    e = dict(os.environ)
    e.update(env or {})
    res = subprocess.run([sys.executable, os.path.join(project, ".agent-spec", "bin",
                                                       "agent-spec-digest.py")],
                         cwd=project, capture_output=True, text=True, env=e)
    assert res.returncode == 0, res.stderr
    return res.stdout


def test_graph_freshness_incremental_then_fresh():
    t = make_project()
    try:
        first = digest(t)
        assert "graph: incremental (" in first, first
        second = digest(t)
        assert "graph: incremental" not in second and "graph: fresh" not in second, second  # nothing to act on
        with open(os.path.join(t, "app.py"), "a") as fh:
            fh.write("\n# touched\n")
        third = digest(t)
        assert "graph: incremental (" in third and "1 reparsed" in third, third
    finally:
        shutil.rmtree(t)


def test_graph_stale_lock_held():
    t = make_project()
    try:
        digest(t)  # build once so a graph exists
        lock = open(os.path.join(t, ".agent-spec", "graph", ".build.lock"), "w")
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        out = digest(t)
        assert "graph: stale (lock held" in out, out
        fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
        lock.close()
    finally:
        shutil.rmtree(t)


def test_graph_stale_timeout_names_manual_rebuild():
    t = make_project()
    try:
        out = digest(t, {"AGENT_SPEC_BUILD_TIMEOUT": "0.001"})
        assert "stale (timeout" in out, out
        assert "agent-spec-index" in out, "must name the manual rebuild path"
        # The build is detached, not killed: it finishes after the digest gave up waiting.
        graph = os.path.join(t, ".agent-spec", "graph", "knowledge-graph.json")
        lock = os.path.join(t, ".agent-spec", "graph", ".build.lock")
        deadline = time.time() + 30
        while time.time() < deadline:
            if os.path.isfile(graph) and os.path.isfile(lock):
                with open(lock) as fh:  # released only when the builder has written everything
                    try:
                        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except OSError:
                        pass
            time.sleep(0.1)
        assert os.path.isfile(graph), "timed-out build must keep running in the background"
    finally:
        shutil.rmtree(t)


def test_graph_not_built_when_builder_missing():
    t = make_project()
    try:
        os.remove(os.path.join(t, ".agent-spec", "bin", "graphify-build.py"))
        out = digest(t)
        assert "graph: not built" in out and "agent-spec-index" in out, out
    finally:
        shutil.rmtree(t)


def test_onboarding_nudge():
    t = make_project()
    try:
        flag = os.path.join(t, ".agent-spec", ".onboarding-needed")
        assert "/agent-spec-onboard" not in digest(t)
        open(flag, "w").close()
        out = digest(t)
        assert "run `/agent-spec-onboard` now" in out, out
        os.remove(flag)
        assert "/agent-spec-onboard" not in digest(t)
    finally:
        shutil.rmtree(t)


def test_team_yaml_line():
    t = make_project()
    try:
        with open(os.path.join(t, ".agent-spec", "team.yaml"), "w") as fh:
            fh.write("# team defaults\njava_version: 17\nsdlc_track: fast-track\n")
        out = digest(t)
        assert "team: java_version=17 sdlc_track=fast-track" in out, out
    finally:
        shutil.rmtree(t)


def test_team_yaml_bad_value_is_ignored_not_fatal():
    t = make_project()
    try:
        with open(os.path.join(t, ".agent-spec", "team.yaml"), "w") as fh:
            fh.write("sdlc_track: warp-speed\n::: not yaml\n")
        out = digest(t)
        assert "<agent-spec-digest>" in out
        assert "warp-speed" not in out, "invalid enum values must not be injected"
    finally:
        shutil.rmtree(t)


def test_digest_carries_warm_resume_from_newest_dated_snapshot():
    """P4-009: title, files to load and open items of the newest dated section, so a new
    chat does not open SESSION-SNAPSHOT.md (about 9 KB) to find them."""
    t = make_project()
    try:
        old = "## 2026-11-12 — superseded-work\n\n### Open\n- stale item\n\n### Load next session\n`old.py`\n\n"
        new = ("## 2026-11-13 (night) — newest work\n\n### Done\n- **Built** the thing\n\n### Open\n"
               "- **First** open item\n- second open item " + "x" * 300 + "\n\n### Load next session\n"
               "`bin/a.py` (`fn`), `hooks/b.py`\n\n")
        with open(os.path.join(t, ".agent-spec", "SESSION-SNAPSHOT.md"), "w") as fh:
            fh.write(old + new + "## Archived sections\n- 2026-10-01 — rotated\n")
        out = digest(t)
        assert "last session: 2026-11-13 (night) — newest work" in out, out
        assert "  load: `bin/a.py` (`fn`), `hooks/b.py`" in out, out
        assert "  open: First open item" in out, out
        assert "stale item" not in out and "superseded-work" not in out, out
        block = [ln for ln in out.splitlines() if ln.startswith(("last session:", "  load:", "  open:"))]
        assert sum(len(ln) + 1 for ln in block) <= 600, block
    finally:
        shutil.rmtree(t)


def test_digest_size_cap():
    t = make_project()
    try:
        open(os.path.join(t, ".agent-spec", ".onboarding-needed"), "w").close()
        with open(os.path.join(t, ".agent-spec", "team.yaml"), "w") as fh:
            fh.write("java_version: 17\nsdlc_track: full\n")
        out = digest(t)
        assert len(out.encode()) <= 2700, len(out.encode())
    finally:
        shutil.rmtree(t)


def test_doctor_line_present():
    t = make_project()
    try:
        out = digest(t)
        doctor = subprocess.run([sys.executable, os.path.join(t, ".agent-spec", "bin", "agent-spec-doctor.py"), "--line"],
                                cwd=t, capture_output=True, text=True).stdout.strip()
        if doctor.startswith("doctor: OK"):
            assert "doctor:" not in out, out  # an OK line asks nothing of the chat
        else:
            assert doctor[:60] in out, (doctor, out)
    finally:
        shutil.rmtree(t)


def _put_fact(t, fid, ftype, subject, body, extra=""):
    d = os.path.join(t, ".agent-spec", "memory", "facts")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, fid + ".md"), "w") as fh:
        fh.write("---\nid: %s\ntype: %s\nsubject: %s\ncreated: 2026-10-01\nsource: test\n%s---\n%s\n"
                 % (fid, ftype, subject, extra, body))


def _remembered(out):
    return out.split("remembered:")[1].split("Do NOT open")[0]


def test_digest_skips_expired_and_superseded_facts():
    t = make_project()
    try:
        _put_fact(t, "keep", "constraint", "keeper", "Always keep this active constraint visible.")
        _put_fact(t, "exp", "constraint", "expiring", "Stale expired constraint text here.",
                  "expires: 2020-01-01\n")
        _put_fact(t, "old", "decision", "queue", "Old superseded queue decision text.", "status: superseded\n")
        _put_fact(t, "new", "decision", "queue", "New queue decision replaces the old one.",
                  "supersedes: old\nversion: 2\n")
        mem = _remembered(digest(t))
        assert "active constraint" in mem and "New queue decision" in mem, mem
        assert "Stale expired" not in mem and "Old superseded" not in mem, mem
    finally:
        shutil.rmtree(t)


def test_digest_unchanged_for_v1_only_facts():
    t = make_project()
    try:
        _put_fact(t, "one", "gotcha", "ci", "Jenkins agents have no network access to npm.")
        _put_fact(t, "two", "constraint", "json", "Always use Jackson for serialization.")
        before = _remembered(digest(t))
        # the same facts with explicit v2 'active' metadata must render byte-identically
        _put_fact(t, "one", "gotcha", "ci", "Jenkins agents have no network access to npm.",
                  "status: active\nconfidence: HIGH\n")
        assert _remembered(digest(t)) == before
        assert "- [constraint] json: Always use Jackson for serialization." in before
        assert before.index("[constraint]") < before.index("[gotcha]")
    finally:
        shutil.rmtree(t)


def test_digest_expired_fact_only_does_not_print_remembered_header():
    t = make_project()
    try:
        _put_fact(t, "exp", "gotcha", "ci", "Expired gotcha is the only fact stored.", "expires: 2020-01-01\n")
        assert "remembered:" not in digest(t)
    finally:
        shutil.rmtree(t)


def test_digest_surfaces_staged_learning_candidate():
    t = make_project()
    try:
        mem_dir = os.path.join(t, ".agent-spec", "memory")
        os.makedirs(mem_dir, exist_ok=True)
        staged_file = os.path.join(mem_dir, "staged-candidates.jsonl")
        with open(staged_file, "w") as fh:
            fh.write(json.dumps({
                "session_id": "test-sid",
                "ts": "2026-11-07T20:00:00Z",
                "task": "fix export",
                "candidate": "no, that is wrong - use csv",
                "status": "pending"
            }) + "\n")
        out = digest(t)
        assert 'learning candidate: "no, that is wrong - use csv"' in out, out
        with open(staged_file, "w") as fh:  # friction rows (LL-008) go to consolidation, not the chat
            fh.write(json.dumps({"key": "whole:a.py", "kind": "whole_file_read", "count": 3,
                                 "candidate": "`a.py` was read whole", "status": "pending"}) + "\n")
        assert "learning candidate" not in digest(t)
        with open(staged_file, "w") as fh:  # so do bullets from an archived month: old news to this chat
            fh.write(json.dumps({"kind": "archive-correction", "session_id": "archive:2026-09-16",
                                 "candidate": "correction (archived session): x", "status": "pending"}) + "\n")
        assert "learning candidate" not in digest(t)
    finally:
        shutil.rmtree(t)


def test_digest_over_the_cap_keeps_guidance_and_closing_tag():
    t = make_project()
    cwd = os.getcwd()
    try:
        os.chdir(t)  # the module reads its project from the working directory at import
        spec = importlib.util.spec_from_file_location(
            "digest_cap", os.path.join(t, ".agent-spec", "bin", "agent-spec-digest.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        full = mod.build_digest()
        mod.MAX_BYTES = len(full) - 50
        out = mod.build_digest()
        assert "[truncated]" in out, out
        kept = out.split("\n[truncated]\n")[0].split("\n")
        assert kept[-1] in full.split("\n"), kept[-1]  # no line cut in half
        assert out.rstrip().endswith("</agent-spec-digest>"), out[-200:]
        assert "graph before grep or Read" in out and "Do NOT open PROJECT-INDEX.md" in out
        assert len(out) <= mod.MAX_BYTES, (len(out), mod.MAX_BYTES)
    finally:
        os.chdir(cwd)
        shutil.rmtree(t)


def _load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _ends_on_a_boundary(original, clipped):
    """A clipped line is a prefix of the original followed by a space or clause mark, never mid-word."""
    if not clipped.endswith("…"):
        return clipped == original
    kept = clipped[:-1]
    return original.startswith(kept) and original[len(kept)] in " .,;:—-"


def test_clip_text_ends_on_a_clause_then_a_word():
    """H-066: cut at the last sentence or clause end under the cap, else at a word end."""
    mod = _load(os.path.join(BIN, "agent-spec-digest.py"), "digest_clip")
    clause = "Commit the wave 0 work and the rebuilt bundle; then see CI green and look at both halves"
    out = mod._clip_text(clause, 80)
    assert out == "Commit the wave 0 work and the rebuilt bundle…", out
    words = "alpha beta gamma delta epsilon zeta eta theta iota kappa lambda"
    out = mod._clip_text(words, 30)
    assert out == "alpha beta gamma delta…", out
    assert _ends_on_a_boundary(words, out)
    dash = "Graph context ranking is tuned on evals — damping symbol hits in large files by a power law"
    out = mod._clip_text(dash, 70)
    assert out == "Graph context ranking is tuned on evals…", out
    exact = "one two three four"
    assert mod._clip_text(exact + " five", len(exact) + 1) == exact + "…", "a cut on a space keeps the word"
    assert mod._clip_text("short", 140) == "short"


def test_this_repos_open_and_remembered_lines_never_end_mid_word():
    """H-066 over this repo's own snapshot and facts, when the clone has them (.agent-spec is untracked)."""
    spec_dir = os.path.join(REPO_DIR, ".agent-spec")
    snap = os.path.join(spec_dir, "SESSION-SNAPSHOT.md")
    facts_dir = os.path.join(spec_dir, "memory", "facts")
    if not (os.path.isfile(snap) and os.path.isdir(facts_dir)):
        return
    if not any(n.endswith(".md") for n in os.listdir(facts_dir)):
        return
    digest_mod = _load(os.path.join(BIN, "agent-spec-digest.py"), "digest_repo")
    sys.path.insert(0, BIN)  # H-083: the memory code is the aspec_memory package beside the script
    from aspec_memory.common import parse_fact
    from aspec_memory.store import rule_line
    with open(snap, encoding="utf-8") as fh:
        text = fh.read()
    checked = 0
    for section in text.split("\n## ")[1:]:
        for item in digest_mod._bullets("## " + section, "Open", 20):
            assert _ends_on_a_boundary(item, digest_mod._clip_text(item, 140)), item
            checked += 1
    for name in sorted(os.listdir(facts_dir)):
        if not name.endswith(".md"):
            continue
        fact = parse_fact(os.path.join(facts_dir, name))
        body = (fact or {}).get("body") or ""
        first = next((l.strip() for l in body.strip().split("\n") if l.strip()), "")
        assert _ends_on_a_boundary(first, rule_line(body)), name
        checked += 1
    assert checked, "the repo had a snapshot and facts but no line was checked"


def test_research_nudge_is_opt_in_and_follows_every_days():
    import datetime
    t = make_project()
    try:
        assert "research due" not in digest(t)  # never run: the folder does not exist
        folder = os.path.join(t, ".agent-spec", "research")
        os.makedirs(folder)
        assert "research due" not in digest(t)  # folder but no dated report
        day = lambda n: (datetime.date.today() - datetime.timedelta(days=n)).isoformat()
        open(os.path.join(folder, day(3) + ".md"), "w").close()
        assert "research due" not in digest(t)
        os.remove(os.path.join(folder, day(3) + ".md"))
        open(os.path.join(folder, day(15) + ".md"), "w").close()
        open(os.path.join(folder, "notes.md"), "w").close()  # not a dated report: ignored
        out = digest(t)
        assert "research due (last %s): `/agent-spec-hub-runner research`" % day(15) in out, out
        with open(os.path.join(folder, "config.json"), "w") as fh:
            json.dump({"every_days": 30}, fh)
        assert "research due" not in digest(t)
        with open(os.path.join(folder, "config.json"), "w") as fh:
            fh.write("{not json")  # a broken config falls back to 14 days
        assert "research due" in digest(t)
        with open(os.path.join(t, ".agent-spec", "automation.json"), "w") as fh:
            json.dump({"disabled": ["research-nudge"]}, fh)
        assert "research due" not in digest(t)
    finally:
        shutil.rmtree(t)


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for fn in tests:
        fn()
        print("  ok", fn.__name__)
    print("%d digest tests passed" % len(tests))
