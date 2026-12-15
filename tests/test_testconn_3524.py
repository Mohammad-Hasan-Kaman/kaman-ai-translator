"""3.5.24: connection test has a hard cap, cancel, elapsed seconds,
and bounded tunnel-lock wait; UI stays responsive while it runs."""
import os, sys, tempfile, threading, time, unittest
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("KAMAN_TEST_MODE", "1")
os.environ["APPDATA"] = tempfile.mkdtemp(prefix="kaman-3524-")  # forced: setdefault is a no-op on Windows (APPDATA always set) and let a test overwrite the real config (3.6.17)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PyQt6.QtWidgets import QApplication
from PyQt6.QtCore import QTimer
import translator_app_v3 as ui
import kaman_core as core
import tunnel

_app = QApplication.instance() or QApplication([])


class SlowEngine:
    should_continue = None
    def test(self):
        time.sleep(20)
        return True, "ok"


class FastEngine:
    should_continue = None
    def test(self):
        return True, "اتصال موفق است"


def run_worker(worker, timeout=10):
    got = []
    worker.done.connect(lambda ok, msg: got.append((ok, msg)))
    t0 = time.monotonic()
    worker.start()
    while not got and time.monotonic() - t0 < timeout:
        _app.processEvents()
        time.sleep(0.01)
    worker.wait(3000)
    return got, time.monotonic() - t0


class TestConn3524(unittest.TestCase):
    def setUp(self):
        self._orig = ui._make_engine_with_route
        ui.set_ui_lang("fa")

    def tearDown(self):
        ui._make_engine_with_route = self._orig

    def test_timeout_cap_and_ui_responsive(self):
        ui._make_engine_with_route = lambda cfg, **kw: SlowEngine()
        ticks = [0]
        timer = QTimer()
        timer.timeout.connect(lambda: ticks.__setitem__(0, ticks[0] + 1))
        timer.start(50)
        worker = ui.ApiTestWorker({"provider": "openai"}, timeout_s=2)
        got, elapsed = run_worker(worker)
        timer.stop()
        self.assertEqual(len(got), 1)
        self.assertFalse(got[0][0])
        self.assertIn("تمام نشد", got[0][1])
        self.assertLess(elapsed, 4)
        self.assertGreater(ticks[0], 10)  # UI timer kept firing

    def test_cancel_is_instant(self):
        ui._make_engine_with_route = lambda cfg, **kw: SlowEngine()
        worker = ui.ApiTestWorker({"provider": "openai"}, timeout_s=60)
        got = []
        worker.done.connect(lambda ok, msg: got.append((ok, msg)))
        t0 = time.monotonic()
        worker.start()
        time.sleep(0.5)
        worker.cancel()
        while not got and time.monotonic() - t0 < 5:
            _app.processEvents()
            time.sleep(0.01)
        worker.wait(3000)
        self.assertEqual(len(got), 1)
        self.assertIn("لغو شد", got[0][1])
        self.assertLess(time.monotonic() - t0, 2.5)

    def test_fast_ok(self):
        ui._make_engine_with_route = lambda cfg, **kw: FastEngine()
        got, elapsed = run_worker(
            ui.ApiTestWorker({"provider": "openai"}, timeout_s=10))
        self.assertEqual(got[0][0], True)
        self.assertLess(elapsed, 3)

    def test_tunnel_lock_wait_bounded(self):
        mgr = tunnel.TunnelManager()
        held = threading.Event()
        release = threading.Event()
        def hold():
            mgr._lock.acquire()
            held.set()
            release.wait(10)
            mgr._lock.release()
        holder = threading.Thread(target=hold, daemon=True)
        holder.start()
        self.assertTrue(held.wait(3))
        try:
            t0 = time.monotonic()
            with self.assertRaises(TimeoutError):
                mgr.ensure(mode="auto", provider="openai",
                           base_url="http://localhost:20128/v1",
                           tunnel_cfg={"mode": "auto",
                                       "local_tunnel": True},
                           budget_s=5, lock_timeout_s=1)
            self.assertLess(time.monotonic() - t0, 3)
            cfg = {"provider": "openai",
                   "base_url": "http://localhost:20128/v1",
                   "tunnel": {"mode": "auto", "local_tunnel": True}}
            t0 = time.monotonic()
            with self.assertRaises(TimeoutError):
                tunnel.resolve_proxy(cfg, manager=mgr, budget_s=5,
                                     lock_timeout_s=1)
            self.assertLess(time.monotonic() - t0, 3)
        finally:
            release.set()
            holder.join(3)

    def test_strings_all_languages(self):
        for lang in ("fa", "en", "ar"):
            for key in ("testing_elapsed", "test_cancel_btn",
                        "test_cancelled", "test_timeout", "test_busy"):
                self.assertIn(key, ui.STRINGS[lang], (lang, key))

    def test_dialog_button_becomes_cancel(self):
        ui._make_engine_with_route = lambda cfg, **kw: SlowEngine()
        cfg = dict(core.CONFIG_DEFAULTS)
        cfg.update({"provider": "openai",
                    "base_url": "http://localhost:20128/v1",
                    "model": "x"})
        dlg = ui.SettingsDialog(cfg)
        dlg.test_connection()
        _app.processEvents()
        self.assertTrue(dlg.btn_test.isEnabled())
        self.assertEqual(dlg.btn_test.text(), ui.S("test_cancel_btn"))
        self.assertIn("ثانیه", dlg.lbl_status.text())
        dlg.test_connection()  # second click = cancel
        t0 = time.monotonic()
        while time.monotonic() - t0 < 5:
            _app.processEvents()
            if dlg.btn_test.text() == ui.S("test_btn"):
                break
            time.sleep(0.01)
        self.assertEqual(dlg.btn_test.text(), ui.S("test_btn"))
        self.assertIn("لغو شد", dlg.lbl_status.text())
        dlg.close()


if __name__ == "__main__":
    unittest.main()
