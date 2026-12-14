#!/usr/bin/env python3
"""Collect the result of one live check from LIVE-CHECKS.md into live-results/<date>-<ID>/.

Run it on the machine that ran the check, right after the check:

    python3 bin/agent-spec-live-results.py H-005 --project <dir the chat ran in>
    python3 bin/agent-spec-live-results.py H-053 --attach run1.log run2.log

It writes env.json (OS, Python, package commit, Cursor versions), copies the check's own
artifacts (hook rows, bench results, dashboard API answers), copies every --attach file, and
leaves a RESULT.md for the person to fill in. Text it copies goes through the package's
secret redaction first. It never fails the check: anything it cannot collect is named in
missing.txt. Stdlib only.
"""
import argparse
import glob
import json
import os
import platform
import shutil
import subprocess
import sys
import urllib.request
from datetime import datetime, timezone

PKG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def redact(text):
    """The platform's secret redaction, loaded at run time (DEC-03: core scripts never import
    aspec_platform statically). Without it the text is kept as is: the collector still runs
    from a partial checkout."""
    try:
        import importlib
        sys.path.insert(0, os.path.join(PKG, "bin"))
        return importlib.import_module("aspec_platform.redact").redact(text)
    except Exception:
        return text

CHECKS = {
    "H-005": ("Injected facts on the Impact tab, in a live Cursor chat",
              ["The new chat appears under Sessions in the dashboard",
               "Its Impact tab lists the facts the digest injected (at least one subject)",
               "The digest byte count shown there is not 0",
               "Screenshot of the Impact tab attached"]),
    "H-042": ("Install matrix: CI first run and one real Windows Git Bash run",
              ["CI run URL and its result for the Linux, macOS and WSL jobs",
               "Windows Git Bash: install.sh, install.sh --register, check-install.sh, uninstall.sh all exit 0",
               "check-install.sh output attached (collected automatically when --project is given)"]),
    "H-045": ("Fresh-user test: README to the first dashboard view",
              ["Tester is new to the project (name or initials, nothing else)",
               "Clean machine or fresh user account; OS",
               "Minutes from opening README to the first dashboard view (target under 10)",
               "Every stumble: the step, what they expected, what happened"]),
    "H-050": ("Head-to-head benchmark in real Cursor",
              ["Command line used (with --repeat and any --model)",
               "Exit code; a usage-limit stop exits 3",
               "The line 'Skill file read seen in N of M' from the summary",
               "Results jsonl and summary md (collected automatically)"]),
    "H-053": ("Two timed dry runs of the 5-minute demo by the presenter",
              ["Run 1: total minutes, network off (yes/no), every beat that failed or stalled",
               "Run 2: the same, after fixing run 1's failures",
               "demo-dryrun.py output attached (tee it to a log, then --attach)"]),
    "H-070": ("Subagent model tiers: Cursor honours model: fast on the Free plan with Auto",
              ["Cursor version and plan (Free, Auto model)",
               "agent-spec-search and agent-spec-verify each ran without a model error (yes/no)",
               "subagent_model recorded on their subagentStart rows (collected automatically)",
               "If Cursor ignored or rejected the field: say so; the row reverts both to model: inherit"]),
    "T-042": ("Release v3.0.0",
              ["Not a live check: run this only after M0-M4 are closed",
               "Tag pushed (yes/no) and the release URL"]),
}


def _run(argv, cwd=None, timeout=20):
    try:
        p = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout + p.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, str(exc)


def _tail_jsonl(path, n):
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.readlines()[-n:]
    except OSError:
        return None


def _get(url, token=None):
    try:
        req = urllib.request.Request(url, headers={"X-Agent-Spec-Token": token} if token else {})
        with urllib.request.urlopen(req, timeout=30) as r:  # noqa: S310 - loopback dashboard only
            return json.loads(r.read().decode("utf-8"))
    except Exception as exc:
        return {"error": str(exc)[:200]}


def _redact_leaves(value):
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, list):
        return [_redact_leaves(v) for v in value]
    if isinstance(value, dict):
        return {k: _redact_leaves(v) for k, v in value.items()}
    return value


def _redact_file(name, body):
    """JSON and JSONL are redacted value by value: run over the raw text, the redactor reads
    `"input_tokens": 1234` as a secret and leaves the file unparseable."""
    if name.endswith(".json"):
        try:
            return json.dumps(_redact_leaves(json.loads(body)), indent=1, ensure_ascii=False)
        except ValueError:
            pass
    elif name.endswith(".jsonl"):
        out = []
        for line in body.splitlines():
            try:
                out.append(json.dumps(_redact_leaves(json.loads(line)), ensure_ascii=False))
            except ValueError:
                out.append(redact(line))
        return "\n".join(out) + ("\n" if out else "")
    return redact(body)


class Out:
    def __init__(self, folder):
        self.folder, self.missing, self.files = folder, [], []
        os.makedirs(folder, exist_ok=True)

    def text(self, name, body):
        with open(os.path.join(self.folder, name), "w", encoding="utf-8") as fh:
            fh.write(_redact_file(name, body))
        self.files.append(name)

    def copy(self, src, name=None):
        name = name or os.path.basename(src)
        try:
            with open(src, encoding="utf-8") as fh:
                self.text(name, fh.read())
        except UnicodeDecodeError:  # a screenshot or video: copied as is
            shutil.copyfile(src, os.path.join(self.folder, name))
            self.files.append(name)
        except OSError as exc:
            self.missing.append("%s: %s" % (src, exc))


def env_info(project):
    code, sha = _run(["git", "rev-parse", "--short", "HEAD"], cwd=PKG)
    _, branch = _run(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=PKG)
    _, dirty = _run(["git", "status", "--porcelain"], cwd=PKG)
    info = {
        "collected_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "os": platform.platform(), "machine": platform.machine(), "python": sys.version.split()[0],
        "package_commit": sha if code == 0 else None, "package_branch": branch if code == 0 else None,
        "package_dirty_files": len([x for x in (dirty or "").splitlines() if x.strip()]) if code == 0 else None,
        "project": project,
        "wsl": "microsoft" in platform.release().lower(),
    }
    for key, argv in (("cursor_agent", ["cursor-agent", "--version"]), ("cursor", ["cursor", "--version"])):
        c, out = _run(argv, timeout=15)
        info[key] = out.splitlines()[0] if c == 0 and out else None
    marker = os.path.expanduser("~/.cursor/skills/.agent-spec-root")
    info["installed_from"] = open(marker).read().strip() if os.path.isfile(marker) else None
    return info


def collect(check, out, project, port, token=None):
    spec = os.path.join(project, ".agent-spec")
    if check == "H-005":
        for name, n in (("injections.jsonl", 5), ("events.jsonl", 40)):
            rows = _tail_jsonl(os.path.join(spec, "metrics", name), n)
            if rows is None:
                out.missing.append("%s/metrics/%s not found: is --project the folder the chat ran in?" % (spec, name))
            else:
                out.text("tail-" + name, "".join(rows))
        base = "http://127.0.0.1:%d" % port
        listing = _get(base + "/api/requests?limit=5", token)
        out.text("api-requests.json", json.dumps(listing, indent=1))
        reqs = listing.get("requests") if isinstance(listing, dict) else None
        if reqs:
            # The request of the chat the newest injection row names; else the newest request.
            inj = _tail_jsonl(os.path.join(spec, "metrics", "injections.jsonl"), 1) or []
            try:
                conv = json.loads(inj[-1]).get("conversation_id") if inj else None
            except ValueError:
                conv = None
            first = next((r for r in reqs if conv and r.get("session_id") == conv), reqs[0])
            rid = next((first.get(k) for k in ("trace_id", "id", "request_id") if first.get(k)), None)
            if rid:
                detail = _get(base + "/api/requests/" + urllib.request.quote(str(rid), safe=""), token)
                out.text("api-request-newest.json", json.dumps(detail, indent=1))
        else:
            out.missing.append("dashboard at %s gave no requests (%s): start it with "
                               "AGENT_SPEC_TOKEN=<any> agent-spec-platform.py serve and pass the same --token"
                               % (base, (listing or {}).get("error", "empty") if isinstance(listing, dict) else "?"))
    elif check == "H-070":
        rows = _tail_jsonl(os.path.join(spec, "metrics", "events.jsonl"), 400)
        if rows is None:
            out.missing.append("%s/metrics/events.jsonl not found: is --project the folder the chat ran in?" % spec)
        else:
            starts = []
            for line in rows:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if r.get("event") == "subagentStart":
                    starts.append({k: r.get(k) for k in ("ts", "subagent_type", "subagent_model", "conversation_id")})
            out.text("subagent-starts.json", json.dumps(starts, indent=1))
            if not starts:
                out.missing.append("no subagentStart rows in the last 400 events: run a sweep that uses a subagent")
    elif check == "H-042":
        if os.path.isdir(project) and project != PKG:
            code, text = _run(["bash", os.path.join(PKG, "check-install.sh"), project], cwd=PKG, timeout=120)
            out.text("check-install.txt", "exit %s\n%s\n" % (code, text))
        else:
            out.missing.append("check-install not run: pass --project <a registered project>")
    elif check == "H-050":
        res = os.path.join(spec, "eval", "cursor-bench-results.jsonl")
        if os.path.isfile(res):
            out.copy(res)
        else:
            out.missing.append(res + " not found: run the bench from --project")
        summaries = sorted(glob.glob(os.path.join(spec, "eval", "cursor-bench-*.md")), key=os.path.getmtime)
        if summaries:
            out.copy(summaries[-1])
        else:
            out.missing.append("no cursor-bench-<run_id>.md under %s/eval" % spec)


def result_template(check):
    title, items = CHECKS[check]
    lines = ["# %s — %s" % (check, title), "",
             "Verdict: PASS / FAIL / PARTIAL   <- keep one", "",
             "## What to report", ""]
    lines += ["- [ ] %s:" % i for i in items]
    lines += ["", "## Notes", "", "(anything unexpected, verbatim error text, timings)", ""]
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("check", choices=sorted(CHECKS))
    ap.add_argument("--project", default=os.getcwd(), help="folder the check ran in (default: current dir)")
    ap.add_argument("--attach", nargs="*", default=[], help="screenshots, logs, anything else to keep")
    ap.add_argument("--port", type=int, default=8765, help="dashboard port (H-005)")
    ap.add_argument("--token", default=os.environ.get("AGENT_SPEC_TOKEN"),
                    help="dashboard token (H-005; default $AGENT_SPEC_TOKEN), the value after ?token= in its URL")
    ap.add_argument("--out", default=os.path.join(PKG, "live-results"))
    args = ap.parse_args(argv)
    project = os.path.abspath(args.project)
    folder = os.path.join(args.out, "%s-%s" % (datetime.now().strftime("%Y-%m-%d"), args.check))
    out = Out(folder)
    out.text("env.json", json.dumps(env_info(project), indent=1))
    collect(args.check, out, project, args.port, args.token)
    for f in args.attach:
        out.copy(f)
    result = os.path.join(folder, "RESULT.md")
    if not os.path.exists(result):
        out.text("RESULT.md", result_template(args.check))
    if out.missing:
        out.text("missing.txt", "\n".join(out.missing) + "\n")
    show = lambda p: p if os.path.relpath(p).startswith("..") else os.path.relpath(p)  # noqa: E731
    print("collected %d files -> %s" % (len(set(out.files)), show(folder)))
    for m in out.missing:
        print("  missing: " + m)
    print("next: fill in %s, then share live-results/ (see LIVE-CHECKS.md, Sharing)" % show(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
