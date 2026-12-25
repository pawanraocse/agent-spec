#!/usr/bin/env python3
"""Tests for agent-spec-memory.py: lint (T-001) and the one-line index (T-002).

Run: python3 tests/test_memory.py
Each test builds a throwaway project; the tool resolves paths from cwd.
"""
import os
import re
import subprocess
import sys
import tempfile
import time

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MEMORY = os.path.join(REPO_DIR, "bin", "agent-spec-memory.py")
TOKENS = os.path.join(REPO_DIR, "bin", "agent-spec-tokens.py")


def run(cwd, *args):
    return subprocess.run([sys.executable, MEMORY, *args], cwd=cwd,
                          capture_output=True, text=True)


def write_fact(cwd, fid, ftype, subject, body, created="2026-10-01", extra=""):
    d = os.path.join(cwd, ".agent-spec", "memory", "facts")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, fid + ".md"), "w", encoding="utf-8") as fh:
        fh.write("---\nid: %s\ntype: %s\nsubject: %s\ncreated: %s\nsource: test\n%s---\n%s\n"
                 % (fid, ftype, subject, created, extra, body))


def test_lint_clean():
    with tempfile.TemporaryDirectory() as t:
        write_fact(t, "a", "decision", "database", "We use PostgreSQL 16 for orders storage.")
        write_fact(t, "b", "gotcha", "build", "Gradle daemon must be stopped before the integration run.")
        res = run(t, "lint")
        assert res.returncode == 0, res.stdout + res.stderr
        assert "clean" in res.stdout


def test_lint_duplicate_key():
    with tempfile.TemporaryDirectory() as t:
        write_fact(t, "a", "constraint", "JSON library", "Use Jackson for all serialization.")
        write_fact(t, "b", "constraint", "json-library", "Serialization goes through the ObjectMapper bean.")
        res = run(t, "lint")
        assert res.returncode == 1, res.stdout
        assert "DUP-KEY" in res.stdout and "a" in res.stdout and "b" in res.stdout


def test_lint_duplicate_body():
    with tempfile.TemporaryDirectory() as t:
        write_fact(t, "a", "decision", "retries", "Outbound HTTP calls retry three times with backoff.")
        write_fact(t, "b", "gotcha", "http", "Outbound HTTP calls retry three times with backoff!")
        res = run(t, "lint")
        assert res.returncode == 1, res.stdout
        assert "DUP-BODY" in res.stdout


def test_lint_conflict():
    with tempfile.TemporaryDirectory() as t:
        write_fact(t, "a", "constraint", "dates", "Always use java.time for date handling.")
        write_fact(t, "b", "constraint", "legacy dates", "Never use java.time for date handling in the batch module.")
        res = run(t, "lint")
        assert res.returncode == 1, res.stdout
        assert "CONFLICT" in res.stdout


def test_lint_no_false_conflict_on_different_topics():
    with tempfile.TemporaryDirectory() as t:
        write_fact(t, "a", "constraint", "json", "Always use Jackson for serialization.")
        write_fact(t, "b", "constraint", "logging", "Never log request bodies at INFO level.")
        res = run(t, "lint")
        assert res.returncode == 0, res.stdout


def test_add_warns_on_near_duplicate():
    with tempfile.TemporaryDirectory() as t:
        os.makedirs(os.path.join(t, ".agent-spec", "memory", "facts"))
        r1 = run(t, "add", "--type", "constraint", "--subject", "dates",
                 "Always use java.time for date handling.")
        assert r1.returncode == 0, r1.stderr
        r2 = run(t, "add", "--type", "constraint", "--subject", "dates",
                 "Never use java.time for date handling in batch.")
        assert r2.returncode == 0, r2.stderr
        assert "CONFLICT" in r2.stdout or "DUP" in r2.stdout, r2.stdout


def test_add_records_addresses_for_learning_view():
    with tempfile.TemporaryDirectory() as t:
        os.makedirs(os.path.join(t, ".agent-spec", "memory", "facts"))
        r = run(t, "add", "--type", "constraint", "--subject", "input discipline",
                "--addresses", "whole_file_read, No-Graph-Query", "Query the graph before reading a large file.")
        assert r.returncode == 0, r.stderr
        facts = os.listdir(os.path.join(t, ".agent-spec", "memory", "facts"))
        body = open(os.path.join(t, ".agent-spec", "memory", "facts", facts[0])).read()
        assert "addresses: whole_file_read, no_graph_query\n" in body, body


def test_index_one_line_per_fact_and_check():
    with tempfile.TemporaryDirectory() as t:
        write_fact(t, "a", "decision", "database", "We use PostgreSQL 16 for orders storage.")
        write_fact(t, "b", "gotcha", "build", "x" * 400 + " tail")
        res = run(t, "index")
        assert res.returncode == 0, res.stderr
        index = os.path.join(t, ".agent-spec", "memory", "INDEX.md")
        lines = [l for l in open(index, encoding="utf-8").read().splitlines() if l.startswith("- ")]
        assert len(lines) == 2, lines
        assert all(len(l) <= 160 for l in lines), [len(l) for l in lines]
        assert run(t, "index", "--check").returncode == 0
        write_fact(t, "c", "gotcha", "ci", "Jenkins agents have no network access to npm.")
        assert run(t, "index", "--check").returncode == 1, "stale index must be detected"


def test_add_and_prune_regenerate_index():
    with tempfile.TemporaryDirectory() as t:
        os.makedirs(os.path.join(t, ".agent-spec", "memory", "facts"))
        run(t, "add", "--type", "gotcha", "--subject", "ci", "Jenkins agents have no network access to npm.")
        assert run(t, "index", "--check").returncode == 0, "add must refresh INDEX.md"
        write_fact(t, "old", "gotcha", "stale", "An outdated gotcha nobody needs anymore.", created="2020-01-01")
        run(t, "index")
        run(t, "prune", "--older-than", "30")
        assert run(t, "index", "--check").returncode == 0, "prune must refresh INDEX.md"


def test_audit_memory_counts_index_not_bodies():
    """40 facts (bodies ~600 B each = 24 KB) must pass the 8 KB audit via INDEX.md alone."""
    with tempfile.TemporaryDirectory() as t:
        os.makedirs(os.path.join(t, ".cursor", "hooks"))
        for i in range(40):
            write_fact(t, "f%02d" % i, "gotcha", "topic %d" % i, ("word%d " % i) * 80)
        archive = os.path.join(t, ".agent-spec", "memory", "snapshots")
        os.makedirs(archive)
        with open(os.path.join(archive, "old.md"), "w") as fh:
            fh.write("s" * 20000)
        run(t, "index")
        out = subprocess.run([sys.executable, TOKENS, "audit", "--scan", t],
                             capture_output=True, text=True)
        assert "memory tree" not in out.stdout + out.stderr, out.stdout + out.stderr
        index_size = os.path.getsize(os.path.join(t, ".agent-spec", "memory", "INDEX.md"))
        assert index_size < 8000, index_size


def test_audit_memory_flags_oversized_index():
    with tempfile.TemporaryDirectory() as t:
        mem = os.path.join(t, ".agent-spec", "memory")
        os.makedirs(mem)
        with open(os.path.join(mem, "INDEX.md"), "w") as fh:
            fh.write("- x\n" * 4000)
        out = subprocess.run([sys.executable, TOKENS, "audit", "--scan", t],
                             capture_output=True, text=True)
        assert "memory tree" in out.stdout + out.stderr, out.stdout + out.stderr


def _fid(out):
    return out.split("remembered:")[1].split()[0]


def _read_fact(t, fid):
    return open(os.path.join(t, ".agent-spec", "memory", "facts", fid + ".md"),
                encoding="utf-8").read()


# ---- fact schema v2 (L-005): confidence, expires, provenance, version, supersedes, status ----

def test_v2_old_format_fact_still_valid():
    with tempfile.TemporaryDirectory() as t:
        write_fact(t, "old", "gotcha", "build", "Gradle daemon must be stopped before the integration run.")
        assert run(t, "lint").returncode == 0
        listing = run(t, "list").stdout
        assert "build" in listing and "superseded" not in listing and "expired" not in listing, listing
        assert "old" in run(t, "search", "gradle").stdout
        assert "Gradle daemon" in run(t, "digest").stdout


def test_v2_add_writes_optional_fields_only_when_given():
    with tempfile.TemporaryDirectory() as t:
        r = run(t, "add", "--type", "gotcha", "--subject", "plain", "Plain facts keep the v1 frontmatter shape.")
        text = _read_fact(t, _fid(r.stdout))
        for key in ("confidence", "expires", "provenance", "version", "supersedes", "status"):
            assert key + ":" not in text, text
        r = run(t, "add", "--type", "gotcha", "--subject", "rich", "--confidence", "HIGH",
                "--expires", "2099-01-01", "--provenance", "run-42", "Rich facts carry the v2 frontmatter.")
        assert r.returncode == 0, r.stderr
        text = _read_fact(t, _fid(r.stdout))
        assert "confidence: HIGH" in text and "expires: 2099-01-01" in text and "provenance: run-42" in text, text
        assert run(t, "lint").returncode == 0


def test_v2_add_rejects_bad_values():
    with tempfile.TemporaryDirectory() as t:
        assert run(t, "add", "--type", "gotcha", "--subject", "x", "--confidence", "MAYBE",
                   "Bad confidence must be rejected loudly.").returncode != 0
        assert run(t, "add", "--type", "gotcha", "--subject", "x", "--expires", "tomorrow",
                   "Bad expiry must be rejected loudly.").returncode == 2
        assert run(t, "add", "--type", "gotcha", "--subject", "x", "--supersedes", "nope",
                   "Superseding a missing fact must be rejected.").returncode == 2
        assert not os.path.isdir(os.path.join(t, ".agent-spec", "memory", "facts")) or \
            not os.listdir(os.path.join(t, ".agent-spec", "memory", "facts"))


def test_v2_supersedes_marks_old_and_bumps_version():
    with tempfile.TemporaryDirectory() as t:
        write_fact(t, "a", "decision", "database", "We use PostgreSQL 14 for orders storage.")
        r = run(t, "add", "--type", "decision", "--subject", "database", "--supersedes", "a",
                "Orders storage moved to a managed cluster on version sixteen.")
        assert r.returncode == 0, r.stdout + r.stderr
        new = _fid(r.stdout)
        old_text = _read_fact(t, "a")
        assert "status: superseded" in old_text and old_text.count("status:") == 1, old_text
        assert old_text.endswith("We use PostgreSQL 14 for orders storage.\n"), old_text
        new_text = _read_fact(t, new)
        assert "supersedes: a" in new_text and "version: 2" in new_text, new_text
        assert run(t, "lint").returncode == 0, run(t, "lint").stdout
        listing = run(t, "list").stdout
        assert "superseded" in listing, listing
        assert "superseded" in run(t, "search", "PostgreSQL").stdout
        digest = run(t, "digest").stdout
        assert "PostgreSQL 14" not in digest and "managed cluster" in digest, digest
        # chain: superseding the new fact bumps again
        r2 = run(t, "add", "--type", "decision", "--subject", "database", "--supersedes", new,
                 "Orders storage is now sharded across two managed clusters.")
        assert "version: 3" in _read_fact(t, _fid(r2.stdout))
        assert run(t, "lint").returncode == 0


def test_v2_expired_fact_is_reported_and_non_active():
    with tempfile.TemporaryDirectory() as t:
        write_fact(t, "gone", "gotcha", "freeze", "Release freeze applies until the audit completes.",
                   extra="expires: 2020-01-01\n")
        write_fact(t, "fine", "gotcha", "future", "This hotfix workaround is valid for a long while.",
                   extra="expires: 2099-12-31\n")
        res = run(t, "lint")
        assert res.returncode == 1 and "EXPIRED" in res.stdout and "gone" in res.stdout, res.stdout
        assert "fine" not in res.stdout.replace("findings", ""), res.stdout
        digest = run(t, "digest").stdout
        assert "Release freeze" not in digest and "hotfix workaround" in digest, digest
        assert "expired" in run(t, "list").stdout


def test_v2_missing_supersedes_target_flagged():
    with tempfile.TemporaryDirectory() as t:
        write_fact(t, "b", "decision", "database", "Orders storage moved to a managed cluster.",
                   extra="supersedes: ghost\nversion: 2\n")
        res = run(t, "lint")
        assert res.returncode == 1 and "MISSING-SUPERSEDES" in res.stdout and "ghost" in res.stdout, res.stdout


def test_v2_supersede_cycle_flagged():
    with tempfile.TemporaryDirectory() as t:
        write_fact(t, "a", "decision", "alpha", "Alpha decision text about queues.", extra="supersedes: b\n")
        write_fact(t, "b", "decision", "beta", "Beta decision text about caches.", extra="supersedes: a\n")
        write_fact(t, "c", "decision", "gamma", "Gamma decision text about tracing.", extra="supersedes: c\n")
        res = run(t, "lint")
        assert res.returncode == 1 and res.stdout.count("SUPERSEDE-CYCLE") == 2, res.stdout


def test_v2_deprecated_status_excluded_from_digest():
    with tempfile.TemporaryDirectory() as t:
        write_fact(t, "d", "gotcha", "legacy", "Legacy importer quirks are documented elsewhere.",
                   extra="status: deprecated\n")
        write_fact(t, "k", "gotcha", "live", "Live importer must run nightly.")
        digest = run(t, "digest").stdout
        assert "Legacy importer" not in digest and "Live importer" in digest, digest
        assert "deprecated" in run(t, "list").stdout


def test_v2_invalid_field_values_flagged():
    with tempfile.TemporaryDirectory() as t:
        write_fact(t, "x", "gotcha", "odd", "A hand edited fact with odd metadata values.",
                   extra="confidence: SURE\nexpires: soon\nstatus: zombie\nversion: two\n")
        res = run(t, "lint")
        assert res.returncode == 1 and res.stdout.count("BAD-FIELD") == 4, res.stdout



def test_digest_ranks_facts_about_the_files_in_play_first():
    """Self-learning digest: past the byte cap, a fact about the file being changed beats a
    newer, unrelated one."""
    with tempfile.TemporaryDirectory() as t:
        subprocess.run(["git", "init", "-q", t], check=True)
        for i in range(30):
            write_fact(t, "f%02d" % i, "constraint", "unrelated rule %d" % i,
                       "Something about billing exports and invoices number %d that is long enough to fill." % i,
                       created="2026-11-%02d" % (i % 28 + 1))
        write_fact(t, "old-retrieval", "gotcha", "rank fusion weights",
                   "retrieval.py fuses BM25 and vectors; tune it with rag-eval.", created="2025-01-01")
        os.makedirs(os.path.join(t, "bin"))
        with open(os.path.join(t, "bin", "retrieval.py"), "w") as fh:
            fh.write("x = 1\n")
        subprocess.run(["git", "-C", t, "add", "-A"], check=True)
        out = run(t, "digest").stdout.splitlines()
        assert out[0].startswith("- [gotcha] rank fusion weights"), out[:2]
        env_off = dict(os.environ, AGENT_SPEC_DIGEST_RELEVANCE="0")
        off = subprocess.run([sys.executable, MEMORY, "digest"], cwd=t, capture_output=True, text=True, env=env_off)
        assert not off.stdout.startswith("- [gotcha] rank fusion weights"), "relevance can be turned off"



def test_rotate_splits_dated_headings_and_merges_index():
    """rotate must treat '## <date>' and '## Session <date>' as sections, not only
    '# Session Snapshot', and must rebuild one index rather than stack a second."""
    with tempfile.TemporaryDirectory() as t:
        spec = os.path.join(t, ".agent-spec")
        os.makedirs(spec)
        pad = "- filler line for size\n" * 150
        text = ("# Session Snapshot — 2026-10-28T13:56\n\n## Session Summary\nFirst one.\n\n" + pad
                + "\n## 2026-10-29 — second\n\n### Done\n- Second section.\n" + pad
                + "\n## Archived sections\n> Moved to `old.md`. Nothing is deleted.\n"
                + "- **2026-10-27** — earliest.\n\n"
                + "## Session 2026-10-31 — third\n\n### Done\n- Third section.\n" + pad
                + "\n## 2026-11-13 — fourth\n\n### Done\n- Fourth section.\n" + pad)
        live = os.path.join(spec, "SESSION-SNAPSHOT.md")
        with open(live, "w", encoding="utf-8") as fh:
            fh.write(text)
        out = run(t, "rotate")
        assert out.returncode == 0 and "archived 3 sections" in out.stdout, out.stdout + out.stderr
        body = open(live, encoding="utf-8").read()
        assert body.count("## Archived sections") == 1, body
        last = body.rstrip().splitlines()
        assert last[-2].startswith("- **2026-10-31 — third** — Third section. → `snapshots-through-"), last[-3:]
        assert last[-1] == "> Older sections: `.agent-spec/memory/snapshots/ARCHIVE-INDEX.md`.", last[-1]
        assert "- **2026-10-27** — earliest." in body
        assert "- **2026-10-28T13:56** — First one." in body
        assert "## 2026-11-13 — fourth" in body  # only the newest section stays live
        assert "## 2026-10-29 — second" not in body and "## Session 2026-10-31 — third" not in body
        archive = [n for n in os.listdir(os.path.join(spec, "memory", "snapshots")) if n != "ARCHIVE-INDEX.md"]
        assert len(archive) == 1, archive
        arch = open(os.path.join(spec, "memory", "snapshots", archive[0]), encoding="utf-8").read()
        assert "## 2026-10-29 — second" in arch and "First one." in arch
        assert "Third section." in arch and "Fourth section." not in arch


def test_archived_one_liners_end_at_a_word():
    """Found 2026-12-25: index bullets were cut mid-word at 110 characters ("Not pu →")."""
    with tempfile.TemporaryDirectory() as t:
        spec = os.path.join(t, ".agent-spec")
        os.makedirs(spec)
        pad = "- filler line for size\n" * 150
        summary = ("Committed everything as 02f0473 on the feature branch; main is untouched at 0e356c2 "
                   "and nothing was pushed today")
        text = ("## 2026-12-19 — first\n\n### Done\n- %s.\n%s\n## 2026-12-20 — second\n\n### Done\n- Second.\n%s"
                % (summary, pad, pad))
        live = os.path.join(spec, "SESSION-SNAPSHOT.md")
        with open(live, "w", encoding="utf-8") as fh:
            fh.write(text)
        out = run(t, "rotate")
        assert out.returncode == 0, out.stdout + out.stderr
        line = next(ln for ln in open(live, encoding="utf-8").read().splitlines()
                    if ln.startswith("- **2026-12-19 — first**"))
        shown = line.split("** — ", 1)[1].rsplit(" → ", 1)[0]
        assert shown.endswith("…") and len(shown) <= 110, shown
        prefix = shown[:-1]
        assert summary.startswith(prefix) and summary[len(prefix)] == " ", shown


def test_search_ranks_free_text_questions():
    """A question in the user's words finds the fact without its exact phrasing."""
    with tempfile.TemporaryDirectory() as t:
        write_fact(t, "bill", "gotcha", "bench billing",
                   "The bench summed running totals, so long chats cost more than they did.")
        write_fact(t, "ui", "decision", "dashboard theme", "Dark mode follows the OS setting.")
        out = run(t, "search", "why do long chats cost more").stdout
        assert "bench billing" in out and "dashboard theme" not in out, out
        assert "0 facts" in run(t, "search", "kubernetes").stdout
        # The digest says `search <words>`: the same words without quotes are the same search.
        assert run(t, "search", "why", "do", "long", "chats", "cost", "more").stdout == out


def test_search_splits_identifiers():
    """`rank_for_digest` is found by "ranked digests": search splits identifiers (snake and camel case).
    6745ebe added a second `_words` for snapshot retention that shadowed this one module-wide."""
    with tempfile.TemporaryDirectory() as t:
        write_fact(t, "r", "decision", "ranking", "rank_for_digest orders facts; useWorkingSet feeds it.")
        out = run(t, "search", "ranked digests").stdout  # no substring of the body: only split words match
        assert "ranking" in out, out
        assert "ranking" in run(t, "search", "set working").stdout


def test_search_exact_phrase_leads():
    with tempfile.TemporaryDirectory() as t:
        write_fact(t, "a", "gotcha", "cache", "Cache reads bill at 0.1x while the prefix is stable.")
        write_fact(t, "b", "gotcha", "prefix", "A stable prefix keeps cache reads cheap; edits rewrite it.")
        lines = run(t, "search", "prefix is stable").stdout.splitlines()
        assert "cache" in lines[1], lines


def test_consolidate_supersedes_several_and_cap_counts_active_only():
    with tempfile.TemporaryDirectory() as t:
        write_fact(t, "20261101-a-aaaaaa", "gotcha", "a", "Alpha detail about the bench.")
        write_fact(t, "20261101-b-bbbbbb", "gotcha", "b", "Beta detail about the bench.")
        res = run(t, "add", "--type", "gotcha", "--subject", "bench details",
                  "--supersedes", "aaaaaa,20261101-b-bbbbbb", "Alpha and beta details about the bench.")
        assert res.returncode == 0, res.stderr
        listing = run(t, "list").stdout
        assert listing.count("superseded") == 2, listing
        assert run(t, "lint").returncode == 0
        index = open(os.path.join(t, ".agent-spec", "memory", "INDEX.md")).read()
        assert "bench details" in index and "| a |" not in index, index
        assert "Alpha detail" in run(t, "search", "alpha").stdout  # superseded stays searchable
        assert run(t, "add", "--type", "gotcha", "--subject", "x", "--supersedes", "nope", "t").returncode == 2


def _snapshot(t, body):
    spec = os.path.join(t, ".agent-spec")
    os.makedirs(spec, exist_ok=True)
    with open(os.path.join(spec, "SESSION-SNAPSHOT.md"), "w", encoding="utf-8") as fh:
        fh.write(body)


def test_promote_records_snapshot_bullets_without_shell_quoting():
    """Fact text with backticks comes from the file, so no shell ever sees it."""
    with tempfile.TemporaryDirectory() as t:
        _snapshot(t, "## 2026-11-01 — old\n\n- Old fact that must not be promoted again.\n\n"
                     "## 2026-11-21 — handoff\n\n"
                     "- **Dashboard server:** stdlib `ThreadingHTTPServer` in `serve.py`, port 8765.\n"
                     "- Savings: `savings()` in `bin/aspec_platform/savings.py` prices one graph\n"
                     "  answer at 152 bytes by default.\n"
                     "\nPlain prose is not a fact.\n\n| a | b |\n|---|---|\n\n  An indented note after a table.\n\n"
                     "## Archived sections\n- **2026-10-01** — earliest.\n")
        listing = run(t, "promote")
        assert listing.returncode == 0, listing.stderr
        assert "  1. Dashboard server:" in listing.stdout and "  3." not in listing.stdout, listing.stdout
        assert not os.path.isdir(os.path.join(t, ".agent-spec", "memory", "facts"))  # listing writes nothing
        res = run(t, "promote", "--all", "--type", "gotcha")
        assert res.returncode == 0 and "remembered 2 fact(s)" in res.stdout, res.stdout + res.stderr
        facts = os.path.join(t, ".agent-spec", "memory", "facts")
        bodies = [open(os.path.join(facts, f), encoding="utf-8").read() for f in sorted(os.listdir(facts))]
        joined = "\n".join(bodies)
        assert "`ThreadingHTTPServer` in `serve.py`" in joined, joined
        assert "prices one graph answer at 152 bytes" in joined, joined  # wrapped line joined
        assert "subject: Dashboard server" in joined and "type: gotcha" in joined, joined
        assert "source: SESSION-SNAPSHOT 2026-11-21 — handoff" in joined, joined
        assert "Old fact" not in joined
        again = run(t, "promote", "--pick", "1")
        assert again.returncode == 0 and "1 already recorded" in again.stdout, again.stdout
        assert run(t, "promote", "--pick", "9").returncode == 2


SECTION = """## 2026-12-22 — handoff

### Done
- Built the exporter in `export.py`.

### Corrections
- I wrote the test with the wrong name first.
- `pkill -f serve` also kills the calling shell; stop the server by its pid.

### Decisions
- Exports stay CSV: the finance team opens them in Excel.
%s
### Open
- The import screen is not started.

### Next
- Run the full suite.

### Load next session
- `export.py`
"""


def test_promote_all_saves_what_the_agent_marked_and_nothing_else():
    """79 of 130 facts promoted from every bullet of a section had to be archived again."""
    with tempfile.TemporaryDirectory() as t:
        _snapshot(t, SECTION % """
### Remember
- gotcha: `pkill -f serve` also kills the calling shell; stop the server by its pid.
- constraint: Exports never contain the customer's e-mail address.
""")
        res = run(t, "promote", "--all")
        assert "remembered 2 fact(s)" in res.stdout and "7 other bullet(s) stay" in res.stdout, res.stdout + res.stderr
        assert "Is one of these" not in res.stdout  # the agent already judged them
        text = _fact_text(t)
        assert "type: gotcha" in text and "type: constraint" in text and "gotcha:" not in text.replace("type: gotcha", "")
        assert "stop the server by its pid" in text and "never contain the customer" in text
        assert "0 fact(s); 2 already recorded" in run(t, "promote", "--all").stdout


def test_an_empty_remember_part_saves_nothing_and_an_unlabelled_rule_outlives_a_reference():
    for line in ("none", "Nothing new this time.", "N/A", "No new facts.",
                 "<decision|gotcha|constraint|reference>: <what a later chat would get wrong; often nothing>"):
        with tempfile.TemporaryDirectory() as t:
            _snapshot(t, SECTION % ("\n### Remember\n- %s\n" % line))
            res = run(t, "promote", "--all")
            assert res.returncode == 0 and "remembered 0 fact(s)" in res.stdout, (line, res.stdout, res.stderr)
    with tempfile.TemporaryDirectory() as t:
        _snapshot(t, SECTION % "\n### Remember\n- Use yarn, never npm.\n- None of the hooks may read stdin twice.\n")
        assert "remembered 2 fact(s)" in run(t, "promote", "--all").stdout
        assert _fact_text(t).count("type: decision") == 2


def test_promote_all_without_a_remember_part_saves_decisions_and_lists_corrections():
    with tempfile.TemporaryDirectory() as t:
        _snapshot(t, SECTION % "")
        res = run(t, "promote", "--all")
        assert "remembered 1 fact(s)" in res.stdout and "  3. `pkill -f serve`" in res.stdout, res.stdout + res.stderr
        assert "type: decision" in _fact_text(t) and "finance team" in _fact_text(t)
        assert "remembered 1 fact(s)" in run(t, "promote", "--pick", "3").stdout  # any bullet can still be picked
        assert "type: gotcha" in _fact_text(t)


def test_promote_all_skips_progress_and_what_a_fact_already_says():
    with tempfile.TemporaryDirectory() as t:
        write_fact(t, "port", "gotcha", "dashboard port", "The dashboard server listens on port 8765 by default.")
        _snapshot(t, "## 2026-12-22 — h\n\n- Nothing committed yet; all 12 tests passed.\n"
                     "- Not started, needs the user: the import screen.\n"
                     "- By default the dashboard server listens on port 8765.\n"
                     "- By default the dashboard server listens on port 9000.\n")
        res = run(t, "promote", "--all")
        assert "remembered 1 fact(s)" in res.stdout and "1 already recorded" in res.stdout, res.stdout + res.stderr
        assert "9000" in _fact_text(t) and "committed" not in _fact_text(t)


def test_a_saved_fact_makes_sense_without_its_subject():
    """'it carries account names and chat text.' was saved as a whole fact, its subject cut off."""
    with tempfile.TemporaryDirectory() as t:
        _snapshot(t, "## 2026-12-22 — h\n\n- `live-results/` is never committed, not even on a branch — it carries chat text.\n"
                     "- The redactor treats `\"*_tokens\": <number>` as a secret. Redact JSON value by value.\n"
                     "- A fail-open `except` hides a missing import; assert the side effect in a test.\n")
        assert "remembered 3 fact(s)" in run(t, "promote", "--all").stdout
        bodies = [b.split("---\n")[-1] for b in _fact_text(t).split("\n---\n")]
        text = _fact_text(t)
        assert "\n`live-results/` is never committed" in text and "\nThe redactor treats" in text, bodies
        assert "\nA fail-open `except` hides" in text, text
        assert run(t, "digest").stdout.count("is never committed") == 1


def test_an_orphan_handoff_still_saves_what_it_marked():
    with tempfile.TemporaryDirectory() as t:
        os.makedirs(os.path.join(t, ".agent-spec"))
        path = os.path.join(t, ".agent-spec", "HANDOFF.md")
        for body, want in ((SECTION % "", 0), (SECTION % "\n### Remember\n- decision: Exports stay CSV for the finance team.\n", 1)):
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(body)
            os.utime(path, (time.time() - 600,) * 2)
            assert "inserted an orphan" in run(t, "hygiene").stdout
            facts = os.path.join(t, ".agent-spec", "memory", "facts")
            assert len(os.listdir(facts) if os.path.isdir(facts) else []) == want


def test_promote_needs_a_snapshot_with_bullets():
    with tempfile.TemporaryDirectory() as t:
        assert run(t, "promote", "--all").returncode == 2
        _snapshot(t, "## 2026-11-21 — empty\n\nOnly prose here.\n")
        assert run(t, "promote", "--all").returncode == 2


def test_handoff_inserts_above_the_archive_index_and_promotes():
    with tempfile.TemporaryDirectory() as t:
        _snapshot(t, "## 2026-11-20 — earlier\n\n- Earlier work.\n\n"
                     "## Archived sections\n- **2026-10-01** — earliest.\n")
        with open(os.path.join(t, ".agent-spec", "HANDOFF.md"), "w", encoding="utf-8") as fh:
            fh.write("## 2026-11-21 — handoff\n\n- Server: stdlib `ThreadingHTTPServer` in `serve.py`.\n"
                     "- Savings: one graph answer is priced at 152 bytes.\n")
        res = run(t, "handoff", "--promote", "all")
        assert res.returncode == 0 and "remembered 2 fact(s)" in res.stdout, res.stdout + res.stderr
        body = open(os.path.join(t, ".agent-spec", "SESSION-SNAPSHOT.md"), encoding="utf-8").read()
        # The handoff lands above the index, then rotate moves the older section out (one live section).
        assert body.index("## 2026-11-21 — handoff") < body.index("## Archived"), body
        assert "## 2026-11-20" not in body and "- **2026-11-20 — earlier** — Earlier work." in body, body
        assert body.count("## Archived sections") == 1 and "- **2026-10-01** — earliest." in body
        assert not os.path.exists(os.path.join(t, ".agent-spec", "HANDOFF.md"))
        assert run(t, "handoff").returncode == 2  # consumed: a second run has nothing to add


def test_handoff_dates_an_undated_section_and_creates_the_snapshot():
    with tempfile.TemporaryDirectory() as t:
        os.makedirs(os.path.join(t, ".agent-spec"))
        with open(os.path.join(t, ".agent-spec", "HANDOFF.md"), "w", encoding="utf-8") as fh:
            fh.write("# Handoff\n\n- The dashboard stores data in SQLite.\n")
        res = run(t, "handoff")
        assert res.returncode == 0, res.stderr
        body = open(os.path.join(t, ".agent-spec", "SESSION-SNAPSHOT.md"), encoding="utf-8").read()
        assert re.match(r"## \d{4}-\d{2}-\d{2} — handoff\n\n- The dashboard", body), body
        assert "# Handoff" not in body
        assert not os.path.isdir(os.path.join(t, ".agent-spec", "memory", "facts"))  # --promote defaults to none


def _fact_text(t, fid=None):
    facts = os.path.join(t, ".agent-spec", "memory", "facts")
    names = sorted(os.listdir(facts))
    if fid:
        names = [n for n in names if n.startswith(fid)]
    return "\n".join(open(os.path.join(facts, n), encoding="utf-8").read() for n in names)


def test_promote_strips_the_subject_from_the_body_and_sets_default_expiry():
    """LL-002: a 'subject: body' bullet is stored once, not as 'subject: subject: body', and a
    promoted fact ages out by type unless it is a constraint (LL-001)."""
    from datetime import datetime, timedelta
    with tempfile.TemporaryDirectory() as t:
        _snapshot(t, "## 2026-11-21 — handoff\n\n"
                     "- Graph refresh: runs detached at stop so the hook stays under its 5 s budget.\n"
                     "- Never push to main without the user's explicit instruction.\n")
        assert run(t, "promote", "--pick", "1", "--type", "gotcha").returncode == 0
        body = _fact_text(t)
        assert "subject: Graph refresh" in body, body
        assert "\nruns detached at stop" in body and "Graph refresh: runs" not in body, body
        want = (datetime.now() + timedelta(days=120)).strftime("%Y-%m-%d")
        assert "expires: %s" % want in body, body
        assert run(t, "promote", "--pick", "2", "--type", "constraint").returncode == 0
        constraint = [b for b in _fact_text(t).split("---\nid:") if "type: constraint" in b][0]
        assert "expires:" not in constraint, constraint  # constraints never age out
        assert "Never push to main" in constraint  # a sentence-final period is not a subject separator


def test_promote_expires_days_overrides_and_zero_disables():
    from datetime import datetime, timedelta
    with tempfile.TemporaryDirectory() as t:
        _snapshot(t, "## 2026-11-21 — h\n\n- Ports: the dashboard listens on 8765 by default.\n")
        assert run(t, "promote", "--all", "--expires-days", "0").returncode == 0
        assert "expires:" not in _fact_text(t)
    with tempfile.TemporaryDirectory() as t:
        _snapshot(t, "## 2026-11-21 — h\n\n- Ports: the dashboard listens on 8765 by default.\n")
        assert run(t, "promote", "--all", "--expires-days", "30").returncode == 0
        assert "expires: %s" % (datetime.now() + timedelta(days=30)).strftime("%Y-%m-%d") in _fact_text(t)


def test_archive_retired_moves_expired_deprecated_and_old_superseded():
    """LL-001: retired facts leave facts/ for memory/archived/; a fresh supersede stays for a
    7-day grace period; the index is rewritten and a supersedes link to an archived fact is not
    reported as missing."""
    with tempfile.TemporaryDirectory() as t:
        write_fact(t, "old", "decision", "store", "Orders are stored in MySQL 8 for now.",
                   extra="status: superseded\n")
        write_fact(t, "new", "decision", "store v2", "Orders are stored in PostgreSQL 16 since the migration.",
                   created="2026-10-02", extra="supersedes: old\nversion: 2\n")
        write_fact(t, "fresh-old", "gotcha", "cache", "The cache key includes the tenant id prefix.",
                   extra="status: superseded\n")
        write_fact(t, "fresh-new", "gotcha", "cache v2", "The cache key is tenant id plus request path.",
                   created="2099-01-01", extra="supersedes: fresh-old\nversion: 2\n")
        write_fact(t, "gone", "reference", "port", "The legacy admin UI listened on port 9000.",
                   extra="expires: 2020-01-01\n")
        write_fact(t, "dep", "gotcha", "flaky", "The compact test flaked on slow disks before the fix.",
                   extra="status: deprecated\n")
        write_fact(t, "keep", "constraint", "secrets", "Never read .env files or key material.")
        preview = run(t, "archive-retired", "--dry-run")
        assert preview.returncode == 0 and "would archive 3" in preview.stdout, preview.stdout
        assert os.path.isfile(os.path.join(t, ".agent-spec", "memory", "facts", "old.md"))
        res = run(t, "archive-retired")
        assert res.returncode == 0 and "archived 3" in res.stdout, res.stdout + res.stderr
        left = sorted(os.listdir(os.path.join(t, ".agent-spec", "memory", "facts")))
        assert left == ["fresh-new.md", "fresh-old.md", "keep.md", "new.md"], left
        moved = sorted(os.listdir(os.path.join(t, ".agent-spec", "memory", "archived")))
        assert moved == ["dep.md", "gone.md", "old.md"], moved
        assert run(t, "index", "--check").returncode == 0, "archive-retired must refresh INDEX.md"
        assert "MISSING-SUPERSEDES" not in run(t, "lint").stdout
        assert "no retired facts" in run(t, "archive-retired").stdout


def test_prune_archives_instead_of_deleting():
    with tempfile.TemporaryDirectory() as t:
        write_fact(t, "a", "gotcha", "old thing", "An old gotcha about a removed build step.", created="2020-01-01")
        write_fact(t, "c", "constraint", "old rule", "Never commit generated files.", created="2020-01-01")
        res = run(t, "prune")
        assert res.returncode == 0 and "archived a" in res.stdout, res.stdout
        assert os.path.isfile(os.path.join(t, ".agent-spec", "memory", "archived", "a.md"))
        assert sorted(os.listdir(os.path.join(t, ".agent-spec", "memory", "facts"))) == ["c.md"]


def _section(n, size=900):
    return ("## 2026-11-%02d — session %d\n\n### Done\n- Work item %d.\n" % (n % 28 + 1, n, n)
            + "- filler for size\n" * (size // 18))


def test_rotate_moves_the_index_out_and_stays_under_the_cap():
    """LL-003: after many rotations the live file keeps 5 index bullets and one pointer; every
    archived section stays listed in memory/snapshots/ARCHIVE-INDEX.md."""
    with tempfile.TemporaryDirectory() as t:
        spec = os.path.join(t, ".agent-spec")
        os.makedirs(spec)
        live = os.path.join(spec, "SESSION-SNAPSHOT.md")
        for n in range(24):
            with open(live, "a", encoding="utf-8") as fh:
                fh.write(_section(n, 5000) + "\n")
            assert run(t, "rotate").returncode == 0
        body = open(live, encoding="utf-8").read()
        assert len(body.encode("utf-8")) <= 12000, len(body)
        assert body.count("## Archived sections") == 1
        idx = body[body.index("## Archived sections"):]
        assert len([l for l in idx.splitlines() if l.startswith("- ")]) == 5, idx
        assert "memory/snapshots/ARCHIVE-INDEX.md" in idx and "> Moved to" not in idx, idx
        full = open(os.path.join(spec, "memory", "snapshots", "ARCHIVE-INDEX.md"), encoding="utf-8").read()
        archived = len([l for l in full.splitlines() if l.startswith("- ")])
        live_sections = body.count("\n## 2026-") + body.startswith("## 2026-")
        assert live_sections == 1, live_sections
        assert archived + 5 + live_sections == 24, (archived, live_sections)  # each section listed once
        assert "snapshots-through-" in full and "snapshots-through-" in idx  # each bullet names its file


def test_rotate_runs_when_the_index_alone_breaks_the_cap():
    with tempfile.TemporaryDirectory() as t:
        index = "\n".join("- **2026-10-%02d** — %s" % (i % 28 + 1, "old summary " * 8) for i in range(150))
        _snapshot(t, _section(1) + "\n" + _section(2) + "\n## Archived sections\n> Moved to `x.md`. Nothing is deleted.\n"
                  + index + "\n")
        res = run(t, "rotate")
        assert res.returncode == 0, res.stdout + res.stderr
        body = open(os.path.join(t, ".agent-spec", "SESSION-SNAPSHOT.md"), encoding="utf-8").read()
        assert len(body.encode("utf-8")) < 4000, len(body)
        assert "## 2026-11-03 — session 2" in body and "## 2026-11-02 — session 1" not in body
        full = open(os.path.join(t, ".agent-spec", "memory", "snapshots", "ARCHIVE-INDEX.md"), encoding="utf-8").read()
        assert len([l for l in full.splitlines() if l.startswith("- ")]) == 146  # identical lines kept
        assert "> Moved to `x.md`" in full


def _archive_file(t, stamp, sections, index=""):
    d = os.path.join(t, ".agent-spec", "memory", "snapshots")
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, "snapshots-through-%s.md" % stamp)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("# Archived session snapshots\n\n> Rotated out of SESSION-SNAPSHOT.md on x.\n\n"
                 + "".join(sections) + index)
    return path


def test_consolidate_snapshots_rolls_old_files_into_months_without_loss():
    """LL-004: interim files older than the threshold fold into snapshots-YYYY-MM.md, the newest
    ones stay, no section is lost or duplicated, and index pointers follow the move."""
    with tempfile.TemporaryDirectory() as t:
        _archive_file(t, "20260830-111808", ["## 2026-08-29 — a\n\n- A.\n\n", "## 2026-08-30 — b\n\n- B.\n\n"])
        _archive_file(t, "20260831-161620", ["## 2026-08-30 — b\n\n- B.\n\n", "## 2026-08-31 — c\n\n- C.\n\n"],
                      index="## Archived sections\n- **2026-08-01** — carried index line.\n")
        _archive_file(t, "20260912-144655", ["## 2026-09-10 — d\n\n- D.\n\n"])
        _archive_file(t, "20261206-153542", ["## 2026-12-05 — e\n\n- E.\n\n"])
        _archive_file(t, "20261206-161002", ["## 2026-12-06 — f\n\n- F.\n\n"])
        d = os.path.join(t, ".agent-spec", "memory", "snapshots")
        with open(os.path.join(d, "ARCHIVE-INDEX.md"), "w", encoding="utf-8") as fh:
            fh.write("# Snapshot archive index\n\n> Moved to `.agent-spec/memory/snapshots/"
                     "snapshots-through-20260830-111808.md`. Nothing is deleted.\n- **2026-08-29** — a\n")
        before = run(t, "snapshots").stdout
        dry = run(t, "consolidate-snapshots", "--keep-recent", "2", "--dry-run")
        assert dry.returncode == 0 and "would roll 3" in dry.stdout, dry.stdout
        assert len(os.listdir(d)) == 6
        res = run(t, "consolidate-snapshots", "--keep-recent", "2")
        assert res.returncode == 0 and "rolled 3" in res.stdout, res.stdout + res.stderr
        names = sorted(os.listdir(d))
        assert names == ["ARCHIVE-INDEX.md", "snapshots-2026-08.md", "snapshots-2026-09.md",
                         "snapshots-through-20261206-153542.md", "snapshots-through-20261206-161002.md"], names
        aug = open(os.path.join(d, "snapshots-2026-08.md"), encoding="utf-8").read()
        assert aug.count("## 2026-08-30 — b") == 1 and "- A." in aug and "- C." in aug, aug
        index = open(os.path.join(d, "ARCHIVE-INDEX.md"), encoding="utf-8").read()
        assert "snapshots-2026-08.md" in index and "snapshots-through-20260830" not in index, index
        assert "- **2026-08-01** — carried index line." in index
        after = run(t, "snapshots").stdout
        assert after.count("\n") == before.count("\n") - 1, (before, after)  # only the duplicate 'b' went
        assert "nothing to roll" in run(t, "consolidate-snapshots", "--keep-recent", "2").stdout


def test_hygiene_ignores_metrics_logs_that_are_not_regular_files():
    """test_fail_open's full-disk case points the metrics logs at /dev/full. Reading /dev/full
    yields NUL bytes forever with no newline, so `for line in fh` grew one line until the OOM
    killer stopped it (19.5 GB here; on a 16 GB CI runner it took the whole job down with exit
    143). A log that is not a regular file has nothing to read."""
    import resource
    if not os.path.exists("/dev/full"):
        return  # Linux only
    with tempfile.TemporaryDirectory() as t:
        write_fact(t, "f1", "gotcha", "subject one", "A body.")
        metrics = os.path.join(t, ".agent-spec", "metrics")
        os.makedirs(metrics, exist_ok=True)
        for name in ("events.jsonl", "injections.jsonl"):
            os.symlink("/dev/full", os.path.join(metrics, name))

        def cap():  # 1 GiB of address space: the bug fails fast instead of taking the machine
            resource.setrlimit(resource.RLIMIT_AS, (1 << 30, 1 << 30))
        res = subprocess.run([sys.executable, MEMORY, "hygiene"], cwd=t, capture_output=True,
                             text=True, timeout=60, preexec_fn=cap)
        assert res.returncode == 0, res.stderr[-2000:]


def test_hygiene_runs_both_steps_and_logs_one_row():
    import json
    with tempfile.TemporaryDirectory() as t:
        write_fact(t, "gone", "reference", "port", "The legacy admin UI listened on port 9000.",
                   extra="expires: 2020-01-01\n")
        _archive_file(t, "20260830-111808", ["## 2026-08-29 — a\n\n- A.\n\n"])
        for s in ("20261206-153542", "20261206-161002", "20261206-190740"):
            _archive_file(t, s, ["## 2026-12-05 — %s\n\n- x.\n\n" % s])
        res = run(t, "hygiene", "--log")
        assert res.returncode == 0, res.stderr
        assert "archived 1 retired fact" in res.stdout and "rolled 1" in res.stdout, res.stdout
        rows = [json.loads(l) for l in open(os.path.join(t, ".agent-spec", "metrics", "automation.jsonl"))]
        assert len(rows) == 1 and rows[0]["name"] == "memory-hygiene" and rows[0]["status"] == "ok", rows
        run(t, "hygiene", "--log")  # nothing left to do: no second row floods the run log
        assert len(open(os.path.join(t, ".agent-spec", "metrics", "automation.jsonl")).readlines()) == 1


def test_retain_snapshots_distils_old_months_and_compresses_them():
    """LL-019: a month file 30 days past its month keeps only its decisions, corrections and
    gotchas (questions, open items, narrative and bullets a fact already says drop out), stages
    the strongest for P2, points index references at LEARNINGS.md and is removed. The current
    month is untouched."""
    import json
    from datetime import datetime
    with tempfile.TemporaryDirectory() as t:
        write_fact(t, "f1", "gotcha", "rg flags", "Use rg -n --max-columns 200 for every text search here.")
        d = os.path.join(t, ".agent-spec", "memory", "snapshots")
        os.makedirs(d)
        with open(os.path.join(d, "snapshots-2026-08.md"), "w", encoding="utf-8") as fh:
            fh.write("# Archived session snapshots — 2026-08\n\n> x\n\n"
                     "## 2026-08-29 — gate work\n\n### Done\n- Built the gate runner and its tests.\n\n"
                     "### Decisions locked\n- Gates never skip: the runner refuses an out-of-order gate.\n"
                     "- Cut a release now or after the next slice?\n\n"
                     "### Decisions open\n- Whether to port the hook to PowerShell at all.\n\n"
                     "### Corrections to earlier work\n- The token count I reported was wrong; it\n"
                     "  counted cached reads at full price.\n\n"
                     "### Gotcha\n- Use rg -n --max-columns 200 for every text search here.\n\n"
                     "### Next Session: Load These Files\n- `todo-plan.md` and the gate runner file.\n")
        current = datetime.now().strftime("snapshots-%Y-%m.md")
        with open(os.path.join(d, current), "w", encoding="utf-8") as fh:
            fh.write("## %s — now\n\n### Gotcha\n- A gotcha from this month stays where it is.\n"
                     % datetime.now().strftime("%Y-%m-%d"))
        with open(os.path.join(d, "ARCHIVE-INDEX.md"), "w", encoding="utf-8") as fh:
            fh.write("# Snapshot archive index\n\n- **2026-08-29** — gate work → `snapshots-2026-08.md`\n")
        dry = run(t, "retain-snapshots", "--dry-run")
        assert "would distil snapshots-2026-08.md" in dry.stdout and current not in dry.stdout, dry.stdout
        assert os.path.exists(os.path.join(d, "snapshots-2026-08.md"))
        res = run(t, "retain-snapshots")
        assert res.returncode == 0 and "2 bullet(s) kept, 2 staged" in res.stdout, res.stdout + res.stderr
        assert sorted(os.listdir(d)) == sorted(
                ["ARCHIVE-INDEX.md", "LEARNINGS.md", "snapshots-2026-08.md.gz", current]), os.listdir(d)
        learned = open(os.path.join(d, "LEARNINGS.md"), encoding="utf-8").read()
        assert "Gates never skip" in learned and "counted cached reads at full price" in learned, learned
        for gone in ("Built the gate runner", "Cut a release", "PowerShell", "--max-columns", "todo-plan.md"):
            assert gone not in learned, (gone, learned)
        index = open(os.path.join(d, "ARCHIVE-INDEX.md"), encoding="utf-8").read()
        assert "`LEARNINGS.md`" in index and "snapshots-2026-08.md" not in index, index
        rows = [json.loads(l) for l in open(os.path.join(t, ".agent-spec", "memory", "staged-candidates.jsonl"))]
        assert [r["kind"] for r in rows] == ["archive-correction", "archive-decision"], rows
        assert all(r["status"] == "pending" for r in rows)
        assert "nothing to distil" in run(t, "retain-snapshots").stdout


def test_hygiene_salvages_an_orphan_handoff_and_leaves_a_fresh_one():
    import time
    with tempfile.TemporaryDirectory() as t:
        spec = os.path.join(t, ".agent-spec")
        os.makedirs(spec)
        handoff = os.path.join(spec, "HANDOFF.md")
        with open(handoff, "w", encoding="utf-8") as fh:
            fh.write("## 2026-12-01 — orphan\n\n- The chat ended before handoff ran.\n")
        assert run(t, "hygiene").returncode == 0
        assert os.path.exists(handoff), "a HANDOFF.md under two minutes old may belong to a live chat"
        old = time.time() - 600
        os.utime(handoff, (old, old))
        res = run(t, "hygiene")
        assert res.returncode == 0 and "inserted an orphan HANDOFF.md" in res.stdout, res.stdout + res.stderr
        assert not os.path.exists(handoff)
        assert "The chat ended before handoff ran." in open(os.path.join(spec, "SESSION-SNAPSHOT.md")).read()
        with open(handoff, "w", encoding="utf-8") as fh:
            fh.write("\n")
        os.utime(handoff, (old, old))
        assert "removed an orphan HANDOFF.md" in run(t, "hygiene").stdout
        assert not os.path.exists(handoff)


def _git_repo(t, files):
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
               GIT_COMMITTER_EMAIL="t@t")
    for rel, body in files.items():
        os.makedirs(os.path.join(t, os.path.dirname(rel)), exist_ok=True)
        with open(os.path.join(t, rel), "w", encoding="utf-8") as fh:
            fh.write(body)
    with open(os.path.join(t, ".gitignore"), "w") as fh:
        fh.write(".agent-spec/\n")
    for argv in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "init"]):
        subprocess.run(["git"] + argv, cwd=t, env=env, check=True, capture_output=True)
    # Five filler commits push the seed files out of `git log -5`, so only the edit below is in play.
    for n in range(5):
        with open(os.path.join(t, "docs", "notes.md"), "a") as fh:
            fh.write("n%d\n" % n)
        subprocess.run(["git", "commit", "-qam", "n%d" % n], cwd=t, env=env, check=True, capture_output=True)


def _links_fixture(t):
    _git_repo(t, {"hooks/cursor-event.py": "x = 1\n", "bin/aspec_platform/serve.py": "y = 1\n",
                  "bin/a/__init__.py": "", "bin/b/__init__.py": "", "docs/notes.md": "n\n"})
    write_fact(t, "f-path", "gotcha", "event spine", "The spine in `hooks/cursor-event.py` must stay fail-open.",
               created="2026-09-01", extra="addresses: failed_tool_retry\n")
    write_fact(t, "f-base", "decision", "server", "serve.py binds loopback only; see __init__.py for the package.",
               created="2026-09-02")
    write_fact(t, "f-src", "reference", "port", "The dashboard port is 8765 by default.",
               created="2026-09-03", extra="")
    p = os.path.join(t, ".agent-spec", "memory", "facts", "f-src.md")
    raw = open(p).read().replace("source: test", "source: bin/aspec_platform/serve.py:12")
    open(p, "w").write(raw)
    write_fact(t, "f-words", "decision", "cursor hooks", "Cursor hooks and event names are listed in the hooks doc.",
               created="2026-11-30", extra="")
    p = os.path.join(t, ".agent-spec", "memory", "facts", "f-words.md")
    raw = open(p, encoding="utf-8").read().replace("source: test", "source: SESSION-SNAPSHOT 2026-11-21 — night")
    open(p, "w", encoding="utf-8").write(raw)
    _snapshot(t, "## 2026-12-01 — newest\n\n- Touched `hooks/cursor-event.py` again.\n\n"
                 "## Archived sections\n- **2026-11-21 — night** — old.\n")
    d = os.path.join(t, ".agent-spec", "memory", "snapshots")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "snapshots-2026-11.md"), "w", encoding="utf-8") as fh:
        fh.write("# Archived session snapshots — 2026-11\n\n## 2026-11-21 — night\n\n"
                 "- Fixed the event spine in hooks/cursor-event.py:40 under load.\n\n"
                 "## 2026-11-20 — evening\n\n- Unrelated: docs only, `README.md` and `nope/missing.py`.\n")


def test_links_resolve_paths_sources_and_snapshot_sections():
    """LL-018: memory-to-code links are derived from the text, kept only when the path is a real
    repository file (a unique basename resolves; an ambiguous one does not)."""
    import json
    with tempfile.TemporaryDirectory() as t:
        _links_fixture(t)
        res = run(t, "links")
        assert res.returncode == 0, res.stderr
        data = json.load(open(os.path.join(t, ".agent-spec", "memory", "links.json")))
        items = {(i["kind"], i["id"]): i for i in data["items"]}
        assert items[("fact", "f-path")]["edges"] == [["mentions", "hooks/cursor-event.py"],
                                                      ["addresses", "failed_tool_retry"]], items[("fact", "f-path")]
        assert items[("fact", "f-base")]["edges"] == [["mentions", "bin/aspec_platform/serve.py"]]  # __init__.py ambiguous
        assert ["source", "bin/aspec_platform/serve.py"] in items[("fact", "f-src")]["edges"]
        assert ["derived", "2026-11-21 — night"] in items[("fact", "f-words")]["edges"]
        night = items[("section", "2026-11-21 — night")]
        assert night["where"] == ".agent-spec/memory/snapshots/snapshots-2026-11.md"
        assert night["edges"] == [["mentions", "hooks/cursor-event.py"]], night
        assert items[("section", "2026-11-20 — evening")]["edges"] == []  # README.md missing, nope/ not a file
        assert items[("section", "2026-12-01 — newest")]["where"] == ".agent-spec/SESSION-SNAPSHOT.md"


def test_digest_puts_facts_linked_to_files_in_play_first_and_names_related_sessions():
    with tempfile.TemporaryDirectory() as t:
        _links_fixture(t)
        with open(os.path.join(t, "hooks", "cursor-event.py"), "a") as fh:
            fh.write("y = 2\n")  # the file in play
        out = run(t, "digest").stdout
        lines = [l for l in out.splitlines() if l.startswith("- [")]
        # The path link beats a newer fact that only shares words with the path.
        assert lines[0].startswith("- [gotcha] event spine:"), out
        assert lines.index(next(l for l in lines if "cursor hooks" in l)) > 0
        related = [l for l in out.splitlines() if l.startswith("- related sessions")]
        assert related == ["- related sessions in .agent-spec/memory/snapshots/: 2026-11-21 — night (snapshots-2026-11.md)"], out
        assert "newest" not in related[0]  # the live section is already in the resume lines
        assert os.path.isfile(os.path.join(t, ".agent-spec", "memory", "links.json"))  # built on demand


def test_digest_without_files_in_play_names_no_related_sessions():
    with tempfile.TemporaryDirectory() as t:
        _links_fixture(t)
        out = run(t, "digest").stdout
        assert "related sessions" not in out, out


def _events(t, rows):
    import json
    d = os.path.join(t, ".agent-spec", "metrics")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "events.jsonl"), "w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row) + "\n")


def _utc(minutes_ago):
    from datetime import datetime, timedelta, timezone
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def test_handoff_stamps_its_chat_and_links_the_files_that_chat_touched():
    """LL-018 touched: the section names no file, but its chat read serve.py."""
    import json
    with tempfile.TemporaryDirectory() as t:
        _links_fixture(t)
        _events(t, [{"ts": _utc(300), "conversation_id": "old-chat", "target": "file_path=docs/notes.md"},
                    {"ts": _utc(2), "conversation_id": "chat-1", "target": "file_path=bin/aspec_platform/serve.py"},
                    {"ts": _utc(1), "conversation_id": "chat-1", "target": "command=cat nope/missing.py"}])
        with open(os.path.join(t, ".agent-spec", "HANDOFF.md"), "w") as fh:
            fh.write("## 2026-12-12 — stamped\n\n- Moved the port default.\n")
        res = run(t, "handoff")
        assert res.returncode == 0, res.stderr
        body = open(os.path.join(t, ".agent-spec", "SESSION-SNAPSHOT.md")).read()
        assert "## 2026-12-12 — stamped\n<!-- conversation: chat-1 -->\n" in body, body
        assert run(t, "links").returncode == 0
        data = json.load(open(os.path.join(t, ".agent-spec", "memory", "links.json")))
        sec = next(i for i in data["items"] if i["id"] == "2026-12-12 — stamped")
        assert sec["edges"] == [["touched", "bin/aspec_platform/serve.py"]], sec
        assert sec["title"] == "Moved the port default.", sec  # the stamp is not a summary


def test_handoff_does_not_stamp_a_stale_chat_and_honours_an_explicit_id():
    with tempfile.TemporaryDirectory() as t:
        _links_fixture(t)
        _events(t, [{"ts": _utc(60), "conversation_id": "stale", "target": "file_path=docs/notes.md"}])
        snap = os.path.join(t, ".agent-spec", "SESSION-SNAPSHOT.md")
        with open(os.path.join(t, ".agent-spec", "HANDOFF.md"), "w") as fh:
            fh.write("## 2026-12-12 — a\n\n- One.\n")
        assert run(t, "handoff").returncode == 0
        assert "conversation:" not in open(snap).read()
        with open(os.path.join(t, ".agent-spec", "HANDOFF.md"), "w") as fh:
            fh.write("## 2026-12-13 — b\n\n- Two.\n")
        assert run(t, "handoff", "--conversation", "given-id").returncode == 0
        assert "<!-- conversation: given-id -->" in open(snap).read()


def test_digest_names_an_archived_session_whose_chat_touched_the_file_in_play():
    with tempfile.TemporaryDirectory() as t:
        _links_fixture(t)
        _events(t, [{"ts": "2026-11-20T10:00:00.000Z", "conversation_id": "eve",
                     "target": "file_path=bin/aspec_platform/serve.py"}])
        arch = os.path.join(t, ".agent-spec", "memory", "snapshots", "snapshots-2026-11.md")
        raw = open(arch, encoding="utf-8").read().replace(
            "## 2026-11-20 — evening\n", "## 2026-11-20 — evening\n<!-- conversation: eve -->\n")
        open(arch, "w", encoding="utf-8").write(raw)
        with open(os.path.join(t, "bin", "aspec_platform", "serve.py"), "a") as fh:
            fh.write("z = 3\n")  # in play; no section text names it
        out = run(t, "digest").stdout
        related = [l for l in out.splitlines() if l.startswith("- related sessions")]
        assert related and "2026-11-20 — evening" in related[0], out


def test_arch_init_and_check_valid_and_conflicts():
    import json
    from datetime import datetime
    with tempfile.TemporaryDirectory() as t:
        assert run(t, "arch-check").returncode == 1
        r = run(t, "arch-init")
        assert r.returncode == 0, r.stderr
        master = os.path.join(t, ".agent-spec", "ARCHITECT-CONTEXT.md")
        assert os.path.isfile(master)
        assert os.path.isdir(os.path.join(t, ".agent-spec", "arch"))
        with open(master, "a", encoding="utf-8") as fh:
            fh.write("\n- [core](arch/core.md) — core module\n")
        # Re-running arch-init must not overwrite existing ARCHITECT-CONTEXT.md
        assert run(t, "arch-init").returncode == 0
        assert "arch/core.md" in open(master, encoding="utf-8").read()

        with open(os.path.join(t, "app.py"), "w", encoding="utf-8") as fh:
            fh.write("print('ok')\n")
        write_fact(t, "f-live", "constraint", "app rule", "Always validate inputs in app.py.")
        today = datetime.now().strftime("%Y-%m-%d")
        brief = os.path.join(t, ".agent-spec", "arch", "core.md")
        with open(brief, "w", encoding="utf-8") as fh:
            fh.write("---\ntopic: core-app\nmodules: [.]\nfiles: [app.py]\nfacts: [f-live]\n"
                     "updated: %s\n---\n# Core\n\n- Keep validation in app.py.\n" % today)
        chk = run(t, "arch-check", "--json")
        assert chk.returncode == 0, chk.stdout + chk.stderr
        data = json.loads(chk.stdout)
        assert data["ok"] is True and len(data["briefs"]) == 1

        # Facts win on conflict: forgetting the cited fact flags stale + error
        assert run(t, "forget", "f-live").returncode == 0
        chk2 = run(t, "arch-check", "--json")
        assert chk2.returncode == 1
        d2 = json.loads(chk2.stdout)
        assert d2["ok"] is False
        assert "f-live" in d2["briefs"][0]["retired_facts"]
        assert d2["briefs"][0]["stale"] is True

        # Orphan + oversized brief detection
        orphan = os.path.join(t, ".agent-spec", "arch", "orphan.md")
        with open(orphan, "w", encoding="utf-8") as fh:
            fh.write("---\ntopic: orphan\nfiles: [missing.py]\nupdated: %s\n---\n%s\n"
                     % (today, "x" * 3200))
        chk3 = run(t, "arch-check", "--json")
        assert chk3.returncode == 1
        d3 = json.loads(chk3.stdout)
        ob = next(b for b in d3["briefs"] if b["slug"] == "orphan")
        assert ob["over_cap"] is True and ob["linked_in_master"] is False
        assert "missing.py" in ob["missing_files"]

        # Dangling master link detection
        with open(master, "a", encoding="utf-8") as fh:
            fh.write("\n- [gone](arch/gone.md) — deleted brief\n")
        chk4 = run(t, "arch-check", "--json")
        assert chk4.returncode == 1
        d4 = json.loads(chk4.stdout)
        assert "gone" in d4["missing_master_links"], d4


def test_health_json_reports_staged_proposals_handoff_and_rule_ready():
    import json
    import time
    with tempfile.TemporaryDirectory() as t:
        run(t, "arch-init")
        write_fact(t, "f-ready", "constraint", "single quotes",
                   "Always single-quote text arguments passed to agent-spec-memory.py add.",
                   extra="addresses: shell_quoting\n")
        write_fact(t, "f-new", "gotcha", "one hit",
                   "Only observed once so not ready for rule graduation yet.")
        # 3 measured hits in fact-stats.json for f-ready, 1 for f-new
        stats_path = os.path.join(t, ".agent-spec", "memory", "fact-stats.json")
        with open(stats_path, "w", encoding="utf-8") as fh:
            json.dump({"facts": {
                "f-ready": {"hits": ["c1", "c2", "c3"], "injected": ["c1", "c2", "c3"]},
                "f-new": {"hits": ["c1"], "injected": ["c1"]},
            }}, fh)
        # Staged: 1 correction (actionable) + 1 friction count=1 (waiting_repeat)
        staged = os.path.join(t, ".agent-spec", "memory", "staged-candidates.jsonl")
        with open(staged, "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"status": "pending", "candidate": "Use --json in scripts", "session_id": "s1"}) + "\n")
            fh.write(json.dumps({"status": "pending", "key": "missing:foo.py", "count": 1,
                                 "candidate": "foo.py missing", "session_id": "s2"}) + "\n")
        # Pending HANDOFF.md older than HANDOFF_SALVAGE_S (120s)
        handoff = os.path.join(t, ".agent-spec", "HANDOFF.md")
        with open(handoff, "w", encoding="utf-8") as fh:
            fh.write("## 2026-12-14 — test\n\n- Something happened.\n")
        old = time.time() - 300
        os.utime(handoff, (old, old))
        # All 4 proposal queues
        for sub, name in (("memory/proposed", "p1.json"), ("memory/proposed-retire", "r1.json"),
                          ("memory/proposed-rules", "ru1.json"), ("skill-proposals", "s1.md")):
            d = os.path.join(t, ".agent-spec", sub)
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, name), "w", encoding="utf-8") as fh:
                fh.write("{}" if name.endswith(".json") else "# wf\n")

        # Rolled snapshot-through file is counted alongside month archives
        snap_dir = os.path.join(t, ".agent-spec", "memory", "snapshots")
        os.makedirs(snap_dir, exist_ok=True)
        with open(os.path.join(snap_dir, "snapshots-through-20261214-120000.md"), "w", encoding="utf-8") as fh:
            fh.write("## 2026-12-10 — old\n\n- done.\n")
        res = run(t, "health", "--json")
        assert res.returncode == 0, res.stderr
        h = json.loads(res.stdout)
        assert h["snapshots"]["archive_snapshot_files"] == 1, h["snapshots"]
        assert h["facts"]["active"] == 2
        assert h["handoff"]["exists"] is True and h["handoff"]["salvageable"] is True
        assert h["staged"] == {"actionable": 1, "waiting_repeat": 1, "total_pending": 2}, h["staged"]
        assert h["proposals"] == {"fact": 1, "retire": 1, "rule": 1, "skill": 1}, h["proposals"]
        ready_ids = [r["id"] for r in h["rule_ready"]]
        assert ready_ids == ["f-ready"], h["rule_ready"]


def test_links_records_arch_briefs_and_keeps_digest_clean():
    import json
    with tempfile.TemporaryDirectory() as t:
        _links_fixture(t)
        os.makedirs(os.path.join(t, ".agent-spec", "arch"), exist_ok=True)
        with open(os.path.join(t, ".agent-spec", "arch", "serve.md"), "w", encoding="utf-8") as fh:
            fh.write("---\ntopic: platform-serve\nmodules: [bin/aspec_platform]\n"
                     "files: [bin/aspec_platform/serve.py]\nupdated: 2026-12-14\n---\n# Serve\n")
        assert run(t, "links").returncode == 0
        data = json.load(open(os.path.join(t, ".agent-spec", "memory", "links.json")))
        arch_items = [i for i in data["items"] if i.get("kind") == "arch"]
        assert len(arch_items) == 1
        assert ["mentions", "bin/aspec_platform/serve.py"] in arch_items[0]["edges"]
        assert run(t, "digest").returncode == 0


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for fn in tests:
        fn()
        print("  ok", fn.__name__)
    print("%d memory tests passed" % len(tests))
