"""3.6.4: pill oscillation survived 3.6.3 in real use.

Live evidence 2026-12-15: running instance was 3.6.3, provider
openai (local) with local_tunnel on; the monitor log shows a tunnel
rebuild at 10:32:52 inside the reported test window. The 3.6.3 hold
was only taken when the daemon test thread started, monitor ticks
could rebuild around the test, and stale statuses queued in Qt
could land mid-test. Now: hold is taken when the worker is created
(button press), statuses carry sequence numbers and stale deliveries
are dropped, refresh skips while a test holds the pill, and the UI
drops queued intermediates while the hold is active.
"""
import os, sys, tempfile, threading, time, types, unittest
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("KAMAN_TEST_MODE", "1")
os.environ["APPDATA"] = tempfile.mkdtemp(prefix="kaman-364-")  # forced: setdefault is a no-op on Windows (APPDATA always set) and let a test overwrite the real config (3.6.17)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PyQt6.QtWidgets import QApplication
import translator_app_v3 as ui
import tunnel

_app = QApplication.instance() or QApplication([])


class PillHold364(unittest.TestCase):
    def setUp(self):
        self.states = []
        self.mgr = tunnel.TunnelManager.configure(
            on_status=lambda s: self.states.append(s.get("state")))
        self._orig_route = ui._make_engine_with_route

    def tearDown(self):
        ui._make_engine_with_route = self._orig_route

    def emit(self, state):
        self.mgr.using_tunnel = state == "tunnel"
        self.mgr.is_active = state in ("direct", "tunnel")
        return self.mgr._emit({"state": state})

    def test_hold_taken_at_worker_creation_before_start(self):
        class OkEngine:
            should_continue = None
            def test(self):
                return True, "ok"

        def fake_route(cfg, **kw):
            self.emit("checking")
            self.emit("direct")
            return OkEngine()

        ui._make_engine_with_route = fake_route
        worker = ui.ApiTestWorker({"provider": "openai"}, timeout_s=30)
        # Hold is already active before the thread starts: a monitor
        # emit in the start gap must not reach the pill.
        self.assertTrue(self.mgr.status_hold_active())
        self.emit("checking")
        self.assertEqual(self.states, [])
        got = []
        worker.done.connect(lambda ok, msg: got.append((ok, msg)))
        worker.start()
        t0 = time.monotonic()
        while not got and time.monotonic() - t0 < 15:
            _app.processEvents()
            time.sleep(0.01)
        worker.wait(3000)
        _app.processEvents()
        self.assertEqual(got, [(True, "ok")])
        self.assertEqual(self.states, ["direct"])
        self.assertFalse(self.mgr.status_hold_active())

    def test_stale_status_delivery_dropped(self):
        self.emit("direct")
        with self.mgr.hold_status():
            stale = self.emit("checking")
            self.emit("tunnel")
        self.assertEqual(self.states, ["direct", "tunnel"])
        # A queued intermediate from before the final state arrives
        # late: dropped by sequence number.
        self.mgr._deliver_status(dict(stale))
        self.assertEqual(self.states, ["direct", "tunnel"])

    def test_refresh_skips_during_test_hold(self):
        self.emit("tunnel")
        self.mgr.detect_ip = lambda: (_ for _ in ()).throw(
            AssertionError("refresh must not probe during a test"))
        release = self.mgr.acquire_status_hold()
        try:
            result = self.mgr.refresh(provider="openai", base_url="")
        finally:
            release()
        self.assertEqual(result["state"], "tunnel")
        self.assertEqual(self.states, ["tunnel"])

    def test_ui_drops_queued_intermediate_during_hold(self):
        fake = types.SimpleNamespace(_tunnel_last_seq=0)
        release = self.mgr.acquire_status_hold()
        try:
            # Queued checking from before the test lands mid-test.
            ui.ModernTranslatorApp._on_tunnel_status(
                fake, {"state": "checking", "_seq": 5})
            self.assertEqual(fake._tunnel_last_seq, 0)
        finally:
            release()
        # Stale sequence after a newer applied state is dropped too.
        fake._tunnel_last_seq = 9
        ui.ModernTranslatorApp._on_tunnel_status(
            fake, {"state": "direct", "_seq": 7})
        self.assertEqual(fake._tunnel_last_seq, 9)


if __name__ == "__main__":
    unittest.main()


class SecureTls364(unittest.TestCase):
    def test_minimum_tls_12_with_verification(self):
        import ssl
        ctx = tunnel.secure_ssl_context()
        self.assertGreaterEqual(ctx.minimum_version, ssl.TLSVersion.TLSv1_2)
        self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(ctx.check_hostname)
