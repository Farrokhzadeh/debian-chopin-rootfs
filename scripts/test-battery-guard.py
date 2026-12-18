#!/usr/bin/env python3
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

root = Path(__file__).resolve().parent
source = root / "poco-battery-guard.py"
if not source.exists():
    source = root.parent / "overlay/usr/local/libexec/poco-battery-guard.py"
spec = importlib.util.spec_from_file_location("guard", source)
g = importlib.util.module_from_spec(spec)
spec.loader.exec_module(g)


def snapshot(**kw):
    s = dict(capacity=62, temp=320, health="Good", external=True, suspend=0,
             cmd="0 0", path=1, timer=1, online=1, current=0)
    s.update(kw)
    return s


class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.p = g.Policy(dict(g.DEFAULTS))

    def mode(self, **kw):
        return self.p.decide(snapshot(**kw), True)[0]

    def test_hysteresis(self):
        self.assertEqual(self.mode(capacity=59), "charge")
        self.assertEqual(self.mode(capacity=64), "charge")
        self.assertEqual(self.mode(capacity=65), "hold")
        self.assertEqual(self.mode(capacity=61, cmd="0 1"), "hold")
        self.assertEqual(self.mode(capacity=60, cmd="0 1"), "charge")

    def test_startup_hardware(self):
        self.assertEqual(self.mode(capacity=62, suspend=1, path=0), "hold")

    def test_hot_cold_and_unknown(self):
        self.assertEqual(self.mode(capacity=50, temp=400), "hold")
        self.assertEqual(self.mode(capacity=50, temp=380, cmd="0 1"), "hold")
        self.assertEqual(self.mode(capacity=50, temp=370, cmd="0 1"), "charge")
        self.assertEqual(self.mode(capacity=50, temp=90), "hold")
        self.assertEqual(self.mode(capacity=50, temp=110, cmd="0 1"), "hold")
        self.assertEqual(self.mode(capacity=50, temp=120, cmd="0 1"), "charge")
        self.assertEqual(self.mode(capacity=None), "hold")
        self.assertEqual(self.mode(temp=None, suspend=1), "fault")
        self.assertEqual(self.mode(health="Overheat", suspend=1), "fault")
        self.assertEqual(self.mode(timer=0), "fault")

    def test_fallback(self):
        self.assertEqual(self.p.decide(snapshot(capacity=68, suspend=1), False)[0], "fallback_hold")
        self.assertEqual(self.mode(capacity=31, suspend=1), "fallback_hold")
        self.assertEqual(self.mode(capacity=30, suspend=1), "fallback_charge")
        self.assertEqual(self.mode(capacity=70), "fallback_hold")
        self.assertEqual(self.mode(capacity=20, temp=450), "fault")

    def test_bad_current(self):
        self.assertEqual(self.mode(capacity=65), "hold")
        for _ in range(2):
            self.assertEqual(self.mode(capacity=65, cmd="0 1", current=150000), "hold")
        self.assertEqual(self.mode(capacity=65, cmd="0 1", current=150000), "hold")
        self.assertEqual(self.mode(capacity=64, current=150000), "hold")
        self.assertEqual(self.mode(capacity=64, current=150000), "hold")
        self.assertEqual(self.mode(capacity=64, current=150000), "recover")

    def test_outage(self):
        for _ in range(2):
            self.assertEqual(self.p.decide(snapshot(external=False, capacity=5), True), ("outage", False))
        self.assertEqual(self.p.decide(snapshot(external=False, capacity=5), True), ("outage", True))
        self.assertEqual(self.p.decide(snapshot(external=None, capacity=5), True), ("fault", False))
        self.assertEqual(self.p.decide(snapshot(external=False, capacity=None), True), ("outage", False))
        self.assertEqual(self.p.decide(snapshot(external=True, capacity=5), True), ("recover", False))

    def test_connected_but_unpowered(self):
        for i in range(3):
            mode, shutdown = self.p.decide(snapshot(capacity=5, current=125000,
                                                     online=0, ac_online=1), True)
            self.assertEqual(mode, "recover")
            self.assertEqual(shutdown, i == 2)
        self.assertEqual(self.p.decide(snapshot(capacity=5, current=-300000,
                                                 online=0, ac_online=1), True), ("charge", False))

    def test_reconnect_and_recovery_cap(self):
        self.assertEqual(self.mode(capacity=67, cmd="0 1", current=0), "hold")
        self.assertEqual(self.mode(capacity=67, external=False, current=125000), "outage")
        self.assertEqual(self.mode(capacity=67, online=0, current=125000), "hold")
        self.assertEqual(self.mode(capacity=67, online=0, current=125000), "hold")
        self.assertEqual(self.mode(capacity=70, online=0, current=125000), "hold")
        self.assertEqual(self.mode(capacity=69, online=0, current=125000), "hold")
        self.assertEqual(self.mode(capacity=69, current=-200000), "hold")

    def test_startup_suspended_at_ceiling(self):
        self.assertEqual(self.mode(capacity=65, cmd="0 1", suspend=1, online=0), "hold")

    def test_hot_direct_charging_uses_fault(self):
        self.assertEqual(self.mode(capacity=65, temp=400, path=0, pump_active=True), "fault")

    def test_direct_charge_handover(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            for name in ("battery", "proc", "main", "bq2597x-master", "bq2597x-slave"):
                (p / name).mkdir()
            (p / "battery/input_suspend").write_text("0\n")
            (p / "proc/current_cmd").write_text("0 0\n")
            (p / "proc/en_power_path").write_text("0\n")
            (p / "main/cool_mode").write_text("0\n")
            (p / "battery/fast_charge_current").write_text("0\n")
            (p / "bq2597x-master/charging_enabled").write_text("1\n")
            (p / "bq2597x-slave/charging_enabled").write_text("0\n")
            hw = g.Hardware(p, p / "proc")
            original_put = hw.put
            writes = []
            def put(path, value, force=False):
                writes.append((path.name, value))
                original_put(path, value, force)
                if path.name == "input_suspend" and value == "1":
                    (p / "bq2597x-master/charging_enabled").write_text("0\n")
                if path.name == "input_suspend" and value == "0":
                    (p / "proc/en_power_path").write_text("1\n")
            with patch.object(hw, "put", side_effect=put), patch.object(hw, "snapshot", return_value=snapshot()), patch.object(g, "config", return_value=dict(g.DEFAULTS)):
                hw.apply("hold")
            self.assertIn(("input_suspend", "1"), writes)
            self.assertIn(("input_suspend", "0"), writes)
            self.assertEqual(writes[-1], ("current_cmd", "0 1"))
            self.assertEqual(hw.pump_active(), False)

    def test_charge_leak_falls_back(self):
        self.assertEqual(self.mode(capacity=65), "hold")
        for _ in range(2):
            self.assertEqual(self.mode(capacity=65, current=-108000, main_battery_current_ua=125000), "hold")
        self.assertEqual(self.mode(capacity=65, current=-108000, main_battery_current_ua=125000), "fallback_hold")

    def test_verified_hold_requires_zero_vote_and_no_charging(self):
        s = snapshot(cmd="0 1", cool_mode=1, effective_fcc=0, pump_active=False,
                     main_battery_current_ua=0, input_current_ua=70000)
        self.assertTrue(g.hold_verified(s, g.DEFAULTS))
        for change in (dict(cool_mode=0), dict(effective_fcc=1000000),
                       dict(pump_active=True), dict(main_battery_current_ua=125000),
                       dict(input_current_ua=0), dict(suspend=1), dict(current=21000)):
            self.assertFalse(g.hold_verified(dict(s, **change), g.DEFAULTS))

    def test_low_battery_warns_when_connected_and_draining(self):
        self.assertTrue(g.low_battery_unpowered(snapshot(capacity=20, current=21000), g.DEFAULTS))
        self.assertTrue(g.low_battery_unpowered(snapshot(capacity=20, external=False), g.DEFAULTS))
        self.assertFalse(g.low_battery_unpowered(snapshot(capacity=20, current=0), g.DEFAULTS))
        self.assertFalse(g.low_battery_unpowered(snapshot(capacity=21, current=21000), g.DEFAULTS))

    def test_config_and_malformed(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "conf"
            p.write_text("[battery]\nlow=70\n")
            with self.assertRaises(ValueError):
                g.config(p)
        self.assertIsNone(g.number("bad", 0, 100))
        self.assertIsNone(g.number("101", 0, 100))

    def test_hardware_writes_and_failure(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            (p / "battery").mkdir()
            (p / "proc").mkdir()
            (p / "main").mkdir()
            (p / "main/cool_mode").write_text("0\n")
            (p / "battery/fast_charge_current").write_text("0\n")
            (p / "battery/input_suspend").write_text("0\n")
            (p / "proc/current_cmd").write_text("0 0\n")
            (p / "proc/en_power_path").write_text("1\n")
            hw = g.Hardware(p, p / "proc")
            hw.apply("hold")
            self.assertEqual(g.read(p / "proc/current_cmd"), "0 1")
            hw.apply("charge")
            self.assertEqual(g.read(p / "proc/current_cmd"), "0 0")
            (p / "proc/en_power_path").write_text("0\n")
            with patch.object(hw, "wait_for", side_effect=OSError("handover timeout")):
                with self.assertRaises(OSError):
                    hw.apply("hold")
            hw.apply("fault")
            self.assertEqual(g.read(p / "battery/input_suspend"), "1")
            hw.apply("outage")
            self.assertEqual(g.read(p / "battery/input_suspend"), "1")

if __name__ == "__main__":
    unittest.main()
