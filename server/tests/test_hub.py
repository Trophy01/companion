import unittest
from unittest.mock import patch

import main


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


if __name__ == "__main__":
    unittest.main()
