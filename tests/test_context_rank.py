#!/usr/bin/env python3
"""Ranking guard for `graphify-cli.py context`: a file with far more symbols than any other
names almost every word, so its symbol hits must not outrank a file whose own name matches.

Run: python3 tests/test_context_rank.py
"""
import importlib.util
import os
import unittest

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLI = os.path.join(REPO_DIR, "bin", "graphify-cli.py")


def load_cli():
    spec = importlib.util.spec_from_file_location("graphify_cli_rank", CLI)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def graph():
    """60 ordinary files with three symbols each, one page file, and one huge module whose
    symbols happen to contain the task words."""
    nodes = [{"id": "src/mod%02d.py" % i} for i in range(60)]
    symbols = [{"id": "src/mod%02d.py::fn%d_%s" % (i, j, w), "file": "src/mod%02d.py" % i}
               for i in range(60) for j, w in enumerate(("load", "save", "parse"))]
    nodes.append({"id": "ui/pages/Today.tsx"})
    symbols.append({"id": "ui/pages/Today.tsx::Today", "file": "ui/pages/Today.tsx"})
    nodes.append({"id": "bin/huge.py"})
    words = ["dashboard", "today", "page", "store", "fact", "list", "render", "query"]
    symbols += [{"id": "bin/huge.py::%s_%d" % (words[k % len(words)], k), "file": "bin/huge.py"}
                for k in range(200)]
    return {"nodes": nodes, "edges": [], "symbols": symbols}


class ContextRankTest(unittest.TestCase):
    def setUp(self):
        self.cli = load_cli()
        self.g = graph()

    def rank(self, task):
        words = [w for w in dict.fromkeys(self.cli._id_words(task)) if w not in self.cli._STOP]
        return self.cli._rank(self.cli._score_files(self.g, words), {}, task)

    def test_symbol_heavy_file_does_not_lead_a_name_match(self):
        self.assertEqual(self.rank("dashboard today page")[0], "ui/pages/Today.tsx")

    def test_symbol_heavy_file_is_still_found_by_its_symbols(self):
        self.assertIn("bin/huge.py", self.rank("render query")[:3])

    def test_ordinary_files_are_not_damped(self):
        scores = self.cli._score_files(self.g, ["parse"])
        self.assertEqual(len({scores[n["id"]] for n in self.g["nodes"][:60]}), 1)


if __name__ == "__main__":
    unittest.main()
