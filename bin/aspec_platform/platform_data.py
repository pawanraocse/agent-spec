"""Read-only aggregators for dashboard v2 routes (DEC-14). Stdlib only."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from collections import Counter
from datetime import datetime, timezone

from . import common, graph_view

_GATES = [
    ("REQUIREMENTS", "/agent-spec-requirements", "01-REQUIREMENTS.md", []),
    ("TECH-SPEC", "/agent-spec-tech-spec", "02-TECH-SPEC.md", ["01-REQUIREMENTS.md"]),
    ("PRD", "/agent-spec-prd", "03-PRD.md", ["02-TECH-SPEC.md"]),
    ("HLD", "/agent-spec-hld", "04-HLD.md", ["03-PRD.md"]),
    ("LLD", "/agent-spec-lld", "05-LLD.md", ["04-HLD.md"]),
    ("DEVELOPMENT", "/agent-spec-implement", None, ["05-LLD.md"]),
    ("REVIEW", "/agent-spec-review", "06-REVIEW.md", ["05-LLD.md"]),
    ("TESTING", "/agent-spec-testing", "07-TEST-REPORT.md", ["06-REVIEW.md"]),
    ("VALIDATION", "/agent-spec-validation", "08-VALIDATION.md", ["07-TEST-REPORT.md", "01-REQUIREMENTS.md"]),
]

_doctor_cache: dict[str, tuple[float, dict]] = {}
_doctor_refreshing: set[str] = set()
_doctor_lock = threading.Lock()


def load_graph(project: str) -> dict | None:
    return graph_view.load_graph(project)


def match_graph_node(graph: dict, file_arg: str) -> str | None:
    return graph_view.match_graph_node(graph, file_arg)


def api_graph(project: str, conn, include: str = "imports") -> dict:
    return graph_view.overview(project, conn, include=include)


def api_graph_blast(project: str, file_arg: str, depth: int = 2) -> dict:
    return graph_view.blast_radius(project, file_arg, depth=depth)


def api_graph_search(project: str, query: str, kind: str = "all", mode: str = "find", limit: int = 30) -> dict:
    return graph_view.search(project, query, kind=kind, mode=mode, limit=limit)


def api_graph_node(project: str, file_arg: str, depth: int = 3) -> dict | None:
    return graph_view.node_detail(project, file_arg, depth=depth)


def api_experiences(conn) -> dict:
    out = []
    for row in conn.execute(
            "SELECT exp_id, title, tier, confidence, uses, successes, record_json FROM experiences ORDER BY created"):
        rec = dict(row)
        task = ""
        try:
            task = json.loads(rec.pop("record_json") or "{}").get("task", "")
        except ValueError:
            pass
        rec["task"] = task
        out.append(rec)
    return {"experiences": out}


def _has_artifact(sdlc_dir: str, name: str | None) -> bool:
    if not name:
        return True
    path = os.path.join(sdlc_dir, name)
    if os.path.exists(path):
        return True
    stem = name[:-3] if name.endswith(".md") else name
    try:
        return any(f.startswith(stem + "-") and f.endswith(".md") for f in os.listdir(sdlc_dir))
    except OSError:
        return False


def api_gates(project: str) -> dict:
    sdlc = os.path.join(common.agent_spec_dir(project), "sdlc")
    state = common.read_json(os.path.join(sdlc, "STATE.json"), {"gate": 0, "gate_name": "REQUIREMENTS"})
    gates = []
    for idx, (name, skill, artifact, _req) in enumerate(_GATES):
        gates.append({
            "gate": idx,
            "name": name,
            "skill": skill,
            "status": "ok" if _has_artifact(sdlc, artifact) else "missing",
            "artifact": artifact,
        })
    req_trace = []
    req_path = os.path.join(sdlc, "01-REQUIREMENTS.md")
    if os.path.isfile(req_path):
        try:
            text = open(req_path, encoding="utf-8").read()
        except OSError:
            text = ""
        for line in text.splitlines():
            if line.strip().startswith("REQ-"):
                req_trace.append(line.strip()[:120])
    return {
        "current_gate": int(state.get("gate", 0)),
        "current_gate_name": state.get("gate_name", "REQUIREMENTS"),
        "feature": state.get("feature"),
        "gates": gates,
        "req_trace": req_trace[:50],
    }


def api_run_events(project: str, run_id: str) -> dict:
    base = os.path.join(common.agent_spec_dir(project), "runs", run_id, "events.jsonl")
    events = []
    if not os.path.isfile(base):
        return {"run_id": run_id, "events": events}
    try:
        with open(base, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    events.append(json.loads(line))
                except ValueError:
                    continue
    except OSError:
        pass
    return {"run_id": run_id, "events": events}


def api_pricing(project: str) -> dict:
    path = os.path.join(common.agent_spec_dir(project), "pricing.json")
    data = common.read_json(path)
    if not data:
        data = {
            "active_preset": "placeholder",
            "as_of": "1970-01-01",
            "source": "default",
            "presets": {
                "placeholder": {
                    "input": 0,
                    "cache_read": 0,
                    "cache_write": 0,
                    "output": 0,
                }
            },
        }
    return data


def _run_doctor(project: str) -> dict:
    script = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "agent-spec-doctor.py")
    if not os.path.isfile(script):
        return {"ok": False, "checks": [{"id": "doctor", "status": "FAIL", "message": "doctor script missing", "fix": ""}]}
    try:
        proc = subprocess.run(
            [sys.executable, script, "--json"],
            cwd=project,
            capture_output=True,
            text=True,
            timeout=120,
        )
        if proc.returncode != 0 and not proc.stdout.strip():
            return {"ok": False, "checks": [{"id": "doctor", "status": "FAIL", "message": proc.stderr.strip()[:200], "fix": ""}]}
        return json.loads(proc.stdout)
    except (subprocess.TimeoutExpired, ValueError, OSError) as exc:
        return {"ok": False, "checks": [{"id": "doctor", "status": "FAIL", "message": str(exc), "fix": ""}]}


def _refresh_doctor(project: str) -> None:
    key = os.path.abspath(project)
    try:
        out = _run_doctor(project)
        with _doctor_lock:
            _doctor_cache[key] = (time.time(), out)
    finally:
        with _doctor_lock:
            _doctor_refreshing.discard(key)


def api_doctor(project: str, ttl: float = 60.0, wait: bool = True) -> dict:
    key = os.path.abspath(project)
    now = time.time()
    with _doctor_lock:
        hit = _doctor_cache.get(key)
        if hit and now - hit[0] < ttl:
            return hit[1]
        if hit or not wait:
            if key not in _doctor_refreshing:
                _doctor_refreshing.add(key)
                threading.Thread(target=_refresh_doctor, args=(project,), daemon=True).start()
            return hit[1] if hit else {"ok": True, "checks": [], "pending": True}
    out = _run_doctor(project)
    with _doctor_lock:
        _doctor_cache[key] = (time.time(), out)
    return out


def count_demo_seed(conn) -> int:
    try:
        return conn.execute("SELECT COUNT(*) FROM requests WHERE source = 'demo_seed'").fetchone()[0]
    except Exception:
        return 0


_HOOK_COVERAGE_CACHE: dict = {}
_hook_cov_lock = threading.Lock()


def _compute_hook_coverage(project: str) -> dict | None:
    try:
        from . import hook_logs
        entries = hook_logs.harvest(project)
        cov = hook_logs.coverage(entries, project)
        diag = hook_logs.diagnose(entries)
        cov.update(failing_now=diag["failing_now"], failing_events=diag["failing_events"],
                   action_needed=diag["action_needed"], fix=diag["fix"], invocations=diag["invocations"])
        return cov
    except Exception:
        return None


_hook_cov_refreshing: set = set()


def _refresh_hook_coverage(project: str) -> None:
    try:
        cov = _compute_hook_coverage(project)
        with _hook_cov_lock:
            _HOOK_COVERAGE_CACHE[project] = (time.time(), cov)
    finally:
        with _hook_cov_lock:
            _hook_cov_refreshing.discard(project)


def _hook_coverage(project: str, ttl: float = 60.0, wait: bool = True) -> dict | None:
    """Fired/registered hook events plus the known fix. The Cursor log can take seconds to
    parse across windows, and the status bar is on every page, so stale values are served
    while a background thread refreshes; when `wait=False`, even a cold cache refreshes
    asynchronously without blocking the HTTP request."""
    key = os.path.abspath(project)
    with _hook_cov_lock:
        hit = _HOOK_COVERAGE_CACHE.get(key)
        if hit and time.time() - hit[0] < ttl:
            return hit[1]
        if hit or not wait:
            if key not in _hook_cov_refreshing:
                _hook_cov_refreshing.add(key)
                threading.Thread(target=_refresh_hook_coverage, args=(key,), daemon=True).start()
            return hit[1] if hit else None
    cov = _compute_hook_coverage(key)
    with _hook_cov_lock:
        _HOOK_COVERAGE_CACHE[key] = (time.time(), cov)
    return cov


def warm_status(project: str) -> None:
    """Kick off background warm-up for hook coverage and doctor checks so /api/today and
    /api/status_bar respond immediately with populated data."""
    _hook_coverage(project, wait=False)
    api_doctor(project, wait=False)


def api_status_bar(project: str, conn, active_jobs: int = 0, wait: bool = False) -> dict:
    # 1. Graph freshness: the builder's own status file is the truth (graph_stats rows only
    # move on ingest, so they read "14d old" right after a rebuild).
    from . import health
    try:
        live_age = health.graph_health(project).get("age_s")
    except Exception:
        live_age = None
    graph_row = None if live_age is not None else conn.execute(
        "SELECT ts, age_s FROM graph_stats ORDER BY ts DESC LIMIT 1").fetchone()
    age_s = live_age or 0
    if graph_row:
        base_age = graph_row["age_s"] or 0
        try:
            ts_dt = datetime.strptime(graph_row["ts"][:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
            extra_s = max(0, int((datetime.now(timezone.utc) - ts_dt).total_seconds()))
            age_s = base_age + extra_s
        except Exception:
            age_s = base_age

    if age_s < 3600:
        graph_text = f"{max(1, age_s // 60)}m old"
    elif age_s < 86400:
        graph_text = f"{age_s // 3600}h old"
    else:
        graph_text = f"{age_s // 86400}d old"

    stale_graph = age_s > (7 * 86400)

    # 2. Hook dots
    hooks_file = os.path.join(project, ".cursor", "hooks.json")
    hooks_info = {
        "session_start": False,
        "pre_tool_use": False,
        "session_end": False,
        "git_reindex": False,
    }
    if os.path.isfile(hooks_file):
        try:
            hdata = common.read_json(hooks_file, {})
            hk = hdata.get("hooks", {})
            hooks_info["session_start"] = bool(hk.get("sessionStart"))
            hooks_info["pre_tool_use"] = bool(hk.get("preToolUse"))
            hooks_info["session_end"] = bool(hk.get("sessionEnd") or hk.get("stop"))
        except Exception:
            pass

    git_hooks_dir = os.path.join(project, ".git", "hooks")
    if os.path.isdir(git_hooks_dir):
        hooks_info["git_reindex"] = os.path.isfile(os.path.join(git_hooks_dir, "post-checkout"))
    else:
        hooks_info["git_reindex"] = True  # Not a git repo, so not missing

    # 3. Which registered hooks Cursor actually ran (from its own hook log, not hooks.json)
    hook_coverage = _hook_coverage(project, wait=wait)

    # 4. Doctor dot
    doc = api_doctor(project, wait=wait)
    doc_status = "checking" if doc.get("pending") else "ok"
    if not doc.get("ok"):
        checks = doc.get("checks", [])
        if any(c.get("status") == "FAIL" for c in checks):
            doc_status = "fail"
        elif any(c.get("status") == "WARN" for c in checks):
            doc_status = "warn"

    # 5. Snapshot health
    snap_path = os.path.join(common.agent_spec_dir(project), "SESSION-SNAPSHOT.md")
    snap_size = os.path.getsize(snap_path) if os.path.isfile(snap_path) else 0
    rotation_due = snap_size > 40 * 1024

    return {
        "graph": {
            "age_s": age_s,
            "text": graph_text,
            "stale": stale_graph,
        },
        "hooks": hooks_info,
        "hook_coverage": hook_coverage,
        "doctor": {
            "status": doc_status,
            "ok": doc_status == "ok",
        },
        "snapshot": {
            "size_bytes": snap_size,
            "rotation_due": rotation_due,
        },
        "active_jobs": active_jobs,
    }

