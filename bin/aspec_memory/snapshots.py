"""SESSION-SNAPSHOT.md: promote, handoff, rotate, consolidate, retain, hygiene.

Split from bin/agent-spec-memory.py (H-083); the command line is unchanged."""
import argparse
import glob
import gzip
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta

from .common import (
    ARCHIVE,
    CONV_MARK,
    AUTO_CONSOLIDATE_AT,
    DEFAULT_TTL_DAYS,
    FACT_CAP,
    METRICS,
    ROOT,
    SNAPSHOT,
    SNAPSHOT_BYTES,
    SNAPSHOT_INDEX_KEEP,
    SNAPSHOT_KEEP,
    SPEC,
    STAGED,
    with_staged_lock,
    TYPES,
    _automation_enabled,
    _jsonl,
    _write_atomic,
    is_active,
    load_facts,
)
from .store import cmd_add
from .links import archive_retired, write_links


# The snapshot skill has written three heading shapes over time: '# Session Snapshot …',
# '## <date> …' and '## Session <date> …'. All three start a section. '## Archived
# sections' starts the index a rotation leaves behind; later snapshots append after it,
# so it can sit mid-file.
SECTION_RE = re.compile(r"(?m)^(?=# Session Snapshot\b"
                        r"|##[ \t]+(?:Session[ \t]+)?\d{4}-\d{2}-\d{2}"
                        r"|## Archived sections[ \t]*$)")
INDEX_HEADING = "## Archived sections"


def _split_snapshot(text):
    """Split a snapshot file into (preamble, sections, index_lines).

    Each section keeps its heading line and its trailing newlines, so joining the
    preamble and the sections reproduces the file minus the index blocks. Every
    '## Archived sections' block is pulled out, so a rotation rebuilds one index
    instead of stacking a new one after each run.
    """
    chunks = SECTION_RE.split(text)
    preamble, sections, index = chunks[0], [], []
    for chunk in chunks[1:]:
        if chunk.startswith(INDEX_HEADING):
            index.extend(l for l in chunk.split("\n")[1:] if l.strip())
        else:
            sections.append(chunk)
    return preamble, sections, index


def _heading_name(heading):
    return re.sub(r"^#+\s*(?:Session Snapshot|Session)?\s*", "", heading).strip(" —")


def _sections(text):
    """Split a snapshot file into (heading, body) pairs, index blocks excluded."""
    return [sec.partition("\n")[::2] for sec in _split_snapshot(text)[1]]


def _clip_words(text, cap):
    """`text` within `cap` chars, cut at a word end and marked with an ellipsis: an index line
    once read "Not pu →" (review 2026-12-25)."""
    if len(text) <= cap:
        return text
    cut = text[:cap - 1]
    if text[cap - 1] != " " and " " in cut:
        cut = cut[:cut.rfind(" ")]
    return cut.rstrip(" ,;:—-") + "…"


def _summary_line(body):
    """The first real sentence of a section, for an index line.

    Older sections carry a '## Session Summary'; dated sections start straight into
    '### Done' and a bullet list, so fall back to the first line of content.
    """
    m = re.search(r"(?ms)^## Session Summary\s*\n+(.+?)(?:\n\s*\n|\Z)", body)
    if m:
        return " ".join(m.group(1).split())
    for line in body.split("\n"):
        line = line.strip()
        if line and not line.startswith(("#", ">", "<!--")):
            return " ".join(line.lstrip("-* ").replace("**", "").split())
    return ""


def snapshot_bullets(text):
    """(heading, [(part, item)]) for the newest snapshot section: its top-level bullets with the
    `### Part` each sits under ("" for none), wrapped lines joined, bold markers stripped. Sections
    append before the archive index, so the newest is the last one `_split_snapshot` returns."""
    sections = _sections(text)
    if not sections:
        return "", []
    heading, body = sections[-1]
    items, part = [], ""
    for line in body.split("\n"):
        bullet = re.match(r"^(?:[-*]|\d+\.)\s+(.*)$", line)
        title = re.match(r"^(?:#{2,5}\s+(.+)|\*\*([^*]{3,60})\*\*:?\s*$)", line)
        if bullet:
            items.append([part, bullet.group(1).strip()])
        elif items and items[-1] is not None and line.startswith((" ", "\t")) and line.strip():
            items[-1][1] += " " + line.strip()  # a wrapped bullet continues on an indented line
        elif line.strip():
            items.append(None)  # prose or a heading ends the previous item
            if title:
                part = (title.group(1) or title.group(2)).strip(" .:").lower()
    return _heading_name(heading), [(i[0], i[1].replace("**", "").strip()) for i in items if i and i[1]]


# What `--promote all` may save. The agent judges what is worth keeping by writing it under
# `### Remember`; code only refuses what is never knowledge. Of 130 facts once promoted here from
# every bullet of a section, 79 had to be archived again. Nothing is lost: the bullet stays in the
# snapshot, which `search` reads, and `--pick` still takes any of them.
REMEMBER_PART = re.compile(r"^(?:remember|durable)\b")
FACT_PARTS = re.compile(r"\b(?:learned|learnings?|lessons?|decisions?|decided|gotchas?|constraints?|rules?|conventions?)\b")
STATE_PARTS = re.compile(r"\b(?:open|pending|undecided|required|requiring|to do|todo|next)\b")
# How far the work has got: true today, wrong in the next chat.
PROGRESS_RE = re.compile(
    r"(?i)\b(?:uncommitted|(?:not|nothing)(?: yet)? (?:committed|pushed|merged)|committed (?:as|everything)|pushed (?:it )?to|"
    r"merged (?:in)?to (?:main|master)|\d+ (?:tests? )?(?:passed|failed)|(?:all|every) (?:\S+ )?tests? pass(?:ed)?|"
    r"(?:is|are|was|were) still (?:running|pending|open|owed)|next (?:step|session|chat)\b)")

# "Open: ...", "Not started, each needs the user: ...": a to-do, whatever heading it stands under.
TODO_LEAD = re.compile(r"(?i)^(?:(?:still )?open|owed|not (?:started|done|fixed|verified|checked)|to ?do|status|state|question|"
                       r"recommended next)\b[^.:]{0,60}:")

# A `### Remember` left empty in words, or the skill's template line copied as it stands.
NOTHING_RE = re.compile(
    r"(?i)^(?:<.*>|\W*(?:n/?a|none|nothing|no (?:new|durable) (?:facts?|rules?|lessons?|decisions?))"
    r"(?: (?:new|durable|here|yet|this (?:time|session|chat)|for now|to (?:add|save|remember|record)))*\W*)$")


def _worth_saving(items):
    """The numbers (from 1) of the bullets `--promote all` saves: those under `### Remember` when the
    section has one, else what was decided or learned, and bullets under no heading that do not only
    report progress. Corrections are mostly the history of one chat's mistakes with a trap here and
    there, which no pattern can tell apart: `_promote_items` lists them for the agent to pick."""
    chosen = [n for n, (part, _) in enumerate(items, 1) if REMEMBER_PART.match(part)]
    if chosen:
        return [n for n in chosen if not NOTHING_RE.match(items[n - 1][1])]
    return [n for n, (part, text) in enumerate(items, 1)
            if not TODO_LEAD.match(text)
            and (not PROGRESS_RE.search(text) if not part
                 else FACT_PARTS.search(part) and not STATE_PARTS.search(part))]


def _part_type(part):
    """The fact type a part's name tells: a trap or a decision lives longer than a reference."""
    for word, ftype in (("constraint", "constraint"), ("rule", "constraint"), ("convention", "constraint"),
                        ("deci", "decision"), ("correction", "gotcha"), ("learn", "gotcha"),
                        ("lesson", "gotcha"), ("gotcha", "gotcha"),
                        ("remember", "decision"), ("durable", "decision")):
        if word in part:
            return ftype
    return "reference"


def cmd_promote(args):
    """Record snapshot bullets as facts, read from the file rather than passed on a command line.

    A model that writes `add ... "uses `serve.py`"` gets the backticks run as command
    substitution: in a real shell the fact is silently mangled (and `serve.py` executed), and a
    permission-gated agent has the call refused. Taking the text from the file it already wrote
    also means each fact is written once, not twice, which is most of a handoff's output cost.
    """
    if not os.path.exists(SNAPSHOT):
        print("no SESSION-SNAPSHOT.md — write the section first", file=sys.stderr)
        return 2
    heading, items = snapshot_bullets(open(SNAPSHOT, encoding="utf-8").read())
    if not items:
        print("the newest snapshot section has no bullets to promote", file=sys.stderr)
        return 2
    return _promote_items(heading, items, args.pick, args.all, args.type, args.expires_days)


def _split_lead(text):
    """(subject, body) for a snapshot bullet. A 'Subject: rest' or 'Subject — Rest' lead becomes
    the subject and leaves the body (LL-002: the body used to repeat it, 'subject: subject: body').
    A lead that is part of the sentence stays in the body too: one ending in a period or semicolon,
    a dash that runs on in lower case, or a cut inside `backticks`. The body alone must make sense."""
    lead = re.match(r"^([^.:;—]{3,60}?)([.:;]| — )\s+", text)
    if not lead:
        return " ".join(text.split()[:6]), text
    subject = lead.group(1).strip()
    rest = text[lead.end():].strip()
    runs_on = lead.group(2) in ".;" or (lead.group(2) == " — " and rest[:1].islower()) or subject.count("`") % 2
    if subject.count("`") % 2:
        subject = " ".join(text.split()[:6])
    if not runs_on and len(rest) >= 10:
        return subject, rest
    return subject, text


def _default_expiry(ftype, days=None):
    """YYYY-MM-DD a promoted fact expires on: `days` when given (0 = never), else by type."""
    if days is None:
        days = DEFAULT_TTL_DAYS.get(ftype)
    if not days:
        return None
    return (datetime.now() + timedelta(days=days)).strftime("%Y-%m-%d")


def _promote_items(heading, items, pick, every, ftype, expires_days=None):
    left = 0
    if pick:
        try:
            picks = sorted({int(n) for n in re.split(r"[,\s]+", pick) if n})
        except ValueError:
            print("--pick takes bullet numbers, e.g. 1,3", file=sys.stderr)
            return 2
        bad = [n for n in picks if not 1 <= n <= len(items)]
        if bad:
            print("--pick: no bullet %s (the section has %d)" % (bad[0], len(items)), file=sys.stderr)
            return 2
    elif every:
        picks = _worth_saving(items)
        left = len(items) - len(picks)
    else:
        print("newest section: %s" % heading)
        for n, (_, item) in enumerate(items, 1):
            print("%3d. %s" % (n, item[:160]))
        print("record with: promote --all | --pick 1,3  [--type %s]" % "|".join(TYPES))
        return 0
    # One summary line, not add's per-fact chatter: an agent reads every line a tool prints, and
    # five copies of the cap warning cost more output explaining them than the facts did.
    import contextlib
    import io
    from .consolidate import already_said  # deferred: consolidate imports this module
    worst, added, dupes, failed = 0, [], 0, []
    for n in picks:
        part, text = items[n - 1]
        named = re.match(r"(?i)^(%s)\s*(?::| —)\s+" % "|".join(TYPES), text)  # '- decision: ...'
        kind = ftype or (named.group(1).lower() if named else _part_type(part))
        text = text[named.end():] if named else text
        if every and already_said(text, load_facts()):
            dupes += 1
            continue
        subject, body = _split_lead(text)
        one = argparse.Namespace(type=kind, subject=subject, text=[body],
                                 source="SESSION-SNAPSHOT %s" % heading, confidence=None,
                                 expires=_default_expiry(kind, expires_days),
                                 provenance=None, addresses=None, supersedes=None)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cmd_add(one)
        worst = max(worst, code)
        m = re.search(r"^remembered: (\S+)", out.getvalue(), re.M)
        if m:
            added.append(m.group(1))
        elif "not duplicated" in out.getvalue():
            dupes += 1
        else:
            failed.append("bullet %d: %s" % (n, (err.getvalue() or out.getvalue()).strip().splitlines()[0]))
    print("remembered %d fact(s)%s%s" % (len(added), ": " + ", ".join(added) if added else "",
                                         "; %d already recorded" % dupes if dupes else ""))
    if left:
        print("%d other bullet(s) stay in the snapshot, where search finds them" % left)
        maybe = [(n, text) for n, (part, text) in enumerate(items, 1) if "correction" in part and n not in picks]
        if maybe and not any(REMEMBER_PART.match(part) for part, _ in items):
            print("Is one of these a trap a later chat would fall into again? Save only that: promote --pick N")
            for n, text in maybe[:8]:
                print("%3d. %s" % (n, text[:120]))
    for line in failed:
        print("! " + line, file=sys.stderr)
    active = sum(1 for f in load_facts() if is_active(f))
    if added and active >= AUTO_CONSOLIDATE_AT:
        print("! %d active facts, cap is %d: consolidate later with add --supersedes" % (active, FACT_CAP))
    return worst


HANDOFF = os.path.join(SPEC, "HANDOFF.md")
CONV_RECENT_S = 900


def current_conversation():
    """The chat running this command: $AGENT_SPEC_CONVERSATION_ID; else the chat the preToolUse
    hook named for this very call (`.agent-spec/sessions/.caller.json`, read by the thread
    module's read_caller); else the conversation of the newest event in events.jsonl when that
    event is under 15 minutes old, right when one chat is open. The marker comes first: with two
    chats open the newest event is often the other one's, which once sent this chat's plan into
    its thread (review 2026-12-25). None when nothing holds: no stamp beats a wrong one."""
    env = (os.environ.get("AGENT_SPEC_CONVERSATION_ID") or "").strip()
    if env:
        return env[:128] if CONV_MARK.fullmatch("<!-- conversation: %s -->" % env[:128]) else None
    mod = _thread_module()
    try:
        marker = mod.read_caller(ROOT) if mod else None
    except Exception:
        marker = None
    if marker and CONV_MARK.fullmatch("<!-- conversation: %s -->" % marker[:128]):
        return marker[:128]
    newest, conv = "", None
    for row in _jsonl(os.path.join(METRICS, "events.jsonl")):
        ts, cid = str(row.get("ts") or ""), str(row.get("conversation_id") or "")
        if cid and cid != "unknown" and ts >= newest:
            newest, conv = ts, cid
    if not conv:
        return None
    try:
        when = datetime.fromisoformat(newest.replace("Z", "+00:00"))
        if when.tzinfo is None:
            when = when.astimezone()
        age = (datetime.now(when.tzinfo) - when).total_seconds()
    except ValueError:
        return None
    if not 0 <= age <= CONV_RECENT_S or not CONV_MARK.fullmatch("<!-- conversation: %s -->" % conv):
        return None
    return conv


def _thread_module():
    """agent-spec-thread.py beside agent-spec-memory.py (the package's parent folder), loaded by
    path: both are installed standalone into .agent-spec/bin/. None when absent or broken."""
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "agent-spec-thread.py")
    if not os.path.isfile(path):
        path = os.path.join(SPEC, "bin", "agent-spec-thread.py")
    if not os.path.isfile(path):
        return None
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location("agent_spec_thread", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    except Exception:
        return None


def fold_into_thread(section, conv=None):
    """Fold a handoff section into the chat's thread record, so the snapshot skill and the hooks
    write one record and the digest resumes from it. Returns the thread.md path, or None
    (fail-open: the snapshot section is already written)."""
    mod = _thread_module()
    if mod is None:
        return None
    try:
        thread = mod.fold_section(ROOT, section, conv)
    except Exception:
        return None
    if not thread:
        return None
    return os.path.join(".agent-spec", "sessions", mod._safe_id(thread["conversation_id"]), "thread.md")


def cmd_handoff(args):
    """Put a new section into SESSION-SNAPSHOT.md without the agent reading or editing it.

    Appending by hand means reading a large file to place the section above the archive index
    and editing it with a long anchor: measured at 8 tool calls and about 3x the output of
    writing a fresh file. Here the agent Writes only its new section to HANDOFF.md, and one call
    with no quoted text inserts it, records the facts and rotates.
    """
    src = args.file or HANDOFF
    if not os.path.isfile(src):
        print("no %s — Write the section there first" % os.path.relpath(src, ROOT), file=sys.stderr)
        return 2
    section = open(src, encoding="utf-8").read().strip()
    if len(section) < 20:
        print("%s is empty" % os.path.relpath(src, ROOT), file=sys.stderr)
        return 2
    if not re.match(r"^## \d{4}-\d{2}-\d{2}", section):  # rotate and the digest find dated headings
        section = "## %s — handoff\n\n%s" % (datetime.now().strftime("%Y-%m-%d"),
                                               re.sub(r"^#+ .*\n+", "", section, count=1)
                                               if section.startswith("#") else section)
    conv = getattr(args, "conversation", None) or current_conversation()
    if conv and not CONV_MARK.search(section):
        head, _, rest = section.partition("\n")
        section = "%s\n<!-- conversation: %s -->\n%s" % (head, conv[:128], rest)
    text = open(SNAPSHOT, encoding="utf-8").read() if os.path.exists(SNAPSHOT) else ""
    at = re.search(r"(?m)^" + re.escape(INDEX_HEADING) + r"\s*$", text)
    if at:
        text = text[:at.start()].rstrip("\n") + "\n\n" + section + "\n\n" + text[at.start():]
    else:
        text = (text.rstrip("\n") + "\n\n" if text.strip() else "") + section + "\n"
    os.makedirs(SPEC, exist_ok=True)
    _write_atomic(SNAPSHOT, text)  # a crash mid-write would lose every earlier section
    if os.path.abspath(src) == os.path.abspath(HANDOFF):
        os.remove(src)  # a one-shot input; its content now lives in the snapshot
    print("snapshot: section added to %s" % os.path.relpath(SNAPSHOT, ROOT))
    folded = fold_into_thread(section, conv)
    if folded:
        print("thread: %s updated" % folded)
    code = 0
    if args.promote and args.promote != "none":
        heading, items = snapshot_bullets(text)
        if items:
            every = args.promote in ("all", "remember")
            if args.promote != "remember" or any(REMEMBER_PART.match(part) for part, _ in items):
                code = _promote_items(heading, items, None if every else args.promote, every, args.type,
                                      args.expires_days)
    cmd_rotate(argparse.Namespace(force=False))
    return code


def search_sections(query, limit=3):
    """[(heading, file, summary)] of the snapshot sections, live, archived and compressed, that
    carry at least half of the query's words; best first, then newest."""
    words = list(dict.fromkeys(w.lower() for w in re.findall(r"[A-Za-z0-9_]{3,}", query)))
    names = [SNAPSHOT] if os.path.exists(SNAPSHOT) else []
    if os.path.isdir(ARCHIVE):
        names += [os.path.join(ARCHIVE, n) for n in sorted(os.listdir(ARCHIVE))
                  if n.startswith("snapshots-") and n.endswith((".md", ".md.gz"))]
    hits = []
    for path in names if words else []:
        try:
            with (gzip.open(path, "rt", encoding="utf-8") if path.endswith(".gz")
                  else open(path, encoding="utf-8")) as fh:
                text = fh.read()
        except (OSError, EOFError, UnicodeDecodeError):
            continue
        for sec in _split_snapshot(text)[1]:
            low = sec.lower()
            n = sum(1 for w in words if w in low)
            if n and n * 2 >= len(words):
                head, _, body = sec.partition("\n")
                hits.append((n, _heading_name(head), os.path.relpath(path, ROOT), _summary_line(body) or ""))
    hits.sort(key=lambda h: (h[0], h[1]), reverse=True)
    return [h[1:] for h in hits[:limit]]


def cmd_snapshots(args):
    """Every snapshot section, live and archived, so the record can be reviewed
    without opening a 29 KB file to find out what is in it.
    """
    rows = []
    if os.path.exists(SNAPSHOT):
        text = open(SNAPSHOT, encoding="utf-8").read()
        for head, body in _sections(text):
            rows.append(("live", _heading_name(head),
                         len(body.encode("utf-8")), _summary_line(body)))
    for f in sorted(glob.glob(os.path.join(ARCHIVE, "*.md"))):
        text = open(f, encoding="utf-8").read()
        for head, body in _sections(text):
            rows.append((os.path.basename(f)[:28],
                         _heading_name(head),
                         len(body.encode("utf-8")), _summary_line(body)))
    if not rows:
        print("no snapshot sections")
        return 0
    total = sum(r[2] for r in rows)
    print("%-30s %-24s %8s  %s" % ("where", "section", "bytes", "summary"))
    for where, name, size, summary in rows:
        print("%-30s %-24s %8d  %s" % (where, name[:24], size, summary[:70]))
    print("\n%d sections, %d B total. Live file: %d B (rotate above %d B)."
          % (len(rows), total,
             os.path.getsize(SNAPSHOT) if os.path.exists(SNAPSHOT) else 0,
             SNAPSHOT_BYTES))
    return 0


ARCHIVE_INDEX = os.path.join(ARCHIVE, "ARCHIVE-INDEX.md")
ARCHIVE_INDEX_HEAD = ("# Snapshot archive index\n\n"
                      "> Every section rotated out of SESSION-SNAPSHOT.md, oldest first, except the newest\n"
                      "> %d, which the live file still lists. `agent-spec-memory.py snapshots` shows sizes.\n\n"
                      % SNAPSHOT_INDEX_KEEP)


def _index_pointer():
    return "> Older sections: `%s`." % os.path.relpath(ARCHIVE_INDEX, ROOT)


def _append_archive_index(lines):
    if not lines:
        return
    os.makedirs(ARCHIVE, exist_ok=True)
    head = "" if os.path.exists(ARCHIVE_INDEX) else ARCHIVE_INDEX_HEAD
    with open(ARCHIVE_INDEX, "a", encoding="utf-8") as fh:
        fh.write(head + "\n".join(lines) + "\n")


def cmd_rotate(args):
    """Archive old snapshot sections so the live file stays small enough to read.

    The snapshot is append-only by design — the record of reversed decisions is the
    point — but an unbounded file gets truncated by whatever loads it, silently, and the
    oldest entries are the ones that vanish. Rotating moves them somewhere they can still
    be read on purpose.

    The one-line index of what left is split the same way (LL-003): the live file lists the
    newest SNAPSHOT_INDEX_KEEP bullets and points at memory/snapshots/ARCHIVE-INDEX.md, which
    holds the rest. Each index line lives in exactly one of the two files.
    """
    if not os.path.exists(SNAPSHOT):
        print("no SESSION-SNAPSHOT.md")
        return 0
    text = open(SNAPSHOT, encoding="utf-8").read()
    size = len(text.encode("utf-8"))
    preamble, sections, old_index = _split_snapshot(text)
    # Rotate on count as well as size: a section past SNAPSHOT_KEEP has no reader in the live file.
    if size <= SNAPSHOT_BYTES and len(sections) <= SNAPSHOT_KEEP and not args.force:
        print("%d B, %d section(s), under the %d B threshold — nothing to rotate."
              % (size, len(sections), SNAPSHOT_BYTES))
        return 0

    pointer = _index_pointer()
    old_index = [l for l in old_index if l.strip() != pointer]
    archived = sections[:-SNAPSHOT_KEEP] if len(sections) > SNAPSHOT_KEEP else []
    kept = sections[len(archived):]
    bullets_in = [i for i, l in enumerate(old_index) if l.startswith("- ")]
    if not archived and len(bullets_in) <= SNAPSHOT_INDEX_KEEP and len(bullets_in) == len(old_index):
        print("only %d sections and %d index lines — nothing to archive." % (len(sections), len(old_index)))
        return 0

    new_lines = []
    target = None
    if archived:
        os.makedirs(ARCHIVE, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        target = os.path.join(ARCHIVE, "snapshots-through-%s.md" % stamp)
        _write_atomic(target, "# Archived session snapshots\n\n"
                              "> Rotated out of SESSION-SNAPSHOT.md on %s, so the live file stays small enough to\n"
                              "> load in full. Retention later distils it into LEARNINGS.md.\n\n"
                              % datetime.now().strftime("%Y-%m-%d") + "".join(archived))
        # Each bullet names its file, so it stays findable after it leaves the live file.
        for sec in archived:
            h, _, body = sec.partition("\n")
            new_lines.append("- **%s** — %s → `%s`" % (_heading_name(h),
                                                       _clip_words(_summary_line(body) or "no summary", 110),
                                                       os.path.basename(target)))
    lines = old_index + new_lines
    bullet_at = [i for i, l in enumerate(lines) if l.startswith("- ")]
    live_from = bullet_at[-SNAPSHOT_INDEX_KEEP] if len(bullet_at) >= SNAPSHOT_INDEX_KEEP else (
        bullet_at[0] if bullet_at else len(lines))
    # Older lines (and every '> Moved to' note) go to ARCHIVE-INDEX.md; the newest bullets stay.
    moved = lines[:live_from] + [l for l in lines[live_from:] if not l.startswith("- ")]
    live = [l for l in lines[live_from:] if l.startswith("- ")]
    _append_archive_index(moved)
    index = [INDEX_HEADING] + live
    if moved or os.path.exists(ARCHIVE_INDEX):
        index.append(pointer)
    _write_atomic(SNAPSHOT, preamble + "".join(kept).rstrip("\n") + "\n\n" + "\n".join(index) + "\n")
    if archived:
        print("archived %d sections to %s; %d kept."
              % (len(archived), os.path.relpath(target, ROOT), SNAPSHOT_KEEP))
    else:
        print("moved %d index lines to %s; %d sections kept."
              % (len(moved), os.path.relpath(ARCHIVE_INDEX, ROOT), len(kept)))
    return 0


THROUGH_RE = re.compile(r"^snapshots-through-(\d{4})(\d{2})(\d{2})-\d{6}\.md$")


def consolidate_snapshots(keep_recent=3, older_than_days=14, dry_run=False):
    """LL-004: fold interim rotation files into one file per month. Returns {month: [names]}.

    The newest `keep_recent` files and any file younger than `older_than_days` stay as they
    are. A section already present in the month file (same text) is not written twice; index
    blocks found inside an interim file move to ARCHIVE-INDEX.md; every reference to a folded
    file in ARCHIVE-INDEX.md or the live snapshot is rewritten to its month file.
    """
    if not os.path.isdir(ARCHIVE):
        return {}
    names = sorted(n for n in os.listdir(ARCHIVE) if THROUGH_RE.match(n))
    candidates = names[:-keep_recent] if keep_recent > 0 else names
    cutoff = (datetime.now() - timedelta(days=older_than_days)).strftime("%Y%m%d")
    groups = {}
    for n in candidates:
        y, m, d = THROUGH_RE.match(n).groups()
        if y + m + d < cutoff:
            groups.setdefault("%s-%s" % (y, m), []).append(n)
    if dry_run or not groups:
        return groups
    renames = {}
    for month, files in sorted(groups.items()):
        target = os.path.join(ARCHIVE, "snapshots-%s.md" % month)
        text = open(target, encoding="utf-8").read() if os.path.exists(target) else (
            "# Archived session snapshots — %s\n\n> Rotation files from this month, rolled into one. "
            "Retention distils it into LEARNINGS.md %d days after the month ends.\n\n"
            % (month, RETAIN_DAYS))
        seen = {sec.strip() for sec in _split_snapshot(text)[1]}
        carried = []
        for n in files:
            pre, secs, idx = _split_snapshot(open(os.path.join(ARCHIVE, n), encoding="utf-8").read())
            # Anything in the preamble besides the standard header is content: keep it.
            extra = [l for l in pre.split("\n") if l.strip() and not l.startswith(("# Archived session", ">"))]
            if extra:
                text = text.rstrip("\n") + "\n\n" + "\n".join(extra) + "\n\n"
            for sec in secs:
                if sec.strip() not in seen:
                    seen.add(sec.strip())
                    text = text.rstrip("\n") + "\n\n" + sec.rstrip("\n") + "\n"
            carried.extend(idx)
            renames[n] = os.path.basename(target)
        _write_atomic(target, text)
        _append_archive_index(carried)
        for n in files:
            os.remove(os.path.join(ARCHIVE, n))
    for path in (ARCHIVE_INDEX, SNAPSHOT):
        if os.path.exists(path):
            body = open(path, encoding="utf-8").read()
            new = body
            for old, month_file in renames.items():
                new = new.replace(old, month_file)
            if new != body:
                _write_atomic(path, new)
    return groups


def cmd_consolidate_snapshots(args):
    groups = consolidate_snapshots(args.keep_recent, args.older_than_days, args.dry_run)
    count = sum(len(v) for v in groups.values())
    if not count:
        print("nothing to roll up (newest %d files and files under %d days are kept)."
              % (args.keep_recent, args.older_than_days))
        return 0
    print("%s %d snapshot file(s) into %s"
          % ("would roll" if args.dry_run else "rolled", count,
             ", ".join("snapshots-%s.md" % m for m in sorted(groups))))
    return 0


# LL-019: archive retention. A month file holds whole sessions: what was done, what was open,
# which files to load next. Months later almost none of it is worth reading, and .agent-spec/ is
# not in git, so it is never pruned by anything else. What a later session can act on is the
# decisions, the corrections to earlier work and the gotchas. Retention keeps those bullets in
# LEARNINGS.md, stages the strongest few for P2 to propose as facts, and compresses the month file:
# it leaves the index, and `search` still reads it.
RETAIN_DAYS = 30          # a month file is distilled once its month ended this many days ago
RETAIN_STAGE_MAX = 5      # new bullets staged for P2 per run (P2 is due at DUE_STAGED)
LEARNINGS = os.path.join(ARCHIVE, "LEARNINGS.md")
LEARNINGS_HEAD = ("# Learnings distilled from archived snapshots\n\n"
                  "> Decisions, corrections and gotchas kept from month files that retention removed\n"
                  "> (`agent-spec-memory.py retain-snapshots`). The full text is in the `.md.gz` beside this\n"
                  "> file; `agent-spec-memory.py search` reads it.\n")
MONTH_RE = re.compile(r"^snapshots-(\d{4})-(\d{2})\.md$")
LEARN_HEAD_RE = re.compile(r"(?i)\b(correction|mistake|wrong|regress|root cause|gotcha|lesson|pitfall|"
                           r"learn|decision|decided|constraint|rejected)")
LEARN_OPEN_RE = re.compile(r"(?i)\b(open|pending|undecided|to decide|next|todo|not done)\b")
LEARN_LEAD_RE = re.compile(r"(?i)^\**(gotcha|lesson|decision|correction|constraint|root cause)\b")
LEARNED_LINE_RE = re.compile(r"^- \*\*\w+\*\* \([^)]*\) ")
LEARN_ORDER = {"correction": 0, "gotcha": 1, "constraint": 2, "decision": 3}


def _learn_kind(word):
    w = word.lower()
    if re.search(r"correction|mistake|wrong|regress|root cause", w):
        return "correction"
    if w in ("gotcha", "lesson", "pitfall") or w.startswith("learn"):
        return "gotcha"
    return "constraint" if w == "constraint" else "decision"


def _learning_bullets(section):
    """[(kind, text)] for the bullets of one snapshot section a later session can act on: those
    under a decision, correction or gotcha subheading, and any bullet that leads with such a label.
    'Done', 'Open items', 'Decisions open' and 'Load these files' are narrative or open questions
    and drop out."""
    body = section.partition("\n")[2]
    out, kind, cur = [], None, None
    for line in body.split("\n"):
        if line.startswith("#"):
            m = None if LEARN_OPEN_RE.search(line) else LEARN_HEAD_RE.search(line)  # 'Decisions open' asks
            kind, cur = (_learn_kind(m.group(1)) if m else None), None
            continue
        bullet = re.match(r"^(?:[-*]|\d+\.)\s+(.*)$", line)
        if bullet:
            text = bullet.group(1).strip()
            lead = LEARN_LEAD_RE.match(text)
            k = kind or (_learn_kind(lead.group(1)) if lead else None)
            cur = [k, text] if k else None
            if cur:
                out.append(cur)
        elif cur is not None and line.startswith((" ", "\t")) and line.strip():
            cur[1] += " " + line.strip()  # a wrapped or nested line continues the bullet
        elif line.strip():
            cur = None
    out = [(k, " ".join(t.replace("**", "").split())) for k, t in out]
    return [(k, t) for k, t in out if len(t) >= 15 and not t.endswith("?")]  # a question decides nothing


def _plain_words(text):
    """Lower-case words of 3+ characters, unsplit: snapshot retention compares whole tokens. Not
    _words, which splits identifiers for search and digest ranking (this one shadowed it once)."""
    return set(re.findall(r"[a-z0-9_./-]{3,}", (text or "").lower()))


def _covered(text, known):
    """True when `text` says what a known fact or kept bullet already says (word-set overlap)."""
    w = _plain_words(text)
    return not w or any(k and len(w & k) / len(w | k) >= 0.6 for k in known)


def retain_snapshots(older_than_days=RETAIN_DAYS, dry_run=False, stage=True):
    """LL-019: distil month files whose month ended `older_than_days` or more ago into
    LEARNINGS.md, move their index blocks to ARCHIVE-INDEX.md, point index references at
    LEARNINGS.md, remove the month files, and stage the strongest new bullets for P2.
    Returns {"files": [...], "sections": n, "kept": n, "staged": n}."""
    res = {"files": [], "sections": 0, "kept": 0, "staged": 0}
    if not os.path.isdir(ARCHIVE):
        return res
    today = datetime.now().date()
    for n in sorted(os.listdir(ARCHIVE)):
        m = MONTH_RE.match(n)
        if not m:
            continue
        y, mo = int(m.group(1)), int(m.group(2))
        month_end = (datetime(y + mo // 12, mo % 12 + 1, 1) - timedelta(days=1)).date()
        if (today - month_end).days >= older_than_days:
            res["files"].append(n)
    if dry_run or not res["files"]:
        return res
    learned = open(LEARNINGS, encoding="utf-8").read() if os.path.exists(LEARNINGS) else LEARNINGS_HEAD
    known = [_plain_words(f.get("body")) for f in load_facts() if is_active(f)]
    known += [_plain_words(LEARNED_LINE_RE.sub("", l)) for l in learned.split("\n") if l.startswith("- ")]
    fresh = []
    for n in res["files"]:
        _pre, sections, index = _split_snapshot(open(os.path.join(ARCHIVE, n), encoding="utf-8").read())
        block = []
        for sec in sections:
            res["sections"] += 1
            name = _heading_name(sec.partition("\n")[0])[:60]
            for kind, text in _learning_bullets(sec):
                if _covered(text, known):
                    continue
                known.append(_plain_words(text))
                block.append("- **%s** (%s) %s" % (kind, re.sub(r"[()]", "", name), text[:500]))
                fresh.append((kind, text, name))
        if block:
            learned = learned.rstrip("\n") + "\n\n## %s\n\n" % n[len("snapshots-"):-len(".md")] + \
                "\n".join(block) + "\n"
        res["kept"] += len(block)
        _append_archive_index(index)
    _write_atomic(LEARNINGS, learned)
    for path in (ARCHIVE_INDEX, SNAPSHOT):
        if os.path.exists(path):
            body = open(path, encoding="utf-8").read()
            new = body
            for n in res["files"]:
                new = new.replace(n, os.path.basename(LEARNINGS))
            if new != body:
                _write_atomic(path, new)
    for n in res["files"]:
        # The distillation is a regex's choice, so the original stays, compressed and out of the
        # index: `search` still reads it.
        src = os.path.join(ARCHIVE, n)
        with open(src, "rb") as fh:
            raw = fh.read()
        tmp = src + ".gz.tmp"
        with gzip.open(tmp, "wb") as fh:
            fh.write(raw)
        os.replace(tmp, src + ".gz")
        os.remove(src)
    if stage and fresh:
        res["staged"] = _stage_learnings(fresh)
    return res


@with_staged_lock
def _stage_learnings(fresh):
    """Queue the strongest new bullets (corrections first, then gotchas, constraints, decisions;
    newest first within a kind) in staged-candidates.jsonl, where P2 reads them and proposes the
    ones still true as facts for a person to approve. Returns how many were added."""
    picked = sorted(reversed(fresh), key=lambda f: LEARN_ORDER.get(f[0], 9))[:RETAIN_STAGE_MAX]
    rows = []
    try:
        with open(STAGED, encoding="utf-8") as fh:
            for line in fh:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict):
                    rows.append(row)
    except OSError:
        pass
    have = {str(r.get("candidate") or "") for r in rows}
    ts = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    added = 0
    for kind, text, name in picked:
        cand = ("%s (archived session %s): %s" % (kind, name, text))[:300]
        if cand in have:
            continue
        rows.append({"session_id": "archive:%s" % name, "ts": ts, "task": "snapshot retention",
                     "candidate": cand, "status": "pending", "kind": "archive-%s" % kind})
        added += 1
    if added:
        os.makedirs(os.path.dirname(STAGED), exist_ok=True)
        _write_atomic(STAGED, "".join(json.dumps(r, sort_keys=True) + "\n" for r in rows))
    return added


def cmd_retain_snapshots(args):
    res = retain_snapshots(args.older_than_days, args.dry_run, stage=not args.no_stage)
    if not res["files"]:
        print("nothing to distil (month files are kept until their month ended %d days ago)."
              % args.older_than_days)
        return 0
    if args.dry_run:
        print("would distil %s into %s" % (", ".join(res["files"]), os.path.relpath(LEARNINGS, ROOT)))
        return 0
    print("distilled %d month file(s) (%d sections) into %s: %d bullet(s) kept, %d staged for P2; removed %s"
          % (len(res["files"]), res["sections"], os.path.relpath(LEARNINGS, ROOT), res["kept"],
             res["staged"], ", ".join(res["files"])))
    return 0


HANDOFF_SALVAGE_S = 120  # younger than this, another chat may be about to run `handoff` itself


def salvage_handoff(session=None):
    """An orphan HANDOFF.md: the agent wrote its section and the chat ended before `handoff` ran.
    The next chat's Write would overwrite it unread, so hygiene inserts it instead, saving
    only what it put under `### Remember`. An empty one is removed. Returns "inserted", "removed" or None."""
    import contextlib
    import io
    try:
        age = time.time() - os.path.getmtime(HANDOFF)
    except OSError:
        return None
    if age < HANDOFF_SALVAGE_S:
        return None
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        code = cmd_handoff(argparse.Namespace(file=None, promote="remember", type=None,
                                              expires_days=None, conversation=session))
    if code == 0:
        return "inserted"
    try:
        os.remove(HANDOFF)
        return "removed"
    except OSError:
        return None


def cmd_hygiene(args):
    """P1 upkeep at sessionEnd (LL-001, LL-004): archive retired facts, roll old snapshot files
    into months, then (with --log, i.e. from the hook) count the session and run P2 consolidation
    when due (LL-006). The P1 steps are deterministic; P2 calls a model only when due. With --log,
    one row in metrics/automation.jsonl when something changed or failed, none when nothing did."""
    from .reinforce import reinforce  # deferred: reinforce imports this module
    from .consolidate import _log_automation, archive_overflow, consolidate_run, consolidation_tick  # deferred: consolidate imports this module
    started = datetime.now()
    parts, status = [], "ok"
    try:
        salvaged = salvage_handoff(args.session)
        if salvaged:
            parts.append("%s an orphan HANDOFF.md" % salvaged)
        if args.log and _automation_enabled("learn-directives"):
            from .directives import learn  # deferred: directives imports this package's store
            mod = _thread_module()
            learned = learn(mod, ROOT) if mod is not None and hasattr(mod, "history") else []
            if learned:
                parts.append("learned %d standing instruction(s)" % len(learned))
        from .consolidate import recheck_staged  # deferred: consolidate imports this module
        rechecked = recheck_staged()
        if rechecked:
            parts.append("re-checked staged candidates: %s" % ", ".join(
                "%d %s" % (n, k) for k, n in sorted(rechecked.items())))
        doomed = archive_retired()
        if doomed:
            parts.append("archived %d retired fact(s)" % len(doomed))
        groups = consolidate_snapshots()
        rolled = sum(len(v) for v in groups.values())
        if rolled:
            parts.append("rolled %d snapshot file(s) into %s"
                         % (rolled, ", ".join("snapshots-%s.md" % m for m in sorted(groups))))
        if _automation_enabled("snapshot-retention"):
            kept = retain_snapshots()
            if kept["files"]:
                parts.append("distilled %d month file(s) into LEARNINGS.md (%d bullet(s) kept, %d staged)"
                             % (len(kept["files"]), kept["kept"], kept["staged"]))
    except (OSError, ValueError) as exc:
        status = "failed"
        parts.append("%s: %s" % (type(exc).__name__, exc))
    try:
        r = reinforce()
        if r["rewarded"] or r["decaying"]:
            parts.append("reinforced %d fact(s), %d decaying" % (len(r["rewarded"]), len(r["decaying"])))
    except (OSError, ValueError) as exc:
        status = "failed"
        parts.append("reinforce: %s: %s" % (type(exc).__name__, exc))
    if args.log and _automation_enabled("learn-consolidate"):
        # sessionEnd only (--log): count the session, and run P2 when it is due. Before the links
        # rebuild, so the links describe the facts this run leaves behind.
        try:
            consolidation_tick()
            consolidate_run(log=True, session=args.session)
            moved = archive_overflow()  # for a run that was in its cooldown
            if moved:
                parts.append("trimmed %d fact(s) to memory/archived/" % len(moved))
        except (OSError, ValueError) as exc:
            _log_automation("learn-consolidate", "failed", "%s: %s" % (type(exc).__name__, exc), started, args.session)
    try:
        write_links()  # derived; rebuilt every run so ingest and the digest read current links
    except OSError as exc:
        status = "failed"
        parts.append("links: %s" % exc)
    reason = "; ".join(parts) or "nothing to do"
    print(reason)
    if args.log and parts:
        row = {"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "name": "memory-hygiene",
               "status": status, "reason": reason[:200], "source": "hook",
               "duration_ms": int((datetime.now() - started).total_seconds() * 1000)}
        if args.session:
            row["session"] = str(args.session)[:128]
        try:
            metrics = os.path.join(SPEC, "metrics")
            os.makedirs(metrics, exist_ok=True)
            with open(os.path.join(metrics, "automation.jsonl"), "a", encoding="utf-8") as fh:
                fh.write(json.dumps(row, separators=(",", ":")) + "\n")
        except OSError:
            pass
    return 0 if status == "ok" else 1
