#!/usr/bin/env python3
"""Wave A of the 2026-12-25 review: Claude Code parity.

- agent-spec-claude-ingest.py turns Claude Code transcripts into the rows the learning loop reads;
- the session-start hook answers Claude Code in its own shape and skips a resumed session;
- the preToolUse hook gives Claude Code its own shape outside a project too;
- `./install.sh` (when ~/.claude exists) links (never copies) hooks, output style and skills, and merges
  the hook entries into settings.json without touching anyone else's.

Run: python3 -m pytest tests/test_claude_code.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(REPO_DIR, "bin")
INGEST = os.path.join(BIN, "agent-spec-claude-ingest.py")
SESSION_START = os.path.join(REPO_DIR, "hooks", "cursor-session-start.py")
PRE_TOOL = os.path.join(REPO_DIR, "hooks", "cursor-pre-tool-use.py")
MERGE = os.path.join(REPO_DIR, "hooks", "merge-claude-settings.py")

DIGEST = ("<agent-spec-digest>\nstack: Python | 3 files\nremembered:\n"
          "- [gotcha] stop hook budget: Never block the stop hook on the graph build.\n"
          "- [decision] graph storage: The graph stays committed JSON.\nNo tools.\n</agent-spec-digest>")


def env_for(home):
    return dict(os.environ, HOME=home, WIN_CLAUDE_HOME=os.path.join(home, "no-windows"),
                AGENT_SPEC_LLM="none", WSL_DISTRO_NAME="")


def project_with_transcript(entries):
    home, proj = os.path.realpath(tempfile.mkdtemp()), os.path.realpath(tempfile.mkdtemp())
    os.makedirs(os.path.join(proj, ".agent-spec", "metrics"))
    tdir = os.path.join(home, ".claude", "projects", proj.replace(os.sep, "-"))
    os.makedirs(tdir)
    with open(os.path.join(tdir, "s1.jsonl"), "w") as fh:
        for e in entries:
            fh.write(json.dumps(e) + "\n")
    return home, proj, os.path.join(tdir, "s1.jsonl")


def user(text, ts, **extra):
    return dict({"type": "user", "sessionId": "s1", "timestamp": ts, "origin": {"kind": "human"},
                 "message": {"role": "user", "content": text}}, **extra)


def tool_call(n, name, tool_input, ts):
    return {"type": "assistant", "sessionId": "s1", "timestamp": ts,
            "message": {"content": [{"type": "tool_use", "id": "tu%d" % n, "name": name, "input": tool_input}]}}


def tool_result(n, text, ts, error=False):
    return {"type": "user", "sessionId": "s1", "timestamp": ts, "origin": {"kind": "human"},
            "message": {"content": [{"type": "tool_result", "tool_use_id": "tu%d" % n, "content": text,
                                     "is_error": error}]}}


ENTRIES = [
    {"type": "attachment", "sessionId": "s1", "timestamp": "2026-01-02T10:00:00.000Z",
     "attachment": {"type": "hook_success", "hookEvent": "SessionStart", "content": DIGEST, "stdout": DIGEST}},
    user("From now on, never push to main without running the tests first.", "2026-01-02T10:00:01.000Z"),
    user("<system-reminder>injected</system-reminder>", "2026-01-02T10:00:02.000Z", isMeta=True),
    user("This session is being continued from a previous conversation that ran out of context.",
         "2026-01-02T10:00:03.000Z"),
    user("<command-name>/agent-spec-snapshot</command-name>", "2026-01-02T10:00:04.000Z"),
    tool_call(1, "Read", {"file_path": "/x/app.py"}, "2026-01-02T10:00:05.000Z"),
    tool_result(1, "print(1)", "2026-01-02T10:00:06.000Z"),
    tool_call(2, "Bash", {"command": "pytest -q"}, "2026-01-02T10:00:07.000Z"),
    tool_result(2, "Exit code 1\nModuleNotFoundError: No module named 'foo'", "2026-01-02T10:00:08.000Z", True),
    tool_call(3, "Bash", {"command": "pytest -q"}, "2026-01-02T10:00:09.000Z"),
    tool_result(3, "Exit code 1\nModuleNotFoundError: No module named 'foo'", "2026-01-02T10:00:10.000Z", True),
    tool_call(4, "Read", {"file_path": "/x/big.md"}, "2026-01-02T10:00:11.000Z"),
    tool_result(4, "PreToolUse:Read hook error: [hook]: read it with a range", "2026-01-02T10:00:12.000Z", True),
]


def rows(proj, name):
    path = os.path.join(proj, ".agent-spec", "metrics", name)
    return [json.loads(line) for line in open(path)] if os.path.isfile(path) else []


def test_ingest_writes_prompts_tools_failures_and_the_digest_injection_once():
    home, proj, transcript = project_with_transcript(ENTRIES)
    res = subprocess.run([sys.executable, INGEST], cwd=proj, env=env_for(home), capture_output=True, text=True,
                         timeout=60)
    assert res.returncode == 0 and "2 prompt(s)" in res.stdout and "2 failure(s)" in res.stdout, res.stdout + res.stderr
    events = rows(proj, "events.jsonl")
    assert all(r["source"] == "claude-transcript" and r["conversation_id"] == "s1" for r in events)
    prompts = [r["prompt"] for r in events if r["event"] == "beforeSubmitPrompt"]
    assert prompts == ["From now on, never push to main without running the tests first.",
                       "/agent-spec-snapshot"], prompts
    assert [r["target"] for r in events if r["event"] == "postToolUse"] == ["file_path=/x/app.py"]
    fails = [r for r in events if r["event"] == "postToolUseFailure"]
    assert len(fails) == 2 and "ModuleNotFoundError" in fails[0]["error_message"]  # the hook nudge is not one
    inj = rows(proj, "injections.jsonl")
    assert len(inj) == 1 and inj[0]["facts"][0].startswith("- [gotcha] stop hook budget:"), inj
    assert "1 friction signature(s)" in res.stdout, res.stdout  # the same failure twice, session quiet
    again = subprocess.run([sys.executable, INGEST], cwd=proj, env=env_for(home), capture_output=True, text=True,
                           timeout=60)
    assert "0 prompt(s), 0 event(s)" in again.stdout and len(rows(proj, "events.jsonl")) == len(events), again.stdout
    with open(transcript, "a") as fh:  # a new line is read from where the last run stopped
        fh.write(json.dumps(user("And keep the changelog short.", "2026-01-02T11:00:00.000Z")) + "\n")
    third = subprocess.run([sys.executable, INGEST], cwd=proj, env=env_for(home), capture_output=True, text=True,
                           timeout=60)
    assert "1 prompt(s), 1 event(s)" in third.stdout, third.stdout


def test_ingested_prompts_reach_standing_instructions():
    home, proj, _ = project_with_transcript(ENTRIES)
    subprocess.run([sys.executable, INGEST], cwd=proj, env=env_for(home), capture_output=True, timeout=60)
    code = ("import sys; sys.path.insert(0, %r)\nfrom aspec_memory import directives\n"
            "class M:\n    all_threads = staticmethod(lambda r: [])\n    archived = staticmethod(lambda r: [])\n"
            "    history = staticmethod(lambda r, c: [])\n"
            "print([t for _, _, t in directives._asks(M, '.')])") % BIN
    out = subprocess.run([sys.executable, "-c", code], cwd=proj, capture_output=True, text=True, timeout=60)
    assert "never push to main" in out.stdout, out.stdout + out.stderr


def _hook(script, payload, cwd):
    return subprocess.run([sys.executable, script], input=json.dumps(payload), cwd=cwd, capture_output=True,
                          text=True, timeout=30).stdout


def test_session_start_answers_claude_code_and_skips_a_resume():
    proj = tempfile.mkdtemp()
    os.makedirs(os.path.join(proj, ".agent-spec", "bin"))
    with open(os.path.join(proj, ".agent-spec", "bin", "agent-spec-digest.py"), "w") as fh:
        fh.write("def build_digest():\n    return %r\n" % DIGEST)
    out = json.loads(_hook(SESSION_START, {"hook_event_name": "SessionStart", "session_id": "c1", "source": "startup"}, proj))
    assert out["hookSpecificOutput"]["additionalContext"] == DIGEST
    assert rows(proj, "injections.jsonl")[0]["conversation_id"] == "c1"
    assert json.loads(_hook(SESSION_START, {"hook_event_name": "SessionStart", "session_id": "c1",
                                            "source": "resume"}, proj)) == {}
    cursor = json.loads(_hook(SESSION_START, {"hook_event_name": "sessionStart", "conversation_id": "k1"}, proj))
    assert cursor == {"additional_context": DIGEST}


def test_pre_tool_use_gives_claude_code_no_cursor_answer_outside_a_project():
    empty = tempfile.mkdtemp()
    claude = _hook(PRE_TOOL, {"hook_event_name": "PreToolUse", "session_id": "c1", "tool_name": "Bash",
                              "tool_input": {"command": "ls"}}, empty)
    assert claude.strip() == "", claude
    denied = json.loads(_hook(PRE_TOOL, {"hook_event_name": "PreToolUse", "session_id": "c1", "tool_name": "Bash",
                                         "tool_input": {"command": "cat .env"}}, empty))
    assert denied["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_settings_merge_replaces_ours_and_keeps_the_rest():
    with tempfile.TemporaryDirectory() as t:
        path = os.path.join(t, "settings.json")
        foreign = {"type": "command", "command": "~/bin/my-hook.sh"}
        with open(path, "w") as fh:
            json.dump({"theme": "dark", "hooks": {
                "SessionStart": [{"hooks": [{"type": "command", "command": "~/.claude/hooks/agent-spec-session-start.sh"}]},
                                 {"hooks": [foreign]}],
                "PreToolUse": [{"matcher": "Read|Write|Bash", "hooks": [
                    {"type": "command", "command": "~/.claude/hooks/agent-spec-pre-tool-use.py"}]}],
                "Stop": [{"hooks": [foreign]}]}}, fh)
        assert subprocess.run([sys.executable, MERGE, path]).returncode == 0
        data = json.load(open(path))
        assert data["theme"] == "dark" and data["hooks"]["Stop"] == [{"hooks": [foreign]}]
        starts = [h["command"] for e in data["hooks"]["SessionStart"] for h in e["hooks"]]
        assert starts == ["~/bin/my-hook.sh", "~/.claude/hooks/agent-spec-session-start.py"], starts
        assert data["hooks"]["PreToolUse"][0]["matcher"] == "Read|Write|Edit|Bash"
        assert os.path.isfile(path + ".agent-spec.bak")
        before = open(path).read()
        subprocess.run([sys.executable, MERGE, path])
        assert open(path).read() == before  # idempotent
        subprocess.run([sys.executable, MERGE, path, "--remove"])
        data = json.load(open(path))
        assert "PreToolUse" not in data["hooks"] and data["hooks"]["SessionStart"] == [{"hooks": [foreign]}]


def test_install_claude_code_links_and_never_copies():
    home = os.path.realpath(tempfile.mkdtemp())
    try:
        claude = os.path.join(home, ".claude")
        os.makedirs(os.path.join(claude, "skills", "my-own-skill"))
        os.makedirs(os.path.join(claude, "hooks"))
        os.symlink(os.path.join(home, ".cursor", "skills", "agent-spec-gone"), os.path.join(claude, "skills", "agent-spec-gone"))
        with open(os.path.join(claude, "hooks", "agent-spec-session-start.sh"), "w") as fh:
            fh.write("# session-start.sh — agent-spec SessionStart hook\n")
        res = subprocess.run(["bash", os.path.join(REPO_DIR, "install.sh"), "--skills-only"],
                             cwd=REPO_DIR, env=dict(os.environ, HOME=home), capture_output=True, text=True, timeout=240)
        assert res.returncode == 0, res.stdout + res.stderr
        hooks = os.path.join(claude, "hooks")
        assert os.path.realpath(os.path.join(hooks, "agent-spec-pre-tool-use.py")) == PRE_TOOL
        assert os.path.realpath(os.path.join(hooks, "agent-spec-session-start.py")) == SESSION_START
        assert not os.path.exists(os.path.join(hooks, "agent-spec-session-start.sh"))
        style = os.path.join(claude, "output-styles", "agent-spec.md")
        assert os.path.islink(style) and "keep-coding-instructions: true" in open(style).read()
        skills = os.path.join(claude, "skills")
        names = set(os.listdir(skills))
        assert "agent-spec-learn" in names and os.path.islink(os.path.join(skills, "agent-spec-learn"))
        assert "agent-spec-compact" not in names and "agent-spec-hook-probe" not in names
        assert "agent-spec-gone" not in names and os.path.isdir(os.path.join(skills, "my-own-skill"))
        settings = json.load(open(os.path.join(claude, "settings.json")))
        assert settings["hooks"]["SessionStart"][0]["hooks"][0]["command"].endswith("agent-spec-session-start.py")
    finally:
        shutil.rmtree(home, ignore_errors=True)


def test_install_leaves_claude_code_alone_without_its_folder_or_with_the_opt_out():
    for make_claude, extra in ((False, []), (True, ["--no-claude-code"])):
        home = os.path.realpath(tempfile.mkdtemp())
        try:
            if make_claude:
                os.makedirs(os.path.join(home, ".claude"))
            res = subprocess.run(["bash", os.path.join(REPO_DIR, "install.sh"), "--skills-only"] + extra,
                                 cwd=REPO_DIR, env=dict(os.environ, HOME=home), capture_output=True, text=True,
                                 timeout=240)
            assert res.returncode == 0 and "Claude Code" not in res.stdout, res.stdout + res.stderr
            assert not os.path.exists(os.path.join(home, ".claude", "hooks"))
        finally:
            shutil.rmtree(home, ignore_errors=True)


# ---------------------------------------------------------------- review of 9a199f6

def test_a_typed_slash_command_is_a_prompt():
    home, proj, _ = project_with_transcript([
        user("<command-message>agent-spec-snapshot</command-message>\n<command-name>/agent-spec-snapshot</command-name>"
             "\n<command-args>handoff</command-args>", "2026-01-02T10:00:00.000Z")])
    subprocess.run([sys.executable, INGEST], cwd=proj, env=env_for(home), capture_output=True, timeout=60)
    prompts = [r["prompt"] for r in rows(proj, "events.jsonl") if r["event"] == "beforeSubmitPrompt"]
    assert prompts == ["/agent-spec-snapshot handoff"], prompts


def test_timestamps_stay_utc_in_summer_time():
    home, proj, _ = project_with_transcript([user("Keep the changelog short.", "2026-07-01T12:00:00.000Z")])
    env = dict(env_for(home), TZ="America/New_York")
    subprocess.run([sys.executable, INGEST], cwd=proj, env=env, capture_output=True, timeout=60)
    assert rows(proj, "events.jsonl")[0]["ts"].startswith("2026-07-01T12:00:00"), rows(proj, "events.jsonl")


def test_a_transcript_missing_for_one_run_is_not_read_again():
    home, proj, transcript = project_with_transcript(ENTRIES)
    run_ = lambda: subprocess.run([sys.executable, INGEST], cwd=proj, env=env_for(home), capture_output=True,
                                  text=True, timeout=60).stdout
    run_()
    before = len(rows(proj, "events.jsonl"))
    away = transcript + ".away"
    os.rename(transcript, away)  # the mount is gone for a run
    run_()
    os.rename(away, transcript)
    out = run_()
    assert len(rows(proj, "events.jsonl")) == before and "0 event(s)" in out, out


def test_settings_merge_keeps_a_foreign_hook_that_shares_our_entry():
    with tempfile.TemporaryDirectory() as t:
        path = os.path.join(t, "settings.json")
        mine = {"type": "command", "command": "~/bin/audit.sh"}
        with open(path, "w") as fh:
            json.dump({"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [
                {"type": "command", "command": "~/.claude/hooks/agent-spec-pre-tool-use.py"}, mine]}]}}, fh)
        subprocess.run([sys.executable, MERGE, path], check=True)
        entries = json.load(open(path))["hooks"]["PreToolUse"]
        assert {"matcher": "Bash", "hooks": [mine]} in entries, entries
        assert sum(1 for e in entries for h in e["hooks"] if "agent-spec-pre-tool-use" in h["command"]) == 1
        subprocess.run([sys.executable, MERGE, path, "--remove"], check=True)
        assert json.load(open(path))["hooks"]["PreToolUse"] == [{"matcher": "Bash", "hooks": [mine]}]
