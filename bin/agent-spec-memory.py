#!/usr/bin/env python3
"""agent-spec project memory.

A session snapshot is a narrative: good for a human catching up, useless for an agent
that needs one fact. This is the other half — one fact per file, typed, dated, sourced,
and small enough that the whole set can be put in front of a session without reading it.

  add     record one fact
  promote record the bullets of the newest snapshot section as facts (no shell quoting)
  handoff insert a section written to .agent-spec/HANDOFF.md into the snapshot, promote, rotate
  list    what is remembered
  search  find a fact by keyword
  show    one fact in full
  lint    flag duplicate keys, opposing constraints, expired facts, dangling/cyclic supersedes
  index   write memory/INDEX.md — one line per active fact; the only memory file audited for size
  digest  the bounded block the SessionStart hook prints
  forget  retire one fact by id (moved to memory/forgotten/)
  prune   drop stale facts
  rotate  archive old snapshot sections so SESSION-SNAPSHOT.md stays readable
  merge-team <dir>  import shared team facts into .agent-spec/team-facts/ (read-only namespace)

Bounded on purpose. Memory that grows without limit is the problem it was meant to fix:
past a point every session pays for facts nobody reads. `digest` enforces a byte cap,
and `list` says when the store is over its fact cap so someone prunes it deliberately
rather than discovering it as a truncation.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # aspec_memory/ sits beside this file

from aspec_memory.cli import main  # noqa: E402

if __name__ == "__main__":
    main()
