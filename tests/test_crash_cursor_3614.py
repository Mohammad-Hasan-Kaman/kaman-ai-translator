"""3.6.14: slot exception must not abort; cursor contract complete."""
import os, sys, tempfile, time, unittest
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("KAMAN_TEST_MODE", "1")
os.environ.setdefault("APPDATA", tempfile.mkdtemp(prefix="kaman-3614-"))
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

    def test_cursor_contract_everywhere(self):
        win = self.win
        win.txt_source.setVisible(True)
        win.txt_source.setPlainText("source " * 40)
        win.txt_output.setText("output " * 40)
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        win._enforce_cursor_contract()
        self.assertIsNone(QApplication.overrideCursor())
        _app.processEvents()
        for _ in range(3):
            mouse_move(win.txt_source.viewport())
            self.assertEqual(win.txt_source.viewport().cursor().shape(),
                             Qt.CursorShape.ArrowCursor)
            mouse_move(win.txt_output.viewport())
            self.assertEqual(win.txt_output.viewport().cursor().shape(),
                             Qt.CursorShape.IBeamCursor)
        # no I-beam anywhere except output box + text inputs
        for w in win.findChildren(QWidget):
            if w is win.txt_output or w is win.txt_output.viewport():
                continue
            if isinstance(w, QLineEdit):
                continue
            self.assertNotEqual(
                w.cursor().shape(), Qt.CursorShape.IBeamCursor,
                f"{type(w).__name__} {w.objectName()} has I-beam")
        self.assertEqual(
            win.txt_output.verticalScrollBar().cursor().shape(),
            Qt.CursorShape.ArrowCursor)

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
