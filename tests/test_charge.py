#!/usr/bin/python3
"""Unit tests for charge.py — standard library unittest, no pytest needed."""

import os
import sys
import unittest
from collections import deque
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import charge  # noqa: E402


def raw(**overrides):
    """A realistic AppleSmartBattery dictionary with optional overrides."""
    base = {
        "Voltage": 11209,
        "Amperage": -975,
        "CurrentCapacity": 42,
        "MaxCapacity": 100,
        "AppleRawCurrentCapacity": 2808,
        "AppleRawMaxCapacity": 6799,
        "NominalChargeCapacity": 7053,
        "DesignCapacity": 8694,
        "ExternalConnected": False,
        "IsCharging": False,
        "FullyCharged": False,
        "Temperature": 3084,
        "CycleCount": 714,
        "AdapterDetails": {},
        "ChargerData": {},
        "PowerTelemetryData": {},
        "TimeRemaining": 31,
    }
    base.update(overrides)
    return base


class SnapshotTests(unittest.TestCase):
    def test_discharging(self):
        snap = charge.read_snapshot(raw())
        self.assertFalse(snap["charging"])
        self.assertFalse(snap["plugged"])
        self.assertAlmostEqual(snap["voltage_v"], 11.209, places=3)
        self.assertAlmostEqual(snap["current_a"], -0.975, places=3)
        self.assertAlmostEqual(snap["power_w"], -10.928775, places=3)
        self.assertEqual(snap["pct"], 42.0)
        self.assertEqual(snap["remain_mah"], 2808.0)
        self.assertEqual(snap["full_mah"], 6799.0)
        self.assertAlmostEqual(snap["temp_c"], 35.25, places=2)
        self.assertAlmostEqual(snap["health"], 81.13, places=1)

    def test_charging_and_adapter(self):
        snap = charge.read_snapshot(raw(
            Amperage=5100,
            Voltage=12000,
            IsCharging=True,
            ExternalConnected=True,
            AdapterDetails={
                "Watts": 78,
                "AdapterVoltage": 20000,
                "Current": 3920,
            },
            PowerTelemetryData={"SystemPowerIn": 71400},
        ))
        self.assertTrue(snap["charging"])
        self.assertTrue(snap["plugged"])
        self.assertGreater(snap["power_w"], 60.0)
        self.assertAlmostEqual(snap["input_w"], 71.4, places=2)
        self.assertEqual(snap["adapter_w"], 78)
        self.assertAlmostEqual(snap["adapter_v"], 20.0, places=2)

    def test_charging_reversed_sign_is_normalised(self):
        snap = charge.read_snapshot(raw(
            Amperage=-5000, IsCharging=True, ExternalConnected=True))
        self.assertGreater(snap["power_w"], 0.0)
        self.assertGreater(snap["current_a"], 0.0)

    def test_legacy_mah_capacity_mode(self):
        snap = charge.read_snapshot(raw(MaxCapacity=5000, CurrentCapacity=2500))
        self.assertAlmostEqual(snap["pct"], 50.0, places=2)

    def test_fully_charged_flag(self):
        snap = charge.read_snapshot(raw(
            FullyCharged=True, IsCharging=False, ExternalConnected=True))
        self.assertTrue(snap["full"])


class FormatTests(unittest.TestCase):
    def setUp(self):
        charge.Style.enabled = False

    def tearDown(self):
        charge.Style.enabled = True

    def test_bar_keeps_exact_width(self):
        for fraction in (0.0, 0.5, 1.0, 2.0, -1.0):
            self.assertEqual(charge.vlen(charge.bar(fraction, 10)), 10)

    def test_sparkline_keeps_exact_width(self):
        points = deque((i, float(i)) for i in range(20))
        self.assertEqual(charge.vlen(charge.sparkline(points, 30)), 30)
        self.assertEqual(charge.vlen(charge.sparkline(deque(), 15)), 15)

    def test_human_duration(self):
        self.assertEqual(charge.human_duration(None), "—")
        self.assertEqual(charge.human_duration(0.4), "<1 min")
        self.assertEqual(charge.human_duration(23), "23 min")
        self.assertEqual(charge.human_duration(101), "1 h 41 min")

    def test_fit_pads_and_truncates(self):
        self.assertEqual(charge.vlen(charge.fit("abc", 6)), 6)
        self.assertEqual(charge.vlen(charge.fit("abcdefgh", 4)), 4)


class RenderTests(unittest.TestCase):
    def setUp(self):
        charge.Style.enabled = False
        self._old_columns = os.environ.get("COLUMNS")
        os.environ["COLUMNS"] = "100"          # deterministic layout
        self.snap = charge.read_snapshot(raw(
            IsCharging=True, ExternalConnected=True,
            Amperage=5000, Voltage=12000))
        self.args = SimpleNamespace(target=80, window=60)

    def tearDown(self):
        charge.Style.enabled = True
        if self._old_columns is None:
            os.environ.pop("COLUMNS", None)
        else:
            os.environ["COLUMNS"] = self._old_columns

    def test_render_contains_all_cards(self):
        hist = deque((i, 60.0) for i in range(3))
        frame = charge.render(self.snap, hist, 0.5, self.args, 1.0)
        for title in ("BATTERY POWER", "CHARGE", "ELECTRICAL", "BATTERY",
                      "POWER · LAST 60S"):
            self.assertIn(title, frame)
        self.assertIn("CHARGING", frame)

    def test_render_discharging(self):
        self.snap.update(charging=False, plugged=False, full=False,
                         power_w=-12.0, current_a=-1.0, time_to_full=None)
        frame = charge.render(self.snap, deque([(0, -12.0)]), 0.0,
                              self.args, 1.0)
        self.assertIn("DISCHARGING", frame)

    def test_render_full(self):
        self.snap.update(full=True, charging=False, pct=100.0)
        frame = charge.render(self.snap, deque([(0, 0.1)]), 0.0,
                              self.args, 1.0)
        self.assertIn("fully charged", frame)

    def test_render_narrow_single_column(self):
        os.environ["COLUMNS"] = "56"
        frame = charge.render(self.snap, deque([(0, 60.0)]), 0.0,
                              self.args, 1.0)
        self.assertIn("BATTERY POWER", frame)
        self.assertIn("ELECTRICAL", frame)


if __name__ == "__main__":
    unittest.main()
