"""Tab Companion agents module: aggregates Hermes, Codex, Copilot, Claude Code, and Antigravity."""
from __future__ import annotations

import asyncio
import json
import secrets
import time
from pathlib import Path
from typing import Any

from agent_providers import (
    SAFE_ID_RE,
    SAFE_MODEL_RE,
    SAFE_PROFILE_RE,
    antigravity,
    claude,
    codex,
    copilot,
    empty_tokens,
    hermes,
    trunc,
    validate_safe_id,
)
from base import CommandError, Module, sh

POLL_INTERVAL = 2.0
MAX_CROSS_ACTIVITY = 20
MAX_PROMPT_LEN = 4000
MAX_REASON_LEN = 200
MAX_CHAT_OUTPUT = 12000
MAX_CONCURRENT_CHAT_JOBS = 2
CHAT_TIMEOUT = 180.0
CRON_ACTIONS = {"list", "status", "pause", "resume", "run", "cancel"}
KANBAN_STATUSES = {"triage", "todo", "ready", "running", "review", "blocked", "scheduled", "done", "archived"}
AGENT_IDS = ("hermes", "codex", "copilot", "claude", "antigravity")


class Agents(Module):
    topic = "agents"

    def __init__(
        self,
        publish,
        *,
        poll_interval: float = POLL_INTERVAL,
        homes: dict[str, Any] | None = None,
        max_concurrent_chats: int = MAX_CONCURRENT_CHAT_JOBS,
    ):
        super().__init__(publish)
        if (
            isinstance(max_concurrent_chats, bool)
            or not isinstance(max_concurrent_chats, int)
            or max_concurrent_chats < 1
        ):
            raise ValueError("max_concurrent_chats must be a positive integer")
        self.event = None
        self._poll_interval = poll_interval
        self._homes = homes or {}
        self._max_concurrent_chats = max_concurrent_chats
        self._shutting_down = False
        self._caches: dict[str, dict[str, Any]] = {aid: {} for aid in AGENT_IDS}
        self._jobs: dict[str, dict[str, Any]] = {}
        self._job_tasks: dict[str, asyncio.Task[Any]] = {}
        self._refresh_lock = asyncio.Lock()

        self.commands = {
            "agents.refresh": self.refresh,
            "agents.messages": self.get_messages,
            "agents.hermes.pause": self.hermes_pause,
            "agents.hermes.resume": self.hermes_resume,
            "agents.hermes.usage": self.hermes_usage,
            "agents.hermes.chat": self.hermes_chat,
            "agents.hermes.cancel": self.hermes_cancel,
            "agents.hermes.cron": self.hermes_cron,
            "agents.hermes.kanban_list": self.hermes_kanban_list,
        }

    def _collect_all(self, *, now: float | None = None, bypass_cache: bool = False) -> dict[str, Any]:
        ts = now if now is not None else time.time()
        if bypass_cache:
            for c in self._caches.values():
                c.clear()

        providers: dict[str, dict[str, Any]] = {}
        collectors = (
            ("hermes", lambda: hermes.collect(self._homes.get("hermes"), self._caches["hermes"], ts)),
            ("codex", lambda: codex.collect(self._homes.get("codex"), self._caches["codex"], ts)),
            ("copilot", lambda: copilot.collect(self._homes.get("copilot"), self._caches["copilot"], ts)),
            ("claude", lambda: claude.collect(self._homes.get("claude"), self._caches["claude"], ts)),
            ("antigravity", lambda: antigravity.collect(self._homes.get("antigravity"), self._caches["antigravity"], ts)),
        )
        for aid, fn in collectors:
            try:
                providers[aid] = fn()
            except Exception as exc:
                providers[aid] = {
                    "id": aid,
                    "label": aid.title(),
                    "available": False,
                    "status": "error",
                    "active_sessions": 0,
                    "total_sessions": 0,
                    "needs_attention": 0,
                    "tokens": empty_tokens(),
                    "sessions": [],
                    "recent_activity": [],
                    "error": trunc(repr(exc), 180),
                }

        totals = empty_tokens()
        available_agents = 0
        active_sessions = 0
        total_sessions = 0
        needs_attention = 0
        recent_activity: list[dict[str, Any]] = []

        for snap in providers.values():
            if snap.get("available"):
                available_agents += 1
            active_sessions += int(snap.get("active_sessions") or 0)
            total_sessions += int(snap.get("total_sessions") or 0)
            needs_attention += int(snap.get("needs_attention") or 0)
            tok = snap.get("tokens") or {}
            for k in totals:
                totals[k] += int(tok.get(k) or 0)
            recent_activity.extend(snap.get("recent_activity") or [])

        recent_activity.sort(key=lambda item: item.get("timestamp") or 0, reverse=True)
        h = providers["hermes"]
        gw = h.get("gateway") if isinstance(h.get("gateway"), dict) else {}
        cron = h.get("cron") if isinstance(h.get("cron"), dict) else {}

        pending = [
            {
                "job_id": jid,
                "kind": j["kind"],
                "status": j["status"],
                "started_at": j["started_at"],
                "profile": j.get("profile"),
                "session_id": j.get("session_id"),
                "prompt_preview": j.get("prompt_preview"),
            }
            for jid, j in sorted(self._jobs.items(), key=lambda kv: kv[1]["started_at"], reverse=True)
        ]

        return {
            "summary": {
                "total_agents": len(providers),
                "available_agents": available_agents,
                "active_sessions": active_sessions,
                "total_sessions": total_sessions,
                "needs_attention": needs_attention,
                "tokens": totals,
                "hermes_gateway": gw.get("state") or "unavailable",
                "hermes_paused": bool(h.get("paused")),
            },
            "agents": providers,
            "recent_activity": recent_activity[:MAX_CROSS_ACTIVITY],
            "pending_jobs": pending,
        }

    async def _publish_snapshot(self, *, bypass_cache: bool = False) -> dict[str, Any]:
        async with self._refresh_lock:
            snapshot = await asyncio.to_thread(self._collect_all, bypass_cache=bypass_cache)
            await self.publish(snapshot)
            return snapshot

    async def _safe_refresh_snapshot(self, *, bypass_cache: bool = True) -> None:
        try:
            await self._publish_snapshot(bypass_cache=bypass_cache)
        except Exception:
            pass

    async def shutdown(self) -> None:
        self._shutting_down = True
        tasks = list(self._job_tasks.values())
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    async def run(self):
        self._shutting_down = False
        try:
            while True:
                await self._publish_snapshot()
                await asyncio.sleep(self._poll_interval)
        finally:
            await self.shutdown()

    async def _emit(self, data: dict[str, Any]) -> None:
        if callable(self.event):
            try:
                await self.event(self.topic, data)
            except Exception:
                pass

    # --- Commands ---------------------------------------------------------

    async def refresh(self, _args: dict[str, Any]) -> dict[str, Any]:
        snap = await self._publish_snapshot(bypass_cache=True)
        return {"ok": True, "available_agents": snap["summary"]["available_agents"]}

    async def get_messages(self, args: dict[str, Any]) -> dict[str, Any]:
        agent = args.get("agent")
        if agent not in AGENT_IDS:
            raise CommandError("Invalid agent")
        session_id = validate_safe_id(args.get("session_id"), SAFE_ID_RE)
        if not session_id:
            raise CommandError("Invalid session_id")
        limit = args.get("limit", 40)
        if isinstance(limit, bool) or not isinstance(limit, int) or not (1 <= limit <= 100):
            raise CommandError("limit must be an integer between 1 and 100")

        if agent == "hermes":
            profile = args.get("profile", "default")
            profile = validate_safe_id(profile, SAFE_PROFILE_RE)
            if not profile:
                raise CommandError("Invalid profile")
            messages = await asyncio.to_thread(
                hermes.read_messages, session_id, profile, limit, self._homes.get("hermes")
            )
        elif agent == "codex":
            messages = await asyncio.to_thread(
                codex.read_messages, session_id, limit, self._homes.get("codex")
            )
        elif agent == "copilot":
            messages = await asyncio.to_thread(
                copilot.read_messages, session_id, limit, self._homes.get("copilot")
            )
        elif agent == "claude":
            messages = await asyncio.to_thread(
                claude.read_messages, session_id, limit, self._homes.get("claude")
            )
        else:
            messages = await asyncio.to_thread(
                antigravity.read_messages, session_id, limit, self._homes.get("antigravity")
            )
        return {"agent": agent, "session_id": session_id, "messages": messages}

    async def hermes_pause(self, args: dict[str, Any]) -> dict[str, Any]:
        argv = ["hermes", "pause"]
        reason = args.get("reason")
        if reason is not None:
            if not isinstance(reason, str):
                raise CommandError("reason must be a string")
            cleaned = reason.strip()
            if len(cleaned) > MAX_REASON_LEN:
                raise CommandError(f"reason must be at most {MAX_REASON_LEN} characters")
            if cleaned:
                argv.extend(["--reason", cleaned])
        out = await sh(*argv, timeout=15.0)
        await self._publish_snapshot(bypass_cache=True)
        return {"paused": True, "output": trunc(out, 400)}

    async def hermes_resume(self, _args: dict[str, Any]) -> dict[str, Any]:
        out = await sh("hermes", "resume", timeout=15.0)
        await self._publish_snapshot(bypass_cache=True)
        return {"paused": False, "output": trunc(out, 400)}

    async def hermes_usage(self, args: dict[str, Any]) -> dict[str, Any]:
        argv = ["hermes", "usage", "--json"]
        provider = args.get("provider")
        if provider is not None:
            safe_provider = validate_safe_id(provider, SAFE_PROFILE_RE)
            if not safe_provider:
                raise CommandError("Invalid provider")
            argv.extend(["--provider", safe_provider])
        out = await sh(*argv, timeout=20.0)
        try:
            data = json.loads(out)
        except ValueError:
            raise CommandError("Hermes returned invalid usage JSON")
        return {"usage": data}

    async def hermes_cron(self, args: dict[str, Any]) -> dict[str, Any]:
        action = args.get("action")
        if action not in CRON_ACTIONS:
            raise CommandError("Invalid cron action")
        profile = args.get("profile", "default")
        safe_profile = validate_safe_id(profile, SAFE_PROFILE_RE)
        if not safe_profile:
            raise CommandError("Invalid profile")

        argv = ["hermes"]
        if safe_profile != "default":
            argv.extend(["-p", safe_profile])
        argv.extend(["cron", action])

        if action in {"pause", "resume", "run", "cancel"}:
            job_id = validate_safe_id(args.get("job_id"), SAFE_ID_RE)
            if not job_id:
                raise CommandError("job_id is required for this cron action")
            argv.append(job_id)

        out = await sh(*argv, timeout=20.0)
        await self._publish_snapshot(bypass_cache=True)
        return {"action": action, "profile": safe_profile, "output": trunc(out, 2000)}

    async def hermes_kanban_list(self, args: dict[str, Any]) -> dict[str, Any]:
        status = args.get("status")
        if status is not None:
            if not isinstance(status, str) or status not in KANBAN_STATUSES:
                raise CommandError("Invalid kanban status")
        limit = args.get("limit", 30)
        if isinstance(limit, bool) or not isinstance(limit, int) or not (1 <= limit <= 100):
            raise CommandError("limit must be an integer between 1 and 100")
        tasks = await asyncio.to_thread(
            hermes.read_kanban_tasks, status, limit, self._homes.get("hermes")
        )
        return {"tasks": tasks}

    async def hermes_chat(self, args: dict[str, Any]) -> dict[str, Any]:
        if self._shutting_down:
            raise CommandError("Agents module is shutting down")

        prompt = args.get("prompt")
        if not isinstance(prompt, str):
            raise CommandError("prompt must be a string")
        if "\x00" in prompt:
            raise CommandError("prompt contains invalid characters")
        prompt = prompt.strip()
        if not prompt:
            raise CommandError("prompt cannot be empty")
        if len(prompt) > MAX_PROMPT_LEN:
            raise CommandError(f"prompt must be at most {MAX_PROMPT_LEN} characters")

        profile = args.get("profile", "default")
        safe_profile = validate_safe_id(profile, SAFE_PROFILE_RE)
        if not safe_profile:
            raise CommandError("Invalid profile")

        session_id = args.get("session_id")
        safe_session = None
        if session_id is not None:
            safe_session = validate_safe_id(session_id, SAFE_ID_RE)
            if not safe_session:
                raise CommandError("Invalid session_id")

        model = args.get("model")
        safe_model = None
        if model is not None:
            safe_model = validate_safe_id(model, SAFE_MODEL_RE)
            if not safe_model:
                raise CommandError("Invalid model")

        active_jobs = sum(1 for task in self._job_tasks.values() if not task.done())
        if max(active_jobs, len(self._jobs)) >= self._max_concurrent_chats:
            raise CommandError(
                f"Too many concurrent Hermes chat jobs (max {self._max_concurrent_chats})"
            )

        argv = ["hermes"]
        if safe_profile != "default":
            argv.extend(["-p", safe_profile])
        if safe_session:
            argv.extend(["--resume", safe_session])
        if safe_model:
            argv.extend(["-m", safe_model])
        argv.extend(["-z", prompt])

        job_id = secrets.token_hex(6)
        self._jobs[job_id] = {
            "kind": "hermes.chat",
            "status": "running",
            "started_at": time.time(),
            "profile": safe_profile,
            "session_id": safe_session,
            "prompt_preview": trunc(prompt, 80),
        }
        try:
            task = asyncio.create_task(self._run_chat_job(job_id, argv, safe_profile, safe_session))
        except Exception as exc:
            self._jobs.pop(job_id, None)
            error = trunc(f"Failed to launch Hermes chat job: {exc}", 300) or "Failed to launch Hermes chat job"
            await self._emit({
                "kind": "hermes.chat.result",
                "job_id": job_id,
                "ok": False,
                "profile": safe_profile,
                "session_id": safe_session,
                "output": None,
                "error": error,
            })
            await self._safe_refresh_snapshot(bypass_cache=True)
            raise CommandError(error)
        self._job_tasks[job_id] = task
        await self._publish_snapshot()
        return {"job_id": job_id, "status": "started", "profile": safe_profile, "session_id": safe_session}

    async def _run_chat_job(
        self,
        job_id: str,
        argv: list[str],
        profile: str,
        session_id: str | None,
    ) -> None:
        ok = True
        output: str | None = ""
        error: str | None = None
        try:
            raw = await sh(*argv, timeout=CHAT_TIMEOUT)
            output = raw[:MAX_CHAT_OUTPUT]
        except asyncio.CancelledError:
            ok = False
            output = None
            error = "Cancelled"
            raise
        except CommandError as exc:
            ok = False
            output = None
            error = str(exc)[:300]
        except Exception as exc:
            ok = False
            output = None
            error = trunc(f"Failed to launch or run Hermes: {exc}", 300) or "Failed to run Hermes"
        finally:
            self._jobs.pop(job_id, None)
            self._job_tasks.pop(job_id, None)
            await self._emit({
                "kind": "hermes.chat.result",
                "job_id": job_id,
                "ok": ok,
                "profile": profile,
                "session_id": session_id,
                "output": output if ok else None,
                "error": error,
            })
            await self._safe_refresh_snapshot(bypass_cache=True)

    async def hermes_cancel(self, args: dict[str, Any]) -> dict[str, Any]:
        job_id = validate_safe_id(args.get("job_id"), SAFE_ID_RE)
        if not job_id:
            raise CommandError("Invalid job_id")
        task = self._job_tasks.get(job_id)
        if task is None or task.done():
            raise CommandError("Job not found or already finished")
        task.cancel()
        return {"job_id": job_id, "status": "cancelling"}
