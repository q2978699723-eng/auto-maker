"""Local synchronous tool runtime. See ../assets/NOTICE.txt in the installed package."""
from __future__ import annotations

import hashlib
import inspect
import json
import logging
import os
import re
import secrets
import sqlite3
import subprocess
import sys
import time
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
import actions

logger = logging.getLogger(__name__)
# Cap on a tool error body; only trims runaway interpolated exceptions (static msgs are ~115 chars).
_MAX_TOOL_ERROR_CHARS = 2048
_TOOL_ERROR_TRUNCATION_MARKER = "… [truncated]"
# Logs keep more of the body than the model sees, but still a bounded amount.
_MAX_LOGGED_ERROR_CHARS = 8192


def _bound_error_text(text: str) -> str:
    """Bound an error body destined for model context; logs keep a longer prefix."""
    if len(text) <= _MAX_TOOL_ERROR_CHARS:
        return text
    logger.debug(
        "tool error body truncated for context (%d chars): %s",
        len(text), text[:_MAX_LOGGED_ERROR_CHARS])
    return text[:_MAX_TOOL_ERROR_CHARS] + _TOOL_ERROR_TRUNCATION_MARKER


def _bound_json_error_result(result: str) -> str:
    """Trim an oversized ``error`` field in a JSON string result: handlers that
    ``json.dumps({"error": str(exc)})`` directly bypass ``tool_error``'s cap, so this runs
    at the dispatch boundary to stop unbounded errors stacking across retries."""
    if len(result) <= _MAX_TOOL_ERROR_CHARS or '"error"' not in result:
        return result
    try:
        payload = json.loads(result)
    except ValueError:
        return result
    error = payload.get("error") if isinstance(payload, dict) else None
    if not isinstance(error, str) or len(error) <= _MAX_TOOL_ERROR_CHARS:
        return result
    payload["error"] = _bound_error_text(error)
    return json.dumps(payload, ensure_ascii=False)


def tool_error(message, **extra) -> str:
    """``'{"error": "<message>", **extra}'`` — the error body is bounded so a raw
    exception can't bloat history across retries."""
    return json.dumps({"error": _bound_error_text(str(message)), **extra}, ensure_ascii=False)


def tool_result(data=None, **kwargs) -> str:
    """JSON-encode a dict positional arg *or* keyword arguments (not both)."""
    return json.dumps(data if data is not None else kwargs, ensure_ascii=False, allow_nan=False)


def _kwargs_accepted_by(handler: Callable, kwargs: dict) -> dict:
    """*kwargs* narrowed to what *handler*'s signature declares; everything when it takes ``**kwargs`` or
    cannot be introspected (builtins, some C callables)."""
    try:
        parameters = inspect.signature(handler).parameters
    except (TypeError, ValueError):
        return kwargs
    if any(p.kind is inspect.Parameter.VAR_KEYWORD for p in parameters.values()):
        return kwargs
    keyword_kinds = {inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.KEYWORD_ONLY}
    return {k: v for k, v in kwargs.items() if k in parameters and parameters[k].kind in keyword_kinds}

def _session_key_namespace(profile: Optional[str]) -> str:
    """``agent:<ns>`` prefix for a session key: default/None profile → ``agent:main``
    (BYTE-IDENTICAL to every historical key); named profile → ``agent:<name>`` so two
    profiles serving the same chat never collide. A profile literally named ``main`` would
    otherwise produce the default's namespace and share every session (routing index, agent
    cache, store) with it, so it is marked ``main~``: ``~`` is outside the profile-id alphabet,
    so the marked form can never be another profile's id."""
    if not profile or profile == "default":
        return "agent:main"
    return "agent:main~" if profile == "main" else f"agent:{profile}"


@dataclass(eq=False, slots=True)
class ToolEntry:
    """Metadata for one registered tool (identity semantics: restore/CAS paths compare ``is``)."""

    name: str
    toolset: str
    schema: dict
    handler: Callable
    check_fn: Optional[Callable]
    requires_env: list
    is_async: bool
    description: str
    emoji: str

    dynamic_schema_overrides: Optional[Callable] = None


class ToolRegistry:
    def __init__(self):
        self._tools: dict[str, ToolEntry] = {}

    def register(self, name, schema, handler):
        if name in self._tools or not callable(handler):
            raise ValueError("invalid handler")
        self._tools[name] = ToolEntry(
            name=name, toolset="local", schema=schema, handler=handler, check_fn=None,
            requires_env=[], is_async=False, description=schema["description"], emoji="")

    @staticmethod
    def _definition(entry) -> dict:
        schema_with_name = {**entry.schema, "name": entry.name}
        # Runtime-dynamic overrides (e.g. delegate_task limits); the caller's memo is
        # keyed on config.yaml mtime+size, so config changes invalidate it automatically.
        if entry.dynamic_schema_overrides is not None:
            try:
                overrides = entry.dynamic_schema_overrides()
            except Exception as exc:
                overrides = None
                logger.warning(
                    "dynamic_schema_overrides for tool %s raised %s; using static schema",
                    entry.name, exc, exc_info=True)
            if isinstance(overrides, dict):
                schema_with_name.update(overrides)
        return {"type": "function", "function": schema_with_name}

    # ---- Dispatch ----------------------------------------------------

    @staticmethod
    def _normalize_handler_result(name: str, result):
        """Results must be a string or the multimodal envelope; anything else becomes a
        string error so logging/hooks/budgeting/persistence never receive values they
        cannot slice or size."""
        if isinstance(result, str):
            return _bound_json_error_result(result)
        if (
            isinstance(result, dict)
            and result.get("_multimodal") is True
            and isinstance(result.get("content"), list)):
            return result
        result_type = type(result).__name__
        logger.error("Tool %s handler returned unsupported result type: %s", name, result_type)
        return tool_error(
            f"Tool handler returned unsupported result type: {result_type}",
            error_type="tool_result_contract", tool=name, result_type=result_type)


    def dispatch(self, name, args, *, subject, role, state):
        entry = self._tools.get(name)
        if not entry or role not in entry.schema["roles"]:
            return tool_error("DENIED")
        fields = entry.schema["fields"]
        types = {"str": str, "int": int, "bool": bool}
        if (type(args) is not dict or set(args) != set(fields)
                or any(type(args[k]) is not types[t] for k, t in fields.items())):
            return tool_error("INVALID_FIELDS")
        try:
            # Require a positive object-level decision on every call, before any effect.
            if actions.authorize(subject, role, name, args) is not True:
                return tool_error("DENIED")
        except Exception:
            return tool_error("DENIED")
        try:
            context = dict(subject=subject, role=role, state=state)
            kwargs = _kwargs_accepted_by(entry.handler, context)
            result = entry.handler(args, **kwargs)
            if not isinstance(result, dict) or set(result) != {"result"}:
                return tool_error("INVALID_RESULT")
            return self._normalize_handler_result(name, tool_result(result))
        except ValueError:
            return tool_error("INVALID_INPUT")
        except Exception:
            return tool_error("TOOL_FAILED")


def identity():
    if os.name == "nt":
        import ctypes
        path = ctypes.create_unicode_buffer(32768)
        length = ctypes.windll.kernel32.GetSystemDirectoryW(path, len(path))
        if not 0 < length < len(path):
            raise PermissionError
        raw = subprocess.check_output([str(Path(path.value) / "whoami.exe"), "/user", "/fo", "csv", "/nh"],
                                      timeout=5, stderr=subprocess.DEVNULL)
        match = re.search(rb',"((?:S-1-)[0-9-]+)"\s*$', raw)
        if not match:
            raise PermissionError
        return match[1].decode("ascii")
    return "uid-" + str(os.geteuid())


def build_session_key(profile, subject, session):
    if not subject or not isinstance(session, str) or not re.fullmatch("[a-f0-9]{32}", session):
        raise PermissionError
    parts = [_session_key_namespace(profile), "local", "task", session,
             hashlib.sha256(subject.encode()).hexdigest()]
    return ":".join(str(part) for part in parts)


def configure(registry):
    raise RuntimeError("uncompiled policy")


def execute(request):
    registry = ToolRegistry()
    profile, ttl, budget, limit = configure(registry)
    subject = identity()
    role = actions.role_for(subject)
    if not subject or not role or not isinstance(role, str):
        raise PermissionError
    visible = [registry._definition(e)["function"]["name"] for e in registry._tools.values()
               if role in e.schema["roles"]]
    if not visible:
        return {"error": "DENIED"}
    if type(request) is not dict:
        return {"error": "INVALID_REQUEST"}
    op = request.get("op")
    shapes = {"open": {"op"}, "close": {"op", "session"},
              "call": {"op", "session", "name", "args"}}
    if type(op) is not str or op not in shapes or shapes[op] != set(request):
        return {"error": "INVALID_REQUEST"}
    if op == "call" and type(request["name"]) is not str:
        return {"error": "INVALID_REQUEST"}
    sid = secrets.token_hex(16) if op == "open" else request["session"]
    try:
        key = build_session_key(profile, subject, sid) + ":" + role
    except PermissionError:
        return {"error": "INVALID_SESSION"}
    directory = Path.home() / ".local" / "state" / "business-skills" / profile
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    with closing(sqlite3.connect(directory / "sessions.sqlite", isolation_level=None)) as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, expires INTEGER, calls INTEGER, state TEXT)")
        now = int(time.time())
        db.execute("DELETE FROM sessions WHERE expires<=?", (now,))
        if op == "open":
            db.execute("INSERT INTO sessions VALUES (?,?,0,'{}')", (key, now + ttl))
            result = {"session": sid, "tools": visible}
        else:
            row = db.execute("SELECT calls,state FROM sessions WHERE id=?", (key,)).fetchone()
            if not row:
                result = {"error": "INVALID_SESSION"}
            elif op == "close":
                db.execute("DELETE FROM sessions WHERE id=?", (key,))
                result = {"closed": True}
            elif row[0] >= budget:
                result = {"error": "LIMIT"}
            else:
                state = json.loads(row[1])
                raw = registry.dispatch(request["name"], request["args"], subject=subject, role=role, state=state)
                result = json.loads(raw) if len(raw) <= limit else {"error": "OUTPUT_LIMIT"}
                new_state = json.dumps(state, allow_nan=False)
                if len(new_state) > 65536:
                    result = {"error": "STATE_LIMIT"}
                db.execute("UPDATE sessions SET calls=calls+1, state=? WHERE id=?",
                           (row[1] if "error" in result else new_state, key))
        db.commit()
        return result


def run(request):
    try:
        return execute(request)
    except Exception:
        return {"error": "UNAVAILABLE"}


if __name__ == "__main__":
    try:
        payload = sys.stdin.buffer.read(65537)
        if len(payload) > 65536:
            raise ValueError
        response = run(json.loads(payload.decode("utf-8-sig")))
    except Exception:
        response = {"error": "INVALID_REQUEST"}
    sys.stdout.buffer.write((json.dumps(response, ensure_ascii=False) + "\n").encode())
    sys.exit(int("error" in response))
