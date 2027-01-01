"""Read-only collector for Antigravity IDE & CLI (~/.gemini/antigravity*)."""
from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

from . import (
    add_tokens,
    base_snapshot,
    empty_tokens,
    file_sig,
    parse_ts,
    read_jsonl_head,
    read_jsonl_tail,
    safe_int,
    trunc,
)

USER_TAG_RE = re.compile(r"</?(?:USER_REQUEST|ADDITIONAL_METADATA|USER_SETTINGS_CHANGE)>")
ACTIVE_WINDOW_SECONDS = 60.0
MAX_SCAN = 20
MAX_SESSIONS = 12
MAX_ACTIVITY = 15


def default_homes() -> list[tuple[str, Path]]:
    base = Path.home() / ".gemini"
    return [
        ("cli", base / "antigravity-cli"),
        ("ide", base / "antigravity"),
    ]


def _extract_tool_names(tool_calls: Any) -> list[str]:
    if not isinstance(tool_calls, list):
        return []
    names: list[str] = []
    for tc in tool_calls:
        if isinstance(tc, dict) and isinstance(tc.get("name"), str) and tc["name"]:
            names.append(tc["name"])
    return names


def _clean_user_text(raw: Any, limit: int = 90) -> str | None:
    if not isinstance(raw, str):
        return None
    m = re.search(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", raw, re.S)
    text = m.group(1) if m else USER_TAG_RE.sub("", raw)
    return trunc(text, limit)


def _parse_transcript(
    conv_id: str,
    source: str,
    path: Path,
    cache: dict[str, Any],
) -> dict[str, Any]:
    sig = file_sig(path)
    ckey = str(path)
    cached = cache.get(ckey)
    if cached and cached["sig"] == sig:
        return cached["data"]

    title = None
    model = None
    steps = 0
    tool_calls_count = 0
    last_status = None
    last_type = None
    last_ts = None
    tokens = empty_tokens()
    activity: list[dict[str, Any]] = []
    model_usage: dict[str, dict[str, int]] = {}

    for obj in read_jsonl_head(path, max_bytes=32_768, max_lines=10):
        if obj.get("source") == "USER" or obj.get("type") == "USER_INPUT":
            txt = _clean_user_text(obj.get("content"), 90)
            if txt:
                title = txt
                break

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
                steps += 1
                ts = parse_ts(obj.get("created_at"))
                if ts is not None and (last_ts is None or ts > last_ts):
                    last_ts = ts
                last_status = obj.get("status") or last_status
                last_type = obj.get("type") or last_type
                mname = obj.get("model")
                if isinstance(mname, str) and mname:
                    model = mname
                inp = obj.get("input_tokens")
                out = obj.get("output_tokens")
                cr = obj.get("cache_read_tokens")
                if inp is not None or out is not None or cr is not None:
                    add_tokens(tokens, inp=inp, out=out, cache_read=cr)
                    mk = model or "unknown"
                    mu = model_usage.setdefault(
                        mk, {"steps": 0, "input_tokens": 0, "output_tokens": 0, "cache_read_tokens": 0}
                    )
                    mu["steps"] += 1
                    mu["input_tokens"] += max(0, safe_int(inp))
                    mu["output_tokens"] += max(0, safe_int(out))
                    mu["cache_read_tokens"] += max(0, safe_int(cr))
                tcs = _extract_tool_names(obj.get("tool_calls"))
                if tcs:
                    tool_calls_count += len(tcs)
                    activity.append({
                        "agent": "antigravity",
                        "source": source,
                        "session_id": conv_id,
                        "kind": "tool_call",
                        "tool": tcs[0],
                        "summary": f"Called {', '.join(tcs[:3])}",
                        "timestamp": ts,
                    })
                elif obj.get("type") in ("USER_INPUT", "PLANNER_RESPONSE"):
                    txt = _clean_user_text(obj.get("content"), 120) if obj.get("type") == "USER_INPUT" else trunc(obj.get("content"), 120)
                    if txt:
                        activity.append({
                            "agent": "antigravity",
                            "source": source,
                            "session_id": conv_id,
                            "kind": "user" if obj.get("type") == "USER_INPUT" else "assistant",
                            "tool": None,
                            "summary": txt,
                            "timestamp": ts,
                        })
                if len(activity) > 10:
                    activity.pop(0)
    except OSError:
        pass

    mtime = (sig[0] / 1e9) if sig else None
    if last_ts is None:
        last_ts = mtime

    data = {
        "id": conv_id,
        "source": source,
        "title": title or conv_id,
        "model": model,
        "steps": steps,
        "tool_calls": tool_calls_count,
        "last_status": last_status,
        "last_type": last_type,
        "tokens": tokens,
        "model_usage": model_usage,
        "last_activity_at": last_ts,
        "mtime": mtime,
        "activity": list(reversed(activity)),
    }
    cache[ckey] = {"sig": sig, "data": data}
    return data


def collect(
    homes: list[tuple[str, Path]] | None = None,
    cache: dict[str, Any] | None = None,
    now: float | None = None,
) -> dict[str, Any]:
    targets = homes if homes is not None else default_homes()
    if cache is None:
        cache = {}
    ts = now if now is not None else time.time()

    existing = [(src, p) for src, p in targets if p.is_dir()]
    if not existing:
        return base_snapshot("antigravity", "Antigravity", available=False)

    transcripts: list[tuple[str, str, Path, int]] = []
    total_conversations = 0
    for src, root in existing:
        brain = root / "brain"
        conv_dir = root / "conversations"
        counted_dbs = 0
        if conv_dir.is_dir():
            try:
                counted_dbs = sum(1 for _ in conv_dir.glob("*.db"))
            except OSError:
                pass
        brain_count = 0
        if brain.is_dir():
            try:
                for entry in brain.iterdir():
                    if not entry.is_dir() or entry.name == "tempmediaStorage":
                        continue
                    brain_count += 1
                    tf = entry / ".system_generated" / "logs" / "transcript_full.jsonl"
                    if tf.is_file():
                        sig = file_sig(tf)
                        transcripts.append((src, entry.name, tf, sig[0] if sig else 0))
            except OSError:
                pass
        total_conversations += max(counted_dbs, brain_count)

    transcripts.sort(key=lambda item: item[3], reverse=True)

    sessions: list[dict[str, Any]] = []
    all_activity: list[dict[str, Any]] = []
    total_tokens = empty_tokens()
    model_agg: dict[str, dict[str, Any]] = {}
    active_sessions = 0
    sources_present = [src for src, _ in existing]

    for src, conv_id, tf, _ in transcripts[:MAX_SCAN]:
        parsed = _parse_transcript(conv_id, src, tf, cache)
        for k in total_tokens:
            total_tokens[k] += parsed["tokens"][k]
        for mk, mv in parsed["model_usage"].items():
            entry = model_agg.setdefault(
                mk, {"model": mk, "steps": 0, "input_tokens": 0, "output_tokens": 0, "cache_read_tokens": 0}
            )
            for fk in ("steps", "input_tokens", "output_tokens", "cache_read_tokens"):
                entry[fk] += mv[fk]
        is_running = (
            (parsed["last_status"] is not None and str(parsed["last_status"]).upper() not in ("DONE", "ERROR", "CANCELLED"))
            or (parsed["mtime"] is not None and (ts - parsed["mtime"]) <= ACTIVE_WINDOW_SECONDS)
        )
        if is_running:
            active_sessions += 1
        sessions.append({
            "id": conv_id,
            "agent": "antigravity",
            "source": src,
            "title": parsed["title"],
            "model": parsed["model"],
            "steps": parsed["steps"],
            "tool_calls": parsed["tool_calls"],
            "status": "active" if is_running else "idle",
            "active": is_running,
            "last_status": parsed["last_status"],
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

    last_ts = sessions[0]["last_activity_at"] if sessions else None
    snap = base_snapshot("antigravity", "Antigravity", available=True)
    snap.update({
        "status": "active" if active_sessions > 0 else "idle",
        "sources": sources_present,
        "active_sessions": active_sessions,
        "total_sessions": total_conversations,
        "last_activity_at": last_ts,
        "tokens": total_tokens,
        "models": models,
        "sessions": sessions[:MAX_SESSIONS],
        "recent_activity": all_activity[:MAX_ACTIVITY],
    })
    return snap


def read_messages(
    session_id: str,
    limit: int = 40,
    homes: list[tuple[str, Path]] | None = None,
) -> list[dict[str, Any]]:
    targets = homes if homes is not None else default_homes()
    target: Path | None = None
    for _, root in targets:
        cand = root / "brain" / session_id / ".system_generated" / "logs" / "transcript_full.jsonl"
        if cand.is_file():
            target = cand
            break
    if target is None:
        return []
    bounded = max(1, min(int(limit), 100))
    out: list[dict[str, Any]] = []
    for obj in read_jsonl_tail(target, max_bytes=524_288, max_lines=300):
        otype = obj.get("type")
        tcs = _extract_tool_names(obj.get("tool_calls"))
        text = _clean_user_text(obj.get("content"), 800) if otype == "USER_INPUT" else trunc(obj.get("content"), 800)
        if not text and not tcs:
            continue
        role = "user" if otype == "USER_INPUT" else "assistant"
        out.append({
            "id": str(obj.get("step_index")),
            "role": role,
            "text": text or (f"Called {', '.join(tcs[:3])}" if tcs else None),
            "tool": tcs[0] if tcs else None,
            "tools": tcs if tcs else None,
            "timestamp": parse_ts(obj.get("created_at")),
        })
    return out[-bounded:]
