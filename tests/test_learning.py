#!/usr/bin/env python3
"""What a project learns on its own: the measured code style (bin/aspec_style.py), standing
instructions from chat (bin/aspec_memory/directives.py), and which messages count as a correction.

Run: python3 -m pytest -q tests/test_learning.py
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import time

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(REPO, "bin")


def _load(filename, name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(BIN, filename))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


style = _load("aspec_style.py", "aspec_style_test")
receipt = _load("agent-spec-receipt.py", "receipt_test")
threads = _load("agent-spec-thread.py", "thread_learning_test")


def write(root, rel, text):
    path = os.path.join(root, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return rel


# ---------------------------------------------------------------- code style

PY = '''def load_user(user_id: int) -> dict:
    """Load one."""
    name = f"user {user_id}"
    return {"name": name, "id": "x", "kind": "y"}


def save_user(user: dict) -> None:
    """Save one."""
    print(f"saved {user}", "a", "b", "c")
'''
TS = """import { a } from './a';
export function loadUser(userId: string) {
  const kind = 'user';
  const other = 'x' + 'y' + 'z' + 'w';
  return kind;
}
export const saveUser = (u: string) => {
  return u;
};
"""


def test_style_profile_names_only_what_dominates(tmp_path):
    root = str(tmp_path)
    files = [write(root, "app/mod_%d.py" % n, PY) for n in range(8)]
    files += [write(root, "web/f%d.ts" % n, TS) for n in range(8)]
    files += [write(root, "tests/test_%d.py" % n, "def test_it():\n    assert True\n") for n in range(5)]
    got = style.measure(root, files)
    assert got["languages"]["Python"][:3] == ["4-space", "double quotes", "snake_case functions"]
    assert "type hints" in got["languages"]["Python"] and "f-strings" in got["languages"]["Python"]
    ts = got["languages"]["TypeScript"]
    assert {"2-space", "single quotes", "semicolons", "camelCase functions", "named exports"} <= set(ts)
    assert got["tests"] == "tests in tests/ named test_*.py"
    line = style.line(got)
    assert line.startswith("match this project's style (measured): Python 4-space") and len(line.encode()) <= style.LINE_CAP


def test_style_profile_says_nothing_about_a_mixed_or_tiny_code_base(tmp_path):
    root = str(tmp_path)
    mixed = [write(root, "a%d.py" % n, PY if n % 2 else PY.replace('"', "'").replace("    ", "   ").replace("'''", '"""'))
             for n in range(10)]
    found = style.measure(root, mixed)["languages"].get("Python", [])
    assert not any("quotes" in x or "space" in x for x in found), found
    assert style.line(style.measure(root, [write(root, "one.py", PY)])) == ""
    assert style.line({}) == ""


def test_a_build_writes_the_profile_and_the_digest_shows_it_and_corrects_it(tmp_path):
    root = str(tmp_path)
    spec_bin = os.path.join(root, ".agent-spec", "bin")
    os.makedirs(spec_bin)
    for name in ("graphify-build.py", "aspec_style.py", "agent-spec-digest.py"):
        shutil.copy(os.path.join(BIN, name), spec_bin)
    subprocess.run(["git", "init", "-q", root], check=True)

    def digest():
        subprocess.run([sys.executable, os.path.join(spec_bin, "graphify-build.py"), "--quiet"], cwd=root, check=True,
                       capture_output=True)
        return subprocess.run([sys.executable, os.path.join(spec_bin, "agent-spec-digest.py")], cwd=root,
                              capture_output=True, text=True).stdout
    for n in range(6):
        write(root, "app/mod_%d.py" % n, PY)
    assert "Python 4-space, double quotes" in digest()
    with open(os.path.join(root, ".agent-spec", "graph", "CONVENTIONS.md")) as fh:
        assert "| Python | 4-space, double quotes" in fh.read()
    for n in range(6):  # the project moves to single quotes: the next build follows
        write(root, "app/mod_%d.py" % n, PY.replace('"""', "@@").replace('"', "'").replace("@@", '"""') + "\n\nLIMIT = 10\n")
    out = digest()
    assert "Python 4-space, single quotes" in out and "double quotes" not in out


def test_untracked_downloads_do_not_set_the_style(tmp_path):
    root = str(tmp_path)
    subprocess.run(["git", "init", "-q", root], check=True)
    mine = [write(root, "app/mod_%d.py" % n, PY) for n in range(6)]
    theirs = [write(root, "data/models/m_%d.py" % n, PY.replace('"""', "@@").replace('"', "'").replace("@@", '"""'))
              for n in range(40)]
    assert style.own_files(root, mine + theirs) == mine + theirs  # nothing tracked yet: use what there is
    subprocess.run(["git", "-C", root, "add", "app"], check=True)
    assert style.own_files(root, mine + theirs) == mine
    assert "double quotes" in style.measure(root, style.own_files(root, mine + theirs))["languages"]["Python"]


# ---------------------------------------------------------------- corrections

@pytest.mark.parametrize("text", [
    "no, use the other client", "Don't change the API", "That's not what I asked for", "you removed the export button",
    "It still fails with the same error", "I told you to keep the header", "why did you delete the test?",
    "this is wrong, the total should include tax", "undo that"])
def test_corrections_are_recognised(text):
    assert receipt.is_correction(text)


@pytest.mark.parametrize("text", [
    "no problem, go on", "not sure, what do you think?", "Actually that's great", "stop the server",
    "add a note field to the form", "now write the tests", "/agent-spec-snapshot", "don't worry about it", ""])
def test_ordinary_messages_are_not_corrections(text):
    assert not receipt.is_correction(text)


def test_missing_path_friction_says_where_the_file_is(tmp_path):
    root = str(tmp_path)
    subprocess.run(["git", "init", "-q", root], check=True)
    write(root, "src/app/settings.py", "X = 1\n")
    os.makedirs(os.path.join(root, ".agent-spec", "metrics"))
    with open(os.path.join(root, ".agent-spec", "metrics", "events.jsonl"), "w") as fh:
        fh.write(json.dumps({"event": "postToolUseFailure", "conversation_id": "s1", "tool_name": "Read",
                             "target": "file_path=" + os.path.join(root, "app", "settings.py"),
                             "error_message": "File not found"}) + "\n")
    rows = receipt.friction(root, {"session_id": "s1"})
    assert rows[0][3] == "`app/settings.py` does not exist; the file is `src/app/settings.py`"
    os.remove(os.path.join(root, "src", "app", "settings.py"))
    assert receipt.friction(root, {"session_id": "s1"}) == []  # a guessed name teaches nothing


def test_a_users_correction_is_kept_over_repeated_friction(tmp_path):
    path = str(tmp_path / "memory" / "staged-candidates.jsonl")
    rows = [{"candidate": "no, use the shared client", "session_id": "s0", "status": "pending"}]
    rows += [{"key": "retry:%d" % n, "candidate": "x", "count": 9, "status": "pending"} for n in range(receipt.STAGED_CAP + 5)]
    receipt._write_staged(path, rows)
    kept = receipt._read_staged(path)
    assert len(kept) == receipt.STAGED_CAP and kept[0]["candidate"] == "no, use the shared client"


# ---------------------------------------------------------------- standing instructions

@pytest.fixture
def project(tmp_path):
    spec_bin = tmp_path / ".agent-spec" / "bin"
    spec_bin.mkdir(parents=True)
    for name in ("agent-spec-thread.py", "agent-spec-memory.py"):
        shutil.copy(os.path.join(BIN, name), spec_bin)
    shutil.copytree(os.path.join(BIN, "aspec_memory"), spec_bin / "aspec_memory",
                    ignore=shutil.ignore_patterns("__pycache__"))
    return str(tmp_path)


_CLOCK = [0]


def say(root, chat, prompt):
    t = threads.load(root, chat) or threads.new_thread(chat)
    _CLOCK[0] += 1
    threads._spill(t, "ask", {"turn": 1, "prompt": prompt})
    t["_spill"][-1]["ts"] = "2026-12-01T%02d:%02d:00Z" % divmod(_CLOCK[0], 60)
    threads.save(root, t)


def memory(root, *args):
    return subprocess.run([sys.executable, os.path.join(root, ".agent-spec", "bin", "agent-spec-memory.py"), *args],
                          cwd=root, capture_output=True, text=True, env=dict(os.environ, AGENT_SPEC_LLM="none"))


def facts(root):
    folder = os.path.join(root, ".agent-spec", "memory", "facts")
    out = {}
    for n in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        with open(os.path.join(folder, n)) as fh:
            text = fh.read()
        out[text.rsplit("---\n", 1)[1].strip()] = text
    return out


def test_a_standing_instruction_is_saved_once_in_the_users_words(project):
    say(project, "c1", "Fix the export.\nFrom now on run the linter before you say done. Never touch auth/legacy.py.")
    assert "learned 1" in memory(project, "learn-directives").stdout
    got = facts(project)
    assert list(got) == ["From now on run the linter before you say done."], got
    text = next(iter(got.values()))
    assert "source: user instruction, chat c1" in text and "confidence: HIGH" in text
    assert "learned 0" in memory(project, "learn-directives").stdout
    say(project, "c2", "from now on, run the linter before you say done")
    assert "learned 0" in memory(project, "learn-directives").stdout


def test_a_plain_never_needs_two_chats(project):
    say(project, "c1", "Never commit generated files to the repo.")
    say(project, "c1", "never commit generated files to the repo!")
    assert "learned 0" in memory(project, "learn-directives").stdout
    say(project, "c2", "add the report page. never commit the generated files to the repo.")
    assert "learned 1" in memory(project, "learn-directives").stdout
    assert "type: constraint" in next(iter(facts(project).values()))


def test_a_rule_inside_a_longer_sentence_is_learned_and_a_task_limit_is_not(project):
    say(project, "c1", "fix the failing test, but do not use lenient stubs. Do not change anything else.")
    assert "learned 0" in memory(project, "learn-directives").stdout
    say(project, "c2", "add the report test and don't use lenient stubs. Do not change anything else.")
    say(project, "c3", "Exports should never contain the customer id.")
    say(project, "c4", "The exports should never contain a customer id.")
    assert "learned 1" in memory(project, "learn-directives").stdout
    assert list(facts(project)) == ["The exports should never contain a customer id."], facts(project)
    say(project, "c5", "speed it up, and do not use lenient stubs")
    memory(project, "learn-directives")
    assert "Do not use lenient stubs" in facts(project), facts(project)
    assert not any("anything else" in f for f in facts(project))


def test_the_same_task_sent_again_teaches_nothing(project):
    task = "Fix the settings page. The page should not reload when I click Save."
    say(project, "c1", task)
    say(project, "c2", task)
    say(project, "c3", "Please fix the settings page. The page should not reload when I click Save. Thanks!")
    assert "learned 0" in memory(project, "learn-directives").stdout, facts(project)
    say(project, "c4", "Add an export button to reports. The page should not reload when I click Save.")
    assert "learned 1" in memory(project, "learn-directives").stdout  # another task, the same wish: a habit


def test_the_same_rules_above_two_tasks_are_a_habit(project):
    rules = "Never use the any type in TypeScript. Always write the failing test first. Do not add new dependencies.\n"
    say(project, "c1", rules + "Fix the login bug.")
    assert "learned 0" in memory(project, "learn-directives").stdout
    say(project, "c2", rules + "Add an export button to reports.")
    assert "learned 3" in memory(project, "learn-directives").stdout, facts(project)


def test_two_short_tasks_sharing_generic_words_still_learn_a_rule(project):
    say(project, "c1", "Fix bug in login.py. Never use mocks.")
    say(project, "c2", "Fix bug in signup.py. Never use mocks.")
    assert "learned 1" in memory(project, "learn-directives").stdout, facts(project)


def test_pasted_code_blocks_do_not_make_one_task_look_like_two(project):
    say(project, "c1", "Fix the settings page. The page should not reload when I click Save.\n```\nalpha beta gamma\n```")
    say(project, "c2", "Fix the settings page. The page should not reload when I click Save.\n```\ndelta epsilon zeta\n```")
    assert "learned 0" in memory(project, "learn-directives").stdout, facts(project)


def test_a_rule_sent_alone_twice_is_learned_and_a_wish_is_not(project):
    for chat in ("c1", "c2"):
        say(project, chat, "Never commit generated files to the repo.")
    for chat in ("c3", "c4"):
        say(project, chat, "The page should not reload when I click Save.")
    memory(project, "learn-directives")
    assert list(facts(project)) == ["Never commit generated files to the repo."], facts(project)


def test_a_pasted_document_is_not_the_users_instruction(project):
    log = "GET /health 200\n" * 600
    say(project, "c1", "From now on run the linter first. Why does this fail?\n" + log + "We always deploy on Fridays.\n")
    say(project, "c2", "Look at <doc>\n" + "We never test the old module.\n" * 400 + "</doc>")
    memory(project, "learn-directives")
    assert list(facts(project)) == ["From now on run the linter first."], facts(project)


def test_long_prompts_do_not_stall_the_chat_end_pass(project):
    for chat, who in (("c1", "Service"), ("c2", "Worker")):
        say(project, chat, "\n".join("%s %d must not call endpoint %d without a token." % (who, n, n * 7)
                                     for n in range(6000)))
    started = time.time()
    memory(project, "learn-directives")
    assert time.time() - started < 8  # 13 s in the comparison alone before, for a third of this text


def test_questions_code_quotes_and_one_off_remarks_are_ignored(project):
    say(project, "c1", "In this repo, how do we run the tests?\n> from now on use tabs everywhere\n"
                       "```\nfrom now on print the header\n```\n<log>we always use port 8080 here</log>\n"
                       "In this project the build is broken right now.")
    assert "learned 0" in memory(project, "learn-directives").stdout and facts(project) == {}


def test_a_changed_mind_replaces_and_a_retired_instruction_stays_out(project):
    say(project, "c1", "In this repo always use yarn for frontend package installs.")
    memory(project, "learn-directives")
    say(project, "c2", "In this repo never use yarn for frontend package installs.")
    assert "learned 1" in memory(project, "learn-directives").stdout
    got = facts(project)
    assert "status: superseded" in got["In this repo always use yarn for frontend package installs."]
    new = got["In this repo never use yarn for frontend package installs."]
    fid = new.split("id: ", 1)[1].split("\n", 1)[0]
    assert memory(project, "forget", fid).returncode == 0
    say(project, "c3", "In this repo never use yarn for frontend package installs.")
    assert "learned 0" in memory(project, "learn-directives").stdout
