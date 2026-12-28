#!/usr/bin/env python3
"""LL-010: install links the framework docs (personas, pipeline, rules, coding-standards,
anti-hallucination, templates) into a project's .agent-spec/ instead of copying them. An old
copy loses its byte-identical files; edited files are kept and that folder is not linked.
--copy-framework-docs copies.

Run: python3 tests/test_install_framework.py
"""
import os
import shutil
import subprocess
import tempfile

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INSTALL = os.path.join(REPO_DIR, "install.sh")
FOLDERS = ("personas", "pipeline", "rules", "coding-standards", "anti-hallucination", "templates")


def workspace():
    home = os.path.realpath(tempfile.mkdtemp())
    proj = os.path.realpath(tempfile.mkdtemp())
    subprocess.run(["git", "init", "-q", proj], check=True)
    with open(os.path.join(proj, "a.py"), "w") as fh:
        fh.write("import os\n")
    return home, proj


def install(home, proj, *extra):
    res = subprocess.run(["bash", INSTALL, "--project-only", *extra], cwd=proj, capture_output=True, text=True,
                         env=dict(os.environ, HOME=home, AGENT_SPEC_LLM="none"), timeout=300)
    assert res.returncode == 0, (res.stdout + res.stderr)[-1500:]
    return res.stdout


def spec(proj, *parts):
    return os.path.join(proj, ".agent-spec", *parts)


def test_fresh_project_gets_links_and_no_memory_docs():
    home, proj = workspace()
    try:
        out = install(home, proj)
        for folder in FOLDERS:
            if os.path.isdir(os.path.join(REPO_DIR, folder)):
                path = spec(proj, folder)
                assert os.path.islink(path), folder
                assert os.path.realpath(path) == os.path.realpath(os.path.join(REPO_DIR, folder))
        assert os.path.isfile(spec(proj, "personas", "SECURITY.md"))  # skills' paths still resolve
        assert "framework docs linked" in out, out
        install(home, proj)  # idempotent: a second run keeps the links
        assert os.path.islink(spec(proj, "personas"))
    finally:
        shutil.rmtree(home, ignore_errors=True)
        shutil.rmtree(proj, ignore_errors=True)


def test_old_copy_loses_identical_files_and_keeps_edits():
    home, proj = workspace()
    try:
        for folder in ("personas", "coding-standards"):
            shutil.copytree(os.path.join(REPO_DIR, folder), spec(proj, folder))
        with open(spec(proj, "coding-standards", "SIMPLICITY-FIRST.md"), "a") as fh:
            fh.write("\nOur own addition.\n")
        out = install(home, proj)
        assert os.path.islink(spec(proj, "personas"))  # every file identical: replaced by a link
        cs = spec(proj, "coding-standards")
        assert not os.path.islink(cs) and os.listdir(cs) == ["SIMPLICITY-FIRST.md"], os.listdir(cs)
        assert "kept edited framework docs" in out and ".agent-spec/coding-standards (1 edited)" in out, out
    finally:
        shutil.rmtree(home, ignore_errors=True)
        shutil.rmtree(proj, ignore_errors=True)


def test_copy_framework_docs_copies():
    home, proj = workspace()
    try:
        install(home, proj)
        install(home, proj, "--copy-framework-docs")
        path = spec(proj, "personas")
        assert os.path.isdir(path) and not os.path.islink(path)
        assert os.path.isfile(os.path.join(path, "SECURITY.md"))
    finally:
        shutil.rmtree(home, ignore_errors=True)
        shutil.rmtree(proj, ignore_errors=True)


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for fn in tests:
        fn()
        print("  ok", fn.__name__)
    print("%d install-framework tests passed" % len(tests))


def unregister(home, proj):
    res = subprocess.run(["bash", os.path.join(REPO_DIR, "uninstall.sh"), "--unregister", proj],
                         capture_output=True, text=True, env=dict(os.environ, HOME=home), timeout=120)
    assert res.returncode == 0, res.stdout + res.stderr


def test_agents_md_is_the_template_and_leaves_with_unregister():
    home, proj = workspace()
    agents = os.path.join(proj, "AGENTS.md")
    try:
        with open(os.path.join(REPO_DIR, "templates", "AGENTS.md")) as fh:
            template = fh.read()
        install(home, proj)
        assert open(agents).read() == template
        # An unedited copy of this repo's own file, from an older install, is replaced.
        shutil.copyfile(os.path.join(REPO_DIR, "AGENTS.md"), agents)
        install(home, proj)
        assert open(agents).read() == template
        unregister(home, proj)
        assert not os.path.exists(agents)
    finally:
        shutil.rmtree(home, ignore_errors=True)
        shutil.rmtree(proj, ignore_errors=True)


def test_another_clone_of_agent_spec_keeps_its_own_agents_md():
    home, proj = workspace()
    agents = os.path.join(proj, "AGENTS.md")
    try:
        os.makedirs(os.path.join(proj, "bin"), exist_ok=True)
        shutil.copy(os.path.join(REPO_DIR, "bin", "agent-spec-selftest.sh"), os.path.join(proj, "bin"))
        shutil.copyfile(os.path.join(REPO_DIR, "AGENTS.md"), agents)
        with open(agents) as fh:
            own = fh.read()
        install(home, proj)
        assert open(agents).read() == own
        unregister(home, proj)
        assert open(agents).read() == own
    finally:
        shutil.rmtree(home, ignore_errors=True)
        shutil.rmtree(proj, ignore_errors=True)


def test_unregister_gives_back_the_users_own_agents_md():
    home, proj = workspace()
    agents = os.path.join(proj, "AGENTS.md")
    own = "# Ours\n\nRule one.\n\n\n---\n\nRule two.\n\n---\nRule three.\n"
    try:
        with open(agents, "w") as fh:
            fh.write(own)
        install(home, proj)
        assert ".cursor/rules/agent-spec.mdc" in open(agents).read()
        unregister(home, proj)
        assert open(agents).read() == own
    finally:
        shutil.rmtree(home, ignore_errors=True)
        shutil.rmtree(proj, ignore_errors=True)


def test_unregister_keeps_an_edited_template():
    home, proj = workspace()
    agents = os.path.join(proj, "AGENTS.md")
    try:
        install(home, proj)
        with open(agents, "a") as fh:
            fh.write("\n- Our own rule.\n")
        unregister(home, proj)
        assert "Our own rule." in open(agents).read()
    finally:
        shutil.rmtree(home, ignore_errors=True)
        shutil.rmtree(proj, ignore_errors=True)


def test_force_keeps_an_onboarded_constitution_and_flags_onboarding():
    """Review 2026-12-25, wave C: --force put the template back silently, so a project ran on
    template rules with no prompt to onboard again."""
    home, proj = workspace()
    try:
        install(home, proj)
        os.remove(spec(proj, ".onboarding-needed"))
        with open(spec(proj, "CONSTITUTION.md"), "w") as fh:
            fh.write("# Constitution\n\n1. Core works without the platform.\n")
        out = install(home, proj, "--force")
        backups = [n for n in os.listdir(spec(proj)) if n.startswith("CONSTITUTION.md.pre-force-")]
        assert len(backups) == 1, os.listdir(spec(proj))
        assert "Core works without the platform" in open(spec(proj, backups[0])).read()
        assert open(spec(proj, "CONSTITUTION.md")).read() == open(os.path.join(REPO_DIR, "templates", "project-constitution.md")).read()
        assert os.path.exists(spec(proj, ".onboarding-needed")) and "onboarding pending" in out, out
        with open(spec(proj, "CONSTITUTION.md"), "w") as fh:  # written again, forced again the same day
            fh.write("# Constitution\n\n1. Second version.\n")
        os.remove(spec(proj, ".onboarding-needed"))
        install(home, proj, "--force")
        backups = sorted(n for n in os.listdir(spec(proj)) if n.startswith("CONSTITUTION.md.pre-force-"))
        assert len(backups) == 2 and backups[1].endswith("-2"), backups
        assert "Core works" in open(spec(proj, backups[0])).read() and "Second" in open(spec(proj, backups[1])).read()
        for name in backups:
            os.remove(spec(proj, name))
        install(home, proj, "--force")  # the template itself is not backed up
        assert not [n for n in os.listdir(spec(proj)) if n.startswith("CONSTITUTION.md.pre-force-")]
    finally:
        shutil.rmtree(home, ignore_errors=True)
        shutil.rmtree(proj, ignore_errors=True)
