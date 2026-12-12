# -*- coding: utf-8 -*-
"""Route ladder 3.5.0: normal route first, then the gool-GB country
exit, then the Psiphon chain (user order 2026-12-12).

Evidence for the middle step (Aether 2.5.0 probe on this network):
gool --nat64 GB warm connect 4.4 s, response 0.72 s, exact GB exit,
Gemini and OpenRouter both reachable; h3 --handshake-via DE was
slower (29.9 s, 6.68 s) and depended on Psiphon coming up.

Offline: run_attempt / detect_ip / direct probe are stubbed; no real
Aether binary and no network.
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


class _LadderCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="kaman_v350_ladder_")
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

    def _ensure(self, mode="auto", provider="gemini", **kw):
        with mock.patch.object(
                tunnel.TunnelManager, "find_binary",
                return_value=os.path.join(self.tmp, "aether.exe")):
            return self.mgr.ensure(mode=mode, provider=provider, **kw)

    def _succeed_on(self, ok_ids):
        def fake_run(attempt, timeout_s, sni, targets):
            self.calls.append((attempt["id"], timeout_s))
            if attempt["id"] in ok_ids:
                self.mgr.using_tunnel = True
                self.mgr.http_port = 1835
                self.mgr.protocol_label = attempt["label"]
                return {"ok": True}
            return {"ok": False, "error": "geo-blocked"}
        self.mgr.run_attempt = fake_run


class TestLadderOrder(_LadderCase):
    def test_country_exit_first_psiphon_last(self):
        ids = [a["id"] for a in self.mgr.attempts()]
        self.assertEqual(ids[0], "gool-gb")
        self.assertLess(ids.index("gool-gb"), ids.index("psiphon"))
        self.assertEqual(ids[-2:], ["psiphon", "psiphon-only"])

    def test_country_exit_args_are_the_proven_recipe(self):
        # Exactly the measured probe recipe: --gool --nat64 GB, no
        # fixed peer and no SNI rotation on this step.
        self.mgr.socks_port = 1832
        self.mgr.http_port = 1833
        args = self.mgr.build_args(tunnel.COUNTRY_EXIT_ATTEMPT,
                                   sni="chatgpt.com")
        self.assertIn("--gool", args)
        self.assertEqual(args[args.index("--nat64") + 1], "GB")
        self.assertNotIn("--peer", args)
        self.assertNotIn("--masque-sni", args)
        self.assertNotIn("--psiphon", args)
        self.assertIn("127.0.0.1:1832", args)
        self.assertIn("127.0.0.1:1833", args)


class TestDirectStatusClassification(unittest.TestCase):
    def test_reachable_statuses_stay_direct(self):
        for status in (200, 204, 301, 401, 404):
            self.assertTrue(tunnel._direct_status_ok(status), status)

    def test_blocked_or_rejected_statuses_climb(self):
        for status in (403, 451, 429, 500, 503, None):
            self.assertFalse(tunnel._direct_status_ok(status), status)


class TestNormalRouteFirst(_LadderCase):
    def test_direct_ok_from_ir_never_spawns_tunnel(self):
        # Per-provider pill: this (custom) provider is reachable on
        # the user's own connection even from a blocked country, so
        # no tunnel comes up at all.
        self.mgr.verify_direct = lambda url, timeout_s=8: True
        self.mgr.run_attempt = mock.Mock(
            side_effect=AssertionError("must not spawn"))
        route = self._ensure(provider="openai",
                             base_url="https://api.example.com/v1")
        self.assertFalse(route["using_tunnel"])
        self.assertEqual(route["state"], "direct")
        self.assertIsNone(self.mgr.proc)
        self.assertEqual(self.mgr.last_ladder, [])

    def test_direct_403_climbs_to_country_exit(self):
        # Real verify_direct classification: HTTP 403 on the normal
        # route climbs to the GB exit, and the same provider is
        # re-tested from there (targets[0] is the provider root).
        seen_targets = []

        def fake_run(attempt, timeout_s, sni, targets):
            self.calls.append(attempt["id"])
            seen_targets.append(targets[0])
            self.mgr.using_tunnel = True
            self.mgr.http_port = 1835
            self.mgr.protocol_label = attempt["label"]
            return {"ok": True}

        self.mgr.run_attempt = fake_run
        with mock.patch.object(tunnel, "_http_get",
                               return_value=(403, "location")):
            route = self._ensure(
                provider="openai",
                base_url="https://api.example.com/v1")
        self.assertTrue(route["using_tunnel"])
        self.assertEqual(self.calls, ["gool-gb"])
        self.assertEqual(seen_targets, ["https://api.example.com/"])
        self.assertEqual(route["state"], "tunnel")
        self.assertEqual(route["protocol"], "GB exit · gool")
        self.assertEqual(self.mgr.last_ladder, [("gool-gb", "ok")])
        self.assertTrue(any("Normal route did not reach" in line
                            and "403" in line for line in self.logs))

    def test_direct_429_climbs_to_country_exit(self):
        self._succeed_on({"gool-gb"})
        with mock.patch.object(tunnel, "_http_get",
                               return_value=(429, "rate")):
            route = self._ensure(
                provider="openai",
                base_url="https://api.example.com/v1")
        self.assertTrue(route["using_tunnel"])
        self.assertEqual([c[0] for c in self.calls], ["gool-gb"])

    def test_refresh_after_direct_ok_does_not_climb(self):
        # The 45 s monitor must not raise a tunnel (or re-probe
        # direct) while the direct decision stands for this IP.
        self.mgr.verify_direct = lambda url, timeout_s=8: True
        route = self._ensure(provider="openai",
                             base_url="https://api.example.com/v1")
        self.assertEqual(route["state"], "direct")
        self.mgr.verify_direct = mock.Mock(
            side_effect=AssertionError("must not re-probe"))
        self.mgr.run_attempt = mock.Mock(
            side_effect=AssertionError("must not spawn"))
        route = self.mgr.refresh()
        self.assertEqual(route["state"], "direct")
        self.assertFalse(route["using_tunnel"])


    def test_strict_provider_from_ir_climbs_without_direct_ok(self):
        # Live probe 2026-12-12: the Gemini root answers 404 direct
        # from IR while the API itself is geo-blocked, so a root
        # probe must not declare the normal route good for a known
        # strict provider from a blocked country.
        self.mgr.verify_direct = mock.Mock(
            side_effect=AssertionError("must not trust root probe"))
        self._succeed_on({"gool-gb"})
        route = self._ensure(provider="gemini")
        self.assertTrue(route["using_tunnel"])
        self.assertEqual([c[0] for c in self.calls], ["gool-gb"])
        self.assertTrue(any("geo-blocked from IR" in line
                            for line in self.logs))


class TestCountryExitToPsiphon(_LadderCase):
    def test_country_exit_failure_reaches_psiphon_last(self):
        self.mgr.verify_direct = lambda url, timeout_s=8: False
        self._succeed_on({"psiphon"})
        route = self._ensure()
        self.assertTrue(route["using_tunnel"])
        ids = [c[0] for c in self.calls]
        self.assertEqual(ids[0], "gool-gb")
        self.assertEqual(ids[-1], "psiphon")
        self.assertLess(ids.index("gool-gb"), ids.index("psiphon"))
        # The trace records the observed ladder order.
        self.assertEqual(self.mgr.last_ladder[0],
                         ("gool-gb", "geo-blocked"))
        self.assertEqual(self.mgr.last_ladder[-1], ("psiphon", "ok"))

    def test_tunnel_mode_starts_at_country_exit_without_direct(self):
        # Separate-connection mode: no direct probe, ladder starts at
        # the country exit.
        self.mgr.verify_direct = mock.Mock(
            side_effect=AssertionError("must not probe direct"))
        self._succeed_on({"gool-gb"})
        route = self._ensure(mode="tunnel")
        self.assertTrue(route["using_tunnel"])
        self.assertEqual([c[0] for c in self.calls], ["gool-gb"])

    def test_direct_mode_never_climbs(self):
        self.mgr.run_attempt = mock.Mock(
            side_effect=AssertionError("must not spawn"))
        route = self._ensure(mode="direct")
        self.assertEqual(route["state"], "direct")
        self.assertFalse(route["using_tunnel"])


class TestCountryExitTimeout(_LadderCase):
    def test_cold_identity_gets_long_cap_and_message(self):
        # First gool run registers its identity inside WARP (221 s in
        # the probe): the step gets the cold cap and says so.
        self.mgr.verify_direct = lambda url, timeout_s=8: False
        self._succeed_on({"gool-gb"})
        self._ensure()
        self.assertEqual(self.calls[0],
                         ("gool-gb", tunnel.GOOL_GB_COLD_TIMEOUT_S))
        self.assertTrue(any("Preparing the foreign exit" in line
                            for line in self.logs))

    def test_warm_identity_gets_short_cap(self):
        identity = os.path.join(self.mgr.data_dir(),
                                tunnel.GOOL_IDENTITY_FILE)
        with open(identity, "w", encoding="utf-8") as fh:
            fh.write("# identity placeholder (test)\n")
        self.mgr.verify_direct = lambda url, timeout_s=8: False
        self._succeed_on({"gool-gb"})
        self._ensure()
        self.assertEqual(self.calls[0],
                         ("gool-gb", tunnel.GOOL_GB_WARM_TIMEOUT_S))
        self.assertFalse(any("Preparing the foreign exit" in line
                             for line in self.logs))


class TestColdCountryExitNotFailFast(_LadderCase):
    """Live probe 2026-12-12: cold gool registration (~221 s)
    keeps the proxy port open with no traffic; the dead-round and
    slow-try fail-fast killed it at ~50 s and the identity never
    landed. The country step is governed by its own cap."""

    def setUp(self):
        super().setUp()
        # run_attempt refuses to spawn without a binary path; the
        # spawn itself is mocked below.
        self.mgr.bin_path = os.path.abspath(__file__)

    def _mock_spawn(self):
        proc = mock.Mock()
        proc.pid = 424243
        proc.poll.return_value = None
        return proc

    def test_cold_country_survives_silent_verify_rounds(self):
        calls = []

        def fake_verify(proxy, timeout, targets, alive=None):
            calls.append(1)
            self.mgr._last_verify_geo_blocked = False
            self.mgr._last_verify_any_response = False
            return False

        self.mgr._spawn_attempt = lambda a, s=None: self._mock_spawn()
        self.mgr._port_open = lambda port: True
        self.mgr.verify_proxy = fake_verify
        self.assertFalse(self.mgr._gool_identity_ready())
        start = time.time()
        result = self.mgr.run_attempt(
            tunnel.COUNTRY_EXIT_ATTEMPT, 8, None,
            ["https://example.com/"])
        self.assertEqual(result.get("error"), "timeout")
        # More silent rounds than the dead-round cap (3): the step
        # was not fail-fasted, it used its whole attempt budget.
        self.assertGreater(len(calls), tunnel.MAX_DEAD_VERIFY_ROUNDS)
        self.assertGreaterEqual(time.time() - start, 7)

    def test_cold_country_survives_slow_verify_rounds(self):
        calls = []

        def fake_verify(proxy, timeout, targets, alive=None):
            calls.append(1)
            self.mgr._last_verify_geo_blocked = False
            self.mgr._last_verify_any_response = True
            return False

        self.mgr._spawn_attempt = lambda a, s=None: self._mock_spawn()
        self.mgr._port_open = lambda port: True
        self.mgr.verify_proxy = fake_verify
        start = time.time()
        result = self.mgr.run_attempt(
            tunnel.COUNTRY_EXIT_ATTEMPT, 12, None,
            ["https://example.com/"])
        self.assertEqual(result.get("error"), "timeout")
        self.assertGreater(len(calls), tunnel.MAX_SLOW_TRIES)
        self.assertGreaterEqual(time.time() - start, 11)


if __name__ == "__main__":
    unittest.main()
