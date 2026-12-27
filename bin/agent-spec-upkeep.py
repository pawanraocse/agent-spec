#!/usr/bin/env python3
"""agent-spec-upkeep.py — the project's background upkeep, so nobody has to run it by hand.

One pass, in this order, each step its own process so one failure never stops the next:

  0. update     (chat end only) re-register when the agent-spec clone has a newer VERSION, so a
                `git pull` there reaches every project without re-running install.sh
  1. rotate     SESSION-SNAPSHOT.md sections past the size limit move to memory/snapshots/
  2. hygiene    learn standing instructions, archive retired and unused facts, merge duplicates
                (a model, when one is reachable), roll up old snapshots
  3. retain     archive old rows of oversized logs
  4. ingest     load threads' traces, memory, graph, runs and the search index into platform.db

Started detached from three places, so it runs whether or not a chat ever closes cleanly:
the sessionEnd hook, the digest at chat start when the last pass is over STALE_H old (an editor
that crashed, or a client with no sessionEnd hook), and agent-spec-ensure.py on setup.

  agent-spec-upkeep.py [--session ID] [--steps a,b] [--if-stale HOURS] [--detach]
  agent-spec-upkeep.py --status        when the last pass ran and what each step did

A lock keeps passes from overlapping. AGENT_SPEC_UPKEEP=0 turns it off, and each step obeys its own
switch on the dashboard's Automations page. The state is `.agent-spec/.upkeep.json`. Stdlib only;
always exits 0 from a hook.
"""
import argparse
import json
import re
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
STALE_H = 24
LOCK_STALE_S = 1800
# id -> (automation switch, script, arguments, time limit in seconds)
STEPS = {
    "update": ("register", "agent-spec-ensure.py", [], 300),
    "rotate": ("snapshot-rotate", "agent-spec-memory.py", ["rotate"], 60),
    # Before hygiene, so reinforcement, standing instructions and friction see Claude Code chats.
    "claude": ("claude-ingest", "agent-spec-claude-ingest.py", [], 300),
    "hygiene": ("memory-hygiene", "agent-spec-memory.py", ["hygiene", "--log"], 1500),
    "retain": ("log-retention", "agent-spec-platform.py", ["retain", "--apply", "--project", "."], 120),
    "ingest": ("db-ingest", "agent-spec-platform.py", ["ingest", "--project", "."], 900),
}


def package_update(root):
    """The clone's agent-spec-ensure.py when this project's harness is from another version, else
    None. Only at chat end: rewriting the rules file during a chat would cost it its prompt cache."""
    try:
        with open(os.path.join(os.path.expanduser("~"), ".cursor", "skills", ".agent-spec-root"), encoding="utf-8") as fh:
            package = fh.read().strip()
        with open(os.path.join(package, "VERSION"), encoding="utf-8") as fh:
            want = fh.read().strip()
        with open(os.path.join(root, ".cursor", "rules", "agent-spec.mdc"), encoding="utf-8") as fh:
            stamped = [ln.split(":", 1)[1].strip() for ln in fh if ln.startswith("version:")][:1]
    except OSError:
        return None
    script = os.path.join(package, "bin", "agent-spec-ensure.py")
    return script if want and stamped != [want] and os.path.isfile(script) else None


def _spec(root, *parts):
    return os.path.join(root, ".agent-spec", *parts)


def _read_json(path):
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def enabled(root, name):
    try:
        return name not in (_read_json(_spec(root, "automation.json")).get("disabled") or [])
    except TypeError:
        return True


def age_hours(root):
    """Hours since the last finished pass, or None when there was none."""
    try:
        return max(0.0, time.time() - float(_read_json(_spec(root, ".upkeep.json")).get("at"))) / 3600
    except (TypeError, ValueError):
        return None


def stale(root, hours=STALE_H):
    age = age_hours(root)
    return age is None or age >= hours


def _lock(root):
    path = _spec(root, ".upkeep.lock")
    try:
        if time.time() - os.path.getmtime(path) > LOCK_STALE_S:
            os.remove(path)  # its pass was killed
    except OSError:
        pass
    try:
        os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
        return path
    except OSError:
        return None


def _log(root, name, status, reason, ms, session):
    row = {"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "name": name, "status": status,
           "reason": reason[:200], "source": "upkeep", "duration_ms": ms}
    if session:
        row["session"] = str(session)[:128]
    try:
        os.makedirs(_spec(root, "metrics"), exist_ok=True)
        with open(_spec(root, "metrics", "automation.jsonl"), "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, separators=(",", ":")) + "\n")
    except OSError:
        pass


def _did(step, out):
    """What a finished step did, for its row in the run log; None when it changed nothing, so the
    log is not flooded, or when the step's script logs its own row (hygiene, update)."""
    last = (out.strip().splitlines() or [""])[-1]
    if step == "ingest":
        return "database loaded"
    if step == "claude":
        return last if re.search(r"; [1-9]\d* prompt|[1-9]\d* event", last) else None
    if step == "rotate":
        return last if last.startswith(("archived ", "moved ")) else None
    if step == "retain":
        try:
            actions = json.loads(out).get("actions") or []
        except (ValueError, AttributeError):
            return None
        return "; ".join("%s: %s" % (a.get("file"), "%d files" % a["archived_files"] if a.get("archived_files")
                                     else "%s rows" % a.get("archived_rows", 0)) for a in actions) or None
    return None


def run(root, steps, session=None):
    """Run the steps; returns {step: "ok" | "failed: why" | "off" | "not installed"}, or None when
    another pass holds the lock."""
    lock = _lock(root)
    if lock is None:
        return None
    results = {}
    try:
        for step in steps:
            switch, script, argv, limit = STEPS[step]
            path = package_update(root) if step == "update" else os.path.join(HERE, script)
            if path is None:
                results[step] = "current"
                continue
            if not os.path.isfile(path):
                results[step] = "not installed"  # the platform is optional (DEC-03)
                continue
            if not enabled(root, switch):
                results[step] = "off"
                continue
            os.utime(lock)
            started = time.time()
            extra = ["--session", str(session)] if step == "hygiene" and session else []
            try:
                res = subprocess.run([sys.executable, path] + argv + extra, cwd=root, stdin=subprocess.DEVNULL,
                                     capture_output=True, text=True, timeout=limit)
                lines = (res.stdout if res.returncode == 0 else res.stderr or res.stdout or "").strip().splitlines()
                # The whole line: its first word alone ("errors in index") once left a failure that
                # could not be diagnosed (review 2026-12-25).
                broken = [" ".join(ln.split()) for ln in lines
                          if step == "ingest" and "errors=" in ln and "errors=0" not in ln]
                ok = res.returncode == 0 and not broken
                why = "errors in " + "; ".join(broken) if broken else (lines[-1:] or ["exit %d" % res.returncode])[0]
            except (OSError, subprocess.SubprocessError) as exc:
                ok, why = False, type(exc).__name__
            results[step] = "ok" if ok else "failed: " + why[:600]
            row = _did(step, res.stdout) if ok else why
            if row:
                _log(root, switch, "ok" if ok else "failed", row, int((time.time() - started) * 1000), session)
        tmp = _spec(root, ".upkeep.json.tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"at": time.time(), "finished": time.strftime("%Y-%m-%dT%H:%M:%S"), "steps": results}, fh)
        os.replace(tmp, _spec(root, ".upkeep.json"))
    finally:
        try:
            os.remove(lock)
        except OSError:
            pass
    return results


def start(root, steps=None, session=None):
    """Start one detached pass; True when a process was started."""
    argv = [sys.executable, os.path.abspath(__file__), "--root", root]
    if steps:
        argv += ["--steps", ",".join(steps)]
    if session:
        argv += ["--session", str(session)]
    try:
        subprocess.Popen(argv, cwd=root, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
        return True
    except (OSError, ValueError):
        return False


def main(argv=None):
    p = argparse.ArgumentParser(description="Rotate, consolidate, retain and load the project's memory.")
    p.add_argument("--root", default=".")
    p.add_argument("--session", default=None)
    p.add_argument("--steps", default=",".join(s for s in STEPS if s != "update"))
    p.add_argument("--if-stale", type=float, default=None, metavar="HOURS")
    p.add_argument("--detach", action="store_true")
    p.add_argument("--status", action="store_true")
    args = p.parse_args(argv)
    root = os.path.realpath(args.root)
    if not os.path.isdir(_spec(root)):
        print("no .agent-spec/ here")
        return 0
    if args.status:
        state = _read_json(_spec(root, ".upkeep.json"))
        print("last pass: %s" % (state.get("finished") or "never"))
        try:
            age = time.time() - os.path.getmtime(_spec(root, ".upkeep.lock"))
            if age <= LOCK_STALE_S:
                print("a pass is running now")
        except OSError:
            pass
        for step, result in (state.get("steps") or {}).items():
            print("  %-8s %s" % (step, result))
        return 0
    if os.environ.get("AGENT_SPEC_UPKEEP") == "0":
        print("off (AGENT_SPEC_UPKEEP=0)")
        return 0
    steps = [s for s in args.steps.split(",") if s in STEPS]
    if args.if_stale is not None and not stale(root, args.if_stale):
        print("not due: last pass %.1f h ago" % age_hours(root))
        return 0
    if args.detach:
        print("started" if start(root, steps, args.session) else "could not start")
        return 0
    results = run(root, steps, args.session)
    if results is None:
        print("another pass is running")
        return 0
    print("; ".join("%s: %s" % kv for kv in results.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
