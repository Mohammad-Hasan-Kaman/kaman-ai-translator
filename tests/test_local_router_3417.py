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
                mock.patch.object(local_router, "stop_router") as stop, \
                mock.patch.object(local_router, "_task_exists",
                                  return_value=False):
            res = local_router.migrate_sidecar()
        self.assertTrue(res["ok"])
        self.assertFalse(res["migrated"])
        stop.assert_not_called()

    def test_with_sidecar_cleans_up(self):
        # 3.4.18: تسک وجود دارد؛ مهاجرت آن را با schtasks مستقیم
        # حذف می‌کند (پس از /delete، /query دیگر تسک را نمی‌بیند).
        state = {"task": True}
        calls = []

        def fake_run(argv, **kwargs):
            calls.append(argv)
            res = mock.Mock()
            if argv[:2] == ["schtasks", "/query"]:
                res.returncode = 0 if state["task"] else 1
            elif argv[:2] == ["schtasks", "/delete"]:
                state["task"] = False
                res.returncode = 0
            else:
                res.returncode = 0
            return res

        with mock.patch.object(local_router.sys, "platform", "win32"), \
                mock.patch.object(local_router, "sidecar_aether_pid",
                                  return_value=15004), \
                mock.patch.object(local_router, "stop_router",
                                  return_value=True), \
                mock.patch.object(local_router.subprocess, "run",
                                  side_effect=fake_run), \
                mock.patch.object(local_router, "_port_listening",
                                  return_value=False):
            res = local_router.migrate_sidecar()
        self.assertTrue(res["ok"])
        self.assertTrue(res["migrated"])
        self.assertEqual(res["sidecar_pid"], 15004)
        self.assertTrue(res["task_existed"])
        self.assertTrue(res["task_deleted"])
        self.assertEqual(res["task_delete_method"], "direct")
        # schtasks delete + taskkill /T روی اتر sidecar
        kinds = [c[:2] for c in calls]
        self.assertIn(["schtasks", "/delete"], kinds)
        self.assertIn(["taskkill", "/F"], kinds)

    def test_leftover_task_deleted_without_live_sidecar(self):
        # 3.4.18: اتر sidecar زنده نیست ولی تسکش مانده (تریگر
        # 23:59) — مهاجرت تسک را هم حذف می‌کند.
        state = {"task": True}

        def fake_run(argv, **kwargs):
            res = mock.Mock()
            if argv[:2] == ["schtasks", "/query"]:
                res.returncode = 0 if state["task"] else 1
            elif argv[:2] == ["schtasks", "/delete"]:
                state["task"] = False
                res.returncode = 0
            else:
                res.returncode = 0
            return res

        with mock.patch.object(local_router.sys, "platform", "win32"), \
                mock.patch.object(local_router, "sidecar_aether_pid",
                                  return_value=0), \
                mock.patch.object(local_router, "stop_router"), \
                mock.patch.object(local_router.subprocess, "run",
                                  side_effect=fake_run), \
                mock.patch.object(local_router, "_port_listening",
                                  return_value=False):
            res = local_router.migrate_sidecar()
        self.assertTrue(res["ok"])
        self.assertTrue(res["migrated"])
        self.assertTrue(res["task_deleted"])
        self.assertEqual(res["task_delete_method"], "direct")

    def test_failed_task_delete_reported_not_ok(self):
        # 3.4.18: اگر هیچ روش حذف جواب ندهد و خنثی‌سازی هم ممکن
        # نباشد (لانچرها هستند و تغییر نام نمی‌خورند)، ok باید
        # False باشد — نه بی‌صدا True.
        def fake_run(argv, **kwargs):
            res = mock.Mock()
            res.returncode = 1 if argv[0] == "schtasks" else 0
            if argv[:2] == ["schtasks", "/query"]:
                res.returncode = 0  # تسک همیشه هست
            return res

        clock = {"t": 0.0}

        def fake_mono():
            clock["t"] += 10.0
            return clock["t"]

        with mock.patch.object(local_router.sys, "platform", "win32"), \
                mock.patch.object(local_router, "sidecar_aether_pid",
                                  return_value=0), \
                mock.patch.object(local_router, "stop_router"), \
                mock.patch.object(local_router.subprocess, "run",
                                  side_effect=fake_run), \
                mock.patch.object(local_router, "_port_listening",
                                  return_value=False), \
                mock.patch.object(local_router.time, "sleep"), \
                mock.patch.object(local_router.time, "monotonic",
                                  side_effect=fake_mono), \
                mock.patch.object(os.path, "isfile",
                                  return_value=True), \
                mock.patch.object(local_router.os, "replace",
                                  side_effect=OSError("denied")):
            res = local_router.migrate_sidecar()
        self.assertFalse(res["ok"])
        self.assertFalse(res["task_deleted"])
        self.assertFalse(res["task_neutralized"])
        self.assertIsNone(res["task_delete_method"])

    def test_delete_fails_neutralizes_launchers(self):
        # 3.4.18 (پروب زنده): هیچ روش حذفی از سشن ۱ جواب نمی‌دهد؛
        # مهاجرت لانچرها را به ‎.disabled تغییر نام می‌دهد تا تسک
        # در 23:59 چیزی برای اجرا نداشته باشد.
        renamed = []

        def fake_replace(src, dst):
            renamed.append((src, dst))

        with mock.patch.object(local_router.sys, "platform", "win32"), \
                mock.patch.object(local_router, "sidecar_aether_pid",
                                  return_value=0), \
                mock.patch.object(local_router, "_task_exists",
                                  return_value=True), \
                mock.patch.object(local_router, "_delete_task",
                                  return_value=(False, None)), \
                mock.patch.object(local_router, "stop_router"), \
                mock.patch.object(local_router, "_port_listening",
                                  return_value=False), \
                mock.patch.object(os.path, "isfile",
                                  return_value=True), \
                mock.patch.object(local_router.os, "replace",
                                  side_effect=fake_replace):
            res = local_router.migrate_sidecar()
        self.assertTrue(res["ok"])
        self.assertFalse(res["task_deleted"])
        self.assertTrue(res["task_neutralized"])
        self.assertEqual(len(res["neutralized_files"]), 2)
        self.assertEqual(len(renamed), 2)
        self.assertTrue(all(dst.endswith(".disabled")
                            for _, dst in renamed))

    def test_delete_succeeds_no_neutralize(self):
        with mock.patch.object(local_router.sys, "platform", "win32"), \
                mock.patch.object(local_router, "sidecar_aether_pid",
                                  return_value=0), \
                mock.patch.object(local_router, "_task_exists",
                                  return_value=True), \
                mock.patch.object(local_router, "_delete_task",
                                  return_value=(True, "direct")), \
                mock.patch.object(local_router, "stop_router"), \
                mock.patch.object(local_router, "_port_listening",
                                  return_value=False), \
                mock.patch.object(os.path, "isfile",
                                  return_value=True), \
                mock.patch.object(local_router.os, "replace") as repl:
            res = local_router.migrate_sidecar()
        self.assertTrue(res["ok"])
        self.assertTrue(res["task_deleted"])
        self.assertFalse(res["task_neutralized"])
        repl.assert_not_called()

    def test_action_already_missing_is_neutralized(self):
        # لانچرها از قبل نیستند: تسک چیزی برای اجرا ندارد.
        with mock.patch.object(local_router.sys, "platform", "win32"), \
                mock.patch.object(local_router, "sidecar_aether_pid",
                                  return_value=0), \
                mock.patch.object(local_router, "_task_exists",
                                  return_value=True), \
                mock.patch.object(local_router, "_delete_task",
                                  return_value=(False, None)), \
                mock.patch.object(local_router, "stop_router"), \
                mock.patch.object(local_router, "_port_listening",
                                  return_value=False), \
                mock.patch.object(os.path, "isfile",
                                  return_value=False):
            res = local_router.migrate_sidecar()
        self.assertTrue(res["ok"])
        self.assertTrue(res["task_neutralized"])
        self.assertEqual(res["neutralized_files"], [])


class TestDeleteTask(unittest.TestCase):
    """3.4.18: سه روش حذف تسک به ترتیب — direct، powershell،
    helper-task (3.4.17: direct از سشن ۱ Access denied خورد و تسک
    9router-tunnel ماند)."""

    def _fake(self, task_present=True, direct_rc=0, ps_rc=0,
              helper_flips=True, elevated_flips=False):
        state = {"task": task_present, "elevated": False}
        calls = []

        def fake_run(argv, **kwargs):
            calls.append(argv)
            res = mock.Mock()
            if argv[:2] == ["schtasks", "/query"]:
                res.returncode = 0 if state["task"] else 1
            elif argv[:2] == ["schtasks", "/delete"]:
                if argv[3] == "kaman-del-sidecar":
                    res.returncode = 0
                else:
                    res.returncode = direct_rc
                    if direct_rc == 0:
                        state["task"] = False
            elif argv[0] == "powershell":
                res.returncode = ps_rc
                if ps_rc == 0:
                    state["task"] = False
            elif argv[:2] == ["schtasks", "/create"]:
                state["elevated"] = "HIGHEST" in argv
                res.returncode = 0
            elif argv[:2] == ["schtasks", "/run"]:
                if state["elevated"] and elevated_flips:
                    state["task"] = False
                elif not state["elevated"] and helper_flips:
                    state["task"] = False
                res.returncode = 0
            else:
                res.returncode = 0
            return res

        return fake_run, calls

    def _delete(self, fake_run):
        # ساعتِ ساختگی: حلقهٔ ۳۰ ثانیه‌ای انتظارِ تسک کمکی در تست
        # چند میلی‌ثانیه طول می‌کشد (هر فراخوانی ۱۰ ثانیه جلو می‌رود).
        clock = {"t": 0.0}

        def fake_mono():
            clock["t"] += 10.0
            return clock["t"]

        with mock.patch.object(local_router.sys, "platform", "win32"), \
                mock.patch.object(local_router.subprocess, "run",
                                  side_effect=fake_run), \
                mock.patch.object(local_router.time, "sleep"), \
                mock.patch.object(local_router.time, "monotonic",
                                  side_effect=fake_mono):
            return local_router._delete_task("9router-tunnel")

    def test_absent_task_is_ok(self):
        fake_run, _ = self._fake(task_present=False)
        deleted, method = self._delete(fake_run)
        self.assertTrue(deleted)
        self.assertEqual(method, "absent")

    def test_direct_delete(self):
        fake_run, _ = self._fake()
        deleted, method = self._delete(fake_run)
        self.assertTrue(deleted)
        self.assertEqual(method, "direct")

    def test_access_denied_falls_back_to_powershell(self):
        fake_run, calls = self._fake(direct_rc=1, ps_rc=0)
        deleted, method = self._delete(fake_run)
        self.assertTrue(deleted)
        self.assertEqual(method, "powershell")
        self.assertTrue(any(c[0] == "powershell" for c in calls))

    def test_helper_task_when_both_fail(self):
        fake_run, calls = self._fake(direct_rc=1, ps_rc=1)
        deleted, method = self._delete(fake_run)
        self.assertTrue(deleted)
        self.assertEqual(method, "helper-task")
        # تسک کمکی با توکن تعاملی ساخته و بعد پاک می‌شود.
        created = [c for c in calls
                   if c[:2] == ["schtasks", "/create"]]
        self.assertEqual(len(created), 1)
        self.assertIn("/it", created[0])
        self.assertIn("kaman-del-sidecar", created[0])
        helper_deleted = [c for c in calls
                          if c[:2] == ["schtasks", "/delete"]
                          and "kaman-del-sidecar" in c]
        self.assertEqual(len(helper_deleted), 1)

    def test_elevated_helper_when_interactive_fails(self):
        # 3.4.18 (پروب زنده): حتی تسک کمکیِ تعاملی هم Access denied
        # خورد؛ فقط /rl HIGHEST حذف کرد (deltest3418b، DEL-EXIT 0).
        fake_run, calls = self._fake(direct_rc=1, ps_rc=1,
                                     helper_flips=False,
                                     elevated_flips=True)
        deleted, method = self._delete(fake_run)
        self.assertTrue(deleted)
        self.assertEqual(method, "elevated-helper")
        created = [c for c in calls
                   if c[:2] == ["schtasks", "/create"]]
        self.assertEqual(len(created), 2)
        self.assertIn("/rl", created[1])
        self.assertIn("HIGHEST", created[1])

    def test_all_methods_fail(self):
        fake_run, _ = self._fake(direct_rc=1, ps_rc=1,
                                 helper_flips=False,
                                 elevated_flips=False)
        deleted, method = self._delete(fake_run)
        self.assertFalse(deleted)
        self.assertIsNone(method)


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
