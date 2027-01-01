import io
import unittest
from unittest.mock import patch

from stats import Stats


class StatsTests(unittest.TestCase):
    def setUp(self):
        self.stats = Stats(lambda *_: None)

    def test_cpu_utilization_uses_two_proc_stat_samples(self):
        samples = iter([
            "cpu 100 10 40 400 20 0 0 0\n",
            "cpu 120 10 50 420 20 0 0 0\n",
        ])

        with patch("builtins.open", side_effect=lambda *_args, **_kwargs: io.StringIO(next(samples))):
            self.assertEqual(self.stats._read_cpu(1.0), 0.0)
            self.assertEqual(self.stats._read_cpu(2.0), 60.0)

    def test_core_utilization_is_parsed_per_core(self):
        samples = iter([
            "cpu 100 10 40 400 20 0 0 0\n"
            "cpu0 50 5 20 200 10 0 0 0\n"
            "cpu1 50 5 20 200 10 0 0 0\n",
            "cpu 120 10 50 440 20 0 0 0\n"
            "cpu0 60 5 25 210 10 0 0 0\n"
            "cpu1 60 5 25 230 10 0 0 0\n",
        ])

        with patch("builtins.open", side_effect=lambda *_args, **_kwargs: io.StringIO(next(samples))):
            self.assertEqual(self.stats._read_cores(1.0), [0.0, 0.0])
            self.assertEqual(self.stats._read_cores(2.0), [60.0, 33.3])

    def test_unavailable_disks_remain_optional(self):
        with patch("stats.os.statvfs", side_effect=OSError):
            self.assertIsNone(self.stats._read_disks())

    def test_network_rates_initialize_and_reset_when_default_route_changes(self):
        route = {
            "text": (
                "Iface Destination Gateway Flags RefCnt Use Metric Mask MTU Window IRTT\n"
                "eth0 00000000 0100000A 0003 0 0 5 00000000 0 0 0\n"
                "wlan0 00000000 0100000A 0003 0 0 1 00000000 0 0 0\n"
            ),
        }
        counters = {"eth0": (100, 50), "wlan0": (1000, 500)}

        def fake_open(path, *_args, **_kwargs):
            if path == "/proc/net/route":
                return io.StringIO(route["text"])
            if path == "/proc/net/dev":
                devices = [
                    "Inter-| Receive | Transmit\n",
                    " face |bytes packets errs drop fifo frame compressed multicast|bytes packets errs drop fifo colls carrier compressed\n",
                ]
                for iface, (rx, tx) in counters.items():
                    devices.append(f" {iface}: {rx} 0 0 0 0 0 0 0 {tx} 0 0 0 0 0 0 0\n")
                return io.StringIO("".join(devices))
            raise AssertionError(f"unexpected file: {path}")

        with patch("builtins.open", side_effect=fake_open), patch(
            "stats.time.monotonic", side_effect=[10.0, 11.0, 12.0, 13.0]
        ) as monotonic:
            rates = self.stats._read_net(monotonic())
            self.assertEqual(rates, {"iface": "wlan0", "down": 0, "up": 0})

            counters["wlan0"] = (1300, 800)
            rates = self.stats._read_net(monotonic())
            self.assertEqual(rates["iface"], "wlan0")
            self.assertEqual((rates["down"], rates["up"]), (300.0, 300.0))
            for value in (rates["down"], rates["up"]):
                self.assertIsInstance(value, (int, float))
                self.assertGreaterEqual(value, 0)

            route["text"] = (
                "Iface Destination Gateway Flags RefCnt Use Metric Mask MTU Window IRTT\n"
                "eth0 00000000 0100000A 0003 0 0 0 00000000 0 0 0\n"
                "wlan0 00000000 0100000A 0003 0 0 1 00000000 0 0 0\n"
            )
            rates = self.stats._read_net(monotonic())
            self.assertEqual(rates, {"iface": "eth0", "down": 0, "up": 0})

            counters["eth0"] = (140, 80)
            rates = self.stats._read_net(monotonic())
            self.assertEqual(rates["iface"], "eth0")
            self.assertEqual((rates["down"], rates["up"]), (40.0, 30.0))
            for value in (rates["down"], rates["up"]):
                self.assertIsInstance(value, (int, float))
                self.assertGreaterEqual(value, 0)

    def test_network_interface_name_does_not_match_a_prefix_device(self):
        route_text = (
            "Iface Destination Gateway Flags RefCnt Use Metric Mask MTU Window IRTT\n"
            "eth 00000000 0100000A 0003 0 0 1 00000000 0 0 0\n"
        )
        counters = {"eth0": (100, 50)}

        def fake_open(path, *_args, **_kwargs):
            if path == "/proc/net/route":
                return io.StringIO(route_text)
            if path == "/proc/net/dev":
                rx, tx = counters["eth0"]
                return io.StringIO(
                    "Inter-| Receive | Transmit\n"
                    " face |bytes packets errs drop fifo frame compressed multicast|bytes packets errs drop fifo colls carrier compressed\n"
                    f" eth0: {rx} 0 0 0 0 0 0 0 {tx} 0 0 0 0 0 0 0\n"
                )
            raise AssertionError(f"unexpected file: {path}")

        with patch("builtins.open", side_effect=fake_open), patch(
            "stats.time.monotonic", side_effect=[10.0, 11.0]
        ) as monotonic:
            self.assertEqual(
                self.stats._read_net(monotonic()),
                {"iface": "eth", "down": 0, "up": 0},
            )
            counters["eth0"] = (200, 150)
            self.assertEqual(
                self.stats._read_net(monotonic()),
                {"iface": "eth", "down": 0, "up": 0},
            )

    def test_missing_network_counters_keep_the_last_valid_baseline(self):
        route_text = (
            "Iface Destination Gateway Flags RefCnt Use Metric Mask MTU Window IRTT\n"
            "eth0 00000000 0100000A 0003 0 0 1 00000000 0 0 0\n"
        )
        dev_text = {
            "value": (
                "Inter-| Receive | Transmit\n"
                " face |bytes packets errs drop fifo frame compressed multicast|bytes packets errs drop fifo colls carrier compressed\n"
                " eth0: 100 0 0 0 0 0 0 0 200 0 0 0 0 0 0 0\n"
            )
        }

        def fake_open(path, *_args, **_kwargs):
            if path == "/proc/net/route":
                return io.StringIO(route_text)
            if path == "/proc/net/dev":
                return io.StringIO(dev_text["value"])
            raise AssertionError(f"unexpected file: {path}")

        with patch("builtins.open", side_effect=fake_open), patch(
            "stats.time.monotonic", side_effect=[10.0, 11.0, 12.0, 13.0]
        ) as monotonic:
            self.assertEqual(
                self.stats._read_net(monotonic()),
                {"iface": "eth0", "down": 0, "up": 0},
            )
            dev_text["value"] = (
                "Inter-| Receive | Transmit\n"
                " face |bytes packets errs drop fifo frame compressed multicast|bytes packets errs drop fifo colls carrier compressed\n"
                " eth1: 500 0 0 0 0 0 0 0 600 0 0 0 0 0 0 0\n"
            )
            self.assertEqual(
                self.stats._read_net(monotonic()),
                {"iface": "eth0", "down": 0, "up": 0},
            )
            dev_text["value"] = (
                "Inter-| Receive | Transmit\n"
                " face |bytes packets errs drop fifo frame compressed multicast|bytes packets errs drop fifo colls carrier compressed\n"
                " eth0: 120\n"
            )
            self.assertEqual(
                self.stats._read_net(monotonic()),
                {"iface": "eth0", "down": 0, "up": 0},
            )
            dev_text["value"] = (
                "Inter-| Receive | Transmit\n"
                " face |bytes packets errs drop fifo frame compressed multicast|bytes packets errs drop fifo colls carrier compressed\n"
                " eth0: 160 0 0 0 0 0 0 0 260 0 0 0 0 0 0 0\n"
            )
            rates = self.stats._read_net(monotonic())
            self.assertEqual(rates["iface"], "eth0")
            self.assertEqual((rates["down"], rates["up"]), (20.0, 20.0))


if __name__ == "__main__":
    unittest.main()
