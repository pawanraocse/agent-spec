#!/usr/bin/env python3
"""H-067: lint-refs warns on a SKILL.md over 4,096 B without failing, and enforces --strict budgets."""
import importlib.util
import os
import shutil
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("lint_refs", os.path.join(REPO, "bin", "agent-spec-lint-refs.py"))
lint = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lint)


class LintRefsSizeTest(unittest.TestCase):
    def test_a_big_skill_body_is_a_warning(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        for name, size in (("agent-spec-big", 4097), ("agent-spec-ok", 4096)):
            os.makedirs(os.path.join(tmp, "skills", name))
            with open(os.path.join(tmp, "skills", name, "SKILL.md"), "w") as fh:
                fh.write("x" * size)
        warnings = lint.size_warnings(tmp)
        self.assertEqual(len(warnings), 1)
        self.assertIn("skills/agent-spec-big/SKILL.md is 4097 B", warnings[0])
        self.assertEqual(lint.check(tmp), [], "a size warning is not a dangling-reference failure")

    def test_strict_budgets_catch_oversized_body_and_description(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        os.makedirs(os.path.join(tmp, "skills", "agent-spec-fat"))
        with open(os.path.join(tmp, "skills", "agent-spec-fat", "SKILL.md"), "w") as fh:
            fh.write("---\nname: agent-spec-fat\ndescription: " + ("a" * 81) + "\n---\n" + ("x" * 2048))
        issues = lint.budget_warnings(tmp)
        self.assertEqual(len(issues), 2)
        self.assertEqual(lint.main(["--strict", tmp]), 1)

    def test_a_generated_path_is_not_dangling_but_its_neighbour_is(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        with open(os.path.join(tmp, "README.md"), "w") as fh:
            fh.write("See bin/aspec_platform/ui/dist/index.html and bin/aspec_platform/ui/distant.md\n")
        self.assertEqual(lint.check(tmp),
                         ["README.md names bin/aspec_platform/ui/distant.md, which does not exist"])

    def test_this_repo_has_no_skill_over_the_line(self):
        self.assertEqual(lint.size_warnings(REPO), [])
        self.assertEqual(lint.budget_warnings(REPO), [])


if __name__ == "__main__":
    unittest.main()
