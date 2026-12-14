"""H-065: the reply-time phantom check's rows reach the reply's span and Coach's 14-day report."""

import json
import os
import shutil
import sys
import tempfile
import time
import unittest

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, TESTS_DIR)
import _api_support  # noqa: E402,F401 - puts bin/ on sys.path
from aspec_platform import traces  # noqa: E402
from test_traces import hook_rows  # noqa: E402


class ReplyPhantomsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.metrics = os.path.join(self.tmp, ".agent-spec", "metrics")
        os.makedirs(self.metrics)
        traces._CACHE.clear()
        traces._PHANTOMS.clear()
        t0 = int(time.time() * 1000) - 86400000  # yesterday: inside the 14 days
        rows = hook_rows(t0=t0) + hook_rows(conv="conv-old", gen="gen-old", t0=t0 - 20 * 86400000)
        for r in rows[len(rows) // 2:]:
            r["id"] = "old-" + r["id"]
        self.write("events.jsonl", rows)

    def write(self, name, rows, mode="w"):
        with open(os.path.join(self.metrics, name), mode) as fh:
            fh.writelines(json.dumps(r) + "\n" for r in rows)

    def response(self):
        _, spans = traces.hook_traces(self.tmp)
        return next(s for s in spans if s["kind"] == "response" and s["span_id"] == "e8")

    def test_a_late_check_row_still_reaches_the_reply_span(self):
        self.assertNotIn("phantoms", self.response()["attributes"], "no check row yet")
        self.write("phantoms.jsonl", [{"event_id": "e8", "names": 3, "phantoms": ["session_cache.py"]}])
        a = self.response()["attributes"]
        self.assertEqual((a["phantoms"], a["phantom_names"]), (["session_cache.py"], 3))

    def test_coach_report_groups_by_chat_inside_14_days(self):
        self.write("phantoms.jsonl", [{"event_id": "e8", "names": 3, "phantoms": ["session_cache.py", "LoginGuard"]},
                                      {"event_id": "old-e8", "names": 1, "phantoms": ["too_old"]}])
        rep = traces.phantom_report(self.tmp)
        self.assertEqual(rep["replies_checked"], 1, "the 20-day-old reply is outside the window")
        self.assertEqual(len(rep["chats"]), 1)
        chat = rep["chats"][0]
        self.assertEqual((chat["session_id"], chat["phantoms"], chat["requests"]), ("conv-1", 2, ["gen-1"]))
        self.assertEqual(chat["names"], [{"name": "LoginGuard", "count": 1}, {"name": "session_cache.py", "count": 1}])

    def test_clean_replies_count_as_checked_but_list_no_chat(self):
        self.write("phantoms.jsonl", [{"event_id": "e8", "names": 2, "phantoms": []}])
        rep = traces.phantom_report(self.tmp)
        self.assertEqual((rep["replies_checked"], rep["chats"]), (1, []))


class HookOnlyChatTest(ReplyPhantomsTest):
    """H-076: a chat recorded only by hooks still opens, so a ledger drill never lands on a 404."""

    def test_a_hook_only_chat_has_a_story(self):
        from aspec_platform import views
        d = views.session_from_traces(self.tmp, None, "conv-1")
        self.assertEqual((d["source"], d["turns"], d["story"][0]["request_id"]), ("hook", 1, "gen-1"))
        self.assertIsNone(views.session_from_traces(self.tmp, None, "nope"))


if __name__ == "__main__":
    unittest.main()
