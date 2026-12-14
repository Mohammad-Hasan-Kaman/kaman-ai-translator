"""3.5.22: cursor contract survives every reset sequence, mouse still.

Owner sequence: upload file -> open Settings -> close Settings.
Plus: theme change, UI-language switch (fa/ar/en), stationary-mouse
reset on neighbouring widgets, stale I-beam override. Settings
inputs must keep their I-beam while the guard timer runs.
"""
import os, sys, tempfile, time, unittest
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("KAMAN_TEST_MODE", "1")
os.environ.setdefault("APPDATA", tempfile.mkdtemp(prefix="kaman-cursor3522-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PyQt6.QtWidgets import QApplication, QWidget
from PyQt6.QtCore import Qt, QTimer
import translator_app_v3 as ui

_app = QApplication.instance() or QApplication([])


def wait_ms(ms):
    end = time.time() + ms / 1000.0
    while time.time() < end:
        _app.processEvents()
        time.sleep(0.01)
    _app.processEvents()


class TestCursor3522(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.win = ui.ModernTranslatorApp()
        cls.win.resize(1200, 800)
        cls.win.show()
        _app.processEvents()

    def corrupt(self):
        """Simulate Qt/Windows resetting cursors, mouse stationary."""
        win = self.win
        win.txt_source.setCursor(Qt.CursorShape.IBeamCursor)
        win.txt_source.viewport().setCursor(Qt.CursorShape.IBeamCursor)
        win.txt_output.setCursor(Qt.CursorShape.ArrowCursor)
        win.txt_output.viewport().setCursor(Qt.CursorShape.ArrowCursor)
        win.centralWidget().setCursor(Qt.CursorShape.IBeamCursor)
        win.lbl_status.setCursor(Qt.CursorShape.IBeamCursor)
        win.setCursor(Qt.CursorShape.IBeamCursor)

    def assert_contract(self):
        win = self.win
        self.assertEqual(win.txt_output.cursor().shape(),
                         Qt.CursorShape.IBeamCursor)
        self.assertEqual(win.txt_output.viewport().cursor().shape(),
                         Qt.CursorShape.IBeamCursor)
        self.assertEqual(win.txt_source.cursor().shape(),
                         Qt.CursorShape.ArrowCursor)
        self.assertEqual(win.txt_source.viewport().cursor().shape(),
                         Qt.CursorShape.ArrowCursor)
        allowed = (win.txt_output, win.txt_output.viewport())
        for w in win.findChildren(QWidget):
            if w.isVisible() and w.window() is win and w not in allowed:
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
            self.corrupt()          # reset lands after dialog close
            wait_ms(350)            # no mouse move at all
            self.assert_contract()

    def test_stationary_reset_repaired_by_timer(self):
        for _ in range(3):
            self.corrupt()
            wait_ms(350)
            self.assert_contract()

    def test_theme_and_language_switch(self):
        win = self.win
        for lang in ("ar", "en", "fa"):
            ui.set_ui_lang(lang)
            win.refresh_ui_language("fa")
            win.apply_theme()
            self.corrupt()
            wait_ms(350)
            self.assert_contract()

    def test_stale_ibeam_override_cleared(self):
        QApplication.setOverrideCursor(Qt.CursorShape.IBeamCursor)
        wait_ms(350)
        self.assert_contract()

    def test_settings_inputs_keep_ibeam(self):
        dlg = ui.SettingsDialog(self.win.cfg, None, self.win)
        dlg.show()
        _app.processEvents()
        wait_ms(350)  # guard timer runs while settings are open
        self.assertEqual(dlg.txt_api.cursor().shape(),
                         Qt.CursorShape.IBeamCursor)
        dlg.close()
        _app.processEvents()


if __name__ == "__main__":
    unittest.main()
