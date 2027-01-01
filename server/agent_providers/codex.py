"""Read-only collector for OpenAI Codex CLI (~/.codex)."""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any

from . import (
    add_tokens,
    base_snapshot,
    empty_tokens,
    parse_ts,
    pid_alive,
    query_sqlite_ro,
    read_json,
    safe_int,
    sqlite_sig,
    trunc,
)

ACTIVE_WINDOW_SECONDS = 90.0
MAX_SESSIONS = 12
MAX_ACTIVITY = 12


def default_home() -> Path:
    return Path.home() / ".codex"


def _daemon_alive(home: Path) -> tuple[bool, int | None]:
    pid_file = home / "app-server-daemon" / "daemon.pid"
    if not pid_file.is_file():
        return False, None
    try:
        raw = pid_file.read_text(encoding="utf-8", errors="replace").strip()
        pid = int(raw)
    except (OSError, ValueError):
        return False, None
    return pid_alive(pid), pid


def _extract_codex_item_text(item_type: str, item_json: str | None) -> tuple[str | None, str | None]:
    if not item_json:
        return None, None
    try:
        obj = json.loads(item_json)
    except ValueError:
        return None, None
    if not isinstance(obj, dict):
        return None, None
    if item_type == "userMessage":
        content = obj.get("content")
        if isinstance(content, list):
            texts = [c.get("text", "") for c in content if isinstance(c, dict) and isinstance(c.get("text"), str)]
            return trunc(" ".join(texts), 160), None
        return trunc(obj.get("text"), 160), None
    if item_type == "agentMessage":
        return trunc(obj.get("text"), 160), None
    if item_type == "commandExecution":
        cmd = obj.get("command")
        return trunc(f"Ran: {cmd}" if cmd else "Command execution", 140), "shell"
    if item_type == "fileChange":
        return "Edited files", "file_change"
    if item_type == "webSearch":
        return trunc(f"Search: {obj.get('query', '')}".strip(), 140), "web_search"
    if item_type == "mcpToolCall":
        tool = obj.get("tool") or obj.get("name")
        return trunc(f"MCP: {tool or 'tool'}", 120), str(tool) if tool else "mcp"
    return None, None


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
        return base_snapshot("codex", "Codex", available=False)

    ver_obj = read_json(root / "version.json")
    version = None
    if isinstance(ver_obj, dict):
        version = ver_obj.get("latest_version") or ver_obj.get("version")

    daemon_up, daemon_pid = _daemon_alive(root)
    state_db = root / "state_5.sqlite"
    hist_db = root / "thread_history_1.sqlite"
    goals_db = root / "goals_1.sqlite"
    queue_db = root / "queue_1.sqlite"

    sig = (sqlite_sig(state_db), sqlite_sig(hist_db), sqlite_sig(goals_db), sqlite_sig(queue_db))
    cached = cache.get("codex")
    if cached and cached["sig"] == sig:
        data = cached["data"]
    else:
        threads_info = query_sqlite_ro(
            state_db,
            lambda con: {
                "totals": dict(
                    con.execute(
                        "SELECT COUNT(*) AS cnt, COALESCE(SUM(tokens_used), 0) AS tok, "
                        "SUM(CASE WHEN archived = 1 THEN 1 ELSE 0 END) AS arch FROM threads"
                    ).fetchone()
                ),
                "rows": [
                    dict(r)
                    for r in con.execute(
                        "SELECT id, name, title, first_user_message, source, originator, "
                        "model, model_provider, cwd, git_branch, git_origin_url, tokens_used, "
                        "cli_version, archived, is_pinned, created_at_ms, created_at, "
                        "updated_at_ms, updated_at, recency_at_ms, recency_at "
                        "FROM threads ORDER BY COALESCE(updated_at_ms, updated_at * 1000) DESC LIMIT 20"
                    ).fetchall()
                ],
                "models": [
                    dict(r)
                    for r in con.execute(
                        "SELECT COALESCE(model, 'unknown') AS model, model_provider AS provider, "
                        "COUNT(*) AS threads, COALESCE(SUM(tokens_used), 0) AS tokens "
                        "FROM threads GROUP BY model, model_provider ORDER BY tokens DESC LIMIT 10"
                    ).fetchall()
                ],
            },
        )
        hist_info = query_sqlite_ro(
            hist_db,
            lambda con: {
                "turn_counts": dict(
                    con.execute("SELECT status, COUNT(*) FROM thread_turns GROUP BY status").fetchall()
                ),
                "running_threads": [
                    r[0]
                    for r in con.execute(
                        "SELECT DISTINCT thread_id FROM thread_turns WHERE status IN ('in_progress', 'running', 'started')"
                    ).fetchall()
                ],
                "recent_items": [
                    dict(r)
                    for r in con.execute(
                        "SELECT thread_id, item_type, created_at_ms, item_json "
                        "FROM thread_items WHERE item_type IN "
                        "('userMessage', 'agentMessage', 'commandExecution', 'fileChange', 'webSearch', 'mcpToolCall') "
                        "ORDER BY created_at_ms DESC LIMIT 25"
                    ).fetchall()
                ],
            },
        )
        goals_info = query_sqlite_ro(
            goals_db,
            lambda con: {
                "counts": dict(
                    con.execute("SELECT status, COUNT(*) FROM thread_goals GROUP BY status").fetchall()
                ),
                "active": [
                    dict(r)
                    for r in con.execute(
                        "SELECT thread_id, goal_id, objective, status, token_budget, tokens_used, updated_at_ms "
                        "FROM thread_goals WHERE status IN ('active', 'paused', 'blocked') "
                        "ORDER BY updated_at_ms DESC LIMIT 10"
                    ).fetchall()
                ],
            },
        )
        queued_count = query_sqlite_ro(
            queue_db,
            lambda con: safe_int(con.execute("SELECT COUNT(*) FROM queued_items").fetchone()[0]),
        )
        data = {
            "threads": threads_info or {"totals": {}, "rows": [], "models": []},
            "hist": hist_info or {"turn_counts": {}, "running_threads": [], "recent_items": []},
            "goals": goals_info or {"counts": {}, "active": []},
            "queued": safe_int(queued_count),
        }
        cache["codex"] = {"sig": sig, "data": data}

    running_ids = set(data["hist"]["running_threads"])
    sessions: list[dict[str, Any]] = []
    active_sessions = 0
    for r in data["threads"]["rows"]:
        upd = parse_ts(r.get("updated_at_ms")) or parse_ts(r.get("updated_at"))
        is_active = r["id"] in running_ids or (upd is not None and (ts - upd) <= ACTIVE_WINDOW_SECONDS)
        if is_active:
            active_sessions += 1
        title = (
            trunc(r.get("name"), 90)
            or trunc(r.get("title"), 90)
            or trunc(r.get("first_user_message"), 90)
            or r.get("id")
        )
        sessions.append({
            "id": r.get("id"),
            "agent": "codex",
            "source": r.get("originator") or r.get("source"),
            "title": title,
            "model": r.get("model"),
            "provider": r.get("model_provider"),
            "cwd": r.get("cwd"),
            "branch": r.get("git_branch"),
            "status": "active" if is_active else ("archived" if r.get("archived") else "idle"),
            "active": is_active,
            "tokens_used": safe_int(r.get("tokens_used")),
            "pinned": bool(r.get("is_pinned")),
            "archived": bool(r.get("archived")),
            "created_at": parse_ts(r.get("created_at_ms")) or parse_ts(r.get("created_at")),
            "last_activity_at": upd,
        })
        if not version and r.get("cli_version"):
            version = r.get("cli_version")

    activity: list[dict[str, Any]] = []
    for item in data["hist"]["recent_items"]:
        it = str(item.get("item_type") or "")
        summary, tool = _extract_codex_item_text(it, item.get("item_json"))
        if not summary:
            continue
        activity.append({
            "agent": "codex",
            "session_id": item.get("thread_id"),
            "kind": it,
            "tool": tool,
            "summary": summary,
            "timestamp": parse_ts(item.get("created_at_ms")),
        })

    totals = data["threads"]["totals"]
    tokens = empty_tokens()
    tok_total = max(0, safe_int(totals.get("tok")))
    # Codex state_5 stores combined tokens_used without input/output split.
    tokens["total"] = tok_total

    models = [
        {
            "model": m.get("model") or "unknown",
            "provider": m.get("provider"),
            "threads": safe_int(m.get("threads")),
            "total_tokens": safe_int(m.get("tokens")),
        }
        for m in data["threads"]["models"]
    ]

    goals_counts = data["goals"]["counts"]
    blocked_goals = safe_int(goals_counts.get("blocked"))
    turn_counts = data["hist"]["turn_counts"]
    failed_turns = safe_int(turn_counts.get("failed"))
    status = "running" if active_sessions > 0 else ("online" if daemon_up else "idle")
    last_ts = sessions[0]["last_activity_at"] if sessions else None

    snap = base_snapshot("codex", "Codex", available=True)
    snap.update({
        "status": status,
        "version": version,
        "daemon_running": daemon_up,
        "daemon_pid": daemon_pid if daemon_up else None,
        "active_sessions": active_sessions,
        "total_sessions": safe_int(totals.get("cnt")),
        "needs_attention": blocked_goals,
        "queued_items": data["queued"],
        "last_activity_at": last_ts,
        "tokens": tokens,
        "models": models,
        "sessions": sessions[:MAX_SESSIONS],
        "recent_activity": activity[:MAX_ACTIVITY],
        "turn_counts": {str(k): safe_int(v) for k, v in turn_counts.items()},
        "failed_turns": failed_turns,
        "goals": {
            "counts": {str(k): safe_int(v) for k, v in goals_counts.items()},
            "active": [
                {
                    "thread_id": g.get("thread_id"),
                    "objective": trunc(g.get("objective"), 120),
                    "status": g.get("status"),
                    "tokens_used": safe_int(g.get("tokens_used")),
                    "token_budget": g.get("token_budget"),
                    "updated_at": parse_ts(g.get("updated_at_ms")),
                }
                for g in data["goals"]["active"]
            ],
        },
    })
    return snap


def read_messages(session_id: str, limit: int = 40, home: Path | None = None) -> list[dict[str, Any]]:
    root = home or default_home()
    db = root / "thread_history_1.sqlite"
    if not db.is_file():
        return []
    bounded = max(1, min(int(limit), 100))

    def _load(con: sqlite3.Connection) -> list[dict[str, Any]]:
        rows = con.execute(
            "SELECT item_id, item_type, created_at_ms, item_json FROM thread_items "
            "WHERE thread_id = ? AND item_type IN ('userMessage', 'agentMessage', 'commandExecution', 'fileChange') "
            "ORDER BY created_at_ms DESC LIMIT ?",
            (session_id, bounded),
        ).fetchall()
        out = []
        for r in reversed(rows):
            it = str(r["item_type"])
            text, tool = _extract_codex_item_text(it, r["item_json"])
            role = "user" if it == "userMessage" else ("assistant" if it == "agentMessage" else "tool")
            out.append({
                "id": r["item_id"],
                "role": role,
                "text": text,
                "tool": tool,
                "timestamp": parse_ts(r["created_at_ms"]),
            })
        return out

    return query_sqlite_ro(db, _load) or []
