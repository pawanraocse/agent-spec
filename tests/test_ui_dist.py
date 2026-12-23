#!/usr/bin/env python3
"""H-084: the dashboard bundle is built or downloaded at install, never read from git."""
import importlib.util
import io
import os
import shutil
import stat
import subprocess
import tarfile
import tempfile
import unittest
from contextlib import redirect_stdout

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(REPO_DIR, "bin", "agent-spec-ui-dist.py")


def load():
    spec = importlib.util.spec_from_file_location("ui_dist_under_test", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def git(cwd, *args):
    subprocess.run(["git", "-C", cwd, *args], check=True, capture_output=True)


class UiDistTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = os.path.join(self.tmp, "clone")
        os.makedirs(os.path.join(self.repo, "ui-src"))
        with open(os.path.join(self.repo, "ui-src", "package.json"), "w") as fh:
            fh.write("{}\n")
        git(self.repo, "init", "-q")
        git(self.repo, "-c", "user.email=t@x", "-c", "user.name=t", "add", "-A")
        git(self.repo, "-c", "user.email=t@x", "-c", "user.name=t", "commit", "-qm", "init")
        self.m = load()
        self.m.REPO = self.repo
        self.m.UI_SRC = os.path.join(self.repo, "ui-src")
        self.m.DIST = os.path.join(self.repo, "bin", "aspec_platform", "ui", "dist")
        os.makedirs(os.path.dirname(self.m.DIST))
        self.env = dict(os.environ)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(self.env)))
        os.environ.pop("AGENT_SPEC_UI", None)
        os.environ.pop("AGENT_SPEC_UI_URL", None)
        # no npm on PATH unless a test puts one in tmp; everything else (git, mkdir) stays
        keep = [d for d in self.env.get("PATH", "").split(os.pathsep) if d and not os.path.exists(os.path.join(d, "npm"))]
        os.environ["PATH"] = os.pathsep.join([self.tmp] + keep)

    def _tree(self):
        return self.m.source_tree()

    def _bundle(self, files, stamp=None):
        """A release asset as CI packs it, served over file://."""
        src = os.path.join(self.tmp, "built")
        shutil.rmtree(src, ignore_errors=True)
        os.makedirs(src)
        for name, text in files.items():
            os.makedirs(os.path.dirname(os.path.join(src, name)) or src, exist_ok=True)
            with open(os.path.join(src, name), "w") as fh:
                fh.write(text)
        if stamp:
            with open(os.path.join(src, self.m.STAMP), "w") as fh:
                fh.write(stamp + "\n")
        real_dist, self.m.DIST = self.m.DIST, src
        out = os.path.join(self.tmp, "release")
        with redirect_stdout(io.StringIO()):
            self.assertEqual(self.m.pack(out), 0)
        self.m.DIST = real_dist
        asset = os.path.join(out, self.m.ASSET)
        os.environ["AGENT_SPEC_UI_URL"] = "file://" + asset
        return asset

    def _ensure(self, force=False):
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.assertEqual(self.m.ensure(force), 0)  # never fails the install
        return buf.getvalue()

    def test_no_node_downloads_the_release_bundle_and_checks_its_hash(self):
        self._bundle({"index.html": "<div id=root></div>", "assets/app.js": "x"}, stamp=self._tree())
        # A fresh clone has no ui/ folder at all: nothing in it is tracked.
        shutil.rmtree(os.path.dirname(self.m.DIST), ignore_errors=True)
        out = self._ensure()
        self.assertIn("downloaded", out)
        self.assertTrue(os.path.isfile(os.path.join(self.m.DIST, "assets", "app.js")))
        self.assertEqual(self.m.status()[0], "ok")
        self.assertIn("up to date", self._ensure())  # second run does nothing

    def test_a_tampered_bundle_is_refused(self):
        asset = self._bundle({"index.html": "ok"})
        with open(asset, "ab") as fh:
            fh.write(b"tampered")
        out = self._ensure()
        self.assertIn("sha256 mismatch", out)
        self.assertFalse(os.path.exists(os.path.join(self.m.DIST, "index.html")))

    def test_an_entry_outside_the_bundle_is_refused(self):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as tar:
            data = b"evil"
            info = tarfile.TarInfo("../escape.txt")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
        with self.assertRaisesRegex(ValueError, "unsafe entry"):
            self.m.unpack(buf.getvalue(), self.m.DIST)
        self.assertFalse(os.path.exists(os.path.join(os.path.dirname(self.m.DIST), "escape.txt")))

    def test_node_builds_and_stamps_the_source_tree(self):
        npm = os.path.join(self.tmp, "npm")
        with open(npm, "w") as fh:  # a stand-in npm: `run build` writes the bundle like vite does
            fh.write('#!/bin/sh\nif [ "$2" = "-s" ]; then mkdir -p "%s" && echo built > "%s/index.html"; fi\n'
                     % (self.m.DIST, self.m.DIST))
        os.chmod(npm, os.stat(npm).st_mode | stat.S_IEXEC)
        os.makedirs(os.path.join(self.m.UI_SRC, "node_modules"))
        out = self._ensure()
        self.assertIn("built with npm", out)
        self.assertEqual(self.m.built_tree(), self._tree())

    def test_a_bundle_from_older_ui_src_is_stale(self):
        self._bundle({"index.html": "old"}, stamp="0" * 40)
        self._ensure()
        self.assertEqual(self.m.status()[0], "stale")
        self.assertIn("different ui-src", self._ensure(force=True))

    def test_skip_and_nothing_available_leave_the_install_running(self):
        os.environ["AGENT_SPEC_UI"] = "skip"
        self.assertIn("skipped", self._ensure())
        os.environ["AGENT_SPEC_UI"] = "auto"
        os.environ["AGENT_SPEC_UI_URL"] = "file://" + os.path.join(self.tmp, "nope.tar.gz")
        out = self._ensure()
        self.assertIn("not installed", out)
        self.assertIn("npm not found", out)

    def test_the_bundle_is_not_tracked(self):
        tracked = subprocess.run(["git", "-C", REPO_DIR, "ls-files", "bin/aspec_platform/ui/dist"],
                                 capture_output=True, text=True, env=self.env).stdout.strip()
        self.assertEqual(tracked, "", "bin/aspec_platform/ui/dist is tracked again")


if __name__ == "__main__":
    unittest.main()
