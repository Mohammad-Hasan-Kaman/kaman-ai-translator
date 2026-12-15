"""Batch order: pages delivered strictly in order (3.5.23), and
since 3.6.18 translated strictly one at a time in order too."""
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
    def test_pages_translated_and_delivered_in_order(self):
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
        # uneven page times must not reorder anything: page N+1
        # starts only after page N is complete (3.6.18)
        delays = {0: 0.3, 1: 0.05, 2: 0.05, 3: 0.05, 4: 0.05, 5: 0.05}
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
