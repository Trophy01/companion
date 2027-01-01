import asyncio
import io
import json
import pathlib
import re
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from agents import Agents
from audio import Audio
from base import CommandError
from media import Media
from notifications import Notifications
from stats import Stats
from wallpaper import Wallpaper


class CommandContractTests(unittest.TestCase):
    def test_every_shipped_view_command_is_registered_by_a_module(self):
        root = pathlib.Path(__file__).resolve().parents[2]
        command_pattern = re.compile(r"(?:runCommand\(\s*context,\s*|_call\()'([^']+)'")
        called = {
            command
            for source in (root / "app" / "lib").rglob("*.dart")
            for command in command_pattern.findall(source.read_text())
        }

        modules = (Media, Audio, Stats, Notifications, Wallpaper, Agents)
        registered = {
            command
            for module in modules
            for command in module(lambda *_: None).commands
        }

        self.assertTrue(called, "expected to discover commands in app/lib")
        self.assertEqual(called - registered, set())


class MediaCommandTests(unittest.IsolatedAsyncioTestCase):
    async def test_mpris_metadata_and_seek_use_seconds(self):
        async def publish(*_args):
            return None

        raw_metadata = (
            "spotify\x1fPlaying\x1fTitle\x1fArtist\x1fAlbum\x1f"
            "\x1f120000000\x1f30000000"
        )
        commands = []

        async def fake_sh(*argv, **_kwargs):
            if argv[:3] == ("playerctl", "-a", "metadata"):
                return raw_metadata
            commands.append(argv)
            return ""

        media = Media(publish)
        with patch("media.sh", side_effect=fake_sh):
            players = await media._get_players()
            media._players = players
            media._active = "spotify"
            await media.seek({"position": 30, "player": "spotify"})
            with self.assertRaises(CommandError):
                await media.seek({"position": 120.1, "player": "spotify"})

        self.assertEqual((players[0]["length"], players[0]["position"]), (120, 30))
        self.assertIn(
            ("playerctl", "-p", "spotify", "position", "30.0"),
            commands,
        )

    async def test_fallback_tracks_playing_player_when_no_player_was_selected(self):
        async def publish(*_args):
            return None

        media = Media(publish)
        media._get_players = AsyncMock(return_value=[
            {"name": "quiet", "status": "Paused"},
            {"name": "playing", "status": "Playing"},
        ])
        await media._refresh()
        self.assertEqual(media._active, "playing")

        media._get_players = AsyncMock(return_value=[
            {"name": "playing", "status": "Paused"},
            {"name": "quiet", "status": "Playing"},
        ])
        await media._refresh()
        self.assertEqual(media._active, "quiet")

    async def test_selected_player_stays_active_until_it_disappears(self):
        async def publish(*_args):
            return None

        media = Media(publish)
        players = [
            {"name": "quiet", "status": "Paused"},
            {"name": "playing", "status": "Playing"},
        ]
        media._players = players

        await media.set_player({"player": "quiet"})
        media._get_players = AsyncMock(return_value=players)
        await media._refresh()
        self.assertEqual(media._active, "quiet")

        media._get_players = AsyncMock(return_value=[players[1]])
        await media._refresh()
        self.assertEqual(media._active, "playing")

    async def test_player_selection_requires_a_discovered_player(self):
        async def publish(*_args):
            return None

        media = Media(publish)
        media._players = [{"name": "known"}]

        with self.assertRaises(CommandError):
            await media.set_player({"player": "unknown"})

    async def test_seek_rejects_non_numeric_boolean_nonfinite_and_negative_positions(self):
        async def publish(*_args):
            return None

        media = Media(publish)
        media._players = [{"name": "known"}]
        invalid_positions = [True, "1", float("nan"), float("inf"), -0.1]
        commands = []

        async def fake_sh(*argv, **_kwargs):
            commands.append(argv)
            if argv[:3] == ("playerctl", "-a", "metadata"):
                return ""
            return ""

        with patch("media.sh", side_effect=fake_sh):
            for position in invalid_positions:
                with self.subTest(position=position):
                    with self.assertRaises(CommandError):
                        await media.seek({"position": position, "player": "known"})
        self.assertEqual(commands, [])

    async def test_seek_rejects_positions_beyond_player_length(self):
        async def publish(*_args):
            return None

        media = Media(publish)
        media._players = [{"name": "known", "length": 30.0, "can_seek": True}]
        commands = []

        async def fake_sh(*argv, **_kwargs):
            commands.append(argv)
            return ""

        with patch("media.sh", side_effect=fake_sh):
            with self.assertRaises(CommandError):
                await media.seek({"position": 30.1, "player": "known"})
        self.assertEqual(commands, [])

    async def test_seek_rejects_players_that_cannot_seek(self):
        async def publish(*_args):
            return None

        media = Media(publish)
        media._players = [{"name": "known", "length": None, "can_seek": False}]
        commands = []

        async def fake_sh(*argv, **_kwargs):
            commands.append(argv)
            return ""

        with patch("media.sh", side_effect=fake_sh):
            with self.assertRaises(CommandError):
                await media.seek({"position": 0, "player": "known"})
        self.assertEqual(commands, [])


class AudioCommandTests(unittest.IsolatedAsyncioTestCase):
    async def test_volume_must_be_an_integer_between_zero_and_one_hundred(self):
        async def publish(*_args):
            return None

        audio = Audio(publish)
        with patch("audio.sh", new_callable=AsyncMock) as command:
            command.side_effect = lambda *argv, **_kwargs: (
                "[]" if argv[-2:] == ("list", "sinks") else
                "[]" if argv[-2:] == ("list", "sink-inputs") else
                "speaker" if argv[:2] == ("pactl", "get-default-sink") else ""
            )
            for volume in (True, -1, 101):
                with self.subTest(volume=volume):
                    with self.assertRaises(CommandError):
                        await audio.set_volume({"volume": volume})
            command.assert_not_awaited()

    async def test_output_and_app_id_must_match_current_devices(self):
        audio = Audio(lambda *_: None)
        audio._outputs = [{"name": "speaker"}]
        audio._apps = [{"id": 7}]
        with patch("audio.sh", new_callable=AsyncMock) as command:
            with self.assertRaises(CommandError):
                await audio.set_output({"output": "missing"})
            for app_id in (True, 8):
                with self.subTest(app_id=app_id):
                    with self.assertRaises(CommandError):
                        await audio.set_app_mute({"id": app_id, "muted": True})
            command.assert_not_awaited()


class _FakeStream:
    def __init__(self, lines):
        self.lines = iter(lines)

    async def readline(self):
        line = next(self.lines, None)
        if line is None:
            return b""
        return line


class _FakeProcess:
    def __init__(self, lines):
        self.stdout = _FakeStream(lines)
        self.returncode = None

    def kill(self):
        self.returncode = 0

    async def wait(self):
        return self.returncode


class _BlockingStream:
    async def readline(self):
        await asyncio.Event().wait()


class NotificationsCommandTests(unittest.IsolatedAsyncioTestCase):
    async def test_malformed_hints_are_ignored_and_initial_snapshot_is_published(self):
        message = {
            "member": "Notify",
            "payload": ["App", 0, "", "Title", "Body", [], {
                "transient": "malformed",
                "urgency": {"data": "malformed"},
            }, -1],
        }
        process = _FakeProcess([json.dumps(message).encode() + b"\n"])
        published = []

        async def publish(topic, data):
            published.append((topic, data))

        notifications = Notifications(publish)
        with patch("notifications.sh", new=AsyncMock(return_value="[]")), \
             patch("notifications.asyncio.create_subprocess_exec",
                   new=AsyncMock(return_value=process)):
            with self.assertRaises(CommandError):
                await notifications.run()

        self.assertTrue(published, "expected the initial snapshot and parsed notification")
        self.assertEqual(published[0], ("notifications", {"items": [], "unread": 0}))
        self.assertEqual(len(published[1][1]["items"]), 1)
        self.assertEqual(published[1][1]["items"][0]["urgency"], 1)

    async def test_malformed_payload_fields_use_safe_string_defaults(self):
        malformed_message = {"member": "Notify", "payload": {"not": "a list"}}
        extra_fields_message = {
            "member": "Notify",
            "payload": ["App", 0, "", "Title", "Body", [], {}, -1, "extra"],
        }
        missing_fields_message = {
            "member": "Notify",
            "payload": [None, 0, "", None, 42, [], {}, -1],
        }
        process = _FakeProcess([
            json.dumps(malformed_message).encode() + b"\n",
            json.dumps(extra_fields_message).encode() + b"\n",
            json.dumps(missing_fields_message).encode() + b"\n",
        ])
        published = []

        async def publish(topic, data):
            published.append((topic, data))

        notifications = Notifications(publish)
        with patch("notifications.sh", new=AsyncMock(return_value="[]")), \
             patch("notifications.asyncio.create_subprocess_exec",
                   new=AsyncMock(return_value=process)):
            with self.assertRaises(CommandError):
                await notifications.run()

        self.assertEqual(len(published), 2)
        item = published[-1][1]["items"][0]
        self.assertEqual((item["app"], item["title"], item["body"]), ("Unknown", "", ""))

    async def test_non_object_monitor_messages_are_ignored(self):
        process = _FakeProcess([
            json.dumps(value).encode() + b"\n"
            for value in ([], "message", 7, 3.5, None)
        ])
        published = []

        async def publish(topic, data):
            published.append((topic, data))

        notifications = Notifications(publish)
        with patch("notifications.sh", new=AsyncMock(return_value="[]")), \
             patch("notifications.asyncio.create_subprocess_exec",
                   new=AsyncMock(return_value=process)):
            with self.assertRaises(CommandError):
                await notifications.run()

        self.assertEqual(published, [("notifications", {"items": [], "unread": 0})])

    async def test_cancellation_is_not_replaced_by_monitor_shutdown_error(self):
        process = _FakeProcess([])
        process.stdout = _BlockingStream()

        async def publish(*_args):
            return None

        notifications = Notifications(publish)
        with patch("notifications.sh", new=AsyncMock(return_value="[]")), \
             patch("notifications.asyncio.create_subprocess_exec",
                   new=AsyncMock(return_value=process)):
            task = asyncio.create_task(notifications.run())
            await asyncio.sleep(0)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task

    async def test_dismiss_rejects_boolean_ids(self):
        async def publish(*_args):
            return None

        notifications = Notifications(publish)
        with self.assertRaises(CommandError):
            await notifications.notifications_dismiss({"id": True})


class WallpaperSnapshotTests(unittest.IsolatedAsyncioTestCase):
    async def test_file_metadata_changes_version_without_changing_path(self):
        wallpaper = Wallpaper(lambda *_: None)
        wall_data = {"currentWall": "/wallpaper/current.png", "wallPath": "/wallpaper"}
        colors = {"background": "#123456"}
        metadata = iter([
            SimpleNamespace(st_mtime_ns=10, st_size=100),
            SimpleNamespace(st_mtime_ns=10, st_size=100),
            SimpleNamespace(st_mtime_ns=11, st_size=100),
            SimpleNamespace(st_mtime_ns=11, st_size=101),
        ])

        def fake_open(path, *_args, **_kwargs):
            content = wall_data if path == wallpaper.wall_json else colors
            return io.StringIO(json.dumps(content))

        published = []
        async def publish(topic, snapshot):
            published.append((topic, snapshot))

        wallpaper._hub_publish = publish
        with patch("builtins.open", side_effect=fake_open), \
             patch("pathlib.Path.exists", return_value=True), \
             patch("pathlib.Path.stat", side_effect=lambda: next(metadata)):
            await wallpaper._update()
            first_version = published[-1][1]["version"]
            await wallpaper._update()
            self.assertEqual(len(published), 1)
            await wallpaper._update()
            mtime_version = published[-1][1]["version"]
            await wallpaper._update()
            size_version = published[-1][1]["version"]

        self.assertEqual(len(published), 3)
        self.assertEqual(wallpaper.path, pathlib.Path(wall_data["currentWall"]))
        self.assertNotEqual(first_version, mtime_version)
        self.assertNotEqual(mtime_version, size_version)


if __name__ == "__main__":
    unittest.main()
