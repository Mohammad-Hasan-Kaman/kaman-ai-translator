# -*- coding: utf-8 -*-
"""3.5.8: Access-denied identity files must not hang the ladder.

Live evidence 2026-12-13: identity files left admin-owned by an
elevated Aether run (restrictive OWNER RIGHTS/SYSTEM/Administrators
ACL) made every MASQUE attempt die instantly with "Access is denied
(os error 5)" for the unelevated app, while WireGuard/Psiphon-only
ran. The ladder burned ~8.5 minutes per cycle, the pill stayed on
"checking" and connection test never finished.

Offline: run_attempt / detect_ip stubbed; no real Aether, no network.
"""
import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import tunnel


class _Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="kaman_v358_")
        self.logs = []
        self.mgr = tunnel.TunnelManager(
            vendor_dir=os.path.join(self.tmp, "vendor"),
            data_dir=self.tmp, on_log=self.logs.append)
        self.mgr.detect_ip = lambda: {"ip": "1.2.3.4", "country": "IR"}
        self.mgr._system_vpn_active = lambda: False
        self.calls = []

    def tearDown(self):
        self.mgr.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _ensure(self, **kw):
        with mock.patch.object(
                tunnel.TunnelManager, "find_binary",
                return_value=os.path.join(self.tmp, "aether.exe")):
            return self.mgr.ensure(mode="auto", provider="gemini", **kw)


class TestFailFastLocalError(_Case):
    def test_two_access_denied_deaths_stop_ladder(self):
        def fake_run(attempt, timeout_s, sni, targets):
            self.calls.append(attempt["id"])
            return {"ok": False, "error": "process exited",
                    "detail": "Error: io: Access is denied. (os error 5)"}
        self.mgr.run_attempt = fake_run
        t0 = time.monotonic()
        route = self._ensure()
        elapsed = time.monotonic() - t0
        # gool-gb + first MASQUE SNI, then stop: no WG/Psiphon slots.
        self.assertEqual(self.calls, ["gool-gb", "masque-h2"])
        self.assertEqual(route["state"], "error")
        self.assertEqual(self.mgr.last_error, "tunnel-access-denied")
        self.assertLess(elapsed, 10)

    def test_other_failures_do_not_fail_fast(self):
        def fake_run(attempt, timeout_s, sni, targets):
            self.calls.append(attempt["id"])
            if attempt["id"] == "wg":
                self.mgr.using_tunnel = True
                self.mgr.http_port = 1835
                self.mgr.protocol_label = attempt["label"]
                return {"ok": True}
            return {"ok": False, "error": "geo-blocked"}
        self.mgr.run_attempt = fake_run
        route = self._ensure()
        self.assertTrue(route["using_tunnel"])
        self.assertIn("wg", self.calls)


class TestIdentityRepair(_Case):
    def test_inaccessible_identity_moved_aside(self):
        folder = self.mgr.data_dir()
        path = os.path.join(folder, "aether-masque.toml")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("identity")
        real_open = open

        def denying_open(file, mode="r", *a, **kw):
            if os.path.abspath(str(file)) == os.path.abspath(path):
                raise PermissionError(13, "Access is denied")
            return real_open(file, mode, *a, **kw)

        with mock.patch("builtins.open", denying_open):
            stuck = self.mgr._repair_identity_access()
        self.assertEqual(stuck, [])
        self.assertFalse(os.path.exists(path))
        asides = [n for n in os.listdir(folder)
                  if n.startswith("aether-masque.toml.inaccessible-")]
        self.assertEqual(len(asides), 1)

    def test_accessible_identity_untouched(self):
        folder = self.mgr.data_dir()
        path = os.path.join(folder, "aether-masque.toml")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("identity")
        stuck = self.mgr._repair_identity_access()
        self.assertEqual(stuck, [])
        self.assertTrue(os.path.exists(path))


class TestDefaultBudget(_Case):
    def test_ensure_without_budget_is_capped(self):
        seen = []

        def fake_run(attempt, timeout_s, sni, targets):
            seen.append(timeout_s)
            self.mgr.using_tunnel = True
            self.mgr.http_port = 1835
            self.mgr.protocol_label = attempt["label"]
            return {"ok": True}
        self.mgr.run_attempt = fake_run
        # No gool identity in tmp: cold budget applies, still capped.
        route = self._ensure()
        self.assertTrue(route["using_tunnel"])
        self.assertLessEqual(seen[0], tunnel.LADDER_COLD_BUDGET_S)
        self.assertGreater(tunnel.LADDER_BUDGET_S, 0)


class TestLocalServerRefusedFast(unittest.TestCase):
    def test_connection_refused_not_retried(self):
        # 9Router down: connection refused is definitive; the test
        # used to take 46 s (4 retries with backoff).
        import urllib.error
        import kaman_core as core
        engine = core.OpenAICompatEngine(
            "http://localhost:20128/v1", "x", "opeeen")
        calls = []

        def refused(payload, on_delta=None):
            calls.append(1)
            raise urllib.error.URLError(
                ConnectionRefusedError(10061, "refused"))
        engine._post_stream = refused
        t0 = time.monotonic()
        with self.assertRaises(core.TranslationError):
            engine.generate("hi", json_mode=False)
        self.assertEqual(len(calls), 1)
        self.assertLess(time.monotonic() - t0, 5)


if __name__ == "__main__":
    unittest.main()
