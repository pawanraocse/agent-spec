"""Local dashboard server (D-020, S-003): stdlib `http.server`, read-only JSON from platform.db.

Guards, in order, on every request: `Host` header must be loopback (DNS rebinding) -> 403;
non-GET method -> 405; per-launch token (cookie or `X-Agent-Spec-Token` header; `?token=` only on
`/` to seed the cookie) -> 401. The server binds 127.0.0.1 only and serves the v1 or v2 UI bundle
file, so there is no filesystem path to traverse. HTTP handlers are read-only; a background
thread runs incremental ingest (see `start_platform_sync`).
"""
from __future__ import annotations

import glob
import hmac
import html
import mimetypes
import json
import os
import time
import re
import secrets
import sqlite3
import sys
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

from . import agent_exec, automations, common, context_explorer_view, db, insights, observe, platform_data, retrieval, savings, showcase, skill_savings, audit_export, cursor_sessions, health, livetest_view, memory_view, mesh_view, mission, proposals, risk_view, session_compare, skill_effect, traces, transcript_sources, views

HERE = os.path.dirname(os.path.abspath(__file__))
UI_DIR = os.path.join(HERE, "ui")
UI_DIST = os.path.join(UI_DIR, "dist")
UI_DIST_INDEX = os.path.join(UI_DIST, "index.html")
COOKIE = "aspec_token"
TOKEN_HEADER = "X-Agent-Spec-Token"
LOOPBACK_HOSTS = ("127.0.0.1", "localhost")
CSP_V2 = ("default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
          "connect-src 'self'; img-src 'self' data: blob:; font-src 'self' data:; worker-src 'self' blob:; "
          "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
TABLES = ("requests", "steps", "subagent_runs", "events", "gate_events", "tasks", "memory_facts",
          "fact_injections", "experiences", "graph_stats", "quarantine_events")
MAX_LIMIT = 500
RUN_ID = re.compile(r"^/api/runs/([^/]+)$")
SESSION_ID = re.compile(r"^/api/sessions/([^/]+)$")
SESSION_CONTEXT = re.compile(r"^/api/sessions/([^/]+)/context$")
SESSION_GALAXY = re.compile(r"^/api/sessions/([^/]+)/galaxy$")
SESSION_EXPLAIN = re.compile(r"^/api/sessions/([^/]+)/explain-turn$")

RUN_EVENTS = re.compile(r"^/api/runs/([^/]+)/events$")
AGENT_STREAM = re.compile(r"^/api/agent/jobs/([^/]+)/stream$")
AGENT_CANCEL = re.compile(r"^/api/agent/jobs/([^/]+)/cancel$")
AGENT_MSG = re.compile(r"^/api/agent/sessions/([^/]+)/messages$")
WF_START = re.compile(r"^/api/workflows/([^/]+)/start$")
POST_MAX_BODY = 65536
PROMPT_MAX = 16384
CURSOR_SESSION_ID = re.compile(r"^/api/cursor/session/([^/]+)$")
REQUEST_ID = re.compile(r"^/api/requests/([^/]{1,400})$")
# H-044: ids taken from a URL path. They reach file paths (runs/<id>/events.jsonl, reviews/<id>.json)
# and cursor-agent argv (--resume <id>), so nothing but word characters, dots, colons and dashes,
# and never a leading dash or dot.
PATH_ID = re.compile(r"^[\w:][\w.:-]{0,159}$")
WORKFLOW_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")


def _argv_text(text: str) -> str:
    """H-044: a prompt is the last cursor-agent argument; one that starts with '-' would be
    parsed as an option. A leading space keeps it a positional argument and changes nothing
    the model reads."""
    return " " + text if text.startswith("-") else text
LIVE_POLL_S = 0.5
LIVE_MAX_S = 600  # a stream closes after this; EventSource reconnects from Last-Event-ID
LIVE_BATCH = 200


def _filters(params):
    return {k: _first(params, k) for k in ("session", "status", "skill", "source", "workspace", "since", "until", "q", "origin", "archived")
            if _first(params, k)}


def _offset(params) -> int:
    try:
        return max(0, int(_first(params, "offset") or 0))
    except (TypeError, ValueError):
        return 0


def _search_filters(params) -> dict:
    kinds = [k.strip() for k in (_first(params, "kind") or "").split(",") if k.strip()]
    return {"kinds": kinds, "path": _first(params, "path"), "since": _first(params, "since"),
            "session": _first(params, "session")}


NOT_INDEXED = {"query": "", "mode": "keyword", "hits": [], "related": [],
               "warnings": ["the project index is empty: wait for background ingest or run "
                            "`agent-spec-platform.py ingest index`"]}


def _search(project, conn, q):
    """PI-003: /api/search over the local index (read-only connection)."""
    text = (_first(q, "q") or "").strip()[:500]
    if not text:
        raise ApiError(400, "q is required")
    wanted = (_first(q, "repos") or "").strip()
    if wanted:
        return _search_repos(project, conn, text, wanted, q)
    if conn is None:
        return dict(NOT_INDEXED, query=text)
    return retrieval.search(conn, text, _search_filters(q), _limit(q, 10))


def _search_repos(project, conn, text, wanted, q):
    """`repos=all` or `repos=<id>,<id>`: the same query over each mesh repo's own index."""
    try:
        repos = retrieval.select_repos(project, wanted)
    except ValueError as exc:
        raise ApiError(400, str(exc))
    conns, warnings, opened = retrieval.open_repos(repos, conn)
    try:
        if not conns:
            return dict(NOT_INDEXED, query=text, warnings=warnings or NOT_INDEXED["warnings"], repos={})
        out = retrieval.search_repos(conns, text, _search_filters(q), _limit(q, 10))
    finally:
        for c in opened:
            c.close()
    out["warnings"] = warnings + out["warnings"]
    return out


# DV-012/DV-041/DV-050/DV-056: read routes that need the project as well as the connection.
PROJECT_ROUTES = {
    "/api/requests": lambda project, conn, q: traces.list_requests(project, conn, _filters(q), _limit(q, 50), _offset(q)),
    "/api/conversations": lambda project, conn, q: views.list_conversations(project, conn, _filters(q), _limit(q, 200), _offset(q)),
    "/api/coach/lag": lambda project, conn, q: traces.lag(project, conn, _first(q, "since")),
    "/api/context": lambda project, conn, q: traces.context_overview(project, conn),
    "/api/coach/issues": lambda project, conn, q: observe.coach_issues(project, conn),
    "/api/coach/phantoms": lambda project, conn, q: traces.phantom_report(project, conn),
    "/api/learning": lambda project, conn, q: observe.learning(project, conn, _limit(q, 10)),
    "/api/panels": lambda project, conn, q: observe.panels(project),
    "/api/catalog": lambda project, conn, q: observe.catalog(project, conn),
    "/api/automations": lambda project, conn, q: automations.overview(project),
    "/api/index-health": lambda project, conn, q: health.overview(project, conn),
    "/api/risk": lambda project, conn, q: risk_view.overview(project),
    "/api/skill-effectiveness": lambda project, conn, q: skill_effect.overview(project, conn),
    "/api/proposals": lambda project, conn, q: proposals.overview(project),
    "/api/mesh": lambda project, conn, q: mesh_view.overview(project, conn),
    "/api/mesh/query": lambda project, conn, q: _mesh_query(project, q),
    "/api/mesh/graph": lambda project, conn, q: mesh_view.graph(project),
    "/api/audit-export": lambda project, conn, q: _audit_export(project, conn, q),
    "/api/showcase": lambda project, conn, q: showcase.overview(project, conn),
    "/api/today": lambda project, conn, q: mission.overview(project, conn),
    "/api/compare": lambda project, conn, q: api_compare(project, conn, q),
    "/api/skill-savings": lambda project, conn, q: skill_savings.overview(project, conn, *traces.all_traces(project, conn)),
    "/api/savings/ledger": lambda project, conn, q: skill_savings.ledger(project, conn, *traces.all_traces(project, conn)),
    "/api/search": lambda project, conn, q: _search(project, conn, q),
    "/api/index": lambda project, conn, q: retrieval.index_status(conn) if conn is not None else {"ready": False, "by_kind": {}},
    "/api/search/repos": lambda project, conn, q: {"repos": [
        dict(r, indexed=fresh["indexed"], freshness=fresh)
        for r in retrieval.mesh_repos(project) for fresh in [retrieval.repo_freshness(r["path"], r["hub"])]]},
    "/api/signals": lambda project, conn, q: _signals(project, conn, q),
    "/api/livetest": lambda project, conn, q: livetest_view.overview(project),
    "/api/graph": lambda project, conn, q: _graph_overview(project, conn, q),
    "/api/graph/search": lambda project, conn, q: _graph_search(project, q),
    "/api/graph/node": lambda project, conn, q: _graph_node(project, q),
    "/api/transcripts": lambda project, conn, q: transcript_sources.overview(project, conn),
    "/api/cursor/workspaces": lambda project, conn, q: cursor_sessions.get_cursor_workspaces(project=project),
}


def _int_param(q, key: str, default: int, low: int, high: int) -> int:
    raw = _first(q, key)
    if raw is None or raw == "":
        return default
    try:
        val = int(raw)
    except (TypeError, ValueError):
        return default
    return max(low, min(val, high))


def _graph_overview(project, conn, q):
    inc = _first(q, "include") or "imports"
    if inc not in ("imports", "all"):
        raise ApiError(400, "invalid include parameter")
    return platform_data.api_graph(project, conn, include=inc)


def _graph_search(project, q):
    try:
        return platform_data.api_graph_search(
            project,
            _first(q, "q") or "",
            kind=_first(q, "kind") or "all",
            mode=_first(q, "mode") or "find",
            limit=_int_param(q, "limit", 30, 1, 50),
        )
    except ValueError as exc:
        raise ApiError(400, str(exc))


def _graph_node(project, q):
    file_arg = (_first(q, "file") or "").strip()
    if not file_arg:
        raise ApiError(400, "file is required")
    out = platform_data.api_graph_node(project, file_arg, depth=_int_param(q, "depth", 3, 1, 10))
    if out is None:
        raise ApiError(404, "node not found")
    return out


def _mesh_query(project, q):
    try:
        return mesh_view.query(project, _first(q, "file") or "")
    except ValueError as exc:
        raise ApiError(400, str(exc))


def _audit_export(project, conn, q):
    """P3-011: the sealed JSONL for one conversation, with its own verification."""
    sid = _first(q, "session")
    if not sid:
        raise ApiError(400, "session is required")
    if not PATH_ID.match(sid):  # H-044: the id becomes the download's filename
        raise ApiError(400, "invalid session id")
    rows = audit_export.build(project, conn, sid)
    if not rows:
        raise ApiError(404, "no traces for session %s" % sid)
    text = audit_export.to_jsonl(rows)
    return {"session_id": sid, "lines": len(rows), "verify": audit_export.verify(text), "jsonl": text,
            "filename": "agent-spec-audit-%s.jsonl" % sid[:36]}


def _signals(project, conn, q):
    from . import signals
    tid = _first(q, "trace")
    if not tid:
        raise ApiError(400, "trace is required")
    out = signals.for_request(project, conn, tid)
    if out is None:
        raise ApiError(404, "request not found")
    return out


def _csp() -> str:
    return CSP_V2



def _safe_dist_file(url_path: str):
    """Resolve a URL path under UI_DIST; None if outside the bundle or missing."""
    if not url_path.startswith("/"):
        return None
    rel = url_path.lstrip("/")
    if not rel or rel.startswith("..") or "/.." in rel:
        return None
    root = os.path.realpath(UI_DIST)
    full = os.path.realpath(os.path.join(UI_DIST, rel))
    if full != root and not full.startswith(root + os.sep):
        return None
    if os.path.isfile(full):
        return full
    return None


def _inject_token_meta(body: bytes, tok: str) -> bytes:
    text = body.decode("utf-8", errors="replace")
    tag = '<meta name="aspec-token" content="%s">' % html.escape(tok, quote=True)
    if "</head>" in text:
        text = text.replace("</head>", tag + "\n</head>", 1)
    else:
        text = tag + text
    return text.encode("utf-8")

class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def _limit(params, default: int = 100) -> int:
    try:
        value = int(params.get("limit", [default])[0])
    except (TypeError, ValueError):
        value = default
    return max(1, min(value, MAX_LIMIT))


def _first(params, key):
    values = params.get(key)
    return values[0] if values else None


def api_health(conn, params):
    rows = {t: conn.execute("SELECT COUNT(*) FROM %s" % t).fetchone()[0] for t in TABLES}
    return {"ok": True, "schema": db.schema_version(conn), "rows": rows}


def api_runs(conn, params):
    sql = ("SELECT r.request_id, r.session_id, r.ordinal, substr(r.prompt_redacted, 1, 200) AS prompt, "
           "r.status, r.source, r.started, r.finished, r.tokens_input, r.tokens_output, "
           "r.tokens_cache_read, r.tokens_estimated, r.cost_usd, r.workflow_id, "
           "(r.tokens_input + r.tokens_output + r.tokens_cache_read) AS tokens_total, "
           "(SELECT COUNT(*) FROM steps s WHERE s.request_id = r.request_id) AS step_count "
           "FROM requests r")
    args = []
    status = _first(params, "status")
    if status:
        sql += " WHERE r.status = ?"
        args.append(status)
    sql += " ORDER BY r.started DESC, r.request_id DESC LIMIT ?"
    args.append(_limit(params))
    return {"runs": [dict(r) for r in conn.execute(sql, args)]}


def api_run_detail(conn, run_id):
    if not PATH_ID.match(run_id or ""):
        raise ApiError(404, "run not found")
    detail = insights.run_detail(conn, run_id)
    if detail is None:
        raise ApiError(404, "run not found")
    return detail


def api_home(conn, params):
    return insights.home(conn)


def api_gaps(conn, params):
    return {"gaps": insights.gaps(conn, limit=_limit(params, 200))}


def api_savings(conn, params):
    try:
        return savings.savings(conn, savings.parse_weights(params))
    except savings.InvalidWeight as exc:
        raise ApiError(400, str(exc))


def api_sessions(conn, params):
    return {"sessions": savings.sessions(conn, _limit(params))}


def api_session_detail(conn, session_id, project=None):
    if not PATH_ID.match(session_id or ""):
        raise ApiError(404, "session not found")
    detail = insights.session_detail(conn, session_id, project=project)
    if detail is None and project:
        detail = views.session_from_traces(project, conn, session_id)
    if detail is None:
        raise ApiError(404, "session not found")
    if project:
        detail["session_savings"] = views.session_savings(project, conn, session_id)
    return detail


def api_compare(project, conn, params):
    """PI-010: two conversations side by side (session_compare.compare)."""
    a, b = _first(params, "a"), _first(params, "b")
    if not a or not b:
        raise ApiError(400, "compare needs a and b (session ids)")
    try:
        return session_compare.compare(project, conn, a, b)
    except LookupError as exc:
        raise ApiError(404, str(exc))


def api_cursor_session(conn, composer_id, project=None):
    if not PATH_ID.match(composer_id or ""):
        raise ApiError(404, "cursor session not found")
    detail = cursor_sessions.get_cursor_session_detail(composer_id, project=project)
    if not detail:
        raise ApiError(404, "cursor session not found")
    return detail


ROUTES = {"/api/health": api_health, "/api/runs": api_runs,
          "/api/savings": api_savings, "/api/sessions": api_sessions,
          "/api/home": api_home, "/api/gaps": api_gaps}


CONSOLE_HINT = ("No agent backend found: install cursor-agent (curl https://cursor.com/install -fsS | bash) "
                "or start Ollama with a chat model (ollama pull qwen3:4b). "
                "Set AGENT_SPEC_CONSOLE=0 to disable the console.")


def console_status() -> dict:
    """The Agent Console is enabled whenever a local Ollama backend or cursor-agent is available
    (Ollama preferred when reachable unless AGENT_SPEC_CONSOLE=1). AGENT_SPEC_CONSOLE=0 turns it off."""
    flag = os.environ.get("AGENT_SPEC_CONSOLE")
    b = agent_exec.backend()
    enabled = flag != "0" and b["kind"] is not None
    return {"enabled": enabled, "backend": b["kind"], "models": b["models"], "default_model": b["default_model"],
            "model_labels": b.get("model_labels") or {}, "endpoint": b["url"], "hint": None if enabled else CONSOLE_HINT}


def make_handler(project: str, token: str | None):
    job_registry = agent_exec.JobRegistry(project)
    class Handler(BaseHTTPRequestHandler):
        server_version = "agent-spec-dashboard"
        sys_version = ""

        def log_message(self, fmt, *args):  # request lines carry `?token=`; never log them
            return

        # ---- guards -------------------------------------------------------------------------
        def _host_ok(self) -> bool:
            host = (self.headers.get("Host") or "").strip().lower()
            name, _, port = host.partition(":")
            if name not in LOOPBACK_HOSTS:
                return False
            return not port or port == str(self.server.server_address[1])

        def _token_ok(self, allow_query: bool, query) -> bool:
            if not token:
                return True
            candidates = [self.headers.get(TOKEN_HEADER) or ""]
            jar = SimpleCookie()
            try:
                jar.load(self.headers.get("Cookie") or "")
            except Exception:
                pass
            if COOKIE in jar:
                candidates.append(jar[COOKIE].value)
            if allow_query:
                candidates.append(_first(query, "token") or "")
            return any(c and hmac.compare_digest(c.encode(), token.encode()) for c in candidates)

        # ---- responses ----------------------------------------------------------------------
        def _send(self, status, body: bytes, ctype, extra=None):
            try:
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Connection", "close")
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Content-Security-Policy", _csp())
                self.send_header("Referrer-Policy", "no-referrer")
                for key, value in (extra or {}).items():
                    self.send_header(key, value)
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def _json(self, status, payload):
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self._send(status, body, "application/json; charset=utf-8")

        # ---- dispatch -----------------------------------------------------------------------
        def _reject_method(self):
            if not self._host_ok():
                return self._json(403, {"error": "forbidden host"})
            self.send_response(405)
            self.send_header("Allow", "GET")
            self.send_header("Content-Length", "0")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", _csp())
            self.end_headers()

        ALLOW_POST = frozenset(("/api/agent/sessions", "/api/automations", "/api/index-health", "/api/risk", "/api/risk/settings", "/api/proposals", "/api/mesh", "/api/livetest", "/api/memory", "/api/transcripts"))

        def _read_body(self) -> bytes:
            length = int(self.headers.get("Content-Length") or "0")
            if length < 0:  # H-044: rfile.read(-1) would read until the client hangs up
                raise ApiError(400, "invalid content-length")
            if length > POST_MAX_BODY:
                raise ApiError(413, "body too large")
            return self.rfile.read(length) if length else b""

        def _origin_ok(self) -> bool:
            origin = self.headers.get("Origin") or ""
            if not origin:
                return True
            port = self.server.server_address[1]
            allowed = "http://127.0.0.1:%d" % port
            return origin == allowed or origin == "http://localhost:%d" % port

        def do_POST(self):
            if not self._host_ok():
                return self._json(403, {"error": "forbidden host"})
            parts = urlsplit(self.path)
            path = parts.path
            if path not in self.ALLOW_POST and not AGENT_MSG.match(path) and not AGENT_CANCEL.match(path) and not WF_START.match(path) and not SESSION_EXPLAIN.match(path):
                return self._reject_method()
            if not self._origin_ok():
                return self._json(403, {"error": "forbidden origin"})
            if token and not self.headers.get(TOKEN_HEADER):
                return self._json(401, {"error": "missing or invalid token"})
            if self.headers.get("Content-Type", "").split(";")[0].strip().lower() != "application/json":
                return self._json(415, {"error": "content-type must be application/json"})
            if token and not hmac.compare_digest((self.headers.get(TOKEN_HEADER) or "").encode(), token.encode()):
                return self._json(401, {"error": "missing or invalid token"})
            try:
                raw = self._read_body()
                body = json.loads(raw.decode("utf-8") or "{}")
            except (ValueError, ApiError) as exc:
                if isinstance(exc, ApiError):
                    return self._json(exc.status, {"error": exc.message})
                return self._json(400, {"error": "invalid json"})
            if path == "/api/automations":
                # HA-006: the panel's switch. Same loopback, origin and token guards as every POST.
                if not isinstance(body.get("enabled"), bool):
                    return self._json(400, {"error": "enabled must be true or false"})
                try:
                    return self._json(200, automations.set_enabled(project, str(body.get("id") or ""), body["enabled"]))
                except ValueError as exc:
                    return self._json(400, {"error": str(exc)})
            if path == "/api/mesh":
                # P3-007: add or remove a mesh member; runs graphify-mesh.py, logged as mesh-add/remove.
                try:
                    result = mesh_view.change(project, str(body.get("action") or ""), str(body.get("path") or ""),
                                              str(body.get("repo_id") or ""))
                except ValueError as exc:
                    return self._json(400, {"error": str(exc)})
                return self._json(200, dict(result, mesh=mesh_view.overview(project, None)))
            if path == "/api/transcripts":
                # Add or remove a ~/.cursor/projects folder (e.g. copied from another machine);
                # add ingests its transcripts, remove drops them; logged in automation.jsonl.
                try:
                    result = transcript_sources.change(project, body)
                except ValueError as exc:
                    return self._json(400, {"error": str(exc)})
                return self._json(200, dict(result, sources=transcript_sources.overview(project, None)))
            if path == "/api/memory":
                # Add, edit (supersede), forget or prune facts through agent-spec-memory.py; audited.
                try:
                    result = memory_view.change(project, body)
                except ValueError as exc:
                    return self._json(400, {"error": str(exc)})
                # The refreshed listing carries injection counts too, or the page's "Injected
                # into chats" total drops to 0 after every add, edit or prune preview.
                try:
                    conn = self._open()
                except ApiError:
                    conn = None
                try:
                    listing = memory_view.overview(project, conn)
                finally:
                    if conn is not None:
                        conn.close()
                return self._json(200, dict(result, memory=listing))
            if path == "/api/proposals":
                # PI-009: approve / reject / promote / deprecate one proposal; audited in proposals.jsonl.
                try:
                    result = proposals.decide(project, str(body.get("kind") or ""), str(body.get("id") or ""),
                                              str(body.get("decision") or ""))
                except ValueError as exc:
                    return self._json(400, {"error": str(exc)})
                return self._json(200, dict(result, proposals=proposals.overview(project)))
            if path == "/api/risk/settings":
                # "What gets blocked": which rules block and the gated-file list. Same guards as /api/risk.
                try:
                    result = risk_view.set_settings(project, body.get("set") or {})
                except ValueError as exc:
                    return self._json(400, {"error": str(exc)})
                return self._json(200, dict(result, risk=risk_view.overview(project)))
            if path == "/api/risk":
                # H-030: approve or deny one blocked tier-3 action. The approval is used once by
                # the agent's retry; every decision is a row in metrics/risk.jsonl (P3-012).
                try:
                    result = risk_view.decide(project, str(body.get("key") or ""), str(body.get("decision") or ""))
                except ValueError as exc:
                    return self._json(400, {"error": str(exc)})
                return self._json(200, dict(result, risk=risk_view.overview(project)))
            if path == "/api/search/repos/rebuild":
                # H-078: rebuild one mesh repo's Ask index; logged as an index-rebuild automation row.
                try:
                    result = retrieval.rebuild_repo(project, str(body.get("repo_id") or ""))
                except ValueError as exc:
                    return self._json(400, {"error": str(exc)})
                return self._json(200 if result["ok"] else 500, result)
            if path == "/api/index-health":
                # H-020: Rebuild graph / Refresh mesh. Same guards as /api/automations; each run
                # is written to automation.jsonl so the Automations panel shows it.
                try:
                    result = health.run_action(project, str(body.get("action") or ""))
                except ValueError as exc:
                    return self._json(400, {"error": str(exc)})
                return self._json(200, dict(result, health=health.overview(project, None)))
            if path == "/api/livetest":
                # Live test matrix (bin/agent-spec-livetest.py), one run at a time, in the background.
                try:
                    result = livetest_view.start(project, body)
                except ValueError as exc:
                    return self._json(400, {"error": str(exc)})
                return self._json(200 if result.get("ok") else 409, dict(result, live=livetest_view.overview(project)))
            if (ex := SESSION_EXPLAIN.match(path)):
                sid = unquote(ex.group(1))
                if not PATH_ID.match(sid):
                    return self._json(400, {"error": "invalid session id"})
                turn_val = body.get("turn")
                if isinstance(turn_val, bool) or not isinstance(turn_val, int) or turn_val < 0 or turn_val > 500:
                    return self._json(400, {"error": "turn must be an integer between 0 and 500"})
                try:
                    conn = self._open()
                except (sqlite3.Error, ApiError):
                    conn = None
                try:
                    payload = context_explorer_view.explain_turn(project, conn, sid, turn_val)
                except ValueError as exc:
                    return self._json(404, {"error": str(exc)})
                finally:
                    if conn is not None:
                        conn.close()
                if payload is None:
                    return self._json(404, {"error": "session not found"})
                return self._json(200, payload)
            if path == "/api/agent/sessions" or AGENT_MSG.match(path) or AGENT_CANCEL.match(path) or WF_START.match(path):
                # H-044: starting a workflow launches cursor-agent too, so it obeys the same switch.
                if not console_status()["enabled"]:
                    return self._json(404, {"ok": False, "error": "console_frozen", "hint": CONSOLE_HINT})
            model_args = []
            if body.get("model"):
                if not isinstance(body["model"], str) or not agent_exec.MODEL_RE.match(body["model"]):
                    return self._json(400, {"error": "invalid model"})
                model_args = ["--model", body["model"]]
            if path == "/api/agent/sessions":
                prompt = str(body.get("prompt") or "")
                if len(prompt) > PROMPT_MAX:
                    return self._json(413, {"error": "prompt too large"})
                if not prompt.strip():
                    return self._json(400, {"error": "prompt required"})
                mode = body.get("mode", "ask")
                if mode not in ("ask", "plan", "agent"):
                    return self._json(400, {"error": "invalid mode"})
                prompt = _argv_text(prompt)
                argv = ["-p", "--mode", mode, "--output-format", "stream-json", "--stream-partial-output",
                        "--trust", "--workspace", project, prompt] if mode in ("ask", "plan") else [
                    "-p", "--output-format", "stream-json", "--stream-partial-output", "--trust",
                    "--workspace", project, prompt]
                argv = argv[:-1] + model_args + argv[-1:]
                if mode == "agent" and not body.get("confirm"):
                    return self._json(400, {"error": "confirm required for agent mode"})
                job_id = common.ulid()
                result = job_registry.launch(job_id, argv, project)
                if not result.get("ok"):
                    status = 429 if result.get("error") == "too_many_jobs" else 503
                    return self._json(status, result)
                return self._json(200, result)
            if (m := AGENT_MSG.match(path)):
                chat_id = m.group(1)
                if not PATH_ID.match(chat_id):
                    return self._json(400, {"error": "invalid chat id"})
                prompt = str(body.get("prompt") or "")
                if len(prompt) > PROMPT_MAX:
                    return self._json(413, {"error": "prompt too large"})
                if not prompt.strip():
                    return self._json(400, {"error": "prompt required"})
                argv = ["-p", "--resume", chat_id, "--output-format", "stream-json", "--stream-partial-output",
                        "--trust", "--workspace", project] + model_args + [_argv_text(prompt)]
                job_id = common.ulid()
                result = job_registry.launch(job_id, argv, project)
                return self._json(200 if result.get("ok") else 503, result)
            if (c := AGENT_CANCEL.match(path)):
                return self._json(200, job_registry.cancel(c.group(1)))
            if (w := WF_START.match(path)):
                wf = w.group(1)
                inp = str(body.get("input") or "")
                if not WORKFLOW_NAME.match(wf):
                    return self._json(400, {"error": "invalid workflow name"})
                if len(inp) > PROMPT_MAX:
                    return self._json(413, {"error": "input too large"})
                prompt = "/agent-spec-hub-runner %s %s" % (wf, inp)
                argv = ["-p", "--approve-mcps", "--output-format", "stream-json", "--trust",
                        "--workspace", project, prompt]
                job_id = common.ulid()
                result = job_registry.launch(job_id, argv, project)
                return self._json(200 if result.get("ok") else 503, {"ok": result.get("ok"), "job_id": job_id,
                                                                  "copy_command": prompt, **result})
            return self._json(404, {"error": "not found"})

        do_PUT = do_DELETE = do_PATCH = _reject_method

        def do_GET(self):
            if not self._host_ok():
                return self._json(403, {"error": "forbidden host"})
            parts = urlsplit(self.path)
            query = parse_qs(parts.query)
            path = parts.path
            if re.search(r"(?:^|/)\.\.|%2e%2e", path, re.I):
                if not self._token_ok(False, query):
                    return self._json(401, {"error": "missing or invalid token"})
                return self._json(404, {"error": "not found"})
            if path in ("/", "/index.html"):
                return self._index(query)
            dist_file = _safe_dist_file(path)
            if dist_file is not None:
                if not self._token_ok(False, query):
                    return self._json(401, {"error": "missing or invalid token"})
                return self._dist_file(dist_file)
            if not path.startswith("/api/"):
                if not self._token_ok(False, query):
                    return self._json(401, {"error": "missing or invalid token"})
                return self._index(query)
            if not self._token_ok(False, query):
                return self._json(401, {"error": "missing or invalid token"})
            if path == "/api/live":
                return self._live_stream(query)
            if path == "/api/agent/status":
                return self._json(200, console_status())
            stream = AGENT_STREAM.match(path)
            if stream:
                return self._agent_stream(stream.group(1))
            sc_match = SESSION_CONTEXT.match(path)
            sg_match = SESSION_GALAXY.match(path)
            if path in PROJECT_ROUTES or REQUEST_ID.match(path) or sc_match or sg_match:
                def _run_project_route(c):
                    if path in PROJECT_ROUTES:
                        return PROJECT_ROUTES[path](project, c, query)
                    if sg_match:  # H-080: the chat's context galaxy
                        sid = unquote(sg_match.group(1))
                        if not PATH_ID.match(sid):
                            raise ApiError(400, "invalid session id")
                        res = views.session_galaxy(project, c, sid)
                        if res is None:
                            raise ApiError(404, "session not found")
                        return res
                    if sc_match:
                        sid = unquote(sc_match.group(1))
                        if not PATH_ID.match(sid):
                            raise ApiError(400, "invalid session id")
                        try:
                            raw_cap = int(_first(query, "node_cap") or 1200)
                        except (TypeError, ValueError):
                            raw_cap = 1200
                        node_cap = max(50, min(2000, raw_cap))
                        res = context_explorer_view.build(project, c, sid, node_cap=node_cap)
                        if res is None:
                            raise ApiError(404, "session not found")
                        return res
                    res = views.request_detail(project, c, unquote(REQUEST_ID.match(path).group(1)))
                    if res is None:
                        raise ApiError(404, "request not found")
                    return res

                try:
                    conn = self._open()
                except (sqlite3.Error, ApiError):
                    conn = None  # hook traces still come from events.jsonl
                try:
                    try:
                        payload = _run_project_route(conn)
                    except sqlite3.Error:
                        # Retry without SQLite if the db locked mid-query so the socket never drops.
                        if conn is None:
                            return self._json(503, {"error": "database unavailable; retry shortly"})
                        try:
                            conn.close()
                        except sqlite3.Error:
                            pass
                        conn = None
                        try:
                            payload = _run_project_route(None)
                        except sqlite3.Error:
                            return self._json(503, {"error": "database unavailable; retry shortly"})
                    except ApiError as exc:
                        return self._json(exc.status, {"error": exc.message})
                finally:
                    if conn is not None:
                        conn.close()
                return self._json(200, payload)
            handler = ROUTES.get(path)
            run = RUN_ID.match(path)
            session = SESSION_ID.match(path)
            c_session = CURSOR_SESSION_ID.match(path)
            if (handler is None and run is None and session is None and c_session is None
                    and path not in ("/api/memory", "/api/experiences", "/api/gates", "/api/health/doctor", "/api/status_bar")
                    and not RUN_EVENTS.match(path)):
                return self._json(404, {"error": "not found"})
            try:
                conn = self._open()
                try:
                    if path == "/api/status_bar":
                        payload = platform_data.api_status_bar(project, conn, job_registry.active_count())
                    elif path == "/api/memory":
                        payload = memory_view.overview(project, conn)
                    elif path == "/api/experiences":
                        payload = platform_data.api_experiences(conn)
                    elif path == "/api/gates":
                        payload = platform_data.api_gates(project)
                    elif path == "/api/health/doctor":
                        payload = platform_data.api_doctor(project)
                    elif (rev := RUN_EVENTS.match(path)):
                        if not PATH_ID.match(rev.group(1)):
                            raise ApiError(404, "run not found")
                        payload = platform_data.api_run_events(project, rev.group(1))
                    elif session is not None:
                        payload = api_session_detail(conn, session.group(1), project)
                    elif c_session is not None:
                        payload = api_cursor_session(conn, c_session.group(1), project=project)
                    elif path == "/api/gaps":
                        payload = {"gaps": insights.gaps(conn, limit=_limit(query, 200), project=project)}
                    elif handler is not None:
                        payload = handler(conn, query)
                    else:
                        payload = api_run_detail(conn, run.group(1))
                finally:
                    conn.close()
            except ApiError as exc:
                return self._json(exc.status, {"error": exc.message})
            except sqlite3.Error:
                return self._json(503, {"error": "database unavailable; background ingest runs on "
                                                 "serve — retry shortly or run ingest"})
            self._json(200, payload)

        def _agent_stream(self, job_id):
            """Server-Sent Events for one Agent Console job (session, message, tool, done frames).
            Loopback + token guards already ran; the job id is only a registry key."""
            if job_registry.get(job_id) is None:
                return self._json(404, {"error": "job not found"})
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", _csp())
            self.end_headers()
            try:
                for frame in job_registry.iter_sse(job_id):
                    self.wfile.write(frame.encode("utf-8"))
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                pass  # the browser closed the stream; the job keeps running and is still traced

        def _live_stream(self, query):
            """DV-013: Server-Sent Events tail of events.jsonl. Loopback + token guards already ran.
            Resumes from `Last-Event-ID` or `?offset=`; default is the current end of file."""
            path = traces.events_path(project)
            resume = self.headers.get("Last-Event-ID") or _first(query, "offset")
            try:
                offset = int(resume) if resume is not None else os.path.getsize(path)
            except (TypeError, ValueError, OSError):
                offset = 0
            try:
                max_s = min(float(_first(query, "max_s") or LIVE_MAX_S), LIVE_MAX_S)
            except ValueError:
                max_s = LIVE_MAX_S
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", _csp())
            self.end_headers()
            import time as _time
            started = last_beat = _time.monotonic()
            try:
                self.wfile.write(b"retry: 2000\nevent: hello\ndata: {\"offset\": %d}\n\n" % offset)
                self.wfile.flush()
                while _time.monotonic() - started < max_s:
                    rows, new_offset = traces.read_events(path, offset)
                    if new_offset != offset or rows:
                        for i in range(0, len(rows), LIVE_BATCH) or [0]:
                            chunk = rows[i:i + LIVE_BATCH]
                            body = json.dumps({"rows": chunk, "offset": new_offset}, separators=(",", ":"))
                            self.wfile.write(("id: %d\nevent: rows\ndata: %s\n\n" % (new_offset, body)).encode())
                        self.wfile.flush()
                        offset = new_offset
                    elif _time.monotonic() - last_beat > 15:
                        self.wfile.write(b": keep-alive\n\n")
                        self.wfile.flush()
                        last_beat = _time.monotonic()
                    _time.sleep(LIVE_POLL_S)
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
            self.close_connection = True

        def _open(self):
            path = db.db_path(project)
            if not os.path.isfile(path):
                raise ApiError(503, "no platform db; run: agent-spec-platform.py init")
            return db.connect(path, readonly=True)

        def _dist_file(self, path: str):
            try:
                with open(path, "rb") as fh:
                    body = fh.read()
            except OSError:
                return self._json(404, {"error": "asset missing"})
            ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
            self._send(200, body, ctype)

        def _index(self, query):
            if not self._token_ok(True, query):
                return self._json(401, {"error": "missing or invalid token"})
            try:
                with open(UI_DIST_INDEX, "rb") as fh:
                    body = fh.read()
            except OSError:
                return self._json(404, {"error": "ui missing; build with: (cd ui-src && npm run build)"})
            if token:
                body = _inject_token_meta(body, token)
                cookie = "%s=%s; HttpOnly; SameSite=Strict; Path=/" % (COOKIE, token)
                return self._send(200, body, "text/html; charset=utf-8", {"Set-Cookie": cookie})
            self._send(200, body, "text/html; charset=utf-8")

    return Handler


class _DashboardServer(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128

    def handle_error(self, request, client_address):
        exc = sys.exc_info()[1]
        if isinstance(exc, (BrokenPipeError, ConnectionResetError)):
            return
        super().handle_error(request, client_address)


def make_server(project: str, host: str = "127.0.0.1", port: int = 8765, token=None, require_token: bool = True):
    """Return `(server, token)`. Refuses any bind address other than loopback."""
    if host not in LOOPBACK_HOSTS:
        raise ValueError("refusing to bind %r: the dashboard is loopback-only" % host)
    token = (token or secrets.token_urlsafe(32)) if require_token else None
    server = _DashboardServer(("127.0.0.1", port), make_handler(project, token))
    return server, token


# Inputs each fast source reads, as globs under `.agent-spec/` (keep in step with ingest.py).
# A change to any match, or a match appearing or vanishing, re-ingests the fast sources.
_LIVE_INPUTS = {
    "events": ("metrics/events.jsonl",),
    "memory": ("memory/facts/*.md", "memory/facts/facts/*.md", "team-facts/*.md", "team-facts/facts/*.md",
               "metrics/receipts/*.json", "metrics/injections.jsonl", "memory/links.json"),
    "graph": ("graph/stats-history.jsonl",),
    "gates": ("sdlc/STATE.json", "pipeline/*/STATE.json"),
    "runs": ("runs/*/run.json", "runs/*/result.json", "runs/*/events.jsonl"),
    "experiences": ("experience.jsonl",),
    "quarantine": ("metrics/quarantine.jsonl",),
}
FAST_LIVE = list(_LIVE_INPUTS)
_SYNC_WARNED: set[str] = set()


def _source_fingerprint(project: str) -> tuple:
    """Stat-only snapshot of every fast-source input (`_LIVE_INPUTS`); reads no file contents."""
    spec = common.agent_spec_dir(project)
    parts = []
    for patterns in _LIVE_INPUTS.values():
        for pattern in patterns:
            entries = []
            for path in sorted(glob.glob(os.path.join(spec, *pattern.split("/")))):
                try:
                    st = os.stat(path)
                except OSError:
                    continue
                entries.append((os.path.relpath(path, spec), st.st_mtime_ns, st.st_size))
            parts.append((pattern, tuple(entries)))
    return tuple(parts)


def _warn_once(key: str, message: str) -> None:
    if key not in _SYNC_WARNED:
        _SYNC_WARNED.add(key)
        print("warning: " + message, file=sys.stderr)


def _ingest_failsoft(project: str, what: list[str]) -> None:
    """Incremental ingest for the dashboard. Errors never stop the server; each source warns once."""
    try:
        from . import ingest
        for name, res in ingest.run(project, what).items():
            if res.get("errors"):
                _warn_once(name, "dashboard sync %s reported %s error(s)" % (name, res["errors"]))
    except Exception as exc:  # noqa: BLE001 — unreadable files or a busy db must never stop the server
        _warn_once(type(exc).__name__, "dashboard sync failed (%s): %s" % (type(exc).__name__, exc))


def start_platform_sync(project: str, every: float = 60.0):
    """Background loop: watch `.agent-spec/` for live changes and run incremental ingest.

    Fast project sources (`FAST_LIVE`, ~100 ms) re-ingest within `AGENT_SPEC_SERVE_WATCH_S` s
    (default 5) of a change to an input on disk, and on every `every` s pass as a fallback, so the
    SQLite DB shows new facts, events, receipts, graph stats, runs and gates almost at once. Slower
    sources run on calmer cadences so idle repos do not thrash CPU or hold SQLite write locks:
    `traces` and `transcripts` every `every` s, `index` after a fast-source change or every
    5 x `every` s.
    `AGENT_SPEC_SERVE_INGEST=0` skips ingest (hook backfill only).
    `AGENT_SPEC_HOOK_LOG_BACKFILL=0` skips hook backfill."""
    import threading
    from . import hook_logs

    hook_on = os.environ.get("AGENT_SPEC_HOOK_LOG_BACKFILL", "1") != "0"
    ingest_on = os.environ.get("AGENT_SPEC_SERVE_INGEST", "1") != "0"
    if not hook_on and not ingest_on:
        return None
    try:
        watch_every = max(0.5, float(os.environ.get("AGENT_SPEC_SERVE_WATCH_S", "5")))
    except ValueError:
        watch_every = 5.0

    package = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    events = os.path.join(common.agent_spec_dir(project), "metrics", "events.jsonl")

    def loop():
        hook = hook_logs.load_hook(project, package) if hook_on else None

        def backfill():
            if hook:
                try:
                    hook_logs.backfill(hook_logs.harvest(project), events, hook)
                except Exception:  # noqa: BLE001 — a log we cannot parse must never stop the server
                    pass

        # Taken before the first ingest: whatever backfill appends is caught on the first tick.
        last_fp = _source_fingerprint(project) if ingest_on else None
        dirty = False
        if ingest_on:
            # Populate fast live views + traces immediately on bind before slower index/transcripts.
            _ingest_failsoft(project, FAST_LIVE + ["traces"])
        # Warm doctor right away in its own thread; warm hook coverage right after backfill
        # so hook_logs._PARSE_CACHE is populated once instead of parsed by two threads.
        platform_data.api_doctor(project, wait=False)
        backfill()
        platform_data.warm_status(project)
        if ingest_on:
            _ingest_failsoft(project, ["transcripts", "index"])
        last_full = last_index = time.monotonic()
        while True:
            time.sleep(min(watch_every, every))
            now = time.monotonic()
            full = now - last_full >= every
            if ingest_on:
                fp = _source_fingerprint(project)
                changed, last_fp = fp != last_fp, fp
                dirty = dirty or changed
                if changed and not full:
                    _ingest_failsoft(project, FAST_LIVE)
            if not full:
                continue
            backfill()
            if ingest_on:
                # Fast sources run on every full pass too, so an input `_LIVE_INPUTS` misses still
                # lands within `every` s, as it did before the watcher.
                todo = FAST_LIVE + ["traces", "transcripts"]
                if dirty or now - last_index >= 5 * every:
                    todo.append("index")
                    last_index, dirty = now, False
                _ingest_failsoft(project, todo)
            last_full = now

    t = threading.Thread(target=loop, name="platform-sync", daemon=True)
    t.start()
    return t


def ensure_db(project: str) -> None:
    """Create or migrate the schema before the first request. The platform-sync ingest
    would create it too, but a page opened straight after `--register` raced it and read a
    database with no tables."""
    try:
        db.open_ready(db.db_path(project)).close()
    except Exception as exc:  # noqa: BLE001 — a read-only checkout still serves the hook log
        print("warning: platform db not ready: %s" % exc, file=sys.stderr)


def main(args) -> int:
    project = common.find_project(getattr(args, "project", None))
    ensure_db(project)
    start_platform_sync(project)
    no_token = bool(getattr(args, "no_token", False))
    token = None if no_token else (getattr(args, "token", None) or os.environ.get("AGENT_SPEC_TOKEN"))
    try:
        server, token = make_server(project, args.host, args.port, token=token, require_token=not no_token)
    except (OSError, ValueError) as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 1
    port = server.server_address[1]
    if token:
        url = "http://127.0.0.1:%d/?token=%s" % (port, token)
        mode = "read-only, loopback"
    else:
        url = "http://127.0.0.1:%d/" % port
        mode = "loopback, no token"
    print("agent-spec dashboard (%s): %s  (Ctrl-C to stop)" % (mode, url), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0
