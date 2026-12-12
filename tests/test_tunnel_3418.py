# -*- coding: utf-8 -*-
"""Tests for 3.4.18 fixes (2026-12-11):

1. Monitor detects a dead tunnel proxy on EVERY tick (not only when
   the system IP changes) and reports error + retries once; last_check
   is stamped on every emission (3.4.17: pill stayed «اتصال امن» ~13
   min and «آخرین بررسی» froze while the tunnel was dead).
2. Translation watchdog: a request blocked on a dead tunnel fails fast
   with the clear «تونل قطع شد» error instead of hanging until the
   600 s socket timeout (3.4.17: 9.5+ min with no error).

No network, no real Aether — verify_proxy / run_attempt / detect_ip
are mocked; the watchdog test uses a blocking action on a daemon
thread.
"""
import os
import sys
import tempfile
import shutil
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import tunnel
import kaman_core as core
import translator_app_v3 as ui
from kaman_core import TranslationError


class _MgrTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="kaman_v3418_mgr_")
        self.mgr = tunnel.TunnelManager(
            vendor_dir=os.path.join(self.tmp, "vendor"),
            data_dir=self.tmp)
        # Fixed Iranian system IP (unchanged across ticks) + a tunnel
        # that is supposedly up on port 1835.
        self.mgr.detect_ip = lambda: {"ip": "1.2.3.4", "country": "IR"}
        self.mgr.last_ip = "1.2.3.4"
        self.mgr.last_country = "IR"
        self.mgr.is_active = True
        self.mgr.using_tunnel = True
        self.mgr.http_port = 1835
        self.mgr.protocol_label = "masque-h2"
        self.mgr._route_provider = "gemini"
        self.mgr._route_base_url = ""
        self.mgr._route_mode = "auto"

    def tearDown(self):
        self.mgr.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)


class TestEmitStampsLastCheck(_MgrTestCase):
    def test_plain_reemit_updates_last_check(self):
        first = self.mgr._emit()
        time.sleep(1.2)
        second = self.mgr._emit()
        self.assertNotEqual(first["last_check"], second["last_check"])
        self.assertEqual(self.mgr.last_check, second["last_check"])

    def test_emit_stores_last_status(self):
        route = self.mgr._emit({"state": "error"})
        self.assertEqual(self.mgr.last_status.get("state"), "error")
        self.assertEqual(route.get("state"), "error")


class TestMonitorDeadProxy(_MgrTestCase):
    def _fail_ensure(self):
        # Every ladder attempt fails; ensure() ends in error.
        self.mgr.verify_direct = lambda url, timeout_s=8: False
        self.mgr.run_attempt = lambda a, t, s, tg: {"ok": False}

    def test_unchanged_ip_still_verifies_proxy(self):
        # 3.4.17 root cause: with an unchanged system IP the tick
        # never called verify_proxy at all.
        calls = []
        self.mgr.verify_proxy = lambda *a, **k: calls.append(a) or True
        route = self.mgr.refresh(provider="gemini")
        self.assertTrue(calls, "verify_proxy must be called on every tick")
        self.assertEqual(route["state"], "tunnel")
        self.assertTrue(self.mgr.using_tunnel)

    def test_dead_proxy_reports_error_and_retries_once(self):
        self._fail_ensure()
        killed = []
        self.mgr.verify_proxy = lambda *a, **k: False
        self.mgr._kill_proc = lambda *a, **k: killed.append(1)
        with mock.patch.object(
                tunnel.TunnelManager, "find_binary",
                return_value=os.path.join(self.tmp, "aether.exe")):
            route = self.mgr.refresh(provider="gemini")
        self.assertTrue(killed, "dead proxy must kill the process")
        self.assertEqual(route["state"], "error")
        self.assertFalse(self.mgr.using_tunnel)
        # The rebuild was attempted (run_attempt ran) and failed;
        # the error state stays — no silent fallback to direct.
        self.assertEqual(self.mgr.last_error, "tunnel-failed")

    def test_dead_proxy_recovers_when_rebuild_succeeds(self):
        self.mgr.verify_direct = lambda url, timeout_s=8: False
        self.mgr.verify_proxy = lambda *a, **k: False
        killed = []
        self.mgr._kill_proc = lambda *a, **k: killed.append(1)

        def fake_run(attempt, timeout_s, sni, targets):
            self.mgr.using_tunnel = True
            self.mgr.http_port = 1835
            self.mgr.protocol_label = attempt["label"]
            return {"ok": True}

        self.mgr.run_attempt = fake_run
        with mock.patch.object(
                tunnel.TunnelManager, "find_binary",
                return_value=os.path.join(self.tmp, "aether.exe")):
            route = self.mgr.refresh(provider="gemini")
        self.assertTrue(killed)
        self.assertEqual(route["state"], "tunnel")
        self.assertTrue(self.mgr.using_tunnel)
        self.assertIsNone(self.mgr._last_failure_at)


class TestWatchdog(unittest.TestCase):
    def setUp(self):
        # A real listening socket so the watchdog's direct port check
        # sees a live proxy port.
        import socket
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(1)
        self.port = self.sock.getsockname()[1]

    def tearDown(self):
        self.sock.close()

    def _manager(self, state="tunnel", proc_dead=False, port=None):
        mgr = mock.Mock()
        mgr.using_tunnel = True
        mgr.http_port = self.port if port is None else port
        mgr.last_status = {"state": state}
        proc = mock.Mock()
        proc.poll.return_value = 0 if proc_dead else None
        mgr.proc = proc
        return mgr

    def test_blocked_action_fails_fast_when_tunnel_dies(self):
        mgr = self._manager()

        def kill_tunnel():
            time.sleep(0.3)
            mgr.last_status = {"state": "error"}

        threading.Thread(target=kill_tunnel, daemon=True).start()
        started = time.monotonic()
        with self.assertRaises(TranslationError) as ctx:
            ui._run_with_tunnel_watch(
                {}, mock.Mock(), lambda engine: time.sleep(30), mgr)
        elapsed = time.monotonic() - started
        self.assertLess(elapsed, 10,
                        "watchdog must fail fast, not wait for the socket")
        self.assertIn("تونل", str(ctx.exception))

    def test_already_dead_before_start_raises_without_running_action(self):
        mgr = self._manager(state="error")
        ran = []
        with self.assertRaises(TranslationError):
            ui._run_with_tunnel_watch(
                {}, mock.Mock(), lambda engine: ran.append(1) or "x", mgr)
        self.assertEqual(ran, [], "action must not start on a dead tunnel")

    def test_healthy_tunnel_returns_result(self):
        mgr = self._manager()
        result = ui._run_with_tunnel_watch(
            {}, mock.Mock(), lambda engine: "done", mgr)
        self.assertEqual(result, "done")

    def test_direct_mode_never_watches(self):
        # No tunnel in use: a slow action is NOT interrupted by a
        # stale error status.
        mgr = mock.Mock()
        mgr.using_tunnel = False
        mgr.http_port = 0
        mgr.last_status = {"state": "error"}
        result = ui._run_with_tunnel_watch(
            {}, mock.Mock(), lambda engine: "ok", mgr)
        self.assertEqual(result, "ok")

    def test_dead_proc_fails_fast_even_when_status_stale(self):
        # 3.4.18 (item 2, live probe): the monitor itself stalled, so
        # last_status stayed "tunnel" for 13+ min after the aether was
        # killed -- the watchdog must NOT trust the stale status; the
        # dead process alone must fail the request fast with the clear
        # tunnel-down error.
        mgr = self._manager(state="tunnel", proc_dead=True)
        started = time.monotonic()
        with self.assertRaises(TranslationError) as ctx:
            ui._run_with_tunnel_watch(
                {}, mock.Mock(), lambda engine: time.sleep(30), mgr)
        elapsed = time.monotonic() - started
        self.assertLess(elapsed, 10)
        self.assertIn("تونل", str(ctx.exception))

    def test_closed_port_fails_fast_even_when_status_stale(self):
        # Process alive but the proxy port closed (aether died without
        # the manager noticing): same fast tunnel-down failure.
        import socket
        probe = socket.socket()
        probe.bind(("127.0.0.1", 0))
        closed_port = probe.getsockname()[1]
        probe.close()
        mgr = self._manager(state="tunnel", port=closed_port)
        started = time.monotonic()
        with self.assertRaises(TranslationError) as ctx:
            ui._run_with_tunnel_watch(
                {}, mock.Mock(), lambda engine: time.sleep(30), mgr)
        elapsed = time.monotonic() - started
        self.assertLess(elapsed, 10)
        self.assertIn("تونل", str(ctx.exception))


class TestTunnelProcDead(unittest.TestCase):
    def setUp(self):
        import socket
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(1)
        self.port = self.sock.getsockname()[1]

    def tearDown(self):
        self.sock.close()

    def _mgr(self, proc, port):
        mgr = mock.Mock()
        mgr.proc = proc
        mgr.http_port = port
        return mgr

    def _proc(self, dead):
        proc = mock.Mock()
        proc.poll.return_value = 0 if dead else None
        return proc

    def test_no_proc_is_dead(self):
        self.assertTrue(ui._tunnel_proc_dead(self._mgr(None, 0)))

    def test_dead_proc_is_dead(self):
        self.assertTrue(
            ui._tunnel_proc_dead(self._mgr(self._proc(True), self.port)))

    def test_live_proc_and_open_port_is_alive(self):
        self.assertFalse(
            ui._tunnel_proc_dead(self._mgr(self._proc(False), self.port)))

    def test_live_proc_but_closed_port_is_dead(self):
        self.assertFalse(
            ui._tunnel_proc_dead(self._mgr(self._proc(False), self.port)))
        self.sock.close()
        self.assertTrue(
            ui._tunnel_proc_dead(self._mgr(self._proc(False), self.port)))

    def test_live_proc_no_port_is_alive(self):
        self.assertFalse(
            ui._tunnel_proc_dead(self._mgr(self._proc(False), 0)))


class TestHttpGetBounded(unittest.TestCase):
    def test_fast_call_returns_result(self):
        with mock.patch.object(
                tunnel, "_http_get_raw", return_value=(200, "ok")):
            self.assertEqual(
                tunnel._http_get("https://example.invalid", 5),
                (200, "ok"))

    def test_hung_call_returns_none_fast(self):
        # 3.4.18 (item 2, live probe): the orphaned Psiphon child
        # accepts the proxy connection and never answers; urllib's
        # socket timeout does not bound it, so the monitor thread
        # hung 5.5 min in verify_proxy holding the manager lock
        # (build 6: the tick at 02:04:33 hung again because detect_ip
        # still used the raw call). The bounded call must give up
        # after timeout+2s.
        def _hang(*a, **k):
            time.sleep(30)
            return (200, "too late")

        with mock.patch.object(tunnel, "_http_get_raw",
                               side_effect=_hang):
            started = time.monotonic()
            result = tunnel._http_get("https://example.invalid", 1)
            elapsed = time.monotonic() - started
        self.assertIsNone(result)
        self.assertLess(elapsed, 10,
                        "a hung socket call must not block the caller")


class TestDeadProxyReapsPsiphon(_MgrTestCase):
    def test_dead_proxy_kill_reaps_psiphon(self):
        # The orphaned Psiphon child must not survive the tunnel
        # teardown: it keeps listening on the proxy port and
        # black-holes the next verify.
        self.mgr.verify_direct = lambda url, timeout_s=8: False
        self.mgr.verify_proxy = lambda *a, **k: False
        self.mgr.run_attempt = lambda a, t, s, tg: {"ok": False}
        calls = {}

        def _kill(*a, **k):
            calls["reap"] = k.get("reap_psiphon", False)

        self.mgr._kill_proc = _kill
        with mock.patch.object(
                tunnel.TunnelManager, "find_binary",
                return_value=os.path.join(self.tmp, "aether.exe")):
            self.mgr.refresh(provider="gemini")
        self.assertTrue(calls.get("reap"),
                        "dead-proxy teardown must reap the Psiphon child")

    def test_kill_proc_reaps_psiphon_before_touching_stdout(self):
        # 3.4.18 (item 2, live probe): the Psiphon child inherits
        # the aether's stdout pipe; if it outlives the aether, the
        # drain thread blocks in readline() holding the
        # BufferedReader lock, and proc.stdout.close() deadlocks.
        # The reap must come first, and stdout must not be closed
        # explicitly at all.
        proc = mock.Mock()
        proc.pid = 4242
        proc.poll.return_value = 0  # already dead
        proc.stdout = mock.Mock()
        self.mgr.proc = proc
        reaped = []
        self.mgr._kill_our_psiphon = lambda pid: reaped.append(pid)
        self.mgr._kill_proc(reap_psiphon=True)
        self.assertEqual(reaped, [4242],
                         "the Psiphon child must be reaped first")
        proc.stdout.close.assert_not_called()
        self.assertIsNone(self.mgr.proc)


if __name__ == "__main__":
    unittest.main()
