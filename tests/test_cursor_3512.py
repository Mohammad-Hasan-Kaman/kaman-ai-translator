import os, sys, tempfile, unittest
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("KAMAN_TEST_MODE", "1")
os.environ.setdefault("APPDATA", tempfile.mkdtemp(prefix="kaman-cursor-test-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PyQt6.QtWidgets import QApplication
from PyQt6.QtCore import Qt
import translator_app_v3 as ui

_app = QApplication.instance() or QApplication([])


class TestCursor3512(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.win = ui.ModernTranslatorApp()
        cls.win.show()
        _app.processEvents()

    def test_readonly_panels_arrow(self):
        self.assertEqual(self.win.txt_output.viewport().cursor().shape(),
                         Qt.CursorShape.ArrowCursor)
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


if __name__ == "__main__":
    unittest.main()
