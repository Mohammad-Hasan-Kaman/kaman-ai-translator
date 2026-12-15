"""3.6.14 crash guard (cursor-contract test removed in 3.6.15:
cursor logic reverted to GitHub 3.4.15 at the owner's order)."""
import os, sys, tempfile, time, unittest
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("KAMAN_TEST_MODE", "1")
os.environ["APPDATA"] = tempfile.mkdtemp(prefix="kaman-3614-")  # forced: setdefault is a no-op on Windows (APPDATA always set) and let a test overwrite the real config (3.6.17)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PyQt6.QtCore import Qt, QPointF, QEvent, QTimer
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtWidgets import QApplication, QWidget, QLineEdit
import translator_app_v3 as ui

_app = QApplication.instance() or QApplication([])


def mouse_move(widget, x=30, y=30):
    ev = QMouseEvent(QEvent.Type.MouseMove, QPointF(x, y),
                     Qt.MouseButton.NoButton, Qt.MouseButton.NoButton,
                     Qt.KeyboardModifier.NoModifier)
    _app.sendEvent(widget, ev)


class Test3614(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.win = ui.ModernTranslatorApp()
        cls.win.resize(1200, 800)
        cls.win.show()
        _app.processEvents()

    def test_slot_exception_does_not_abort(self):
        ui.install_crash_guard()
        fired = []
        def boom():
            fired.append(1)
            raise RuntimeError("probe-3614-slot")
        QTimer.singleShot(10, boom)
        QTimer.singleShot(200, lambda: fired.append(2))
        end = time.monotonic() + 2
        while time.monotonic() < end and len(fired) < 2:
            _app.processEvents(); time.sleep(0.01)
        self.assertEqual(fired, [1, 2])  # app survived the slot error
        log = os.path.join(ui.core.config_dir(), "crash.log")
        self.assertTrue(os.path.isfile(log))
        with open(log, encoding="utf-8") as fh:
            self.assertIn("probe-3614-slot", fh.read())

    def test_settings_inputs_keep_ibeam(self):
        dlg = ui.SettingsDialog(self.win.cfg, None, self.win)
        dlg.show(); _app.processEvents()
        self.assertEqual(dlg.txt_api.cursor().shape(),
                         Qt.CursorShape.IBeamCursor)
        dlg.close(); _app.processEvents()

    def test_close_detaches_running_workers(self):
        from PyQt6.QtCore import QThread
        class Sleeper(QThread):
            def run(self):
                time.sleep(3)
        w = Sleeper(); w.start()
        self.win._tunnel_refresh_workers = [w]
        t0 = time.monotonic()
        self.win.close()
        self.assertLess(time.monotonic() - t0, 4)
        self.assertIn(w, ui._DETACHED_WORKERS)
        w.wait(4000)
        _app.processEvents()


if __name__ == "__main__":
    unittest.main()
