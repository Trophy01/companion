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
MAX_FINISHED_CHAT_JOBS = 20
CRON_ACTIONS = {"list", "status", "pause", "resume", "run", "cancel"}
KANBAN_STATUSES = {"triage", "todo", "ready", "running", "review", "blocked", "scheduled", "done", "archived"}
AGENT_IDS = ("hermes", "codex", "copilot", "claude", "antigravity")


def _valid_hermes_pending_control(control: Any) -> bool:
    if not isinstance(control, dict):
        return False
    prompt_id = validate_safe_id(control.get("prompt_id"), SAFE_ID_RE)
    generation = control.get("execution_generation")
    return (
        bool(prompt_id)
        and control.get("prompt_id") == prompt_id
        and type(generation) is int
        and generation > 0
    )


def _hermes_pending_controls(controls: Any) -> list[dict[str, Any]]:
    return [control for control in controls if _valid_hermes_pending_control(control)] if isinstance(controls, list) else []


class Agents(Module):
    topic = "agents"

    def __init__(
        self,
        publish,
        *,
        poll_interval: float = POLL_INTERVAL,
        homes: dict[str, Any] | None = None,
        max_concurrent_chats: int = MAX_CONCURRENT_CHAT_JOBS,
        hermes_api=None,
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
        configured_api, disabled_reason = hermes.ApiClient.configured(self._homes.get("hermes"))
        self._hermes_api = hermes_api or configured_api
        self._chat_disabled_reason = (
            "Hermes API approval support has not been verified."
            if self._hermes_api is not None
            else disabled_reason
        )
        self._finished_jobs: list[dict[str, Any]] = []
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
            "agents.hermes.approval": self.hermes_approval,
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
                "run_id": j.get("run_id"),
                "pending_controls": _hermes_pending_controls(j.get("pending_controls")),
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
            "finished_jobs": list(self._finished_jobs),
            "hermes_chat": {
                "enabled": self._hermes_api is not None and self._chat_disabled_reason is None,
                "reason": self._chat_disabled_reason or ("Hermes API approval support has not been verified." if self._hermes_api else "Hermes tablet chat is disabled: the PC Hermes API server and API_SERVER_KEY are not configured."),
            },
        }

    async def _publish_snapshot(self, *, bypass_cache: bool = False) -> dict[str, Any]:
        async with self._refresh_lock:
            snapshot = self._collect_all(bypass_cache=bypass_cache)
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
        await self._check_hermes_api()
        while True:
            try:
                await self._publish_snapshot()
            except asyncio.CancelledError:
                await self.shutdown()
                raise
            except Exception:
                # A lost tablet/status publish is independent from active Hermes runs.
                pass
            await asyncio.sleep(self._poll_interval)

    async def _check_hermes_api(self) -> None:
        if self._hermes_api is None:
            self._chat_disabled_reason = "Hermes tablet chat is disabled: the PC Hermes API server and API_SERVER_KEY are not configured."
            return
        try:
            await self._hermes_api.ensure_safe()
            self._chat_disabled_reason = None
        except Exception as exc:
            self._chat_disabled_reason = str(exc) or "Hermes API approval support is unavailable."

    def _finish_job(self, result: dict[str, Any]) -> None:
        job_id = result.get("job_id")
        self._finished_jobs = [j for j in self._finished_jobs if j.get("job_id") != job_id]
        self._finished_jobs.insert(0, result)
        del self._finished_jobs[MAX_FINISHED_CHAT_JOBS:]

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
            messages = hermes.read_messages(session_id, profile, limit, self._homes.get("hermes"))
        elif agent == "codex":
            messages = codex.read_messages(session_id, limit, self._homes.get("codex"))
        elif agent == "copilot":
            messages = copilot.read_messages(session_id, limit, self._homes.get("copilot"))
        elif agent == "claude":
            messages = claude.read_messages(session_id, limit, self._homes.get("claude"))
        else:
            messages = antigravity.read_messages(session_id, limit, self._homes.get("antigravity"))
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
        tasks = hermes.read_kanban_tasks(status, limit, self._homes.get("hermes"))
        return {"tasks": tasks}

    async def hermes_chat(self, args: dict[str, Any]) -> dict[str, Any]:
        if self._shutting_down:
            raise CommandError("Agents module is shutting down")
        await self._check_hermes_api()
        if self._hermes_api is None or self._chat_disabled_reason:
            raise CommandError(self._chat_disabled_reason or "Hermes tablet chat is disabled because safe API approvals are unavailable.")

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
        if safe_profile != "default":
            raise CommandError("Hermes tablet chat is disabled for named profiles until their PC-local API approval key is configured.")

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
            submitted = await self._hermes_api.call("POST", "/v1/runs", {
                "input": prompt,
                **({"session_id": safe_session} if safe_session else {}),
                **({"model": safe_model} if safe_model else {}),
            })
            run_id = submitted.get("run_id") if isinstance(submitted, dict) else None
            if not isinstance(run_id, str) or not hermes.API_RUN_ID_RE.fullmatch(run_id):
                raise hermes.ApiUnavailable("Hermes API server returned an invalid run id.")
            session_from_api = submitted.get("session_id") or safe_session
            if not session_from_api:
                initial = await self._hermes_api.call("GET", f"/v1/runs/{run_id}")
                session_from_api = initial.get("session_id") if isinstance(initial, dict) else None
            self._jobs[job_id]["session_id"] = session_from_api
            self._jobs[job_id]["run_id"] = run_id
            task = asyncio.create_task(self._run_chat_job(job_id, run_id, safe_profile, session_from_api))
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
        return {"job_id": job_id, "status": "started", "profile": safe_profile, "session_id": session_from_api}

    async def _run_chat_job(
        self,
        job_id: str,
        run_id: str,
        profile: str,
        session_id: str | None,
    ) -> None:
        ok = True
        output: str | None = ""
        error: str | None = None
        try:
            deadline = time.monotonic() + CHAT_TIMEOUT
            while time.monotonic() < deadline:
                status = await self._hermes_api.call("GET", f"/v1/runs/{run_id}")
                if isinstance(status, dict):
                    session_id = status.get("session_id") or session_id
                    self._jobs[job_id]["session_id"] = session_id
                    pending = status.get("pending_controls")
                    controls = _hermes_pending_controls(pending)
                    if controls != self._jobs[job_id].get("pending_controls", []):
                        self._jobs[job_id]["pending_controls"] = controls
                        await self._safe_refresh_snapshot(bypass_cache=False)
                    state = status.get("status")
                    if state in {"completed", "failed", "cancelled", "interrupted"}:
                        ok = state == "completed"
                        output = trunc(status.get("output"), MAX_CHAT_OUTPUT) if ok else None
                        error = None if ok else trunc(status.get("error") or f"Hermes run {state}.", 300)
                        break
                await asyncio.sleep(0.5)
            else:
                ok = False
                output = None
                error = "Hermes chat timed out."
        except asyncio.CancelledError:
            ok = False
            output = None
            error = "Cancelled"
            try:
                await self._hermes_api.call("POST", f"/v1/runs/{run_id}/stop", {})
            except Exception:
                pass
            raise
        except Exception as exc:
            ok = False
            output = None
            error = trunc(f"Failed to launch or run Hermes: {exc}", 300) or "Failed to run Hermes"
        finally:
            self._jobs.pop(job_id, None)
            self._job_tasks.pop(job_id, None)
            result = {
                "kind": "hermes.chat.result",
                "job_id": job_id,
                "ok": ok,
                "profile": profile,
                "session_id": session_id,
                "output": output if ok else None,
                "error": error,
                "run_id": run_id,
            }
            self._finish_job({**result, "status": "done" if ok else "error", "finished_at": time.time()})
            await self._emit(result)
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

    async def hermes_approval(self, args: dict[str, Any]) -> dict[str, Any]:
        job_id = validate_safe_id(args.get("job_id"), SAFE_ID_RE)
        request_id = validate_safe_id(args.get("request_id"), SAFE_ID_RE)
        generation = args.get("execution_generation")
        choice = args.get("choice")
        if not job_id or not request_id or isinstance(generation, bool) or not isinstance(generation, int):
            raise CommandError("Invalid approval identity")
        if choice not in {"once", "deny"}:
            raise CommandError("Approval choice must be once or deny")
        job = self._jobs.get(job_id)
        if not job or not job.get("run_id"):
            raise CommandError("Chat job is not active")
        controls = _hermes_pending_controls(job.get("pending_controls"))
        if not any(
            _valid_hermes_pending_control(control)
            and control.get("prompt_id") == request_id
            and control.get("execution_generation") == generation
            for control in controls
        ):
            raise CommandError("Approval request is stale or no longer pending")
        await self._hermes_api.call("POST", f"/v1/runs/{job['run_id']}/approval", {
            "request_id": request_id,
            "execution_generation": generation,
            "choice": choice,
        })
        return {"job_id": job_id, "choice": choice}
