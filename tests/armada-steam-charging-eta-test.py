#!/usr/bin/env python3
import importlib.machinery
import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
loader = importlib.machinery.SourceFileLoader(
    "charging_eta", str(ROOT / "system_files/usr/libexec/armada/armada-steam-charging-eta"))
eta = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
loader.exec_module(eta)


class ChargingEtaTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.dir = Path(work.name)
        self.threshold = self.dir / "charge_control_end_threshold"
        self.enterContext(patch.object(eta, "END_THRESHOLD", self.threshold))

    def test_eta_counts_to_the_charge_limit(self):
        self.threshold.write_text("80\n")
        self.assertEqual(eta.until_full(3600, 60.0), 1800)
        self.assertEqual(eta.until_full(3600, 80.0), -1)
        self.assertEqual(eta.until_full(3600, 85.0), -1)

    def test_no_limit_or_unreadable_threshold_keeps_upower_value(self):
        self.assertEqual(eta.until_full(3600, 60.0), 3600)
        self.threshold.write_text("100\n")
        self.assertEqual(eta.until_full(3600, 60.0), 3600)
        self.threshold.write_text("junk\n")
        self.assertEqual(eta.until_full(3600, 60.0), 3600)
        self.assertEqual(eta.until_full(0, 60.0), -1)

    def test_publish_writes_the_limited_eta(self):
        self.threshold.write_text("80\n")
        values = {"State": "1", "OnBattery": "false", "Percentage": "60", "TimeToFull": "3600", "TimeToEmpty": "0"}
        with patch.object(eta, "ROOT", self.dir), patch.object(eta, "upower", lambda name, root=False: values[name]):
            eta.publish()
        self.assertEqual((self.dir / "secs_until_battery_full").read_text(), "1800\n")
        self.assertEqual((self.dir / "battery_status").read_text(), "Charging\n")


if __name__ == "__main__":
    unittest.main()
