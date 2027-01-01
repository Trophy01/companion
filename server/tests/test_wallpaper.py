import asyncio
import unittest
from unittest.mock import AsyncMock, patch

from wallpaper import Wallpaper


class StopPolling(Exception):
    pass


class WallpaperRunTests(unittest.IsolatedAsyncioTestCase):
    async def test_run_updates_then_waits_before_next_iteration(self):
        wallpaper = Wallpaper(AsyncMock())

        with patch.object(wallpaper, "_update", new=AsyncMock()) as update, patch.object(
            asyncio, "sleep", side_effect=StopPolling
        ) as wait:
            with self.assertRaises(StopPolling):
                await wallpaper.run()

        update.assert_awaited_once_with()
        wait.assert_called_once_with(1)


if __name__ == "__main__":
    unittest.main()
