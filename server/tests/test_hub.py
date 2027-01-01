import asyncio
import unittest
from unittest.mock import patch

import main


class _ClosedWebSocket:
    closed = False

    async def prepare(self, _request):
        self.closed = True

    def __aiter__(self):
        return self

    async def __anext__(self):
        raise StopAsyncIteration

    async def close(self):
        self.closed = True


class HubLoadTests(unittest.TestCase):
    def test_loads_implemented_modules_and_skips_unimplemented_modules(self):
        with patch.object(main, "Tokens", return_value=object()):
            hub = main.Hub()

        hub.load()

        self.assertEqual(
            set(hub.modules),
            {"media", "audio", "stats", "notifications", "wallpaper"},
        )
        self.assertNotIn("system", hub.modules)
        self.assertNotIn("agents", hub.modules)


class HubHeartbeatTests(unittest.IsolatedAsyncioTestCase):
    async def test_websocket_heartbeat_is_thirty_seconds(self):
        with patch.object(main, "Tokens", return_value=object()):
            hub = main.Hub()
        websocket = _ClosedWebSocket()

        with patch.object(main.web, "WebSocketResponse", return_value=websocket) as create_ws:
            await hub.ws(object())
            await asyncio.sleep(0)

        create_ws.assert_called_once_with(heartbeat=30, max_msg_size=1024 * 1024)


if __name__ == "__main__":
    unittest.main()
