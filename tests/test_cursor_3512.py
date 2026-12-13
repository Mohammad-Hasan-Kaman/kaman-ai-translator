import os, sys, tempfile, unittest
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("KAMAN_TEST_MODE", "1")
os.environ.setdefault("APPDATA", tempfile.mkdtemp(prefix="kaman-cursor-test-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PyQt6.QtWidgets import QApplication
from PyQt6.QtCore import Qt, QPoint, QEvent
from PyQt6.QtGui import QMouseEvent
import translator_app_v3 as ui

_app = QApplication.instance() or QApplication([])


class TestCursor3512(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.win = ui.ModernTranslatorApp()
        cls.win.show()
        _app.processEvents()

    def test_readonly_panels_arrow(self):
        # Owner contract 22:04: I-beam only in translation box.
        self.assertEqual(self.win.txt_output.viewport().cursor().shape(),
                         Qt.CursorShape.IBeamCursor)
        self.assertEqual(self.win.txt_source.viewport().cursor().shape(),
                         Qt.CursorShape.ArrowCursor)

    def test_buttons_and_background_arrow(self):
        for w in (self.win.centralWidget(), self.win.btn_open,
                  self.win.btn_settings, self.win.btn_translate,
                  self.win.lbl_image_viewer, self.win.combo_src):
            self.assertEqual(w.cursor().shape(), Qt.CursorShape.ArrowCursor)

    def test_real_text_inputs_keep_ibeam(self):
        dlg = ui.SettingsDialog(self.win.cfg, None, self.win)
        _app.processEvents()
        self.assertEqual(dlg.txt_api.cursor().shape(),
                         Qt.CursorShape.IBeamCursor)
        self.assertEqual(dlg.txt_headings.viewport().cursor().shape(),
                         Qt.CursorShape.IBeamCursor)
        self.assertEqual(dlg.lbl_data_dir.cursor().shape(),
                         Qt.CursorShape.ArrowCursor)
        dlg.close()

    def test_cursor_filter_reasserts_arrow_after_qt_reset(self):
        # 3.5.13: Qt may reset the viewport to I-beam on hover; the
        # filter must bring Arrow back on the next mouse move.
        for panel, want in ((self.win.txt_output,
                             Qt.CursorShape.IBeamCursor),
                            (self.win.txt_source,
                             Qt.CursorShape.ArrowCursor)):
            vp = panel.viewport()
            vp.setCursor(Qt.CursorShape.ArrowCursor
                         if want == Qt.CursorShape.IBeamCursor
                         else Qt.CursorShape.IBeamCursor)
            ev = QMouseEvent(QEvent.Type.MouseMove, QPoint(10, 10).toPointF(),
                             QPoint(10, 10).toPointF(),
                             Qt.MouseButton.NoButton, Qt.MouseButton.NoButton,
                             Qt.KeyboardModifier.NoModifier)
            QApplication.sendEvent(vp, ev)
            _app.processEvents()
            self.assertEqual(vp.cursor().shape(), want)


if __name__ == "__main__":
    unittest.main()
