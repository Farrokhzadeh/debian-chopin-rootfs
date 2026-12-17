#!/usr/bin/env python3
"""Offline tests: never use live interfaces or edit the real resolver."""
import importlib.machinery
import importlib.util
import tempfile
import hashlib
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
manager = load("manager", "poco-wifi")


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



class WifiManagementTests(unittest.TestCase):
    CONF = (
        'country=GB\nctrl_interface=DIR=/run/wpa_supplicant\n'
        'network={\n    ssid="home"\n    psk="fake-only-passphrase"\n    priority=10\n}\n'
        'network={\n    ssid=6775657374\n    psk="another-fake-password"\n}\n'
    )

    def test_add_hashes_password_and_preserves_config(self):
        result = manager.add_profile(self.CONF, "test wifi", "testpass123", 5)
        self.assertTrue(result.startswith(self.CONF.rstrip()))
        self.assertNotIn("testpass123", result)
        expected = hashlib.pbkdf2_hmac("sha1", b"testpass123", b"test wifi", 4096, 32).hex()
        self.assertIn("psk=" + expected, result)
        self.assertEqual(manager.blocks(result)[1][-1][2], b"test wifi")

    def test_add_hidden(self):
        self.assertIn("scan_ssid=1", manager.add_profile(self.CONF, "hidden", "testpass123", hidden=True))

    def test_duplicate_and_short_key_refused(self):
        for ssid, password in [("home", "testpass123"), ("new", "short")]:
            with self.assertRaises(ValueError):
                manager.add_profile(self.CONF, ssid, password)

    def test_remove_inactive_preserves_active(self):
        result = manager.remove_profile(self.CONF, "guest", b"home")
        self.assertEqual([p[2] for p in manager.blocks(result)[1]], [b"home"])
        self.assertIn('psk="fake-only-passphrase"', result)

    def test_remove_active_or_unknown_refused(self):
        for active in [b"home", None, b"unknown"]:
            with self.assertRaises(ValueError):
                manager.remove_profile(self.CONF, "home", active)

    def test_priority_preserves_credentials(self):
        result = manager.priority_profile(self.CONF, "home", 30)
        self.assertIn("priority=30", result)
        self.assertNotIn("priority=10", result)
        self.assertIn('psk="fake-only-passphrase"', result)

    def test_unknown_ssid_syntax_refused(self):
        with self.assertRaises(ValueError):
            manager.blocks('network={\nssid=P"unsafe"\n}\n')

    def test_stage_not_live(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            conf = root / "live.conf"
            conf.write_text(self.CONF)
            pending = manager.add_profile(self.CONF, "extra", "testpass123")
            with patch.object(manager, "CONF", conf), patch.object(manager, "STORE", root), \
                 patch.object(manager, "read_private", side_effect=lambda p: p.read_text()):
                manager.save_stage(self.CONF, pending)
                self.assertEqual(conf.read_text(), self.CONF)
                self.assertEqual(manager.staged(), (self.CONF, pending))
                conf.write_text(self.CONF + "# external change\n")
                with self.assertRaises(ValueError):
                    manager.staged()

    def test_trial_arms_rollback_before_activation(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with patch.object(manager, "STORE", root), \
                 patch.object(manager, "staged", return_value=("old", "new")), \
                 patch.object(manager, "connected", return_value=True), \
                 patch.object(manager, "system") as syscmd:
                manager.apply()
                calls = [c.args for c in syscmd.call_args_list]
                self.assertIn("--on-active=180s", calls[0])
                self.assertEqual(calls[1], ("systemctl", "is-active", "--quiet", manager.TIMER))
                self.assertIn("--no-block", calls[2])
                self.assertEqual((root / "previous.conf").read_text(), "old")

    def test_trial_refuses_offline(self):
        with tempfile.TemporaryDirectory() as temp:
            with patch.object(manager, "STORE", Path(temp)), \
                 patch.object(manager, "staged", return_value=("old", "new")), \
                 patch.object(manager, "connected", return_value=False), \
                 patch.object(manager, "system") as syscmd:
                with self.assertRaises(ValueError):
                    manager.apply()
                syscmd.assert_not_called()

    def test_confirm_without_connected_refused(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "trial").write_text("applied\n")
            with patch.object(manager, "STORE", root), \
                 patch.object(manager, "read_private", side_effect=lambda p: p.read_text()), \
                 patch.object(manager, "connected", return_value=False):
                with self.assertRaises(ValueError):
                    manager.confirm()
                self.assertTrue((root / "trial").exists())

    def test_rollback_restores_original(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "trial").write_text("applied\n")
            (root / "previous.conf").write_text("old")
            conf = root / "live.conf"
            conf.write_text("new")
            with patch.object(manager, "STORE", root), patch.object(manager, "CONF", conf), \
                 patch.object(manager, "read_private", side_effect=lambda p: p.read_text()), \
                 patch.object(manager, "cli", return_value="OK"), \
                 patch.object(manager, "connected", return_value=True), \
                 patch.object(manager, "system"):
                manager.rollback()
                self.assertEqual(conf.read_text(), "old")
                self.assertFalse((root / "trial").exists())



    def test_boot_recovery_restores_before_association(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            conf = root / "live.conf"
            conf.write_text("unconfirmed")
            (root / "trial").write_text("applied\n")
            (root / "trial.boot").write_text("old-boot\n")
            (root / "previous.conf").write_text("original")
            from contextlib import nullcontext
            with patch.object(manager, "STORE", root), patch.object(manager, "CONF", conf), \
                 patch.object(manager, "read_private", side_effect=lambda p: p.read_text()), \
                 patch.object(manager, "boot_id", return_value="new-boot"), \
                 patch.object(manager, "locked", side_effect=nullcontext), \
                 patch.object(manager, "cli") as cli:
                manager.boot_recover()
                self.assertEqual(conf.read_text(), "original")
                self.assertFalse((root / "trial").exists())
                cli.assert_not_called()

    def test_same_boot_recovery_does_not_acquire_lock(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "trial").write_text("applied\n")
            (root / "trial.boot").write_text("same-boot\n")
            with patch.object(manager, "STORE", root), \
                 patch.object(manager, "read_private", side_effect=lambda p: p.read_text()), \
                 patch.object(manager, "boot_id", return_value="same-boot"), \
                 patch.object(manager, "locked") as lock:
                manager.boot_recover()
                lock.assert_not_called()
                self.assertTrue((root / "trial").exists())

    def test_no_trial_boot_recovery_is_noop(self):
        with tempfile.TemporaryDirectory() as temp:
            with patch.object(manager, "STORE", Path(temp)), patch.object(manager, "locked") as lock:
                manager.boot_recover()
                lock.assert_not_called()


if __name__ == "__main__":
    unittest.main()
