"""3.5.20: cancel is instant â€” in-flight request abandoned, no retry."""
import os
import threading
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import kaman_core as core
from kaman_core import BaseEngine, CancelledError


def _cancel_after(seconds, flag):
    threading.Timer(seconds, lambda: flag.__setitem__(0, True)).start()


def test_run_cancellable_abandons_blocking_request():
    flag = [False]
    eng = BaseEngine()
    eng.should_continue = lambda: not flag[0]
    _cancel_after(0.3, flag)
    t0 = time.monotonic()
    try:
        eng._run_cancellable(lambda: time.sleep(30))
        raise AssertionError("expected CancelledError")
    except CancelledError:
        elapsed = time.monotonic() - t0
    assert elapsed < 2.0, elapsed
    print("abandon elapsed", round(elapsed, 2))


def test_sleep_cancellable_wakes_on_cancel():
    flag = [False]
    eng = BaseEngine()
    eng.should_continue = lambda: not flag[0]
    _cancel_after(0.3, flag)
    t0 = time.monotonic()
    try:
        eng._sleep_cancellable(30)
        raise AssertionError("expected CancelledError")
    except CancelledError:
        elapsed = time.monotonic() - t0
    assert elapsed < 2.0, elapsed
    print("sleep elapsed", round(elapsed, 2))


def test_no_retry_starts_after_cancel():
    # OpenAI _post must not even open a connection once cancelled.
    eng = core.OpenAICompatEngine("http://localhost:9/v1", "k", "m")
    eng.should_continue = lambda: False
    calls = {"n": 0}

    class _Opener:
        def open(self, req, timeout=None):
            calls["n"] += 1
            raise AssertionError("must not be called")

    eng._opener = _Opener()
    try:
        eng._post({"model": "m", "messages": []})
        raise AssertionError("expected CancelledError")
    except CancelledError:
        pass
    assert calls["n"] == 0
    print("no request after cancel OK")


def test_tunnel_watch_cancel_is_instant():
    import translator_app_v3 as app

    class Mgr:
        using_tunnel = False
        http_port = 0
        last_status = {}

    flag = [False]
    _cancel_after(0.3, flag)
    t0 = time.monotonic()
    try:
        app._run_with_tunnel_watch(
            {}, None, lambda eng: time.sleep(30), Mgr(),
            should_continue=lambda: not flag[0])
        raise AssertionError("expected CancelledError")
    except CancelledError:
        elapsed = time.monotonic() - t0
    assert elapsed < 2.0, elapsed
    print("watch elapsed", round(elapsed, 2))


def test_translate_page_cancel_during_generate():
    # Fake engine whose generate blocks like a real request; cancel
    # mid-flight must surface as CancelledError, not a finished page.
    flag = [False]

    class SlowEngine(BaseEngine):
        def generate(self, prompt, system=None, image_png=None,
                     json_mode=True, on_delta=None):
            return self._run_cancellable(
                lambda: (time.sleep(30), '{"body_text": "x"}')[1])

    orig_extract = core.extract_page_structured
    core.extract_page_structured = lambda page_obj, source_path=None: {
        "text": "Hello world. " * 40,
        "health": {"score": 100.0, "verdict": "healthy",
                   "issues": [], "chars": 520},
        "has_image": False, "source": "pdf"}
    try:
        _cancel_after(0.3, flag)
        t0 = time.monotonic()
        try:
            core.translate_page(
                SlowEngine(), object(), {"quality_mode": "fast"},
                "en2fa", should_continue=lambda: not flag[0])
            raise AssertionError("expected CancelledError")
        except CancelledError:
            elapsed = time.monotonic() - t0
    finally:
        core.extract_page_structured = orig_extract
    assert elapsed < 2.0, elapsed
    print("translate_page elapsed", round(elapsed, 2))


if __name__ == "__main__":
    test_run_cancellable_abandons_blocking_request()
    test_sleep_cancellable_wakes_on_cancel()
    test_no_retry_starts_after_cancel()
    test_tunnel_watch_cancel_is_instant()
    test_translate_page_cancel_during_generate()
    print("CANCEL3520_ALL_OK")
