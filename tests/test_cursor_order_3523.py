"""3.5.23: cursor enforced synchronously on mouse move; batch pages
delivered in order even when they finish out of order."""
import os, sys, tempfile, threading, time, unittest
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("KAMAN_TEST_MODE", "1")
os.environ.setdefault("APPDATA", tempfile.mkdtemp(prefix="kaman-3523-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PyQt6.QtWidgets import QApplication
from PyQt6.QtCore import Qt, QPointF, QEvent
from PyQt6.QtGui import QMouseEvent
import translator_app_v3 as ui
import kaman_core as core

_app = QApplication.instance() or QApplication([])


def mouse_move(widget, x=30, y=30):
    ev = QMouseEvent(QEvent.Type.MouseMove, QPointF(x, y),
                     Qt.MouseButton.NoButton, Qt.MouseButton.NoButton,
                     Qt.KeyboardModifier.NoModifier)
    _app.sendEvent(widget, ev)


class TestCursor3523(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.win = ui.ModernTranslatorApp()
        cls.win.resize(1200, 800)
        cls.win.show()
        _app.processEvents()

    def test_source_arrow_immediately_on_move(self):
        win = self.win
        win.txt_source.setVisible(True)
        win.txt_source.setPlainText("source text " * 40)
        win.txt_output.setText("translated text " * 40)
        _app.processEvents()
        for _ in range(3):
            # Qt text control re-asserts I-beam during mouse move;
            # shape must already be arrow right after the event,
            # with no timer/wait repair.
            mouse_move(win.txt_source.viewport())
            self.assertEqual(win.txt_source.viewport().cursor().shape(),
                             Qt.CursorShape.ArrowCursor)
            self.assertEqual(win.txt_source.cursor().shape(),
                             Qt.CursorShape.ArrowCursor)
            mouse_move(win.txt_output.viewport())
            self.assertEqual(win.txt_output.viewport().cursor().shape(),
                             Qt.CursorShape.IBeamCursor)
            self.assertEqual(win.txt_output.cursor().shape(),
                             Qt.CursorShape.IBeamCursor)

    def test_sequences_keep_contract(self):
        win = self.win
        for _ in range(3):
            win.txt_source.setVisible(True)
            win.txt_source.setPlainText("uploaded file page text")
            ui.set_ui_lang("ar"); win.refresh_ui_language("fa")
            win.apply_theme()
            ui.set_ui_lang("en"); win.refresh_ui_language("ar")
            win.apply_theme()
            ui.set_ui_lang("fa"); win.refresh_ui_language("en")
            win.apply_theme()
            _app.processEvents()
            mouse_move(win.txt_source.viewport())
            self.assertEqual(win.txt_source.viewport().cursor().shape(),
                             Qt.CursorShape.ArrowCursor)
            mouse_move(win.txt_output.viewport())
            self.assertEqual(win.txt_output.viewport().cursor().shape(),
                             Qt.CursorShape.IBeamCursor)

    def test_settings_inputs_keep_ibeam(self):
        dlg = ui.SettingsDialog(self.win.cfg, None, self.win)
        dlg.show(); _app.processEvents()
        self.assertEqual(dlg.txt_api.cursor().shape(),
                         Qt.CursorShape.IBeamCursor)
        dlg.close(); _app.processEvents()


class TestBatchOrder3523(unittest.TestCase):
    def test_out_of_order_finish_delivered_in_order(self):
        class FakeJob:
            context_tail = "ctx"
            def __init__(self): self.pages = {}; self.saves = 0
            def switch_direction(self, d): pass
            def missing_pages(self, a, b):
                return [p for p in range(a, b + 1) if p not in self.pages]
            def set(self, p, text): self.pages[p] = text
            def save(self): self.saves += 1
        class FakeDoc:
            def load_page(self, p): return p
            def close(self): pass
        # page 2 (index) finishes first, page 0 last: like 95 before 93/94
        delays = {0: 0.9, 1: 0.6, 2: 0.1, 3: 0.1, 4: 0.1, 5: 0.1}
        def fake_translate_page(eng, page_obj, cfg, direction, **kw):
            time.sleep(delays[page_obj])
            return (f"page-{page_obj}", f"tail-{page_obj}", "src")
        ui.pymupdf.open = lambda path: FakeDoc()
        ui._make_engine_with_route = lambda cfg: object()
        ui.translate_page = fake_translate_page
        core.pop_fallback_notice = lambda eng: None
        job = FakeJob()
        cfg = dict(core.CONFIG_DEFAULTS); cfg["request_delay_sec"] = 0
        worker = ui.BatchWorker(FakeDoc(), cfg, job, 0, 5, "en2fa",
                                None, False, 0, source_path="book.pdf")
        delivered, progress = [], []
        worker.page_done.connect(lambda p, t: delivered.append(p))
        worker.page_progress.connect(lambda d, t: progress.append(d))
        worker.run()
        _app.processEvents()
        self.assertEqual(sorted(job.pages), [0, 1, 2, 3, 4, 5])  # all saved
        self.assertEqual(delivered, [0, 1, 2, 3, 4, 5])          # in order
        self.assertEqual(progress, [0, 1, 2, 3, 4, 5, 6])           # delivered count
        self.assertEqual(len(delivered), len(job.pages))         # saved == delivered


if __name__ == "__main__":
    unittest.main()
