"""3.6.15: mouse-cursor logic is exactly the GitHub 3.4.15 logic.

Owner order 2026-12-15: revert cursor handling to the last GitHub
release and discard every later cursor repair; keep everything else
(crash guard, layout, ...). In 3.4.15 both panels were plain
QTextEdit and no widget cursor was set anywhere; the only cursor
code was the wait-cursor override in three long operations.
"""
import os, sys, tempfile, unittest
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("KAMAN_TEST_MODE", "1")
os.environ.setdefault("APPDATA", tempfile.mkdtemp(prefix="kaman-3615-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PyQt6.QtCore import Qt, QPointF, QEvent
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtWidgets import QApplication, QTextEdit
import translator_app_v3 as ui

_app = QApplication.instance() or QApplication([])


def mouse_move(widget, x=30, y=30):
    ev = QMouseEvent(QEvent.Type.MouseMove, QPointF(x, y),
                     Qt.MouseButton.NoButton, Qt.MouseButton.NoButton,
                     Qt.KeyboardModifier.NoModifier)
    _app.sendEvent(widget, ev)


class TestCursorRevert3615(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.win = ui.ModernTranslatorApp()
        cls.win.resize(1200, 800)
        cls.win.show()
        _app.processEvents()

    def test_panels_are_plain_qtextedit_like_github(self):
        self.assertIs(type(self.win.txt_source), QTextEdit)
        self.assertIs(type(self.win.txt_output), QTextEdit)
        self.assertFalse(hasattr(ui, "_FixedCursorTextEdit"))
        self.assertFalse(hasattr(self.win, "_enforce_cursor_contract"))

    def test_no_widget_cursor_set_anywhere_in_source(self):
        path = os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), "translator_app_v3.py")
        with open(path, encoding="utf-8") as fh:
            src = fh.read()
        self.assertNotIn(".setCursor(", src)
        # only the 3.4.15 wait-cursor overrides remain (three sites)
        self.assertEqual(src.count("setOverrideCursor"), 3)
        self.assertEqual(src.count("restoreOverrideCursor"), 3)

    def test_sequence_upload_settings_save_keeps_github_logic(self):
        win = self.win
        for _ in range(3):
            win.txt_source.setVisible(True)
            win.txt_source.setPlainText("uploaded file page text " * 20)
            win.txt_output.setText("translated text " * 20)
            dlg = ui.SettingsDialog(win.cfg, None, win)
            dlg.show(); _app.processEvents()
            self.assertEqual(dlg.txt_api.cursor().shape(),
                             Qt.CursorShape.IBeamCursor)
            dlg.close(); _app.processEvents()
            # plain QTextEdit default, exactly as 3.4.15: Qt puts the
            # I-beam on both read-only text viewports, nothing fights it
            mouse_move(win.txt_source.viewport())
            mouse_move(win.txt_output.viewport())
            _app.processEvents()
            self.assertIs(type(win.txt_source), QTextEdit)
            self.assertIs(type(win.txt_output), QTextEdit)
            self.assertIsNone(QApplication.overrideCursor())


if __name__ == "__main__":
    unittest.main()
