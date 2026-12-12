#!/usr/bin/env python3
"""Imported Cursor stores: a `Cursor/User` folder copied from another machine into
~/.cursor/imported/<name>/ is read like the local store, and its chats reach a project whose
transcript aliases name the other machine's workspace slug.

Run: python3 tests/test_cursor_imports.py
"""
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "bin"))
from aspec_platform import cursor_sessions, ingest  # noqa: E402

MAC_WS = "/Users/someone/dev/proj"
CID = "11111111-2222-3333-4444-555555555555"


def make_store(user_dir, cid=CID, workspace=MAC_WS, prompt="fix the login bug"):
    gs = os.path.join(user_dir, "globalStorage")
    os.makedirs(gs)
    conn = sqlite3.connect(os.path.join(gs, "state.vscdb"))
    conn.execute("CREATE TABLE cursorDiskKV (key TEXT PRIMARY KEY, value BLOB)")
    conn.execute("CREATE TABLE ItemTable (key TEXT PRIMARY KEY, value BLOB)")
    comp = {"composerId": cid, "name": "Login fix", "createdAt": 1764900000000, "lastUpdatedAt": 1764900060000,
            "contextTokensUsed": 21000, "contextTokenLimit": 200000,
            "modelConfig": {"modelName": "claude-x"},
            "fullConversationHeadersOnly": [{"bubbleId": "b1", "type": 1}, {"bubbleId": "b2", "type": 2}],
            "trackedGitRepos": [{"repoPath": workspace}]}
    bubbles = {"b1": {"type": 1, "text": prompt, "createdAt": "2025-12-05T02:00:00.000Z"},
               "b2": {"type": 2, "text": "", "createdAt": "2025-12-05T02:00:05.000Z",
                      "toolFormerData": {"name": "read_file", "params": '{"path": "src/login.py"}',
                                         "result": "def login(): ...", "status": "completed"}}}
    conn.execute("INSERT INTO cursorDiskKV VALUES (?, ?)", ("composerData:" + cid, json.dumps(comp)))
    for bid, b in bubbles.items():
        conn.execute("INSERT INTO cursorDiskKV VALUES (?, ?)", ("bubbleId:%s:%s" % (cid, bid), json.dumps(b)))
    conn.commit()
    conn.close()
    ws = os.path.join(user_dir, "workspaceStorage", "abc123")
    os.makedirs(ws)
    with open(os.path.join(ws, "workspace.json"), "w", encoding="utf-8") as fh:
        json.dump({"folder": "file://" + workspace}, fh)


class ImportedStoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "home")
        env = {"HOME": self.home, "AGENT_SPEC_CURSOR_USER_DIR": os.path.join(self.tmp, "no-local-store"),
               "XDG_CONFIG_HOME": os.path.join(self.tmp, "xdg"), "XDG_CACHE_HOME": os.path.join(self.tmp, "cache")}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ["AGENT_SPEC_CURSOR_IMPORTS"] = os.path.join(self.home, ".cursor", "imported")
        # No local store on this "machine" (the WSL glob is skipped by forcing a non-WSL probe).
        wsl = mock.patch.object(cursor_sessions, "_is_wsl", return_value=False)
        wsl.start()
        self.addCleanup(wsl.stop)
        make_store(os.path.join(self.home, ".cursor", "imported", "mac", "User"))
        self.project = os.path.join(self.tmp, "proj")
        os.makedirs(os.path.join(self.project, ".agent-spec"))

    def test_imported_store_is_listed(self):
        dirs = cursor_sessions.store_dirs()
        self.assertEqual([n for n, _ in dirs], ["mac"])

    def test_conversations_carry_full_bubbles_and_store_name(self):
        (conv,) = cursor_sessions.store_conversations()
        self.assertEqual((conv["composer_id"], conv["store"], conv["workspace"]), (CID, "mac", MAC_WS))
        self.assertEqual(conv["model"], "claude-x")
        prompt, tool = conv["bubbles"]
        self.assertEqual(prompt["text"], "fix the login bug")
        self.assertEqual(tool["tool"]["name"], "read_file")
        self.assertGreater(tool["tool"]["result_bytes"], 0)  # tool results: absent from agent-transcripts

    def test_detail_and_context_come_from_import(self):
        self.assertEqual(cursor_sessions.context_usage()["by_id"][CID]["used"], 21000)
        self.assertIsNotNone(cursor_sessions.composer_context_data(CID))

    def test_project_keeps_imported_chat_by_folder_name_unless_excluded(self):
        convs = cursor_sessions.store_conversations()
        self.assertEqual([c["composer_id"] for c in ingest.store_for_project(convs, self.project)], [CID])
        ingest.write_aliases(self.project, [], [ingest.project_slug(MAC_WS)])
        self.assertEqual(ingest.store_for_project(convs, self.project), [])

    def test_current_cursor_layout_without_headers(self):
        """Current Cursor: no fullConversationHeadersOnly; pieces keyed `<prompt>/s:N`, `/t:N`."""
        user = os.path.join(self.tmp, "new-layout")
        cid = "22222222-2222-3333-4444-555555555555"
        make_store(user, cid=cid)
        db = sqlite3.connect(os.path.join(user, "globalStorage", "state.vscdb"))
        comp = json.loads(db.execute("SELECT value FROM cursorDiskKV WHERE key = ?", ("composerData:" + cid,)).fetchone()[0])
        comp["fullConversationHeadersOnly"] = []
        comp["workspaceIdentifier"] = {"id": "w1", "uri": {"fsPath": MAC_WS}}
        comp.pop("trackedGitRepos")
        db.execute("DELETE FROM cursorDiskKV WHERE key LIKE 'bubbleId:%'")
        db.execute("UPDATE cursorDiskKV SET value = ? WHERE key = ?", (json.dumps(comp), "composerData:" + cid))
        rows = {"p1": {"type": 1, "text": "first ask", "createdAt": "2025-12-05T02:00:00.000Z"},
                "p1/t:0": {"type": 2, "startedAtMs": 1764900002000,
                           "toolFormerData": {"name": "read_file_v2", "params": "{}", "result": "abc"}},
                "p1/s:0": {"type": 2, "text": "reading", "startedAtMs": 1764900001000},
                "p2": {"type": 1, "text": "second ask", "createdAt": "2025-12-05T03:00:00.000Z"},
                "p2/s:0": {"type": 2, "text": "done", "startedAtMs": 1764903601000}}
        for key, val in rows.items():
            db.execute("INSERT INTO cursorDiskKV VALUES (?, ?)", ("bubbleId:%s:%s" % (cid, key), json.dumps(val)))
        db.commit()
        db.close()
        os.environ["AGENT_SPEC_CURSOR_USER_DIR"] = user
        conv = [c for c in cursor_sessions.store_conversations() if c["composer_id"] == cid][0]
        self.assertEqual(conv["workspace"], MAC_WS)  # from workspaceIdentifier
        order = [b["text"] or (b["tool"] or {}).get("name") for b in conv["bubbles"]]
        self.assertEqual(order, ["first ask", "reading", "read_file_v2", "second ask", "done"])

    def test_unrelated_workspace_needs_an_explicit_add(self):
        other = os.path.join(self.tmp, "other-store")
        make_store(other, cid="99999999-2222-3333-4444-555555555555", workspace="/Users/someone/dev/unrelated")
        os.environ["AGENT_SPEC_CURSOR_USER_DIR"] = other
        convs = cursor_sessions.store_conversations()
        self.assertEqual([c["composer_id"] for c in ingest.store_for_project(convs, self.project)], [CID])
        ingest.write_aliases(self.project, ["Users-someone-dev-unrelated"], [])
        self.assertEqual(len(ingest.store_for_project(convs, self.project)), 2)

    def test_local_store_wins_on_duplicate_ids(self):
        local = os.path.join(self.tmp, "local-store")
        make_store(local, prompt="local copy")
        os.environ["AGENT_SPEC_CURSOR_USER_DIR"] = local
        convs = cursor_sessions.store_conversations()
        self.assertEqual([(c["store"], c["bubbles"][0]["text"]) for c in convs], [("local", "local copy")])


if __name__ == "__main__":
    unittest.main()
