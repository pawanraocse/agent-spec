#!/usr/bin/env python3
"""Tests for reading every Cursor `projects` folder on the machine: this workspace's own
folder, another host's view of the same path (Windows Cursor's `wsl-localhost-…`), another
machine's folder with the same name (read automatically, excludable), explicit additions,
and one copy per session when the same chat sits in two places.

Run: python3 tests/test_transcript_aliases.py
"""
import http.client
import json
import os
import subprocess
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _api_support import ApiCase  # noqa: E402
from _ingest_support import IngestCase, ingest  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLI = os.path.join(ROOT, "bin", "agent-spec-platform.py")
MAC = "Users-someone-dev-proj"            # same folder name "proj": matched by name
OTHER = "Users-someone-dev-unrelated"     # not this project unless added


def basic():
    with open(os.path.join(ROOT, "tests", "fixtures", "transcripts", "basic.jsonl"), encoding="utf-8") as fh:
        return fh.read()


def write_session(base, slug, sid, text):
    folder = os.path.join(base, slug, "agent-transcripts", sid)
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, sid + ".jsonl"), "w", encoding="utf-8") as fh:
        fh.write(text)


class Machine:
    """A fake home with a WSL projects folder and a Windows one, wired through the env."""

    def setup_machine(self, project):
        self.home = os.path.join(self.tmp, "home")
        self.wsl = os.path.join(self.home, ".cursor", "projects")
        self.win = os.path.join(self.tmp, "mnt", "c", "Users", "me", ".cursor", "projects")
        os.makedirs(self.wsl, exist_ok=True)
        os.makedirs(self.win, exist_ok=True)
        patcher = mock.patch.dict(os.environ, {"HOME": self.home,
                                               ingest.ROOTS_ENV: os.pathsep.join([self.wsl, self.win])})
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("AGENT_SPEC_TRANSCRIPT_ROOT", None)
        own = ingest.project_slug(project)
        text = basic()
        write_session(self.wsl, own, "local-1", text)
        write_session(self.win, "wsl-localhost-Ubuntu-" + own, "win-1", text)
        write_session(self.wsl, MAC, "mac-1", text)
        write_session(self.wsl, OTHER, "other-1", text)


class TranscriptFoldersTest(Machine, IngestCase):
    def setUp(self):
        super().setUp()
        self.setup_machine(self.project)

    def rows(self, sql):
        conn = self.conn()
        try:
            return conn.execute(sql).fetchall()
        finally:
            conn.close()

    def sessions(self):
        return sorted(r[0] for r in self.rows("SELECT DISTINCT session_id FROM requests"))

    def test_reads_own_windows_view_and_name_match(self):
        report = self.run_ingest("transcripts")["transcripts"]
        self.assertEqual(report["files"], 3)
        self.assertEqual(self.sessions(), ["local-1", "mac-1", "win-1"])
        states = {slug: state for slug, _root, state in ingest.matched_folders(self.project)}
        self.assertEqual(states[MAC], ingest.NAMED)
        self.assertNotIn(OTHER, states)

    def test_exclusion_and_addition(self):
        ingest.write_aliases(self.project, [OTHER], [MAC])
        self.run_ingest("transcripts")
        self.assertEqual(self.sessions(), ["local-1", "other-1", "win-1"])

    def test_same_session_in_two_folders_counts_once_largest_wins(self):
        write_session(self.win, MAC, "mac-1", basic() + basic())  # a fuller copy of the same chat
        self.run_ingest("transcripts")
        paths = self.rows("SELECT DISTINCT transcript_path FROM requests WHERE session_id = 'mac-1'")
        self.assertEqual(len(paths), 1)
        self.assertTrue(paths[0][0].startswith(os.path.realpath(self.win) + os.sep))

    def test_alias_file_drops_paths_and_comments(self):
        with open(ingest.alias_path(self.project), "w", encoding="utf-8") as fh:
            fh.write("# comment\n\n../../etc\n/abs/path\n%s  # mac\n%s\n!%s\n.\n" % (OTHER, OTHER, MAC))
        self.assertEqual(ingest.read_aliases(self.project), [OTHER])
        self.assertEqual(ingest.read_exclusions(self.project), [MAC])
        roots = ingest.transcript_roots(self.project)
        bases = (os.path.realpath(self.wsl) + os.sep, os.path.realpath(self.win) + os.sep)
        self.assertTrue(all(any(r.startswith(b) for b in bases) for r in roots))

    def test_env_override_replaces_everything(self):
        os.environ["AGENT_SPEC_TRANSCRIPT_ROOT"] = self.root
        self.assertEqual(ingest.transcript_roots(self.project), [self.root])

    def cli(self, *args):
        return subprocess.run([sys.executable, CLI, "transcripts", *args, "--project", self.project],
                              capture_output=True, text=True, env=dict(os.environ), timeout=60)

    def test_cli_list_add_remove(self):
        out = self.cli()
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("matched by name", out.stdout)
        self.assertNotIn(OTHER, out.stdout)
        self.assertEqual(self.cli("add", OTHER).returncode, 0)
        self.assertEqual(ingest.read_aliases(self.project), [OTHER])
        self.assertEqual(self.cli("remove", MAC).returncode, 0)
        self.assertEqual(ingest.read_exclusions(self.project), [MAC])
        bad = self.cli("add", "Users-nobody-here")
        self.assertEqual(bad.returncode, 2)
        self.assertIn("no agent-transcripts", bad.stderr)
        self.assertEqual(self.cli("add", "../x").returncode, 2)


class TranscriptSourcesApiTest(Machine, ApiCase):
    """GET /api/transcripts lists every folder; POST adds (ingests) or removes (drops) one."""

    def setUp(self):
        super().setUp()
        self.setup_machine(self.project)

    def post(self, body):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        raw = json.dumps(body).encode()
        conn.request("POST", "/api/transcripts", body=raw, headers={
            "Host": "127.0.0.1:%d" % self.port, "Content-Type": "application/json",
            "Content-Length": str(len(raw)), "X-Agent-Spec-Token": self.token})
        resp = conn.getresponse()
        out = resp.status, json.loads(resp.read() or b"{}")
        conn.close()
        return out

    def states(self):
        return {f["slug"]: f["state"] for f in self.get_json("/api/transcripts")["folders"]}

    def test_list_add_remove(self):
        states = self.states()
        self.assertEqual((states[MAC], states[OTHER]), ("matched by name", "other"))
        status, body = self.post({"action": "add", "slug": OTHER})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["ingest"]["files"], 4)
        self.assertEqual(self.states()[OTHER], "added")
        added = [f for f in self.get_json("/api/transcripts")["folders"] if f["slug"] == OTHER][0]
        self.assertGreater(added["requests"], 0)
        status, body = self.post({"action": "remove", "slug": OTHER})
        self.assertEqual((status, body["ingest"]), (200, {"forgotten": 1}))
        self.assertEqual(self.states()[OTHER], "other")
        status, _ = self.post({"action": "remove", "slug": MAC})
        self.assertEqual((status, self.states()[MAC]), (200, "excluded"))

    def test_rejects_bad_input(self):
        own = ingest.project_slug(self.project)
        for body in ({"action": "add", "slug": "../etc"}, {"action": "zap", "slug": OTHER},
                     {"action": "add", "slug": "Users-nobody"}, {"action": "remove", "slug": own},
                     {"action": "remove", "slug": "wsl-localhost-Ubuntu-" + own}):
            status, _ = self.post(body)
            self.assertEqual(status, 400, body)


if __name__ == "__main__":
    unittest.main()
