import asyncio
import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from base import CommandError
from notifications import Notifications


class _FakeStream:
    def __init__(self, lines=()):
        self.lines = list(lines)
        self.index = 0

    async def readline(self):
        if self.index == len(self.lines):
            return b""
        line = self.lines[self.index]
        self.index += 1
        return line

    def feed(self, line):
        self.lines.append(line)


class _FakeProcess:
    def __init__(self, lines=()):
        self.stdout = _FakeStream(lines)
        self.returncode = None

    def kill(self):
        self.returncode = 0

    async def wait(self):
        return self.returncode


def _history_entry(index):
    return {
        "appName": f"app-{index}",
        "summary": f"title-{index}",
        "body": f"body-{index}",
        "urgency": index % 3,
        "time": 1_700_000_000_000 + index * 1_000,
    }


class NotificationHistoryTests(unittest.IsolatedAsyncioTestCase):
    async def test_monitor_starts_before_history_and_publishes_buffered_event(self):
        history = [_history_entry(1)]
        message = {
            "member": "Notify",
            "payload": ["live-app", 0, "", "live-title", "live-body", [], {}, -1],
        }
        process = _FakeProcess()
        order = []
        published = []

        async def publish(topic, snapshot):
            published.append((topic, snapshot))

        async def load_history(*args):
            self.assertIn("monitor-started", order)
            order.append("history-started")
            process.stdout.feed(json.dumps(message).encode() + b"\n")
            await asyncio.sleep(0)
            return json.dumps(history)

        async def start_monitor(*args, **kwargs):
            order.append("monitor-started")
            return process

        notifications = Notifications(publish)
        with patch("notifications.sh", new=AsyncMock(side_effect=load_history)), \
             patch("notifications.asyncio.create_subprocess_exec",
                   new=AsyncMock(side_effect=start_monitor)):
            with self.assertRaises(CommandError):
                await notifications.run()

        self.assertEqual(order, ["monitor-started", "history-started"])
        self.assertEqual(published[0][1]["items"][0]["title"], "title-1")
        self.assertEqual(published[-1][1]["items"][0]["title"], "live-title")

    async def test_monitor_spawn_failure_still_publishes_history(self):
        published = []

        async def publish(topic, snapshot):
            published.append((topic, snapshot))

        notifications = Notifications(publish)
        with patch("notifications.sh", new=AsyncMock(
                return_value=json.dumps([_history_entry(1)]))), \
             patch("notifications.asyncio.create_subprocess_exec",
                   new=AsyncMock(side_effect=PermissionError("private details"))), \
             self.assertLogs("notifications", level="WARNING") as logs:
            with self.assertRaises(CommandError):
                await notifications.run()

        self.assertEqual(published[0][1]["items"][0]["title"], "title-1")
        self.assertNotIn("private details", "\n".join(logs.output))

    async def test_initial_snapshot_contains_latest_50_entries_newest_first(self):
        history = [_history_entry(index) for index in range(63)]
        process = _FakeProcess()
        published = []

        async def publish(topic, snapshot):
            published.append((topic, snapshot))

        notifications = Notifications(publish)
        with patch("notifications.sh", new=AsyncMock(return_value=json.dumps(history))) as history_command, \
             patch("notifications.asyncio.create_subprocess_exec",
                   new=AsyncMock(return_value=process)) as monitor_command:
            with self.assertRaises(CommandError):
                await notifications.run()

        history_command.assert_awaited_once_with("axctl", "notification", "list")
        monitor_command.assert_awaited_once()
        initial = published[0][1]["items"]
        self.assertEqual(len(initial), 50)
        self.assertEqual(initial[0]["title"], "title-62")
        self.assertEqual(initial[-1]["title"], "title-13")
        self.assertEqual(
            (initial[0]["app"], initial[0]["body"], initial[0]["urgency"], initial[0]["time"]),
            ("app-62", "body-62", 2, 1_700_000_062),
        )
        self.assertEqual(len({item["id"] for item in initial}), 50)
        self.assertEqual(
            set(initial[0]),
            {"id", "app", "title", "body", "urgency", "time"},
        )

    async def test_history_defaults_missing_and_malformed_urgency(self):
        history = [_history_entry(index) for index in range(3)]
        for entry in history:
            entry.pop("urgency")
        history[1]["urgency"] = False
        history[2]["urgency"] = "high"
        published = []

        async def publish(topic, snapshot):
            published.append((topic, snapshot))

        notifications = Notifications(publish)
        with patch("notifications.sh", new=AsyncMock(return_value=json.dumps(history))), \
             patch("notifications.asyncio.create_subprocess_exec",
                   new=AsyncMock(return_value=_FakeProcess())), \
             self.assertLogs("notifications", level="WARNING") as logs:
            with self.assertRaises(CommandError):
                await notifications.run()

        items = published[0][1]["items"]
        self.assertEqual(len(items), 3)
        self.assertEqual([item["urgency"] for item in items], [1, 1, 1])
        self.assertTrue(any("normalized to default" in line for line in logs.output))

    async def test_method_return_id_dedupes_overlap_and_keeps_unmatched_notifications(self):
        history_entry = _history_entry(1)
        history_entry.update({
            "appName": "same-app",
            "summary": "same-title",
            "body": "same-body",
            "id": 42,
        })

        def notify_call(sender, cookie, replaces_id=0):
            return {
                "type": "method_call",
                "sender": sender,
                "destination": "org.freedesktop.Notifications",
                "cookie": cookie,
                "member": "Notify",
                "payload": {
                    "type": "susssasa{sv}i",
                    "data": [
                        "same-app", replaces_id, "", "same-title", "same-body", [], {}, -1,
                    ],
                },
            }

        def notify_return(destination, cookie, notification_id):
            return {
                "type": "method_return",
                "sender": ":1.1",
                "destination": destination,
                "reply_cookie": cookie,
                "payload": {"type": "u", "data": [notification_id]},
            }

        process = _FakeProcess([
            json.dumps(notify_call(":1.20", 17)).encode() + b"\n",
            json.dumps(notify_call(":1.21", 17)).encode() + b"\n",
            json.dumps(notify_call(":1.22", 18, 42)).encode() + b"\n",
            json.dumps(notify_return(":1.20", 17, 42)).encode() + b"\n",
            json.dumps(notify_return(":1.21", 17, 99)).encode() + b"\n",
            json.dumps(notify_return(":1.22", 18, 42)).encode() + b"\n",
        ])
        published = []

        async def publish(topic, snapshot):
            published.append((topic, snapshot))

        notifications = Notifications(publish)
        clock = iter([1_800_000_000, 1_900_000_000, 2_000_000_000])
        monitor_command = AsyncMock(return_value=process)
        with patch("notifications.sh", new=AsyncMock(
                return_value=json.dumps([history_entry]))), \
             patch("notifications.asyncio.create_subprocess_exec",
                   new=monitor_command), \
             patch("notifications.time", SimpleNamespace(
                 time=lambda: next(clock))):
            with self.assertRaises(CommandError):
                await notifications.run()

        monitor_args = monitor_command.await_args.args
        self.assertIn("type='method_return',sender='org.freedesktop.Notifications'", monitor_args)
        self.assertIn("type='error'", monitor_args)
        items = published[-1][1]["items"]
        self.assertEqual(len(items), 3)
        self.assertEqual(
            [(item["app"], item["title"], item["body"]) for item in items],
            [("same-app", "same-title", "same-body")] * 3,
        )
        self.assertEqual(
            [item["time"] for item in items],
            [2_000_000_000, 1_900_000_000, history_entry["time"] / 1000],
        )

    async def test_live_event_appends_to_history_with_unique_ids_and_cap(self):
        history = [_history_entry(index) for index in range(50)]
        message = {
            "member": "Notify",
            "payload": ["live-app", 0, "", "live-title", "live-body", [], {}, -1],
        }
        process = _FakeProcess([json.dumps(message).encode() + b"\n"])
        published = []

        async def publish(topic, snapshot):
            published.append((topic, snapshot))

        notifications = Notifications(publish)
        with patch("notifications.sh", new=AsyncMock(return_value=json.dumps(history))), \
             patch("notifications.asyncio.create_subprocess_exec",
                   new=AsyncMock(return_value=process)):
            with self.assertRaises(CommandError):
                await notifications.run()

        initial = published[0][1]["items"]
        latest = published[-1][1]["items"]
        self.assertEqual(len(initial), 50)
        self.assertEqual(len(latest), 50)
        self.assertEqual(
            (latest[0]["app"], latest[0]["title"], latest[0]["body"]),
            ("live-app", "live-title", "live-body"),
        )
        self.assertEqual(len({item["id"] for item in latest}), 50)
        self.assertEqual(
            {item["id"] for item in latest} & {item["id"] for item in initial},
            {item["id"] for item in initial[:-1]},
        )

    async def test_malformed_history_warns_and_monitor_still_starts(self):
        process = _FakeProcess()
        published = []

        async def publish(topic, snapshot):
            published.append((topic, snapshot))

        notifications = Notifications(publish)
        with patch("notifications.sh", new=AsyncMock(return_value='[{"appName": 7}]')), \
             patch("notifications.asyncio.create_subprocess_exec",
                   new=AsyncMock(return_value=process)) as monitor_command, \
             self.assertLogs("notifications", level="WARNING") as logs:
            with self.assertRaises(CommandError):
                await notifications.run()

        monitor_command.assert_awaited_once()
        self.assertEqual(published[0], ("notifications", {"items": [], "unread": 0}))
        self.assertTrue(any("notification history" in line.lower() for line in logs.output))
        self.assertNotIn("appName", "\n".join(logs.output))

    async def test_unavailable_history_warns_and_monitor_still_starts(self):
        process = _FakeProcess()
        published = []

        async def publish(topic, snapshot):
            published.append((topic, snapshot))

        notifications = Notifications(publish)
        with patch("notifications.sh", new=AsyncMock(side_effect=CommandError("unavailable"))), \
             patch("notifications.asyncio.create_subprocess_exec",
                   new=AsyncMock(return_value=process)) as monitor_command, \
             self.assertLogs("notifications", level="WARNING") as logs:
            with self.assertRaises(CommandError):
                await notifications.run()

        monitor_command.assert_awaited_once()
        self.assertEqual(published[0], ("notifications", {"items": [], "unread": 0}))
        self.assertTrue(any("notification history" in line.lower() for line in logs.output))
        self.assertNotIn("unavailable", "\n".join(logs.output))

    async def test_history_command_os_error_warns_and_monitor_still_starts(self):
        process = _FakeProcess()
        published = []

        async def publish(topic, snapshot):
            published.append((topic, snapshot))

        notifications = Notifications(publish)
        with patch("notifications.sh", new=AsyncMock(side_effect=PermissionError("denied"))), \
             patch("notifications.asyncio.create_subprocess_exec",
                   new=AsyncMock(return_value=process)) as monitor_command, \
             self.assertLogs("notifications", level="WARNING") as logs:
            with self.assertRaises(CommandError):
                await notifications.run()

        monitor_command.assert_awaited_once()
        self.assertEqual(published[0], ("notifications", {"items": [], "unread": 0}))
        self.assertTrue(any("notification history" in line.lower() for line in logs.output))
        self.assertNotIn("denied", "\n".join(logs.output))


if __name__ == "__main__":
    unittest.main()
