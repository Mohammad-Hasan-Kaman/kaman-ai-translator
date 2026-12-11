# -*- coding: utf-8 -*-
"""Tests for local_router (3.4.17 «تونل برای لوکال‌هاست»): 9Router
lifecycle, sidecar migration, sync decisions. No real processes, no
network — subprocess is mocked."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import local_router


class TestDiscovery(unittest.TestCase):
    def test_find_node_exe_prefers_path(self):
        with mock.patch.object(local_router.shutil, "which",
                               return_value="/usr/bin/node"), \
                mock.patch.object(os.path, "isfile",
                                  return_value=True):
            self.assertEqual(local_router.find_node_exe(), "/usr/bin/node")

    def test_find_node_exe_missing(self):
        with mock.patch.object(local_router.shutil, "which",
                               return_value=None), \
                mock.patch.object(os.path, "isfile",
                                  return_value=False):
            self.assertIsNone(local_router.find_node_exe())

    def test_find_router_cli_appdata(self):
        cli = os.path.join("X:", "npm", "node_modules", "9router",
                           "cli.js")
        with mock.patch.dict(os.environ, {"APPDATA": "X:"}), \
                mock.patch.object(os.path, "isfile",
                                  return_value=True), \
                mock.patch.object(local_router.subprocess, "run",
                                  side_effect=Exception("no npm")):
            self.assertEqual(local_router.find_router_cli(), cli)


class TestStartRouterEnv(unittest.TestCase):
    def _run_start(self, proxy_url):
        captured = {}

        def fake_popen(args, **kwargs):
            captured["args"] = args
            captured["env"] = kwargs.get("env") or {}
            proc = mock.Mock()
            proc.pid = 4242
            return proc

        with mock.patch.object(local_router, "find_node_exe",
                               return_value="/bin/node"), \
                mock.patch.object(local_router, "find_router_cli",
                                  return_value="/x/9router/cli.js"), \
                mock.patch.object(local_router.subprocess, "Popen",
                                  side_effect=fake_popen), \
                mock.patch.dict(os.environ, {}, clear=True):
            return local_router.start_router(proxy_url), captured

    def test_start_with_proxy_sets_env(self):
        res, captured = self._run_start("http://127.0.0.1:1844")
        self.assertTrue(res["ok"])
        self.assertEqual(res["pid"], 4242)
        env = captured["env"]
        self.assertEqual(env["HTTPS_PROXY"], "http://127.0.0.1:1844")
        self.assertEqual(env["HTTP_PROXY"], "http://127.0.0.1:1844")
        self.assertIn("--use-env-proxy", env["NODE_OPTIONS"])
        self.assertEqual(env["NO_PROXY"], "localhost,127.0.0.1")
        self.assertEqual(captured["args"][-2:], ["-p", "20128"])
        self.assertIn("--skip-update", captured["args"])

    def test_start_direct_strips_proxy(self):
        res, captured = self._run_start(None)
        self.assertTrue(res["ok"])
        env = captured["env"]
        self.assertNotIn("HTTPS_PROXY", env)
        self.assertNotIn("HTTP_PROXY", env)
        self.assertNotIn("NODE_OPTIONS", env)
        self.assertEqual(env["NO_PROXY"], "localhost,127.0.0.1")

    def test_start_missing_router(self):
        with mock.patch.object(local_router, "find_node_exe",
                               return_value=None), \
                mock.patch.object(local_router, "find_router_cli",
                                  return_value=None):
            res = local_router.start_router(None)
        self.assertFalse(res["ok"])
        self.assertEqual(res["error"], "router-missing")


class TestSyncRouter(unittest.TestCase):
    def _sync(self, desired, current, running, force=False):
        with mock.patch.object(local_router, "_port_listening",
                               return_value=running), \
                mock.patch.object(local_router, "router_processes",
                                  return_value=(
                                      [{"pid": 111}] if running else [])), \
                mock.patch.object(local_router, "stop_router",
                                  return_value=True) as stop, \
                mock.patch.object(local_router, "start_router",
                                  return_value={"ok": True,
                                                "pid": 222}) as start:
            res = local_router.sync_router(
                desired, current_proxy=current, force_start=force)
            return res, stop, start

    def test_not_running_no_force_skips(self):
        res, stop, start = self._sync(None, None, running=False)
        self.assertEqual(res["action"], "skipped-not-running")
        self.assertTrue(res["ok"])
        stop.assert_not_called()
        start.assert_not_called()

    def test_not_running_force_starts(self):
        res, stop, start = self._sync("http://127.0.0.1:1844", None,
                                      running=False, force=True)
        self.assertEqual(res["action"], "started")
        start.assert_called_once()

    def test_running_same_proxy_unchanged(self):
        res, stop, start = self._sync("http://127.0.0.1:1844",
                                      "http://127.0.0.1:1844",
                                      running=True)
        self.assertEqual(res["action"], "unchanged")
        stop.assert_not_called()
        start.assert_not_called()

    def test_running_different_relaunches(self):
        res, stop, start = self._sync("http://127.0.0.1:1844", None,
                                      running=True)
        self.assertEqual(res["action"], "relaunched")
        stop.assert_called_once()
        start.assert_called_once()
        args = start.call_args[0]
        self.assertEqual(args[0], "http://127.0.0.1:1844")

    def test_running_stop_fails(self):
        with mock.patch.object(local_router, "_port_listening",
                               return_value=True), \
                mock.patch.object(local_router, "router_processes",
                                  return_value=[{"pid": 111}]), \
                mock.patch.object(local_router, "stop_router",
                                  return_value=False), \
                mock.patch.object(local_router, "start_router") as start:
            res = local_router.sync_router(
                "http://127.0.0.1:1844", current_proxy=None)
        self.assertFalse(res["ok"])
        self.assertEqual(res["action"], "stop-failed")
        start.assert_not_called()


class TestMigrateSidecar(unittest.TestCase):
    def test_no_sidecar_noop(self):
        with mock.patch.object(local_router, "sidecar_aether_pid",
                               return_value=0), \
                mock.patch.object(local_router, "stop_router") as stop:
            res = local_router.migrate_sidecar()
        self.assertTrue(res["ok"])
        self.assertFalse(res["migrated"])
        stop.assert_not_called()

    def test_with_sidecar_cleans_up(self):
        calls = []
        fake_run = mock.Mock()
        with mock.patch.object(local_router.sys, "platform", "win32"), \
                mock.patch.object(local_router, "sidecar_aether_pid",
                                  return_value=15004), \
                mock.patch.object(local_router, "stop_router",
                                  return_value=True), \
                mock.patch.object(local_router, "subprocess") as sub, \
                mock.patch.object(local_router, "_port_listening",
                                  return_value=False):
            sub.run = fake_run
            res = local_router.migrate_sidecar()
        self.assertTrue(res["ok"])
        self.assertTrue(res["migrated"])
        self.assertEqual(res["sidecar_pid"], 15004)
        # schtasks delete + taskkill /T روی اتر sidecar
        kinds = [c.args[0][:2] for c in fake_run.call_args_list]
        self.assertIn(["schtasks", "/delete"], kinds)
        self.assertIn(["taskkill", "/F"], kinds)


class TestUpstreamConnections(unittest.TestCase):
    NETSTAT = (
        "  TCP    127.0.0.1:50001    127.0.0.1:1844   ESTABLISHED  12512\n"
        "  TCP    127.0.0.1:50002    127.0.0.1:1844   ESTABLISHED  12512\n"
        "  TCP    192.168.1.5:50003  93.184.216.34:443  ESTABLISHED  12512\n"
        "  TCP    127.0.0.1:50004    127.0.0.1:1844   ESTABLISHED  99999\n"
        "  TCP    127.0.0.1:20128    0.0.0.0:0        LISTENING    12512\n"
    )

    def test_counts(self):
        fake = mock.Mock()
        fake.stdout = self.NETSTAT
        with mock.patch.object(local_router.sys, "platform", "win32"), \
                mock.patch.object(local_router.subprocess, "run",
                                  return_value=fake):
            tunneled, direct = local_router.upstream_connections(
                12512, 1844)
        self.assertEqual(tunneled, 2)
        self.assertEqual(direct, 1)


if __name__ == "__main__":
    unittest.main()
