#!/usr/bin/env python3
"""H-067: lint-refs warns on a SKILL.md over 4,096 B without failing, and this repo has none."""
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

    def test_this_repo_has_no_skill_over_the_line(self):
        self.assertEqual(lint.size_warnings(REPO), [])


if __name__ == "__main__":
    unittest.main()
