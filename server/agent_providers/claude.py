"""Read-only collector for Claude Code (~/.claude)."""
from __future__ import annotations

import json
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
    read_json,
    read_jsonl_tail,
    safe_int,
    trunc,
)

ACTIVE_WINDOW_SECONDS = 90.0
MAX_SCAN_FILES = 20
MAX_SESSIONS = 12
MAX_ACTIVITY = 12


def default_home() -> Path:
    return Path.home() / ".claude"


def _extract_content_text(content: Any, limit: int = 160) -> tuple[str | None, str | None]:
    if isinstance(content, str):
        return trunc(content, limit), None
    if isinstance(content, list):
        texts: list[str] = []
        tool_name: str | None = None
        for part in content:
            if not isinstance(part, dict):
                continue
            ptype = part.get("type")
            if ptype == "text" and isinstance(part.get("text"), str):
                texts.append(part["text"])
            elif ptype == "tool_use" and isinstance(part.get("name"), str) and not tool_name:
                tool_name = part["name"]
        if texts:
            return trunc(" ".join(texts), limit), tool_name
        if tool_name:
            return f"Called {tool_name}", tool_name
    return None, None


def _parse_session_file(path: Path, cache: dict[str, Any]) -> dict[str, Any]:
    sig = file_sig(path)
    ckey = str(path)
    cached = cache.get(ckey)
    if cached and cached["sig"] == sig:
        return cached["data"]

    title = None
    last_prompt = None
    cwd = None
    branch = None
    version = None
    model = None
    last_ts = None
    msg_count = 0
    tokens = empty_tokens()
    activity: list[dict[str, Any]] = []
    model_usage: dict[str, dict[str, int]] = {}

    # Scan file line-by-line carefully (bounded size) for accurate token totals & titles,
    # keeping only a small activity buffer.
    try:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(obj, dict):
                    continue
                etype = obj.get("type")
                ts = parse_ts(obj.get("timestamp"))
                if ts is not None and (last_ts is None or ts > last_ts):
                    last_ts = ts
                if not cwd and isinstance(obj.get("cwd"), str):
                    cwd = obj["cwd"]
                if not branch and isinstance(obj.get("gitBranch"), str):
                    branch = obj["gitBranch"]
                if not version and isinstance(obj.get("version"), str):
                    version = obj["version"]

                if etype == "ai-title" and isinstance(obj.get("aiTitle"), str):
                    title = trunc(obj["aiTitle"], 90)
                elif etype == "agent-name" and not title and isinstance(obj.get("agentName"), str):
                    title = trunc(obj["agentName"], 90)
                elif etype == "last-prompt" and isinstance(obj.get("lastPrompt"), str):
                    last_prompt = trunc(obj["lastPrompt"], 90)
                elif etype in ("user", "assistant"):
                    msg_count += 1
                    msg = obj.get("message") if isinstance(obj.get("message"), dict) else {}
                    if etype == "assistant":
                        mname = msg.get("model")
                        if isinstance(mname, str) and mname and not mname.startswith("<"):
                            model = mname
                        usage = msg.get("usage")
                        if isinstance(usage, dict):
                            inp = usage.get("input_tokens")
                            out = usage.get("output_tokens")
                            cr = usage.get("cache_read_input_tokens")
                            cw = usage.get("cache_creation_input_tokens")
                            add_tokens(tokens, inp=inp, out=out, cache_read=cr, cache_write=cw)
                            mk = model or "unknown"
                            mu = model_usage.setdefault(
                                mk, {"requests": 0, "input_tokens": 0, "output_tokens": 0, "cache_read_tokens": 0}
                            )
                            mu["requests"] += 1
                            mu["input_tokens"] += max(0, safe_int(inp))
                            mu["output_tokens"] += max(0, safe_int(out))
                            mu["cache_read_tokens"] += max(0, safe_int(cr))
                    text, tool = _extract_content_text(msg.get("content"), 130)
                    if text:
                        activity.append({
                            "agent": "claude",
                            "session_id": path.stem,
                            "kind": "tool_call" if tool and etype == "assistant" else etype,
                            "tool": tool,
                            "summary": text,
                            "timestamp": ts,
                        })
                        if len(activity) > 8:
                            activity.pop(0)
    except OSError:
        pass

    mtime = (sig[0] / 1e9) if sig else None
    if last_ts is None:
        last_ts = mtime

    data = {
        "id": path.stem,
        "project": path.parent.name,
        "title": title or last_prompt or path.stem,
        "cwd": cwd,
        "branch": branch,
        "version": version,
        "model": model,
        "messages": msg_count,
        "tokens": tokens,
        "model_usage": model_usage,
        "last_activity_at": last_ts,
        "mtime": mtime,
        "activity": list(reversed(activity)),
    }
    cache[ckey] = {"sig": sig, "data": data}
    return data


def _read_live_sessions(root: Path) -> set[str]:
    live: set[str] = set()
    sdir = root / "sessions"
    if not sdir.is_dir():
        return live
    try:
        for f in sdir.glob("*.json"):
            obj = read_json(f)
            if not isinstance(obj, dict):
                continue
            pid = obj.get("pid")
            if pid_alive(pid):
                sid = obj.get("sessionId") or obj.get("session_id") or f.stem
                live.add(str(sid))
    except OSError:
        pass
    return live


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
        return base_snapshot("claude", "Claude Code", available=False)

    live_ids = _read_live_sessions(root)
    proj_dir = root / "projects"
    jsonl_files: list[Path] = []
    if proj_dir.is_dir():
        try:
            for p in proj_dir.iterdir():
                if p.is_dir():
                    jsonl_files.extend(p.glob("*.jsonl"))
        except OSError:
            pass

    total_files = len(jsonl_files)
    jsonl_files.sort(key=lambda f: (file_sig(f) or (0, 0))[0], reverse=True)

    sessions: list[dict[str, Any]] = []
    all_activity: list[dict[str, Any]] = []
    total_tokens = empty_tokens()
    model_agg: dict[str, dict[str, Any]] = {}
    version = None
    active_sessions = 0

    for f in jsonl_files[:MAX_SCAN_FILES]:
        parsed = _parse_session_file(f, cache)
        if not version and parsed["version"]:
            version = parsed["version"]
        for k in total_tokens:
            total_tokens[k] += parsed["tokens"][k]
        for mk, mv in parsed["model_usage"].items():
            entry = model_agg.setdefault(
                mk, {"model": mk, "requests": 0, "input_tokens": 0, "output_tokens": 0, "cache_read_tokens": 0}
            )
            for fk in ("requests", "input_tokens", "output_tokens", "cache_read_tokens"):
                entry[fk] += mv[fk]
        is_live = parsed["id"] in live_ids or (
            parsed["mtime"] is not None and (ts - parsed["mtime"]) <= ACTIVE_WINDOW_SECONDS
        )
        if is_live:
            active_sessions += 1
        sessions.append({
            "id": parsed["id"],
            "agent": "claude",
            "title": parsed["title"],
            "model": parsed["model"],
            "cwd": parsed["cwd"],
            "branch": parsed["branch"],
            "status": "active" if is_live else "idle",
            "active": is_live,
            "messages": parsed["messages"],
            "tokens": dict(parsed["tokens"]),
            "last_activity_at": parsed["last_activity_at"],
        })
        all_activity.extend(parsed["activity"])

    all_activity.sort(key=lambda a: a.get("timestamp") or 0, reverse=True)
    sessions.sort(key=lambda s: s.get("last_activity_at") or 0, reverse=True)

    models = sorted(
        model_agg.values(),
        key=lambda m: m["input_tokens"] + m["output_tokens"] + m["cache_read_tokens"],
        reverse=True,
    )[:10]

    tasks_count = 0
    tdir = root / "tasks"
    if tdir.is_dir():
        try:
            tasks_count = sum(1 for _ in tdir.iterdir())
        except OSError:
            pass

    last_ts = sessions[0]["last_activity_at"] if sessions else None
    status = "active" if active_sessions > 0 else "idle"

    snap = base_snapshot("claude", "Claude Code", available=True)
    snap.update({
        "status": status,
        "version": version,
        "active_sessions": active_sessions,
        "total_sessions": total_files,
        "live_pid_sessions": len(live_ids),
        "task_dirs": tasks_count,
        "last_activity_at": last_ts,
        "tokens": total_tokens,
        "models": models,
        "sessions": sessions[:MAX_SESSIONS],
        "recent_activity": all_activity[:MAX_ACTIVITY],
    })
    return snap


def read_messages(session_id: str, limit: int = 40, home: Path | None = None) -> list[dict[str, Any]]:
    root = home or default_home()
    proj_dir = root / "projects"
    if not proj_dir.is_dir():
        return []
    target: Path | None = None
    try:
        for p in proj_dir.iterdir():
            if not p.is_dir():
                continue
            cand = p / f"{session_id}.jsonl"
            if cand.is_file():
                target = cand
                break
    except OSError:
        return []
    if target is None:
        return []
    bounded = max(1, min(int(limit), 100))
    out: list[dict[str, Any]] = []
    for obj in read_jsonl_tail(target, max_bytes=524_288, max_lines=300):
        etype = obj.get("type")
        if etype not in ("user", "assistant"):
            continue
        msg = obj.get("message") if isinstance(obj.get("message"), dict) else {}
        text, tool = _extract_content_text(msg.get("content"), 800)
        if not text:
            continue
        out.append({
            "id": obj.get("uuid") or obj.get("requestId"),
            "role": etype,
            "text": text,
            "tool": tool,
            "timestamp": parse_ts(obj.get("timestamp")),
        })
    return out[-bounded:]
