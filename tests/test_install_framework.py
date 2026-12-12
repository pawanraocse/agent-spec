#!/usr/bin/env python3
"""LL-010: install links the framework docs (personas, pipeline, rules, coding-standards,
anti-hallucination, templates) into a project's .agent-spec/ instead of copying them. An old
copy loses its byte-identical files; edited files are kept and that folder is not linked.
--copy-framework-docs copies. The package's memory/ docs are no longer copied.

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
        assert not os.path.exists(spec(proj, "memory", "RAG-SPEC.md"))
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
        os.makedirs(spec(proj, "memory"), exist_ok=True)
        shutil.copy(os.path.join(REPO_DIR, "memory", "RAG-SPEC.md"), spec(proj, "memory", "RAG-SPEC.md"))
        with open(spec(proj, "coding-standards", "SIMPLICITY-FIRST.md"), "a") as fh:
            fh.write("\nOur own addition.\n")
        out = install(home, proj)
        assert os.path.islink(spec(proj, "personas"))  # every file identical: replaced by a link
        cs = spec(proj, "coding-standards")
        assert not os.path.islink(cs) and os.listdir(cs) == ["SIMPLICITY-FIRST.md"], os.listdir(cs)
        assert "kept edited framework docs" in out and ".agent-spec/coding-standards (1 edited)" in out, out
        assert not os.path.exists(spec(proj, "memory", "RAG-SPEC.md"))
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
