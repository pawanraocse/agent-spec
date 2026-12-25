"""The argparse command line; bin/agent-spec-memory.py calls main().

Split from bin/agent-spec-memory.py (H-083); the command line is unchanged."""
import argparse
import sys

from .common import SUPERSEDED_GRACE_DAYS, TYPES
from .store import cmd_add, cmd_index, cmd_lint, cmd_list, cmd_propose, cmd_reshape, cmd_search, cmd_show
from .links import (
    cmd_archive_retired,
    cmd_digest,
    cmd_extend,
    cmd_forget,
    cmd_links,
    cmd_merge_team,
    cmd_prune,
    cmd_restore,
)
from .snapshots import (
    RETAIN_DAYS,
    cmd_consolidate_snapshots,
    cmd_handoff,
    cmd_hygiene,
    cmd_promote,
    cmd_retain_snapshots,
    cmd_rotate,
    cmd_snapshots,
)
from .reinforce import cmd_reinforce, cmd_rule_apply, cmd_rule_remove
from .consolidate import cmd_consolidate
from .directives import cmd_learn_directives
from .curate import cmd_arch_check, cmd_arch_init, cmd_health, cmd_onboard_done


def main():
    parser = argparse.ArgumentParser(description="agent-spec project memory")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("add", aliases=["remember"])
    p.add_argument("--type", required=True, choices=TYPES)
    p.add_argument("--subject", required=True)
    p.add_argument("--source", default=None, help="file:line, a commit, or a URL")
    p.add_argument("--confidence", default=None, help="HIGH|MEDIUM|LOW (optional)")
    p.add_argument("--expires", default=None, help="YYYY-MM-DD; non-active after this date (optional)")
    p.add_argument("--provenance", default=None, help="session/run id or file this came from (optional)")
    p.add_argument("--addresses", default=None,
                   help="comma-separated review finding categories this fact should prevent (optional)")
    p.add_argument("--supersedes", default=None,
                   help="id(s) this replaces, comma-separated to consolidate; each is kept as superseded, version bumps")
    p.add_argument("text", nargs="+")
    p.set_defaults(func=cmd_add)

    p = sub.add_parser("promote", help="record the newest snapshot section's bullets as facts; "
                       "no arguments lists them, so no fact text goes through shell quoting")
    p.add_argument("--pick", default=None, help="bullet numbers, comma-separated")
    p.add_argument("--all", action="store_true", help="the bullets under ### Remember, else those that hold a decision or lesson")
    p.add_argument("--type", default=None, choices=TYPES, help="default: from the bullet's heading, else reference")
    p.add_argument("--expires-days", type=int, default=None,
                   help="days until the facts expire; default by type (90 reference, 120 decision/gotcha, "
                        "none for constraint); 0 = never")
    p.set_defaults(func=cmd_promote)

    p = sub.add_parser("handoff", help="insert .agent-spec/HANDOFF.md into SESSION-SNAPSHOT.md above the "
                       "archive index, promote its bullets, rotate; the snapshot is never read by the agent")
    p.add_argument("file", nargs="?", default=None, help="section file (default .agent-spec/HANDOFF.md)")
    p.add_argument("--promote", default="none", help="all (what is under ### Remember, else decisions and lessons) | none | bullet numbers like 1,3")
    p.add_argument("--type", default=None, choices=TYPES, help="default: from the bullet's heading, else reference")
    p.add_argument("--expires-days", type=int, default=None, help="as for promote")
    p.add_argument("--conversation", default=None,
                   help="chat id to stamp (default: $AGENT_SPEC_CONVERSATION_ID, else the newest event's "
                        "chat if under 15 minutes old)")
    p.set_defaults(func=cmd_handoff)

    p = sub.add_parser("propose", help="queue a fact for approval in the dashboard (PI-009)")
    p.add_argument("--type", required=True, choices=TYPES)
    p.add_argument("--subject", required=True)
    p.add_argument("--source", default=None)
    p.add_argument("--addresses", default=None)
    p.add_argument("--evidence", default=None, help="why: review ids, span ids, a measurement")
    p.add_argument("text", nargs="+")
    p.set_defaults(func=cmd_propose)

    p = sub.add_parser("list")
    p.add_argument("--type", choices=TYPES)
    p.add_argument("--limit", type=int, default=40)
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("search", help="rank facts for a keyword or a free-text question")
    p.add_argument("keyword", nargs="+", help="words or a question, quoted or not")
    p.add_argument("--limit", type=int, default=8)
    p.set_defaults(func=cmd_search)

    p = sub.add_parser("show")
    p.add_argument("id")
    p.set_defaults(func=cmd_show)

    p = sub.add_parser("reshape", help="put each fact's rule (and its negation) on line 1, the rest under "
                       "**Why:**; moves text, never rewords it")
    p.add_argument("--apply", action="store_true", help="write the changes (default: dry run)")
    p.set_defaults(func=cmd_reshape)

    p = sub.add_parser("lint", help="flag duplicate keys, near-identical bodies, opposing constraints")
    p.add_argument("--format", action="store_true",
                   help="list facts outside the crux format instead (rule line, Why, How to apply)")
    p.set_defaults(func=cmd_lint)

    p = sub.add_parser("index", help="write memory/INDEX.md, one line per fact")
    p.add_argument("--check", action="store_true", help="exit 1 if INDEX.md is stale")
    p.set_defaults(func=cmd_index)

    p = sub.add_parser("merge-team", help="import shared team facts into .agent-spec/team-facts/")
    p.add_argument("source", help="directory holding fact files (or a facts/ subdirectory)")
    p.set_defaults(func=cmd_merge_team)

    sub.add_parser("digest").set_defaults(func=cmd_digest)
    sub.add_parser("snapshots").set_defaults(func=cmd_snapshots)

    p = sub.add_parser("forget", help="retire one fact by id (moved to memory/forgotten/)")
    p.add_argument("id")
    p.set_defaults(func=cmd_forget)

    p = sub.add_parser("restore", help="bring an archived, forgotten or superseded fact back")
    p.add_argument("id")
    p.set_defaults(func=cmd_restore)
    p = sub.add_parser("extend", help="set expires to today + N days (0: never expires)")
    p.add_argument("id")
    p.add_argument("--days", type=int, default=90)
    p.set_defaults(func=cmd_extend)

    p = sub.add_parser("prune", help="move non-constraint facts older than N days to memory/archived/")
    p.add_argument("--older-than", type=int, default=90, help="days")
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(func=cmd_prune)

    p = sub.add_parser("archive-retired", help="move expired, deprecated and superseded (> %d days) facts "
                       "to memory/archived/" % SUPERSEDED_GRACE_DAYS)
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(func=cmd_archive_retired)

    p = sub.add_parser("consolidate-snapshots", help="roll old snapshots-through-*.md files into one per month")
    p.add_argument("--keep-recent", type=int, default=3)
    p.add_argument("--older-than-days", type=int, default=14)
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(func=cmd_consolidate_snapshots)

    p = sub.add_parser("retain-snapshots", help="distil month archives older than --older-than-days into "
                       "LEARNINGS.md, stage the strongest bullets for P2, remove the month files")
    p.add_argument("--older-than-days", type=int, default=RETAIN_DAYS)
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--no-stage", action="store_true", help="keep the bullets in LEARNINGS.md only")
    p.set_defaults(func=cmd_retain_snapshots)

    p = sub.add_parser("rule-apply", help="apply an approved rule proposal (the dashboard's Proposals calls this)")
    p.add_argument("id")
    p.set_defaults(func=cmd_rule_apply)
    p = sub.add_parser("rule-remove", help="remove a learned rule and restore the facts it retired")
    p.add_argument("id")
    p.set_defaults(func=cmd_rule_remove)

    p = sub.add_parser("reinforce", help="count measured hits per fact; reward used facts, decay unused ones")
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(func=cmd_reinforce)

    sub.add_parser("links", help="rebuild memory/links.json: facts and snapshot sections -> repository files"
                   ).set_defaults(func=cmd_links)

    p = sub.add_parser("consolidate", help="memory consolidation (LL-006): candidates, due state, "
                       "model run, in-chat apply, undo")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--json", action="store_true", help="deterministic candidates as JSON")
    g.add_argument("--due", action="store_true", help="whether a run is due, and why")
    g.add_argument("--prompt", action="store_true", help="print the model prompt (in-chat path)")
    g.add_argument("--apply", metavar="FILE", help="validate and apply a {\"actions\": [...]} file")
    g.add_argument("--undo", metavar="FACT_ID", help="restore the facts a consolidated fact replaced")
    g.add_argument("--dismiss", action="store_true", help="reset the counters without running")
    g.add_argument("--tick", action="store_true", help="count one session, then run if due (sessionEnd)")
    g.add_argument("--run", action="store_true", help="run now if due (or with --force)")
    p.add_argument("--force", action="store_true")
    p.add_argument("--batch", type=int, default=1, help="with --prompt over the cap: which backlog batch (1-based)")
    p.add_argument("--log", action="store_true", help="append one row to metrics/automation.jsonl")
    p.add_argument("--session", default=None)
    p.set_defaults(func=cmd_consolidate)

    p = sub.add_parser("hygiene", help="sessionEnd upkeep: archive-retired + consolidate-snapshots")
    p.add_argument("--log", action="store_true", help="append one row to metrics/automation.jsonl")
    p.add_argument("--session", default=None)
    p.set_defaults(func=cmd_hygiene)

    sub.add_parser("learn-directives", help="save the standing instructions given in chat (\"from now on ...\", or the "
                   "same always/never in two chats) as facts").set_defaults(func=cmd_learn_directives)

    p = sub.add_parser("rotate")
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=cmd_rotate)

    p = sub.add_parser("health", help="memory curation health: facts, handoff, snapshots, proposals, arch briefs, rule_ready")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_health)

    sub.add_parser("arch-init", help="create .agent-spec/ARCHITECT-CONTEXT.md stub and arch/ if absent").set_defaults(func=cmd_arch_init)

    sub.add_parser("onboard-done", help="stamp the branch and commit onboarding described, and clear "
                   ".onboarding-needed").set_defaults(func=cmd_onboard_done)

    p = sub.add_parser("arch-check", help="validate ARCHITECT-CONTEXT.md and arch/*.md (size <= 3KB, links, staleness)")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_arch_check)

    args = parser.parse_args()
    sys.exit(args.func(args))
