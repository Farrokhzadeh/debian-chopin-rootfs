#!/usr/bin/env python3
"""Offline tests: never use live interfaces or edit the real resolver."""
import importlib.machinery
import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "overlay/usr/local/sbin"


def load(name, filename):
    loader = importlib.machinery.SourceFileLoader(name, str(BIN / filename))
    spec = importlib.util.spec_from_loader(name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


supervisor = load("supervisor", "poco-wifi-supervise")
hook = load("hook", "poco-wifi-dhcp-hook")


class NetworkTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.env = dict(interface="wlan0", ip="192.0.2.10", subnet="255.255.255.0",
                        router="192.0.2.1", dns="192.0.2.53", domain="example.test")
        self.addCleanup(patch.stopall)
        patch.object(hook, "RUN", self.root).start()
        patch.object(hook, "STATE", self.root / "lease.json").start()
        patch.object(hook, "DNS", self.root / "resolv.conf").start()
        hook.DNS.write_text("nameserver 192.0.2.54\n")
        self.ip = patch.object(hook, "ip").start()

    def test_first_lease(self):
        hook.main("bound", self.env)
        self.assertEqual(hook.read_state()["address"], "192.0.2.10/24")
        self.assertEqual(self.ip.call_count, 2)

    def test_unchanged_renewal(self):
        hook.main("bound", self.env)
        self.ip.reset_mock()
        hook.main("renew", self.env)
        self.ip.assert_not_called()

    def test_changed_address(self):
        hook.main("bound", self.env)
        self.ip.reset_mock()
        hook.main("renew", dict(self.env, ip="192.0.2.20"))
        self.ip.assert_any_call("addr", "del", "192.0.2.10/24", "dev", "wlan0", check=False)
        self.assertFalse(any("flush" in c.args for c in self.ip.call_args_list))

    def test_owned_cleanup_only(self):
        hook.main("bound", self.env)
        self.ip.reset_mock()
        hook.main("deconfig", self.env)
        self.assertEqual(self.ip.call_count, 2)
        self.assertFalse(hook.STATE.exists())

    def test_empty_cleanup(self):
        hook.main("deconfig", self.env)
        self.ip.assert_not_called()

    def test_wrong_interface(self):
        with self.assertRaises(ValueError):
            hook.main("bound", dict(self.env, interface="eth0"))
        self.ip.assert_not_called()

    def test_invalid_ip(self):
        with self.assertRaises(ValueError):
            hook.main("bound", dict(self.env, ip="invalid"))
        self.ip.assert_not_called()

    def test_resolver_symlink(self):
        hook.DNS.unlink()
        dest = self.root / "other-resolver"
        dest.write_text("unchanged")
        hook.DNS.symlink_to(dest)
        hook.main("bound", self.env)
        self.assertEqual(dest.read_text(), "unchanged")

    def test_roaming(self):
        a = dict(wpa_state="COMPLETED", id="1", ssid="test", bssid="first")
        self.assertEqual(supervisor.associated_network(a),
                         supervisor.associated_network(dict(a, bssid="second")))
        self.assertNotEqual(supervisor.associated_network(a),
                            supervisor.associated_network(dict(a, id="2")))

    def test_disconnected(self):
        self.assertIsNone(supervisor.associated_network(dict(wpa_state="SCANNING")))

    def test_existing_supplicant_refused(self):
        with patch.object(supervisor, "RUN", self.root), \
             patch.object(supervisor, "CONF", str(hook.DNS)), \
             patch.object(supervisor, "mode", return_value="rndis"), \
             patch.object(supervisor, "command", return_value=Mock(stdout="PONG\n")), \
             patch.object(supervisor.subprocess, "Popen") as popen, \
             patch.object(supervisor.subprocess, "run") as run:
            self.assertEqual(supervisor.supervise(), 78)
            popen.assert_not_called()
            run.assert_not_called()

    def test_ethernet_mode_refused(self):
        with patch.object(supervisor, "RUN", self.root), \
             patch.object(supervisor, "mode", return_value="ethernet"), \
             patch.object(supervisor.subprocess, "Popen") as popen:
            self.assertEqual(supervisor.supervise(), 0)
            popen.assert_not_called()

    def test_service_policy(self):
        units = ROOT / "overlay/etc/systemd/system"
        self.assertIn("Restart=on-failure", (units / "poco-ethernet-dhcp.service").read_text())
        self.assertIn("RestartPreventExitStatus=78", (units / "poco-wifi.service").read_text())


if __name__ == "__main__":
    unittest.main()
