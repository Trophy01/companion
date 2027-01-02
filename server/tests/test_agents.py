import asyncio
import json
import os
import sqlite3
import sys
import tempfile
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from unittest.mock import patch

from agent_providers import antigravity, claude, codex, copilot, hermes, redact_secrets
from agents import MAX_CONCURRENT_CHAT_JOBS, Agents
from base import CommandError, sh as real_sh


def _create_hermes_fixture(root: Path, now: float) -> None:
    (root / "state").mkdir(parents=True)
    (root / "cron").mkdir(parents=True)
    (root / "profiles" / "cody").mkdir(parents=True)

    (root / "gateway_state.json").write_text(json.dumps({
        "pid": 999999999,
        "gateway_state": "running",
        "code_version": "1.1.2",
        "code_sha": "abcdef1234567890",
        "active_agents": 1,
        "served_profiles": ["default", "cody"],
        "parked_profiles": {},
        "session_store": {"status": "ok"},
        "platforms": {
            "whatsapp": {
                "state": "retrying",
                "needs_attention": True,
                "error_code": "bridge_exited",
                "error_message": "Bridge exited",
                "updated_at": now,
            },
            "cody:whatsapp": {
                "state": "connected",
                "needs_attention": False,
                "updated_at": now,
            },
        },
        "updated_at": now,
    }))
    (root / "state" / "gateway.heartbeat").write_text(json.dumps({
        "updated_at": now,
        "mem": {"rss_kib": 204800},
        "oom": {"host_oom_kills": 0},
    }))
    (root / "cron" / "dispatch_held.json").write_text(json.dumps({"since": now - 60, "last": now}))
    (root / "ESTOP").write_text(json.dumps({"reason": "maintenance"}))
    (root / "cron" / "jobs.json").write_text(json.dumps([
        {"id": "daily-summary", "name": "Daily Summary", "schedule": "0 9 * * *", "enabled": True}
    ]))

    con = sqlite3.connect(root / "cron" / "executions.db")
    con.execute("""
        CREATE TABLE executions (
            id TEXT PRIMARY KEY, job_id TEXT, source TEXT, status TEXT,
            claimed_at TEXT, started_at TEXT, finished_at TEXT, error TEXT, delivery_outcome TEXT
        )
    """)
    con.execute(
        "INSERT INTO executions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        ("ex1", "daily-summary", "cron", "failed", str(now - 30), str(now - 30), str(now - 10), "boom", None),
    )
    con.commit()
    con.close()

    con = sqlite3.connect(root / "kanban.db")
    con.execute("""
        CREATE TABLE tasks (
            id TEXT PRIMARY KEY, title TEXT, assignee TEXT, status TEXT, priority INTEGER,
            created_at INTEGER, started_at INTEGER, completed_at INTEGER,
            last_failure_error TEXT, worker_pid INTEGER, result TEXT, model_override TEXT
        )
    """)
    con.execute(
        "INSERT INTO tasks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        ("t1", "Build agents backend", "cody", "running", 1, int(now - 100), int(now - 50), None, None, None, None, None),
    )
    con.commit()
    con.close()

    con = sqlite3.connect(root / "state.db")
    con.execute("""
        CREATE TABLE sessions (
            id TEXT PRIMARY KEY, source TEXT, created_source TEXT, model TEXT, billing_provider TEXT,
            title TEXT, cwd TEXT, git_branch TEXT, started_at REAL, ended_at REAL,
            last_activity_at REAL, last_activity_description TEXT, turn_started_at REAL,
            message_count INTEGER, tool_call_count INTEGER, api_call_count INTEGER,
            input_tokens INTEGER, output_tokens INTEGER, cache_read_tokens INTEGER,
            cache_write_tokens INTEGER, reasoning_tokens INTEGER, estimated_cost_usd REAL,
            actual_cost_usd REAL, cost_status TEXT, pinned INTEGER, archived INTEGER, hidden INTEGER
        )
    """)
    con.execute("""
        CREATE TABLE messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT, role TEXT,
            tool_name TEXT, tool_calls TEXT, content TEXT, timestamp REAL, finish_reason TEXT
        )
    """)
    con.execute("""
        CREATE TABLE session_model_usage (
            session_id TEXT, model TEXT, billing_provider TEXT, api_call_count INTEGER,
            input_tokens INTEGER, output_tokens INTEGER, cache_read_tokens INTEGER,
            cache_write_tokens INTEGER, reasoning_tokens INTEGER,
            estimated_cost_usd REAL, actual_cost_usd REAL
        )
    """)
    con.execute(
        "INSERT INTO sessions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("s1", "whatsapp", "whatsapp", "gemini-3.1-flash-lite", "gemini", "Pump search",
         "/home/trophy", "main", now - 500, None, now - 10, "", now - 5,
         12, 3, 4, 1000, 200, 50, 0, 10, 0.12, None, "ok", 1, 0, 0),
    )
    con.execute(
        "INSERT INTO messages (session_id, role, tool_name, tool_calls, content, timestamp, finish_reason) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        ("s1", "user", None, None, "hello with key sk-1234567890abcdefghijklmnop", now - 20, None),
    )
    con.execute(
        "INSERT INTO messages (session_id, role, tool_name, tool_calls, content, timestamp, finish_reason) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        ("s1", "assistant", None, json.dumps([{"function": {"name": "web_search"}}]), "", now - 10, "tool_calls"),
    )
    con.execute(
        "INSERT INTO session_model_usage VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        ("s1", "gemini-3.1-flash-lite", "gemini", 4, 1000, 200, 50, 0, 10, 0.12, 0.0),
    )
    con.commit()
    con.close()


def _create_codex_fixture(root: Path, now: float) -> None:
    root.mkdir(parents=True)
    (root / "version.json").write_text(json.dumps({"latest_version": "0.180.0"}))
    con = sqlite3.connect(root / "state_5.sqlite")
    con.execute("""
        CREATE TABLE threads (
            id TEXT PRIMARY KEY, name TEXT, title TEXT, first_user_message TEXT, source TEXT,
            originator TEXT, model TEXT, model_provider TEXT, cwd TEXT, git_branch TEXT,
            git_origin_url TEXT, tokens_used INTEGER, cli_version TEXT, archived INTEGER,
            is_pinned INTEGER, created_at_ms INTEGER, created_at INTEGER,
            updated_at_ms INTEGER, updated_at INTEGER, recency_at_ms INTEGER, recency_at INTEGER
        )
    """)
    ms = int(now * 1000)
    con.execute(
        "INSERT INTO threads VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("cx1", "Inspect repo", "Inspect", "hello", "vscode", "codex-tui", "gpt-6-luna",
         "openai", "/home/trophy", "main", None, 5000, "0.180.0", 0, 0, ms - 5000,
         int(now - 5), ms - 1000, int(now - 1), ms - 1000, int(now - 1)),
    )
    con.commit()
    con.close()

    con = sqlite3.connect(root / "thread_history_1.sqlite")
    con.execute("CREATE TABLE thread_turns (thread_id TEXT, status TEXT)")
    con.execute(
        "CREATE TABLE thread_items (thread_id TEXT, item_id TEXT, item_type TEXT, created_at_ms INTEGER, item_json TEXT)"
    )
    con.execute("INSERT INTO thread_turns VALUES (?, ?)", ("cx1", "in_progress"))
    con.execute(
        "INSERT INTO thread_items VALUES (?, ?, ?, ?, ?)",
        ("cx1", "it1", "userMessage", ms - 2000, json.dumps({"content": [{"type": "text", "text": "Fix bug"}]})),
    )
    con.execute(
        "INSERT INTO thread_items VALUES (?, ?, ?, ?, ?)",
        ("cx1", "it2", "agentMessage", ms - 1000, json.dumps({"text": "Done fixing"})),
    )
    con.commit()
    con.close()


def _create_copilot_fixture(root: Path, now: float) -> None:
    sdir = root / "session-state" / "cp1"
    sdir.mkdir(parents=True)
    (root / "open-sessions-state.json").write_text(json.dumps({
        "cp1": {"working": True}
    }))
    con = sqlite3.connect(root / "session-store.db")
    con.execute("""
        CREATE TABLE sessions (
            id TEXT PRIMARY KEY, cwd TEXT, repository TEXT, branch TEXT,
            host_type TEXT, summary TEXT, created_at TEXT, updated_at TEXT
        )
    """)
    con.execute("""
        CREATE TABLE turns (
            id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT, turn_index INTEGER,
            user_message TEXT, assistant_response TEXT, timestamp TEXT
        )
    """)
    con.execute("CREATE TABLE checkpoints (id INTEGER PRIMARY KEY, session_id TEXT)")
    con.execute("CREATE TABLE session_files (id INTEGER PRIMARY KEY, session_id TEXT)")
    con.execute("""
        CREATE TABLE assistant_usage_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT, model TEXT, input_tokens INTEGER,
            output_tokens INTEGER, cache_read_tokens INTEGER, cache_write_tokens INTEGER,
            reasoning_tokens INTEGER, duration_ms REAL, time_to_first_token_ms REAL, created_at TEXT
        )
    """)
    con.execute(
        "INSERT INTO sessions VALUES (?,?,?,?,?,?,?,?)",
        ("cp1", "/home/trophy", "Trophy01/companion", "main", "cli", "Review repo",
         "2027-01-01T10:00:00Z", "2027-01-01T12:00:00Z"),
    )
    con.execute(
        "INSERT INTO turns (session_id, turn_index, user_message, assistant_response, timestamp) VALUES (?,?,?,?,?)",
        ("cp1", 1, "Hi", "Hello!", "2027-01-01T12:00:00Z"),
    )
    con.execute(
        "INSERT INTO assistant_usage_events (model, input_tokens, output_tokens, cache_read_tokens, "
        "cache_write_tokens, reasoning_tokens, duration_ms, time_to_first_token_ms, created_at) "
        "VALUES (?,?,?,?,?,?,?,?,?)",
        ("gpt-6-luna", 300, 100, 50, 0, 20, 420.0, 110.0, "2027-01-01T12:00:00Z"),
    )
    con.commit()
    con.close()
    (sdir / "events.jsonl").write_text(json.dumps({
        "type": "tool.execution_start",
        "timestamp": "2027-01-01T12:00:01Z",
        "data": {"toolName": "view", "arguments": {"path": "/home/trophy/companion/README.md"}},
    }) + "\n")


def _create_claude_fixture(root: Path) -> None:
    pdir = root / "projects" / "-home-trophy-companion"
    pdir.mkdir(parents=True)
    lines = [
        {"type": "ai-title", "aiTitle": "Companion review", "sessionId": "cl1"},
        {
            "type": "user",
            "uuid": "u1",
            "cwd": "/home/trophy/companion",
            "gitBranch": "main",
            "version": "2.1.220",
            "timestamp": "2027-01-01T12:00:00Z",
            "message": {"content": "Check server"},
        },
        {
            "type": "assistant",
            "uuid": "a1",
            "timestamp": "2027-01-01T12:00:05Z",
            "message": {
                "model": "claude-opus-5",
                "content": [{"type": "text", "text": "Looks clean"}],
                "usage": {
                    "input_tokens": 100,
                    "output_tokens": 50,
                    "cache_read_input_tokens": 20,
                    "cache_creation_input_tokens": 10,
                },
            },
        },
    ]
    (pdir / "cl1.jsonl").write_text("\n".join(json.dumps(x) for x in lines) + "\n")


def _create_antigravity_fixture(cli_root: Path) -> None:
    log_dir = cli_root / "brain" / "ag1" / ".system_generated" / "logs"
    log_dir.mkdir(parents=True)
    lines = [
        {
            "step_index": 0,
            "source": "USER",
            "type": "USER_INPUT",
            "status": "DONE",
            "created_at": "2027-01-01T12:00:00Z",
            "content": "<USER_REQUEST>\nSet up backend\n</USER_REQUEST>",
        },
        {
            "step_index": 1,
            "source": "MODEL",
            "type": "PLANNER_RESPONSE",
            "status": "DONE",
            "created_at": "2027-01-01T12:00:03Z",
            "model": "Gemini Helium",
            "input_tokens": 200,
            "cache_read_tokens": 50,
            "output_tokens": 75,
            "tool_calls": [{"name": "read_file"}],
        },
    ]
    (log_dir / "transcript_full.jsonl").write_text("\n".join(json.dumps(x) for x in lines) + "\n")


class AgentsProvidersTests(unittest.TestCase):
    def test_secret_redaction(self):
        text = "token sk-1234567890abcdefghijklmnop and ghp_abcdefghijklmnopqrstuvwxyz123456"
        redacted = redact_secrets(text)
        self.assertNotIn("sk-12345", redacted)
        self.assertNotIn("ghp_abcde", redacted)
        self.assertIn("<redacted>", redacted)

    def test_all_providers_collect_and_read_messages(self):
        now = time.time()
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            _create_hermes_fixture(base / "hermes", now)
            _create_codex_fixture(base / "codex", now)
            _create_copilot_fixture(base / "copilot", now)
            _create_claude_fixture(base / "claude")
            _create_antigravity_fixture(base / "ag-cli")

            h = hermes.collect(base / "hermes", now=now)
            self.assertTrue(h["available"])
            self.assertEqual(h["status"], "paused")
            self.assertTrue(h["paused"])
            self.assertEqual(h["pause_reason"], "maintenance")
            self.assertEqual(h["gateway"]["state"], "stale")
            self.assertEqual(h["cron"]["total_jobs"], 1)
            self.assertEqual(h["cron"]["failed_runs"], 1)
            self.assertEqual(h["kanban"]["counts"]["running"], 1)
            self.assertEqual(h["tokens"]["input"], 1000)
            self.assertEqual(len(h["profiles"]), 2)
            hm = hermes.read_messages("s1", home=base / "hermes")
            self.assertEqual(len(hm), 2)
            self.assertNotIn("sk-12345", hm[0]["text"])

            cx = codex.collect(base / "codex", now=now)
            self.assertTrue(cx["available"])
            self.assertEqual(cx["version"], "0.180.0")
            self.assertEqual(cx["active_sessions"], 1)
            self.assertEqual(cx["tokens"]["total"], 5000)
            self.assertEqual(len(codex.read_messages("cx1", home=base / "codex")), 2)

            cp = copilot.collect(base / "copilot", now=now)
            self.assertTrue(cp["available"])
            self.assertEqual(cp["status"], "running")
            self.assertEqual(cp["tokens"]["input"], 300)
            self.assertEqual(cp["recent_activity"][0]["tool"], "view")
            self.assertEqual(len(copilot.read_messages("cp1", home=base / "copilot")), 2)

            cl = claude.collect(base / "claude", now=now)
            self.assertTrue(cl["available"])
            self.assertEqual(cl["version"], "2.1.220")
            self.assertEqual(cl["sessions"][0]["title"], "Companion review")
            self.assertEqual(cl["tokens"]["input"], 100)
            self.assertEqual(len(claude.read_messages("cl1", home=base / "claude")), 2)

            ag = antigravity.collect([("cli", base / "ag-cli")], now=now)
            self.assertTrue(ag["available"])
            self.assertEqual(ag["tokens"]["output"], 75)
            self.assertEqual(ag["sessions"][0]["title"], "Set up backend")
            self.assertEqual(ag["sessions"][0]["tool_calls"], 1)
            self.assertEqual(len(antigravity.read_messages("ag1", homes=[("cli", base / "ag-cli")])), 2)

    def test_missing_directories_degrade_cleanly(self):
        with tempfile.TemporaryDirectory() as td:
            missing = Path(td) / "nope"
            for snap in (
                hermes.collect(missing),
                codex.collect(missing),
                copilot.collect(missing),
                claude.collect(missing),
                antigravity.collect([("cli", missing)]),
            ):
                self.assertFalse(snap["available"])
                self.assertEqual(snap["status"], "unavailable")


class _FakeHermesApi:
    def __init__(self):
        self.calls = []
        self.approvals = []
        self.submissions = []
        self.statuses = []
        self.next_run_id = None
        self._n = 0

    async def ensure_safe(self):
        return None

    async def call(self, method, path, body=None):
        self.calls.append((method, path, body))
        if method == "POST" and path == "/v1/runs":
            self._n += 1
            self.submissions.append(body)
            run_id = self.next_run_id if self.next_run_id is not None else f"run-{self._n}"
            return {"run_id": run_id, "session_id": body.get("session_id") or f"api-session-{self._n}"}
        if path.endswith("/approval"):
            self.approvals.append((path, body))
            return {"ok": True}
        if path.endswith("/stop"):
            return {"status": "stopping"}
        if "/v1/runs/" in path:
            if self.statuses:
                return self.statuses[0]
            return {"status": "completed", "session_id": f"api-session-{self._n}", "output": "Hello from Hermes"}
        raise AssertionError((method, path))


class AgentsModuleTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        now = time.time()
        _create_hermes_fixture(self.base / "hermes", now)
        _create_codex_fixture(self.base / "codex", now)
        _create_copilot_fixture(self.base / "copilot", now)
        _create_claude_fixture(self.base / "claude")
        _create_antigravity_fixture(self.base / "ag-cli")
        self.published = []
        self.events = []

        async def publish(topic, data):
            self.published.append((topic, data))

        async def event(topic, data):
            self.events.append((topic, data))

        self.api = _FakeHermesApi()
        self.mod = Agents(
            publish,
            poll_interval=60.0,
            homes={
                "hermes": self.base / "hermes",
                "codex": self.base / "codex",
                "copilot": self.base / "copilot",
                "claude": self.base / "claude",
                "antigravity": [("cli", self.base / "ag-cli")],
            },
            hermes_api=self.api,
        )
        self.mod.event = event

    async def asyncTearDown(self):
        self.tmp.cleanup()

    async def test_missing_or_unsafe_hermes_api_setup_is_disabled(self):
        env_keys = ("API_SERVER_ENABLED", "API_SERVER_KEY", "API_SERVER_HOST", "API_SERVER_PORT")
        for env in (
            {},
            {"API_SERVER_ENABLED": "true", "API_SERVER_KEY": "", "API_SERVER_HOST": "127.0.0.1"},
            {"API_SERVER_ENABLED": "true", "API_SERVER_KEY": "1234567890abcdef", "API_SERVER_HOST": "0.0.0.0"},
            {"API_SERVER_ENABLED": "true", "API_SERVER_KEY": "short", "API_SERVER_HOST": "127.0.0.1"},
        ):
            with self.subTest(env=env):
                cleaned = {key: os.environ[key] for key in env_keys if key in os.environ}
                with patch.dict(os.environ, env, clear=False):
                    for key in env_keys:
                        if key not in env:
                            os.environ.pop(key, None)
                    client, reason = hermes.ApiClient.configured(self.base / "hermes")
                    self.assertIsNone(client)
                    self.assertIn("disabled", reason)
                for key in env_keys:
                    os.environ.pop(key, None)
                os.environ.update(cleaned)

    async def test_api_capabilities_must_advertise_exact_approval_controls(self):
        def unverified_request(method, path, body=None):
            if (method, path) == ("GET", "/v1/capabilities"):
                return {
                    "auth": {"type": "bearer", "required": True},
                    "features": {
                        "run_submission": True,
                        "run_status": True,
                        "run_approval": True,
                        "run_approval_response": True,
                        "approval_events": True,
                    },
                    "endpoints": {
                        "run_status": {"method": "GET", "path": "/v1/runs/{run_id}"},
                        "run_approval": {"method": "GET", "path": "/v1/runs/{run_id}/approval"},
                    },
                }
            raise AssertionError((method, path))

        client = hermes.ApiClient("http://127.0.0.1:8642", "1234567890abcdef", request=unverified_request)
        with self.assertRaisesRegex(hermes.ApiUnavailable, "explicit tool approvals"):
            await client.ensure_safe()

    async def test_http_request_fails_closed_without_following_redirect(self):
        target_requests = []

        class RedirectHandler(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path == "/redirect":
                    self.send_response(302)
                    self.send_header("Location", f"http://127.0.0.1:{self.server.server_port}/target")
                    self.end_headers()
                    return
                if self.path == "/target":
                    target_requests.append(self.path)
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(b'{"followed":true}')

            def log_message(self, format, *args):
                return

        server = ThreadingHTTPServer(("127.0.0.1", 0), RedirectHandler)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            client = hermes.ApiClient(f"http://127.0.0.1:{server.server_port}", "local-test-key-123456")
            with self.assertRaisesRegex(hermes.ApiUnavailable, "unavailable"):
                await asyncio.to_thread(client._http_request, "GET", "/redirect")
            self.assertEqual(target_requests, [])
        finally:
            await asyncio.to_thread(server.shutdown)
            server.server_close()
            await asyncio.to_thread(thread.join, timeout=2)

    async def test_api_server_env_host_overrides_config_and_remote_effective_bind_is_rejected(self):
        hermes_home = self.base / "configured-hermes"
        hermes_home.mkdir()
        (hermes_home / ".env").write_text("API_SERVER_KEY=local-test-key-123456\n")
        (hermes_home / "config.yaml").write_text(
            "platforms:\n"
            "  api_server:\n"
            "    extra:\n"
            "      host: 0.0.0.0\n"
            "      port: 9555\n"
        )
        with patch.dict(os.environ, {
            "API_SERVER_KEY": "local-test-key-123456",
            "API_SERVER_HOST": "127.0.0.1",
            "API_SERVER_PORT": "8642",
        }, clear=False):
            client, reason = hermes.ApiClient.configured(hermes_home)
        self.assertIsNone(reason)
        self.assertEqual(client.base_url, "http://127.0.0.1:8642")

        with patch.dict(os.environ, {
            "API_SERVER_KEY": "local-test-key-123456",
        }, clear=True):
            client, reason = hermes.ApiClient.configured(hermes_home)
        self.assertIsNone(client)
        self.assertIn("bound to this PC only", reason)

    async def test_api_server_is_key_enabled_without_enabled_env_and_explicit_false_disables(self):
        hermes_home = self.base / "configured-port-hermes"
        hermes_home.mkdir()
        (hermes_home / ".env").write_text("API_SERVER_KEY=local-test-key-123456\n")
        (hermes_home / "config.yaml").write_text(
            "platforms:\n"
            "  api_server:\n"
            "    extra:\n"
            "      host: 127.0.0.1\n"
        )
        with patch.dict(os.environ, {
            "API_SERVER_KEY": "local-test-key-123456",
        }, clear=True):
            client, reason = hermes.ApiClient.configured(hermes_home)
        self.assertIsNone(reason)
        self.assertEqual(client.base_url, "http://127.0.0.1:8642")

        (hermes_home / "config.yaml").write_text("platforms:\n  api_server:\n    enabled: false\n")
        with patch.dict(os.environ, {
            "API_SERVER_ENABLED": "true",
            "API_SERVER_KEY": "local-test-key-123456",
        }, clear=True):
            client, reason = hermes.ApiClient.configured(hermes_home)
        self.assertIsNone(client)
        self.assertIn("explicitly false", reason)

        (hermes_home / "config.yaml").write_text("platforms:\n  api_server:\n    enabled: true\n")
        with patch.dict(os.environ, {
            "API_SERVER_ENABLED": "false",
            "API_SERVER_KEY": "local-test-key-123456",
        }, clear=True):
            client, reason = hermes.ApiClient.configured(hermes_home)
        self.assertIsNone(reason)
        self.assertEqual(client.base_url, "http://127.0.0.1:8642")

    async def test_api_server_uses_config_extra_key_fallback_and_explicit_false_disables(self):
        hermes_home = self.base / "configured-extra-key-hermes"
        hermes_home.mkdir()
        (hermes_home / "config.yaml").write_text(
            "platforms:\n"
            "  api_server:\n"
            "    enabled: true\n"
            "    extra:\n"
            "      key: local-test-key-123456\n"
            "      host: 127.0.0.1\n"
        )

        with patch.dict(os.environ, {}, clear=True):
            client, reason = hermes.ApiClient.configured(hermes_home)
        self.assertIsNone(reason)
        self.assertIsNotNone(client)
        self.assertEqual(client.base_url, "http://127.0.0.1:8642")

        (hermes_home / "config.yaml").write_text(
            "platforms:\n"
            "  api_server:\n"
            "    enabled: false\n"
            "    extra:\n"
            "      key: local-test-key-123456\n"
            "      host: 127.0.0.1\n"
        )
        with patch.dict(os.environ, {}, clear=True):
            client, reason = hermes.ApiClient.configured(hermes_home)
        self.assertIsNone(client)
        self.assertIn("explicitly false", reason)

    async def test_api_server_config_extra_key_fallback_still_requires_strong_key(self):
        hermes_home = self.base / "weak-extra-key-hermes"
        hermes_home.mkdir()
        (hermes_home / "config.yaml").write_text(
            "platforms:\n"
            "  api_server:\n"
            "    enabled: true\n"
            "    extra:\n"
            "      key: weak\n"
            "      host: 127.0.0.1\n"
        )
        with patch.dict(os.environ, {}, clear=True):
            client, reason = hermes.ApiClient.configured(hermes_home)
        self.assertIsNone(client)
        self.assertIn("too weak", reason)

    async def test_weak_env_or_dotenv_key_falls_back_to_config_extra_key(self):
        config_key = "config-extra-key-123456"
        weak_key = "                weak                "
        for source in ("process-env", "dotenv"):
            with self.subTest(source=source):
                hermes_home = self.base / f"weak-{source}-key-hermes"
                hermes_home.mkdir()
                (hermes_home / "config.yaml").write_text(
                    "platforms:\n"
                    "  api_server:\n"
                    "    enabled: true\n"
                    "    extra:\n"
                    f"      key: {config_key}\n"
                    "      host: 127.0.0.1\n"
                )
                if source == "dotenv":
                    (hermes_home / ".env").write_text(f"API_SERVER_KEY={weak_key}\n")
                    env = {}
                else:
                    env = {"API_SERVER_KEY": weak_key}

                with patch.dict(os.environ, env, clear=True):
                    client, reason = hermes.ApiClient.configured(hermes_home)
                self.assertIsNone(reason)
                self.assertIsNotNone(client)
                self.assertEqual(client._key, config_key)

    async def test_api_server_trims_whitespace_for_key_strength_validation(self):
        hermes_home = self.base / "whitespace-api-key-hermes"
        hermes_home.mkdir()
        (hermes_home / "config.yaml").write_text(
            "platforms:\n"
            "  api_server:\n"
            "    enabled: true\n"
            "    extra:\n"
            "      host: 127.0.0.1\n"
        )
        padded_valid_key = "  local-test-key-123456  "
        with patch.dict(os.environ, {"API_SERVER_KEY": padded_valid_key}, clear=True):
            client, reason = hermes.ApiClient.configured(hermes_home)
        self.assertIsNone(reason)
        self.assertIsNotNone(client)
        self.assertEqual(client._key, padded_valid_key)

        with patch.dict(os.environ, {"API_SERVER_KEY": "        weak        "}, clear=True):
            client, reason = hermes.ApiClient.configured(hermes_home)
        self.assertIsNone(client)
        self.assertIn("too weak", reason)

    async def test_api_server_rejects_upstream_placeholder_secret_shapes(self):
        hermes_home = self.base / "placeholder-api-key-hermes"
        hermes_home.mkdir()
        (hermes_home / "config.yaml").write_text(
            "platforms:\n"
            "  api_server:\n"
            "    enabled: true\n"
            "    extra:\n"
            "      host: 127.0.0.1\n"
        )
        for placeholder in (
            "your_google_ai_studio_key_here",
            "sk-xxxxxxxxxxxxxxxx",
            "xxxx xxxx xxxx xxxx",
        ):
            with self.subTest(placeholder=placeholder):
                with patch.dict(os.environ, {"API_SERVER_KEY": placeholder}, clear=True):
                    client, reason = hermes.ApiClient.configured(hermes_home)
                self.assertIsNone(client)
                self.assertIn("too weak", reason)

    async def test_valid_env_key_overrides_config_key_and_explicit_false_still_wins(self):
        hermes_home = self.base / "env-precedence-api-key-hermes"
        hermes_home.mkdir()
        config_key = "config-extra-key-123456"
        env_key = "process-env-key-987654"
        (hermes_home / "config.yaml").write_text(
            "platforms:\n"
            "  api_server:\n"
            "    enabled: true\n"
            "    extra:\n"
            f"      key: {config_key}\n"
            "      host: 127.0.0.1\n"
        )
        with patch.dict(os.environ, {"API_SERVER_KEY": env_key}, clear=True):
            client, reason = hermes.ApiClient.configured(hermes_home)
        self.assertIsNone(reason)
        self.assertIsNotNone(client)
        self.assertEqual(client._key, env_key)

        (hermes_home / "config.yaml").write_text(
            "platforms:\n"
            "  api_server:\n"
            "    enabled: false\n"
            "    extra:\n"
            f"      key: {config_key}\n"
            "      host: 127.0.0.1\n"
        )
        with patch.dict(os.environ, {"API_SERVER_KEY": env_key}, clear=True):
            client, reason = hermes.ApiClient.configured(hermes_home)
        self.assertIsNone(client)
        self.assertIn("explicitly false", reason)

    async def test_malformed_api_run_id_is_rejected_before_path_interpolation(self):
        for invalid_run_id in ("../escape", "run/nested", "", "run?query"):
            with self.subTest(run_id=invalid_run_id):
                self.mod._hermes_api.next_run_id = invalid_run_id
                self.mod._hermes_api.calls.clear()
                with self.assertRaisesRegex(CommandError, "invalid run id"):
                    await self.mod.hermes_chat({"prompt": "must not poll"})
                self.assertEqual(self.mod._hermes_api.calls, [
                    ("POST", "/v1/runs", {"input": "must not poll"}),
                ])
                self.assertFalse(self.mod._jobs)

    async def test_api_capabilities_require_submission_and_stop_contracts(self):
        capabilities = {
            "auth": {"type": "bearer", "required": True},
            "features": {
                "run_submission": True,
                "run_status": True,
                "run_stop": True,
                "run_approval_response": True,
                "approval_events": True,
            },
            "endpoints": {
                "runs": {"method": "POST", "path": "/v1/runs"},
                "run_status": {"method": "GET", "path": "/v1/runs/{run_id}"},
                "run_approval": {"method": "POST", "path": "/v1/runs/{run_id}/approval"},
                "run_stop": {"method": "POST", "path": "/v1/runs/{run_id}/stop"},
            },
        }

        def fake_request(method, path, body=None):
            self.assertEqual((method, path), ("GET", "/v1/capabilities"))
            return capabilities

        client = hermes.ApiClient("http://127.0.0.1:8642", "1234567890abcdef", request=fake_request)
        await client.ensure_safe()
        for endpoint, value in (
            ("runs", {"method": "POST", "path": "/v1/other"}),
            ("run_stop", {"method": "POST", "path": "/v1/runs/{run_id}/cancel"}),
        ):
            with self.subTest(endpoint=endpoint):
                original = capabilities["endpoints"][endpoint]
                capabilities["endpoints"][endpoint] = value
                with self.assertRaisesRegex(hermes.ApiUnavailable, "explicit tool approvals"):
                    await client.ensure_safe()
                capabilities["endpoints"][endpoint] = original

    async def test_invalid_pending_controls_are_not_in_snapshot_or_forwarded(self):
        self.mod._jobs["job-controls"] = {
            "kind": "hermes.chat",
            "status": "running",
            "started_at": time.time(),
            "pending_controls": [
                {"description": "missing identity", "prompt_id": "", "execution_generation": 1},
                {"description": "unsafe identity", "prompt_id": "approval id", "execution_generation": 3},
                {"description": "invalid generation", "prompt_id": "approval1", "execution_generation": True},
                {"description": "valid identity", "prompt_id": "approval2", "execution_generation": 2},
            ],
        }
        controls = self.mod._collect_all()["pending_jobs"][0]["pending_controls"]
        self.assertEqual(controls, [
            {"description": "valid identity", "prompt_id": "approval2", "execution_generation": 2},
        ])
        self.mod._jobs["job-controls"]["run_id"] = "run-1"
        before = len(self.mod._hermes_api.calls)
        with self.assertRaisesRegex(CommandError, "stale"):
            await self.mod.hermes_approval({
                "job_id": "job-controls",
                "request_id": "approval1",
                "execution_generation": 1,
                "choice": "once",
            })
        self.assertEqual(len(self.mod._hermes_api.calls), before)

    async def test_no_safe_api_approval_fallback_invokes_cli(self):
        class UnverifiedApi(_FakeHermesApi):
            async def ensure_safe(self):
                raise hermes.ApiUnavailable(
                    "Hermes tablet chat is disabled: explicit tool approval was not verified."
                )

        self.mod._hermes_api = UnverifiedApi()
        with patch("agents.sh") as cli:
            with self.assertRaisesRegex(CommandError, "explicit tool approval"):
                await self.mod.hermes_chat({"prompt": "make a change"})
            cli.assert_not_called()

    async def test_named_profiles_remain_disabled_until_independent_setup_exists(self):
        with self.assertRaisesRegex(CommandError, "named profiles"):
            await self.mod.hermes_chat({"prompt": "hello", "profile": "cody"})

    async def test_refresh_publishes_full_snapshot_and_summary(self):
        await self.mod.refresh({})
        self.assertEqual(len(self.published), 1)
        topic, snap = self.published[0]
        self.assertEqual(topic, "agents")
        self.assertEqual(snap["summary"]["available_agents"], 5)
        self.assertTrue(snap["summary"]["hermes_paused"])
        self.assertGreaterEqual(snap["summary"]["needs_attention"], 2)
        self.assertEqual(snap["summary"]["tokens"]["total"], 1260 + 5000 + 470 + 180 + 325)

    async def test_messages_command_validates_inputs(self):
        res = await self.mod.get_messages({"agent": "hermes", "session_id": "s1", "limit": 10})
        self.assertEqual(len(res["messages"]), 2)
        for bad in (
            {"agent": "unknown", "session_id": "s1"},
            {"agent": "hermes", "session_id": "-rf"},
            {"agent": "hermes", "session_id": "s1", "profile": "../etc"},
            {"agent": "hermes", "session_id": "s1", "limit": True},
            {"agent": "hermes", "session_id": "s1", "limit": 101},
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(CommandError):
                    await self.mod.get_messages(bad)

    async def test_hermes_control_commands_validate_and_invoke_sh(self):
        calls = []

        async def fake_sh(*argv, **_kwargs):
            calls.append(argv)
            if argv[:3] == ("hermes", "usage", "--json"):
                return json.dumps({"plan": "pro"})
            return "ok"

        with patch("agents.sh", side_effect=fake_sh):
            await self.mod.hermes_pause({"reason": "sleeping"})
            await self.mod.hermes_resume({})
            usage = await self.mod.hermes_usage({"provider": "openai"})
            await self.mod.hermes_cron({"action": "pause", "job_id": "daily-summary", "profile": "cody"})
            with self.assertRaises(CommandError):
                await self.mod.hermes_cron({"action": "pause"})
            with self.assertRaises(CommandError):
                await self.mod.hermes_cron({"action": "delete", "job_id": "daily-summary"})
            with self.assertRaises(CommandError):
                await self.mod.hermes_pause({"reason": 123})

        self.assertEqual(usage, {"usage": {"plan": "pro"}})
        self.assertEqual(calls, [
            ("hermes", "pause", "--reason", "sleeping"),
            ("hermes", "resume"),
            ("hermes", "usage", "--json", "--provider", "openai"),
            ("hermes", "-p", "cody", "cron", "pause", "daily-summary"),
        ])

    async def test_hermes_kanban_list_filters_and_validates(self):
        res = await self.mod.hermes_kanban_list({"status": "running"})
        self.assertEqual(len(res["tasks"]), 1)
        self.assertEqual(res["tasks"][0]["id"], "t1")
        with self.assertRaises(CommandError):
            await self.mod.hermes_kanban_list({"status": "invalid"})

    async def test_hermes_chat_emits_completion_and_returns_session(self):
        with self.assertRaises(CommandError):
            await self.mod.hermes_chat({"prompt": "   "})
        with self.assertRaises(CommandError):
            await self.mod.hermes_chat({"prompt": "hi", "model": "--bad"})
        res = await self.mod.hermes_chat({"prompt": "status?"})
        self.assertEqual(res["session_id"], "api-session-1")
        await asyncio.gather(*list(self.mod._job_tasks.values()))
        result = self.events[-1][1]
        self.assertTrue(result["ok"])
        self.assertEqual(result["output"], "Hello from Hermes")
        self.assertEqual(self.mod._finished_jobs[0]["job_id"], res["job_id"])
        self.assertEqual(self.mod._collect_all()["finished_jobs"][0]["session_id"], "api-session-1")

    async def test_safety_gate_fails_closed_without_approval_capability(self):
        class UnsafeApi(_FakeHermesApi):
            async def ensure_safe(self):
                raise hermes.ApiUnavailable("This Hermes API does not support explicit tool approvals.")
        self.mod._hermes_api = UnsafeApi()
        with self.assertRaisesRegex(CommandError, "explicit tool approvals"):
            await self.mod.hermes_chat({"prompt": "run something"})
        self.assertFalse(self.mod._jobs)
        self.assertFalse(self.mod._hermes_api.submissions)

    async def test_approval_requires_current_identity_and_forwards_explicit_choice(self):
        self.mod._hermes_api.statuses = [{
            "status": "running", "session_id": "api-session-1",
            "pending_controls": [{"prompt_id": "approval1", "execution_generation": 4}],
        }]
        res = await self.mod.hermes_chat({"prompt": "do work"})
        job_id = res["job_id"]
        deadline = time.monotonic() + 2
        while not self.mod._jobs[job_id].get("pending_controls") and time.monotonic() < deadline:
            await asyncio.sleep(.01)
        with self.assertRaisesRegex(CommandError, "stale"):
            await self.mod.hermes_approval({"job_id": job_id, "request_id": "approval1", "execution_generation": 3, "choice": "once"})
        await self.mod.hermes_approval({"job_id": job_id, "request_id": "approval1", "execution_generation": 4, "choice": "deny"})
        self.assertEqual(self.mod._hermes_api.approvals[-1][1]["choice"], "deny")
        task = self.mod._job_tasks[job_id]
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    async def test_finished_jobs_are_bounded_to_twenty_and_upsert_by_job_id(self):
        for i in range(24):
            self.mod._finish_job({"job_id": f"job{i}", "ok": True, "output": str(i)})
        self.mod._finish_job({"job_id": "job23", "ok": False, "error": "updated"})
        snapshot = self.mod._collect_all()
        self.assertEqual(len(snapshot["finished_jobs"]), 20)
        self.assertEqual(snapshot["finished_jobs"][0]["job_id"], "job23")
        self.assertEqual(sum(j["job_id"] == "job23" for j in snapshot["finished_jobs"]), 1)

    async def test_followup_chat_passes_returned_hermes_session(self):
        first = await self.mod.hermes_chat({"prompt": "first"})
        await asyncio.gather(*list(self.mod._job_tasks.values()))
        second = await self.mod.hermes_chat({"prompt": "follow up", "session_id": first["session_id"]})
        await asyncio.gather(*list(self.mod._job_tasks.values()))
        submitted = [body for method, path, body in self.mod._hermes_api.calls if method == "POST" and path == "/v1/runs"]
        self.assertEqual(submitted[1]["session_id"], first["session_id"])
        self.assertEqual(second["session_id"], first["session_id"])

    async def test_concurrency_limit_and_shutdown_stop_active_runs(self):
        self.mod._hermes_api.statuses = [{"status": "running", "session_id": "api-session-1"}]
        first = await self.mod.hermes_chat({"prompt": "one"})
        second = await self.mod.hermes_chat({"prompt": "two"})
        with self.assertRaisesRegex(CommandError, "Too many concurrent"):
            await self.mod.hermes_chat({"prompt": "three"})
        run_task = asyncio.create_task(self.mod.run())
        await asyncio.sleep(.02)
        await self.mod.shutdown()
        run_task.cancel()
        await asyncio.gather(run_task, return_exceptions=True)
        self.assertTrue(self.mod._job_tasks == {})
        stopped = [path for method, path, _ in self.mod._hermes_api.calls if path.endswith("/stop")]
        self.assertEqual(len(stopped), 2)
        self.assertIn(first["job_id"], [e[1]["job_id"] for e in self.events])
        self.assertIn(second["job_id"], [e[1]["job_id"] for e in self.events])

    async def test_status_publish_failure_does_not_cancel_running_chat(self):
        self.mod._hermes_api.statuses = [{"status": "running", "session_id": "api-session-1"}]

        async def broken_publish(data):
            raise RuntimeError("tablet publish failed")

        self.mod.publish = broken_publish
        with self.assertRaisesRegex(RuntimeError, "tablet publish failed"):
            await self.mod.hermes_chat({"prompt": "survive snapshot error"})
        job_id = next(iter(self.mod._job_tasks))
        task = self.mod._job_tasks[job_id]
        self.assertFalse(task.done())
        await self.mod.shutdown()

    async def test_env_host_port_only_overlay_when_env_key_is_usable(self):
        hermes_home = self.base / "env-overlay-hermes"
        hermes_home.mkdir()
        config_key = "config-extra-key-123456"
        env_key = "process-env-key-987654"
        (hermes_home / "config.yaml").write_text(
            "platforms:\n"
            "  api_server:\n"
            "    enabled: true\n"
            "    extra:\n"
            f"      key: {config_key}\n"
            "      host: 0.0.0.0\n"
            "      port: 9555\n"
        )

        with patch.dict(os.environ, {
            "API_SERVER_KEY": "weak",
            "API_SERVER_HOST": "127.0.0.1",
            "API_SERVER_PORT": "8642",
        }, clear=True):
            client, reason = hermes.ApiClient.configured(hermes_home)
        self.assertIsNone(client)
        self.assertIn("bound to this PC only", reason)

        with patch.dict(os.environ, {
            "API_SERVER_KEY": env_key,
            "API_SERVER_HOST": "127.0.0.1",
            "API_SERVER_PORT": "8642",
        }, clear=True):
            client, reason = hermes.ApiClient.configured(hermes_home)
        self.assertIsNone(reason)
        self.assertEqual(client.base_url, "http://127.0.0.1:8642")
        self.assertEqual(client._key, env_key)

        with patch.dict(os.environ, {}, clear=True):
            client, reason = hermes.ApiClient.configured(hermes_home)
        self.assertIsNone(reason)
        self.assertEqual(client.base_url, "http://0.0.0.0:9555")
        self.assertIsNone(client)

        with patch.dict(os.environ, {
            "API_SERVER_KEY": "local-test-key-123456",
            "API_SERVER_HOST": "127.0.0.1",
            "API_SERVER_PORT": "8642",
        }, clear=False):
            client, reason = hermes.ApiClient.configured(hermes_home)
        self.assertIsNone(reason)
        self.assertEqual(client.base_url, "http://127.0.0.1:8642")

    async def test_weak_env_key_does_not_overlay_remote_config_host(self):
        hermes_home = self.base / "weak-env-no-overlay-hermes"
        hermes_home.mkdir()
        (hermes_home / "config.yaml").write_text(
            "platforms:\n"
            "  api_server:\n"
            "    enabled: true\n"
            "    extra:\n"
            "      key: config-extra-key-123456\n"
            "      host: 0.0.0.0\n"
            "      port: 9555\n"
        )

        for env in (
            {"API_SERVER_KEY": "weak", "API_SERVER_HOST": "127.0.0.1", "API_SERVER_PORT": "8642"},
            {"API_SERVER_HOST": "127.0.0.1", "API_SERVER_PORT": "8642"},
        ):
            with self.subTest(env=env):
                with patch.dict(os.environ, env, clear=True):
                    client, reason = hermes.ApiClient.configured(hermes_home)
                self.assertIsNone(client)
                self.assertIn("bound to this PC only", reason)

    async def test_usable_env_key_overlays_config_host_port_and_key(self):
        hermes_home = self.base / "usable-env-overlay-hermes"
        hermes_home.mkdir()
        env_key = "process-env-key-987654"
        (hermes_home / "config.yaml").write_text(
            "platforms:\n"
            "  api_server:\n"
            "    enabled: true\n"
            "    extra:\n"
            "      key: config-extra-key-123456\n"
            "      host: 0.0.0.0\n"
            "      port: 9555\n"
        )
        with patch.dict(os.environ, {
            "API_SERVER_KEY": env_key,
            "API_SERVER_HOST": "127.0.0.1",
            "API_SERVER_PORT": "8642",
        }, clear=True):
            client, reason = hermes.ApiClient.configured(hermes_home)
        self.assertIsNone(reason)
        self.assertEqual(client.base_url, "http://127.0.0.1:8642")
        self.assertEqual(client._key, env_key)

    async def test_config_key_fallback_uses_config_host_and_port(self):
        hermes_home = self.base / "config-fallback-overlay-hermes"
        hermes_home.mkdir()
        config_key = "config-extra-key-123456"
        (hermes_home / "config.yaml").write_text(
            "platforms:\n"
            "  api_server:\n"
            "    enabled: true\n"
            "    extra:\n"
            f"      key: {config_key}\n"
            "      host: localhost\n"
            "      port: 9555\n"
        )
        with patch.dict(os.environ, {"API_SERVER_KEY": "weak", "API_SERVER_HOST": "127.0.0.1", "API_SERVER_PORT": "8642"}, clear=True):
            client, reason = hermes.ApiClient.configured(hermes_home)
        self.assertIsNone(reason)
        self.assertEqual(client.base_url, "http://localhost:9555")
        self.assertEqual(client._key, config_key)

    async def test_cron_attention_ages_failures_and_respects_last_success(self):
        from agent_providers import hermes

        ex_db = self.base / "hermes" / "cron" / "executions.db"
        con = sqlite3.connect(ex_db)
        con.execute(
            "INSERT INTO executions VALUES (?,?,?,?,?,?,?,?,?)",
            ("old-failed", "daily-summary", "cron", "failed", str(time.time() - 100 * 86400), str(time.time() - 100 * 86400), str(time.time() - 100 * 86400), "old", None),
        )
        con.commit()
        con.close()

        cron = hermes._read_cron([("default", self.base / "hermes")])
        self.assertEqual(cron["failed_runs"], 1)

        con = sqlite3.connect(ex_db)
        con.execute(
            "INSERT INTO executions VALUES (?,?,?,?,?,?,?,?,?)",
            ("recent-success", "daily-summary", "cron", "succeeded", str(time.time() - 5), str(time.time() - 5), str(time.time() - 5), None, None),
        )
        con.commit()
        con.close()

        cron = hermes._read_cron([("default", self.base / "hermes")])
        self.assertEqual(cron["failed_runs"], 0)


if __name__ == "__main__":
    unittest.main()
