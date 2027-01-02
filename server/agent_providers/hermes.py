"""Deep read-only collector and CLI helper for Hermes Agent (~/.hermes)."""
from __future__ import annotations

import asyncio
import json
import os
import re
import sqlite3
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from . import (
    add_tokens,
    base_snapshot,
    empty_tokens,
    file_sig,
    parse_ts,
    pid_alive,
    query_sqlite_ro,
    read_json,
    safe_float,
    safe_int,
    sqlite_sig,
    trunc,
)

ACTIVE_WINDOW_SECONDS = 90.0
MAX_SESSIONS = 15
MAX_ACTIVITY = 15
API_RUN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_API_KEY_PLACEHOLDERS = {
    "*", "**", "***", "changeme", "your_api_key", "your_api_key_here", "your-api-key",
    "placeholder", "example", "dummy", "null", "none",
}
_API_KEY_PLACEHOLDER_PREFIXES = ("sk-", "ghp_", "hf_")


def _is_placeholder_api_key(value: str) -> bool:
    lowered = value.lower()
    if lowered.startswith("your_") and lowered.endswith("_here"):
        return True
    for prefix in _API_KEY_PLACEHOLDER_PREFIXES:
        if lowered.startswith(prefix):
            tail = lowered[len(prefix):]
            if tail and all(char == "x" for char in tail):
                return True
    stripped = lowered.replace(" ", "").replace("-", "").replace("_", "")
    return bool(stripped) and all(char == "x" for char in stripped)


def _has_usable_api_key(value: Any) -> bool:
    """Mirror Hermes' ``has_usable_secret(value, min_length=16)`` guard."""
    if not isinstance(value, str):
        return False
    cleaned = value.strip()
    return (
        len(cleaned) >= 16
        and cleaned.lower() not in _API_KEY_PLACEHOLDERS
        and not _is_placeholder_api_key(cleaned)
    )


class ApiUnavailable(RuntimeError):
    pass


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class ApiClient:
    """PC-local, authenticated Hermes API client. Never falls back to the CLI."""

    def __init__(self, base_url: str, key: str, *, request=None):
        self.base_url = base_url.rstrip("/")
        self._key = key
        self._request = request or self._http_request

    @staticmethod
    def configured(home: Path | None = None) -> tuple["ApiClient | None", str | None]:
        hermes_home = home or default_home()
        values: dict[str, str] = {}
        env_path = hermes_home / ".env"
        try:
            for line in env_path.read_text().splitlines():
                key, sep, value = line.partition("=")
                if sep and key.strip() in {"API_SERVER_KEY", "API_SERVER_PORT", "API_SERVER_HOST"}:
                    values[key.strip()] = value.strip().strip('"\'')
        except OSError:
            pass
        env_key = os.environ.get("API_SERVER_KEY", values.get("API_SERVER_KEY", ""))
        host = "127.0.0.1"
        port = "8642"
        configured_key: Any = ""
        has_configured_key = False
        config_path = hermes_home / "config.yaml"
        if config_path.exists():
            try:
                import yaml

                config = yaml.safe_load(config_path.read_text()) or {}
                platform_config = config.get("platforms", {}).get("api_server", {})
                extra = platform_config.get("extra", {})
                if isinstance(extra, dict):
                    configured_key = extra.get("key", "")
                    has_configured_key = "key" in extra
                if isinstance(extra, dict) and "host" in extra:
                    host = extra["host"]
                if isinstance(extra, dict) and extra.get("port") is not None:
                    try:
                        port = str(int(extra["port"]))
                    except (TypeError, ValueError, OverflowError):
                        port = "8642"
                if "enabled" in platform_config:
                    configured_enabled = platform_config.get("enabled")
                    if isinstance(configured_enabled, str):
                        configured_enabled = configured_enabled.strip().lower() in {"1", "true", "yes", "on"}
                    else:
                        configured_enabled = bool(configured_enabled)
                    if not configured_enabled:
                        return None, "Hermes tablet chat is disabled: platforms.api_server.enabled is explicitly false."
            except Exception:
                return None, "Hermes tablet chat is disabled: the effective Hermes API bind address could not be verified."
        key = env_key
        if _has_usable_api_key(env_key):
            env_host = os.environ.get("API_SERVER_HOST", values.get("API_SERVER_HOST", ""))
            if env_host:
                host = env_host
            env_port = os.environ.get("API_SERVER_PORT", values.get("API_SERVER_PORT", ""))
            if env_port:
                try:
                    port = str(int(env_port))
                except (TypeError, ValueError, OverflowError):
                    pass
        elif has_configured_key:
            key = configured_key
        if not key:
            return None, "Hermes tablet chat is disabled: the PC Hermes API server API_SERVER_KEY is not configured."
        if not _has_usable_api_key(key):
            return None, "Hermes tablet chat is disabled: API_SERVER_KEY is missing or too weak."
        if host not in {"127.0.0.1", "localhost", "::1"}:
            return None, "Hermes tablet chat is disabled: the Hermes API server must be bound to this PC only."
        if not port.isdigit() or not 1 <= int(port) <= 65535:
            return None, "Hermes tablet chat is disabled: the PC Hermes API server port is invalid."
        url_host = f"[{host}]" if ":" in host else host
        return ApiClient(f"http://{url_host}:{port}", key), None

    def _http_request(self, method: str, path: str, body: dict | None = None):
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(
            self.base_url + path, data=data, method=method,
            headers={"Authorization": f"Bearer {self._key}", "Content-Type": "application/json"},
        )
        try:
            opener = urllib.request.build_opener(_NoRedirectHandler())
            with opener.open(request, timeout=10) as response:
                return json.loads(response.read())
        except urllib.error.HTTPError as exc:
            exc.close()
            raise ApiUnavailable("Hermes API server is unavailable") from exc
        except (urllib.error.URLError, TimeoutError, ValueError) as exc:
            raise ApiUnavailable("Hermes API server is unavailable") from exc

    async def call(self, method: str, path: str, body: dict | None = None):
        return await asyncio.to_thread(self._request, method, path, body)

    async def ensure_safe(self) -> None:
        capabilities = await self.call("GET", "/v1/capabilities")
        features = capabilities.get("features", {}) if isinstance(capabilities, dict) else {}
        endpoints = capabilities.get("endpoints", {}) if isinstance(capabilities, dict) else {}
        auth = capabilities.get("auth", {}) if isinstance(capabilities, dict) else {}
        exact_endpoints = (
            isinstance(endpoints, dict)
            and endpoints.get("runs") == {"method": "POST", "path": "/v1/runs"}
            and endpoints.get("run_status") == {"method": "GET", "path": "/v1/runs/{run_id}"}
            and endpoints.get("run_approval") == {"method": "POST", "path": "/v1/runs/{run_id}/approval"}
            and endpoints.get("run_stop") == {"method": "POST", "path": "/v1/runs/{run_id}/stop"}
        )
        approved = (
            isinstance(auth, dict)
            and auth.get("type") == "bearer"
            and auth.get("required") is True
            and exact_endpoints
            and features.get("run_submission") is True
            and features.get("run_status") is True
            and features.get("run_stop") is True
            and features.get("approval_events") is True
            and features.get("run_approval_response") is True
        )
        if not approved:
            raise ApiUnavailable("Hermes tablet chat is disabled: this API server does not support explicit tool approvals.")


def default_home() -> Path:
    env = os.environ.get("HERMES_HOME")
    return Path(env) if env else Path.home() / ".hermes"


def discover_profiles(home: Path) -> list[tuple[str, Path]]:
    profiles: list[tuple[str, Path]] = [("default", home)]
    prof_dir = home / "profiles"
    if prof_dir.is_dir():
        try:
            for entry in sorted(prof_dir.iterdir(), key=lambda p: p.name):
                if entry.name.startswith(".") or not entry.is_dir():
                    continue
                profiles.append((entry.name, entry))
        except OSError:
            pass
    return profiles


def _parse_tool_calls(raw: str | None) -> list[str]:
    if not raw:
        return []
    try:
        items = json.loads(raw)
    except ValueError:
        return []
    if not isinstance(items, list):
        return []
    names: list[str] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        fn = item.get("function")
        name = fn.get("name") if isinstance(fn, dict) else item.get("name")
        if isinstance(name, str) and name:
            names.append(name)
    return names


def _read_gateway(home: Path, now: float) -> dict[str, Any]:
    gs = read_json(home / "gateway_state.json")
    hb = read_json(home / "state" / "gateway.heartbeat")
    lc = read_json(home / "state" / "gateway.lifecycle.json")
    spawn = read_json(home / "spawn-ledger.json")
    procs = read_json(home / "processes.json")

    platforms: list[dict[str, Any]] = []
    needs_attention = 0
    if isinstance(gs, dict) and isinstance(gs.get("platforms"), dict):
        for name, info in sorted(gs["platforms"].items()):
            if not isinstance(info, dict):
                continue
            attn = bool(info.get("needs_attention"))
            if attn:
                needs_attention += 1
            platforms.append({
                "name": name,
                "state": info.get("state"),
                "needs_attention": attn,
                "error_code": info.get("error_code"),
                "error_message": trunc(info.get("error_message"), 180),
                "retrying_since": parse_ts(info.get("retrying_since")),
                "updated_at": parse_ts(info.get("updated_at")),
            })

    pid = gs.get("pid") if isinstance(gs, dict) else None
    alive = pid_alive(pid) if pid is not None else False
    raw_state = gs.get("gateway_state") if isinstance(gs, dict) else None
    state = raw_state if alive else ("stale" if raw_state == "running" else (raw_state or "stopped"))

    children: list[dict[str, Any]] = []
    if isinstance(spawn, list):
        for item in spawn[:25]:
            if not isinstance(item, dict):
                continue
            cpid = item.get("pid")
            children.append({
                "pid": safe_int(cpid) if cpid is not None else None,
                "purpose": item.get("purpose"),
                "alive": pid_alive(cpid),
                "registered_at": parse_ts(item.get("registered_at")),
            })

    hb_ts = parse_ts(hb.get("updated_at")) if isinstance(hb, dict) else None
    hb_stale = (now - hb_ts) > 120 if hb_ts is not None else None
    mem = hb.get("mem") if isinstance(hb, dict) and isinstance(hb.get("mem"), dict) else {}
    oom = hb.get("oom") if isinstance(hb, dict) and isinstance(hb.get("oom"), dict) else {}

    return {
        "state": state,
        "alive": alive,
        "pid": safe_int(pid) if pid is not None else None,
        "version": gs.get("code_version") if isinstance(gs, dict) else None,
        "code_sha": trunc(gs.get("code_sha"), 12) if isinstance(gs, dict) else None,
        "active_agents": safe_int(gs.get("active_agents")) if isinstance(gs, dict) else 0,
        "active_work": gs.get("active_work") if isinstance(gs, dict) else None,
        "restart_requested": bool(gs.get("restart_requested")) if isinstance(gs, dict) else False,
        "session_store_status": (
            gs.get("session_store", {}).get("status")
            if isinstance(gs, dict) and isinstance(gs.get("session_store"), dict)
            else None
        ),
        "served_profiles": (
            [str(p) for p in gs.get("served_profiles", []) if isinstance(p, str)]
            if isinstance(gs, dict) and isinstance(gs.get("served_profiles"), list)
            else []
        ),
        "parked_profiles": (
            sorted(gs.get("parked_profiles", {}).keys())
            if isinstance(gs, dict) and isinstance(gs.get("parked_profiles"), dict)
            else []
        ),
        "phase": lc.get("phase") if isinstance(lc, dict) else None,
        "started_at": parse_ts(lc.get("started_at")) if isinstance(lc, dict) else None,
        "updated_at": parse_ts(gs.get("updated_at")) if isinstance(gs, dict) else None,
        "heartbeat_at": hb_ts,
        "heartbeat_stale": hb_stale,
        "rss_kib": safe_int(mem.get("rss_kib")) if mem.get("rss_kib") is not None else None,
        "host_oom_kills": safe_int(oom.get("host_oom_kills")) if oom.get("host_oom_kills") is not None else None,
        "platforms": platforms,
        "needs_attention": needs_attention,
        "children": children,
        "tracked_processes": len(procs) if isinstance(procs, list) else 0,
    }


def _read_cron(profiles: list[tuple[str, Path]]) -> dict[str, Any]:
    jobs: list[dict[str, Any]] = []
    executions: list[dict[str, Any]] = []
    dispatch_held: dict[str, Any] | None = None
    active_runs = 0
    failed_runs = 0

    for prof_name, prof_dir in profiles:
        cron_dir = prof_dir / "cron"
        if not cron_dir.is_dir():
            continue
        held = read_json(cron_dir / "dispatch_held.json")
        if isinstance(held, dict) and prof_name == "default":
            dispatch_held = {
                "since": parse_ts(held.get("since")),
                "last": parse_ts(held.get("last")),
            }

        raw_jobs = read_json(cron_dir / "jobs.json")
        job_list: list[Any] = []
        if isinstance(raw_jobs, list):
            job_list = raw_jobs
        elif isinstance(raw_jobs, dict):
            nested = raw_jobs.get("jobs")
            job_list = nested if isinstance(nested, list) else list(raw_jobs.values())
        for j in job_list:
            if not isinstance(j, dict):
                continue
            jobs.append({
                "id": j.get("id") or j.get("job_id"),
                "profile": prof_name,
                "name": trunc(j.get("name") or j.get("title") or j.get("prompt"), 80),
                "schedule": j.get("schedule") or j.get("cron"),
                "enabled": bool(j.get("enabled", not j.get("paused", False))),
                "paused": bool(j.get("paused", False)),
                "next_run_at": parse_ts(j.get("next_run_at") or j.get("next_run")),
                "last_run_at": parse_ts(j.get("last_run_at") or j.get("last_run")),
                "last_status": j.get("last_status"),
            })

        ex_db = cron_dir / "executions.db"
        if ex_db.is_file():
            def _load_execs(con: sqlite3.Connection) -> tuple[int, int, list[dict[str, Any]]]:
                counts = dict(
                    con.execute("SELECT status, COUNT(*) FROM executions GROUP BY status").fetchall()
                )
                rows = con.execute(
                    "SELECT id, job_id, source, status, claimed_at, started_at, finished_at, error, delivery_outcome "
                    "FROM executions ORDER BY COALESCE(finished_at, started_at, claimed_at) DESC LIMIT 500"
                ).fetchall()
                normalized = [dict(r) for r in rows]
                now = time.time()
                success_statuses = {"completed", "succeeded", "success", "done", "ok"}
                failure_statuses = {"failed", "missed"}
                latest_success = 0.0
                for row in normalized:
                    status = str(row.get("status") or "").lower()
                    if status in success_statuses:
                        stamp = parse_ts(row.get("finished_at") or row.get("started_at") or row.get("claimed_at"))
                        if stamp is not None:
                            latest_success = max(latest_success, stamp)
                failed_runs = 0
                for row in normalized:
                    status = str(row.get("status") or "").lower()
                    if status not in failure_statuses:
                        continue
                    stamp = parse_ts(row.get("finished_at") or row.get("started_at") or row.get("claimed_at"))
                    if stamp is not None and stamp >= now - 86400 and stamp > latest_success:
                        failed_runs += 1
                return (
                    safe_int(counts.get("running")) + safe_int(counts.get("claimed")),
                    failed_runs,
                    normalized[:10],
                )

            res = query_sqlite_ro(ex_db, _load_execs)
            if res is not None:
                a_cnt, f_cnt, rows = res
                active_runs += a_cnt
                failed_runs += f_cnt
                for r in rows:
                    executions.append({
                        "id": r.get("id"),
                        "job_id": r.get("job_id"),
                        "profile": prof_name,
                        "status": r.get("status"),
                        "source": r.get("source"),
                        "started_at": parse_ts(r.get("started_at") or r.get("claimed_at")),
                        "finished_at": parse_ts(r.get("finished_at")),
                        "error": trunc(r.get("error"), 160),
                    })

    executions.sort(key=lambda x: x.get("started_at") or 0, reverse=True)
    return {
        "dispatch_held": dispatch_held is not None,
        "dispatch_held_since": dispatch_held["since"] if dispatch_held else None,
        "total_jobs": len(jobs),
        "enabled_jobs": sum(1 for j in jobs if j["enabled"] and not j["paused"]),
        "active_runs": active_runs,
        "failed_runs": failed_runs,
        "jobs": jobs[:25],
        "recent_executions": executions[:10],
    }


def _read_kanban(home: Path) -> dict[str, Any]:
    db = home / "kanban.db"
    if not db.is_file():
        return {"available": False, "counts": {}, "total": 0, "tasks": []}

    def _load(con: sqlite3.Connection) -> dict[str, Any]:
        counts = {
            str(status): safe_int(cnt)
            for status, cnt in con.execute("SELECT status, COUNT(*) FROM tasks GROUP BY status").fetchall()
        }
        rows = con.execute(
            "SELECT id, title, assignee, status, priority, created_at, started_at, completed_at, "
            "last_failure_error, worker_pid, model_override "
            "FROM tasks ORDER BY COALESCE(started_at, created_at) DESC LIMIT 15"
        ).fetchall()
        tasks = []
        for r in rows:
            d = dict(r)
            tasks.append({
                "id": d.get("id"),
                "title": trunc(d.get("title"), 100),
                "assignee": d.get("assignee"),
                "status": d.get("status"),
                "priority": safe_int(d.get("priority")),
                "created_at": parse_ts(d.get("created_at")),
                "started_at": parse_ts(d.get("started_at")),
                "completed_at": parse_ts(d.get("completed_at")),
                "error": trunc(d.get("last_failure_error"), 140),
                "worker_alive": pid_alive(d.get("worker_pid")) if d.get("worker_pid") else False,
                "model_override": d.get("model_override"),
            })
        return {
            "available": True,
            "counts": counts,
            "total": sum(counts.values()),
            "tasks": tasks,
        }

    res = query_sqlite_ro(db, _load)
    return res if res is not None else {"available": False, "counts": {}, "total": 0, "tasks": []}


def _read_projects(home: Path) -> list[dict[str, Any]]:
    db = home / "projects.db"
    if not db.is_file():
        return []

    def _load(con: sqlite3.Connection) -> list[dict[str, Any]]:
        rows = con.execute(
            "SELECT id, slug, name, description, primary_path, archived, created_at "
            "FROM projects WHERE archived = 0 ORDER BY created_at DESC LIMIT 20"
        ).fetchall()
        return [
            {
                "id": r["id"],
                "slug": r["slug"],
                "name": trunc(r["name"], 80),
                "path": r["primary_path"],
            }
            for r in rows
        ]

    return query_sqlite_ro(db, _load) or []


def _read_profile_state(prof_name: str, prof_dir: Path, cache: dict[str, Any], now: float) -> dict[str, Any]:
    db = prof_dir / "state.db"
    if not db.is_file():
        return {
            "name": prof_name,
            "has_db": False,
            "total_sessions": 0,
            "active_sessions": 0,
            "message_count": 0,
            "tokens": empty_tokens(),
            "estimated_cost_usd": 0.0,
            "actual_cost_usd": 0.0,
            "models": [],
            "sessions": [],
            "activity": [],
        }

    sig = sqlite_sig(db)
    cached = cache.get(str(db))
    if cached and cached["sig"] == sig:
        data = cached["data"]
    else:
        def _load(con: sqlite3.Connection) -> dict[str, Any]:
            totals = con.execute(
                "SELECT COUNT(*) AS sc, COALESCE(SUM(message_count), 0) AS mc, "
                "COALESCE(SUM(input_tokens), 0) AS inp, COALESCE(SUM(output_tokens), 0) AS out, "
                "COALESCE(SUM(cache_read_tokens), 0) AS cr, COALESCE(SUM(cache_write_tokens), 0) AS cw, "
                "COALESCE(SUM(reasoning_tokens), 0) AS reas, "
                "COALESCE(SUM(estimated_cost_usd), 0.0) AS est, "
                "COALESCE(SUM(actual_cost_usd), 0.0) AS act "
                "FROM sessions"
            ).fetchone()

            sess_rows = con.execute(
                "SELECT id, source, created_source, model, billing_provider, title, cwd, git_branch, "
                "started_at, ended_at, last_activity_at, last_activity_description, turn_started_at, "
                "message_count, tool_call_count, api_call_count, input_tokens, output_tokens, "
                "cache_read_tokens, cache_write_tokens, reasoning_tokens, estimated_cost_usd, "
                "actual_cost_usd, cost_status, pinned, archived, hidden "
                "FROM sessions "
                "ORDER BY COALESCE(last_activity_at, started_at) DESC LIMIT 20"
            ).fetchall()

            model_rows = con.execute(
                "SELECT model, billing_provider, SUM(api_call_count) AS calls, "
                "SUM(input_tokens) AS inp, SUM(output_tokens) AS out, "
                "SUM(cache_read_tokens) AS cr, SUM(cache_write_tokens) AS cw, "
                "SUM(reasoning_tokens) AS reas, "
                "SUM(estimated_cost_usd) AS est, SUM(actual_cost_usd) AS act "
                "FROM session_model_usage "
                "GROUP BY model, billing_provider "
                "ORDER BY (SUM(input_tokens) + SUM(output_tokens)) DESC LIMIT 12"
            ).fetchall()

            msg_rows = con.execute(
                "SELECT m.id, m.session_id, m.role, m.tool_name, m.tool_calls, m.content, m.timestamp "
                "FROM messages m "
                "WHERE m.role IN ('user', 'assistant', 'tool') "
                "ORDER BY m.id DESC LIMIT 25"
            ).fetchall()

            return {
                "totals": dict(totals) if totals else {},
                "sessions": [dict(r) for r in sess_rows],
                "models": [dict(r) for r in model_rows],
                "messages": [dict(r) for r in msg_rows],
            }

        loaded = query_sqlite_ro(db, _load)
        if loaded is None:
            return {
                "name": prof_name,
                "has_db": True,
                "total_sessions": 0,
                "active_sessions": 0,
                "message_count": 0,
                "tokens": empty_tokens(),
                "estimated_cost_usd": 0.0,
                "actual_cost_usd": 0.0,
                "models": [],
                "sessions": [],
                "activity": [],
                "error": "state.db unreadable",
            }
        data = loaded
        cache[str(db)] = {"sig": sig, "data": data}

    totals = data["totals"]
    tokens = empty_tokens()
    add_tokens(
        tokens,
        inp=totals.get("inp"),
        out=totals.get("out"),
        cache_read=totals.get("cr"),
        cache_write=totals.get("cw"),
        reasoning=totals.get("reas"),
    )

    sessions: list[dict[str, Any]] = []
    active_count = 0
    for r in data["sessions"]:
        last_ts = parse_ts(r.get("last_activity_at")) or parse_ts(r.get("started_at"))
        turn_started = parse_ts(r.get("turn_started_at"))
        ended_at = parse_ts(r.get("ended_at"))
        is_active = bool(turn_started is not None) or (
            ended_at is None and last_ts is not None and (now - last_ts) <= ACTIVE_WINDOW_SECONDS
        )
        if is_active:
            active_count += 1
        st = "active" if is_active else ("open" if ended_at is None else "ended")
        sessions.append({
            "id": r.get("id"),
            "agent": "hermes",
            "profile": prof_name,
            "source": r.get("source"),
            "title": trunc(r.get("title"), 90) or trunc(r.get("last_activity_description"), 90) or r.get("id"),
            "model": r.get("model"),
            "provider": r.get("billing_provider"),
            "cwd": r.get("cwd"),
            "branch": r.get("git_branch"),
            "status": st,
            "active": is_active,
            "messages": safe_int(r.get("message_count")),
            "tool_calls": safe_int(r.get("tool_call_count")),
            "api_calls": safe_int(r.get("api_call_count")),
            "tokens": {
                "input": safe_int(r.get("input_tokens")),
                "output": safe_int(r.get("output_tokens")),
                "cache_read": safe_int(r.get("cache_read_tokens")),
                "cache_write": safe_int(r.get("cache_write_tokens")),
                "reasoning": safe_int(r.get("reasoning_tokens")),
            },
            "estimated_cost_usd": round(safe_float(r.get("estimated_cost_usd"), 0.0) or 0.0, 6),
            "actual_cost_usd": safe_float(r.get("actual_cost_usd")),
            "started_at": parse_ts(r.get("started_at")),
            "ended_at": ended_at,
            "last_activity_at": last_ts,
            "pinned": bool(r.get("pinned")),
            "archived": bool(r.get("archived")),
        })

    activity: list[dict[str, Any]] = []
    for m in data["messages"]:
        role = m.get("role")
        tool_names = _parse_tool_calls(m.get("tool_calls"))
        if tool_names:
            summary = f"Called {', '.join(tool_names[:3])}"
            kind = "tool_call"
            tool = tool_names[0]
        elif role == "tool":
            tool = m.get("tool_name")
            summary = f"Tool result: {tool or 'tool'}"
            kind = "tool_result"
        elif role == "user":
            tool = None
            summary = trunc(m.get("content"), 120) or "User message"
            kind = "user"
        else:
            tool = None
            summary = trunc(m.get("content"), 120)
            if not summary:
                continue
            kind = "assistant"
        activity.append({
            "agent": "hermes",
            "profile": prof_name,
            "session_id": m.get("session_id"),
            "kind": kind,
            "tool": tool,
            "summary": summary,
            "timestamp": parse_ts(m.get("timestamp")),
        })

    return {
        "name": prof_name,
        "has_db": True,
        "total_sessions": safe_int(totals.get("sc")),
        "active_sessions": active_count,
        "message_count": safe_int(totals.get("mc")),
        "tokens": tokens,
        "estimated_cost_usd": round(safe_float(totals.get("est"), 0.0) or 0.0, 6),
        "actual_cost_usd": round(safe_float(totals.get("act"), 0.0) or 0.0, 6),
        "models": data["models"],
        "sessions": sessions,
        "activity": activity,
    }


def collect(
    home: Path | None = None,
    cache: dict[str, Any] | None = None,
    now: float | None = None,
) -> dict[str, Any]:
    root = home or default_home()
    if cache is None:
        cache = {}
    ts = now if now is not None else time.time()

    if not root.is_dir():
        return base_snapshot("hermes", "Hermes", available=False)

    profiles_list = discover_profiles(root)
    gateway = _read_gateway(root, ts)
    cron = _read_cron(profiles_list)
    kanban = _read_kanban(root)
    projects = _read_projects(root)

    profile_summaries: list[dict[str, Any]] = []
    all_sessions: list[dict[str, Any]] = []
    all_activity: list[dict[str, Any]] = []
    model_agg: dict[tuple[str, str], dict[str, Any]] = {}
    total_tokens = empty_tokens()
    total_sessions = 0
    total_messages = 0
    active_sessions = 0
    est_cost = 0.0
    act_cost = 0.0

    for pname, pdir in profiles_list:
        pinfo = _read_profile_state(pname, pdir, cache, ts)
        total_sessions += pinfo["total_sessions"]
        total_messages += pinfo["message_count"]
        active_sessions += pinfo["active_sessions"]
        est_cost += pinfo["estimated_cost_usd"]
        act_cost += pinfo["actual_cost_usd"]
        for k in total_tokens:
            total_tokens[k] += pinfo["tokens"][k]
        all_sessions.extend(pinfo["sessions"])
        all_activity.extend(pinfo["activity"])
        for mr in pinfo["models"]:
            key = (str(mr.get("model") or "unknown"), str(mr.get("billing_provider") or ""))
            entry = model_agg.setdefault(key, {
                "model": key[0],
                "provider": key[1] or None,
                "calls": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "cache_read_tokens": 0,
                "reasoning_tokens": 0,
                "estimated_cost_usd": 0.0,
            })
            entry["calls"] += safe_int(mr.get("calls"))
            entry["input_tokens"] += safe_int(mr.get("inp"))
            entry["output_tokens"] += safe_int(mr.get("out"))
            entry["cache_read_tokens"] += safe_int(mr.get("cr"))
            entry["reasoning_tokens"] += safe_int(mr.get("reas"))
            entry["estimated_cost_usd"] += safe_float(mr.get("est"), 0.0) or 0.0

        profile_summaries.append({
            "name": pname,
            "has_db": pinfo["has_db"],
            "total_sessions": pinfo["total_sessions"],
            "active_sessions": pinfo["active_sessions"],
            "messages": pinfo["message_count"],
            "estimated_cost_usd": round(pinfo["estimated_cost_usd"], 6),
        })

    all_sessions.sort(key=lambda s: s.get("last_activity_at") or s.get("started_at") or 0, reverse=True)
    all_activity.sort(key=lambda a: a.get("timestamp") or 0, reverse=True)

    models = sorted(
        (
            {**v, "estimated_cost_usd": round(v["estimated_cost_usd"], 6)}
            for v in model_agg.values()
        ),
        key=lambda x: x["input_tokens"] + x["output_tokens"],
        reverse=True,
    )[:12]

    estop_path = root / "ESTOP"
    paused = estop_path.exists()
    pause_reason = None
    if paused:
        raw_estop = read_json(estop_path)
        if isinstance(raw_estop, dict):
            pause_reason = trunc(raw_estop.get("reason"), 200)
        else:
            try:
                pause_reason = trunc(estop_path.read_text(encoding="utf-8", errors="replace"), 200)
            except OSError:
                pause_reason = None

    gw_active = safe_int(gateway.get("active_agents"))
    total_active = max(active_sessions, gw_active)
    needs_attention = safe_int(gateway.get("needs_attention")) + safe_int(cron.get("failed_runs"))
    if paused:
        status = "paused"
    elif total_active > 0 or gateway.get("active_work"):
        status = "running"
    elif gateway.get("state") == "running":
        status = "online"
    else:
        status = "idle"

    last_ts = all_sessions[0]["last_activity_at"] if all_sessions else gateway.get("updated_at")
    snap = base_snapshot("hermes", "Hermes", available=True)
    snap.update({
        "status": status,
        "paused": paused,
        "pause_reason": pause_reason,
        "version": gateway.get("version"),
        "active_sessions": total_active,
        "total_sessions": total_sessions,
        "total_messages": total_messages,
        "needs_attention": needs_attention,
        "last_activity_at": last_ts,
        "tokens": total_tokens,
        "estimated_cost_usd": round(est_cost, 6),
        "actual_cost_usd": round(act_cost, 6),
        "models": models,
        "sessions": all_sessions[:MAX_SESSIONS],
        "recent_activity": all_activity[:MAX_ACTIVITY],
        "gateway": gateway,
        "profiles": profile_summaries,
        "cron": cron,
        "kanban": kanban,
        "projects": projects,
    })
    return snap


def read_messages(
    session_id: str,
    profile: str = "default",
    limit: int = 40,
    home: Path | None = None,
) -> list[dict[str, Any]]:
    root = home or default_home()
    prof_dir = root if profile == "default" else root / "profiles" / profile
    db = prof_dir / "state.db"
    if not db.is_file():
        return []
    bounded = max(1, min(int(limit), 100))

    def _load(con: sqlite3.Connection) -> list[dict[str, Any]]:
        rows = con.execute(
            "SELECT id, role, content, tool_name, tool_calls, timestamp, finish_reason "
            "FROM messages WHERE session_id = ? AND role IN ('user', 'assistant', 'tool') "
            "ORDER BY id DESC LIMIT ?",
            (session_id, bounded),
        ).fetchall()
        out = []
        for r in reversed(rows):
            tools = _parse_tool_calls(r["tool_calls"])
            text = trunc(r["content"], 800)
            out.append({
                "id": r["id"],
                "role": r["role"],
                "text": text,
                "tool": r["tool_name"] or (tools[0] if tools else None),
                "tools": tools if tools else None,
                "timestamp": parse_ts(r["timestamp"]),
            })
        return out

    return query_sqlite_ro(db, _load) or []


def read_kanban_tasks(
    status: str | None = None,
    limit: int = 30,
    home: Path | None = None,
) -> list[dict[str, Any]]:
    root = home or default_home()
    db = root / "kanban.db"
    if not db.is_file():
        return []
    bounded = max(1, min(int(limit), 100))

    def _load(con: sqlite3.Connection) -> list[dict[str, Any]]:
        if status:
            rows = con.execute(
                "SELECT id, title, assignee, status, priority, created_at, started_at, "
                "completed_at, last_failure_error, result, model_override "
                "FROM tasks WHERE status = ? ORDER BY COALESCE(started_at, created_at) DESC LIMIT ?",
                (status, bounded),
            ).fetchall()
        else:
            rows = con.execute(
                "SELECT id, title, assignee, status, priority, created_at, started_at, "
                "completed_at, last_failure_error, result, model_override "
                "FROM tasks ORDER BY COALESCE(started_at, created_at) DESC LIMIT ?",
                (bounded,),
            ).fetchall()
        return [
            {
                "id": r["id"],
                "title": trunc(r["title"], 120),
                "assignee": r["assignee"],
                "status": r["status"],
                "priority": safe_int(r["priority"]),
                "created_at": parse_ts(r["created_at"]),
                "started_at": parse_ts(r["started_at"]),
                "completed_at": parse_ts(r["completed_at"]),
                "error": trunc(r["last_failure_error"], 200),
                "result": trunc(r["result"], 240),
                "model_override": r["model_override"],
            }
            for r in rows
        ]

    return query_sqlite_ro(db, _load) or []
