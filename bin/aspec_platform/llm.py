"""Answer model for the dashboard: Cursor first, the local Ollama as the fallback. Stdlib only.

Ask and the turn explainer write prose from facts the code already measured; this module picks
who writes it. `AGENT_SPEC_LLM` chooses the chain:

    unset | auto        cursor-agent (when installed and logged in), then the local Ollama
    cursor[:<model>]    cursor-agent with that model, then the local Ollama
    ollama:<model>      the local Ollama only, pinned to that model
    none                no model answers; the dashboard shows sources and a Cursor prompt

Embeddings never go through Cursor: it exposes no embedding endpoint, so vectors stay on the
local Ollama (`AGENT_SPEC_EMBED`) or the index falls back to keyword search.

cursor-agent runs in ask mode (read-only) from an empty scratch directory, so it neither reads
the workspace nor fires the project's hooks (an Ask must not show up as a new conversation).
Everything sent to it passes through `redact.redact` first, since it leaves the machine. A
failure such as an exhausted plan marks Cursor unavailable for COOLDOWN_S, so each later
question goes straight to Ollama instead of paying for the same failure again.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import threading
import time

from . import ollama, redact

CURSOR_TIMEOUT_S = 120.0
COOLDOWN_S = 600.0
_CLI_TTL_S = 300.0
_MODEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/\[\]=,-]{0,79}$")
_lock = threading.Lock()
_state: dict = {"cli": None, "cli_at": 0.0, "down_until": 0.0, "down_reason": None}


class LLMError(RuntimeError):
    pass


def spec() -> tuple[str, str | None]:
    """(provider, model) from AGENT_SPEC_LLM; provider is auto, cursor, ollama or none."""
    raw = (os.environ.get("AGENT_SPEC_LLM") or "").strip()
    if not raw or raw == "auto":
        return "auto", None
    if raw == "none":
        return "none", None
    provider, _, model = raw.partition(":")
    if provider in ("cursor", "ollama"):
        return provider, (model or None)
    return "none", None


def cursor_cli() -> str | None:
    """The cursor-agent binary, cached. AGENT_SPEC_CURSOR_CLI pins a path ('' or a missing file: none)."""
    pinned = os.environ.get("AGENT_SPEC_CURSOR_CLI")
    if pinned is not None:
        return pinned if pinned and os.path.isfile(pinned) and os.access(pinned, os.X_OK) else None
    now = time.monotonic()
    with _lock:
        if _state["cli_at"] and now - _state["cli_at"] < _CLI_TTL_S:
            return _state["cli"]
    from . import agent_exec  # late: agent_exec imports the job machinery
    cli = agent_exec._cursor_cli()
    with _lock:
        _state.update(cli=cli, cli_at=now)
    return cli


def cursor_wanted() -> bool:
    return spec()[0] in ("auto", "cursor")


def cursor_down() -> str | None:
    """The reason Cursor is skipped right now, or None when it may be tried."""
    with _lock:
        if time.monotonic() < _state["down_until"]:
            return _state["down_reason"]
    return None


def _mark_down(reason: str) -> None:
    with _lock:
        _state.update(down_until=time.monotonic() + COOLDOWN_S, down_reason=reason)


def reset() -> None:
    """Forget the cached binary and any cooldown (tests, and after `cursor-agent login`)."""
    with _lock:
        _state.update(cli=None, cli_at=0.0, down_until=0.0, down_reason=None)


def _short_error(text: str) -> str:
    text = (text or "").strip()
    if re.search(r"usage limit", text, re.I):
        return "Cursor usage limit reached"
    if re.search(r"not logged in|login required|authenticat", text, re.I):
        return "cursor-agent is not logged in (run: cursor-agent login)"
    line = next((ln for ln in text.splitlines() if ln.strip()), "no output")
    return line.strip()[:160]


def _parse_cursor_output(out: str) -> str:
    """`--output-format json` prints one result object; tolerate plain text from older builds."""
    out = (out or "").strip()
    for line in reversed(out.splitlines()):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if obj.get("is_error"):
            raise LLMError(_short_error(str(obj.get("result") or obj.get("error") or "")))
        return str(obj.get("result") or "").strip()
    return out


def cursor_complete(system: str, user: str, model: str | None = None,
                    timeout: float = CURSOR_TIMEOUT_S) -> dict:
    """One read-only cursor-agent turn. Returns {"text", "model"}; raises LLMError."""
    cli = cursor_cli()
    if not cli:
        raise LLMError("cursor-agent not installed")
    down = cursor_down()
    if down:
        raise LLMError(down)
    prompt = redact.redact("%s\n\n%s" % (system.strip(), user.strip()))
    argv = [cli, "-p", "--mode", "ask", "--output-format", "json", "--trust"]
    if model and _MODEL_RE.match(model):
        argv += ["--model", model]
    argv.append(prompt)
    with tempfile.TemporaryDirectory(prefix="aspec-ask-") as scratch:
        try:
            proc = subprocess.run(argv, cwd=scratch, capture_output=True, text=True, timeout=timeout,
                                  stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            # Cool down on a hang too, or every later Ask waits the full timeout again.
            reason = "cursor-agent timed out after %ds" % timeout
            _mark_down(reason)
            raise LLMError(reason)
        except OSError as exc:
            raise LLMError("cursor-agent failed to start: %s" % exc)
    if proc.returncode != 0:
        reason = _short_error(proc.stderr or proc.stdout)
        _mark_down(reason)
        raise LLMError(reason)
    text = _parse_cursor_output(proc.stdout)
    if not text:
        raise LLMError("cursor-agent returned no text")
    return {"text": text, "model": "cursor-agent" + (":" + model if model else "")}


def ollama_model() -> tuple[str, str] | None:
    """(url, model) for the Ollama fallback: the pinned model, else the first local chat model."""
    provider, model = spec()
    if provider == "none":
        return None
    if provider == "ollama" and model:
        return ollama.base_url(), model
    found = ollama.probe()
    if not found.get("reachable"):
        return None
    names = [m["name"] for m in ollama.chat_models(found.get("models") or [])]
    if not names:
        return None
    pinned = os.environ.get("AGENT_SPEC_OLLAMA_MODEL")
    return found["url"], next((n for n in (pinned, "qwen2.5-coder:7b", "qwen3:4b") if n in names), names[0])


def num_ctx(system: str, user: str) -> int:
    """Context window to ask Ollama for. Its default (2,048 or 4,096 tokens, by version) silently
    drops the start of a longer prompt, which for consolidation is the system text and the
    instructions. Sized to the prompt at about 3 bytes a token plus 2,048 for the answer."""
    need = (len(system.encode("utf-8")) + len(user.encode("utf-8"))) // 3 + 2048
    return min(32768, max(4096, -(-need // 2048) * 2048))


def ollama_complete(system: str, user: str, url: str, model: str, timeout: float) -> dict:
    try:
        data = ollama.chat_json(url.rstrip("/") + "/api/chat", {
            "model": model, "stream": False,
            "options": {"temperature": 0, "num_ctx": num_ctx(system, user)},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]},
            timeout=timeout)
    except ollama.OllamaError as exc:
        raise LLMError(str(exc)[:160]) from exc
    text = re.sub(r"<think>.*?</think>", "", (data.get("message") or {}).get("content") or "", flags=re.S).strip()
    if not text:
        raise LLMError("ollama:%s returned no text" % model)
    return {"text": text, "model": "ollama:" + model}


def complete(system: str, user: str, ollama_timeout: float = 180.0) -> dict:
    """Run the chain. Returns {"text", "model", "fallback_from"}; raises LLMError when nothing answered.

    `fallback_from` names why Cursor was skipped when the answer came from Ollama, so the
    dashboard can label a fallback answer honestly; it is None when the first choice answered.
    """
    provider, model = spec()
    if provider == "none":
        raise LLMError("no answer model configured (AGENT_SPEC_LLM=none)")
    skipped = None
    if provider in ("auto", "cursor"):
        if cursor_cli():
            try:
                return dict(cursor_complete(system, user, model if provider == "cursor" else None),
                            fallback_from=None)
            except LLMError as exc:
                skipped = "cursor-agent: %s" % exc
        elif provider == "cursor":
            skipped = "cursor-agent: not installed"
    target = ollama_model()
    if not target:
        raise LLMError(skipped or "no answer model: cursor-agent not installed and no local Ollama chat model")
    try:
        return dict(ollama_complete(system, user, target[0], target[1], ollama_timeout), fallback_from=skipped)
    except LLMError as exc:
        raise LLMError("; ".join(x for x in (skipped, str(exc)) if x))


def status() -> dict:
    """What the dashboard will use, without calling a model: for the Ask page's model line."""
    provider, model = spec()
    cli = cursor_cli() if provider in ("auto", "cursor") else None
    fb = ollama_model() if provider != "none" else None
    return {"provider": provider, "cursor": bool(cli), "cursor_model": model if provider == "cursor" else None,
            "cursor_down": cursor_down(), "ollama": ("ollama:" + fb[1]) if fb else None}


# ---- Ask: the dashboard's question box ------------------------------------------------------
# Ask probes Ollama once per process and remembers a failure, so a machine without Ollama pays
# nothing on later questions. Cursor is the fallback. Memory keeps complete() above, unchanged.
ASK_CURSOR_TIMEOUT_S = 120.0  # placeholder: replaced by the value measured in the latency run
ASK_OLLAMA_TIMEOUT_S = 180.0
_ask_ollama: dict = {"checked": False, "target": None}


def _ask_ollama_target(provider: str, model: str | None):
    """(url, model) when Ollama answers. Probed once per process; a failure stays cached until reset_ask()."""
    if provider not in ("auto", "ollama"):
        return None
    with _lock:
        if _ask_ollama["checked"]:
            return _ask_ollama["target"]
    try:
        target = ollama_model()
    except Exception:  # noqa: BLE001 - a broken probe must never break Ask
        target = None
    with _lock:
        _ask_ollama.update(checked=True, target=target)
    return target


def _ask_ollama_failed() -> None:
    with _lock:
        _ask_ollama.update(checked=True, target=None)


def reset_ask() -> None:
    """Forget the Ask probe and any cooldowns, so the next question checks Ollama again and retries Cursor."""
    with _lock:
        _ask_ollama.update(checked=False, target=None)
    reset()


def ask_complete(system: str, user: str) -> dict:
    """The Ask answer: Ollama first when its one-time probe found it, then cursor-agent. Raises LLMError."""
    provider, model = spec()
    if provider == "none":
        raise LLMError("no answer model configured (AGENT_SPEC_LLM=none)")
    order = {"auto": ("ollama", "cursor"), "cursor": ("cursor",), "ollama": ("ollama",)}[provider]
    reasons = []
    for step in order:
        try:
            if step == "ollama":
                target = _ask_ollama_target(provider, model)
                if not target:
                    reasons.append("ollama: not reachable (checked once)")
                    continue
                res = ollama_complete(system, user, target[0], target[1], ASK_OLLAMA_TIMEOUT_S)
            else:
                if not cursor_cli():
                    reasons.append("cursor-agent: not installed")
                    continue
                res = cursor_complete(system, user, model if provider == "cursor" else None,
                                      timeout=ASK_CURSOR_TIMEOUT_S)
        except LLMError as exc:
            if step == "ollama":
                _ask_ollama_failed()
                reasons.append("ollama: %s" % exc)
            else:
                reasons.append("cursor-agent: %s" % exc)
            continue
        return dict(res, fallback_from="; ".join(reasons) or None)
    raise LLMError("; ".join(reasons) or "no answer model available")


def ask_status() -> dict:
    """What Ask will use, from the cached state. No model call; the Ollama probe runs once."""
    provider, model = spec()
    cli = cursor_cli() if provider in ("auto", "cursor") else None
    target = _ask_ollama_target(provider, model)
    return {"provider": provider, "cursor": bool(cli), "cursor_model": model if provider == "cursor" else None,
            "cursor_down": cursor_down(), "ollama": ("ollama:" + target[1]) if target else None,
            "ollama_checked": _ask_ollama["checked"]}
