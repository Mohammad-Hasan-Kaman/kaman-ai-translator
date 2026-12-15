"""3.5.21 parallel chunks; batch pages sequential since 3.6.18."""
import os, time, json, threading
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import kaman_core as core


def _source(chars):
    para = ("The history of the town shows how trade shaped its streets "
            "and how its people adapted to change over many decades. ") * 6
    paras, total = [], 0
    while total < chars:
        paras.append(para.strip()); total += len(para) + 2
    return "\n\n".join(paras)


def _install_source(src):
    core.extract_page_structured = lambda page_obj, source_path=None: {
        "text": src, "health": {"verdict": "healthy", "score": 100,
                                "issues": [], "chars": len(src)},
        "has_image": False, "source": "pdf"}


class FakeEngine(core.BaseEngine):
    provider = "fake"
    def __init__(self, lat=0.4, quota_on_call=None):
        self.request_count = 0
        self.calls = 0
        self.live = 0
        self.peak = 0
        self.lat = lat
        self.quota_on_call = quota_on_call
        self._lock = threading.Lock()
    def generate(self, prompt, system=None, image_png=None,
                 json_mode=True, on_delta=None):
        with self._lock:
            self.calls += 1
            n = self.calls
            self.live += 1
            self.peak = max(self.peak, self.live)
        try:
            time.sleep(self.lat)
            if self.quota_on_call and n >= self.quota_on_call:
                raise core.QuotaExhaustedError("quota")
            if system and "reviewer" in system:
                return json.dumps({"ok": True})
            paras = prompt.split("Text to translate:\n", 1)[-1].count("\n\n") + 1
            body = "\n\n".join(
                "این ترجمهٔ نمونهٔ فارسی است و متن کامل برگردانده شده است."
                for _ in range(paras))
            return json.dumps({"body_text": body}, ensure_ascii=False)
        finally:
            with self._lock:
                self.live -= 1


def _cfg(mode="max", delay=0):
    cfg = dict(core.CONFIG_DEFAULTS)
    cfg["quality_mode"] = mode
    cfg["request_delay_sec"] = delay
    return cfg


def test_parallel_chunks_same_requests_half_time():
    _install_source(_source(11000))
    eng = FakeEngine(lat=0.5)
    t0 = time.monotonic()
    out, tail, _ = core.translate_page(eng, None, _cfg(), "en2fa")
    dt = time.monotonic() - t0
    assert eng.calls == 4, eng.calls          # same request count
    assert eng.peak == 2, eng.peak            # chunks overlapped
    assert dt < 1.6, dt                       # ~1.0s, was ~2.0s sequential
    assert out.count("ترجمهٔ نمونه") >= 10
    print("parallel chunks", round(dt, 2), "peak", eng.peak)


def test_delay_keeps_sequential():
    _install_source(_source(11000))
    eng = FakeEngine(lat=0.2)
    t0 = time.monotonic()
    core.translate_page(eng, None, _cfg(delay=1), "en2fa")
    dt = time.monotonic() - t0
    assert eng.peak == 1, eng.peak
    assert dt >= 1.7, dt                      # 4x0.2 + 1s delay
    print("delay sequential", round(dt, 2))


def test_quota_stops_parallel_chunks():
    _install_source(_source(17000))           # 3 chunks
    eng = FakeEngine(lat=0.3, quota_on_call=1)
    try:
        core.translate_page(eng, None, _cfg(), "en2fa")
        raise AssertionError("expected quota")
    except core.QuotaExhaustedError:
        pass
    # first wave only; no review/retry requests after quota
    assert eng.calls <= 3, eng.calls
    print("quota calls", eng.calls)


def test_cancel_parallel_chunks_fast():
    _install_source(_source(17000))
    eng = FakeEngine(lat=5)
    flag = [False]
    threading.Timer(0.3, lambda: flag.__setitem__(0, True)).start()
    t0 = time.monotonic()
    try:
        core.translate_page(eng, None, _cfg(), "en2fa",
                            should_continue=lambda: not flag[0])
        raise AssertionError("expected cancel")
    except core.CancelledError:
        dt = time.monotonic() - t0
    # fake engine ignores cancel inside generate, so bounded by its
    # sleep; real engines abandon in-flight (3.5.20). No new calls:
    assert eng.calls <= 3, eng.calls
    print("cancel calls", eng.calls, "dt", round(dt, 2))


def test_batch_sequential_pages():
    import translator_app_v3 as app

    class FakeJob:
        context_tail = "ctx"
        def __init__(self):
            self.pages = {}
            self.saves = 0
        def switch_direction(self, d): pass
        def missing_pages(self, a, b):
            return [p for p in range(a, b + 1) if p not in self.pages]
        def set(self, p, text): self.pages[p] = text
        def save(self): self.saves += 1

    class FakeDoc:
        def load_page(self, p): return p
        def close(self): pass

    live = {"n": 0, "peak": 0}
    lock = threading.Lock()

    def fake_translate_page(eng, page_obj, cfg, direction, **kw):
        with lock:
            live["n"] += 1
            live["peak"] = max(live["peak"], live["n"])
        time.sleep(0.2)
        with lock:
            live["n"] -= 1
        return (f"page-{page_obj}", f"tail-{page_obj}", "src")

    app.pymupdf.open = lambda path: FakeDoc()
    app._make_engine_with_route = lambda cfg: object()
    app.translate_page = fake_translate_page
    core.pop_fallback_notice = lambda eng: None

    job = FakeJob()
    cfg = _cfg()
    worker = app.BatchWorker(FakeDoc(), cfg, job, 0, 5, "en2fa",
                             None, False, 0, source_path="book.pdf")
    done = []
    worker.finished_batch.connect(done.append)
    t0 = time.monotonic()
    worker.run()
    dt = time.monotonic() - t0
    assert len(job.pages) == 6, job.pages
    # 3.6.18 owner order: one page at a time, in order, for every
    # provider; the next page never starts before the current one
    # is complete.
    assert live["peak"] == 1, live
    assert dt >= 1.1, dt                      # 6 pages x 0.2 sequential
    assert job.context_tail == "tail-5", job.context_tail
    print("batch sequential", round(dt, 2), "peak", live["peak"], done)
