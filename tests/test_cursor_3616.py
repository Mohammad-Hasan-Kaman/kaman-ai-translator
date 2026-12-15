"""3.6.16: cursor contract fixed at the root, no layered fighting.

Owner contract: I-beam only inside the translation box, normal arrow
everywhere else; settings text inputs keep their own I-beam.

Live cause on 3.6.15 (proven running instance): the GitHub logic puts
no cursor code anywhere, and Qt puts an I-beam on every QTextEdit
viewport at construction, so the read-only source panel showed the
typing cursor too. Probes on this Qt build show Qt does not re-assert
the viewport shape on enter/hover/move/press/drag/focus, theme or
language change, show/hide, or settings open/close/save - so the shape
is declared once at construction on each viewport only (never on the
widget itself, so scrollbars/frames inherit the arrow), with no
subclass, timer, sweep or event filter. Dialog close also forces Qt to
recompute the OS cursor under a stationary mouse.
"""
import os, sys, tempfile, unittest
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("KAMAN_TEST_MODE", "1")
os.environ["APPDATA"] = tempfile.mkdtemp(prefix="kaman-3616-")  # forced: setdefault is a no-op on Windows (APPDATA always set) and let a test overwrite the real config (3.6.17)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PyQt6.QtCore import Qt, QPointF, QEvent
from PyQt6.QtGui import QMouseEvent, QEnterEvent, QHoverEvent
from PyQt6.QtWidgets import QApplication, QTextEdit, QWidget
import translator_app_v3 as ui

_app = QApplication.instance() or QApplication([])
ARROW = Qt.CursorShape.ArrowCursor
IBEAM = Qt.CursorShape.IBeamCursor


def send(widget, ev):
    _app.sendEvent(widget, ev)
    _app.processEvents()


def move(widget, x=40, y=20):
    send(widget, QMouseEvent(
        QEvent.Type.MouseMove, QPointF(x, y), QPointF(x, y),
        Qt.MouseButton.NoButton, Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier))


def hover(widget, x=40, y=20):
    send(widget, QEnterEvent(QPointF(x, y), QPointF(x, y), QPointF(x, y)))
    send(widget, QHoverEvent(QEvent.Type.HoverMove, QPointF(x, y), QPointF(x, y)))


class TestCursor3616(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.win = ui.ModernTranslatorApp()
        cls.win.resize(1400, 900)
        cls.win.show()
        _app.processEvents()

    def assert_contract(self):
        win = self.win
        self.assertEqual(win.txt_source.viewport().cursor().shape(), ARROW)
        self.assertEqual(win.txt_output.viewport().cursor().shape(), IBEAM)
        # widget itself carries no cursor: scrollbars/frame stay arrow
        for panel in (win.txt_source, win.txt_output):
            self.assertEqual(panel.cursor().shape(), ARROW)
            self.assertEqual(panel.verticalScrollBar().cursor().shape(), ARROW)
            self.assertEqual(panel.horizontalScrollBar().cursor().shape(), ARROW)
        # every other visible main-window widget is arrow; the single
        # I-beam holder is the translation viewport
        non_arrow = [w for w in [win] + win.findChildren(QWidget)
                     if w.isVisible() and w.cursor().shape() != ARROW]
        self.assertEqual(non_arrow, [win.txt_output.viewport()])
        self.assertIsNone(QApplication.overrideCursor())

    def test_panels_plain_and_contract(self):
        self.assertIs(type(self.win.txt_source), QTextEdit)
        self.assertIs(type(self.win.txt_output), QTextEdit)
        self.assertFalse(hasattr(ui, "_FixedCursorTextEdit"))
        self.assertFalse(hasattr(self.win, "_enforce_cursor_contract"))
        self.win.txt_source.setVisible(True)
        _app.processEvents()
        self.assert_contract()

    def test_sequence_upload_settings_save_x3(self):
        win = self.win
        for _ in range(3):
            # upload simulation: source panel appears with page text
            win.txt_source.setVisible(True)
            win.txt_source.setPlainText("uploaded page text " * 40)
            win.txt_output.setText("translated text " * 40)
            _app.processEvents()
            hover(win.txt_source.viewport())
            move(win.txt_source.viewport(), 80, 40)
            hover(win.txt_output.viewport())
            move(win.txt_output.viewport(), 80, 40)
            self.assert_contract()
            # settings open: text inputs keep their own I-beam,
            # selectable labels keep the arrow
            dlg = ui.SettingsDialog(win.cfg, None, win)
            dlg.show()
            _app.processEvents()
            self.assertEqual(dlg.txt_api.cursor().shape(), IBEAM)
            self.assertEqual(dlg.txt_headings.viewport().cursor().shape(), IBEAM)
            self.assertEqual(dlg.txt_labels.viewport().cursor().shape(), IBEAM)
            self.assertEqual(dlg.lbl_data_dir.cursor().shape(), ARROW)
            self.assertEqual(dlg.lbl_tunnel_browser_addr.cursor().shape(), ARROW)
            dlg.close()
            _app.processEvents()
            ui.refresh_cursor_under_mouse()
            move(win.txt_source.viewport())
            move(win.txt_output.viewport())
            self.assert_contract()
            # theme re-apply must not reset the declared shapes
            win.apply_theme()
            _app.processEvents()
            self.assert_contract()

    def test_refresh_never_disturbs_wait_cursor(self):
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            ui.refresh_cursor_under_mouse()
            self.assertEqual(QApplication.overrideCursor().shape(),
                             Qt.CursorShape.WaitCursor)
        finally:
            QApplication.restoreOverrideCursor()
        ui.refresh_cursor_under_mouse()
        self.assertIsNone(QApplication.overrideCursor())


if __name__ == "__main__":
    unittest.main()
