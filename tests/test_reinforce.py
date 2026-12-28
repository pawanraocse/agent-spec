#!/usr/bin/env python3
"""Tests for reinforcement and decay (LL-007). A hit is measured, never guessed: the fact was
injected into a chat (metrics/injections.jsonl) and that chat then used a file the fact links to
(an edit, a direct read, a command naming at most 2 files; not a search or sweep), from
metrics/events.jsonl x memory/links.json. Code only counts; the counts drive confidence, expiry
and digest order.

Run: python3 tests/test_reinforce.py
"""
import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MEMORY = os.path.join(REPO_DIR, "bin", "agent-spec-memory.py")
TODAY = datetime.now()


def day(n):
    return (TODAY + timedelta(days=n)).strftime("%Y-%m-%d")


def run(cwd, *args, env=None):
    e = dict(os.environ, AGENT_SPEC_LLM="none")
    e.update(env or {})
    return subprocess.run([sys.executable, MEMORY, *args], cwd=cwd, capture_output=True, text=True, env=e)


def spec(t, *parts):
    return os.path.join(t, ".agent-spec", *parts)


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def fact(t, fid, ftype, subject, body, created, extra=""):
    write(spec(t, "memory", "facts", fid + ".md"),
          "---\nid: %s\ntype: %s\nsubject: %s\ncreated: %s\nsource: test\n%s---\n%s\n"
          % (fid, ftype, subject, created, extra, body))


def frontmatter(t, fid):
    raw = open(spec(t, "memory", "facts", fid + ".md"), encoding="utf-8").read()
    return dict(l.split(": ", 1) for l in raw.split("---")[1].strip().splitlines())


def project(t, chats_touching_a=3, other_chats=3):
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
    for rel in ("hooks/a.py", "bin/b.py", "bin/c.py", "docs/x.md"):
        write(os.path.join(t, rel), "x = 1\n")
    write(os.path.join(t, ".gitignore"), ".agent-spec/\n")
    for argv in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "init"]):
        subprocess.run(["git"] + argv, cwd=t, env=env, check=True, capture_output=True)
    old = day(-120)
    fact(t, "fa", "gotcha", "a hook", "Keep `hooks/a.py` fail-open.", old, "expires: %s\n" % day(20))
    fact(t, "fb", "decision", "b module", "`bin/b.py` owns the cache.", old)
    fact(t, "fc", "constraint", "c rule", "Never import from `bin/c.py` in hooks.", old)
    fact(t, "fd", "gotcha", "loose", "Prefer small commits over large ones.", old)
    inj, events = [], []
    for n in range(chats_touching_a + other_chats):
        conv = "conv-%d" % n
        ts = (TODAY - timedelta(days=5 + n)).strftime("%Y-%m-%dT10:00:00+0000")
        inj.append({"ts": ts, "conversation_id": conv, "facts": [
            "- [gotcha] a hook: Keep `hooks/a.py` fail-open.", "- [decision] b module: `bin/b.py` owns the cache.",
            "- [constraint] c rule: Never import from `bin/c.py` in hooks."]})
        target = "hooks/a.py" if n < chats_touching_a else "docs/x.md"
        events.append({"ts": ts, "event": "postToolUse", "conversation_id": conv, "tool_name": "Read",
                       "target": "file_path=%s" % os.path.join(t, target), "status": "ok"})
    events.append({"ts": ts, "event": "postToolUse", "conversation_id": "conv-0", "tool_name": "Shell",
                   "target": "command=python3 hooks/a.py --check", "status": "ok"})
    write(spec(t, "metrics", "injections.jsonl"), "".join(json.dumps(r) + "\n" for r in inj))
    write(spec(t, "metrics", "events.jsonl"), "".join(json.dumps(r) + "\n" for r in events))


def stats(t):
    return json.load(open(spec(t, "memory", "fact-stats.json")))["facts"]


def test_hits_reward_and_decay_are_measured_and_idempotent():
    with tempfile.TemporaryDirectory() as t:
        project(t)
        res = run(t, "reinforce")
        assert res.returncode == 0, res.stdout + res.stderr
        s = stats(t)
        assert sorted(s["fa"]["hits"]) == ["conv-0", "conv-1", "conv-2"], s["fa"]
        assert len(s["fa"]["injected"]) == 6 and s["fb"]["hits"] == [] and s["fc"]["hits"] == []
        fa = frontmatter(t, "fa")
        assert fa["confidence"] == "HIGH" and fa["expires"] == day(90), fa  # 3 hits: up a level, longer life
        assert frontmatter(t, "fb")["expires"] == day(14)  # linked, injected 6 times, never used: decays
        assert "expires" not in frontmatter(t, "fc")  # constraints never decay
        assert "expires" not in frontmatter(t, "fd")  # unlinked: no measurement, so no decay
        assert "rewarded 1" in res.stdout and "decaying 1" in res.stdout, res.stdout
        again = run(t, "reinforce")
        assert "rewarded 0" in again.stdout and "decaying 0" in again.stdout, again.stdout
        assert len(stats(t)["fa"]["hits"]) == 3
        assert frontmatter(t, "fa")["expires"] == day(90)



def test_only_use_scores_a_hit_not_a_search_sweep_subagent_or_failure():
    """Goal 3, finding 4 of the 2026-12-25 review: a hit is an edit, a direct read or a command
    naming at most 2 files; a fact is not credited for a file a search happened to open."""
    with tempfile.TemporaryDirectory() as t:
        project(t, chats_touching_a=0, other_chats=6)
        ts = (TODAY - timedelta(days=5)).strftime("%Y-%m-%dT10:00:00+0000")
        noise = [
            {"tool_name": "Shell", "target": "command=grep -rn cache bin/b.py hooks/a.py", "status": "ok"},
            {"tool_name": "Shell", "target": "command=cat bin/b.py bin/c.py hooks/a.py docs/x.md", "status": "ok"},
            {"tool_name": "Read", "target": "file_path=%s" % os.path.join(t, "bin/b.py"), "status": "ok",
             "parent_tool_call_id": "task-1"},
            {"event": "postToolUseFailure", "tool_name": "Read", "target": "file_path=%s" % os.path.join(t, "bin/b.py"),
             "status": "error"},
        ]
        used = [
            {"event": "afterFileEdit", "file_path": os.path.join(t, "bin/b.py")},
            {"tool_name": "Shell", "target": "command=cd %s && sed -n 1,20p bin/b.py | head" % t, "status": "ok"},
        ]
        noise += [  # review of aecf8fb: a Grep logged with file_path=, and a lookup run through python3
            {"tool_name": "Grep", "target": "file_path=%s" % os.path.join(t, "bin/b.py"), "status": "ok"},
            {"tool_name": "Shell", "target": "command=python3 bin/graphify-cli.py query --file bin/b.py", "status": "ok"},
            {"tool_name": "Shell", "target": "command=bash -c \"grep -n cache bin/b.py\"", "status": "ok"},
            {"tool_name": "Shell", "target": "command=git -C %s grep -n cache bin/b.py" % t, "status": "ok"},
        ]
        # A real use stays one when the same command stages more files than DIRECT_MAX.
        used.append({"tool_name": "Shell", "status": "ok",
                     "target": "command=python3 bin/b.py && git add bin/c.py docs/x.md hooks/a.py"})
        rows = [dict({"ts": ts, "event": "postToolUse", "conversation_id": "conv-%d" % n}, **r)
                for n, r in [(0, noise[0]), (1, noise[1]), (2, noise[2]), (3, noise[3]), (4, used[0]), (5, used[1]),
                             (1, noise[4]), (2, noise[5]), (3, noise[6]), (0, noise[7]), (3, used[2])]]
        with open(spec(t, "metrics", "events.jsonl"), "a", encoding="utf-8") as fh:
            fh.write("".join(json.dumps(r) + "\n" for r in rows))
        res = run(t, "reinforce")
        assert res.returncode == 0, res.stdout + res.stderr
        # conv-3: its failed read does not score, its `python3 bin/b.py && git add ...` does.
        assert sorted(stats(t)["fb"]["hits"]) == ["conv-3", "conv-4", "conv-5"], stats(t)["fb"]
        # conv-0 ran `python3 hooks/a.py` (the fixture): use. Its grep and conv-1's 4-file cat are not.
        assert stats(t)["fa"]["hits"] == ["conv-0"], stats(t)["fa"]

def test_no_decay_without_enough_recent_activity():
    with tempfile.TemporaryDirectory() as t:
        project(t, chats_touching_a=1, other_chats=1)  # 2 active chats: too little evidence of disuse
        res = run(t, "reinforce")
        assert "decaying 0" in res.stdout, res.stdout
        assert "expires" not in frontmatter(t, "fb")
        assert "confidence" not in frontmatter(t, "fa")  # 1 hit is not 3


def test_review_recurrence_marks_effective_and_ineffective():
    with tempfile.TemporaryDirectory() as t:
        project(t)
        fact(t, "fe", "gotcha", "ranged reads", "Read files over 300 lines with a range.", day(-30),
             "addresses: whole_file_read\n")
        fact(t, "fi", "gotcha", "retries", "Do not retry a failed tool call unchanged.", day(-30),
             "addresses: failed_tool_retry\n")
        for n, (when, cats) in enumerate([(-40, ["whole_file_read", "failed_tool_retry"]),
                                          (-35, ["whole_file_read"]),
                                          (-10, ["failed_tool_retry", "failed_tool_retry"]), (-5, [])]):
            write(spec(t, "metrics", "reviews", "r%d.json" % n), json.dumps({
                "conversation_id": "r%d" % n, "session_started": day(when) + "T10:00:00Z",
                "findings": [{"category": c} for c in cats]}))
        assert run(t, "reinforce").returncode == 0
        s = stats(t)
        assert s["fe"]["verdict"] == "fewer" and s["fi"]["verdict"] == "more", (s["fe"], s["fi"])
        cands = json.loads(run(t, "consolidate", "--json").stdout)
        assert cands["ineffective"] == ["fi"], cands["ineffective"]


def test_digest_breaks_ties_by_measured_confidence():
    with tempfile.TemporaryDirectory() as t:
        fact(t, "p1", "decision", "plain", "Plain decision about the build.", "2026-10-01")
        fact(t, "p2", "decision", "proven", "Proven decision about the build.", "2026-10-01", "confidence: HIGH\n")
        out = run(t, "digest", env={"AGENT_SPEC_DIGEST_RELEVANCE": "0"}).stdout.splitlines()
        assert out[0].startswith("- [decision] proven"), out


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for fn in tests:
        fn()
        print("  ok", fn.__name__)
    print("%d reinforce tests passed" % len(tests))
