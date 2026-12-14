#!/usr/bin/env python3
"""Per-chat raw-code savings (skill_savings.py): mode timeline, levers, the re-send multiplier,
the like-for-like comparison gate, and the API fields that carry them."""
import json
import os
import shutil
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "bin"))

from aspec_platform import skill_savings, traces, views  # noqa: E402


def ev(n, event, conv, gen, **kw):
    return dict(id="e%d" % n, ts="2026-11-15T10:00:%02d.000Z" % n, event=event, conversation_id=conv,
                generation_id=gen, model="claude", cursor_version="3.30.14", **kw)


class SkillSavingsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.project = os.path.join(self.tmp, "proj")
        os.makedirs(os.path.join(self.project, ".agent-spec", "metrics"))
        os.makedirs(os.path.join(self.project, "src"))
        with open(os.path.join(self.project, "src", "big.py"), "w") as fh:
            fh.write("x" * 4000)                       # 4,000 B file
        rows = [
            # request 1: raw-code-full on; a ranged read of 400 of 4,000 B, then a 40-char edit
            ev(1, "beforeSubmitPrompt", "c1", "g1", prompt="/agent-spec-raw-code-full fix big"),
            ev(2, "postToolUse", "c1", "g1", tool_name="Read", target="src/big.py", ranged=True, read_chars=400, status="ok"),
            ev(3, "afterFileEdit", "c1", "g1", file_path=os.path.join(self.project, "src", "big.py"), edit_count=1,
               chars_added=20, chars_removed=20),
            ev(4, "stop", "c1", "g1", status="completed"),
            # request 2, same chat: two plain tool calls (later model calls), then verbose turns the mode off
            ev(5, "beforeSubmitPrompt", "c1", "g2", prompt="next step"),
            ev(6, "postToolUse", "c1", "g2", tool_name="Grep", target="pattern=x", status="ok"),
            ev(7, "postToolUse", "c1", "g2", tool_name="Grep", target="pattern=y", status="ok"),
            ev(8, "stop", "c1", "g2", status="completed"),
            ev(9, "beforeSubmitPrompt", "c1", "g3", prompt="/agent-spec-verbose"),
            ev(10, "stop", "c1", "g3", status="completed"),
        ]
        with open(os.path.join(self.project, ".agent-spec", "metrics", "events.jsonl"), "w") as fh:
            fh.writelines(json.dumps(r) + "\n" for r in rows)
        self.traces, self.spans = traces.all_traces(self.project, None)

    def session(self):
        by = {}
        for s in self.spans:
            by.setdefault(s["trace_id"], []).append(s)
        return skill_savings.for_session(self.project, None, [t for t in self.traces if t["session_id"] == "c1"], by)

    def test_levers_and_mode(self):
        s = self.session()
        self.assertEqual(s["by_lever"]["ranged_reads"], 900)        # (4000 - 400) / 4
        self.assertEqual(s["by_lever"]["writes"], 990)              # (4000 - 40) / 4
        self.assertEqual(s["kept_out"], 1890)
        self.assertEqual([r["raw_code"] for r in s["requests"]], [True, True, True])   # stays on across /agent-spec-verbose
        self.assertEqual(s["raw_code"]["since_request"], 1)
        self.assertEqual(s["raw_code"]["requests_on"], 3)

    def test_skill_cost_is_netted_out(self):
        s = self.session()
        cost = skill_savings.skill_bytes("agent-spec-raw-code-full") // 4
        self.assertGreater(cost, 0)
        self.assertEqual(s["skill_cost"]["tokens"], cost)            # invoked once, in request 1
        # loaded before request 1's own tool call, so re-sent on it and on the 4 later calls
        self.assertEqual(s["skill_cost"]["resend"], cost * 5)
        self.assertEqual(s["net_kept_out"], 1890 - cost)
        self.assertEqual(s["net_resend_avoided"], 900 * 5 + 990 * 4 - cost * 5)

    def test_resend_multiplier_counts_later_calls(self):
        s = self.session()
        # after request 1: 2 tool calls in request 2 + 2 later requests = 4 later model calls
        self.assertEqual(s["requests"][0]["later_calls"], 4)
        # the ranged read is followed by the edit in its own request (one more call); the edit is last
        self.assertEqual(s["resend_avoided"], 900 * 5 + 990 * 4)

    def test_subagent_calls_do_not_resend_the_skill_and_kept_bytes_count_later_main_calls(self):
        rows = [
            ev(11, "beforeSubmitPrompt", "c2", "h1", prompt="/agent-spec-raw-code-full sweep"),
            ev(12, "subagentStart", "c2", "h1", subagent_id="sub1", subagent_type="agent-spec-search", task="find x",
               subagent_model="fast"),
            ev(13, "postToolUse", "sub1", "h1", tool_name="Read", target="src/big.py", ranged=True, read_chars=2000, status="ok"),
            ev(14, "postToolUse", "sub1", "h1", tool_name="Grep", target="pattern=x", status="ok"),
            ev(15, "subagentStop", "c2", "h1", subagent_type="agent-spec-search", task="find x", status="completed"),
            ev(16, "postToolUse", "c2", "h1", tool_name="Grep", target="pattern=y", status="ok"),
            ev(17, "postToolUse", "c2", "h1", tool_name="Grep", target="pattern=z", status="ok"),
            ev(18, "stop", "c2", "h1", status="completed"),
        ]
        with open(os.path.join(self.project, ".agent-spec", "metrics", "events.jsonl"), "a") as fh:
            fh.writelines(json.dumps(r) + "\n" for r in rows)
        tr, sp = traces.all_traces(self.project, None)
        by = {}
        for x in sp:
            by.setdefault(x["trace_id"], []).append(x)
        s = skill_savings.for_session(self.project, None, [t for t in tr if t["session_id"] == "c2"], by)
        cost = s["skill_cost"]["tokens"]
        self.assertEqual(s["requests"][0]["tools"], 2)                 # the two main Greps, not the subagent's
        self.assertEqual(s["skill_cost"]["resend"], cost * 2)
        self.assertEqual(s["by_lever"]["subagents"], 500)               # 2,000 chars read inside the subagent
        self.assertEqual(s["resend_avoided"], 500 * 2)                  # re-sent on the 2 main calls after it
        # H-070: the ledger's subagent row says which model the subagent ran on, from its span
        self.assertEqual(s["by_source"]["subagent:agent-spec-search"]["models"], ["fast"])
        led = skill_savings.ledger(self.project, None, tr, sp)
        row = next(r for r in led["sources"] if r["id"] == "subagent:agent-spec-search")
        self.assertEqual((row["kind"], row["models"]), ("subagent", ["fast"]))

    def test_payback_leaves_out_chats_without_tool_sizes(self):
        hook = [t for t in self.traces if t["session_id"] == "c1"]
        store = [dict(t, session_id="cs1", trace_id="cs:" + t["trace_id"], source="cursor_store") for t in hook]
        o = skill_savings.overview(self.project, None, hook + store, self.spans)
        self.assertEqual(o["skill_chats"]["chats"], 1)
        self.assertEqual(o["skill_chats"]["unmeasured"], 1)

    def test_overview_leaves_out_cli_probes_and_demo_seeds(self):
        base = skill_savings.overview(self.project, None, self.traces, self.spans)
        extra = [dict(t, session_id="probe-" + t["session_id"], origin="cli") for t in self.traces] + \
                [dict(t, session_id="seed-" + t["session_id"], status="demo_seed") for t in self.traces]
        o = skill_savings.overview(self.project, None, self.traces + extra, self.spans)
        self.assertEqual((o["chats"], o["kept_out"]), (base["chats"], base["kept_out"]))

    def test_overview_gates_the_ratio_on_sample_size(self):
        o = skill_savings.overview(self.project, None, self.traces, self.spans)
        self.assertEqual(o["kept_out"], 1890)
        self.assertEqual(o["chats_with_raw_code"], 1)
        self.assertIsNone(o["compare"]["lift"])                     # 2 vs 0 comparable requests: no ratio
        self.assertEqual(o["top"][0]["session_id"], "c1")

    def test_session_attributes_savings_to_sources_and_steering_skills(self):
        s = self.session()
        self.assertEqual(s["by_source"]["ranged_reads"]["kept_out"], 900)
        self.assertEqual(s["by_source"]["targeted_edits"]["kept_out"], 990)
        rc = s["by_skill"]["agent-spec-raw-code-full"]
        self.assertEqual(rc["kept_out"], 1890)                      # both savings were in raw-code mode
        self.assertEqual(rc["requests"], 3)                         # stays on across /agent-spec-verbose (prose normal, orchestration on)
        self.assertEqual(rc["net_resend_avoided"], rc["resend_avoided"] - rc["cost_resend"])

    def test_ledger_total_matches_the_overview_and_drills_down_to_chats(self):
        led = skill_savings.ledger(self.project, None, self.traces, self.spans)
        ov = skill_savings.overview(self.project, None, self.traces, self.spans)
        self.assertEqual((led["kept_out"], led["resend_avoided"]), (ov["kept_out"], ov["resend_avoided"]))
        ids = [r["id"] for r in led["sources"]]
        self.assertEqual(set(ids), {"ranged_reads", "targeted_edits"})
        self.assertEqual(led["sources"][0]["top_chats"][0]["session_id"], "c1")
        self.assertEqual(led["skills"][0]["skill"], "agent-spec-raw-code-full")
        self.assertIsNone(led["potential"])                         # no database, no whole-file read count

    def test_today_and_each_request_read_the_ledger(self):
        """H-077: Today's fewer-tokens card and each request's Impact tab are the ledger's figures."""
        from aspec_platform import impact, mission
        led = skill_savings.ledger(self.project, None, self.traces, self.spans)
        today = mission._value(self.project, None, [], self.traces, self.spans)
        self.assertEqual((today["kept_out"], today["resend_avoided"]), (led["kept_out"], led["resend_avoided"]))
        self.assertEqual(today["by_lever"], led["by_lever"])
        self.assertEqual(sum(led["by_lever"].values()), led["kept_out"])
        by = {}
        for sp in self.spans:
            by.setdefault(sp["trace_id"], []).append(sp)
        per_request = sum(impact.for_request(self.project, None, t, by.get(t["trace_id"], []))["tokens"]["avoided"]
                          for t in self.traces)
        self.assertEqual(per_request, led["kept_out"], "request Impact tabs sum to the ledger total")

    def test_api_fields(self):
        detail = views.request_detail(self.project, None, "g2")
        self.assertEqual(detail["session_savings"]["kept_out"], 1890)
        convs = views.list_conversations(self.project, None, {})
        self.assertEqual(convs["conversations"][0]["savings"]["kept_out"], 1890)
        self.assertTrue(convs["conversations"][0]["savings"]["raw_code"]["active"])


if __name__ == "__main__":
    unittest.main()
