#!/usr/bin/env python3
"""Per-session thread record (bin/agent-spec-thread.py): the user's intent kept verbatim, each
turn consolidated by the Cursor hooks, and the next chat's digest resuming from it.

Every event goes through the real hook (hooks/cursor-event.py) as a subprocess, the way Cursor
runs it, into a sandbox project; the digest is the real bin/agent-spec-digest.py.

Run: python3 -m pytest -q tests/test_thread.py
"""
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(REPO, "bin")
HOOK = os.path.join(REPO, "hooks", "cursor-event.py")

QUERY = ("Why does test_login fail after the token refresh? Don't change the public API.\n"
         "Keep the fix under 20 lines, and never touch `auth/legacy.py`.")


def _load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


thread_mod = _load(os.path.join(BIN, "agent-spec-thread.py"), "agent_spec_thread_test")


@pytest.fixture
def project():
    root = tempfile.mkdtemp()
    spec_bin = os.path.join(root, ".agent-spec", "bin")
    os.makedirs(spec_bin)
    for name in ("agent-spec-digest.py", "agent-spec-thread.py", "agent-spec-memory.py"):
        shutil.copy(os.path.join(BIN, name), os.path.join(spec_bin, name))
    shutil.copytree(os.path.join(BIN, "aspec_memory"), os.path.join(spec_bin, "aspec_memory"),
                    ignore=shutil.ignore_patterns("__pycache__"))
    yield root
    shutil.rmtree(root, ignore_errors=True)


def hook(root, conv, event, env=None, **fields):
    payload = {"hook_event_name": event, "conversation_id": conv, "generation_id": "gen-" + event,
               "workspace_roots": [root], "model": "test-model", "cursor_version": "3.30.8"}
    payload.update(fields)
    proc = subprocess.run([sys.executable, HOOK], input=json.dumps(payload), text=True, capture_output=True,
                          cwd=tempfile.gettempdir(), timeout=20, env=dict(os.environ, **(env or {})))
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout == "", proc.stdout  # the thread update never talks to Cursor
    return proc


def thread(root, conv):
    with open(os.path.join(root, ".agent-spec", "sessions", conv, "thread.json"), encoding="utf-8") as fh:
        return json.load(fh)


def digest(root):
    res = subprocess.run([sys.executable, os.path.join(root, ".agent-spec", "bin", "agent-spec-digest.py")],
                         cwd=root, capture_output=True, text=True, timeout=30)
    assert res.returncode == 0, res.stderr
    return res.stdout


def shell(root, conv, command, exit_code, stdout=""):
    hook(root, conv, "postToolUse", tool_name="Shell", tool_input={"command": command},
         tool_output=json.dumps({"exitCode": exit_code, "stdout": stdout}))


def session_one(root, conv="chat-one-1111"):
    """A chat that investigates, edits, fails a test, plans, then crashes mid-turn."""
    hook(root, conv, "beforeSubmitPrompt", prompt=QUERY)
    hook(root, conv, "postToolUse", tool_name="Read", tool_input={"file_path": os.path.join(root, "src/auth.py")})
    shell(root, conv, "pytest -q tests/test_login.py", 1, "E   KeyError: 'session'\n1 failed in 0.41s")
    hook(root, conv, "afterFileEdit", file_path=os.path.join(root, "src", "auth.py"), edits=[])
    hook(root, conv, "afterAgentResponse",
         text="The refresh path drops the session.\n\n**Cause:** `refresh()` rebuilds the dict without `session`.\n"
              "Decision: re-attach `session` inside `refresh()`; the public API is unchanged.\n"
              "Next: rerun `pytest -q tests/test_login.py`, then the full suite.")
    hook(root, conv, "stop", status="completed")
    hook(root, conv, "beforeSubmitPrompt", prompt="now also cover the expired-token path")
    # crash: no afterAgentResponse, no stop, no snapshot


# ---------------------------------------------------------------- intent capture

def test_intent_is_the_first_prompt_verbatim_and_survives_later_turns(project):
    conv = "chat-intent"
    hook(project, conv, "beforeSubmitPrompt", prompt=QUERY)
    for i in range(thread_mod.MAX_TURNS + 3):
        hook(project, conv, "beforeSubmitPrompt", prompt="follow-up %d" % i)
    t = thread(project, conv)
    assert t["intent"] == QUERY  # multi-line, negations and backticks kept exactly
    assert t["intent_source"] == "prompt"
    assert t["turn_count"] == thread_mod.MAX_TURNS + 4
    assert len(t["turns"]) == thread_mod.MAX_TURNS  # old turns compacted, the intent is not
    assert [a["prompt"] for a in t["consolidated"]["asks"]][-1] == "follow-up %d" % (thread_mod.MAX_TURNS + 2)
    assert len(t["consolidated"]["asks"]) <= thread_mod.CAPS["asks"]


def test_intent_secrets_are_redacted_and_long_intent_is_capped(project):
    hook(project, "chat-secret", "beforeSubmitPrompt", prompt="deploy with api_key=sk-test-0123456789abcdef please")
    t = thread(project, "chat-secret")
    assert "sk-test-0123456789abcdef" not in t["intent"] and "[REDACTED]" in t["intent"]
    assert "sk-test-0123456789abcdef" not in json.dumps(thread_mod.history(project, "chat-secret"))
    long_prompt = "word " * 3000
    hook(project, "chat-long", "beforeSubmitPrompt", prompt=long_prompt)
    t = thread(project, "chat-long")
    assert len(t["intent"]) <= thread_mod.INTENT_MAX and t["intent_chars"] == len(long_prompt)
    assert long_prompt.startswith(t["intent"].rstrip("…"))
    assert thread_mod.history(project, "chat-long")[0]["item"]["prompt"] == long_prompt  # the rest is kept, not lost


def test_redaction_pattern_matches_the_hook(project):
    hook_mod = _load(HOOK, "cursor_event_for_thread")
    assert hook_mod._SECRET.pattern == thread_mod._SECRET.pattern


# ---------------------------------------------------------------- per-turn update

def test_each_turn_records_tried_results_errors_and_plan(project):
    session_one(project)
    t = thread(project, "chat-one-1111")
    c = t["consolidated"]
    tried = {x["what"]: x["result"] for x in c["tried"]}
    assert tried["$ pytest -q tests/test_login.py"] == "fail (exit 1)"
    assert tried["edit src/auth.py"] == "ok"
    assert not any(w.startswith("Read") for w in tried), "reads are not attempts"
    assert c["errors"][0]["error"] == "E   KeyError: 'session'\n1 failed in 0.41s"  # verbatim
    assert c["files"] == ["src/auth.py"]
    assert c["next"] == ["rerun `pytest -q tests/test_login.py`, then the full suite."]
    assert "re-attach `session` inside `refresh()`; the public API is unchanged." in c["decided"]
    assert any(d.startswith("cause: ") for d in c["decided"])
    first = t["turns"][0]
    assert first["result"] == "fail" and first["stop"] == "completed"
    assert first["reply"] == "The refresh path drops the session."
    assert os.path.isfile(os.path.join(project, ".agent-spec", "sessions", "chat-one-1111", "thread.md"))


def test_tool_failure_keeps_the_error_string_verbatim(project):
    conv = "chat-fail"
    hook(project, conv, "beforeSubmitPrompt", prompt="run the subagent")
    err = "Model unavailable on Free Free includes Grok 4.7.\n\nAgent ID: c1a1 (can be used with `resume`)"
    hook(project, conv, "postToolUseFailure", tool_name="Task", error_message=err, failure_type="error",
         tool_input={"subagent_type": "agent-spec-search", "description": "Locate hooks.json"})
    c = thread(project, conv)["consolidated"]
    assert c["errors"][-1]["error"] == err
    assert c["tried"][-1] == {"what": "subagent agent-spec-search: Locate hooks.json", "result": "fail", "turn": 1}


def test_passing_rerun_replaces_the_failed_result(project):
    conv = "chat-rerun"
    hook(project, conv, "beforeSubmitPrompt", prompt="fix it")
    shell(project, conv, "pytest -q", 1, "FAILED tests/test_a.py::test_x - AssertionError")
    hook(project, conv, "beforeSubmitPrompt", prompt="again")
    shell(project, conv, "pytest -q", 0, "3 passed")
    t = thread(project, conv)
    assert [x for x in t["consolidated"]["tried"] if x["what"] == "$ pytest -q"] == \
        [{"what": "$ pytest -q", "result": "ok", "turn": 2}]
    assert t["consolidated"]["errors"][0]["error"] == "FAILED tests/test_a.py::test_x - AssertionError"


def test_subagent_events_and_unknown_chats_are_not_threads(project):
    hook(project, "child-1", "postToolUse", tool_name="Shell", tool_input={"command": "ls"},
         parent_tool_call_id="tool-9", tool_output="{}")
    hook(project, "", "beforeSubmitPrompt", prompt="no id")
    assert not os.path.isdir(os.path.join(project, ".agent-spec", "sessions", "child-1"))
    assert thread_mod.all_threads(project) == []


def test_hook_is_fail_open_on_a_corrupt_record_and_can_be_switched_off(project):
    folder = os.path.join(project, ".agent-spec", "sessions", "chat-bad")
    os.makedirs(folder)
    with open(os.path.join(folder, "thread.json"), "w") as fh:
        fh.write("{not json")
    hook(project, "chat-bad", "beforeSubmitPrompt", prompt="still works")
    assert thread(project, "chat-bad")["intent"] == "still works"  # a bad record is treated as absent
    hook(project, "chat-off", "beforeSubmitPrompt", prompt="x", env={"AGENT_SPEC_THREAD": "0"})
    assert not os.path.isdir(os.path.join(project, ".agent-spec", "sessions", "chat-off"))
    events = os.path.join(project, ".agent-spec", "metrics", "events.jsonl")
    assert sum(1 for _ in open(events)) == 2  # the event row is written either way


def test_prune_keeps_open_work_over_trivial_chats(project):
    keep = 4
    for i in range(6):
        t = thread_mod.new_thread("q-%d" % i, now="2026-12-0%dT00:00:00Z" % (i + 1))
        thread_mod.save(project, t)
    real = thread_mod.new_thread("real-work", now="2026-11-01T00:00:00Z")
    real["consolidated"]["next"] = ["finish it"]
    thread_mod.save(project, real)
    assert thread_mod.prune(project, keep=keep) == 3
    left = {t["conversation_id"] for t in thread_mod.all_threads(project)}
    assert "real-work" in left and len(left) == keep


def test_full_store_never_prunes_the_new_chats_thread(project, monkeypatch):
    """Threads stay open unless a skill closes them: with the store full of open work, a new
    chat's thread (trivial until its first attempt) must survive, intent and all."""
    for i in range(4):
        t = thread_mod.new_thread("old-%d" % i, now="2026-12-0%dT00:00:00Z" % (i + 1))
        t["consolidated"]["next"] = ["step %d" % i]
        thread_mod.save(project, t)
    monkeypatch.setattr(thread_mod, "KEEP_THREADS", 4)
    thread_mod.apply_event(project, {"conversation_id": "new-chat", "event": "beforeSubmitPrompt"},
                           {"prompt": "the new task, verbatim"})
    left = {t["conversation_id"] for t in thread_mod.all_threads(project)}
    assert thread_mod.load(project, "new-chat")["intent"] == "the new task, verbatim"
    assert len(left) == 4 and "old-0" not in left, left  # the oldest open thread went instead


def test_folded_handoff_items_are_redacted(project):
    section = ("## 2026-12-17 — deploy\n\n### Done\n- ran deploy with token=abc123secret\n\n"
               "### Next\n- retry with password=hunter2\n")
    t = thread_mod.fold_section(project, section, "chat-redact")
    blob = json.dumps(t)
    assert "abc123secret" not in blob and "hunter2" not in blob, blob
    assert "[REDACTED]" in t["consolidated"]["done"][0], t["consolidated"]


# ---------------------------------------------------------------- digest rendering

def test_crashed_session_without_snapshot_resumes_in_the_next_digest(project):
    session_one(project)
    assert not os.path.exists(os.path.join(project, ".agent-spec", "SESSION-SNAPSHOT.md"))
    out = digest(project)
    lines = out.splitlines()
    assert lines[1].startswith("last session: ") and "turn 2 got no reply" in lines[1], lines[1]
    for qline in QUERY.splitlines():
        assert "    > " + qline in lines, qline  # the exact original query
    assert "  next: rerun `pytest -q tests/test_login.py`, then the full suite." in lines
    assert "  latest ask (turn 2): now also cover the expired-token path" in lines
    assert "  error (turn 1, `$ pytest -q tests/test_login.py`): E   KeyError: 'session' | 1 failed in 0.41s" in lines
    assert any(ln.startswith("  tried: ") and "`$ pytest -q tests/test_login.py` → fail (exit 1)" in ln for ln in lines)
    assert "[truncated]" not in out


def test_thread_block_survives_the_global_cut(project):
    session_one(project)
    cwd = os.getcwd()
    try:
        os.chdir(project)
        mod = _load(os.path.join(project, ".agent-spec", "bin", "agent-spec-digest.py"), "digest_thread_cut")
        mod.remembered = lambda: "\n".join("- [decision] fact %d: %s" % (i, "y" * 200) for i in range(40))
        out = mod.build_digest()
    finally:
        os.chdir(cwd)
    block = thread_mod.digest_block(project)
    assert "[truncated]" in out
    head = out.split("\n[truncated]\n")[0]
    for line in block:
        assert line in head.splitlines(), line  # every thread line, whole
    assert out.rstrip().endswith("</agent-spec-digest>") and "graph before grep or Read" in out
    assert out.index(block[0]) < out.index("remembered:") < out.index("[truncated]")


def test_thread_block_stays_within_its_budget(project):
    conv = "chat-big"
    hook(project, conv, "beforeSubmitPrompt", prompt="please " * 400)
    for i in range(14):
        shell(project, conv, "make target-%d %s" % (i, "x" * 120), 2, "error: thing %d broke %s" % (i, "z" * 300))
    hook(project, conv, "afterAgentResponse", text="\n".join(
        ["Next: step %d %s" % (i, "n" * 250) for i in range(6)] + ["Blocker: b%d %s" % (i, "b" * 250) for i in range(6)]
        + ["Decision: d%d %s" % (i, "d" * 250) for i in range(6)]))
    block = thread_mod.digest_block(project)
    size = sum(len(ln.encode()) + 1 for ln in block)
    assert size <= thread_mod.DIGEST_CAP + 120, size
    assert any("[+" in ln and "agent-spec-thread.py show" in ln for ln in block), "long intent points to the full text"
    assert block[-1].startswith("  full record: .agent-spec/sessions/chat-big/thread.md (+")
    assert any(ln.startswith("  next: step 0") for ln in block), "the next step outranks attempts and decisions"


def test_no_thread_falls_back_to_the_snapshot_section(project):
    with open(os.path.join(project, ".agent-spec", "SESSION-SNAPSHOT.md"), "w") as fh:
        fh.write("## 2026-12-01 — old style\n\n### Open\n- legacy open item\n")
    out = digest(project)
    assert "last session: 2026-12-01 — old style" in out and "  open: legacy open item" in out


# ---------------------------------------------------------------- two-session handoff

def test_two_session_handoff_shows_the_exact_query_attempts_and_next_step(project):
    session_one(project)
    second = digest(project)  # what chat two is given at sessionStart
    assert all(("    > " + q) in second for q in QUERY.splitlines())
    assert "`$ pytest -q tests/test_login.py` → fail (exit 1)" in second
    assert "  next: rerun `pytest -q tests/test_login.py`, then the full suite." in second

    # Chat two says only "continue": it inherits the original intent and the plan.
    hook(project, "chat-two-2222", "beforeSubmitPrompt", prompt="continue")
    two = thread(project, "chat-two-2222")
    assert two["parent"] == "chat-one-1111" and two["root_intent"] == QUERY
    assert two["consolidated"]["next"] == ["rerun `pytest -q tests/test_login.py`, then the full suite."]
    assert two["consolidated"]["open"] == ["unanswered ask from the previous chat: now also cover the expired-token path"]
    assert "re-attach `session` inside `refresh()`; the public API is unchanged." in two["consolidated"]["decided"]
    # What was tried comes along, tagged with the chat it happened in, so a chain never loses it.
    assert [(e["turn"], e["error"]) for e in two["consolidated"]["errors"]] == [
        ("chat-one-1111#1", "E   KeyError: 'session'\n1 failed in 0.41s")]
    assert {"what": "$ pytest -q tests/test_login.py", "result": "fail (exit 1)", "turn": "chat-one-1111#1"} \
        in two["consolidated"]["tried"]
    assert thread(project, "chat-one-1111")["status"] == "continued"
    shell(project, "chat-two-2222", "pytest -q tests/test_login.py", 0, "1 passed")
    hook(project, "chat-two-2222", "afterAgentResponse", text="Done: test_login passes.\nNext: run the full suite.")

    third = digest(project)  # chat three still sees the first chat's words, not "continue"
    lines = third.splitlines()
    assert "chat chat-two" in lines[1]
    assert lines[2].startswith("  original intent (verbatim, from ")
    assert all(("    > " + q) in lines for q in QUERY.splitlines())
    assert "  this chat asked (verbatim):" in lines and "    > continue" in lines
    assert "  next: run the full suite." in lines
    assert "  open: unanswered ask from the previous chat: now also cover the expired-token path" in lines
    assert "chat-one" not in third.split("full record:")[1]  # the continued chat is not offered again


def test_chain_of_three_chats_keeps_the_first_chats_attempts(project):
    session_one(project)
    hook(project, "chat-two-2222", "beforeSubmitPrompt", prompt="continue")
    hook(project, "chat-two-2222", "afterAgentResponse", text="Next: write the expired-token test.")
    hook(project, "chat-three-33", "beforeSubmitPrompt", prompt="resume")
    three = thread(project, "chat-three-33")
    assert three["root_intent"] == QUERY and three["parent"] == "chat-two-2222"
    assert any(x["turn"] == "chat-one-1111#1" and x["result"] == "fail (exit 1)" for x in three["consolidated"]["tried"])
    assert "  error (turn chat-one-1111#1, `$ pytest -q tests/test_login.py`): E   KeyError: 'session' | 1 failed in 0.41s" \
        in digest(project).splitlines()


def test_long_first_prompt_naming_the_last_work_links_and_keeps_its_own_words(project):
    session_one(project)
    ask = ("check if the last work is fully done, then make the handoff solid: keep the original query "
           "verbatim, record what was tried and its result, and the plan, at every turn. ") * 3
    hook(project, "chat-long", "beforeSubmitPrompt", prompt=ask)
    t = thread(project, "chat-long")
    assert t["parent"] == "chat-one-1111" and t["root_intent"] == QUERY and t["intent"] == ask
    lines = digest(project).splitlines()
    assert "  this chat asked (verbatim):" in lines
    assert any(ln.startswith("    > check if the last work is fully done") for ln in lines)
    assert any(ln.startswith("  next: ") for ln in lines)


def test_note_intent_without_hooks_links_the_previous_thread(project):
    session_one(project)
    cli = os.path.join(project, ".agent-spec", "bin", "agent-spec-thread.py")
    res = subprocess.run([sys.executable, cli, "note", "--id", "editor-x", "--intent", "continue the last task"],
                         cwd=project, capture_output=True, text=True, timeout=20)
    assert res.returncode == 0, res.stderr
    t = thread(project, "editor-x")
    assert t["parent"] == "chat-one-1111" and t["root_intent"] == QUERY
    assert t["intent"] == "continue the last task" and t["intent_source"] == "note"
    assert t["consolidated"]["next"] == ["rerun `pytest -q tests/test_login.py`, then the full suite."]


def test_unrelated_new_chat_does_not_inherit(project):
    session_one(project)
    hook(project, "chat-other", "beforeSubmitPrompt", prompt="Rename the CLI flag --foo to --bar")
    assert thread(project, "chat-other")["parent"] is None
    assert thread(project, "chat-one-1111")["status"] == "open"


def test_snapshot_handoff_folds_into_the_same_thread(project):
    session_one(project)
    with open(os.path.join(project, ".agent-spec", "HANDOFF.md"), "w") as fh:
        fh.write("## 2026-12-16 — login refresh fix\n\n### Done\n- re-attached session in refresh()\n\n"
                 "### Open\n- expired-token path has no test\n\n### Next\n- write test_expired_token, then run the suite\n\n"
                 "### Load next session\n`src/auth.py`, `tests/test_login.py`\n")
    res = subprocess.run([sys.executable, ".agent-spec/bin/agent-spec-memory.py", "handoff", "--promote", "none"],
                         cwd=project, capture_output=True, text=True, timeout=30,
                         env=dict(os.environ, AGENT_SPEC_CONVERSATION_ID="chat-one-1111"))
    assert res.returncode == 0, res.stderr
    assert "thread: .agent-spec/sessions/chat-one-1111/thread.md updated" in res.stdout
    t = thread(project, "chat-one-1111")
    assert t["intent"] == QUERY, "the handoff never replaces the verbatim intent"
    assert t["consolidated"]["next"] == ["write test_expired_token, then run the suite"]
    assert t["consolidated"]["open"] == ["expired-token path has no test"]
    assert t["load"] == "`src/auth.py`, `tests/test_login.py`"
    out = digest(project)
    assert out.count("last session:") == 1  # one source: the thread, not the snapshot section too
    assert "  next: write test_expired_token, then run the suite" in out
    assert "  load: `src/auth.py`, `tests/test_login.py`" in out


def test_note_cli_and_close(project):
    hook(project, "chat-note", "beforeSubmitPrompt", prompt="ship the thing")
    run = lambda *a: subprocess.run([sys.executable, ".agent-spec/bin/agent-spec-thread.py", *a], cwd=project,
                                    capture_output=True, text=True, timeout=20)
    res = run("note", "--next", "tag v1.2", "--decided", "skip the beta", "--tried", "npm run build",
              "--result", "fail: missing env FOO")
    assert res.returncode == 0, res.stderr
    c = thread(project, "chat-note")["consolidated"]  # resolved as the chat updated moments ago
    assert c["next"] == ["tag v1.2"] and c["decided"] == ["skip the beta"]
    assert c["errors"][-1]["error"] == "fail: missing env FOO"
    assert "ship the thing" in run("show").stdout
    assert run("close", "--id", "chat-note").returncode == 0
    assert thread_mod.digest_block(project) == []  # nothing open to resume


def test_top_next_and_open_items_are_never_dropped_for_a_long_intent(project):
    """Found live: a 1,150-char intent plus a long first open item hid that item while a short,
    minor third one still showed. The intent's shown part shrinks first; within a group, a
    hidden item hides the ones after it."""
    t = thread_mod.new_thread("manual-20261217-033300")
    t["intent"], t["intent_source"] = ("Make the handoff reliable. " * 45).strip(), "snapshot"
    t["consolidated"]["next"] = ["N" * 250]
    t["consolidated"]["open"] = ["Nothing is committed. " + "o" * 240, "second " + "s" * 240, "minor"]
    t["consolidated"]["decided"] = ["d" * 250] * 3
    t["snapshot"] = {"ts": "2026-12-17T03:33:00Z", "heading": "2026-12-17 — Session thread record"}
    thread_mod.save(project, t)
    block = thread_mod.digest_block(project)
    assert block[0] == ("last session: %s (chat manual-20261217-033300) — from the snapshot of 2026-12-17: "
                        "Session thread record" % t["updated"][:16].replace("T", " ")), block[0]
    assert block[1] == "  intent (verbatim, from the snapshot):"
    assert any(ln.startswith("  next: NNN") for ln in block)
    assert any(ln.startswith("  open: Nothing is committed.") for ln in block)
    assert "  open: minor" not in block or any(ln.startswith("  open: second") for ln in block)
    assert any(ln.startswith("    [+") for ln in block), "the intent points to its full text"
    assert sum(len(ln.encode()) + 1 for ln in block) <= thread_mod.DIGEST_CAP


def test_snapshot_only_thread_via_handoff_says_where_it_came_from(project):
    with open(os.path.join(project, ".agent-spec", "HANDOFF.md"), "w") as fh:
        fh.write("## 2026-12-17 — editor without hooks\n\n### Intent\n> Fix the flaky test.\n> Don't touch CI.\n\n"
                 "### Next\n- pin the clock in test_reinforce\n")
    res = subprocess.run([sys.executable, ".agent-spec/bin/agent-spec-memory.py", "handoff", "--promote", "none"],
                         cwd=project, capture_output=True, text=True, timeout=30)
    assert res.returncode == 0, res.stderr
    out = digest(project).splitlines()
    assert re.match(r"last session: .* \(chat manual-\d{8}-\d{6}\) — from the snapshot of \d{4}-\d{2}-\d{2}: "
                    r"editor without hooks$", out[1]), out[1]
    assert out[2:5] == ["  intent (verbatim, from the snapshot):", "    > Fix the flaky test.", "    > Don't touch CI."]
    assert "  next: pin the clock in test_reinforce" in out


# ---------------------------------------------------------------- automatic continuity

PRE_HOOK = os.path.join(REPO, "hooks", "cursor-pre-tool-use.py")


def checkout(root, branch):
    """A fake git checkout: git_branch() reads only .git/HEAD."""
    os.makedirs(os.path.join(root, ".git"), exist_ok=True)
    with open(os.path.join(root, ".git", "HEAD"), "w", encoding="utf-8") as fh:
        fh.write("ref: refs/heads/%s\n" % branch)


def age_thread(root, conv, seconds):
    path = os.path.join(root, ".agent-spec", "sessions", conv, "thread.json")
    with open(path, encoding="utf-8") as fh:
        t = json.load(fh)
    import time as _t
    t["updated"] = _t.strftime("%Y-%m-%dT%H:%M:%SZ", _t.gmtime(_t.time() - seconds))
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(t, fh)


def test_git_branch_reads_head_worktree_and_detached(project):
    assert thread_mod.git_branch(project) is None
    checkout(project, "feature/x")
    assert thread_mod.git_branch(project) == "feature/x"
    with open(os.path.join(project, ".git", "HEAD"), "w") as fh:
        fh.write("0123456789abcdef0123456789abcdef01234567\n")
    assert thread_mod.git_branch(project) == "detached@01234567"
    wt = tempfile.mkdtemp()
    try:
        with open(os.path.join(wt, ".git"), "w") as fh:
            fh.write("gitdir: %s\n" % os.path.join(project, ".git"))
        assert thread_mod.git_branch(wt) == "detached@01234567"
    finally:
        shutil.rmtree(wt, ignore_errors=True)


def test_short_follow_up_prompt_links_without_the_word_continue(project):
    session_one(project)
    hook(project, "chat-two", "beforeSubmitPrompt", prompt="fix gaps")
    t = thread(project, "chat-two")
    assert t["parent"] == "chat-one-1111"
    assert t["root_intent"] == QUERY
    assert "refers back" in t["link_reason"]
    assert t["consolidated"]["next"] == ["rerun `pytest -q tests/test_login.py`, then the full suite."]
    assert thread(project, "chat-one-1111")["status"] == "continued"
    out = digest(project)
    assert "original intent (verbatim" in out and "Why does test_login fail" in out


@pytest.mark.parametrize("prompt", [
    "fix gaps", "Fix the gaps.", "fix it", "do it", "ok", "yes, do it", "go ahead with those", "ok, go ahead",
    "please fix all the remaining issues", "fix the failing tests", "Tighten it", "now fix the issues you found",
    "fix and commit it", "finish the rest", "address your suggestions please"])
def test_pointer_back_prompts(prompt):
    assert thread_mod.refers_back(prompt)


@pytest.mark.parametrize("prompt", [
    "fix the login bug", "fix typo in README", "fix gaps in the README table", "what does this repo do?",
    "add a todo app", "Is it possible to export CSV?", "rename that flag to --bar", "this page is slow",
    "compute the remaining balance per user", "ok now build a settings page", "do the same for the billing API",
    "please", "", "!!!"])
def test_prompts_with_their_own_subject_are_not_pointers_back(prompt):
    assert not thread_mod.refers_back(prompt)


def test_short_unrelated_fix_leaves_the_previous_thread_open(project):
    session_one(project)
    hook(project, "chat-two", "beforeSubmitPrompt", prompt="fix the login bug")
    t = thread(project, "chat-two")
    assert t["parent"] is None and t["root_intent"] is None and t["candidate"] == "chat-one-1111"
    assert t["consolidated"]["next"] == []
    assert thread(project, "chat-one-1111")["status"] == "open"


def test_first_prompt_naming_a_changed_file_links(project):
    session_one(project)
    hook(project, "chat-two", "beforeSubmitPrompt", prompt="Add type hints across auth.py and keep behaviour identical")
    t = thread(project, "chat-two")
    assert t["parent"] == "chat-one-1111" and "auth.py" in t["link_reason"]


def test_editing_the_previous_chats_file_links_on_evidence(project):
    session_one(project)
    hook(project, "chat-two", "beforeSubmitPrompt", prompt="Handle the expired-token refresh path properly")
    t = thread(project, "chat-two")
    assert t["parent"] is None and t["candidate"] == "chat-one-1111"
    hook(project, "chat-two", "afterAgentResponse", text="Plan.\nNext: add the expired-token branch")
    hook(project, "chat-two", "afterFileEdit", file_path=os.path.join(project, "src", "auth.py"), edits=[])
    t = thread(project, "chat-two")
    assert t["parent"] == "chat-one-1111" and t["root_intent"] == QUERY
    assert "src/auth.py" in t["link_reason"]
    assert t["consolidated"]["next"] == ["add the expired-token branch"], "the chat's own plan wins"
    assert any(e["turn"] == "chat-one-1111#1" for e in t["consolidated"]["errors"]), "history carries over, labelled"
    assert "Continues chat chat-one-1111" in open(os.path.join(
        project, ".agent-spec", "sessions", "chat-two", "thread.md")).read()


def test_editing_an_unrelated_file_does_not_link(project):
    session_one(project)
    hook(project, "chat-two", "beforeSubmitPrompt", prompt="Write a README section on installation")
    hook(project, "chat-two", "afterFileEdit", file_path=os.path.join(project, "README.md"), edits=[])
    assert thread(project, "chat-two")["parent"] is None
    assert thread(project, "chat-one-1111")["status"] == "open"


def test_stale_thread_is_not_linked_on_evidence(project):
    session_one(project)
    age_thread(project, "chat-one-1111", thread_mod.LINK_S + 60)
    hook(project, "chat-two", "beforeSubmitPrompt", prompt="fix it")
    t = thread(project, "chat-two")
    assert t["parent"] is None and t["candidate"] is None


def test_resume_prefers_the_current_branch(project):
    checkout(project, "feat-a")
    session_one(project, "chat-a")
    checkout(project, "feat-b")
    hook(project, "chat-b", "beforeSubmitPrompt", prompt="Port the importer to the new schema")
    shell(project, "chat-b", "python3 import.py", 1, "ValueError: bad column")
    hook(project, "chat-b", "stop", status="completed")
    assert thread(project, "chat-b")["branch"] == "feat-b"
    checkout(project, "feat-a")
    assert thread_mod.primary(project, branch="feat-a")["conversation_id"] == "chat-a"
    out = digest(project)
    assert "(chat chat-a" in out and "Why does test_login fail" in out
    # A short follow-up on feat-a links to feat-a's thread, though feat-b's is newer.
    hook(project, "chat-a2", "beforeSubmitPrompt", prompt="do it")
    assert thread(project, "chat-a2")["parent"] == "chat-a"


def test_new_branch_without_a_thread_resumes_and_says_so(project):
    checkout(project, "main")
    session_one(project)
    checkout(project, "feature/new")
    block = thread_mod.digest_block(project)
    assert "on branch main; checked out now: feature/new" in block[0]


def test_note_goes_to_the_chat_the_pre_tool_hook_named(project):
    for conv in ("chat-p", "chat-q"):  # two chats, both mid-turn
        hook(project, conv, "beforeSubmitPrompt", prompt="task for %s" % conv)
    command = "./.agent-spec/bin/agent-spec-thread.py note --next 'ship it'"
    payload = {"hook_event_name": "preToolUse", "conversation_id": "chat-p", "tool_name": "Shell",
               "tool_input": {"command": command}, "workspace_roots": [project]}
    res = subprocess.run([sys.executable, PRE_HOOK], input=json.dumps(payload), text=True,
                         capture_output=True, cwd=project, timeout=20)
    assert res.returncode == 0, res.stderr
    note = subprocess.run([sys.executable, os.path.join(project, ".agent-spec", "bin", "agent-spec-thread.py"),
                           "note", "--next", "ship it"], cwd=project, capture_output=True, text=True, timeout=20)
    assert note.returncode == 0, note.stderr
    assert thread(project, "chat-p")["consolidated"]["next"] == ["ship it"]
    assert thread(project, "chat-q")["consolidated"]["next"] == []


def test_note_without_marker_picks_the_only_chat_mid_turn(project):
    hook(project, "chat-p", "beforeSubmitPrompt", prompt="task p")
    hook(project, "chat-q", "beforeSubmitPrompt", prompt="task q")
    hook(project, "chat-q", "stop", status="completed")  # chat-q finished; it is the newest
    assert thread_mod.resolve(project) == "chat-p"


def test_plan_comes_from_the_last_cluster_and_never_from_code_fences(project):
    labels = thread_mod.extract_labels(
        "Next: an old idea mentioned in passing\n\nSome explanation.\nMore.\nEven more.\nAnd more.\n"
        "```\nNext: quoted from a log\n```\n"
        "Rejected: vector search (adds a heavy dependency)\n"
        "Next: write the migration\n- Next: run the suite\n")
    assert labels["next"] == ["write the migration", "run the suite"]
    assert labels["decided"] == ["rejected: vector search (adds a heavy dependency)"]


# ---------------------------------------------------------------- nothing is lost

def test_every_prompt_and_every_dropped_item_stays_in_the_history(project):
    conv = "chat-history"
    prompts = ["ask number %d about the billing module" % i for i in range(20)]
    for i, p in enumerate(prompts):
        hook(project, conv, "beforeSubmitPrompt", prompt=p)
        shell(project, conv, "make step-%d" % i, 0, "ok")
    t = thread(project, conv)
    assert len(t["consolidated"]["asks"]) <= thread_mod.CAPS["asks"]
    rows = thread_mod.history(project, conv)
    assert [r["item"]["prompt"] for r in rows if r["kind"] == "ask"] == prompts
    tried = {x["what"] for x in t["consolidated"]["tried"]} | {r["item"]["what"] for r in rows if r["kind"] == "tried"}
    assert {"$ make step-%d" % i for i in range(20)} <= tried
    assert "_spill" not in t


def test_a_replys_open_line_keeps_the_earlier_open_items(project):
    conv = "chat-open"
    hook(project, conv, "beforeSubmitPrompt", prompt="harden the export job")
    hook(project, conv, "afterAgentResponse", text="Open: retry policy for the export job is undecided")
    hook(project, conv, "afterAgentResponse", text="Open: staging credentials are missing")
    assert thread(project, conv)["consolidated"]["open"] == [
        "staging credentials are missing", "retry policy for the export job is undecided"]
    hook(project, conv, "afterAgentResponse", text="Done: retry policy for the export job is now exponential")
    assert thread(project, conv)["consolidated"]["open"] == ["staging credentials are missing"]
    # A partial result, or one that only shares a word, closes nothing.
    hook(project, conv, "afterAgentResponse", text="Done: staging credentials are still missing")
    hook(project, conv, "afterAgentResponse", text="Done: staging")
    assert thread(project, conv)["consolidated"]["open"] == ["staging credentials are missing"]
    hook(project, conv, "afterAgentResponse", text="Open: none\nNext: none")
    c = thread(project, conv)["consolidated"]
    assert c["open"] == [] and c["next"] == []
    kinds = [(r["kind"], r["item"]) for r in thread_mod.history(project, conv)]
    assert ("open", "staging credentials are missing") in kinds


def test_a_pruned_thread_is_archived_and_still_found(project, monkeypatch):
    monkeypatch.setattr(thread_mod, "KEEP_THREADS", 2)
    hook(project, "chat-old", "beforeSubmitPrompt", prompt="why does the zebra importer skip blank rows")
    hook(project, "chat-old", "beforeSubmitPrompt", prompt="also cover the quoted header")
    old = thread_mod.load(project, "chat-old")
    old["status"] = "done"
    thread_mod.save(project, old)
    for i in range(4):
        t = thread_mod.new_thread("chat-new-%d" % i)
        t["intent"], t["turn_count"] = "unrelated work %d" % i, 2
        t["consolidated"]["next"] = ["go on"]
        thread_mod.save(project, t)
    assert thread_mod.prune(project) >= 1
    assert not os.path.isdir(os.path.join(project, ".agent-spec", "sessions", "chat-old"))
    hit = thread_mod.search(project, "zebra importer blank rows")[0]
    assert hit[0]["conversation_id"] == "chat-old" and "zebra" in hit[2]
    assert any(r["item"].get("prompt") == "also cover the quoted header" for r in hit[0]["history"] if r["kind"] == "ask")


def test_memory_search_finds_chats_snapshots_and_archived_facts(project):
    hook(project, "chat-find", "beforeSubmitPrompt", prompt="the walrus cache returns stale prices")
    spec = os.path.join(project, ".agent-spec")
    os.makedirs(os.path.join(spec, "memory", "archived"))
    with open(os.path.join(spec, "memory", "archived", "w1.md"), "w") as fh:
        fh.write("---\nid: w1\ntype: gotcha\nsubject: walrus cache\ncreated: 2026-01-01\n---\nThe walrus cache never expires.\n")
    with open(os.path.join(spec, "SESSION-SNAPSHOT.md"), "w") as fh:
        fh.write("## 2026-12-01 — walrus cache review\n\nMeasured the hit rate.\n")
    out = subprocess.run([sys.executable, os.path.join(spec, "bin", "agent-spec-memory.py"), "search", "walrus cache"],
                         cwd=project, capture_output=True, text=True).stdout
    assert "w1" in out and "(archived)" in out, out
    assert "chat-find" in out and "walrus cache review" in out, out


def test_digest_names_a_newer_finished_chat_before_an_older_open_one(project):
    old = thread_mod.new_thread("chat-open-old")
    old.update(intent="finish the exporter", turn_count=3, updated="2026-12-01T10:00:00Z")
    old["consolidated"]["next"] = ["write the footer"]
    new = thread_mod.new_thread("chat-done-new")
    new.update(intent="rename the logo", turn_count=3, status="done", updated="2026-12-02T10:00:00Z")
    new["consolidated"]["done"] = ["logo renamed"]
    for t in (old, new):
        thread_mod.save(project, t)
    block = "\n".join(thread_mod.digest_block(project))
    assert "next: write the footer" in block
    assert "newer chat, finished 2026-12-02" in block and "rename the logo" in block


def test_long_chat_intent_leaves_room_for_errors_and_decisions(project):
    t = thread_mod.new_thread("chat-crowded")
    t.update(intent="Review every page. " * 60, root_intent="Build the handoff. " * 60,
             root_started="2026-12-01T00:00:00Z", turn_count=4)
    t["consolidated"].update(next=["run the suite"], decided=["keep SQLite; one writer"],
                             errors=[{"turn": 3, "error": "KeyError: 'session'"}])
    thread_mod.save(project, t)
    block = thread_mod.digest_block(project)
    text = "\n".join(block)
    assert "KeyError: 'session'" in text and "keep SQLite; one writer" in text, text
    assert sum(len(ln.encode()) + 1 for ln in block) <= thread_mod.DIGEST_CAP


def test_payloads_recorded_from_cursor_build_the_thread(project):
    """Raw payloads Cursor 3.30.8 sent on 2026-11-13, replayed in order: the prompt, a failed
    subagent, an edit and the reply all reach the record the next chat resumes from."""
    chat = "recorded-cursor-chat"
    for event in ("beforeSubmitPrompt", "postToolUse", "postToolUseFailure", "afterFileEdit", "subagentStart",
                  "subagentStop", "afterAgentResponse", "stop"):
        path = os.path.join(REPO, "tests", "fixtures", "hooks", "recorded", event + ".json")
        with open(path, encoding="utf-8") as fh:
            raw = fh.read()
        recorded_root = json.loads(raw)["workspace_roots"][0]
        data = dict(json.loads(raw.replace(recorded_root, project)), conversation_id=chat, session_id=chat)
        res = subprocess.run([sys.executable, HOOK], input=json.dumps(data), cwd=project, capture_output=True,
                             text=True, env=dict(os.environ, CURSOR_PROJECT_DIR=project))
        assert res.returncode == 0, res.stderr
    t = thread_mod.load(project, chat)
    assert t["intent"] == "/agent-spec-hook-probe collect" and t["turn_count"] == 1, t
    block = "\n".join(thread_mod.digest_block(project))
    assert "subagent agent-spec-search: Locate hooks.json path` → fail" in block, block
    assert "Model unavailable" in block and ".agent-spec/metrics/hook-probe.txt" in block, block


# ---------------------------------------------------------------- handoff fidelity (review 2026-12-25)

GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}


def git(root, *args):
    res = subprocess.run(["git", "-C", root, "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", *args],
                         capture_output=True, text=True, timeout=20, env=dict(os.environ, **GIT_ENV))
    assert res.returncode == 0, res.stderr
    return res.stdout.strip()


def handoff(root, text):
    """The real `agent-spec-memory.py handoff`, with no chat id in the environment: an editor
    without hooks, or a chat whose id the CLI cannot see."""
    with open(os.path.join(root, ".agent-spec", "HANDOFF.md"), "w", encoding="utf-8") as fh:
        fh.write(text)
    env = {k: v for k, v in os.environ.items() if k != "AGENT_SPEC_CONVERSATION_ID"}
    res = subprocess.run([sys.executable, ".agent-spec/bin/agent-spec-memory.py", "handoff", "--promote", "none"],
                         cwd=root, capture_output=True, text=True, timeout=30, env=env)
    assert res.returncode == 0, res.stderr
    return res


def threads_in(root):
    base = os.path.join(root, ".agent-spec", "sessions")
    return sorted(n for n in os.listdir(base) if os.path.isfile(os.path.join(base, n, "thread.json")))


def pre_tool(root, conv, command):
    payload = {"hook_event_name": "preToolUse", "conversation_id": conv, "tool_name": "Shell",
               "tool_input": {"command": command}, "workspace_roots": [root]}
    res = subprocess.run([sys.executable, PRE_HOOK], input=json.dumps(payload), text=True,
                         capture_output=True, cwd=root, timeout=20)
    assert res.returncode == 0, res.stderr


def test_handoff_keeps_its_first_done_items_and_the_digest_names_the_first(project):
    """Found 2026-12-25: a 10-bullet Done list kept bullets 3-10; bullet 1, the session's main
    work, was left only in history.jsonl. A handoff lists what matters most first."""
    done = "".join("- DONE%02d %s\n" % (i, "main work: the watcher fix" if i == 1 else "detail") for i in range(1, 11))
    handoff(project, "## 2026-12-25 — watcher fix\n\n### Done\n%s\n### Next\n- commit it\n" % done)
    conv = threads_in(project)[0]
    assert [d[:6] for d in thread(project, conv)["consolidated"]["done"]] == ["DONE%02d" % i for i in range(1, 9)]
    left = [h["item"][:6] for h in thread_mod.history(project, conv) if h["kind"] == "done"]
    assert left == ["DONE09", "DONE10"], left
    assert "  done: DONE01 main work: the watcher fix" in digest(project).splitlines()


def test_corrections_are_kept_apart_from_decisions_and_shown_before_extra_steps(project):
    """A correction is filed as one, not as a decision, and it outranks the third and fourth
    next steps when the block is full."""
    nexts = "".join("- NEXT%02d %s\n" % (i, "n" * 200) for i in range(1, 5))
    handoff(project, "## 2026-12-25 — release check\n\n### Intent\n> %s\n\n### Corrections\n"
            "- The digest said 2.2.1 waited on a branch; it was already on main.\n\n### Decisions\n"
            "- keep the pptx\n\n### Next\n%s" % ("Make the release reliable. " * 30, nexts))
    conv = threads_in(project)[0]
    c = thread(project, conv)["consolidated"]
    assert c["corrected"] == ["The digest said 2.2.1 waited on a branch; it was already on main."], c
    assert c["decided"] == ["keep the pptx"], c
    with open(os.path.join(project, ".agent-spec", "sessions", conv, "thread.md"), encoding="utf-8") as fh:
        assert "## Corrections\n\n- The digest said 2.2.1" in fh.read()
    block = thread_mod.digest_block(project)
    assert any(ln.startswith("  correction: The digest said 2.2.1") for ln in block), block
    assert sum(len(ln.encode()) + 1 for ln in block) <= thread_mod.DIGEST_CAP


def test_handoff_records_branch_and_head_and_the_digest_says_what_moved(project):
    """Found 2026-12-25: two chats were told to push release-2.2.1-cleanup after it had been
    merged and deleted. The record carries HEAD and the branches it names; the digest checks them."""
    git(project, "init", "-q", "-b", "main")
    git(project, "commit", "-q", "--allow-empty", "-m", "one")
    git(project, "branch", "release-x")
    handoff(project, "## 2026-12-23 — release\n\n### Next\n- ask whether to push `release-x` to origin\n")
    t = thread(project, threads_in(project)[0])
    assert t["branch"] == "main" and t["head"] == git(project, "rev-parse", "HEAD"), t
    assert t["named_branches"] == ["release-x"], t
    assert not any("since its handoff" in ln for ln in thread_mod.digest_block(project))
    git(project, "commit", "-q", "--allow-empty", "-m", "two")
    git(project, "commit", "-q", "--allow-empty", "-m", "three")
    git(project, "branch", "-D", "release-x")
    since = [ln for ln in thread_mod.digest_block(project) if "since its handoff" in ln]
    assert since and "2 commits on main" in since[0] and "`release-x` is no longer a branch" in since[0], since


def test_goal_line_and_the_latest_prompt_survive_a_long_intent(project):
    prompts = "".join("> PROMPT%02d %s\n" % (i, "please look at the dashboard watcher again " * 2) for i in range(1, 16))
    handoff(project, "## 2026-12-25 — watcher\n\n### Goal\nMake the dashboard watcher see every ingest input.\n\n"
            "### Intent\n%s\n### Next\n- run check-all\n" % prompts)
    block = thread_mod.digest_block(project)
    text = "\n".join(block)
    assert "  goal: Make the dashboard watcher see every ingest input." in block, block
    assert "PROMPT01" in text and "PROMPT15" in text, text
    assert sum(len(ln.encode()) + 1 for ln in block) <= thread_mod.DIGEST_CAP


def test_a_long_pasted_prompt_shows_its_closing_ask(project):
    hook(project, "chat-paste", "beforeSubmitPrompt",
         prompt="Traceback line\n" * 300 + "Why does the parser drop the last row?")
    block = thread_mod.digest_block(project)
    assert any("Why does the parser drop the last row?" in ln for ln in block), block


def test_handoff_goes_to_the_chat_the_pre_tool_hook_named(project):
    """Found 2026-12-25: the handoff took the chat of the newest events.jsonl row, so with two
    chats open the other one's thread got this chat's plan."""
    for conv in ("chat-a", "chat-b"):
        hook(project, conv, "beforeSubmitPrompt", prompt="task for %s" % conv)
    pre_tool(project, "chat-a", "./.agent-spec/bin/agent-spec-memory.py handoff --promote none")
    shell(project, "chat-b", "ls", 0)  # chat-b now has the newest event
    handoff(project, "## 2026-12-25 — a's work\n\n### Next\n- CHAT-A-NEXT deploy\n")
    assert thread(project, "chat-a")["consolidated"]["next"] == ["CHAT-A-NEXT deploy"]
    assert thread(project, "chat-b")["consolidated"]["next"] == []
    with open(os.path.join(project, ".agent-spec", "SESSION-SNAPSHOT.md"), encoding="utf-8") as fh:
        assert "<!-- conversation: chat-a -->" in fh.read()


def test_a_marker_written_for_another_command_is_not_trusted(project):
    hook(project, "chat-p", "beforeSubmitPrompt", prompt="task p")
    pre_tool(project, "chat-p", "./.agent-spec/bin/agent-spec-thread.py show")
    hook(project, "chat-p", "stop", status="completed")
    hook(project, "chat-q", "beforeSubmitPrompt", prompt="task q")  # mid-turn; its call wrote no marker
    note = subprocess.run([sys.executable, ".agent-spec/bin/agent-spec-thread.py", "note", "--next", "Q-NEXT"],
                          cwd=project, capture_output=True, text=True, timeout=20)
    assert note.returncode == 0, note.stderr
    assert thread(project, "chat-q")["consolidated"]["next"] == ["Q-NEXT"]
    assert thread(project, "chat-p")["consolidated"]["next"] == []


def test_handoffs_from_two_chats_without_ids_keep_separate_threads(project):
    """Found 2026-12-25: a second handoff within 15 minutes folded into the newest thread, whatever
    its chat. Without an id, only the same chat's earlier handoff (same first prompt) is reused."""
    checkout(project, "main")
    handoff(project, "## 2026-12-25 — main work\n\n### Intent\n> MAIN-ASK fix the login redirect\n\n### Next\n- MAIN-NEXT\n")
    checkout(project, "feature")
    handoff(project, "## 2026-12-25 — feature work\n\n### Intent\n> FEATURE-ASK finish the export\n\n"
            "### Next\n- FEATURE-NEXT\n")
    assert len(threads_in(project)) == 2
    assert "FEATURE-ASK" in "\n".join(thread_mod.digest_block(project))
    checkout(project, "main")
    block = "\n".join(thread_mod.digest_block(project)).split("other open threads")[0]
    assert "MAIN-ASK" in block and "  next: MAIN-NEXT" in block and "FEATURE" not in block, block
    handoff(project, "## 2026-12-25 — main work, later\n\n### Intent\n> MAIN-ASK fix the login redirect\n"
            "> and the logout one\n\n### Next\n- MAIN-NEXT-2\n")
    assert len(threads_in(project)) == 2, "the same chat's second handoff folds into its own thread"
    main = next(thread(project, c) for c in threads_in(project) if thread(project, c)["branch"] == "main")
    assert main["consolidated"]["next"] == ["MAIN-NEXT-2"]
    assert main["intent"].endswith("and the logout one"), "the newer, longer intent of the same chat wins"


def test_a_snapshot_intent_over_the_cap_keeps_the_rest_in_the_history(project):
    handoff(project, "## 2026-12-25 — long ask\n\n### Intent\n> %sTHE-END\n\n### Next\n- read it\n" % ("word " * 2000))
    conv = threads_in(project)[0]
    assert len(thread(project, conv)["intent"]) <= thread_mod.INTENT_MAX
    full = [h["item"] for h in thread_mod.history(project, conv) if h["kind"] == "intent"]
    assert full and full[0].endswith("THE-END"), full
