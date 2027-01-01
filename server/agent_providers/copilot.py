"""Read-only collector for GitHub Copilot CLI (~/.copilot)."""
from __future__ import annotations

import re
import sqlite3
import time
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
    read_jsonl_tail,
    safe_float,
    safe_int,
    sqlite_sig,
    trunc,
)

LOCK_PID_RE = re.compile(r"^inuse\.(\d+)\.")
ACTIVE_WINDOW_SECONDS = 90.0
MAX_SESSIONS = 12
MAX_ACTIVITY = 15


def default_home() -> Path:
    return Path.home() / ".copilot"


def _active_pids_by_session(root: Path) -> dict[str, list[int]]:
    active: dict[str, list[int]] = {}
    ss = root / "session-state"
    if not ss.is_dir():
        return active
    try:
        for entry in ss.iterdir():
            if not entry.is_dir() or entry.name.startswith("."):
                continue
            pids: list[int] = []
            try:
                for child in entry.iterdir():
                    m = LOCK_PID_RE.match(child.name)
                    if m:
                        pid = int(m.group(1))
                        if pid_alive(pid) and pid not in pids:
                            pids.append(pid)
            except OSError:
                continue
            if pids:
                active[entry.name] = pids
    except OSError:
        pass
    return active


def _recent_events(root: Path, session_ids: list[str], cache: dict[str, Any]) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    ss = root / "session-state"
    if not ss.is_dir():
        return events

    for sid in session_ids[:3]:
        ev_file = ss / sid / "events.jsonl"
        if not ev_file.is_file():
            continue
        sig = file_sig(ev_file)
        ckey = f"ev:{sid}"
        cached = cache.get(ckey)
        if cached and cached["sig"] == sig:
            events.extend(cached["items"])
            continue
        items: list[dict[str, Any]] = []
        for obj in reversed(read_jsonl_tail(ev_file, max_bytes=196_608, max_lines=120)):
            etype = obj.get("type")
            data = obj.get("data") if isinstance(obj.get("data"), dict) else {}
            ts = parse_ts(obj.get("timestamp"))
            if etype == "tool.execution_start":
                tool = data.get("toolName") or data.get("tool") or "tool"
                args = data.get("arguments")
                arg_hint = ""
                if isinstance(args, dict):
                    path = args.get("path") or args.get("command") or args.get("query")
                    if path:
                        arg_hint = f": {trunc(path, 80)}"
                items.append({
                    "agent": "copilot",
                    "session_id": sid,
                    "kind": "tool_call",
                    "tool": str(tool),
                    "summary": trunc(f"{tool}{arg_hint}", 130),
                    "timestamp": ts,
                })
            elif etype == "assistant.message":
                txt = trunc(data.get("content"), 120)
                if txt:
                    items.append({
                        "agent": "copilot",
                        "session_id": sid,
                        "kind": "assistant",
                        "tool": None,
                        "summary": txt,
                        "timestamp": ts,
                    })
            elif etype == "user.message":
                txt = trunc(data.get("content") or data.get("prompt"), 120)
                if txt:
                    items.append({
                        "agent": "copilot",
                        "session_id": sid,
                        "kind": "user",
                        "tool": None,
                        "summary": txt,
                        "timestamp": ts,
                    })
            elif etype == "permission.requested":
                items.append({
                    "agent": "copilot",
                    "session_id": sid,
                    "kind": "permission_requested",
                    "tool": data.get("toolName"),
                    "summary": "Waiting for permission",
                    "timestamp": ts,
                })
            elif etype == "subagent.started":
                items.append({
                    "agent": "copilot",
                    "session_id": sid,
                    "kind": "subagent",
                    "tool": None,
                    "summary": trunc(f"Subagent: {data.get('name') or data.get('role') or 'started'}", 100),
                    "timestamp": ts,
                })
            if len(items) >= 10:
                break
        cache[ckey] = {"sig": sig, "items": items}
        events.extend(items)

    events.sort(key=lambda e: e.get("timestamp") or 0, reverse=True)
    return events[:MAX_ACTIVITY]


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
        return base_snapshot("copilot", "Copilot", available=False)

    db = root / "session-store.db"
    open_state = read_json(root / "open-sessions-state.json")
    open_map = open_state if isinstance(open_state, dict) else {}
    live_pids = _active_pids_by_session(root)

    sig = sqlite_sig(db)
    cached = cache.get("copilot_db")
    if cached and cached["sig"] == sig:
        data = cached["data"]
    else:
        loaded = query_sqlite_ro(
            db,
            lambda con: {
                "total_sessions": safe_int(con.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]),
                "total_turns": safe_int(con.execute("SELECT COUNT(*) FROM turns").fetchone()[0]),
                "total_checkpoints": safe_int(con.execute("SELECT COUNT(*) FROM checkpoints").fetchone()[0]),
                "sessions": [
                    dict(r)
                    for r in con.execute(
                        "SELECT s.id, s.cwd, s.repository, s.branch, s.host_type, s.summary, "
                        "s.created_at, s.updated_at, "
                        "(SELECT COUNT(*) FROM turns t WHERE t.session_id = s.id) AS turn_count, "
                        "(SELECT COUNT(*) FROM session_files f WHERE f.session_id = s.id) AS file_count "
                        "FROM sessions s ORDER BY s.updated_at DESC LIMIT 20"
                    ).fetchall()
                ],
                "usage_totals": dict(
                    con.execute(
                        "SELECT COUNT(*) AS reqs, "
                        "COALESCE(SUM(input_tokens), 0) AS inp, "
                        "COALESCE(SUM(output_tokens), 0) AS out, "
                        "COALESCE(SUM(cache_read_tokens), 0) AS cr, "
                        "COALESCE(SUM(cache_write_tokens), 0) AS cw, "
                        "COALESCE(SUM(reasoning_tokens), 0) AS reas, "
                        "AVG(duration_ms) AS avg_dur, AVG(time_to_first_token_ms) AS avg_ttft, "
                        "MAX(created_at) AS last_event "
                        "FROM assistant_usage_events"
                    ).fetchone()
                ),
                "models": [
                    dict(r)
                    for r in con.execute(
                        "SELECT model, COUNT(*) AS requests, "
                        "COALESCE(SUM(input_tokens), 0) AS inp, "
                        "COALESCE(SUM(output_tokens), 0) AS out, "
                        "COALESCE(SUM(cache_read_tokens), 0) AS cr, "
                        "COALESCE(SUM(reasoning_tokens), 0) AS reas, "
                        "AVG(duration_ms) AS avg_dur "
                        "FROM assistant_usage_events GROUP BY model "
                        "ORDER BY (SUM(input_tokens) + SUM(output_tokens)) DESC LIMIT 10"
                    ).fetchall()
                ],
            },
        )
        data = loaded or {
            "total_sessions": 0,
            "total_turns": 0,
            "total_checkpoints": 0,
            "sessions": [],
            "usage_totals": {},
            "models": [],
        }
        cache["copilot_db"] = {"sig": sig, "data": data}

    sessions: list[dict[str, Any]] = []
    active_sessions = 0
    seen_ids: list[str] = []
    for r in data["sessions"]:
        sid = str(r["id"])
        seen_ids.append(sid)
        os_entry = open_map.get(sid) if isinstance(open_map.get(sid), dict) else {}
        working = bool(os_entry.get("working"))
        pids = live_pids.get(sid, [])
        upd = parse_ts(r.get("updated_at"))
        ev_file = root / "session-state" / sid / "events.jsonl"
        ev_sig = file_sig(ev_file)
        if ev_sig:
            ev_mtime = ev_sig[0] / 1e9
            if upd is None or ev_mtime > upd:
                upd = ev_mtime
        is_active = working or bool(pids) or (upd is not None and (ts - upd) <= ACTIVE_WINDOW_SECONDS)
        if is_active:
            active_sessions += 1
        sessions.append({
            "id": sid,
            "agent": "copilot",
            "title": trunc(r.get("summary"), 90) or sid,
            "cwd": r.get("cwd"),
            "repository": r.get("repository"),
            "branch": r.get("branch"),
            "status": "running" if working else ("active" if pids or is_active else "idle"),
            "active": is_active,
            "working": working,
            "live_pids": pids,
            "turns": safe_int(r.get("turn_count")),
            "files_touched": safe_int(r.get("file_count")),
            "created_at": parse_ts(r.get("created_at")),
            "last_activity_at": upd,
        })

    # Prioritize active sessions for event tail inspection
    ev_order = [s["id"] for s in sessions if s["active"]] + [s["id"] for s in sessions if not s["active"]]
    activity = _recent_events(root, ev_order or list(live_pids.keys()), cache)

    ut = data["usage_totals"]
    tokens = empty_tokens()
    add_tokens(
        tokens,
        inp=ut.get("inp"),
        out=ut.get("out"),
        cache_read=ut.get("cr"),
        cache_write=ut.get("cw"),
        reasoning=ut.get("reas"),
    )

    models = [
        {
            "model": m.get("model") or "unknown",
            "requests": safe_int(m.get("requests")),
            "input_tokens": safe_int(m.get("inp")),
            "output_tokens": safe_int(m.get("out")),
            "cache_read_tokens": safe_int(m.get("cr")),
            "reasoning_tokens": safe_int(m.get("reas")),
            "avg_duration_ms": round(safe_float(m.get("avg_dur"), 0.0) or 0.0, 1),
        }
        for m in data["models"]
    ]

    last_ts = max(
        [t for t in [
            sessions[0]["last_activity_at"] if sessions else None,
            activity[0]["timestamp"] if activity else None,
            parse_ts(ut.get("last_event")),
        ] if t is not None],
        default=None,
    )
    status = "running" if any(s["working"] for s in sessions) else ("active" if active_sessions > 0 else "idle")

    snap = base_snapshot("copilot", "Copilot", available=True)
    snap.update({
        "status": status,
        "active_sessions": active_sessions,
        "total_sessions": data["total_sessions"],
        "total_turns": data["total_turns"],
        "total_checkpoints": data["total_checkpoints"],
        "total_requests": safe_int(ut.get("reqs")),
        "avg_duration_ms": round(safe_float(ut.get("avg_dur"), 0.0) or 0.0, 1) if ut.get("avg_dur") is not None else None,
        "avg_ttft_ms": round(safe_float(ut.get("avg_ttft"), 0.0) or 0.0, 1) if ut.get("avg_ttft") is not None else None,
        "last_activity_at": last_ts,
        "tokens": tokens,
        "models": models,
        "sessions": sessions[:MAX_SESSIONS],
        "recent_activity": activity,
    })
    return snap


def read_messages(session_id: str, limit: int = 40, home: Path | None = None) -> list[dict[str, Any]]:
    root = home or default_home()
    db = root / "session-store.db"
    if not db.is_file():
        return []
    bounded = max(1, min(int(limit), 100))

    def _load(con: sqlite3.Connection) -> list[dict[str, Any]]:
        rows = con.execute(
            "SELECT turn_index, user_message, assistant_response, timestamp "
            "FROM turns WHERE session_id = ? ORDER BY turn_index DESC LIMIT ?",
            (session_id, max(1, bounded // 2)),
        ).fetchall()
        out = []
        for r in reversed(rows):
            ts = parse_ts(r["timestamp"])
            if r["user_message"]:
                out.append({
                    "id": f"{r['turn_index']}-u",
                    "role": "user",
                    "text": trunc(r["user_message"], 800),
                    "tool": None,
                    "timestamp": ts,
                })
            if r["assistant_response"]:
                out.append({
                    "id": f"{r['turn_index']}-a",
                    "role": "assistant",
                    "text": trunc(r["assistant_response"], 800),
                    "tool": None,
                    "timestamp": ts,
                })
        return out[-bounded:]

    return query_sqlite_ro(db, _load) or []
