import os, sys, tempfile, unittest
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("KAMAN_TEST_MODE", "1")
os.environ.setdefault("APPDATA", tempfile.mkdtemp(prefix="kaman-cursor3514-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PyQt6.QtWidgets import QApplication, QWidget
from PyQt6.QtCore import Qt, QPoint, QEvent, QTimer
from PyQt6.QtGui import QMouseEvent
import translator_app_v3 as ui

_app = QApplication.instance() or QApplication([])


def move(widget, x=60, y=30):
    pos = QPoint(x, y)
    ev = QMouseEvent(QEvent.Type.MouseMove, pos.toPointF(),
                     widget.mapToGlobal(pos).toPointF(),
                     Qt.MouseButton.NoButton, Qt.MouseButton.NoButton,
                     Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(widget, ev)
    _app.processEvents()


class TestCursor3514(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.win = ui.ModernTranslatorApp()
        cls.win.resize(1200, 800)
        cls.win.show()
        _app.processEvents()

    def assert_no_ibeam_main(self):
        # Contract: I-beam ONLY in translation box.
        allowed = (self.win.txt_output, self.win.txt_output.viewport())
        for w in self.win.findChildren(QWidget):
            if w.isVisible() and w not in allowed:
                self.assertNotEqual(w.cursor().shape(),
                                    Qt.CursorShape.IBeamCursor,
                                    type(w).__name__)
        ov = QApplication.overrideCursor()
        if ov is not None:
            self.assertNotEqual(ov.shape(), Qt.CursorShape.IBeamCursor)

    def test_upload_settings_close_sequence_repeated(self):
        win = self.win
        win.txt_source.setVisible(True)
        win.txt_source.setPlainText("source text from uploaded file")
        win.txt_output.setText("translated output text")
        _app.processEvents()
        for _ in range(3):
            QTimer.singleShot(
                200, lambda: getattr(win, "_settings_dlg", None)
                and win._settings_dlg.close())
            win.open_settings()
            _app.processEvents()
            # Simulate Qt re-asserting I-beam after our filter ran.
            win.txt_output.viewport().setCursor(Qt.CursorShape.ArrowCursor)
            win.txt_source.viewport().setCursor(Qt.CursorShape.IBeamCursor)
            move(win.txt_output.viewport())
            move(win.txt_source.viewport())
            move(win.centralWidget(), 600, 400)
            self.assertEqual(win.txt_output.viewport().cursor().shape(),
                             Qt.CursorShape.IBeamCursor)
            self.assertEqual(win.txt_source.viewport().cursor().shape(),
                             Qt.CursorShape.ArrowCursor)
            self.assert_no_ibeam_main()

    def test_settings_inputs_keep_ibeam(self):
        dlg = ui.SettingsDialog(self.win.cfg, None, self.win)
        dlg.show()
        _app.processEvents()
        move(dlg.txt_api, 20, 10)
        self.assertEqual(dlg.txt_api.cursor().shape(),
                         Qt.CursorShape.IBeamCursor)
        dlg.close()


if __name__ == "__main__":
    unittest.main()
