"""3.6.8: closing always works and is fast (report 2026-12-15:
translator would not close). Cleanup waits used to stack up in the
main closeEvent, and the settings dialog ignored close while a
background worker ran."""
import os, sys, tempfile, time, unittest
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("KAMAN_TEST_MODE", "1")
os.environ["APPDATA"] = tempfile.mkdtemp(prefix="kaman-368-")  # forced: setdefault is a no-op on Windows (APPDATA always set) and let a test overwrite the real config (3.6.17)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PyQt6.QtCore import QThread
from PyQt6.QtWidgets import QApplication
import translator_app_v3 as ui
import tunnel

_app = QApplication.instance() or QApplication([])


class Sleeper(QThread):
    def run(self):
        for _ in range(300):
            if self.isInterruptionRequested():
                return
            time.sleep(0.1)


class Close368(unittest.TestCase):
    def test_settings_detach_running_worker(self):
        dlg = ui.SettingsDialog.__new__(ui.SettingsDialog)
        worker = Sleeper()
        worker.start()
        dlg._key_page_worker = worker
        dlg._upd_worker = None
        dlg._close_pending = True
        dlg._upd_close_pending = True
        t0 = time.monotonic()
        ui.SettingsDialog._detach_running_workers(dlg)
        self.assertLess(time.monotonic() - t0, 1)
        self.assertIsNone(dlg._key_page_worker)
        self.assertIn(worker, ui._DETACHED_WORKERS)
        worker.requestInterruption()
        worker.wait(2000)

    def test_tunnel_stop_bounded(self):
        mgr = tunnel.TunnelManager.__new__(tunnel.TunnelManager)
        mgr.request_stop = lambda: None
        mgr._shutting_down = False
        mgr.proc = object()
        mgr._kill_proc = lambda wait_s=3, reap_psiphon=False: time.sleep(0.2)
        mgr._our_psiphon_alive = lambda: True
        mgr._forced = True
        mgr.is_active = True
        mgr.using_tunnel = True
        mgr.http_port = 1
        mgr.socks_port = 1
        mgr.protocol_label = "x"
        mgr.last_error = "x"
        mgr._last_failure_at = 1
        mgr._direct_ok_route = None
        mgr._route_provider = None
        mgr._route_base_url = None
        mgr._route_mode = None
        mgr._emit = lambda *a, **k: None
        t0 = time.monotonic()
        mgr.stop(deadline_s=1)
        self.assertLess(time.monotonic() - t0, 2.5)

    def test_main_close_source_bounded(self):
        import inspect
        src = inspect.getsource(ui.ModernTranslatorApp.closeEvent)
        self.assertIn("stop(deadline_s=1.5)", src)
        self.assertIn("timeout_s=1", src)
        self.assertNotIn("worker.wait(1500)", src)
        self.assertNotIn("+ 10", src)


if __name__ == "__main__":
    unittest.main()
