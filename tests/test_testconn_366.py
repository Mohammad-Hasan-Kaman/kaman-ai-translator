"""3.6.6: connection test answers fast — one request, no retries in
test mode, hold released on cancel/timeout (report 2026-12-15: test
gave no answer; log showed the pill hold active ~4 minutes)."""
import os, sys, tempfile, time, unittest
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("KAMAN_TEST_MODE", "1")
os.environ["APPDATA"] = tempfile.mkdtemp(prefix="kaman-366-")  # forced: setdefault is a no-op on Windows (APPDATA always set) and let a test overwrite the real config (3.6.17)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PyQt6.QtWidgets import QApplication
import translator_app_v3 as ui
import kaman_core as core
import tunnel

_app = QApplication.instance() or QApplication([])


class SlowEngine:
    should_continue = None
    test_mode = False
    def test(self):
        time.sleep(20)
        return True, "ok"


class TestConn366(unittest.TestCase):
    def setUp(self):
        self._orig = ui._make_engine_with_route
        ui.set_ui_lang("fa")

    def tearDown(self):
        ui._make_engine_with_route = self._orig

    def test_openai_test_single_request(self):
        eng = core.OpenAICompatEngine("http://127.0.0.1:31415", "x", "m")
        eng.test_mode = True
        calls = []
        def fake_generate(prompt, system=None, json_mode=True, **kw):
            calls.append(prompt)
            return '{"body_text": "OK"}'
        eng.generate = fake_generate
        # loopback probe would fail without a server; stub it by
        # pointing at a non-loopback base for this unit test
        eng.base_url = "http://example.invalid"
        ok, _msg = eng.test()
        self.assertTrue(ok)
        self.assertEqual(len(calls), 1)

    def test_openai_test_mode_no_retry_on_500(self):
        eng = core.OpenAICompatEngine("http://example.invalid", "x", "m")
        eng.test_mode = True
        attempts = [0]
        def fake_stream(payload, on_delta=None):
            attempts[0] += 1
            raise core._HTTPStatusError(500, "boom")
        eng._post_stream = fake_stream
        t0 = time.monotonic()
        with self.assertRaises(core.TranslationError):
            eng.generate("hi", json_mode=True)
        self.assertEqual(attempts[0], 1)
        self.assertLess(time.monotonic() - t0, 3)

    def test_timeout_releases_pill_hold(self):
        ui._make_engine_with_route = lambda cfg, **kw: SlowEngine()
        worker = ui.ApiTestWorker({"provider": "openai"}, timeout_s=2)
        mgr = tunnel.TunnelManager.get()
        self.assertTrue(mgr.status_hold_active())
        got = []
        worker.done.connect(lambda ok, msg: got.append((ok, msg)))
        t0 = time.monotonic()
        worker.start()
        while not got and time.monotonic() - t0 < 10:
            _app.processEvents()
            time.sleep(0.01)
        worker.wait(3000)
        self.assertEqual(len(got), 1)
        self.assertFalse(got[0][0])
        self.assertLess(time.monotonic() - t0, 4)
        # daemon is bounded by the remaining budget and releases
        # the hold as it ends, shortly after the timeout emit
        deadline = time.monotonic() + 5
        while mgr.status_hold_active() and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertFalse(mgr.status_hold_active())

    def test_cancel_releases_pill_hold(self):
        ui._make_engine_with_route = lambda cfg, **kw: SlowEngine()
        worker = ui.ApiTestWorker({"provider": "openai"}, timeout_s=60)
        mgr = tunnel.TunnelManager.get()
        got = []
        worker.done.connect(lambda ok, msg: got.append((ok, msg)))
        worker.start()
        time.sleep(0.5)
        worker.cancel()
        t0 = time.monotonic()
        while not got and time.monotonic() - t0 < 5:
            _app.processEvents()
            time.sleep(0.01)
        worker.wait(3000)
        self.assertEqual(len(got), 1)
        deadline = time.monotonic() + 5
        while mgr.status_hold_active() and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertFalse(mgr.status_hold_active())

    def test_worker_sets_test_mode_and_remaining_budget(self):
        seen = {}
        class FastEngine:
            should_continue = None
            test_mode = False
            def test(self):
                seen["test_mode"] = self.test_mode
                return True, "ok"
        def fake_make(cfg, budget_s=None, lock_timeout_s=None):
            seen["budget_s"] = budget_s
            seen["lock_timeout_s"] = lock_timeout_s
            return FastEngine()
        ui._make_engine_with_route = fake_make
        worker = ui.ApiTestWorker({"provider": "openai"}, timeout_s=120)
        got = []
        worker.done.connect(lambda ok, msg: got.append((ok, msg)))
        worker.start()
        t0 = time.monotonic()
        while not got and time.monotonic() - t0 < 10:
            _app.processEvents()
            time.sleep(0.01)
        worker.wait(3000)
        self.assertTrue(got[0][0])
        self.assertTrue(seen["test_mode"])
        self.assertLessEqual(seen["budget_s"], 120)
        self.assertLessEqual(seen["lock_timeout_s"], 30)


if __name__ == "__main__":
    unittest.main()

