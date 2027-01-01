"""Shared read-only helpers for local AI agent providers (stdlib only)."""
from __future__ import annotations

import datetime as _dt
import json
import os
import re
import sqlite3
import urllib.parse
from pathlib import Path
from typing import Any

SAFE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:@/=-]{0,127}$")
SAFE_PROFILE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
SAFE_MODEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/+-]{0,127}$")
SECRET_RE = re.compile(
    r"(?:sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]{20,}|"
    r"AIza[0-9A-Za-z_-]{20,}|Bearer\s+[A-Za-z0-9._-]{20,})"
)


def redact_secrets(text: str) -> str:
    return SECRET_RE.sub("<redacted>", text)


def trunc(value: Any, limit: int = 240) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    text = re.sub(r"\s+", " ", redact_secrets(text))
    if len(text) > limit:
        return text[: limit - 1].rstrip() + "…"
    return text


def safe_int(value: Any, default: int = 0) -> int:
    if isinstance(value, bool) or value is None:
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def safe_float(value: Any, default: float | None = None) -> float | None:
    if isinstance(value, bool) or value is None:
        return default
    try:
        val = float(value)
        return val if val == val and abs(val) != float("inf") else default
    except (TypeError, ValueError):
        return default


def parse_ts(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        num = float(value)
        if num <= 0:
            return None
        if num > 1e12:
            return num / 1000.0
        return num
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return None
        try:
            num = float(raw)
            return parse_ts(num)
        except ValueError:
            pass
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        try:
            dt = _dt.datetime.fromisoformat(raw)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=_dt.timezone.utc)
            return dt.timestamp()
        except ValueError:
            return None
    return None


def file_sig(path: Path) -> tuple[int, int] | None:
    try:
        st = path.stat()
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None


def sqlite_sig(path: Path) -> tuple[tuple[int, int] | None, tuple[int, int] | None]:
    return (file_sig(path), file_sig(Path(f"{path}-wal")))


def read_json(path: Path) -> Any:
    try:
        if not path.is_file():
            return None
        return json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError):
        return None


def read_jsonl_tail(path: Path, max_bytes: int = 262_144, max_lines: int = 250) -> list[dict[str, Any]]:
    try:
        size = path.stat().st_size
        with path.open("rb") as fh:
            if size > max_bytes:
                fh.seek(size - max_bytes)
                raw = fh.read()
                nl = raw.find(b"\n")
                if nl != -1:
                    raw = raw[nl + 1 :]
            else:
                raw = fh.read()
    except OSError:
        return []
    out: list[dict[str, Any]] = []
    for line in raw.decode("utf-8", errors="replace").splitlines()[-max_lines:]:
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if isinstance(obj, dict):
            out.append(obj)
    return out


def read_jsonl_head(path: Path, max_bytes: int = 65_536, max_lines: int = 40) -> list[dict[str, Any]]:
    try:
        with path.open("rb") as fh:
            raw = fh.read(max_bytes)
    except OSError:
        return []
    out: list[dict[str, Any]] = []
    for line in raw.decode("utf-8", errors="replace").splitlines()[:max_lines]:
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if isinstance(obj, dict):
            out.append(obj)
    return out


def read_sqlite_ro(
    path: Path,
    query: str,
    params: tuple[Any, ...] = (),
    timeout: float = 1.0,
) -> list[dict[str, Any]] | None:
    if not path.is_file():
        return None
    uri = f"file:{urllib.parse.quote(str(path))}?mode=ro"
    con: sqlite3.Connection | None = None
    try:
        con = sqlite3.connect(uri, uri=True, timeout=timeout)
        con.row_factory = sqlite3.Row
        rows = con.execute(query, params).fetchall()
        return [dict(r) for r in rows]
    except (sqlite3.Error, OSError):
        return None
    finally:
        if con is not None:
            try:
                con.close()
            except sqlite3.Error:
                pass


def query_sqlite_ro(path: Path, fn, timeout: float = 1.0):
    """Open a SQLite DB read-only and pass the connection to `fn(con)`."""
    if not path.is_file():
        return None
    uri = f"file:{urllib.parse.quote(str(path))}?mode=ro"
    con: sqlite3.Connection | None = None
    try:
        con = sqlite3.connect(uri, uri=True, timeout=timeout)
        con.row_factory = sqlite3.Row
        return fn(con)
    except (sqlite3.Error, OSError):
        return None
    finally:
        if con is not None:
            try:
                con.close()
            except sqlite3.Error:
                pass


def pid_alive(pid: Any) -> bool:
    if isinstance(pid, bool):
        return False
    try:
        num = int(pid)
    except (TypeError, ValueError):
        return False
    if num <= 0:
        return False
    return os.path.isdir(f"/proc/{num}")


def validate_safe_id(value: Any, pattern: re.Pattern[str] = SAFE_ID_RE) -> str | None:
    if not isinstance(value, str):
        return None
    raw = value.strip()
    if not raw or not pattern.match(raw):
        return None
    return raw


def empty_tokens() -> dict[str, int]:
    return {
        "input": 0,
        "output": 0,
        "cache_read": 0,
        "cache_write": 0,
        "reasoning": 0,
        "total": 0,
    }


def add_tokens(dst: dict[str, int], *, inp=0, out=0, cache_read=0, cache_write=0, reasoning=0) -> None:
    i = max(0, safe_int(inp))
    o = max(0, safe_int(out))
    cr = max(0, safe_int(cache_read))
    cw = max(0, safe_int(cache_write))
    r = max(0, safe_int(reasoning))
    dst["input"] += i
    dst["output"] += o
    dst["cache_read"] += cr
    dst["cache_write"] += cw
    dst["reasoning"] += r
    dst["total"] += i + o + cr + cw + r


def base_snapshot(agent_id: str, label: str, available: bool) -> dict[str, Any]:
    return {
        "id": agent_id,
        "label": label,
        "available": available,
        "status": "idle" if available else "unavailable",
        "version": None,
        "active_sessions": 0,
        "total_sessions": 0,
        "needs_attention": 0,
        "last_activity_at": None,
        "tokens": empty_tokens(),
        "models": [],
        "sessions": [],
        "recent_activity": [],
        "error": None,
    }
