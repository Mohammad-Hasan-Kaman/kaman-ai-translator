"""3.5.23 batch order (cursor tests removed in 3.6.15: cursor logic
reverted to the GitHub 3.4.15 logic at the owner's order)."""
import os, sys, tempfile, time, unittest
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("KAMAN_TEST_MODE", "1")
os.environ["APPDATA"] = tempfile.mkdtemp(prefix="kaman-3523-")  # forced: setdefault is a no-op on Windows (APPDATA always set) and let a test overwrite the real config (3.6.17)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PyQt6.QtWidgets import QApplication
import translator_app_v3 as ui
import kaman_core as core

_app = QApplication.instance() or QApplication([])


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
